"""웹 자동 갱신(xcheck.web.refresh): 새 공급계약 공시 합치기 + 상장사 목록 하루 1회. NAVER·LLM 은 부르지 않는다.
네트워크 없이: OpenDART 단계는 미리 만든 수집본을 합치는 대역, 상장사 목록은 작은 XML."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from test_live import LS_ELECTRIC, add_contract, sources  # noqa: F401 (픽스처)
from xcheck.dart_api.sync import merge_new_filings
from xcheck.web import refresh as rf
from xcheck.web.runtime import Clients, Paths
from xcheck.web.live_data import LiveData

OCT = "20261013800005"
DEC = "20261215800006"
OCT_URL = "http://news/oct-meta"


@pytest.fixture
def state(sources):
    """볼륨 상태: 원 DB + 4~6월 + 10월 수집본을 합친 dart_2026, 10월 기사 하나는 이미 판정됨."""
    from xcheck.dataset.live import build_live_dart_db

    data = sources["tmp"] / "vol"
    build_live_dart_db(sources["main"], sources["extra"], data / "live" / "dart_2026.sqlite")
    labels = data / "labels" / "live.run1.jsonl"
    labels.parent.mkdir(parents=True)
    labels.write_text(json.dumps({"event_id": f"EV{OCT}", "split": "live", "url": OCT_URL, "as_of": "2026-10-13",
                                  "article": {"id": "a-old", "title": "옛 기사", "text": "본문", "stock_code": "010120"},
                                  "verdicts": []}, ensure_ascii=False) + "\n", encoding="utf-8")
    with sqlite3.connect(data / "live" / "naver_news.sqlite") as con:
        con.execute("create table live_articles(event_id TEXT, url TEXT, stock_code TEXT, link TEXT, originallink TEXT,"
                    " title TEXT, description TEXT, published_at TEXT, query TEXT, PRIMARY KEY (event_id, url))")
        con.execute("insert into live_articles values (?,?,?,?,?,?,?,?,?)",
                    (f"EV{OCT}", OCT_URL, "010120", OCT_URL, OCT_URL, "옛 기사", "본문", "2026-10-13T10:00:00+09:00", "q"))
    fetched = sources["tmp"] / "fetched.sqlite"  # 이번 OpenDART 수집본: 이미 있는 10월 + 새 12월
    add_contract(fetched, OCT, LS_ELECTRIC, name="배전반 공급", counterparty="Meta Platforms", amount=120_000_000_000)
    add_contract(fetched, DEC, LS_ELECTRIC, name="초고압 변압기", counterparty="Google LLC", amount=80_000_000_000)
    return {"data": data, "fetched": fetched}


def test_merge_adds_only_filings_the_db_does_not_have(state):
    dart = Paths(state["data"]).dart_db
    assert rf.last_filing_date(dart) == "20261013"
    assert merge_new_filings(dart, state["fetched"]) == [DEC]
    assert merge_new_filings(dart, state["fetched"]) == []
    with sqlite3.connect(dart) as con:
        row = con.execute("select counterparty, amount_krw from contract_events where rcept_no=?", (DEC,)).fetchone()
    assert row == ("Google LLC", 80_000_000_000.0)


def test_concurrent_merges_of_the_same_filings_insert_each_once(state):
    """자동 갱신과 기업 분석이 같은 공시를 동시에 합쳐도(다른 연결) IntegrityError 없이 한 번씩만 들어간다."""
    import threading

    dart = Paths(state["data"]).dart_db
    start, results, errors = threading.Barrier(8), [], []

    def merge():
        start.wait()
        try:
            results.append(merge_new_filings(dart, state["fetched"]))
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=merge) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert sorted(r for res in results for r in res) == [DEC]  # 한 쪽만 새로 넣었다고 보고
    with sqlite3.connect(dart) as con, sqlite3.connect(state["fetched"]) as src:
        for table in ("documents", "exchange_fields"):
            q = f"select count(*) from {table} where rcept_no=?"
            assert con.execute(q, (DEC,)).fetchone() == src.execute(q, (DEC,)).fetchone()


CORP_XML = """<?xml version="1.0" encoding="UTF-8"?>
<result>
<list><corp_code>00126478</corp_code><corp_name>삼성중공업</corp_name><corp_eng_name></corp_eng_name><stock_code>010140</stock_code><modify_date>20260101</modify_date></list>
{extra}
</result>"""
NEW_LISTING = ("<list><corp_code>01999999</corp_code><corp_name>새상장전자</corp_name><corp_eng_name></corp_eng_name>"
               "<stock_code>499990</stock_code><modify_date>20261218</modify_date></list>")


class FakeDartClient:
    """상장사 목록만 주는 OpenDART 대역. 공시 단계(update_dart)는 테스트마다 따로 바꾼다."""

    def __init__(self, extra: str = ""):
        self.extra, self.calls, self.corp_list_calls = extra, 0, 0

    def corp_code_xml(self) -> bytes:
        self.corp_list_calls += 1
        return CORP_XML.format(extra=self.extra).encode()


def must_not_be_called():
    raise AssertionError("자동 갱신은 NAVER 나 LLM 클라이언트를 만들면 안 된다")


def merge_fetched(state):
    return lambda p, t, c: {"new_filings": merge_new_filings(p.dart_db, state["fetched"])}


def test_refresh_merges_new_filings_and_never_touches_naver_or_the_llm(state, monkeypatch):
    monkeypatch.setattr(rf, "update_dart", merge_fetched(state))
    clients = Clients(dart=lambda: FakeDartClient(), naver=must_not_be_called, llm=must_not_be_called)

    res = rf.refresh_once(state["data"], clients=clients, today=date(2026, 12, 18))

    assert res["dart"]["new_filings"] == [DEC] and not res.get("error") and res["skipped"] == []
    assert not {"news", "judge", "events"} & set(res)
    paths = Paths(state["data"])
    assert paths.labels.read_text(encoding="utf-8").count("\n") == 1  # 라벨 파일은 그대로
    live = LiveData(dart_db=paths.dart_db, news_db=paths.news_db, labels_path=paths.labels).load()
    assert len(live.articles) == 1


def test_a_failing_dart_step_is_recorded_and_does_not_move_last_success(state, monkeypatch):
    def broken(p, t, c):
        raise RuntimeError("OpenDART 020")

    monkeypatch.setattr(rf, "update_dart", broken)
    res = rf.refresh_once(state["data"], clients=Clients(lambda: FakeDartClient(), must_not_be_called,
                                                            must_not_be_called), today=date(2026, 12, 18))
    assert "dart" not in res and res["error"].startswith("DART: RuntimeError") and "020" in res["error"]
    assert res["corp_list"]["listed"] == 1  # 상장사 목록 단계는 따로 돈다
    st = rf.write_state(Paths(state["data"]).state, res)
    assert "last_success_at" not in st


def test_missing_keys_skip_steps_without_failing(state):
    res = rf.refresh_once(state["data"], clients=Clients(lambda: None, must_not_be_called, must_not_be_called),
                          today=date(2026, 12, 18))
    assert res["skipped"] == ["DART: DART_API_KEY 없음"] and not res.get("error")


def test_refresh_repairs_an_unreadable_corp_list(state, monkeypatch):
    monkeypatch.setattr(rf, "update_dart", lambda p, t, c: {"new_filings": []})
    paths = Paths(state["data"])
    paths.corp_list.write_text("{not json", encoding="utf-8")
    dart = FakeDartClient()

    res = rf.refresh_once(state["data"], clients=Clients(lambda: dart, must_not_be_called, must_not_be_called),
                          today=date(2026, 12, 18))

    assert not res.get("error") and res["corp_list"]["listed"] == 1 and dart.corp_list_calls == 1


def test_corp_list_is_downloaded_once_a_day_and_new_listings_are_found_next_search(state, monkeypatch):
    from xcheck.web.analyze import find_company
    from xcheck.web.company_search import Found

    monkeypatch.setattr(rf, "update_dart", lambda p, t, c: {"new_filings": []})
    dart = FakeDartClient()
    clients = Clients(lambda: dart, must_not_be_called, must_not_be_called)
    data = state["data"]

    first = rf.refresh_once(data, clients=clients, today=date(2026, 12, 17))
    assert first["corp_list"]["listed"] == 1 and dart.corp_list_calls == 1
    assert not isinstance(find_company("새상장전자", data_dir=data), Found)

    dart.extra = NEW_LISTING  # 그날 저녁 새로 상장
    again = rf.refresh_once(data, clients=clients, today=date(2026, 12, 17))
    assert dart.corp_list_calls == 1 and again["corp_list"] == {"skipped": "오늘 이미 받음"}

    nxt = rf.refresh_once(data, clients=clients, today=date(2026, 12, 18))
    assert dart.corp_list_calls == 2 and nxt["corp_list"]["listed"] == 2
    found = find_company("새상장전자", data_dir=data)
    assert isinstance(found, Found) and found.company.stock_code == "499990"


def test_dart_window_starts_from_the_last_refresh_not_from_an_on_demand_filing(state, monkeypatch):
    """즉석 수집(기업 분석)이 한 기업의 최신 공시를 넣어도, 자동 갱신은 자기가 마지막으로 받은 날부터 받는다."""
    import xcheck.dart_api.sync as sync

    windows = []

    def fake_fetch(client, db, corp, since, until, **kw):
        windows.append((since, until))
        return sync.SyncResult(str(corp), since, until)

    monkeypatch.setattr(sync, "fetch_company_filings", fake_fetch)
    paths = Paths(state["data"])
    paths.work.mkdir(parents=True, exist_ok=True)

    first = rf.update_dart(paths, date(2026, 11, 13), FakeDartClient())  # 기록 없음: DB 마지막 공시일(10-13) - 3일
    assert first["window"] == ["2026-10-10", "2026-11-13"]
    merge_new_filings(paths.dart_db, state["fetched"])  # 즉석 수집이 12-15 공시를 넣음
    assert rf.last_filing_date(paths.dart_db) == "20261215"

    windows.clear()
    second = rf.update_dart(paths, date(2026, 12, 18), FakeDartClient())
    assert second["window"] == ["2026-11-10", "2026-12-18"]  # 12-12 가 아니다: 그 사이 다른 기업 공시를 놓치지 않는다
    assert windows and all(w == (date(2026, 11, 10), date(2026, 12, 18)) for w in windows)


def test_dart_cursor_moves_only_after_every_company_was_fetched(state, monkeypatch):
    import xcheck.dart_api.sync as sync

    paths = Paths(state["data"])
    paths.work.mkdir(parents=True, exist_ok=True)
    rf.write_state(paths.state, {"finished_at": "x", "dart": {"window": ["2026-11-01", "2026-11-20"]}})
    assert rf.dart_fetched_through(paths) == date(2026, 11, 20)  # 기록 키가 없던 배포: 마지막 성공 실행의 창 끝

    def boom(*a, **k):
        raise RuntimeError("중간 실패")

    monkeypatch.setattr(sync, "fetch_company_filings", boom)
    with pytest.raises(RuntimeError):
        rf.update_dart(paths, date(2026, 12, 18), FakeDartClient())
    assert rf.dart_fetched_through(paths) == date(2026, 11, 20)

    monkeypatch.setattr(sync, "fetch_company_filings",
                        lambda c, db, corp, since, until, **k: sync.SyncResult(str(corp), since, until))
    assert rf.update_dart(paths, date(2026, 12, 18), FakeDartClient())["window"][0] == "2026-11-17"
    assert rf.dart_fetched_through(paths) == date(2026, 12, 18)
    st = rf.write_state(paths.state, {"finished_at": "y"})  # 실행 기록을 써도 수집 기록은 남는다
    assert st["dart_fetched_through"] == "2026-12-18"


def test_seed_copies_only_missing_files(tmp_path):
    seed, vol = tmp_path / "seed", tmp_path / "vol"
    (seed / "live").mkdir(parents=True)
    (seed / "live" / "a.sqlite").write_text("seed")
    (seed / "b.txt").write_text("seed")
    (vol).mkdir()
    (vol / "b.txt").write_text("volume")
    assert rf.seed_state(seed, vol) == ["live/a.sqlite"]
    assert (vol / "b.txt").read_text() == "volume" and (vol / "live" / "a.sqlite").read_text() == "seed"


def test_schedule_picks_the_next_kst_slot():
    times = rf.parse_times("18:30, 07:30")
    assert times == [(7, 30), (18, 30)]
    at = lambda s: datetime.fromisoformat(s + "+09:00")  # noqa: E731
    assert rf.next_run(at("2026-12-18T07:00"), times) == at("2026-12-18T07:30")
    assert rf.next_run(at("2026-12-18T07:30"), times) == at("2026-12-18T18:30")
    assert rf.next_run(at("2026-12-18T20:00"), times) == at("2026-12-19T07:30")


def test_failed_run_is_recorded_and_does_not_move_last_success(tmp_path):
    p = tmp_path / "state.json"
    rf.write_state(p, {"finished_at": "2026-12-18T07:31:00+09:00"})
    st = rf.write_state(p, {"finished_at": "2026-12-18T18:31:00+09:00", "error": "boom"})
    assert st["last_success_at"] == "2026-12-18T07:31:00+09:00" and st["last"]["error"] == "boom"
    assert len(st["history"]) == 2
    st = rf.write_state(p, {"finished_at": "2026-12-19T07:31:00+09:00", "skipped": ["DART: DART_API_KEY 없음"]})
    assert st["last_success_at"] == "2026-12-18T07:31:00+09:00"  # 키 없이 건너뛴 실행은 성공이 아니다


def test_refresh_endpoints(state, monkeypatch):
    from xcheck import config
    from xcheck.web import app as web_app

    monkeypatch.setattr(config, "DATA_DIR", state["data"])
    monkeypatch.delenv("XCHECK_REFRESH", raising=False)
    monkeypatch.delenv("XCHECK_WEB_PASSWORD", raising=False)
    monkeypatch.setenv("XCHECK_REFRESH_TIMES", "07:30")
    web_app.data.cache_clear()
    with TestClient(web_app.app) as client:
        st = client.get("/api/refresh").json()
        assert st["enabled"] is False and st["times_kst"] == ["07:30"] and st["running"] is False
        assert client.get("/api/stats").json()["refresh"]["enabled"] is False
    web_app.data.cache_clear()

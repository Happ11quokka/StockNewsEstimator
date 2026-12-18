"""웹 자동 갱신(xcheck.web.refresh): 새 공시 합치기 → 기사 찾기 → 판정 → 화면 데이터에 덧붙임.
네트워크 없이: OpenDART 단계는 미리 만든 수집본을 합치는 대역, NAVER 는 가짜 응답, judge 는 가짜 LLM."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from test_live import LS_ELECTRIC, FakeNaver, add_contract, naver_item, sources  # noqa: F401 (픽스처)
from xcheck.web import refresh as rf
from xcheck.web.live_data import LiveData

OCT = "20261013800005"
DEC = "20261215800006"
OCT_URL = "http://news/oct-meta"
DEC_URL = "http://news/dec-google"


@pytest.fixture(autouse=True)
def _no_delay(monkeypatch, request):
    monkeypatch.setattr(rf, "NAVER_DELAY", 0)
    if "catches_up" not in request.node.name:  # 픽스처 10월 사건이 12-18 기준 45일 밖이라 넓혀 둔다
        monkeypatch.setattr(rf, "MAX_BACK_DAYS", 90)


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
    dart = rf.Paths(state["data"]).dart_db
    assert rf.last_filing_date(dart) == "20261013"
    assert rf.merge_new_filings(dart, state["fetched"]) == [DEC]
    assert rf.merge_new_filings(dart, state["fetched"]) == []
    with sqlite3.connect(dart) as con:
        row = con.execute("select counterparty, amount_krw from contract_events where rcept_no=?", (DEC,)).fetchone()
    assert row == ("Google LLC", 80_000_000_000.0)


ROUTES = {"LS일렉트릭 수주": [
    naver_item("LS일렉트릭, Meta 배전반 1200억 수주", "LS일렉트릭이 1200억원 배전반 계약을 맺었다.",
               "Tue, 13 Oct 2026 10:00:00 +0900", OCT_URL),
    naver_item("LS일렉트릭, 구글에 800억 변압기 공급 계약", "LS일렉트릭이 800억원 규모 초고압 변압기 공급 계약을 체결했다.",
               "Tue, 15 Dec 2026 11:00:00 +0900", DEC_URL),
]}


class FakeJudge:
    """judge 프롬프트의 기사마다 계약금액 주장 하나를 '일치'로 돌려준다."""

    def __init__(self):
        self.calls = []

    def json(self, *, purpose, user, **kw):
        self.calls.append(user)
        ids = re.findall(r"article_id: (\S+)", user)
        return {"articles": [{"article_id": i, "claims": [{
            "field": "계약금액", "span": "800억원", "value": "800억원", "kind": "사실", "label": "일치",
            "evidence": [{"rcept_no": DEC, "field": "계약금액(원)", "value": "80,000,000,000"}],
            "reason": "공시와 같음"}]} for i in ids]}


def test_refresh_appends_new_articles_with_verdicts_and_skips_already_labelled_ones(state, monkeypatch):
    def fake_update(paths, today, client):
        return {"new_filings": rf.merge_new_filings(paths.dart_db, state["fetched"])}

    monkeypatch.setattr(rf, "update_dart", fake_update)
    naver, judge = FakeNaver(ROUTES), FakeJudge()
    clients = rf.Clients(dart=lambda: object(), naver=lambda: naver.client(), llm=lambda: judge)

    res = rf.refresh_once(state["data"], clients=clients, today=date(2026, 12, 18))
    assert res["dart"]["new_filings"] == [DEC]
    assert res["events"]["since"] == "2026-10-10" and res["events"]["targets"] == 2
    assert res["news"]["new_articles"] == 1  # 10월 기사는 이미 판정됨
    assert res["judge"]["calls"] == 1 and res["judge"]["labeled_articles"] == 1 and not res["judge"]["failed"]
    assert any(r.url.params["sort"] == "date" for r in naver.requests)  # 최신순 질의도 보낸다

    paths = rf.Paths(state["data"])
    live = LiveData(dart_db=paths.dart_db, news_db=paths.news_db, labels_path=paths.labels).load()
    new = next(a for a in live.articles if a["url"] == DEC_URL)
    assert new["event_id"] == f"EV{DEC}" and new["label"] == "일치" and new["published_at"].startswith("2026-12-15")
    assert new["company"] == "엘에스일렉트릭" and new["claims"][0]["evidence"][0]["rcept_no"] == DEC
    assert len(live.articles) == 2

    again = rf.refresh_once(state["data"], clients=rf.Clients(dart=lambda: None, naver=lambda: FakeNaver(ROUTES).client(),
                                                               llm=lambda: judge), today=date(2026, 12, 18))
    assert again["news"]["new_articles"] == 0 and "judge" not in again and len(judge.calls) == 1
    assert "DART: DART_API_KEY 없음" in again["skipped"]


def test_a_failing_news_step_is_recorded_without_losing_the_dart_result(state, monkeypatch):
    from xcheck.news_api import NaverHubError

    class Broken:
        def search_raw(self, *a, **k):
            raise NaverHubError(401, "200", "Authentication Failed")

    monkeypatch.setattr(rf, "update_dart", lambda p, t, c: {"new_filings": rf.merge_new_filings(p.dart_db, state["fetched"])})
    res = rf.refresh_once(state["data"], clients=rf.Clients(lambda: object(), lambda: Broken(), lambda: FakeJudge()),
                          today=date(2026, 12, 18))
    assert res["dart"]["new_filings"] == [DEC] and "news" not in res and "judge" not in res
    assert res["error"].startswith("기사: NaverHubError") and "Authentication Failed" in res["error"]
    st = rf.write_state(rf.Paths(state["data"]).state, res)
    assert "last_success_at" not in st


def test_refresh_searches_contract_specific_queries_and_newest_first_pages_only(state):
    events = rf.target_events(rf.Paths(state["data"]).dart_db, "20261010")
    reqs = rf.refresh_requests(events)
    generic = [r for r in reqs if r.query.endswith(("수주", "공급계약"))]
    assert generic and all(r.sort == "date" and r.start in (1, 101) for r in generic)
    assert any(r.sort == "sim" and "Meta" in r.query for r in reqs)


def test_missing_keys_skip_steps_without_failing(state):
    res = rf.refresh_once(state["data"], clients=rf.Clients(lambda: None, lambda: None, lambda: None),
                          today=date(2026, 12, 18))
    assert res["skipped"] == ["DART: DART_API_KEY 없음", "기사: NAVER_HUB_CLIENT_ID/SECRET 없음"]


def test_judge_call_cap_keeps_the_newest(state, monkeypatch):
    monkeypatch.setattr(rf, "update_dart", lambda p, t, c: {"new_filings": rf.merge_new_filings(p.dart_db, state["fetched"])})
    res = rf.refresh_once(state["data"], clients=rf.Clients(lambda: object(), lambda: FakeNaver(ROUTES).client(),
                                                            lambda: FakeJudge()),
                          today=date(2026, 12, 18), max_calls=0)
    assert res["judge"]["calls"] == 0 and res["judge"]["skipped_over_cap"] == 1


def test_seed_copies_only_missing_files(tmp_path):
    seed, vol = tmp_path / "seed", tmp_path / "vol"
    (seed / "live").mkdir(parents=True)
    (seed / "live" / "a.sqlite").write_text("seed")
    (seed / "b.txt").write_text("seed")
    (vol).mkdir()
    (vol / "b.txt").write_text("volume")
    assert rf.seed_state(seed, vol) == ["live/a.sqlite"]
    assert (vol / "b.txt").read_text() == "volume" and (vol / "live" / "a.sqlite").read_text() == "seed"


def test_news_search_catches_up_from_the_last_labelled_article_not_the_last_filing(tmp_path):
    labels = tmp_path / "l.jsonl"
    today = date(2026, 12, 18)
    assert rf.news_since(labels, today) == date(2026, 12, 8)  # 라벨 없음: 최근 10일
    labels.write_text(json.dumps({"url": "u", "as_of": "2026-11-09"}) + "\n", encoding="utf-8")
    assert rf.news_since(labels, today) == date(2026, 11, 6)  # 기사 단계가 멈췄던 기간을 따라잡는다
    labels.write_text(json.dumps({"url": "u", "as_of": "2026-12-17"}) + "\n", encoding="utf-8")
    assert rf.news_since(labels, today) == date(2026, 12, 8)
    labels.write_text(json.dumps({"url": "u", "as_of": "2026-01-02"}) + "\n", encoding="utf-8")
    assert rf.news_since(labels, today) == date(2026, 11, 3)  # 최대 45일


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

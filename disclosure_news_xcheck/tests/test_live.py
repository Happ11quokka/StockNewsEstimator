"""실시간 검증 사건(티켓 13 앞 절반): 2026 공급계약 + NAVER API HUB 기사 → live 분할.

공개 진입점만 부른다: xcheck.dataset.live(build_live_dart_db, plan_requests, fetch_requests, build_live,
freeze_live_manifest), xcheck.dataset.load_split("live"), CLI(xcheck dataset live-build, label, eval).
NAVER 응답은 테스트 안에서 만든 가짜 응답(공식 응답 형식)을 httpx.MockTransport 로 돌려준다.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx
import pytest

from conftest import build_dart_db

SCHEMA_ONLY = """
CREATE TABLE documents(rcept_no TEXT PRIMARY KEY, corp_code TEXT, corp_name TEXT, doc_group TEXT,
  doc_subtype TEXT, report_nm TEXT, report_nm_norm TEXT, rcept_dt TEXT, flr_nm TEXT,
  is_correction INT, base_year INT, base_month INT, dir_path TEXT, body_file TEXT, n_files INT);
CREATE TABLE exchange_fields(rcept_no TEXT, item_no TEXT, seq INT, label TEXT, value TEXT,
  value_num REAL, value_kind TEXT, extract_mode TEXT);
CREATE TABLE corrections(rcept_no TEXT PRIMARY KEY, doc_group TEXT, corp_code TEXT,
  orig_submit_date TEXT, orig_submit_date_src TEXT, orig_rcept_no TEXT, reason TEXT, label_seen TEXT);
CREATE TABLE correction_items(rcept_no TEXT, seq INT, item TEXT, reason TEXT,
  before_val TEXT, after_val TEXT, value_kind TEXT);
"""

SAMSUNG_BIO = ("00877059", "삼성바이오로직스")
LS_ELECTRIC = ("00105855", "엘에스일렉트릭")


def add_contract(db: Path, rcept_no: str, corp: tuple[str, str], *, name: str, counterparty: str,
                 amount: int, correction_of: str | None = None, termination: bool = False) -> None:
    """documents + exchange_fields 로 공급계약 공시 하나(contract_events 뷰에 잡히는 모양)."""
    con = sqlite3.connect(db)
    if not con.execute("select 1 from sqlite_master where name='contract_events'").fetchone():
        con.executescript(SCHEMA_ONLY + _VIEW)
    subtype = "단일판매공급계약해지" if termination else "단일판매공급계약체결"
    report = ("[기재정정]" if correction_of else "") + ("단일판매ㆍ공급계약해지" if termination else "단일판매ㆍ공급계약체결")
    con.execute("insert into documents values (?,?,?,?,?,?,?,?,?,?,NULL,NULL,NULL,NULL,1)",
                (rcept_no, corp[0], corp[1], "exchange", subtype, report, report, rcept_no[:8], corp[1],
                 1 if correction_of else 0))
    con.executemany("insert into exchange_fields values (?,?,?,?,?,?,?,?)", [
        (rcept_no, "1", 1, "- 체결계약명", name, None, "text", "alternate"),
        (rcept_no, "2", 2, "계약금액(원)", f"{amount:,}", float(amount), "numeric", "rowspan"),
        (rcept_no, "3", 3, "3. 계약상대", counterparty, None, "text", "alternate"),
    ])
    if correction_of:
        con.execute("insert into corrections values (?,?,?,?,?,?,?,?)",
                    (rcept_no, "exchange", corp[0], correction_of[:8], "", correction_of, "금액 변경", ""))
    con.commit()
    con.close()


_VIEW = """
CREATE VIEW contract_events AS
  SELECT d.rcept_no, d.corp_code, d.report_nm, d.rcept_dt, d.doc_subtype,
         CASE WHEN d.is_correction=1 THEN '정정'
              WHEN d.doc_subtype='단일판매공급계약해지' THEN '해지' ELSE '체결' END AS contract_status,
         MAX(CASE WHEN e.label LIKE '%체결계약명%' THEN e.value END) AS contract_name,
         MAX(CASE WHEN e.label LIKE '%계약상대%' AND e.label NOT LIKE '%관계%' THEN e.value END) AS counterparty,
         MAX(CASE WHEN e.label LIKE '계약금액%' THEN e.value_num END) AS amount_krw,
         MAX(CASE WHEN e.label LIKE '최근매출액%' THEN e.value_num END) AS recent_sales,
         MAX(CASE WHEN e.label LIKE '매출액대비%' THEN e.value_num END) AS sales_ratio,
         MAX(CASE WHEN e.label='시작일' THEN e.value END) AS start_date,
         MAX(CASE WHEN e.label='종료일' THEN e.value END) AS end_date,
         MAX(CASE WHEN e.label LIKE '%계약(수주)일자%' THEN e.value END) AS signing_date,
         MAX(CASE WHEN e.label LIKE '%유보사유%' THEN e.value END) AS withhold_reason,
         MAX(CASE WHEN e.label LIKE '%유보기한%' THEN e.value END) AS withhold_until
  FROM documents d JOIN exchange_fields e ON e.rcept_no = d.rcept_no
  WHERE d.doc_group='exchange' AND d.doc_subtype LIKE '단일판매공급계약%'
  GROUP BY d.rcept_no;
"""


@pytest.fixture
def sources(tmp_path):
    """원 DB(삼성바이오 2023 조각 + 2026-01 공시) + OpenDART 수집본 2개(4~6월, 6월~)."""
    main = build_dart_db(tmp_path / "dart.sqlite")
    # 2026-01: 원 DB 의 새 계약 하나와, 2023 원계약(20230704800004)의 2026 정정 하나
    add_contract(main, "20260105800001", SAMSUNG_BIO, name="바이오의약품 위탁생산", counterparty="Novartis AG",
                 amount=300_000_000_000)
    add_contract(main, "20260120800002", SAMSUNG_BIO, name="의약품 위탁생산계약",
                 counterparty="Pfizer Ireland Pharmaceuticals", amount=950_000_000_000,
                 correction_of="20230704800004")
    gap = tmp_path / "gap.sqlite"
    add_contract(gap, "20260410800003", LS_ELECTRIC, name="초고압 변압기 공급", counterparty="한국전력공사",
                 amount=52_340_000_000)
    add_contract(gap, "20260413800004", LS_ELECTRIC, name="초고압 변압기 공급", counterparty="한국전력공사",
                 amount=55_000_000_000, correction_of="20260410800003")
    live = tmp_path / "live.sqlite"
    add_contract(live, "20261013800005", LS_ELECTRIC, name="배전반 공급", counterparty="Meta Platforms",
                 amount=120_000_000_000)
    # 같은 공시가 두 수집본에 다 있으면 앞 소스 값을 쓴다
    add_contract(live, "20260410800003", LS_ELECTRIC, name="다른 값", counterparty="다른 값", amount=1)
    return {"main": main, "extra": [gap, live], "tmp": tmp_path}


@pytest.fixture
def live_dart(sources):
    from xcheck.dataset.live import build_live_dart_db

    out = sources["tmp"] / "live" / "dart_2026.sqlite"
    build_live_dart_db(sources["main"], sources["extra"], out)
    return out


def test_combined_dart_db_has_every_contract_filing_once_with_the_first_source_winning(live_dart):
    con = sqlite3.connect(live_dart)
    rows = dict(con.execute("select rcept_no, counterparty from contract_events").fetchall())
    names = dict(con.execute("select corp_code, corp_name from companies").fetchall())
    con.close()
    assert {"20230704800004", "20260105800001", "20260410800003", "20260413800004", "20261013800005"} <= set(rows)
    assert rows["20260410800003"] == "한국전력공사"
    assert names["00105855"] == "엘에스일렉트릭"  # 기업 표는 원 DB 에서


# ---------- NAVER 가짜 응답 ----------

def naver_item(title: str, desc: str, pub: str, url: str, link: str | None = None) -> dict:
    """pub: 'Mon, 05 Jan 2026 10:00:00 +0900' 형식."""
    return {"title": title, "originallink": url, "link": link or url, "description": desc, "pubDate": pub}


class FakeNaver:
    """query(정확히 일치) → items. start>1 이면 빈 결과. 받은 요청을 기록한다. fail_first 개는 429."""

    def __init__(self, routes: dict[str, list[dict]] | None = None, fail_first: int = 0):
        self.routes, self.fail_first, self.requests = routes or {}, fail_first, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail_first:
            self.fail_first -= 1
            return httpx.Response(429, json={"error": {"errorCode": "429", "message": "호출 한도 초과"}})
        p = request.url.params
        items = self.routes.get(p["query"], []) if p.get("start", "1") == "1" else []
        return httpx.Response(200, json={"lastBuildDate": "", "total": len(items), "start": int(p.get("start", 1)),
                                         "display": len(items), "items": items})

    def client(self):
        from xcheck.news_api import NaverHubNewsClient
        return NaverHubNewsClient("id", "secret", transport=httpx.MockTransport(self))


@pytest.fixture
def live_events(live_dart):
    from xcheck.dataset.events import group_events
    return group_events(live_dart)[0]


def test_plan_searches_only_2026_events_with_company_name_variants_and_contract_keywords(live_events):
    from xcheck.dataset.live import plan_requests

    reqs = plan_requests(live_events)
    queries = {r.query for r in reqs}
    # 상장명·약칭 변형(엘에스일렉트릭 → LS일렉트릭, 삼성바이오로직스 → 삼성바이오)
    assert {"엘에스일렉트릭 공급계약", "LS일렉트릭 공급계약", "삼성바이오 공급계약"} <= queries
    # 공시별 구체 키워드: 상대방, 금액
    assert {"LS일렉트릭 한국전력공사", "엘에스일렉트릭 523억", "삼성바이오로직스 Novartis"} <= queries
    # 2026 정정이어도 2023 원계약 사건에 묶이면 live 대상이 아니다(그 상대방·금액으로 검색하지 않음)
    assert not any("9500억" in q for q in queries)
    assert {r.stock_code for r in reqs} == {"207940", "010120"}
    assert len({r.key for r in reqs}) == len(reqs)


def test_fetch_is_a_dry_run_by_default_and_a_rerun_makes_no_new_calls(live_events, tmp_path):
    from xcheck.dataset.live import fetch_requests, plan_requests

    reqs = plan_requests(live_events)
    news_db = tmp_path / "live" / "naver_news.sqlite"
    fake = FakeNaver()
    dry = fetch_requests(reqs, news_db, client=fake.client(), send=False)
    assert fake.requests == []
    assert dry == {"planned": len(reqs), "cached": 0, "to_send": len(reqs), "sent": 0}

    sent = fetch_requests(reqs, news_db, client=fake.client(), send=True, delay=0)
    assert sent["sent"] == len(reqs) == len(fake.requests)
    again = fetch_requests(reqs, news_db, client=fake.client(), send=True, delay=0)
    assert again == {"planned": len(reqs), "cached": len(reqs), "to_send": 0, "sent": 0}
    assert len(fake.requests) == len(reqs)


ROUTES = {
    "삼성바이오로직스 Novartis": [
        naver_item("<b>삼성바이오</b>, 노바티스와 3000억 위탁생산 <b>계약</b>",
                   "<b>삼성바이오로직스</b>는 5일 노바티스와 3000억원 규모 위탁생산 계약을 맺었다고 공시했다.",
                   "Tue, 06 Jan 2026 09:10:00 +0900", "https://news.example.com/a/1", "https://n.news.naver.com/1"),
        # 계약 키워드 없음 → 연결 안 함
        naver_item("삼성바이오로직스 주가 급등", "삼성바이오로직스 주가가 5% 올랐다.",
                   "Mon, 05 Jan 2026 15:00:00 +0900", "https://news.example.com/a/2"),
        # UTC 로 01-08 이지만 KST 로 01-09 00:30 → 창(01-05~01-08) 밖
        naver_item("삼성바이오 수주 이어져", "삼성바이오로직스가 수주를 이어갔다.",
                   "Thu, 08 Jan 2026 15:30:00 +0000", "https://news.example.com/a/3"),
    ],
    "LS일렉트릭 한국전력공사": [
        naver_item("LS일렉트릭, 한전과 523억 변압기 <b>공급계약</b>", "LS일렉트릭이 한국전력공사와 계약했다.",
                   "Fri, 10 Apr 2026 17:00:00 +0900", "", "https://n.news.naver.com/4"),
        naver_item("LS ELECTRIC, 변압기 공급계약 금액 550억으로 정정", "LS ELECTRIC 은 13일 정정 공시를 냈다.",
                   "Thu, 16 Apr 2026 08:00:00 +0900", "https://news.example.com/a/5"),
        # 다른 기업 기사 → 기업 이름이 없으니 연결 안 함
        naver_item("효성중공업, 변압기 수주", "효성중공업이 한전 변압기를 수주했다.",
                   "Fri, 10 Apr 2026 18:00:00 +0900", "https://news.example.com/a/6"),
        # 02 규칙(계약 키워드)은 통과하지만 이 계약의 금액·상대방이 없다 → live 에서는 빼기
        naver_item("LS일렉트릭, 美 데이터센터 수주 기대감에 강세", "LS일렉트릭 주가가 수주 기대감에 올랐다.",
                   "Sat, 11 Apr 2026 08:00:00 +0900", "https://news.example.com/a/8"),
        # 같은 계약 기사가 여러 매체에 → 공시일마다 제목이 다른 앞선 기사 3건만
        naver_item("LS일렉트릭, 한전과 523억 변압기 <b>공급계약</b>", "같은 제목 다른 매체.",
                   "Fri, 10 Apr 2026 18:00:00 +0900", "https://news.example.com/a/12"),
        naver_item("LS일렉트릭 523억 수주", "LS일렉트릭이 한전 변압기를 수주했다.",
                   "Sat, 11 Apr 2026 09:00:00 +0900", "https://news.example.com/a/9"),
        naver_item("LS일렉트릭, 한국전력공사 변압기 계약", "계약금액은 523억원이다. LS일렉트릭 발표.",
                   "Sat, 11 Apr 2026 10:00:00 +0900", "https://news.example.com/a/10"),
        naver_item("LS일렉트릭, 523억 규모 변압기 공급", "LS일렉트릭 공급 계약.",
                   "Sun, 12 Apr 2026 10:00:00 +0900", "https://news.example.com/a/11"),
    ],
    # 2023 원계약의 2026 정정 기사 → 2023 사건에 붙고 live 에는 들어가지 않는다
    "삼성바이오 공급계약": [
        naver_item("삼성바이오, 화이자 공급계약 금액 정정", "삼성바이오로직스가 계약 금액을 정정했다.",
                   "Wed, 21 Jan 2026 10:00:00 +0900", "https://news.example.com/a/7"),
    ],
}


@pytest.fixture
def built(live_dart, live_events, tmp_path):
    from xcheck.dataset.live import build_live, fetch_requests, index_responses, plan_requests

    news_db = tmp_path / "live" / "naver_news.sqlite"
    fetch_requests(plan_requests(live_events), news_db, client=FakeNaver(ROUTES).client(), send=True, delay=0)
    index_responses(live_events, news_db)
    return {"ds": build_live(dart_db=live_dart, news_db=news_db), "news_db": news_db, "dart_db": live_dart}


def test_live_split_is_2026_events_with_articles_linked_by_the_02_rules(built):
    ds = built["ds"]
    live = {e.event_id: e for e in ds.split("live")}
    assert set(live) == {"EV20260105800001", "EV20260410800003"}  # 10월 Meta 계약은 기사 없음 → 제외

    bio = live["EV20260105800001"]
    assert [a.url for a in bio.articles] == ["https://news.example.com/a/1"]
    assert bio.articles[0].published_at == "2026-01-06T09:10:00+09:00"
    # 같은 사건의 정정(04-13) 기준 +3일 기사도 붙는다. originallink 가 비면 네이버 link
    ls = live["EV20260410800003"]
    assert "https://news.example.com/a/5" in [a.url for a in ls.articles]
    assert "https://n.news.naver.com/4" in [a.url for a in ls.articles]

    old = next(e for e in ds.events if "20260120800002" in {d.rcept_no for d in e.disclosures})
    assert old.start_date < "20260101" and old.split is None
    assert [a.url for a in old.articles] == ["https://news.example.com/a/7"]


def test_live_keeps_articles_naming_this_contracts_amount_or_counterparty_three_distinct_titles_per_filing_day(
        built):
    ls = next(e for e in built["ds"].split("live") if e.event_id == "EV20260410800003")
    # 04-10 공시 몫: 금액·상대방이 나온 기사 중 제목이 다른 앞선 3건(a/12 는 a/4 와 같은 제목, a/11 은 4번째)
    # 04-13 정정 몫: 정정 금액 550억이 나온 a/5. a/8 은 계약 키워드만 있고 이 계약 언급이 없어 빠진다
    assert [a.url for a in ls.articles] == ["https://n.news.naver.com/4", "https://news.example.com/a/9",
                                            "https://news.example.com/a/10", "https://news.example.com/a/5"]


def test_article_text_for_engine_and_judge_is_title_plus_naver_description_only(built):
    from xcheck.label import to_article

    bio = next(e for e in built["ds"].split("live") if e.event_id == "EV20260105800001")
    art = to_article(bio.articles[0])
    assert art.title == "삼성바이오, 노바티스와 3000억 위탁생산 계약"
    assert art.text == "삼성바이오로직스는 5일 노바티스와 3000억원 규모 위탁생산 계약을 맺었다고 공시했다."
    assert art.stock_code == "207940"


def test_linked_articles_are_stored_with_links_kst_time_and_the_query_that_found_them(built):
    from xcheck.dataset.live import write_live_articles

    write_live_articles(built["ds"], built["news_db"])
    con = sqlite3.connect(built["news_db"])
    rows = con.execute("select event_id, url, link, originallink, title, description, published_at, query"
                       " from live_articles order by event_id, published_at").fetchall()
    con.close()
    assert rows[0] == ("EV20260105800001", "https://news.example.com/a/1", "https://n.news.naver.com/1",
                       "https://news.example.com/a/1", "삼성바이오, 노바티스와 3000억 위탁생산 계약",
                       "삼성바이오로직스는 5일 노바티스와 3000억원 규모 위탁생산 계약을 맺었다고 공시했다.",
                       "2026-01-06T09:10:00+09:00", "삼성바이오로직스 Novartis")
    assert len(rows) == 5


def test_building_without_cached_responses_refuses_instead_of_calling_naver(live_events, tmp_path):
    from xcheck.dataset.live import LiveCacheMissing, index_responses

    with pytest.raises(LiveCacheMissing):
        index_responses(live_events, tmp_path / "empty.sqlite")


def write_main_manifest(path: Path, test_events: list[str]) -> Path:
    """학습·dev·테스트 manifest 모양만 흉내 낸 파일(겹침 검사가 읽는 splits.<name>.events)."""
    path.write_text(json.dumps({"splits": {"train": {"events": ["EV20230302800001"]}, "dev": {"events": []},
                                           "test": {"events": test_events}}}), encoding="utf-8")
    return path


def test_frozen_live_manifest_lets_load_split_return_the_live_events(built, tmp_path):
    from xcheck.dataset import load_split
    from xcheck.dataset.live import freeze_live_manifest

    main = write_main_manifest(tmp_path / "manifest.json", ["EV20240701900001"])
    path = freeze_live_manifest(built["ds"], tmp_path / "live_manifest.json", main_manifest_path=main)
    m = json.loads(path.read_text(encoding="utf-8"))
    assert set(m["splits"]) == {"live"}  # 학습·dev·테스트 manifest 와 따로
    assert m["splits"]["live"]["events"] == ["EV20260105800001", "EV20260410800003"]

    got = load_split("live", dart_db=built["dart_db"], news_db=built["news_db"], manifest_path=path)
    assert [e.event_id for e in got] == ["EV20260105800001", "EV20260410800003"]
    assert {e.split for e in got} == {"live"}


def test_live_events_overlapping_the_train_dev_test_manifest_are_refused(built, tmp_path):
    from xcheck.dataset import ManifestError
    from xcheck.dataset.live import freeze_live_manifest

    main = write_main_manifest(tmp_path / "manifest.json", ["EV20260410800003"])
    with pytest.raises(ManifestError, match="겹"):
        freeze_live_manifest(built["ds"], tmp_path / "live_manifest.json", main_manifest_path=main)


def test_load_split_live_refuses_when_rebuilt_articles_differ_from_the_frozen_manifest(built, tmp_path):
    from xcheck.dataset import ManifestError, load_split
    from xcheck.dataset.live import freeze_live_manifest

    main = write_main_manifest(tmp_path / "manifest.json", [])
    path = freeze_live_manifest(built["ds"], tmp_path / "live_manifest.json", main_manifest_path=main)
    con = sqlite3.connect(built["news_db"])
    con.execute("delete from news where url='https://news.example.com/a/5'")
    con.commit()
    con.close()
    with pytest.raises(ManifestError):
        load_split("live", dart_db=built["dart_db"], news_db=built["news_db"], manifest_path=path)


# ---------- 동결 분할은 선별 파서가 바뀌어도 그대로 (ticket 19) ----------

def _articles(events):
    return {(e.event_id, a.url) for e in events for a in e.articles}


def _amount_parser_changed(monkeypatch):
    """선별(mentions_contract)이 쓰는 엔진 금액 파서가 바뀐 상황: 어떤 금액도 못 읽는다."""
    import xcheck.verify.amounts
    monkeypatch.setattr(xcheck.verify.amounts, "parse_amount", lambda text: None)


def test_frozen_live_split_keeps_its_articles_when_the_shared_amount_parser_changes(built, tmp_path, monkeypatch):
    from xcheck.dataset import load_split
    from xcheck.dataset.live import freeze_live_manifest

    main = write_main_manifest(tmp_path / "manifest.json", [])
    path = freeze_live_manifest(built["ds"], tmp_path / "live_manifest.json", main_manifest_path=main)
    frozen_articles = _articles(built["ds"].split("live"))
    assert len(frozen_articles) == 5

    _amount_parser_changed(monkeypatch)

    got = load_split("live", dart_db=built["dart_db"], news_db=built["news_db"], manifest_path=path)
    assert _articles(got) == frozen_articles


def _freeze_without_selection(ds, path):
    """선별 목록이 없는 예전(ticket 13) 형식 live manifest."""
    from xcheck.dataset.live import live_rules
    from xcheck.dataset.manifest import build_manifest, write_frozen

    return write_frozen(build_manifest(ds, live_rules(), splits=("live",)), path)


def test_old_live_manifest_is_recovered_by_pinning_the_labelled_article_list(built, tmp_path, monkeypatch):
    from xcheck.dataset import ManifestError, load_split
    from xcheck.dataset.live import pin_live_selection

    path = _freeze_without_selection(built["ds"], tmp_path / "live_manifest.json")
    labelled = sorted(_articles(built["ds"].split("live")))  # 동결 당시 기사로 라벨을 붙였다
    _amount_parser_changed(monkeypatch)
    paths = dict(dart_db=built["dart_db"], news_db=built["news_db"], manifest_path=path)
    with pytest.raises(ManifestError):  # 파서가 바뀌어 다시 고른 기사가 동결본과 다르다
        load_split("live", **paths)

    pin_live_selection(labelled, **paths)

    got = load_split("live", **paths)
    assert _articles(got) == set(labelled)
    m = json.loads(path.read_text(encoding="utf-8"))
    assert m["splits"]["live"]["selection"] == [list(x) for x in labelled]


def test_pinning_a_list_that_differs_from_the_frozen_split_is_refused_and_leaves_the_manifest(built, tmp_path):
    from xcheck.dataset import ManifestError
    from xcheck.dataset.live import pin_live_selection

    path = _freeze_without_selection(built["ds"], tmp_path / "live_manifest.json")
    before = path.read_text(encoding="utf-8")
    labelled = sorted(_articles(built["ds"].split("live")))

    with pytest.raises(ManifestError, match="동결"):
        pin_live_selection(labelled[:-1], dart_db=built["dart_db"], news_db=built["news_db"], manifest_path=path)
    assert path.read_text(encoding="utf-8") == before


# ---------- CLI ----------

@pytest.fixture
def cli_paths(sources, tmp_path, monkeypatch):
    fake = FakeNaver(ROUTES)
    from xcheck.news_api import NaverHubNewsClient
    monkeypatch.setattr(NaverHubNewsClient, "from_env", classmethod(lambda cls: fake.client()))
    live_dir = tmp_path / "live"
    p = {"live_dart": live_dir / "dart_2026.sqlite", "news_db": live_dir / "naver_news.sqlite",
         "manifest": tmp_path / "live_manifest.json",
         "main_manifest": write_main_manifest(tmp_path / "manifest.json", [])}
    args = ["dataset", "live-build", "--main-db", str(sources["main"]),
            *[a for x in sources["extra"] for a in ("--extra-db", str(x))],
            "--live-dart-db", str(p["live_dart"]), "--news-db", str(p["news_db"]),
            "--manifest", str(p["manifest"]), "--main-manifest", str(p["main_manifest"]), "--delay", "0"]
    return {**p, "fake": fake, "args": args, "tmp": tmp_path}


def test_cli_live_build_is_a_dry_run_that_prints_the_planned_query_count(cli_paths, capsys):
    from xcheck.cli import main
    from xcheck.dataset.events import group_events
    from xcheck.dataset.live import plan_requests

    assert main(cli_paths["args"]) == 0
    out = capsys.readouterr().out
    n = len(plan_requests(group_events(cli_paths["live_dart"])[0]))
    assert f"검색 요청 {n}건" in out and "dry-run" in out
    assert cli_paths["fake"].requests == []
    assert not cli_paths["manifest"].exists()


def test_cli_live_build_send_freezes_and_a_rerun_makes_no_new_calls(cli_paths, capsys):
    from xcheck.cli import main

    assert main(cli_paths["args"] + ["--send", "--freeze"]) == 0
    out = capsys.readouterr().out
    sent = len(cli_paths["fake"].requests)
    assert sent > 0
    assert "live 사건 2" in out and "기사 5" in out and "설명 길이" in out
    frozen = cli_paths["manifest"].read_text(encoding="utf-8")

    assert main(cli_paths["args"] + ["--send", "--freeze"]) == 0
    assert len(cli_paths["fake"].requests) == sent  # 캐시에서만 읽음
    assert cli_paths["manifest"].read_text(encoding="utf-8") == frozen
    assert "보낼 0" in capsys.readouterr().out


def test_label_and_eval_take_the_live_split_as_a_dry_run_without_the_test_access_lock(cli_paths, capsys,
                                                                                    monkeypatch):
    from xcheck.cli import main

    monkeypatch.setenv("XCHECK_LLM_OFFLINE", "1")
    assert main(cli_paths["args"] + ["--send", "--freeze"]) == 0
    capsys.readouterr()
    paths = ["--dart-db", str(cli_paths["live_dart"]), "--news-db", str(cli_paths["news_db"]),
             "--manifest", str(cli_paths["manifest"])]
    assert main(["label", "--split", "live", *paths]) == 0
    assert "[dry-run] live: 사건 2 · 기사 5" in capsys.readouterr().out

    access = cli_paths["tmp"] / "test_access.jsonl"
    assert main(["eval", "--split", "live", *paths, "--labels", str(cli_paths["tmp"] / "labels"),
                 "--access-log", str(access)]) == 0
    out = capsys.readouterr().out
    assert "[dry-run] live: 사건 2 · 기사 5" in out and "테스트 접근" not in out
    assert not access.exists()


def test_rate_limited_calls_are_retried_and_then_cached(live_events, tmp_path):
    from xcheck.dataset.live import fetch_requests, plan_requests

    reqs = plan_requests(live_events)[:1]
    fake = FakeNaver(fail_first=2)
    got = fetch_requests(reqs, tmp_path / "n.sqlite", client=fake.client(), send=True, delay=0, backoff=0)
    assert got["sent"] == 1 and len(fake.requests) == 3

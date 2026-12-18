"""기업별 실시간 분석 03: 공시 카드마다 NAVER 기사(공시일 0~+3일, 카드당 5건) → 튜닝한 엔진 판정 → 판정 캐시.
analyze_company 경계만 부른다. OpenDART 는 test_analyze 의 녹화 응답 가짜, NAVER 는 가짜 응답(test_live.FakeNaver),
LLM 은 기사 속 금액을 계약금액 주장으로 돌려주는 가짜(호출 수·비용 로그를 남김). 캐시는 임시 데이터 폴더의 실제 sqlite."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest

from test_analyze import AS_OF, SHI_CORP, FakeDart, paths  # noqa: F401 (픽스처)
from test_live import FakeNaver, naver_item
from xcheck.verify import engine
from xcheck.verify import verify
from xcheck.verify.disclosures import DartStore
from xcheck.web import analyze as az
from xcheck.web.runtime import Clients

LNG = "20261002800245"   # LNG운반선 2척, 아시아 지역 선주, 6722억 (10-02)
VLGC = "20260930800054"  # VLGC 2척, 버뮤다 지역 선주, 3074억 (09-30)
OUTLETS = ["가경제", "나일보", "다뉴스", "라신문", "마투데이", "바헤럴드", "사타임즈"]


def lng_items():
    """LNG 계약 기사 7건(제목이 다름, 10-02 09시부터 한 시간 간격)."""
    return [naver_item(f"삼성중공업, LNG운반선 2척 6722억 수주 [{o}]",
                       "삼성중공업이 아시아 지역 선주와 6722억원 규모 LNG운반선 2척 공급계약을 체결했다.",
                       f"Fri, 02 Oct 2026 {9 + i:02d}:00:00 +0900", f"http://news/lng-{i}")
            for i, o in enumerate(OUTLETS)]


NOISE = [
    naver_item("삼성중공업 주가 3% 상승", "삼성중공업 주가가 올랐다.",  # 계약 키워드 없음
               "Fri, 02 Oct 2026 15:00:00 +0900", "http://news/price"),
    naver_item("삼성중공업, 해양플랜트 1조5000억 수주 기대", "삼성중공업이 1조5000억원 규모 해양플랜트 수주를 기대한다.",
               "Sat, 03 Oct 2026 10:00:00 +0900", "http://news/other-contract"),  # 이 회사 공시와 다른 계약
    naver_item("삼성중공업 6722억 LNG선 수주 후속 효과", "삼성중공업이 6722억원 규모 LNG운반선 수주 이후 주목받는다.",
               "Sat, 10 Oct 2026 10:00:00 +0900", "http://news/late"),  # 공시일 +3일 밖
    naver_item("삼성SDI, 6722억 배터리 공급계약", "삼성SDI가 6722억원 규모 공급계약을 맺었다.",
               "Fri, 02 Oct 2026 11:30:00 +0900", "http://news/sdi"),  # 다른 회사
]
VLGC_ITEM = naver_item("삼성중공업, VLGC 2척 3074억원 수주", "삼성중공업이 3074억원 규모 VLGC 2척 공급계약을 맺었다.",
                       "Wed, 30 Sep 2026 16:00:00 +0900", "http://news/vlgc")
ROUTES = {"삼성중공업 수주": [*lng_items(), *NOISE], "삼성중공업 6722억": lng_items()[:2], "삼성중공업 공급계약": [VLGC_ITEM]}
JUDGED = 6  # LNG 5건(상한) + VLGC 1건


@pytest.fixture(autouse=True)
def _no_delay(monkeypatch):
    from xcheck.web import article_search
    monkeypatch.setattr(article_search, "NAVER_DELAY", 0)


class FakeEngineLLM:
    """엔진의 추출 호출에 기사 속 첫 'N억원'을 계약금액 주장으로 돌려준다. 호출마다 비용 로그 한 줄."""

    COST = 0.004

    def __init__(self, log_path: Path, fail_on: str | None = None):
        self.log_path, self.fail_on, self.calls = Path(log_path), fail_on, []
        self.tag: str | None = None  # xcheck.llm.LLM 처럼: 있으면 로그 줄마다 기록

    def json(self, *, purpose, user, **kw):
        self.calls.append(purpose)
        if self.fail_on and self.fail_on in user:
            raise RuntimeError("LLM down")
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"purpose": purpose, "cost_usd": self.COST, **({"tag": self.tag} if self.tag else {})})
                    + "\n")
        assert purpose == "extract_claims", purpose
        m = re.search(r"\d[\d,]*(?:조\s*\d*)?억원", user.split("기사:", 1)[1])
        return {"company": "삼성중공업",
                "claims": [{"field": "계약금액", "span": m.group(0), "kind": "사실"}] if m else []}


class NoLLM:
    def json(self, **kw):
        raise AssertionError("캐시가 있으면 LLM 을 부르지 않아야 한다")


@pytest.fixture
def world(paths, dart_client, tmp_path):  # noqa: F811
    return {"paths": paths, "dart": FakeDart(dart_client), "naver": FakeNaver(ROUTES),
            "llm": FakeEngineLLM(tmp_path / "llm_log.jsonl")}


def ask(world, *, llm="default", naver="default", progress=None, as_of=AS_OF, allow=None):
    llm = world["llm"] if llm == "default" else llm
    naver = world["naver"].client() if naver == "default" else naver
    clients = Clients(dart=lambda: world["dart"], naver=lambda: naver, llm=lambda: llm)
    kw = {"allow": allow} if allow else {}
    return az.analyze_company("삼성중공업", as_of, progress, data_dir=world["paths"].data_dir, clients=clients, **kw)


def card(res, rcept_no):
    return next(c for c in res.to_json()["filings"] if c["rcept_no"] == rcept_no)


def engine_judgment(article):
    return next(j for j in article["judgments"] if j["source"] == "engine")


# ---------- 기사 찾기 ----------

def test_each_card_gets_at_most_five_contract_articles_in_the_filing_window(world):
    res = ask(world)

    lng = card(res, LNG)["articles"]
    assert len(lng) == 5
    assert [a["url"] for a in lng] == [f"http://news/lng-{i}" for i in range(5)]  # 공시일에 가까운(이른) 기사부터
    assert [a["url"] for a in card(res, VLGC)["articles"]] == ["http://news/vlgc"]
    every = {a["url"] for c in res.to_json()["filings"] for a in c["articles"]}
    assert not every & {"http://news/price", "http://news/other-contract", "http://news/late", "http://news/sdi"}
    assert res.to_json()["articles"]["found"] == JUDGED
    a = lng[0]
    assert a["title"].startswith("삼성중공업, LNG운반선") and a["published_at"].startswith("2026-10-02T09:00")
    assert a["as_of"] == "2026-10-02" and a["url"] == "http://news/lng-0"


# ---------- 판정 ----------

def test_verdicts_are_the_engine_output_with_source_and_no_evidence_after_the_article_date(world, tmp_path):
    res = ask(world)

    a = card(res, LNG)["articles"][0]
    j = engine_judgment(a)
    assert j["source_label"] == "엔진" and j["engine_version"] == engine.ENGINE_VERSION and j["cached"] is False
    assert [v["label"] for v in j["verdicts"]] == ["일치"]
    v = j["verdicts"][0]
    assert v["claim"]["span"] == "6722억원" and v["evidence"][0]["rcept_no"] == LNG
    assert v["evidence"][0]["url"].endswith(f"rcpNo={LNG}")  # 근거 공시 DART 링크
    assert {"corrected_after", "later_corrections", "reason"} <= v.keys()  # 사후 정정 표시가 그대로 실린다
    assert all(e["rcept_dt"] <= a["as_of"] for c in res.to_json()["filings"] for art in c["articles"]
               for vv in engine_judgment(art)["verdicts"] for e in vv["evidence"])

    # 형식이 엔진과 같다: 같은 기사·기준일로 엔진을 직접 부른 결과와 같다
    direct = verify({"title": a["title"], "text": a["description"], "stock_code": "010140"}, a["as_of"],
                    store=DartStore(world["paths"].dart_db), llm=FakeEngineLLM(tmp_path / "direct.jsonl"))
    strip = lambda vs: [{**x, "evidence": [{k: e[k] for k in e if k != "url"} for e in x["evidence"]],  # noqa: E731
                         "claim": {k: x["claim"][k] for k in x["claim"] if k not in ("id", "article_id")}} for x in vs]
    assert strip(j["verdicts"]) == strip([d.model_dump(mode="json") for d in direct])


def test_cost_and_judged_counts_are_reported(world):
    res = ask(world).to_json()

    assert res["articles"] == {"found": JUDGED, "judged": JUDGED, "cached": 0, "skipped": 0, "failed": 0,
                               "unjudged": 0}
    assert res["skipped_articles"] == 0
    assert res["cost_usd"] == pytest.approx(JUDGED * FakeEngineLLM.COST)


def test_asking_again_uses_the_cache_on_disk_and_calls_no_llm(world):
    first = ask(world)
    assert len(world["llm"].calls) == JUDGED

    again = ask(world, llm=NoLLM())  # 새 클라이언트·새 호출: 메모리 아닌 데이터 폴더의 sqlite 에서 꺼낸다

    assert (world["paths"].data_dir / "live" / "verdict_cache.sqlite").exists()
    a = card(again, LNG)["articles"][0]
    j = engine_judgment(a)
    assert j["cached"] is True and [v["label"] for v in j["verdicts"]] == ["일치"]
    assert j["verdicts"] == engine_judgment(card(first, LNG)["articles"][0])["verdicts"]
    assert j["cost_usd"] == pytest.approx(FakeEngineLLM.COST) and j["judged_at"]
    assert again.to_json()["articles"]["cached"] == JUDGED and again.to_json()["cost_usd"] == 0


def test_bumping_the_engine_version_judges_again(world, monkeypatch):
    ask(world)
    monkeypatch.setattr(engine, "ENGINE_VERSION", "engine-next")

    res = ask(world)

    assert len(world["llm"].calls) == 2 * JUDGED
    j = engine_judgment(card(res, LNG)["articles"][0])
    assert j["engine_version"] == "engine-next" and j["cached"] is False


def test_the_same_article_is_judged_separately_for_each_company(tmp_path, monkeypatch):
    """한 기사가 두 회사를 다루면(예: 공급사와 고객사) 회사마다 따로 판정·캐시한다 — 키는 (URL, 종목코드, 엔진 버전)."""
    from xcheck.web.article_search import FoundArticle
    from xcheck.web.verdicts import VerdictCache, judge_articles

    seen = []
    monkeypatch.setattr(engine, "verify", lambda article, as_of, **kw: seen.append(article["stock_code"]) or [])
    item = FoundArticle("http://news/both", "삼성중공업·HD현대 수주", "두 회사", "2026-10-02T09:00:00+09:00",
                        "http://news/both", "q")
    cache = VerdictCache(tmp_path / "verdict_cache.sqlite")

    for stock in ("010140", "267250", "010140"):
        judge_articles([item], stock_code=stock, llm=object(), store=None, cache=cache)

    assert seen == ["010140", "267250"]  # 세 번째(삼성중공업 다시)는 캐시
    assert cache.get(item.url, "267250", engine.ENGINE_VERSION) is not None


def test_repeat_question_within_six_hours_reuses_the_article_search(world):
    from datetime import datetime, timedelta

    from xcheck.timeutil import KST

    now = [datetime(2026, 11, 13, 9, 0, tzinfo=KST)]
    clients = Clients(dart=lambda: world["dart"], naver=lambda: world["naver"].client(), llm=lambda: world["llm"])

    def again():
        return az.analyze_company("삼성중공업", AS_OF, data_dir=world["paths"].data_dir, clients=clients,
                                  clock=lambda: now[0]).to_json()

    first = again()
    searched = len(world["naver"].requests)
    assert searched > 0

    now[0] += timedelta(hours=5, minutes=59)
    second = again()
    assert len(world["naver"].requests) == searched  # 6시간 안: NAVER 를 부르지 않는다
    urls = lambda r: [[a["url"] for a in c["articles"]] for c in r["filings"]]  # noqa: E731
    assert urls(second) == urls(first) and second["articles"]["cached"] == JUDGED

    now[0] += timedelta(minutes=2)
    again()
    assert len(world["naver"].requests) == 2 * searched  # 6시간이 지나면 다시 찾는다


def test_llm_tag_uses_the_injected_clock(world):
    from datetime import datetime

    from xcheck.timeutil import KST

    clients = Clients(dart=lambda: world["dart"], naver=lambda: world["naver"].client(), llm=lambda: world["llm"])
    az.analyze_company("삼성중공업", AS_OF, data_dir=world["paths"].data_dir, clients=clients,
                       clock=lambda: datetime(2031, 1, 2, 3, 4, 5, tzinfo=KST))

    assert world["llm"].tag.startswith("live-analysis:010140:2031-01-02T03:04:05+09:00:")


def _ask_twice_within_six_hours(world):
    from datetime import datetime, timedelta

    from xcheck.timeutil import KST

    now = [datetime(2026, 11, 13, 9, 0, tzinfo=KST)]
    clients = Clients(dart=lambda: world["dart"], naver=lambda: world["naver"].client(), llm=lambda: world["llm"])
    az.analyze_company("삼성중공업", AS_OF, data_dir=world["paths"].data_dir, clients=clients, clock=lambda: now[0])
    first = len(world["naver"].requests)
    now[0] += timedelta(hours=1)
    az.analyze_company("삼성중공업", AS_OF, data_dir=world["paths"].data_dir, clients=clients, clock=lambda: now[0])
    return first, len(world["naver"].requests)


def test_search_with_no_articles_is_not_cached(world):
    world["naver"] = FakeNaver({})
    first, total = _ask_twice_within_six_hours(world)
    assert first > 0 and total == 2 * first  # 빈 결과는 다시 찾는다


def test_search_that_needed_retries_is_not_cached(world):
    world["naver"] = FakeNaver(ROUTES, fail_first=1)  # 첫 요청 429 → 재시도
    first, total = _ask_twice_within_six_hours(world)
    assert total > first


def test_search_cache_prunes_expired_rows_and_has_no_stock_code_column(tmp_path):
    import sqlite3
    from datetime import datetime, timedelta

    from xcheck.timeutil import KST
    from xcheck.web.article_search import SEARCH_TTL, ArticleSearchCache, FoundArticle

    art = FoundArticle("http://a", "t", "d", "2026-11-13T09:00:00+09:00", "http://a", "q")
    t0 = datetime(2026, 11, 13, 9, 0, tzinfo=KST)
    cache = ArticleSearchCache(tmp_path / "c.sqlite")
    cache.put("old", [[art]], t0)
    cache.put("new", [[art]], t0 + SEARCH_TTL + timedelta(seconds=1))
    with sqlite3.connect(tmp_path / "c.sqlite") as con:
        assert [r[0] for r in con.execute("select key from searches")] == ["new"]
        assert "stock_code" not in [r[1] for r in con.execute("pragma table_info(searches)")]


def test_search_cache_with_the_old_table_shape_starts_over(tmp_path):
    import sqlite3
    from datetime import datetime

    from xcheck.timeutil import KST
    from xcheck.web.article_search import ArticleSearchCache, FoundArticle

    with sqlite3.connect(tmp_path / "c.sqlite") as con:
        con.execute("create table searches(key TEXT PRIMARY KEY, stock_code TEXT NOT NULL,"
                    " searched_at REAL NOT NULL, picked TEXT NOT NULL)")
    cache = ArticleSearchCache(tmp_path / "c.sqlite")
    now = datetime(2026, 11, 13, 9, 0, tzinfo=KST)
    cache.put("k", [[FoundArticle("http://a", "t", "d", "2026-11-13T09:00:00+09:00", "http://a", "q")]], now)
    assert cache.get("k", now)[0][0].url == "http://a"


def test_one_failing_article_does_not_stop_the_others_and_is_not_cached(world, tmp_path):
    world["llm"] = FakeEngineLLM(tmp_path / "log.jsonl", fail_on="VLGC")

    res = ask(world)

    j = engine_judgment(card(res, VLGC)["articles"][0])
    assert j["status"] == "failed" and "LLM down" in j["error"] and j["verdicts"] == []
    assert res.to_json()["articles"]["failed"] == 1 and res.to_json()["articles"]["judged"] == JUDGED - 1
    world["llm"] = FakeEngineLLM(tmp_path / "log2.jsonl")
    assert engine_judgment(card(ask(world), VLGC)["articles"][0])["status"] == "judged"  # 다음 질문 때 다시 판정


def test_articles_are_judged_newest_first_through_the_budget_hook(world):
    seen = []

    def allow(item):  # 티켓 04 의 비용 장부가 들어갈 자리: 여기서는 앞의 3건만 허락
        seen.append(item.url)
        return len(seen) <= 3

    res = ask(world, allow=allow).to_json()

    assert seen[0] == "http://news/lng-4"  # 가장 늦은 기사부터
    assert res["articles"]["judged"] == 3 and res["skipped_articles"] == JUDGED - 3
    statuses = [engine_judgment(a)["status"] for c in res["filings"] for a in c["articles"]]
    assert statuses.count("skipped") == JUDGED - 3


# ---------- 키 없음 · 진행 ----------

def test_without_naver_key_filings_are_still_listed_and_the_article_step_is_skipped(world):
    res = ask(world, naver=None).to_json()

    assert len(res["filings"]) == 6 and all(c["articles"] == [] for c in res["filings"])
    assert "기사: NAVER_HUB_CLIENT_ID/SECRET 없음" in res["skipped"]
    assert world["llm"].calls == []


def test_without_anthropic_key_articles_are_listed_unjudged_and_cached_verdicts_still_show(world):
    res = ask(world, llm=None).to_json()
    assert "판정: ANTHROPIC_API_KEY 없음" in res["skipped"]
    assert {engine_judgment(a)["status"] for c in res["filings"] for a in c["articles"]} == {"unjudged"}
    assert res["articles"]["unjudged"] == JUDGED and res["cost_usd"] == 0

    ask(world)  # 키가 들어온 뒤 한 번 판정
    res = ask(world, llm=None).to_json()
    assert {engine_judgment(a)["status"] for c in res["filings"] for a in c["articles"]} == {"cached"}


def test_progress_reports_articles_then_verdicts_count(world):
    seen = []

    ask(world, progress=lambda stage, info: seen.append((stage, dict(info))))

    stages = [s for s, _ in seen]
    assert stages[:3] == ["company", "filings", "articles"] and set(stages[3:]) == {"verdicts"}
    assert seen[2][1]["articles"] == JUDGED
    assert [i["done"] for s, i in seen if s == "verdicts"] == list(range(1, JUDGED + 1))
    assert seen[-1][1] == {"done": JUDGED, "total": JUDGED, "judged": JUDGED, "cached": 0, "skipped": 0,
                           "failed": 0, "unjudged": 0}


def test_naver_failure_reports_the_articles_stage_with_the_filing_cards_so_far(world):
    from xcheck.news_api import NaverHubError

    class Broken:
        def search_raw(self, *a, **k):
            raise NaverHubError(401, "200", "Authentication Failed")

    with pytest.raises(az.AnalysisError) as e:
        ask(world, naver=Broken())
    assert e.value.stage == "articles" and "Authentication Failed" in e.value.message
    assert len(e.value.partial.filings) == 6  # 그때까지 나온 결과(공시 카드)


def test_job_error_keeps_the_partial_result(world):
    from xcheck.news_api import NaverHubError

    class Broken:
        def search_raw(self, *a, **k):
            raise NaverHubError(500, "", "boom")

    jobs = az.Jobs()
    clients = Clients(dart=lambda: world["dart"], naver=lambda: Broken(), llm=lambda: world["llm"])
    job, _joined = jobs.start_or_join(SHI_CORP, {}, lambda p: az.analyze_company(
        "삼성중공업", AS_OF, p, data_dir=world["paths"].data_dir, clients=clients))
    import time
    for _ in range(500):
        if job.status != "running":
            break
        time.sleep(0.01)
    assert job.status == "error" and job.error["stage"] == "articles"
    assert len(job.result["filings"]) == 6


def test_page_shows_engine_verdicts_on_cards():
    html = (Path(az.__file__).parent / "static" / "index.html").read_text(encoding="utf-8")
    assert "엔진" in html and "judgments" in html and "source_label" in html

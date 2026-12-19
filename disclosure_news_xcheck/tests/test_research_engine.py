"""종합 분석의 기존 대조 엔진 도구 (multi-agent-analysis 티켓 04). research() 경계에서 본다.

기사는 test_research 의 가짜 NAVER, 공시는 test_analyze 의 녹화 OpenDART(삼성중공업), LLM 은 대본 있는 가짜 클라이언트다.
"""
from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace

import httpx
import pytest

from test_analyze import FakeDart, paths  # noqa: F401 (픽스처)
from test_research import (AS_OF, DART_KEY, SHI, Clock, Script, World, api_error, article, say, status_error, tool,
                           use)
from xcheck.llm import LLM
from xcheck.research import Budget, Deps, EngineToolset, Report, Sentence, research
from xcheck.research.check import check_report
from xcheck.verify import engine, extract, narrative
from xcheck.verify.saved import VerdictCache, analysis_path, cache_path

LNG = "20261002800245"  # LNG운반선 2척, 아시아 지역 선주, 6,722억 (10-02)
URL = "https://news.example/lng"
AMOUNT = {"field": "계약금액", "span": "6722억원", "kind": "사실"}


class EngineScript(Script):
    """조사 대본 + 엔진 호출(주장 추출, 서술 판정)의 대본. 엔진 응답이 예외면 던진다."""

    def __init__(self, *turns, claims=(AMOUNT,), extracts=(), judgments=(), **kw):
        super().__init__(*turns, **kw)
        self.extracts = list(extracts) or [say(json.dumps({"company": "삼성중공업", "claims": list(claims)}))]
        self.judgments, self.engine_calls = list(judgments), []

    def create(self, **kw):
        kind = {extract.SYSTEM: "extract", narrative.SYSTEM: "judge"}.get(kw["system"])
        if kind is None:
            return super().create(**kw)
        self.engine_calls.append(kind)
        turn = (self.extracts.pop(0) if kind == "extract"
                else say(json.dumps({"judgments": self.judgments}, ensure_ascii=False)))
        keep, self.report = self.report, turn
        try:
            if isinstance(turn, Exception):
                raise turn
            return super().create(**kw)
        finally:
            self.report = keep


SEARCH = use(tool("search_news", query="삼성중공업 수주"))
CHECK = use(tool("check_contract_article", evidence_id="E1"))
SAVED = use(tool("read_saved_contract_checks"))


@pytest.fixture
def run(tmp_path, paths, dart_client):  # noqa: F811
    world = World()
    world.articles = [{**article("lng", "Fri, 02 Oct 2026 09:00:00 +0900",
                                 "삼성중공업이 아시아 지역 선주와 6722억원 규모 LNG운반선 2척 공급계약을 체결했다."),
                       "originallink": URL}]

    def _run(script, dart=None, as_of=AS_OF, **kw):
        llm = LLM(tmp_path / "cache", tmp_path / "calls.jsonl", _client=script)
        _run.dart = dart or FakeDart(dart_client)
        toolset = EngineToolset(world.toolset(), llm, _run.dart, paths.data_dir, clock=Clock(), sleep=lambda _: None)
        return research("수주는?", SHI, as_of, deps=Deps(llm, toolset, Clock(), lambda _: None), **kw)
    _run.world = world
    return _run


def checks(r):
    return [e for e in r.evidence if e.kind == "기사 대조 판정"]


def verdict(label="일치", rcept_no=LNG, rcept_dt="2026-10-02", **kw):
    return {"claim": {"field": "계약금액", "span": "6722억원"}, "label": label, "reason": "저장된 사유",
            "evidence": [{"rcept_no": rcept_no, "rcept_dt": rcept_dt, "field": "계약금액(원)", "value": 6.722e11}] if rcept_no else [],
            "later_corrections": [], **kw}


def judgment(source="engine", as_of="2026-10-02", verdicts=None, **kw):
    return {"source": source, "source_label": {"engine": "엔진", "opus": "이전 판정(Opus)"}[source], "as_of": as_of,
            "engine_version": engine.ENGINE_VERSION if source == "engine" else None,
            "status": "judged" if source == "engine" else "prior", "verdicts": verdicts or [verdict()], **kw}


def save_analysis(paths, *judgments, as_of="2026-10-09", url=URL):  # noqa: F811
    path = analysis_path(paths.data_dir, SHI.stock_code)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"as_of": as_of, "filings": [{"articles": [
        {"url": url, "title": "저장된 기사", "judgments": list(judgments)}]}]}, ensure_ascii=False), encoding="utf-8")


# --- 새 판정 ---

def test_fetched_article_is_judged_and_recorded_as_evidence(run):
    script = EngineScript(SEARCH, CHECK, say("메모 [E2]"))
    r = run(script)

    [ev] = checks(r)
    assert script.engine_calls == ["extract"] and r.report is not None
    assert (ev.date, ev.url, ev.source_id) == ("2026-10-02", URL, LNG)  # 기준일은 기사 날짜
    assert f"엔진({engine.ENGINE_VERSION})" in ev.content and "판정 기준일: 2026-10-02" in ev.content
    assert "계약금액 '6722억원': 일치" in ev.content and f"{LNG}(2026-10-02 접수)" in ev.content
    shown = json.loads(script.tool_results()[1][1])["checks"][0]
    assert shown["evidence_id"] == ev.id and shown["text"] == ev.content
    assert max(x[2] for x in run.dart.lists) == "20261002"  # 기사 날짜 뒤 공시는 받지도 않는다


def test_judging_cost_is_part_of_the_run(run, tmp_path):
    budget = Budget()
    r = run(EngineScript(SEARCH, CHECK, say("메모")), budget=budget)

    assert r.usage_by_agent()["대조 엔진"]["calls"] == 1
    assert r.cost_usd == pytest.approx(sum(c.cost_usd for c in r.calls)) == pytest.approx(5 * 0.003)
    assert budget.committed_usd == pytest.approx(r.cost_usd)
    log = [json.loads(x) for x in (tmp_path / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [x["purpose"] for x in log].count("extract_claims") == 1  # 비용 로그에 두 번 적지 않는다


def test_same_article_again_costs_nothing(run):
    first = run(EngineScript(SEARCH, CHECK, say("메모")))
    script = EngineScript(SEARCH, CHECK, say("메모"))
    again = run(script)
    assert script.engine_calls == [] and checks(again) == checks(first)


def test_undecidable_is_passed_on_as_is(run):
    claims = [{"field": "계약금액", "span": "6722억원", "kind": "전망·추정"}]
    [ev] = checks(run(EngineScript(SEARCH, CHECK, say("메모"), claims=claims)))
    assert "'6722억원': 판단불가(일치도 불일치도 아님)" in ev.content and "근거 공시: 없음" in ev.content
    assert ev.source_id == ""


def test_article_without_contract_claims_has_no_verdict(run):
    [ev] = checks(run(EngineScript(SEARCH, CHECK, say("메모"), claims=[])))
    assert "판정 없음" in ev.content


def test_both_engine_calls_go_through_the_budget(run):
    claims = [AMOUNT, {"field": "계약상대방", "span": "아시아 지역 선주", "kind": "사실"}]
    judged = {"claim_id": "", "label": "일치", "rcept_nos": [LNG], "other_rcept_nos": [],
              "disclosure_span": "아시아 지역 선주", "reason": "같은 표기."}
    from xcheck.verify.saved import article_id
    script = EngineScript(SEARCH, CHECK, say("메모"), claims=claims,
                          judgments=[{**judged, "claim_id": f"{article_id(URL)}#c2"}])
    r = run(script)
    assert script.engine_calls == ["extract", "judge"] and r.usage_by_agent()["대조 엔진"]["calls"] == 2
    assert "계약상대방 '아시아 지역 선주': 일치. 같은 표기. 근거" in checks(r)[0].content


@pytest.mark.parametrize("evidence_id", ["E9", "E2"])
def test_only_articles_fetched_in_this_run_are_judged(run, evidence_id):
    script = EngineScript(use(tool("search_news", query="수주"), tool("list_disclosures")),  # E1 기사, E2 공시 목록
                          use(tool("check_contract_article", evidence_id=evidence_id)), say("메모"))
    r = run(script)
    assert script.tool_results()[2][0] is True and script.engine_calls == [] and checks(r) == []


def test_no_verdict_when_filings_cannot_be_fetched(run):
    class Down:
        def list_filings(self, *a, **kw):
            raise httpx.ConnectError(f"https://x/?crtfc_key={DART_KEY}")

    script = EngineScript(SEARCH, CHECK, say("메모"))
    r = run(script, dart=Down())
    err, text = script.tool_results()[1]
    assert err and DART_KEY not in text and script.engine_calls == [] and checks(r) == []


def test_judging_leaves_no_unlinked_correction_in_the_shared_db(run, paths, dart_client):  # noqa: F811
    """정정의 원공시는 판정이 보는 기간(3일) 앞에 있다. 공유 DB 에 정정만 남으면 나중에 원공시를 받아도 이어지지 않는다."""
    from xcheck.dart_api.sync import CompanyRef, fetch_company_filings
    from xcheck.verify.disclosures import DartStore
    amended, original, filed = "20260728800579", "20250924800001", "20250924"

    class WithOriginal(FakeDart):
        """녹화한 목록에 없는 원공시(2025-09-24)를 더한다. 원문은 다른 체결 공시의 것을 쓴다."""

        def list_filings(self, corp_code, bgn_de, end_de, *a, **kw):
            rows = super().list_filings(corp_code, bgn_de, end_de, *a, **kw)
            return rows + [{"corp_code": corp_code, "corp_name": SHI.name, "report_nm": "단일판매ㆍ공급계약체결", "rcept_no": original,
                            "rcept_dt": filed, "flr_nm": SHI.name}] * (bgn_de <= filed <= end_de)

        def document(self, rcept_no):
            return super().document(LNG if rcept_no == original else rcept_no)

    script = EngineScript(SEARCH, CHECK, say("메모"), claims=[{**AMOUNT, "span": "6078억원"}])
    run.world.articles = [{**article("fix", "Tue, 28 Jul 2026 15:00:00 +0900", "삼성중공업이 6078억원으로 계약금액을 정정했다."),
                           "originallink": URL}]
    r = run(script, dart=WithOriginal(dart_client))
    assert script.engine_calls == ["extract"] and amended in checks(r)[0].content  # 판정에는 정정이 쓰인다
    fetch_company_filings(WithOriginal(dart_client), paths.dart_db, CompanyRef(SHI.corp_code, SHI.stock_code, SHI.name),
                          date(2025, 9, 1), date(2026, 11, 13), work_dir=paths.work)
    [f] = [f for f in DartStore(paths.dart_db).contract_filings(SHI.corp_code, date(2026, 7, 28), date(2026, 7, 28))
           if f.rcept_no == amended]
    assert f.orig_rcept_no == original
    assert not list((paths.data_dir / "live" / "refresh_work" / "research").iterdir())  # 사본은 지운다


# --- 예산 ---

def test_article_is_not_judged_when_the_worst_case_does_not_fit(run):
    class Big(EngineScript):  # 엔진 입력만 크다
        def count_tokens(self, **kw):
            return SimpleNamespace(input_tokens=60_000 if kw["system"] == extract.SYSTEM else 1000)

    script = Big(SEARCH, CHECK, say("메모"))
    budget = Budget(0.8)  # 조사 $0.40: 조사 호출은 되고 엔진 호출(최대 $0.39)은 안 된다
    r = run(script, budget=budget)
    assert script.engine_calls == [] and checks(r) == [] and "금액" in script.tool_results()[1][1]
    assert r.report is not None and budget.committed_usd == pytest.approx(r.cost_usd)


def test_rejected_engine_calls_are_retried_with_a_new_reservation(run):
    ok = say(json.dumps({"company": "삼성중공업", "claims": [AMOUNT]}))
    script = EngineScript(SEARCH, CHECK, say("메모"), extracts=[status_error(529), ok])
    r = run(script)
    assert script.engine_calls == ["extract"] * 2 and len(checks(r)) == 1 and r.unconfirmed_usd == 0
    assert all(o.get("max_retries") in (0, 1) for o in script.options)  # 1 은 무료 토큰 세기


@pytest.mark.parametrize("failure, unconfirmed", [(("refusal", []), False), (say('{"claims":', "max_tokens"), False),
                                                  (api_error(), True)])
def test_failed_engine_call_is_charged_and_gives_no_verdict(run, failure, unconfirmed):
    script = EngineScript(SEARCH, CHECK, say("메모"), extracts=[failure])
    r = run(script)
    assert script.tool_results()[1][0] is True and checks(r) == [] and r.report is not None
    assert (r.unconfirmed_usd > 0) is unconfirmed
    assert r.usage_by_agent().get("대조 엔진", {"cost_usd": 0})["cost_usd"] == (0 if unconfirmed else 0.003)


def test_refused_attempt_and_fallback_are_both_charged(run):
    class Fallback(EngineScript):
        def create(self, **kw):
            msg = super().create(**kw)
            if kw["system"] == extract.SYSTEM:
                row = {k: v for k, v in vars(msg.usage).items() if k != "iterations"}
                msg.usage.iterations = [SimpleNamespace(type="message", model="claude-sonnet-5-5", **row),
                                        SimpleNamespace(type="fallback_message", model="claude-sonnet-5", **row)]
            return msg

    r = run(Fallback(SEARCH, CHECK, say("메모")))
    assert r.usage_by_agent()["대조 엔진"]["cost_usd"] == pytest.approx(0.006)


def test_unpriceable_engine_model_is_not_called(run, monkeypatch):
    monkeypatch.setenv("XCHECK_MODEL_EXTRACT", "claude-unknown")
    script = EngineScript(SEARCH, CHECK, say("메모"))
    run(script)
    assert script.engine_calls == [] and "최대 비용" in script.tool_results()[1][1]


# --- 저장된 판정 ---

def put_cache(paths, as_of="2026-10-02", verdicts=None, version=None):  # noqa: F811
    VerdictCache(cache_path(paths.data_dir)).put(
        URL, SHI.stock_code, version or engine.ENGINE_VERSION, as_of=as_of, judged_at="x", cost_usd=0.004,
        verdicts=verdicts or [verdict("불일치")])


def test_saved_verdict_is_used_without_calling_the_llm(run, paths):  # noqa: F811
    put_cache(paths)
    script = EngineScript(SEARCH, CHECK, say("메모"))
    [ev] = checks(run(script))
    assert script.engine_calls == [] and run.dart.lists == [] and "불일치. 저장된 사유. 근거" in ev.content


def test_saved_analysis_is_read_with_each_source(run, paths):  # noqa: F811
    save_analysis(paths, judgment(), judgment("opus", verdicts=[verdict("판단불가", rcept_no=None)]),
                  judgment(status="skipped", verdicts=[]))
    script = EngineScript(SAVED, SEARCH, use(tool("check_contract_article", evidence_id="E3")), say("메모"))
    r = run(script)

    assert script.engine_calls == []
    assert [e.title for e in checks(r)][:2] == ["엔진 판정: 저장된 기사", "이전 판정(Opus) 판정: 저장된 기사"]
    assert "판단불가(일치도 불일치도 아님)" in checks(r)[1].content
    assert len(json.loads(script.tool_results()[2][1])["checks"]) == 2  # 기사 하나로 물어도 저장본을 쓴다


def test_analysis_saved_for_a_later_date_is_not_used(run, paths):  # noqa: F811
    save_analysis(paths, judgment(), as_of="2026-10-11")
    script = EngineScript(SAVED, SEARCH, CHECK, say("메모"))
    r = run(script)
    assert json.loads(script.tool_results()[0][1])["total"] == 0
    assert script.engine_calls == ["extract"] and "저장된 사유" not in checks(r)[0].content


@pytest.mark.parametrize("stale", [dict(as_of="2026-10-11"), dict(version="engine-old"),
                                   dict(verdicts=[verdict(rcept_dt="2026-10-11")])])
def test_unusable_saved_verdict_is_judged_again(run, paths, stale):  # noqa: F811
    put_cache(paths, **stale)
    script = EngineScript(SEARCH, CHECK, say("메모"))
    r = run(script)
    assert script.engine_calls == ["extract"] and "저장된 사유" not in checks(r)[0].content


def test_corrections_filed_after_as_of_are_not_revealed(run, paths, dart_client):  # noqa: F811
    from xcheck.dart_api.sync import CompanyRef, fetch_company_filings
    fetch_company_filings(FakeDart(dart_client), paths.dart_db, CompanyRef(SHI.corp_code, SHI.stock_code, SHI.name),
                          date(2026, 8, 1), date(2026, 11, 13), work_dir=paths.work)
    known, unknown = "20260914800075", "20261099800001"  # 9/14 공시, DB 에서 접수일을 확인할 수 없는 공시
    put_cache(paths, as_of="2026-09-11", verdicts=[
        verdict(rcept_no="20260911800485", rcept_dt="2026-09-11", corrected_after=True,
                later_corrections=[known, unknown])])
    script = lambda: EngineScript(SEARCH, CHECK, say("메모"))  # noqa: E731
    [ev] = checks(run(script()))
    assert f"판정 뒤 정정된 공시: {known}(2026-09-14 접수)" in ev.content and unknown not in ev.content

    put_cache(paths, as_of="2026-09-11", verdicts=[
        verdict(rcept_no="20260911800485", rcept_dt="2026-09-11", corrected_after=True, later_corrections=[LNG])])
    from xcheck.research import Company, EvidenceStore, ToolContext
    from xcheck.research.korea import NEWS
    store = EvidenceStore()
    news = store.add(kind=NEWS, title="기사", date="2026-09-11", url=URL)
    ctx = ToolContext(Company(SHI.name, SHI.stock_code, SHI.corp_code), date(2026, 10, 1), store, Budget(), None)
    toolset = EngineToolset(SimpleNamespace(guide="", build=lambda _: []), None, None, paths.data_dir)
    out = toolset.build(ctx)[1].call({"evidence_id": news.id})
    assert "저장된 사유" in out and LNG not in out  # 10/2 접수라 10/1 조사에는 보이지 않는다


def test_cli_offers_the_engine_tools(monkeypatch):
    from xcheck.research.cli import make_deps
    from xcheck.research.engine_tool import TOOL_NAMES
    for k in ("ANTHROPIC_API_KEY", "DART_API_KEY", "NAVER_HUB_CLIENT_ID", "NAVER_HUB_CLIENT_SECRET"):
        monkeypatch.setenv(k, "x")
    deps = make_deps()
    names = [t.name for t in deps.toolset.build(SimpleNamespace(company=SHI, as_of=AS_OF))]
    assert set(TOOL_NAMES) < set(names) and "search_news" in names and "대조 엔진" in deps.toolset.guide


# --- 판정의 수치 (티켓 03 의 수치 검사와 함께) ---

def test_only_filing_values_read_by_code_count_as_numbers(run, paths):  # noqa: F811
    save_analysis(paths, judgment(verdicts=[verdict(reason="공시 금액은 9,999억원이다")]))
    [ev] = checks(run(EngineScript(SAVED, say("메모 [E1]"))))

    assert [(v.unit, v.number) for v in ev.values] == [("원", 672_200_000_000)]
    report = Report(conclusion=Sentence(text="공시 금액은 6,722억원이다", kind="사실", evidence_ids=[ev.id]),
                    news_regulation=[Sentence(text="공시 금액은 9,999억원이다", kind="사실", evidence_ids=[ev.id])],
                    filings_finance=[], business_impact=[], conflicts=[], unknowns=[])
    checked, failures = check_report(report, [ev])
    assert checked.conclusion.text == "공시 금액은 6,722억원이다"
    assert checked.news_regulation == [] and [f.text for f in failures] == ["공시 금액은 9,999억원이다"]


def test_values_of_prior_opus_verdicts_do_not_count(run, paths):  # noqa: F811
    save_analysis(paths, judgment("opus"))
    [ev] = checks(run(EngineScript(SAVED, say("메모 [E1]"))))
    assert ev.values == () and not ev.quotable

"""종합 분석의 웹 작업, 하루 장부 예약, 6시간 저장 (multi-agent-analysis 티켓 07). HTTP 경계에서 본다.

LLM 은 역할마다 대본이 있는 가짜(test_research_team.Team), DART·NAVER 는 가짜 전송층, 장부와 저장소는 임시 폴더의 실제
sqlite, 시계는 손으로 옮긴다. 하나만 예외로 source_hash 는 임시 소스 폴더로 직접 본다.
"""
from __future__ import annotations

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from conftest import page_text
from test_analyze import FakeDart, paths  # noqa: F401 (픽스처)
from test_cost_ledger import Clock
from test_research import CONTRACT, DART_KEY, REPORT, World, api_error, article, say, sentence, status_error, tool, use
from test_research_team import BUSINESS, FILINGS, NEWS, Team, reviewed
from xcheck.llm import LLM
from xcheck.research import DEFAULT_QUESTION, ROLES, Budget, EngineToolset
from xcheck.research.types import ENDED
from xcheck.research.types import Report
from xcheck.timeutil import KST
from xcheck.web import app as web_app
from xcheck.web import chat, research_jobs
from xcheck.web.cost_ledger import LEASE_TTL, CostLedger, ledger_path
from xcheck.web.runtime import Clients

START = datetime(2026, 10, 10, 10, 0, tzinfo=KST)
SECRET = "sk-raw-exception-text"


def investigated():
    """공시 목록을 보고 메모를 쓰는 공시 담당. 보고서의 근거 E1 이 실제로 있다."""
    return [use(tool("list_disclosures")), say("공시 메모 [E1]")]


class Site:
    """임시 데이터 폴더 위의 사이트 하나."""

    def __init__(self, paths, tmp_path, monkeypatch):  # noqa: F811
        self.paths, self.clock, self.scripts, self.used = paths, Clock(START), [], []
        self.world, self.dart = World(), None
        self.keys = {"dart": True, "naver": True, "llm": True}
        self.tmp_path = tmp_path
        monkeypatch.setattr(web_app, "analysis_clients", self.clients)
        monkeypatch.setattr(web_app, "cost_ledger", self.ledger)
        self.restart(monkeypatch)
        self.http = TestClient(web_app.app)

    def restart(self, monkeypatch, **kw):
        monkeypatch.setattr(web_app, "research_jobs", research_jobs.ResearchJobs(clock=self.clock, **kw))

    def ledger(self):
        return CostLedger(ledger_path(self.paths.data_dir), clock=self.clock)

    def clients(self):
        base = self.world.toolset()

        def llm():
            script = self.scripts[0] if self.scripts else Team(filings=investigated())
            return LLM(self.tmp_path / "cache", self.tmp_path / "calls.jsonl", _client=_Lazy(self, script))
        return Clients(dart=lambda: (self.dart or base.dart) if self.keys["dart"] else None,
                       naver=lambda: base.naver if self.keys["naver"] else None,
                       llm=lambda: llm() if self.keys["llm"] else None)

    def ask(self, question="수주는?", **kw):
        r = self.http.post("/api/research", json={"stock_code": "010140", "question": question, **kw})
        assert r.status_code == 200, r.text
        return r.json()

    def job(self, job_id):
        return self.http.get(f"/api/research/{job_id}").json()

    def wait(self, answer, until=lambda j: j["status"] != "running"):
        end = time.time() + 20
        while time.time() < end:
            if until(j := self.job(answer["job_id"])):
                return j
            time.sleep(0.01)
        raise AssertionError(f"기다리던 상태가 되지 않음: {j}")

    def run(self, script=None, **kw):
        self.scripts = [script] if script else []
        return self.wait(self.ask(**kw))


class _Lazy:
    """실제로 쓰인 대본만 site.used 에 남긴다(저장된 결과를 돌려준 요청은 LLM 을 만들기만 한다)."""

    def __init__(self, site, script):
        self._site, self._script = site, script

    def __getattr__(self, name):
        if self._script not in self._site.used:
            self._site.used.append(self._script)
        return getattr(self._script, name)


@pytest.fixture
def site(paths, tmp_path, monkeypatch):  # noqa: F811
    return Site(paths, tmp_path, monkeypatch)


class Gate:
    """공시 담당의 첫 호출을 붙잡아 두는 대본."""

    def __init__(self, **kw):
        self.entered, self.open = threading.Event(), threading.Event()

        def held():
            self.entered.set()
            assert self.open.wait(20)
            return use(tool("list_disclosures"))
        self.script = Team(filings=[held, say("공시 메모 [E1]")], **kw)


@pytest.fixture
def gate():
    g = Gate()
    yield g
    g.open.set()


# ---------- 시작과 조회 ----------

def test_start_returns_at_once_and_the_job_ends_with_a_linked_report(site, gate):
    site.scripts = [gate.script]
    a = site.ask("  수주는?\n ")
    assert (a["kind"], a["status"], a["joined"], a["question"], a["as_of"]) == ("job", "running", False, "수주는?", "2026-10-10")
    assert a["company"] == {"corp_name": "삼성중공업", "stock_code": "010140", "corp_code": "00126478"}
    assert [x["name"] for x in a["agents"]] == ["메인", NEWS, FILINGS, BUSINESS]
    gate.open.set()

    j = site.wait(a)
    assert j["status"] == "done" and j["error"] is None and j["finished_at"] and j["saved"]["expires_at"].startswith("2026-10-10T16:00")
    r = j["result"]
    assert r["report"]["conclusion"]["text"] == "수주가 늘었다" and not r["partial"] and r["missing"] == []
    [e] = r["evidence"]
    assert e["id"] == "E1" and e["url"] == f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={CONTRACT}"
    assert r["mode"] == "centralized" and r["cost_usd"] > 0 and set(r["usage_by_agent"]) == {"메인", NEWS, FILINGS, BUSINESS}
    assert all(x["status"] == "done" for x in j["agents"])


def test_running_job_shows_round_agents_current_work_and_partial_results(site, gate):
    second = threading.Event()

    def again():
        second.set()
        assert gate.open.wait(20)
        return say("추가 메모 [E1]")

    site.scripts = [Team(review=reviewed(("filings_finance", "빈 곳", "확인")),
                         filings=[use(tool("list_disclosures")), say("첫 메모 [E1]"), use(tool("list_disclosures")), again])]
    a = site.ask()
    assert second.wait(20)
    j = site.job(a["job_id"])
    agents = {x["name"]: x for x in j["agents"]}
    assert (j["status"], j["stage"], j["round"]) == ("running", "조사", 2)
    assert agents["메인"]["status"] == "waiting" and agents[NEWS]["status"] == "done" and agents[NEWS]["ended"] == "completed"
    assert (agents[FILINGS]["status"], agents[FILINGS]["round"], agents[FILINGS]["tool"], agents[FILINGS]["activity"]) == (
        "running", 2, "list_disclosures", "공시 목록 조회")
    part = j["result"]
    assert part["report"] is None and "첫 메모 [E1]" in [f["memo"] for f in part["findings"]]
    assert [e["id"] for e in part["evidence"]] == ["E1"] and part["evidence"][0]["url"].startswith("https://dart.fss.or.kr/")
    gate.open.set()
    assert site.wait(a)["result"]["findings"] == []  # 보고서가 있으면 검사 전의 메모는 내보내지 않는다


def test_every_tool_has_a_readable_activity():
    names = {n for r in EngineToolset(World().toolset(), None, None, None).roles.values() for n in r.tools}
    assert names <= set(research_jobs.TOOL_ACTIVITY)


def test_interim_writing_raw_errors_and_keys_stay_inside(site):
    import anthropic
    import httpx

    def broken():
        req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        raise anthropic.APIStatusError(SECRET, response=httpx.Response(400, request=req), body=None)

    stop, blocks = use(tool("list_disclosures"))
    thinking = (stop, [*say("혼잣말: 이렇게 해 보자")[1], *blocks])
    j = site.run(Team(filings=[thinking, broken], report=broken))
    text = json.dumps(j, ensure_ascii=False)
    assert j["status"] == "error" and j["error"] == {"stage": "종합", "message": "LLM 호출 실패"}
    r = j["result"]  # 종합이 실패해도 모은 조사 결과와 빠진 영역은 보인다
    assert r["report"] is None and [m["area"] for m in r["missing"]] == [FILINGS] and "실패" in r["missing"][0]["reason"]
    assert {f["agent"]: f["memo"] for f in r["findings"]} == {NEWS: f"{NEWS} 메모", FILINGS: "", BUSINESS: f"{BUSINESS} 메모"}
    assert [e["id"] for e in r["evidence"]] == ["E1"]
    for leak in (SECRET, "혼잣말", "BadRequest", "APIStatusError", DART_KEY, str(site.tmp_path)):
        assert leak not in text


def test_crash_ends_the_job_without_details_and_settles(site):
    j = site.run(Team(filings=[lambda: "응답이 아님"]))
    assert j["status"] == "error" and j["error"]["message"] == research_jobs.CRASH_MESSAGE
    assert "ValueError" not in json.dumps(j) and not any(a["status"] == "running" for a in j["agents"])
    cost = site.ledger().status()
    assert cost["spent_usd"] > 0 and cost["spent_usd"] + cost["remaining_usd"] == pytest.approx(5.0)


# ---------- 작업 공유 ----------

def test_same_question_at_the_same_time_is_one_job_and_one_hold(site, gate):
    site.scripts = [gate.script]
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda q: site.ask(q), ["수주는?", " 수주는? "] * 4))
    assert len({a["job_id"] for a in answers}) == 1 and sum(not a["joined"] for a in answers) == 1
    assert site.ledger().remaining() == pytest.approx(5.0 - Budget().cap_usd)
    assert site.ask(fresh=True)["joined"] is True  # 이미 새로 돌고 있으므로 새로 실행도 붙는다
    gate.open.set()
    site.wait(answers[0])
    assert len(site.used) == 1


def test_job_started_before_midnight_is_shared_after_it_but_saved_under_its_own_day(site, gate):
    site.clock.now = datetime(2026, 10, 10, 23, 58, tzinfo=KST)
    site.scripts = [gate.script]
    a = site.ask()
    assert gate.entered.wait(20)
    site.clock.now += timedelta(minutes=5)
    late = site.ask()
    assert late["joined"] is True and late["job_id"] == a["job_id"] and late["as_of"] == "2026-10-10"
    gate.open.set()
    site.wait(a)
    site.scripts = []
    new = site.ask()
    assert new["kind"] == "job" and new["job_id"] != a["job_id"] and new["as_of"] == "2026-10-11"
    site.wait(new)


def test_runs_at_once_are_limited(site, gate):
    other = Gate()
    try:
        for q, g in (("하나", gate), ("둘", other)):
            site.scripts = [g.script]
            assert site.ask(q)["kind"] == "job"
        r = site.ask("셋")
    finally:
        other.open.set()
    assert (r["kind"], r["reason"], r["saved"]) == ("refused", "busy", None) and r["message"]
    assert len(site.used) == 2


def test_finished_jobs_in_memory_are_bounded(site, monkeypatch):
    site.restart(monkeypatch, keep=2)
    ids = [site.run(question=f"질문 {i}")["job_id"] for i in range(4)]
    assert [web_app.research_jobs.get(i) is None for i in ids] == [True, False, False, False]
    old = site.http.get(f"/api/research/{ids[0]}").json()  # 메모리에서 빠져도 보관함에서 나온다
    assert old["status"] == "done" and old["question"] == "질문 0" and old["result"]["report"]


# ---------- 6시간 저장 ----------

def test_complete_result_is_reused_for_six_hours_even_after_a_restart(site, monkeypatch):
    first = site.run(question="")
    assert first["question"] == DEFAULT_QUESTION
    site.restart(monkeypatch)
    site.clock.now += timedelta(hours=5, minutes=59)
    again = site.ask(f" {DEFAULT_QUESTION} ")
    assert again["kind"] == "saved" and again["result"] == first["result"]
    assert {k: again[k] for k in ("saved_at", "expires_at")} == first["saved"]
    assert len(site.used) == 1 and site.ask("다른 질문")["kind"] == "job"
    site.clock.now += timedelta(minutes=1)
    assert site.ask("")["kind"] == "job"


def test_deleted_result_is_gone_everywhere_and_can_be_made_again(site):
    j = site.run()
    assert site.ask()["kind"] == "saved" and site.ask()["result"]["job_id"] == j["job_id"]
    assert site.http.delete(f"/api/reports/{j['job_id']}").status_code == 200
    assert site.http.get(f"/api/research/{j['job_id']}").status_code == 404
    again = site.ask()
    assert again["kind"] == "job" and site.wait(again)["status"] == "done"


def test_fresh_ignores_the_saved_result_and_replaces_it(site):
    site.run()
    new = Team(filings=investigated(), report=say(json.dumps({**REPORT, "conclusion": sentence("새 결론", "해석")}, ensure_ascii=False)))
    assert site.run(new, fresh=True)["result"]["report"]["conclusion"]["text"] == "새 결론"
    assert site.ask()["result"]["report"]["conclusion"]["text"] == "새 결론"


@pytest.mark.parametrize("script, status, partial", [
    (lambda: Team(filings=[status_error(400)], report=say(json.dumps(
        {**REPORT, "news_regulation": [], "filings_finance": []}, ensure_ascii=False))), "done", True),
    (lambda: Team(filings=investigated(), report=status_error(400)), "error", False),
    (lambda: Team(plan=status_error(400)), "error", False)])
def test_partial_and_failed_results_stay_readable_but_are_never_reused(site, script, status, partial):
    j = site.run(script())
    assert j["status"] == status and j["saved"] is None and j["result"]["partial"] is partial
    site.scripts = []
    again = site.ask()
    assert again["kind"] == "job" and again["job_id"] != j["job_id"]
    assert site.wait(again)["saved"] and site.job(j["job_id"])["status"] == status


def test_saved_result_is_not_promised_past_midnight(site, gate):
    """저장 키에 기준일이 들어 있어 자정(KST)이 지나면 새로 실행한다. 다시 쓰는 시간도 그렇게 알린다."""
    site.clock.now = datetime(2026, 10, 10, 22, 0, tzinfo=KST)
    assert site.run()["saved"]["expires_at"].startswith("2026-10-11T00:00")
    assert site.ask()["expires_at"].startswith("2026-10-11T00:00")
    site.clock.now = datetime(2026, 10, 10, 23, 50, tzinfo=KST)
    site.scripts = [gate.script]
    a = site.ask("자정을 넘기는 질문")
    assert gate.entered.wait(20)
    site.clock.now = datetime(2026, 10, 11, 0, 5, tzinfo=KST)
    gate.open.set()
    j = site.wait(a)
    assert j["status"] == "done" and j["saved"] is None  # 다시 쓸 수 없는 결과는 저장했다고 하지 않는다


@pytest.mark.parametrize("name", ["XCHECK_MODEL_RESEARCH", "XCHECK_MODEL_EXTRACT"])
def test_another_model_does_not_reuse_the_result(site, monkeypatch, name):
    before = research_jobs.version()
    site.run()
    monkeypatch.setenv(name, "claude-other")
    assert research_jobs.version() != before
    assert site.ask()["kind"] == "job"


def test_another_code_version_does_not_reuse_the_result(site, monkeypatch):
    site.run()
    monkeypatch.setattr(research_jobs, "_code_version", lambda: "바뀐 코드")
    assert site.ask()["kind"] == "job"


def test_any_source_change_changes_the_code_version(tmp_path):
    (tmp_path / "verify").mkdir()
    (tmp_path / "budget.py").write_text("CAP_USD = 1.0")
    (tmp_path / "verify" / "engine.py").write_text("PROMPT = '가'")
    seen = {research_jobs.source_hash(tmp_path)}
    (tmp_path / "budget.py").write_text("CAP_USD = 2.0")
    seen.add(research_jobs.source_hash(tmp_path))
    (tmp_path / "verify" / "engine.py").write_text("PROMPT = '나'")
    seen.add(research_jobs.source_hash(tmp_path))
    (tmp_path / "verify" / "engine.py").rename(tmp_path / "engine.py")
    seen.add(research_jobs.source_hash(tmp_path))
    assert len(seen) == 4


# ---------- 하루 장부 ----------

def test_only_the_real_cost_is_left_after_success(site):
    j = site.run()
    cost = site.ledger().status()
    assert cost["spent_usd"] == pytest.approx(j["result"]["cost_usd"]) and cost["spent_usd"] < 0.1
    assert cost["remaining_usd"] == pytest.approx(5.0 - cost["spent_usd"])


def test_below_the_cap_nothing_starts_but_saved_results_are_shown(site):
    first = site.run()
    site.ledger().record(4.5)
    assert site.ask()["kind"] == "saved"
    for q, saved in (("다른 질문", None), ("수주는?", first["result"])):
        r = site.ask(q, fresh=True)
        assert (r["kind"], r["reason"]) == ("refused", "daily_cap") and "$1.20" in r["message"]
        assert (r["saved"] and r["saved"]["result"]) == saved and r["cost"]["remaining_usd"] < 1
    assert len(site.used) == 1


def test_hold_outlives_thirty_minutes_and_midnight_while_the_job_runs(site, gate, monkeypatch):
    monkeypatch.setattr(research_jobs, "RENEW_EVERY_S", 0.01)
    site.clock.now = datetime(2026, 10, 10, 23, 50, tzinfo=KST)
    site.scripts = [gate.script]
    a = site.ask()
    assert gate.entered.wait(20)
    for _ in range(10):
        site.clock.now += timedelta(minutes=5)
        time.sleep(0.1)  # 그 사이에 여러 번 갱신된다
    led = site.ledger()
    assert led.today().isoformat() == "2026-10-11"
    assert led.remaining() == pytest.approx(5.0 - Budget().cap_usd, abs=0.05)
    gate.open.set()
    site.wait(a)
    time.sleep(0.05)  # 끝난 뒤의 갱신이 예약을 되살리지 않는다
    assert led.remaining() == pytest.approx(5.0 - led.spent_today())


def test_hold_of_a_dead_process_is_freed_and_what_it_spent_stays(site):
    led = site.ledger()
    lease = led.lease(1.0, kind="research")
    lease.renew(0.3)
    assert led.spent_today() == pytest.approx(0.3) and led.remaining() == pytest.approx(4.0)  # 쓴 0.3 + 남은 예약 0.7
    site.clock.now += LEASE_TTL + timedelta(seconds=1)
    assert led.remaining() == pytest.approx(4.7)
    assert led.lease(4.7, kind="research") is not None


def test_settling_after_renewals_counts_the_cost_once(site):
    led = site.ledger()
    lease = led.lease(1.0, kind="research")
    lease.renew(0.2)
    lease.renew(0.2)
    lease.settle(0.35)
    lease.settle(0.35)
    lease.renew(0.5)
    assert led.spent_today() == pytest.approx(0.35) and led.remaining() == pytest.approx(4.65)


def test_engine_calls_made_as_a_tool_are_counted_once(site, dart_client):
    from xcheck.verify import extract

    class WithEngine(Team):
        def create(self, **kw):
            if kw["system"] != extract.SYSTEM:
                return super().create(**kw)
            keep, self.plan = self.plan, say(json.dumps({"company": "삼성중공업", "claims": [
                {"field": "계약금액", "span": "6722억원", "kind": "사실"}]}, ensure_ascii=False))
            try:
                return super().create(**kw)
            finally:
                self.plan = keep

    site.dart = FakeDart(dart_client)
    site.world.articles = [article("lng", "Fri, 02 Oct 2026 09:00:00 +0900", "6722억원 규모 LNG운반선 2척 공급계약을 체결했다.")]
    r = site.run(WithEngine(news=[use(tool("search_news", query="수주")),
                                  use(tool("check_contract_article", evidence_id="E1")), say("메모 [E2]")]))["result"]
    assert r["usage_by_agent"]["대조 엔진"]["calls"] == 1
    assert r["cost_usd"] == pytest.approx(sum(u["cost_usd"] for u in r["usage_by_agent"].values()))
    assert site.ledger().spent_today() == pytest.approx(r["cost_usd"])


def test_unconfirmed_cost_is_kept_in_the_ledger(site):
    j = site.run(Team(filings=[api_error()], news=[use(tool("search_news", query="가")), say("메모")]))
    r = j["result"]
    assert r["unconfirmed_usd"] > 0
    assert site.ledger().spent_today() == pytest.approx(r["cost_usd"] + r["unconfirmed_usd"])


# ---------- 접근 ----------

def test_password_gate_covers_start_and_status(site, monkeypatch):
    monkeypatch.setenv("XCHECK_WEB_PASSWORD", "s3cret")
    assert site.http.post("/api/research", json={"stock_code": "010140"}).status_code == 401
    assert site.http.get("/api/research/x").status_code == 401
    assert site.http.get("/api/research/x", auth=("a", "s3cret")).status_code == 404


@pytest.mark.parametrize("key, name", [("llm", "ANTHROPIC_API_KEY"), ("dart", "DART_API_KEY"), ("naver", "NAVER_HUB")])
def test_missing_key_is_503(site, key, name):
    site.keys[key] = False
    r = site.http.post("/api/research", json={"stock_code": "010140"})
    assert r.status_code == 503 and name in r.json()["detail"]
    assert site.ledger().remaining() == 5.0


@pytest.mark.parametrize("body, status", [
    ({"stock_code": "010140", "question": "가" * 501}, 422), ({"stock_code": "삼성중공업"}, 422), ({}, 422),
    ({"stock_code": "999999"}, 404)])
def test_bad_requests_start_nothing(site, body, status):
    assert site.http.post("/api/research", json=body).status_code == status
    assert site.used == [] and site.ledger().remaining() == 5.0


def test_chatbot_cannot_start_a_research_run(site):
    tools = chat.make_tools(None, site.paths.data_dir, web_app.chat_refresh_hook())
    assert {t.name for t in tools} == {"list_companies", "search_disclosures", "search_news", "get_article", "live_stats",
                                       "start_refresh", "refresh_status", "list_analyzed_companies", "get_company_analysis"}


# ---------- 화면 (티켓 08) ----------

def test_page_uses_the_same_cap_names_and_end_reasons_as_the_server(site):
    """화면은 스크립트라 동작은 브라우저에서 본다. 여기서는 서버와 어긋나면 안 되는 값만 맞춰 본다."""
    page = page_text()
    assert f'RESEARCH_CAP = "${Budget().cap_usd:.2f}"' in page
    assert f'maxlength="{research_jobs.MAX_QUESTION}"' in page
    fields = [f for f in Report.model_fields if f != "conclusion"]
    sections = json.loads(re.search(r"const SECTIONS = (\[\[.*?\]\]);", page).group(1))
    assert [k for k, _ in sections] == fields and [n for _, n in sections[:3]] == list(ROLES.values())
    ended = re.search(r"const ENDED_NAME = \{(.*?)\};", page, re.S).group(1)
    assert set(re.findall(r"(\w+):\"", ended)) == set(ENDED)
    assert "검증됨" not in page


def test_page_starts_a_run_only_after_approval():
    page = page_text()
    assert page.count('"/api/research"') == 1 and page.count('"/api/analyze"') == 1  # 돈이 드는 요청은 begin 한 곳
    callers = [line.strip() for line in page.splitlines() if "begin(" in line and "function begin" not in line and not line.strip().startswith(("/*", "돈이"))]
    assert len(callers) == 2 and any('"start"' in c for c in callers) and any("YES.test" in c for c in callers)

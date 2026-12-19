"""종합 분석의 중앙형 방식 (multi-agent-analysis 티켓 05). research() 경계에서 본다.

세 전문 에이전트가 같은 가짜 클라이언트를 동시에 부른다. 어느 역할의 요청인지는 받은 도구로 가린다.
"""
from __future__ import annotations

import copy
import json
import re
import threading
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from test_research import (AS_OF, CONTRACT, REPORT, SHI, Clock, World, api_error, article, long_world, say, sentence,
                           status_error, tool, use)
from xcheck.llm import LLM
from xcheck.research import ROLES, Budget, Deps, EngineToolset, RoleTools, research

NEWS, FILINGS, BUSINESS = ROLES.values()
PLAN = {"news_regulation": "과제-뉴스", "filings_finance": "과제-공시", "business_impact": "과제-사업"}
ROLE_OF = {"get_financials": FILINGS, "read_business_report": BUSINESS}


def realistic_tokens(request) -> int:
    """실제보다 넉넉한 어림: 한글 한 글자 1.5토큰, 그 밖은 세 글자에 1토큰, 서버가 붙이는 도구 안내 600."""
    text = json.dumps({k: v for k, v in request.items() if k != "betas"}, ensure_ascii=False, default=vars)
    wide = len(re.findall(r"[^\x00-\x7f]", text))
    return int(wide * 1.5 + (len(text) - wide) / 3) + 600


class Team:
    """역할마다 대본이 따로 있는 가짜 클라이언트. 대본의 항목은 응답, 예외, 또는 부르면 응답을 주는 함수다."""

    def __init__(self, plan=None, report=None, **turns):
        self.plan = plan or say(json.dumps(PLAN, ensure_ascii=False))
        self.report = report or say(json.dumps(REPORT, ensure_ascii=False))
        self.turns = {NEWS: turns.get("news"), FILINGS: turns.get("filings"), BUSINESS: turns.get("business")}
        self.requests, self.lock = [], threading.Lock()
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create, count_tokens=self.count_tokens))

    def with_options(self, **_):
        return self

    def count_tokens(self, **kw):
        return SimpleNamespace(input_tokens=realistic_tokens(kw))

    @staticmethod
    def who(kw):
        if "tools" not in kw:
            return "종합" if "conclusion" in kw["output_config"]["format"]["schema"]["properties"] else "계획"
        names = {t["name"] for t in kw["tools"]}
        return next((r for n, r in ROLE_OF.items() if n in names), NEWS)

    def usage(self, who, kw):
        return dict(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0, cache_creation_input_tokens=0)

    def create(self, **kw):
        who = self.who(kw)
        with self.lock:
            self.requests.append((who, copy.deepcopy(kw)))
            turns = self.turns.get(who)
            turn = {"계획": self.plan, "종합": self.report}.get(who) or (turns.pop(0) if turns else say(f"{who} 메모"))
        turn = turn() if callable(turn) else turn
        if isinstance(turn, BaseException):
            raise turn
        stop, content = turn
        return SimpleNamespace(stop_reason=stop, content=content, model=kw["model"], stop_details=None,
                               usage=SimpleNamespace(**self.usage(who, kw), iterations=None))

    def of(self, who):
        return [r for w, r in self.requests if w == who]


@pytest.fixture
def run(tmp_path):
    def _run(script, world=None, mode="centralized", toolset=None, **kw):
        llm = LLM(tmp_path / "cache", tmp_path / "calls.jsonl", _client=script)
        base = (world or World()).toolset()
        toolset = toolset(base, llm) if toolset else EngineToolset(base, llm, base.dart, tmp_path)
        return research("수주는?", SHI, AS_OF, mode, deps=Deps(llm, toolset, Clock(), lambda _: None), **kw)
    return _run


def no_threads_left():
    return not [t for t in threading.enumerate() if t.name.startswith("research")]


# --- 역할 ---

def test_main_splits_three_roles_investigate_once_and_main_writes(run):
    script = Team()
    r = run(script)

    assert [w for w, _ in script.requests][0] == "계획" and [w for w, _ in script.requests][-1] == "종합"
    assert sorted(w for w, _ in script.requests[1:-1]) == sorted(ROLES.values())
    assert [(f.agent, f.text) for f in r.findings] == [(x, f"{x} 메모") for x in ROLES.values()]
    assert (r.mode, r.stop_reason, r.error) == ("centralized", "completed", None)
    for who, task in zip(ROLES.values(), PLAN.values()):
        first = script.of(who)[0]["messages"][0]["content"]
        assert task in first and "수주는?" in first
        assert not any(other in first for other in PLAN.values() if other != task)
    assert set(r.usage_by_agent()) == {"메인", *ROLES.values()}
    assert r.usage_by_agent()["메인"]["calls"] == 2


def test_specialists_overlap_with_realistic_request_sizes(run):
    """셋의 첫 호출이 모두 떠 있어야 풀리는 문. 하나라도 차례를 기다리면 시간 초과로 실패한다. 계획에는 비용이 크게 든 경우다."""
    gate = threading.Barrier(3)

    class Costly(Team):
        def usage(self, who, kw):
            return {**super().usage(who, kw), "input_tokens": realistic_tokens(kw),
                    "output_tokens": 2 * kw["max_tokens"] if who == "계획" else 100}  # 거절된 시도 + fallback

    def meet():
        gate.wait(10)
        return use(tool("search_news", query="가"))

    def meet_again():  # 자료를 읽은 다음 호출도 함께 들어간다
        gate.wait(10)
        return say("메모")

    turns = dict(news=[meet, meet_again], filings=[meet, meet_again], business=[meet, meet_again])
    r = run(Costly(**turns))
    assert r.error is None and r.report is not None and not gate.broken


def test_each_role_has_only_its_tools_and_single_has_them_all(run):
    script = Team()
    run(script)
    tools = {who: {t["name"] for t in script.of(who)[0]["tools"]} for who in ROLES.values()}
    assert tools == {
        NEWS: {"search_news", "calculate", "read_saved_contract_checks", "check_contract_article"},
        FILINGS: {"list_disclosures", "read_disclosure", "get_financials", "calculate"},
        BUSINESS: {"read_business_report", "list_disclosures", "read_disclosure", "search_news", "calculate"}}

    alone = Team()
    run(alone, mode="single")
    [request] = [q for _, q in alone.requests if "tools" in q]
    assert {t["name"] for t in request["tools"]} == set().union(*tools.values())


def test_a_tool_of_another_role_is_refused(run):
    script = Team(news=[use(tool("list_disclosures"))])
    r = run(script)
    assert script.of(NEWS)[1]["messages"][-1]["content"][0]["is_error"] is True and r.evidence == []


def test_works_without_the_engine_tools(run):
    script = Team()
    r = run(script, toolset=lambda base, llm: base)
    assert r.report is not None
    assert {t["name"] for t in script.of(NEWS)[0]["tools"]} == {"search_news", "calculate"}


@dataclass
class Declared:
    """선언만 바꾼 도구 묶음."""
    base: object
    roles: dict
    guide: str = ""

    def build(self, ctx):
        return self.base.build(ctx)


def test_roles_come_from_the_toolset(run):
    """미국판처럼 도구와 역할이 다른 묶음도 같은 방식으로 돈다."""
    every = ("list_disclosures", "read_disclosure", "search_news", "get_financials", "read_business_report", "calculate")
    roles = {"news_regulation": RoleTools(("search_news",), "뉴스 안내"), "filings_finance": RoleTools(every, "공시 안내"),
             "business_impact": RoleTools(("read_business_report",), "사업 안내")}
    script = Team()
    run(script, toolset=lambda base, llm: Declared(base, roles))
    assert [t["name"] for t in script.of(NEWS)[0]["tools"]] == ["search_news"]
    assert "뉴스 안내" in script.of(NEWS)[0]["system"] and "공시 안내" not in script.of(NEWS)[0]["system"]


@pytest.mark.parametrize("change", [
    lambda roles: {k: v for k, v in roles.items() if k != "business_impact"},
    lambda roles: {**roles, "news_regulation": RoleTools(("no_such_tool",), "")},
    lambda roles: {**roles, "filings_finance": RoleTools(("calculate",), "")}])  # get_financials 가 어느 역할에도 없다
def test_toolset_with_mismatched_roles_never_starts(run, change):
    script = Team()
    with pytest.raises(ValueError):
        run(script, toolset=lambda base, llm: Declared(base, change(base.roles)))
    assert script.requests == []


# --- 두 방식의 공통 조건 ---

def test_both_modes_share_model_report_step_and_evidence_check(run):
    report = say(json.dumps({**REPORT, "filings_finance": [sentence("지어낸 사실", ids=("E99",))]}, ensure_ascii=False))
    asked, results = [], []
    for mode in ("single", "centralized"):
        script = Team(report=report, news=[use(tool("search_news", query="가"))], filings=[use(tool("list_disclosures"))])
        results.append(run(script, mode=mode))
        asked.append(script)
    final = [s.of("종합")[0] for s in asked]
    assert {k: v for k, v in final[0].items() if k != "messages"} == {k: v for k, v in final[1].items() if k != "messages"}
    loops = [[q for _, q in s.requests if "tools" in q] for s in asked]
    assert len({(q["model"], q["max_tokens"], json.dumps(q["output_config"])) for qs in loops for q in qs}) == 1
    assert [list(r.to_json()) for r in results][0] == list(results[1].to_json())
    assert all(r.report.unknowns[-1].text == "확인 못 함: 지어낸 사실" and len(r.check_failures) == 1 for r in results)


def test_evidence_ids_are_shared_and_unique(run):
    world = World()
    world.articles = [article(i, "Fri, 02 Oct 2026 09:00:00 +0900") for i in range(20)]
    gate = threading.Barrier(3)

    def search(limit):
        def turn():
            gate.wait(10)
            return use(tool("search_news", query="가", limit=limit), tool("list_disclosures"))
        return turn

    script = Team(news=[search(20)], filings=[search(20)], business=[search(20)])
    r = run(script, world)
    assert [e.id for e in r.evidence] == [f"E{i}" for i in range(1, len(r.evidence) + 1)]
    by_id = {e.id: e for e in r.evidence}
    seen = [x for who in (NEWS, BUSINESS) for b in script.of(who)[1]["messages"][-1]["content"]
            if not b.get("is_error") for x in json.loads(b["content"]).get("articles", [])]
    assert len(seen) == 40 and all(by_id[x["evidence_id"]].title == x["title"] for x in seen)
    assert len(r.evidence) == 21  # 같은 기사는 누가 찾아도 ID 가 하나


# --- 예산 ---

class Spender(Team):
    """셋 모두 끝없이 조사하고, 호출마다 예약한 최대 비용이 그대로 청구된다."""

    def __init__(self):
        super().__init__()
        self.n = 0

    def create(self, **kw):
        who = self.who(kw)
        with self.lock:
            self.n += 1
            if who in self.turns:
                self.turns[who] = [use(tool("list_disclosures", f"l{self.n}"),
                                       tool("read_disclosure", f"r{self.n}", rcept_no=CONTRACT, part=self.n))]
        msg = super().create(**kw)
        spent = dict(input_tokens=0, output_tokens=kw["max_tokens"], cache_read_input_tokens=0,
                     cache_creation_input_tokens=realistic_tokens({k: v for k, v in kw.items() if k != "fallbacks"}))
        msg.usage = SimpleNamespace(**spent, iterations=[
            SimpleNamespace(type="message", model="claude-sonnet-5-5", **spent),
            SimpleNamespace(type="fallback_message", model="claude-sonnet-5", **spent)])
        return msg


def test_three_spenders_stay_under_the_cap_and_leave_the_synthesis_share(run):
    budget = Budget()
    script = Spender()
    r = run(script, long_world(), budget=budget)
    assert r.stop_reason == "budget" and r.report is not None and len(r.findings) == 3
    assert r.cost_usd == pytest.approx(sum(c.cost_usd for c in r.calls)) and r.cost_usd <= 1.0
    assert sum(c.cost_usd for c in r.calls if c.stage != "종합") <= 0.60 + 1e-9
    assert budget.committed_usd == pytest.approx(r.cost_usd)


# --- 실패 ---

@pytest.mark.parametrize("plan", [status_error(400), ("refusal", []), say("{}"), say('{"news', "max_tokens")])
def test_plan_failure_stops_before_any_investigation(run, plan):
    script = Team(plan=plan)
    events = []
    r = run(script, progress=events.append)
    assert r.report is None and r.error.stage == "계획" and [w for w, _ in script.requests] == ["계획"]
    assert [(e.agent, e.status) for e in events] == [("메인", "started"), ("메인", "failed")]


def test_one_failure_stops_the_others_and_settles_everything(run):
    """공시 담당이 실패할 때 나머지 둘은 호출 중이다. 둘은 그 호출만 정산하고 더 부르지 않는다."""
    budget, gate, closed = Budget(), threading.Barrier(3), threading.Event()
    close = budget.close
    budget.close = lambda: (close(), closed.set())

    def fail():
        gate.wait(10)
        return status_error(400)

    def slow():
        gate.wait(10)
        assert closed.wait(10)
        return use(tool("search_news", query="가"))

    script = Team(filings=[fail], news=[slow, say("더 부르면 안 됨")], business=[slow, say("더 부르면 안 됨")])
    r = run(script, budget=budget)
    assert r.report is None and r.stop_reason == "failed" and r.error.stage == "조사"
    assert len(script.requests) == 4 and r.evidence == []  # 계획 1 + 첫 호출 3, 도구도 돌지 않는다
    assert [(f.agent, f.stop_reason) for f in r.findings] == [(NEWS, "stopped"), (BUSINESS, "stopped")]
    assert no_threads_left() and budget.committed_usd == pytest.approx(r.cost_usd) == pytest.approx(0.009)


def test_findings_made_before_a_failure_are_kept(run):
    finished = threading.Event()

    def fail():
        assert finished.wait(10)
        return api_error()

    r = run(Team(filings=[fail], news=[say("뉴스 메모")]),
            progress=lambda e: finished.set() if (e.agent, e.status) == (NEWS, "finished") else None)
    assert "뉴스 메모" in [f.text for f in r.findings] and r.unconfirmed_usd > 0.1


def test_crash_in_one_thread_leaves_no_thread_or_hold(run):
    budget, gate = Budget(), threading.Barrier(3)

    def crash():
        gate.wait(10)
        return "응답이 아님"  # 코드 오류: 응답을 풀다가 예외

    def go():
        gate.wait(10)
        return say("메모")

    with pytest.raises(ValueError):
        run(Team(filings=[crash], news=[go], business=[go]), budget=budget)
    assert no_threads_left()  # 아래는 열린 예약이 없다는 뜻(있으면 committed 에 더해진다)
    assert budget.committed_usd == pytest.approx(budget.spent_usd + budget.unconfirmed_usd)


def test_unreadable_usage_does_not_leave_a_hold_open(run):
    """정산할 비용을 계산하다 실패해도 예약은 닫힌다. 열려 있으면 다른 에이전트가 끝없이 기다린다."""
    budget = Budget()

    class Broken(Team):
        def usage(self, who, kw):
            return {**super().usage(who, kw), **({"output_tokens": "많이"} if who == FILINGS else {})}

    with pytest.raises(TypeError):
        run(Broken(), budget=budget)
    assert no_threads_left()
    assert budget.committed_usd == pytest.approx(budget.spent_usd + budget.unconfirmed_usd)


# --- 진행 보고 ---

def test_progress_is_reported_one_at_a_time(run):
    inside, overlaps, events = threading.Lock(), [], []

    def progress(e):
        overlaps.append(not inside.acquire(blocking=False))
        events.append(e)
        if not overlaps[-1]:
            inside.release()

    run(Team(news=[use(tool("search_news", query="가"))]), progress=progress)
    assert not any(overlaps)
    assert [(e.agent, e.stage, e.status) for e in events[:2]] == [("메인", "계획", "started"), ("메인", "계획", "finished")]
    assert [(e.agent, e.stage, e.status) for e in events[-2:]] == [("메인", "종합", "started"), ("메인", "종합", "finished")]
    for who in ROLES.values():
        mine = [e.status for e in events if e.agent == who]
        assert mine[0] == "started" and mine[-1] == "finished"
    assert {e.round for e in events} == {1}


# --- 명령줄 ---

def test_cli_runs_the_chosen_mode(monkeypatch, tmp_path, capsys):
    from xcheck import config
    from xcheck.cli import main
    from xcheck.dart_api.corp_codes import CorpEntry, save_corp_list
    from xcheck.research import cli as research_cli

    save_corp_list(config.DATA_DIR / "live" / "corp_list.json", [CorpEntry("00126478", "삼성중공업", "010140")],
                   fetched_at="x")
    script = Team()
    monkeypatch.setattr(research_cli, "make_deps", lambda: Deps(
        LLM(tmp_path / "c", tmp_path / "l.jsonl", _client=script), World().toolset(), Clock()))
    args = ["research", "--company", "삼성중공업", "--mode", "centralized"]
    assert main(args) == 0 and script.requests == [] and "셋" in capsys.readouterr().out
    assert main([*args, "--as-of", "2026-10-10", "--send"]) == 0
    out = capsys.readouterr().out
    assert all(f"- {who}: 호출 1회" in out for who in ROLES.values()) and "- 메인: 호출 2회" in out

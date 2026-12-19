"""연구 실행기 (multi-agent-analysis 티켓 14). 지어낸 문항과 가짜 응답으로 실행 → 채점 → 결과표를 돌린다.

조사는 실제 research() 이고 LLM 만 가짜다. 실제 문항 파일은 한국 문항의 ID 와 유형만 읽는다.
"""
from __future__ import annotations

import copy
import json
import sqlite3
from contextlib import closing
from datetime import date, datetime
from types import SimpleNamespace

import httpx
import anthropic
import pytest

from test_research import AS_OF, SHI, World, say, sentence, tool, use
from test_research_team import Team
from xcheck import cli, krnum
from xcheck.research import Deps, Report, centralized, research
from xcheck.research_eval import grading, results, sets
from xcheck.research_eval.frozen import Experiment, FrozenError
from xcheck.research_eval.kits import KoreaKit, Session, USKit, Watched
from xcheck.research_eval.ledger import Ledger
from xcheck.research_eval.runner import run
from xcheck.research_eval.schedule import schedule
from xcheck.research_eval.sets import Bench, Item

NOW = datetime.fromisoformat("2026-12-19T09:00:00+09:00")
SECRET = "비밀정답-4242"
KR_GOLD = {"slots": [{"period": "2025", "value": "672200000000", "unit": "원", "tolerance": "3361000000"}], "sources": []}
GOOD = "정답: 2025년=6,722억원"


def bench(us=("us-a", "us-b", "us-c"), kr=("kr-a", "kr-b"), pilot=None):
    items = {"us": [Item("us", i, "T", f"Question {i}?", SHI, AS_OF) for i in us],
             "kr": [Item("kr", i, "T", f"질문 {i}? 답의 맨 앞에 '정답: 기간=값' 한 줄을 적는다.", SHI, AS_OF) for i in kr]}
    gold = {"us": {i: {"id": i, "answer": SECRET, "rubric": [{"operator": "correctness", "criteria": f"{SECRET}-하나"},
                                                             {"operator": "contradiction", "criteria": f"{SECRET}-둘"}]} for i in us},
            "kr": {i: {"id": i, **KR_GOLD} for i in kr}}
    return Bench(items, gold.__getitem__, pilot or {"us": us[:1], "kr": kr[:1]}, {"us": "u", "kr_questions": "q", "kr_gold": "g"})


class Client(Team):
    """모든 에이전트와 채점자를 흉내 낸다. 조사는 자료를 한 번 찾고 메모를 쓴다."""

    def __init__(self, conclusion=GOOD, met=(True, True), fail=None, grader=None):
        super().__init__(report=say(json.dumps({
            "conclusion": sentence(conclusion, "사실"), "news_regulation": [], "filings_finance": [sentence("공시 (E1)")],
            "business_impact": [], "conflicts": [], "unknowns": []}, ensure_ascii=False)))
        self.met, self.fail, self.grader, self.graded = met, fail, grader, []

    def create(self, **kw):
        if self.fail and (e := self.fail(kw)):
            raise e
        if "tools" in kw:
            with self.lock:
                self.requests.append(("조사", copy.deepcopy(kw)))
            stop, content = say("메모 [E1]") if len(kw["messages"]) > 1 else use(
                tool("list_disclosures") if any(t["name"] == "list_disclosures" for t in kw["tools"]) else tool("search_news", query="수주"))
        elif "criteria" in kw["output_config"]["format"]["schema"]["properties"]:
            self.graded.append(copy.deepcopy(kw))
            stop, content = self.grader or say(json.dumps({"criteria": [
                {"number": n, "reason": "이유", "met": m} for n, m in enumerate(self.met, 1)]}, ensure_ascii=False))
        else:
            return super().create(**kw)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0, cache_creation_input_tokens=0,
                                iterations=None)
        return SimpleNamespace(stop_reason=stop, content=content, model=kw["model"], usage=usage, stop_details=None)


class FakeKit:
    def __init__(self, fatal=()):
        self.fatal, self.opened = list(fatal), []

    def missing(self):
        return []

    def open(self, item, llm, folder):
        self.opened.append((item.id, folder, llm.cache_dir))
        world = World()
        world.articles = []
        world.filings = world.filings[1:]
        base = world.toolset()
        return Session(Deps(llm, base, lambda: NOW, lambda _: None), item.company, lambda: 2, lambda: 1, list(self.fatal))


@pytest.fixture
def lab(tmp_path):
    """고정까지 마친 실험. go(client) 로 실행한다."""
    db = tmp_path / "site.sqlite"
    with closing(sqlite3.connect(db)) as con:
        con.execute("create table t(x)")
    exp = Experiment(tmp_path / "exp")

    class Lab:
        def __init__(self):
            self.exp, self.bench, self.kit, self.lines = exp, bench(), FakeKit(), []
            self.freeze()

        def freeze(self, **kw):
            return exp.freeze(self.bench, source_db=db, at=NOW, **kw)

        @property
        def tasks(self):
            return schedule(self.bench.ids, self.bench.pilot)

        def go(self, client, *, stage=None, cap=100.0):
            return run(exp, self.bench, [t for t in self.tasks if stage in (None, t.stage)], {"us": self.kit, "kr": self.kit},
                       cap_usd=cap, client=client, clock=lambda: NOW, sleep=lambda _: None, log=self.lines.append)

        def tables(self):
            return results.tables(exp, self.tasks, exp.frozen())
    return Lab()


@pytest.fixture(autouse=True)
def filing_value(monkeypatch):
    """공시 목록의 근거에 6,722억원이 적혀 있게 한다(근거 검사를 통과하는 답)."""
    real = World.__init__

    def init(self):
        real(self)
        for f in self.filings:
            f["report_nm"] = "공급계약 6,722억원"
    monkeypatch.setattr(World, "__init__", init)


# --- 전체 흐름 ---

def test_runs_grades_and_compares_both_modes(lab):
    client = Client()
    out = lab.go(client)

    assert (out.ran, out.graded, out.ungraded, out.stopped) == (10, 10, [], "")
    t = lab.tables()
    for name, n in (("us", 3), ("kr", 2)):
        x = t["main"]["sets"][name]
        assert x["questions"] == x["expected"] == n
        assert x["rules"]["primary"]["accuracy"] == {"single": 100, "centralized": 100}
        assert (x["rules"]["primary"]["diff_pp"], x["rules"]["primary"]["ci95_pp"]) == (0, [0, 0])
        assert x["spending"]["single"]["cost_usd"]["total"] > 0 and x["spending"]["single"]["tavily_credits"] == 2 * n
    assert t["main"]["pilot_included"] and not t["pilot_separate"]
    assert "본 결과" in results.report_text(t)
    spent = sum(json.loads(x)["cost_usd"] for f in lab.exp.folder.rglob("*calls.jsonl") for x in f.read_text().splitlines())
    assert lab.exp.ledger.used() == pytest.approx(spent)  # 조사와 채점이 모두 장부에 있다


def test_text_report_lists_every_question_without_the_gold(lab):
    def no_synthesis_for_b(kw):
        if "tools" not in kw and "us-b" in kw["messages"][0]["content"] and "conclusion" in json.dumps(kw["output_config"]):
            return status(400)
    lab.go(Client(fail=no_synthesis_for_b))
    text = results.report_text(lab.tables())
    rows = {x.split("|")[1].strip(): [c.strip() for c in x.split("|")[2:-1]] for x in text.splitlines() if x.startswith(("| us-", "| kr-"))}
    assert set(rows) == {"us-a", "us-b", "us-c", "kr-a", "kr-b"}
    assert rows["us-a"][:2] == ["정답", "completed"] and rows["us-a"][2].startswith("$0.")
    assert rows["us-b"][:2] == ["오답", "failed"] and len(rows["us-b"]) == 6
    assert SECRET not in text and "672200000000" not in text and "6,722" not in text


def test_progress_and_cost_do_not_reveal_correctness(lab):
    texts = []
    for met in ((True, True), (False, True)):
        lab.lines.clear()
        for f in lab.exp.folder.rglob("grade-*.json"):
            f.unlink()
        lab.go(Client(met=met))
        texts.append(("\n".join(x for x in lab.lines if "채점만" not in x and "$" not in x),
                      results.cost_text(lab.exp, lab.tasks, lab.exp.frozen()).split("## 장부")[0]))
    assert texts[0][1] == texts[1][1]
    assert not any("정답" in x for pair in texts for x in pair)


def test_agents_never_see_gold_and_grader_never_sees_the_mode(lab):
    client = Client()
    lab.go(client)

    assert SECRET not in json.dumps([r for _, r in client.requests], ensure_ascii=False, default=vars)
    sent = [json.dumps(g, ensure_ascii=False, sort_keys=True) for g in client.graded]
    assert all(SECRET in x for x in sent) and len(sent) == 6
    assert len(set(sent)) == 3  # 같은 보고서면 두 방식의 채점 요청이 한 글자도 다르지 않다
    for x in sent:
        assert not any(w in x for w in ("single", "centralized", "메인", "담당", "에이전트", "빠진 영역", "E1"))


def test_answer_text_drops_structure_but_keeps_company_facts():
    row = lambda text: sentence(text, "해석", ())  # noqa: E731
    report = Report.model_validate({
        "conclusion": row("AI 에이전트 매출이 늘었다 [E12]"), "news_regulation": [row("뉴스·규제 담당이 추가 조사에서 확인했다 (E1, E2)")],
        "filings_finance": [row("메인 에이전트의 판단")], "business_impact": [], "conflicts": [], "unknowns": [row("세 전문 담당 모두 못 찾음")]})
    text = grading.answer_text(report)
    assert "AI 에이전트 매출이 늘었다" in text
    assert not any(w in text for w in ("E1", "담당", "메인", "추가 조사"))


def test_every_run_starts_without_earlier_caches(lab):
    lab.go(Client())
    caches = [c for _, _, c in lab.kit.opened]
    assert len(set(caches)) == len(caches) == 10
    assert not list(lab.exp.folder.rglob("work"))


# --- 답 형식 ---

@pytest.mark.parametrize("mode", ["single", "centralized"])
@pytest.mark.parametrize("answer,flagged", [(GOOD, False), ("정답: 2025년=6,722억원; 2024년=9,999억원", True)])
def test_requested_answer_line_survives_to_the_grader(lab, tmp_path, mode, answer, flagged):
    """근거 검사에 걸린 답은 '확인 못 함' 표시가 붙지만 사라지지 않는다. 두 방식이 같다."""
    from xcheck.llm import LLM
    session = FakeKit().open(lab.bench.items["kr"][0], LLM(tmp_path / "c", tmp_path / "l.jsonl", _client=Client(answer)), tmp_path)
    r = research("질문", SHI, AS_OF, mode, deps=session.deps)
    assert bool(r.check_failures) is flagged
    text = grading.answer_text(r.report)
    assert answer in text and krnum.grade({"id": "x", **KR_GOLD}, text).correct


# --- 오답 규칙 ---

def stored(stop="completed", missing=(), report=True):
    return {"stop_reason": stop, "missing": [{"area": a, "reason": "이유"} for a in missing], "report": {} if report else None}


@pytest.mark.parametrize("result,primary,strict", [
    (stored(), True, True), (stored("budget", ["전체"]), True, False), (stored("max_calls"), True, False),
    (stored(missing=["점검"]), True, False), (stored("agent_failed"), True, False), (stored("failed", report=False), False, False)])
def test_both_scoring_rules(result, primary, strict):
    assert grading.scores(result, {"correct": True}) == {"primary": primary, "strict": strict}
    assert grading.scores(result, {"correct": False}) == {"primary": False, "strict": False}


def test_interrupted_run_is_still_graded_and_failed_run_is_wrong_without_a_call(lab):
    def broken(kw):
        if "tools" not in kw and "conclusion" in kw["output_config"]["format"]["schema"]["properties"]:
            return status(400)
    client = Client(fail=broken)
    out = lab.go(client)
    assert out.graded == 10 and not client.graded
    x = lab.tables()["main"]["sets"]
    assert x["us"]["reasons"]["single"] == {"no_report": 3} and x["kr"]["reasons"]["centralized"] == {"no_answer": 2}
    assert x["us"]["rules"]["primary"]["correct"] == {"single": 0, "centralized": 0}


def test_flagged_answers_count_as_correct_and_are_counted():
    def row(mode, flagged, right=True):
        checks = [{"section": "한 줄 결론", "text": "", "reason": ""}] if flagged else []
        saved = {"result": {**stored(), "check_failures": checks, "cost_usd": 0.1, "seconds": 1}}
        return results.Row(SimpleNamespace(set="kr", id="q", mode=mode), saved, {"correct": right})

    x = results.compare([row("single", True), row("centralized", False)], 1)
    assert x["rules"]["primary"]["correct"] == {"single": 1, "centralized": 1}
    assert x["flagged_correct"] == {"single": 1, "centralized": 0}
    wrong = results.compare([row("single", True, right=False), row("centralized", False)], 1)
    assert wrong["flagged_correct"] == {"single": 0, "centralized": 0}


def test_partial_rubric_is_wrong_and_ratio_is_kept():
    gold = {"answer": "a", "rubric": [{"operator": o, "criteria": c} for o, c in (
        ("correctness", "1"), ("correctness", "2"), ("contradiction", "3"))]}
    g = _grade(gold, (True, False, True))
    assert (g["correct"], g["met_ratio"]) == (False, 0.5)
    assert _grade(gold, (True, True, False))["correct"] is False
    assert _grade(gold, (True, True, True))["correct"] is True


def _grade(gold, met, tmp=None):
    from pathlib import Path

    from xcheck.llm import LLM
    from xcheck.research import Budget
    import tempfile
    folder = Path(tempfile.mkdtemp())
    return grading.grade_us(LLM(folder / "c", folder / "l", _client=Client(met=met)), Budget(grading.CAP_USD, 0.0), lambda: NOW,
                            lambda _: None, "q", gold, "글")


# --- 이어서 하기, 총액, 설정 ---

def status(code, message="err"):
    cls = {400: anthropic.BadRequestError, 401: anthropic.AuthenticationError, 429: anthropic.RateLimitError}.get(code, anthropic.APIStatusError)
    return cls(message, response=httpx.Response(code, request=httpx.Request("POST", "https://x")), body=None)


def test_pilot_then_rest_and_finished_items_are_never_sent_again(lab):
    assert lab.go(Client(), stage="pilot").ran == 4
    assert {t.id for t in lab.tasks if t.stage == "pilot"} == {"us-a", "kr-a"}
    second = Client()
    assert lab.go(second, stage="rest").ran == 6
    assert not any("us-a?" in json.dumps(r, ensure_ascii=False, default=vars) for _, r in second.requests)
    used, third = lab.exp.ledger.used(), Client()
    out = lab.go(third)
    assert (out.ran, out.graded, third.requests, third.graded) == (0, 0, [], []) and lab.exp.ledger.used() == used


def test_total_cap_covers_grading_and_stops_before_it_could_be_exceeded(lab):
    out = lab.go(Client(), cap=1.79)  # 첫 실행의 최대 비용이 조사 $1.20 + 채점 $0.60
    assert out.ran == 0 and "총액 상한" in out.stopped
    out = lab.go(Client(), cap=1.9)
    assert 0 < out.ran < 10 and out.stopped and lab.exp.ledger.used() <= 1.9
    assert lab.go(Client()).stopped == "" and len(list(lab.exp.folder.rglob("grade-*.json"))) == 10


def test_ungraded_reports_are_graded_next_time_without_a_new_run(lab):
    out = lab.go(Client(grader=say("{}")))
    assert len(out.ungraded) == 6 and lab.tables()["main"]["sets"]["us"]["questions"] == 0
    client = Client()
    out = lab.go(client)
    assert (out.ran, out.graded, client.requests) == (0, 6, [])


def test_account_problem_stops_everything_and_is_not_an_answer(lab):
    out = lab.go(Client(fail=lambda kw: status(401)))
    assert out.ran == 0 and "계정" in out.stopped
    assert not list(lab.exp.folder.glob("runs/*/*/*/result.json"))
    assert lab.go(Client()).ran == 10


@pytest.mark.parametrize("code, message", [
    (400, "You have reached your specified API usage limits. You will regain access on 2027-01-01 at 00:00 UTC."),
    (400, "You have reached your specified workspace API usage limits. You will regain access on 2027-01-01 at 00:00 UTC."),
    (429, "You have reached your API usage limits: your organization has crossed its monthly API usage threshold"),
    (402, "Error code: 402 - {'type': 'error', 'error': {'type': 'billing_error', 'message': 'x'}}"),
])
def test_spend_limits_are_account_problems(lab, code, message):
    out = lab.go(Client(fail=lambda kw: status(code, message)))
    assert out.ran == 0 and "계정" in out.stopped


def test_ordinary_rate_limit_is_not_an_account_problem(lab):
    out = lab.go(Client(fail=lambda kw: status(429, "This request would exceed your organization's rate limit")), stage="pilot")
    assert "계정" not in out.stopped


def test_exhausted_data_service_discards_the_run_but_keeps_its_cost(lab):
    lab.kit = FakeKit(fatal=["Tavily 432"])
    out = lab.go(Client())
    assert out.ran == 0 and "Tavily 432" in out.stopped and lab.exp.ledger.used() > 0


def test_silent_failure_becomes_a_wrong_answer_on_the_third_try(lab):
    silent = Client(fail=lambda kw: status(400))
    assert [lab.go(silent, stage="pilot").ran for _ in range(2)] == [0, 0]
    out = lab.go(silent, stage="pilot")
    assert out.ran == 1  # 세 번째에 첫 문항이 실패로 끝나고 다음 문항에서 다시 멈춘다


def test_changed_config_is_refused_and_a_new_one_leaves_the_pilot_out(lab, monkeypatch):
    lab.go(Client(), stage="pilot")
    old = lab.exp.frozen()["run_id"]
    monkeypatch.setattr(centralized, "REVIEW_SYSTEM", "바뀐 프롬프트")
    with pytest.raises(FrozenError, match="run.prompts.점검"):
        lab.go(Client(), stage="rest")
    with pytest.raises(FrozenError, match="--new-config"):
        lab.freeze()
    assert lab.freeze(new_config=True)["run_id"] != old

    lab.go(Client(), stage="rest")
    t = lab.tables()
    assert not t["main"]["pilot_included"]
    assert {q["id"] for s in t["main"]["sets"].values() for q in s["per_question"]} == {"us-b", "us-c", "kr-b"}
    assert [(b["run_id"], b["sets"]["us"]["questions"]) for b in t["pilot_separate"]] == [(old, 1)]


def imported_modules(*roots):
    """roots 가 (함수 안에서라도) import 하는 xcheck 모듈 전부. 코드를 실행하지 않고 글로 읽는다."""
    import ast
    from xcheck.research_eval.frozen import SRC

    def name(path):
        parts = path.relative_to(SRC.parent).with_suffix("").parts
        return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)

    files = {name(p): p for p in SRC.rglob("*.py")}
    seen, queue = set(), list(roots)
    while queue:
        module = queue.pop()
        if module in seen:
            continue
        seen.add(module)
        package = module if files[module].name == "__init__.py" else module.rpartition(".")[0]
        for node in ast.walk(ast.parse(files[module].read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                up = package.split(".")[:len(package.split(".")) - node.level + 1] if node.level else []
                base = ".".join([*up, *([node.module] if node.module else [])])
                found = [base, *(f"{base}.{a.name}" for a in node.names)]
            else:
                continue
            queue += [x for x in found if x in files]
    return {files[m].relative_to(SRC).as_posix() for m in seen}


def test_every_module_a_run_can_reach_is_in_the_config_hash(lab):
    """새 모듈을 조사나 채점이 쓰게 되면 해시에 넣거나, 결과와 상관없는 이유를 아래에 적는다."""
    unrelated = {"research_eval/frozen.py": "해시를 만들고 파일을 두는 곳", "research_eval/ledger.py": "총액 장부",
                 "__init__.py": "빈 파일", "research_eval/__init__.py": "설명글", "krnum/__init__.py": "이름만 다시 내보냄"}
    frozen = lab.exp.frozen()
    hashed = {*frozen["run"]["sources"], *frozen["grade"]["sources"]}
    reached = imported_modules("xcheck.research_eval.runner")
    assert {"research_eval/sets.py", "dart_api/command.py", "research/korea.py", "verify/engine.py"} <= reached
    assert reached - hashed == set(unrelated)


def test_changed_task_text_changes_the_config(lab, monkeypatch):
    from xcheck.research import core
    real = core.task_text
    monkeypatch.setattr(core, "task_text", lambda *a: real(*a) + "\n덧붙임")
    with pytest.raises(FrozenError, match="run.questions.tasks"):
        lab.go(Client())


def test_changed_grading_rule_also_changes_the_config(lab, monkeypatch):
    monkeypatch.setattr(grading, "SYSTEM", "다른 채점")
    with pytest.raises(FrozenError, match="grade.us_grader.prompt"):
        lab.go(Client())


def test_two_runs_cannot_share_an_experiment(lab):
    with lab.exp.lock(), pytest.raises(FrozenError, match="다른 실행"):
        lab.go(Client())


def test_ledger_keeps_the_hold_of_a_dead_process(tmp_path):
    ledger = Ledger(tmp_path / "l.sqlite", lambda: NOW)
    a, b = ledger.reserve(2.0, [("조사", "k", 1.0), ("채점", "k", 0.6)])
    assert ledger.reserve(2.0, [("조사", "k2", 0.5)]) is None
    ledger.settle(a, 0.2, 0.1)
    assert ledger.recover() == 1 and ledger.used() == pytest.approx(0.9)
    ledger.settle(b, 0.0)  # 이미 끝난 예약은 바뀌지 않는다
    assert ledger.used() == pytest.approx(0.9)


# --- 순서, 문항, 도구 묶음 ---

def test_modes_are_adjacent_and_each_goes_first_half_of_the_time():
    ids = {"us": sets.us_ids(), "kr": [q["id"] for q in krnum.load_questions()]}
    tasks = schedule(ids, sets.PILOT)
    assert len(set(tasks)) == 200 and all(t.stage == "pilot" for t in tasks[:20]) and all(t.stage == "rest" for t in tasks[20:])
    assert all(a.id == b.id and a.mode != b.mode and a.first and not b.first for a, b in zip(tasks[::2], tasks[1::2]))
    for name in ids:
        assert sum(t.first and t.mode == "single" for t in tasks if t.set == name) == 25


def test_korean_pilot_follows_the_stated_rule():
    items = [Item("kr", q["id"], " ".join(q["type"].split()), "", SHI, AS_OF) for q in krnum.load_questions()]
    assert sets.pick_pilot(items) == sets.PILOT["kr"] and len({i.type for i in items if i.id in sets.PILOT["kr"]}) == 5


def us_file(rows=50, rubric='[{""operator"": ""correctness"", ""criteria"": ""c""}]'):
    head = ",".join(sets.US_COLUMNS)
    return "\n".join([head, *(f'Q{n},A,T,5,"{rubric}"' for n in range(rows))]).encode()


def test_us_file_must_match_the_pinned_original(monkeypatch):
    with pytest.raises(sets.SetError, match="고정한 원본"):
        sets.parse_us(us_file())
    for data, ok in ((us_file(), True), (us_file(49), False), (us_file(rubric="[]"), False), (us_file(rubric="x"), False)):
        monkeypatch.setattr(sets, "US_SHA256", sets.sha256(data))
        if ok:
            rows = sets.parse_us(data)
            assert [rows[0]["id"], rows[-1]["id"]] == ["us-01", "us-50"]
        else:
            with pytest.raises(sets.SetError):
                sets.parse_us(data)


def test_kits_start_clean_and_block_question_text(tmp_path, monkeypatch):
    for k, v in {"TAVILY_API_KEY": "k", "XCHECK_SEC_CONTACT": "Test Research admin@example.test", "DART_API_KEY": "k",
                 "NAVER_HUB_CLIENT_ID": "i", "NAVER_HUB_CLIENT_SECRET": "s"}.items():
        monkeypatch.setenv(k, v)
    item = Item("us", "us-x", "T", "What did Acme earn?", sets.US_COMPANY, date(2025, 4, 7))
    s = USKit((item.question,)).open(item, None, tmp_path)
    assert s.deps.toolset.blocklist.text("copy: what did  ACME earn? 42") and s.company.stock_code == ""

    db, corps = tmp_path / "frozen.sqlite", tmp_path / "corp.json"
    sqlite3.connect(db).close()
    db.write_bytes(b"frozen")
    corps.write_text(json.dumps({"companies": [{"corp_code": "00126478", "corp_name": "삼성중공업", "stock_code": "010140"}]}))
    folder = tmp_path / "attempt"
    folder.mkdir()
    s = KoreaKit(db, corps).open(Item("kr", "k", "T", "q", SHI, AS_OF), None, folder)
    assert s.company.corp_code == "00126478"
    files = [p.name for p in (folder / "work").rglob("*") if p.is_file()]
    assert files == ["dart_2026.sqlite"]  # 사이트에 저장된 판정과 분석은 없다
    (folder / "work/live/dart_2026.sqlite").write_bytes(b"changed")
    assert db.read_bytes() == b"frozen"


def test_watched_client_notes_only_errors_that_must_stop_the_study():
    def fail(x):
        raise RuntimeError(x)
    noted = []
    w = Watched(SimpleNamespace(search=fail, size=3), noted, lambda e: "한도" if str(e) == "quota" else None)
    for x in ("quota", "no data"):
        with pytest.raises(RuntimeError):
            w.search(x)
    assert noted == ["한도"] and w.size == 3


@pytest.mark.parametrize("code, stops, calls", [(403, True, 1), (429, True, 3), (404, False, 1), (503, False, 3)])
def test_sec_refusals_stop_the_study(tmp_path, monkeypatch, code, stops, calls):
    """403(연락처·차단)과 다시 불러도 남은 429 는 그 뒤의 모든 문항에 똑같이 일어난다."""
    from xcheck.research.sec_client import SecError
    monkeypatch.setenv("TAVILY_API_KEY", "k")
    monkeypatch.setenv("XCHECK_SEC_CONTACT", "Test Research admin@example.test")
    s = USKit(()).open(Item("us", "x", "T", "q", sets.US_COMPANY, date(2025, 4, 7)), None, tmp_path)
    sec, seen = s.deps.toolset.sec, []
    sec._client._http = httpx.Client(transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(code)))
    sec._client._sleep = lambda _: None
    with pytest.raises(SecError):
        sec.companies()
    assert len(seen) == calls and s.fatal == ([f"SEC {code}"] if stops else [])


def naver(*answers):
    """차례로 답하는 NAVER. 답은 (HTTP 상태, errorCode) 또는 None(정상)."""
    from xcheck.news_api import NaverHubNewsClient
    turns = list(answers)

    def handler(req):
        turn = turns.pop(0)
        return (httpx.Response(200, json={"items": []}) if turn is None
                else httpx.Response(turn[0], json={"error": {"errorCode": turn[1], "message": "m"}}))
    return NaverHubNewsClient("i", "s", transport=httpx.MockTransport(handler)), turns


@pytest.mark.parametrize("answers, waits, fatal", [
    ([(429, "420"), (429, "410"), None], 2, []),                  # 잠깐 몰린 것
    ([(429, "420")] * 4, 3, ["NAVER 429"]),                        # 물러나도 계속된다
    ([(429, "400")], 0, ["NAVER 429"]),                            # 한도를 다 씀
    ([(401, "200")], 0, ["NAVER 401"]),
    ([(400, "SE01")], 0, []),
])
def test_naver_rate_limit_backs_off_before_stopping_the_study(answers, waits, fatal):
    from xcheck.news_api import NaverHubError
    from xcheck.research_eval.kits import watched_news
    client, turns = naver(*answers)
    noted, slept = [], []
    w = watched_news(client, noted, slept.append)
    if answers[-1] is None:
        assert w.search("q") == []
    else:
        with pytest.raises(NaverHubError):
            w.search("q")
    assert (len(slept), noted, turns) == (waits, fatal, []) and slept == sorted(slept)


# --- 명령줄 ---

def test_cli_is_dry_run_by_default_and_send_needs_a_cap(capsys, monkeypatch):
    for k in ("TAVILY_API_KEY", "XCHECK_SEC_CONTACT", "DART_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    assert cli.main(["research-eval", "run", "--stage", "pilot"]) == 0
    out = capsys.readouterr().out
    assert "남은 조사 20회" in out and "$30.00" in out and "dry-run" in out and "TAVILY_API_KEY" in out and "DART_API_KEY" in out
    assert cli.main(["research-eval", "run", "--stage", "pilot", "--send"]) == 2
    assert "--total-cap-usd" in capsys.readouterr().err
    assert cli.main(["research-eval", "run", "--stage", "pilot", "--send", "--total-cap-usd", "30"]) == 2  # 빠진 설정이 있으면 보내지 않는다

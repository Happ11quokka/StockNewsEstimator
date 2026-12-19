"""종합 분석의 점검, 추가 조사 한 번, 부분 보고서 (multi-agent-analysis 티켓 06). research() 경계에서 본다."""
from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

from test_research import CONTRACT, REPORT, World, api_error, article, long_world, say, sentence, status_error, tool, use
from test_research_team import BUSINESS, FILINGS, NEWS, Team, no_threads_left, realistic_tokens, reviewed, run  # noqa: F401
from xcheck.research import Budget

MORE_FILINGS = ("filings_finance", "정정 공시를 안 봄", "정정 공시 확인")
MORE_NEWS = ("news_regulation", "규제가 빠짐", "규제 기사 확인")
MORE_BUSINESS = ("business_impact", "수주잔고가 빠짐", "수주잔고 확인")


def first_message(request) -> str:
    return request["messages"][0]["content"]


# --- 점검과 추가 조사 ---

def test_enough_goes_straight_to_the_report(run):  # noqa: F811
    script = Team()
    r = run(script)
    assert [w for w, _ in script.requests][-2:] == ["점검", "종합"] and len(script.requests) == 6
    assert r.review.status == "enough" and r.missing == [] and not r.partial and r.stop_reason == "completed"
    seen = first_message(script.of("점검")[0])
    assert all(f"{who} 메모" in seen for who in (NEWS, FILINGS, BUSINESS))


def test_only_the_agent_with_a_gap_runs_again_and_only_once(run):  # noqa: F811
    script = Team(review=reviewed(MORE_FILINGS), filings=[use(tool("list_disclosures")), say("첫 메모 [E1]"), say("추가 메모")])
    events = []
    r = run(script, progress=events.append)

    assert [(f.agent, f.round, f.text) for f in r.findings] == [
        (NEWS, 1, f"{NEWS} 메모"), (FILINGS, 1, "첫 메모 [E1]"), (BUSINESS, 1, f"{BUSINESS} 메모"), (FILINGS, 2, "추가 메모")]
    assert (len(script.of(NEWS)), len(script.of(FILINGS)), len(script.of(BUSINESS)), len(script.of("점검"))) == (1, 3, 1, 1)
    again = script.of(FILINGS)[2]
    assert len(again["messages"]) == 1  # 새 대화
    for part in ("정정 공시 확인", "첫 메모 [E1]", '"id": "E1"', CONTRACT, "수주는?"):
        assert part in first_message(again)
    assert {(e.agent, e.round) for e in events if e.round > 1} == {(FILINGS, 2)}
    final = first_message(script.of("종합")[0])
    assert "첫 메모 [E1]" in final and "추가 메모" in final
    assert r.review.status == "more" and [x.area for x in r.review.follow_ups] == [FILINGS]
    assert not r.partial and r.to_json()["review"]["follow_ups"][0]["skipped"] == ""


def test_repeated_follow_ups_for_one_agent_run_once(run):  # noqa: F811
    script = Team(review=reviewed(MORE_FILINGS, MORE_FILINGS))
    r = run(script)
    assert len(script.of(FILINGS)) == 2 and len(r.review.follow_ups) == 1


def test_review_sees_where_each_agent_stopped(run):  # noqa: F811
    script = Team(news=[say("잘린 메모", "max_tokens")], filings=[use(tool("list_disclosures")), status_error(400)],
                  business=[use(tool("search_news", query=str(i))) for i in range(40)])
    run(script)
    rows = json.loads(first_message(script.of("점검")[0]).split("<조사 결과>\n")[1].split("\n</조사 결과>")[0])
    ended = {x["name"]: x["ended"] for x in rows}
    assert "잘림" in ended[NEWS] and "실패" in ended[FILINGS] and "횟수" in ended[BUSINESS]
    assert [e["id"] for e in rows[1]["evidence"]] and rows[1]["memo"] == "(메모 없이 끝남)"


def test_second_round_fills_what_the_first_one_missed(run):  # noqa: F811
    script = Team(review=reviewed(MORE_FILINGS), filings=[status_error(400), say("다시 조사한 메모")])
    r = run(script)
    assert r.missing == [] and r.stop_reason == "completed" and r.report is not None


def test_failed_second_round_keeps_the_first_result(run):  # noqa: F811
    script = Team(review=reviewed(MORE_FILINGS), filings=[say("첫 메모"), status_error(400)])
    r = run(script)
    assert r.report is not None and r.partial and [m.area for m in r.missing] == [FILINGS]
    assert "추가 조사" in r.missing[0].reason and "첫 메모" in first_message(script.of("종합")[0])


@pytest.mark.parametrize("answer", [status_error(400), ("refusal", []), say("{}"), say('{"conf', "max_tokens")])
def test_review_failure_still_writes_the_report(run, answer):  # noqa: F811
    script = Team(review=answer)
    r = run(script)
    assert r.report is not None and r.error is None and r.review.status == "failed" and len(r.findings) == 3
    assert [m.area for m in r.missing] == ["점검"] and r.partial


# --- 금액과 시간 ---

class Priced(Team):
    """실제에 가까운 비용: 앞 대화는 캐시에서 읽고 새로 붙은 글만 캐시에 쓴다. 출력은 900(도구)~2,200(메모) 토큰."""

    def __init__(self, turn, **kw):
        super().__init__(**kw)
        self.turn, self.before, self.n = turn, {}, 0

    def create(self, **kw):
        who = self.who(kw)
        with self.lock:
            self.n += 1
            if who in self.turns:
                again = "추가 조사입니다" in first_message(kw)
                done = kw.get("tool_choice") or (again and len(kw["messages"]) >= 3)  # 추가 조사는 한 번 읽고 메모
                self.turns[who] = [say("메" * 1500) if done else self.turn(who, self.n)]
            size = realistic_tokens({k: v for k, v in kw.items() if k != "fallbacks"})
            key = (who, first_message(kw))
            old, self.before[key] = self.before.get(key, 0), size
        msg = super().create(**kw)
        msg.usage = SimpleNamespace(input_tokens=0, output_tokens=900 if msg.stop_reason == "tool_use" else 2200,
                                    cache_read_input_tokens=old, cache_creation_input_tokens=size - old, iterations=None)
        return msg


def endless(who, n):
    """끝없이 조사한다. 뉴스는 기사 20건, 나머지는 공시 원문 한 부분(6,000자)씩."""
    if who == NEWS:
        return use(tool("search_news", f"s{n}", query=str(n), limit=20))
    return use(tool("list_disclosures", f"l{n}"), tool("read_disclosure", f"r{n}", rcept_no=CONTRACT, part=n))


def heavy_world():
    world = long_world()
    world.articles = [article(i, "Fri, 02 Oct 2026 09:00:00 +0900", "요약" * 40) for i in range(60)]
    return world


def test_heavy_first_round_starves_no_role_and_leaves_a_second_round(run):  # noqa: F811
    script, budget = Priced(endless, review=reviewed(MORE_FILINGS)), Budget()
    r = run(script, heavy_world(), budget=budget)
    by_round = {(f.agent, f.round): f for f in r.findings}
    assert all(by_round[who, 1].evidence_ids for who in (NEWS, FILINGS, BUSINESS))
    spent = {who: sum(c.cost_usd for c in r.calls if c.agent == who) for who in (NEWS, BUSINESS)}
    assert max(spent.values()) < 0.26  # 한 담당이 첫 조사 금액(약 $0.53)을 다 쓰지 않는다
    assert r.review.status == "more" and by_round[FILINGS, 2].stop_reason == "completed"
    assert {m.area for m in r.missing} == {NEWS, BUSINESS} and r.stop_reason == "budget"
    assert r.report is not None and budget.committed_usd == pytest.approx(r.cost_usd) and r.cost_usd <= budget.cap_usd


def test_money_left_by_early_finishers_goes_to_the_one_still_working(run):  # noqa: F811
    calls = {}
    for name, others in (("alone", say("메모")), ("together", None)):
        script = Priced(lambda who, n: endless(who, n) if who == FILINGS or others is None else others)
        r = run(script, heavy_world())
        calls[name] = sum(c.cost_usd for c in r.calls if c.agent == FILINGS)
    assert calls["alone"] > calls["together"]


def test_follow_ups_without_money_are_skipped_with_a_reason(run):  # noqa: F811
    script = Team(review=reviewed(MORE_FILINGS, MORE_NEWS))
    r = run(script, budget=Budget(0.60, synthesis_usd=0.40))  # 조사 $0.20: 첫 호출은 되지만 추가 조사는 안 된다
    assert len(script.of(FILINGS)) == len(script.of(NEWS)) == 1 and r.report is not None
    assert [(m.area, "금액" in m.reason) for m in r.missing] == [(FILINGS, True), (NEWS, True)]
    assert all(x.skipped for x in r.review.follow_ups)


def test_most_urgent_follow_up_gets_the_money(run):  # noqa: F811
    script = Team(review=reviewed(MORE_BUSINESS, MORE_FILINGS, MORE_NEWS))
    r = run(script, budget=Budget(0.64, synthesis_usd=0.40))  # 조사 $0.24 가운데 첫 조사와 점검이 약 $0.02
    assert [bool(x.skipped) for x in r.review.follow_ups] == [False, True, True]
    assert (len(script.of(BUSINESS)), len(script.of(FILINGS)), len(script.of(NEWS))) == (2, 1, 1)


def test_time_limit_waits_for_calls_in_flight_then_reports(run):  # noqa: F811
    """셋의 첫 호출이 떠 있는 동안 시간이 지난다. 호출은 정산되고, 도구와 다음 호출은 시작하지 않는다."""
    budget, gate, late = Budget(), threading.Barrier(3), threading.Event()
    expire = budget.expire_when
    budget.expire_when = lambda _: expire(late.is_set)

    def slow():
        gate.wait(10)
        late.set()
        return use(tool("search_news", query="가"))

    script = Team(news=[slow], filings=[slow], business=[slow])
    r = run(script, budget=budget)
    assert [w for w, _ in script.requests].count("종합") == 1 and len(script.requests) == 5 and r.evidence == []
    assert r.report is not None and r.stop_reason == "time" and r.review.status == "skipped"
    assert {m.area for m in r.missing} == {NEWS, FILINGS, BUSINESS, "점검"}
    assert all("시간" in m.reason for m in r.missing)
    assert no_threads_left() and budget.committed_usd == pytest.approx(r.cost_usd) and r.cost_usd > 0


# --- 부분 보고서와 실패 ---

@pytest.mark.parametrize("failed", [{"filings": FILINGS}, {"filings": FILINGS, "news": NEWS}])
def test_partial_report_names_missing_areas_and_reasons(run, failed):  # noqa: F811
    script = Team(**{k: [status_error(400)] for k in failed})
    r = run(script)
    assert r.report is not None and r.error is None and r.partial and r.stop_reason == "agent_failed"
    assert {m.area for m in r.missing} == set(failed.values()) and all("실패" in m.reason for m in r.missing)
    assert r.to_json()["partial"] is True and {m["area"] for m in r.to_json()["missing"]} == set(failed.values())


def test_one_failure_does_not_stop_the_others(run):  # noqa: F811
    failed = threading.Event()

    def after():
        assert failed.wait(10)
        return use(tool("search_news", query="가"))

    r = run(Team(filings=[api_error()], news=[after, say("뉴스 메모")]),
            progress=lambda e: failed.set() if (e.agent, e.status) == (FILINGS, "failed") else None)
    assert r.findings[0].text == "뉴스 메모" and r.findings[0].stop_reason == "completed"
    assert r.report is not None and r.unconfirmed_usd > 0.1


def test_all_three_failing_returns_the_stage_without_a_report(run):  # noqa: F811
    script, budget = Team(**{k: [status_error(400)] for k in ("news", "filings", "business")}), Budget()
    r = run(script, budget=budget)
    assert r.report is None and r.error.stage == "조사" and r.stop_reason == "failed" and not r.partial
    assert {w for w, _ in script.requests} == {"계획", NEWS, FILINGS, BUSINESS}  # 점검도 종합도 부르지 않는다
    assert {m.area for m in r.missing} == {NEWS, FILINGS, BUSINESS}
    assert no_threads_left() and budget.committed_usd == pytest.approx(r.cost_usd)


def test_synthesis_failure_returns_findings_and_missing_areas(run):  # noqa: F811
    r = run(Team(report=status_error(400), filings=[status_error(400)], news=[use(tool("search_news", query="가")), say("뉴스 메모")]))
    assert r.report is None and r.error.stage == "종합" and r.stop_reason == "failed"
    assert "뉴스 메모" in [f.text for f in r.findings] and r.evidence and [m.area for m in r.missing] == [FILINGS]


@pytest.mark.parametrize("round", [1, 2])
def test_code_errors_are_raised_not_reported_as_partial(run, round):  # noqa: F811
    turns = [lambda: "응답이 아님"] if round == 1 else [say("메모"), lambda: "응답이 아님"]
    budget = Budget()
    with pytest.raises(ValueError):
        run(Team(filings=turns, review=reviewed(MORE_FILINGS)), budget=budget)
    assert no_threads_left() and budget.committed_usd == pytest.approx(budget.spent_usd + budget.unconfirmed_usd)


# --- 어긋나는 점 ---

def test_conflicts_found_in_review_reach_the_report_with_both_sides(run):  # noqa: F811
    conflict = "기사 [E1]와 공시 [E2]의 금액이 다름"
    report = say(json.dumps({**REPORT, "conflicts": [sentence("금액이 다르다", "해석", ("E1", "E2"))]}, ensure_ascii=False))
    script = Team(review=reviewed(conflicts=[conflict]), report=report,
                  news=[use(tool("search_news", query="가"), tool("search_news", "b", query="나")), say("메모")])
    r = run(script, World())
    assert conflict in first_message(script.of("종합")[0]) and r.review.conflicts == (conflict,)
    assert [s.evidence_ids for s in r.report.conflicts] == [["E1", "E2"]]


def test_cli_shows_missing_areas(run):  # noqa: F811
    from xcheck.research.cli import render
    out = render(run(Team(filings=[status_error(400)])))
    assert "부분 보고서" in out and f"- {FILINGS}: " in out.split("## 빠진 영역")[1]

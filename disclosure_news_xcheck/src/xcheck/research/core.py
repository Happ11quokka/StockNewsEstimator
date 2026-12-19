"""종합 분석의 주 경계 research(). 사이트, 명령줄, 연구가 같은 함수를 쓴다."""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable

from xcheck.llm import LLM, max_cost
from xcheck.timeutil import KST, now_kst

from . import centralized
from .agent import Run, investigate, model
from .budget import Budget
from .synthesis import synthesize
from .types import (ENDED, CheckFailure, Company, Findings, Missing, ProgressEvent, Report, ResearchResult, Review, StageError,
                    Stop, ToolContext, Toolset)

DEFAULT_QUESTION = "최근 상황과 사업 영향은?"
MODES = ("single", "centralized")
SINGLE = "single"  # 단일 에이전트의 이름(기록·진행 보고)
WHOLE = "전체"  # 단일 방식에서 빠진 영역의 이름
TIME_LIMIT_S = 600.0  # 조사(계획·점검·추가 조사 포함)에서 새 호출과 도구를 시작할 수 있는 시간


@dataclass(frozen=True)
class Deps:
    """주입받는 것. 테스트는 가짜 클라이언트를 꽂은 LLM 과 고정 시계를 넣는다."""
    llm: LLM
    toolset: Toolset
    clock: Callable[[], datetime] = now_kst
    sleep: Callable[[float], None] = time.sleep  # 재시도 전 대기


def research(question: str, company: Company, as_of: date, mode: str = "single",
             progress: Callable[[ProgressEvent], None] | None = None, *, deps: Deps,
             budget: Budget | None = None, time_limit_s: float = TIME_LIMIT_S) -> ResearchResult:
    """질문 하나를 조사해 보고서를 낸다. 질문이 비어 있으면 DEFAULT_QUESTION.

    조사가 일부 실패하거나 금액·시간 상한에 닿으면 모은 자료로 부분 보고서를 쓰고 missing 에 영역과 이유를 남긴다. 실패한
    에이전트도 자료를 모았으면 결과로 친다(두 방식 공통). 아무 에이전트도 자료를 남기지 못했거나, 계획이나 종합이 실패하면
    예외 대신 report=None, error(단계·사유)와 그때까지의 조사 메모·근거·비용을 돌려준다. 코드 오류는 그대로 예외다.
    single 은 에이전트 하나가 모든 도구로 조사하고, centralized 는 메인이 세 전문 에이전트에게 나눠 맡긴다. 모델, 상한,
    종합 단계, 보고서 형식, 근거 검사는 같다. centralized 는 첫 조사 뒤 메인이 점검해 추가 조사를 한 번까지 시킨다.
    progress 는 조사하는 스레드에서 바로 불린다(centralized 는 여러 스레드지만 한 번에 하나씩).
    budget 은 이 실행 하나의 상한이다(기본 $1.20, 실행마다 새로 만든다). 넘겨주면 research 가 예외로 끝나도 부르는 쪽이
    budget.committed_usd 로 쓴 금액을 알 수 있다.
    time_limit_s 가 지나면 조사의 새 LLM 호출과 도구를 시작하지 않고 종합으로 넘어간다. 보낸 호출은 끊지 않고 응답을
    기다려 정산하고 종합은 그 뒤에 하므로, 전체 시간은 이보다 길 수 있다.
    """
    if mode not in MODES:
        raise ValueError(f"지원하지 않는 방식: {mode}")
    started = deps.clock()
    if as_of > started.astimezone(KST).date():
        raise ValueError("기준일은 오늘보다 뒤일 수 없습니다")
    max_cost(model(), 0, 0)  # 최대 비용을 모르는 모델이면 시작하지 않는다(ValueError)
    question = (question or "").strip() or DEFAULT_QUESTION
    run = Run(deps.llm, deps.clock, progress or (lambda _: None), budget or Budget(), deps.sleep)
    run.budget.expire_when(lambda: (deps.clock() - started).total_seconds() >= time_limit_s)
    ctx = ToolContext(company, as_of, run.evidence, run.budget, run.record)

    findings: list[Findings] = []
    report: Report | None = None
    failures: list[CheckFailure] = []
    error: StageError | None = None
    review: Review | None = None
    stop = Stop.FAILED
    task = task_text(question, company, as_of)
    tools = deps.toolset.build(ctx)
    if mode == "centralized":
        centralized.check_roles(deps.toolset.roles, tools)
    writer = centralized.MAIN if mode == "centralized" else SINGLE
    try:
        if mode == "centralized":
            review = centralized.investigate_team(run, task=task, tools=tools, roles=deps.toolset.roles, findings=findings)
        else:
            findings.append(investigate(run, agent=SINGLE, task=task, tools=tools, guide=deps.toolset.guide))
        if all(f.lost for f in findings):
            raise StageError("조사", " / ".join(dict.fromkeys(f.reason for f in findings)))
        report, failures = synthesize(run, agent=writer, question=question, company=company, as_of=as_of,
                                      findings=findings, scope_note=deps.toolset.scope_note,
                                      conflicts=review.conflicts if review else ())
        stop = _stop_reason(findings)
    except StageError as e:
        error = e
    return ResearchResult(question=question, company=company, as_of=as_of, mode=mode, started_at=started,
                          seconds=round((deps.clock() - started).total_seconds(), 2), stop_reason=stop, report=report,
                          findings=findings, evidence=run.evidence.all(), calls=run.calls, error=error,
                          missing=_missing(findings, review), review=review, check_failures=failures, cost_usd=round(run.budget.spent_usd, 6),
                          unconfirmed_usd=round(run.budget.unconfirmed_usd, 6))


def _last(findings: list[Findings]) -> dict[str, Findings]:
    """에이전트 → 마지막 조사. 추가 조사를 끝까지 마쳤으면 첫 조사가 멈춘 것은 채워졌다고 본다."""
    return {f.agent: f for f in findings}


def _stop_reason(findings: list[Findings]) -> Stop:
    """보고서가 있을 때의 종료 이유. 여러 에이전트 가운데 하나라도 끝까지 조사하지 못했으면 그 이유, 여럿이면 앞의 것."""
    reasons = {f.stop_reason for f in _last(findings).values()}
    if Stop.FAILED in reasons:
        return Stop.AGENT_FAILED
    return next((r for r in (Stop.TIME, Stop.BUDGET, Stop.MAX_TOKENS, Stop.MAX_CALLS) if r in reasons), Stop.COMPLETED)


def _missing(findings: list[Findings], review: Review | None) -> list[Missing]:
    """빠지거나 덜 조사한 영역과 이유. 호출 횟수 상한(max_calls)은 모은 자료로 메모를 다 쓴 것이라 넣지 않는다."""
    reasons: dict[str, list[str]] = {}
    for f in _last(findings).values():
        if f.stop_reason not in (Stop.COMPLETED, Stop.MAX_CALLS):
            why = ("추가 조사: " if f.round > 1 else "") + ENDED[f.stop_reason] + (f" ({f.reason})" if f.reason else "")
            kept = any(x.text or x.evidence_ids for x in findings if x.agent == f.agent)
            reasons[WHOLE if f.agent == SINGLE else f.agent] = [why + ("" if kept else ". 남은 자료 없음")]
    if review:
        for x in review.follow_ups:
            if x.skipped:
                reasons.setdefault(x.area, []).append(f"추가 조사를 하지 못함: {x.skipped}")
        if review.status in ("skipped", "failed"):
            reasons["점검"] = [review.reason]
    return [Missing(area, "; ".join(why)) for area, why in reasons.items()]


def task_text(question: str, company: Company, as_of: date) -> str:
    """모든 조사와 계획이 받는 과제 글. 연구의 설정 해시에도 들어간다."""
    code = f" (종목코드 {company.stock_code})" if company.stock_code else ""
    return f"기업: {company.name}{code}\n기준일: {as_of.isoformat()}\n\n<질문>\n{question}\n</질문>"

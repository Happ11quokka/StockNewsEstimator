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
from .types import CheckFailure, Company, Findings, ProgressEvent, Report, ResearchResult, StageError, ToolContext, Toolset

DEFAULT_QUESTION = "최근 상황과 사업 영향은?"
MODES = ("single", "centralized")
SINGLE = "single"  # 단일 에이전트의 이름(기록·진행 보고)


@dataclass(frozen=True)
class Deps:
    """주입받는 것. 테스트는 가짜 클라이언트를 꽂은 LLM 과 고정 시계를 넣는다."""
    llm: LLM
    toolset: Toolset
    clock: Callable[[], datetime] = now_kst
    sleep: Callable[[float], None] = time.sleep  # 재시도 전 대기


def research(question: str, company: Company, as_of: date, mode: str = "single",
             progress: Callable[[ProgressEvent], None] | None = None, *, deps: Deps,
             budget: Budget | None = None) -> ResearchResult:
    """질문 하나를 조사해 보고서를 낸다. 질문이 비어 있으면 DEFAULT_QUESTION.

    LLM 호출이 실패하거나 거절되면 예외 대신 report=None, error(단계·사유)와 그때까지의 근거·비용을 돌려준다.
    single 은 에이전트 하나가 모든 도구로 조사하고, centralized 는 메인이 세 전문 에이전트에게 나눠 맡긴다. 모델, 상한,
    종합 단계, 보고서 형식, 근거 검사는 같다.
    progress 는 조사하는 스레드에서 바로 불린다(centralized 는 여러 스레드지만 한 번에 하나씩).
    budget 은 이 실행 하나의 상한이다(기본 $1, 실행마다 새로 만든다). 넘겨주면 research 가 예외로 끝나도 부르는 쪽이
    budget.committed_usd 로 쓴 금액을 알 수 있다.
    """
    if mode not in MODES:
        raise ValueError(f"지원하지 않는 방식: {mode}")
    started = deps.clock()
    if as_of > started.astimezone(KST).date():
        raise ValueError("기준일은 오늘보다 뒤일 수 없습니다")
    max_cost(model(), 0, 0)  # 최대 비용을 모르는 모델이면 시작하지 않는다(ValueError)
    question = (question or "").strip() or DEFAULT_QUESTION
    run = Run(deps.llm, deps.clock, progress or (lambda _: None), budget or Budget(), deps.sleep)
    ctx = ToolContext(company, as_of, run.evidence, run.budget, run.record)

    findings: list[Findings] = []
    report: Report | None = None
    failures: list[CheckFailure] = []
    error: StageError | None = None
    stop = "failed"
    task = _task(question, company, as_of)
    tools = deps.toolset.build(ctx)
    if mode == "centralized":
        centralized.check_roles(deps.toolset.roles, tools)
    writer = centralized.MAIN if mode == "centralized" else SINGLE
    try:
        if mode == "centralized":
            centralized.investigate_team(run, task=task, tools=tools, roles=deps.toolset.roles, findings=findings)
        else:
            findings.append(investigate(run, agent=SINGLE, task=task, tools=tools, guide=deps.toolset.guide))
        report, failures = synthesize(run, agent=writer, question=question, company=company, as_of=as_of,
                                      findings=findings)
        stop = _stop_reason(findings)
    except StageError as e:
        error = e
    return ResearchResult(question=question, company=company, as_of=as_of, mode=mode, started_at=started,
                          seconds=round((deps.clock() - started).total_seconds(), 2), stop_reason=stop, report=report,
                          findings=findings, evidence=run.evidence.all(), calls=run.calls, error=error,
                          check_failures=failures, cost_usd=round(run.budget.spent_usd, 6),
                          unconfirmed_usd=round(run.budget.unconfirmed_usd, 6))


def _stop_reason(findings: list[Findings]) -> str:
    """여러 에이전트 가운데 하나라도 끝까지 조사하지 못했으면 그 이유. 여럿이면 앞의 것."""
    reasons = {f.stop_reason for f in findings}
    return next((r for r in ("budget", "max_tokens", "max_calls") if r in reasons), "completed")


def _task(question: str, company: Company, as_of: date) -> str:
    code = f" (종목코드 {company.stock_code})" if company.stock_code else ""
    return f"기업: {company.name}{code}\n기준일: {as_of.isoformat()}\n\n<질문>\n{question}\n</질문>"

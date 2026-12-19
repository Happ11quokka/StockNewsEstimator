"""종합 분석의 주 경계 research(). 사이트, 명령줄, 연구가 같은 함수를 쓴다."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable

from xcheck.llm import LLM
from xcheck.timeutil import KST, now_kst

from .agent import Run, investigate
from .synthesis import synthesize
from .types import Company, Findings, ProgressEvent, Report, ResearchResult, StageError, ToolContext, Toolset

DEFAULT_QUESTION = "최근 상황과 사업 영향은?"
MODES = ("single",)
SINGLE = "single"  # 단일 에이전트의 이름(기록·진행 보고)


@dataclass(frozen=True)
class Deps:
    """주입받는 것. 테스트는 가짜 클라이언트를 꽂은 LLM 과 고정 시계를 넣는다."""
    llm: LLM
    toolset: Toolset
    clock: Callable[[], datetime] = now_kst


def research(question: str, company: Company, as_of: date, mode: str = "single",
             progress: Callable[[ProgressEvent], None] | None = None, *, deps: Deps) -> ResearchResult:
    """질문 하나를 조사해 보고서를 낸다. 질문이 비어 있으면 DEFAULT_QUESTION.

    LLM 호출이 실패하거나 거절되면 예외 대신 report=None, error(단계·사유)와 그때까지의 근거·비용을 돌려준다.
    progress 는 조사하는 스레드에서 바로 불린다.
    """
    if mode not in MODES:
        raise ValueError(f"지원하지 않는 방식: {mode}")
    started = deps.clock()
    if as_of > started.astimezone(KST).date():
        raise ValueError("기준일은 오늘보다 뒤일 수 없습니다")
    question = (question or "").strip() or DEFAULT_QUESTION
    run = Run(deps.llm, deps.clock, progress or (lambda _: None))
    ctx = ToolContext(company, as_of, run.evidence)

    findings: list[Findings] = []
    report: Report | None = None
    error: StageError | None = None
    stop = "failed"
    try:
        findings.append(investigate(run, agent=SINGLE, task=_task(question, company, as_of),
                                    tools=deps.toolset.build(ctx), guide=deps.toolset.guide))
        report = synthesize(run, agent=SINGLE, question=question, company=company, as_of=as_of, findings=findings)
        stop = findings[0].stop_reason
    except StageError as e:
        error = e
    return ResearchResult(question=question, company=company, as_of=as_of, mode=mode, started_at=started,
                          seconds=round((deps.clock() - started).total_seconds(), 2), stop_reason=stop, report=report,
                          findings=findings, evidence=run.evidence.all(), calls=run.calls, error=error)


def _task(question: str, company: Company, as_of: date) -> str:
    code = f" (종목코드 {company.stock_code})" if company.stock_code else ""
    return f"기업: {company.name}{code}\n기준일: {as_of.isoformat()}\n\n<질문>\n{question}\n</질문>"

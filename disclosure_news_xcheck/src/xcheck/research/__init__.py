"""종합 분석: 기업과 질문 하나를 조사해 근거가 달린 짧은 보고서를 낸다. 웹(xcheck.web)에 의존하지 않는다.

    deps = Deps(llm=LLM.from_env(), toolset=KoreaToolset(dart, naver))
    result = research("수주 상황은?", Company("삼성중공업", "010140", "00126478"), date(2026, 10, 10), deps=deps)
"""
from .core import DEFAULT_QUESTION, MODES, Deps, research
from .korea import KoreaToolset
from .types import (CallRecord, Company, Evidence, EvidenceStore, Findings, Missing, ProgressEvent, Report,
                    ResearchResult, Sentence, StageError, ToolContext, ToolError, Toolset)

__all__ = ["DEFAULT_QUESTION", "MODES", "CallRecord", "Company", "Deps", "Evidence", "EvidenceStore", "Findings",
           "KoreaToolset", "Missing", "ProgressEvent", "Report", "ResearchResult", "Sentence", "StageError",
           "ToolContext", "ToolError", "Toolset", "research"]

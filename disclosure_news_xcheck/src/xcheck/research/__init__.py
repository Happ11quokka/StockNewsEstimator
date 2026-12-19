"""종합 분석: 기업과 질문 하나를 조사해 근거가 달린 짧은 보고서를 낸다. 웹(xcheck.web)에 의존하지 않는다.

    deps = Deps(llm=LLM.from_env(), toolset=KoreaToolset(dart, naver))
    result = research("수주 상황은?", Company("삼성중공업", "010140", "00126478"), date(2026, 10, 10), deps=deps)
"""
from .budget import CAP_USD, SYNTHESIS_USD, Budget
from .core import DEFAULT_QUESTION, MODES, TIME_LIMIT_S, Deps, research
from .engine_tool import EngineToolset
from .korea import KoreaToolset
from .types import (ROLES, CallRecord, CheckFailure, Company, Evidence, EvidenceStore, Findings, FollowUp, Missing,
                    ProgressEvent, Report, ResearchResult, Review, RoleTools, Sentence, StageError, ToolContext, ToolError, Toolset, Value)
from .us import USToolset

__all__ = ["CAP_USD", "DEFAULT_QUESTION", "MODES", "ROLES", "SYNTHESIS_USD", "TIME_LIMIT_S", "Budget", "CallRecord", "CheckFailure",
           "Company", "Deps", "EngineToolset", "Evidence", "EvidenceStore", "Findings", "FollowUp", "KoreaToolset", "Missing",
           "ProgressEvent", "Report", "ResearchResult", "Review", "RoleTools", "Sentence", "StageError", "ToolContext", "ToolError", "Toolset",
           "USToolset", "Value", "research"]

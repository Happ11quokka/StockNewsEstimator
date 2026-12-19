"""종합 분석이 주고받는 값: 기업, 근거, 보고서, 진행 보고, 결과, 도구 묶음의 약속."""
from __future__ import annotations

import re
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Callable, Literal, Mapping, Protocol

from pydantic import BaseModel, ConfigDict

from .budget import Budget


class Stop(str, Enum):
    """종료 이유. 조사 하나(Findings)와 실행 전체(ResearchResult)가 같이 쓴다. JSON 과 비교에서는 값(글)과 같다."""
    COMPLETED = "completed"
    MAX_CALLS = "max_calls"
    MAX_TOKENS = "max_tokens"
    BUDGET = "budget"
    TIME = "time"
    AGENT_FAILED = "agent_failed"  # 실행 전체만: 일부 조사가 실패했지만 보고서는 있다
    FAILED = "failed"              # 조사 하나면 LLM 호출의 실패, 실행 전체면 보고서가 없다는 뜻

    __str__ = str.__str__
    __hash__ = str.__hash__


# 읽는 말로. 모델에게 주는 조사 메모, 빠진 영역의 이유, 명령줄이 쓴다. 화면의 문구는 index.html 의 ENDED_NAME 에 따로 있다
ENDED = {Stop.COMPLETED: "끝까지 조사함", Stop.MAX_CALLS: "호출 횟수 상한에 닿아 모은 자료로 메모를 씀",
         Stop.MAX_TOKENS: "출력 한도에서 메모가 잘림", Stop.BUDGET: "조사 금액이 떨어져 중간에 멈춤",
         Stop.TIME: "조사 시간이 지나 중간에 멈춤", Stop.FAILED: "LLM 호출이 실패해 중간에 멈춤"}
RESULT_ENDED = {**ENDED, Stop.AGENT_FAILED: "일부 조사가 실패함", Stop.FAILED: "보고서를 만들지 못함"}

# 보고서의 칸 이름. 세 영역의 이름은 ROLES 에 있다
CONCLUSION, CONFLICTS, UNKNOWNS = "한 줄 결론", "어긋나는 점", "확인 못 한 점"

_EVIDENCE_ID = re.compile(r"(?<![A-Za-z0-9])E\d+")  # EvidenceStore 가 붙이는 ID
INLINE_IDS = re.compile(r"[\[(]\s*(E\d+(?:\s*[,·]\s*E\d+)*)\s*[\])]")  # 본문에 쓴 [E1], (E1, E2)


def cited_ids(text: str) -> list[str]:
    """글에 나온 근거 ID(나온 순서, 겹칠 수 있음)."""
    return _EVIDENCE_ID.findall(text)


class ToolError(Exception):
    """도구가 모델에게 그대로 보여 줘도 되는 실패 사유. 다른 예외는 종류 이름만 전달된다(주소에 API 키가 있을 수 있다)."""


class StageError(Exception):
    """한 단계(조사, 종합)가 결과를 내지 못했다."""

    def __init__(self, stage: str, message: str):
        super().__init__(message)
        self.stage, self.message = stage, message


class BudgetExhausted(StageError):
    """예약을 받지 못해 부르지 않았다. cause 는 budget(금액) 또는 time(조사 시간)."""

    def __init__(self, stage: str, message: str, cause: Stop = Stop.BUDGET):
        super().__init__(stage, message)
        self.cause = cause


@dataclass(frozen=True)
class Company:
    name: str
    stock_code: str = ""
    corp_code: str = ""  # OpenDART 고유번호(한국 도구만 쓴다)


@dataclass(frozen=True)
class Value:
    """근거에 든 수치 하나. 코드가 원자료에서 읽은 값만 담는다(모델이 준 값은 넣지 않는다). 계산 도구가 key 로 고른다."""
    key: str     # 근거 안에서의 이름(당기, 전기, 값 …)
    amount: str  # 십진수. 단위의 배수(백만 등)를 푼 값
    unit: str    # 원, 달러, %, %p, 배, 원/주 …
    label: str = ""              # 읽을 이름(계정, 기간)
    year: int | None = None      # 사업연도
    quarter: int | None = None   # 기간이 끝나는 분기. 연간과 연말은 4
    span: str = ""               # 3개월 / 6개월 / 9개월 / 12개월 / 시점
    scope: str = ""              # 연결 / 별도

    @property
    def number(self) -> Decimal:
        return Decimal(self.amount)


@dataclass(frozen=True)
class Evidence:
    id: str
    kind: str  # 공시 목록 / 공시 원문 / 뉴스 …
    title: str
    date: str  # YYYY-MM-DD. 날짜를 확인할 수 없는 웹 문서는 빈 글
    url: str
    content: str = ""  # 인용할 내용
    source_id: str = ""  # 원자료 번호(DART 접수번호 등)
    values: tuple[Value, ...] = ()  # 코드가 읽어 둔 수치
    inputs: tuple[str, ...] = ()    # 계산 근거일 때 입력으로 쓴 근거 ID
    quotable: bool = True           # 본문이 원자료 그대로인지. 코드나 모델이 쓴 글이면 False: 본문의 수치를 근거로 쓰지 않는다


class EvidenceStore:
    """실행 하나의 근거 저장소. 여러 에이전트가 동시에 써도 ID 가 겹치지 않고, 같은 자료는 같은 ID 를 받는다."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_key: dict[tuple, Evidence] = {}
        self._local = threading.local()

    @contextmanager
    def collecting(self):
        """이 스레드가 안에서 적은 근거 ID 를 순서대로 모은다(이미 있던 자료도). 어느 에이전트가 무엇을 봤는지 알기 위한 것."""
        before = getattr(self._local, "ids", None)
        self._local.ids = ids = {}
        try:
            yield ids
        finally:
            self._local.ids = before

    def add(self, *, kind: str, title: str, date: str, url: str, content: str = "", source_id: str = "",
            values: tuple[Value, ...] = (), inputs: tuple[str, ...] = (), quotable: bool = True) -> Evidence:
        key = (kind, title, date, url, content, source_id, values, inputs, quotable)
        with self._lock:
            if key not in self._by_key:
                self._by_key[key] = Evidence(f"E{len(self._by_key) + 1}", *key)
            evidence = self._by_key[key]
        if (ids := getattr(self._local, "ids", None)) is not None:
            ids[evidence.id] = None
        return evidence

    def all(self) -> list[Evidence]:
        with self._lock:
            return list(self._by_key.values())

    def get(self, id: str) -> Evidence | None:
        return next((e for e in self.all() if e.id == id), None)

    def find(self, *, kind: str, source_id: str) -> Evidence | None:
        return next((e for e in self.all() if e.kind == kind and e.source_id == source_id), None)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Sentence(_Strict):
    text: str
    kind: Literal["사실", "해석"]
    evidence_ids: list[str]


class Report(_Strict):
    """칸의 순서가 보고서의 순서다."""
    conclusion: Sentence
    news_regulation: list[Sentence]
    filings_finance: list[Sentence]
    business_impact: list[Sentence]
    conflicts: list[Sentence]
    unknowns: list[Sentence]

    def sections(self) -> list[tuple[str, list[Sentence]]]:
        return [(CONCLUSION, [self.conclusion]), *((name, getattr(self, key)) for key, name in ROLES.items()),
                (CONFLICTS, self.conflicts), (UNKNOWNS, self.unknowns)]

    def sentences(self) -> list[Sentence]:
        return [s for _, rows in self.sections() for s in rows]


@dataclass(frozen=True)
class CallRecord:
    """LLM 호출 하나."""
    agent: str
    stage: str
    model: str
    usage: dict[str, int]
    cost_usd: float
    seconds: float
    stop_reason: str


@dataclass(frozen=True)
class ProgressEvent:
    """진행 보고 하나. 모델의 생각이나 도구 결과는 담지 않는다(끝난 조사의 메모만 findings 로 준다)."""
    agent: str
    stage: str  # 계획 / 조사 / 점검 / 종합
    status: Literal["started", "tool", "finished", "failed"]
    tool: str | None = None
    round: int = 1
    findings: Findings | None = None  # 조사가 끝났을 때(finished, failed) 그 조사의 결과


@dataclass(frozen=True)
class Findings:
    """에이전트 하나의 조사 메모. 메모가 비어 있어도 모은 근거는 저장소에 남는다."""
    agent: str
    text: str
    stop_reason: Stop  # AGENT_FAILED 는 쓰지 않는다
    round: int = 1
    evidence_ids: tuple[str, ...] = ()  # 이 조사에서 본 근거
    reason: str = ""  # failed 일 때의 사유
    draft: bool = False  # text 가 다 쓴 메모가 아니라 도구를 부르며 쓴 중간 글. 종합에는 넘기지만 공개하지 않는다

    @property
    def lost(self) -> bool:
        """실패했고 남긴 자료도 없는지. 자료를 모은 뒤 실패한 조사는 결과로 친다."""
        return self.stop_reason == Stop.FAILED and not self.evidence_ids


@dataclass(frozen=True)
class Missing:
    """보고서에서 빠졌거나 덜 조사한 영역과 이유. 코드가 정한다(모델이 쓰지 않는다)."""
    area: str  # ROLES 의 이름. 단일 방식은 "전체", 메인의 점검을 못 했으면 "점검"
    reason: str


@dataclass(frozen=True)
class FollowUp:
    """메인이 점검에서 고른 추가 과제 하나."""
    area: str     # ROLES 의 이름
    problem: str  # 빈 곳이나 어긋나는 내용(메인이 씀)
    task: str
    skipped: str = ""  # 하지 않았으면 그 이유(코드가 씀)


@dataclass(frozen=True)
class Review:
    """첫 조사 뒤 메인의 점검."""
    status: Literal["enough", "more", "skipped", "failed"]  # 충분함 / 추가 과제 있음 / 점검하지 않음 / 점검 호출 실패
    reason: str = ""  # skipped, failed 의 이유
    conflicts: tuple[str, ...] = ()  # 메모끼리 어긋나는 점
    follow_ups: tuple[FollowUp, ...] = ()  # 급한 순서


@dataclass(frozen=True)
class CheckFailure:
    """근거 검사에 걸려 '확인 못 한 점'으로 옮긴 문장."""
    section: str
    text: str
    reason: str


@dataclass
class ResearchResult:
    question: str
    company: Company
    as_of: date
    mode: str
    started_at: datetime
    seconds: float
    stop_reason: Stop
    report: Report | None = None
    findings: list[Findings] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    missing: list[Missing] = field(default_factory=list)
    calls: list[CallRecord] = field(default_factory=list)
    error: StageError | None = None
    check_failures: list[CheckFailure] = field(default_factory=list)
    cost_usd: float = 0.0  # 실제 비용(도구가 부른 LLM 포함)
    unconfirmed_usd: float = 0.0  # 응답을 못 받아 청구됐는지 모르는 호출의 최대 비용
    review: Review | None = None  # centralized 만. 점검까지 가지 못했으면 None

    @property
    def partial(self) -> bool:
        """보고서는 있지만 빠지거나 덜 조사한 영역이 있는지."""
        return self.report is not None and bool(self.missing)

    def usage_by_agent(self) -> dict[str, dict]:
        """에이전트 → 호출 수, 토큰, 비용, LLM 을 기다린 시간."""
        out: dict[str, dict] = {}
        for c in self.calls:
            row = out.setdefault(c.agent, {"calls": 0, "cost_usd": 0.0, "seconds": 0.0, **dict.fromkeys(c.usage, 0)})
            row["calls"] += 1
            row["cost_usd"] = round(row["cost_usd"] + c.cost_usd, 6)
            row["seconds"] = round(row["seconds"] + c.seconds, 2)
            for k, v in c.usage.items():
                row[k] += v
        return out

    def to_json(self) -> dict:
        return {
            "question": self.question, "company": asdict(self.company), "as_of": self.as_of.isoformat(),
            "mode": self.mode, "started_at": self.started_at.isoformat(timespec="seconds"), "seconds": self.seconds,
            "stop_reason": self.stop_reason, "cost_usd": self.cost_usd,
            "unconfirmed_usd": self.unconfirmed_usd,
            "report": self.report.model_dump() if self.report else None,
            "findings": [asdict(f) for f in self.findings], "evidence": [asdict(e) for e in self.evidence],
            "partial": self.partial, "missing": [asdict(m) for m in self.missing],
            "review": asdict(self.review) if self.review else None, "calls": [asdict(c) for c in self.calls],
            "check_failures": [asdict(c) for c in self.check_failures],
            "usage_by_agent": self.usage_by_agent(),
            "error": {"stage": self.error.stage, "message": self.error.message} if self.error else None,
        }


@dataclass(frozen=True)
class ToolContext:
    """도구가 실행마다 받는 것. 도구는 as_of 뒤의 자료를 돌려주지 않고, 돌려준 자료는 evidence 에 적는다.
    LLM 을 부르는 도구는 부르기 전에 budget.reserve(최대 비용) 을 잡고, 끝나면 정산한 뒤 record 로 기록을 남긴다."""
    company: Company
    as_of: date
    evidence: EvidenceStore
    budget: Budget
    record: Callable[[CallRecord], None]


# 멀티에이전트의 역할. 키는 Report 의 칸 이름과 같고, 값은 에이전트 이름(기록·진행 보고)이다
ROLES = {"news_regulation": "뉴스·규제", "filings_finance": "공시·재무", "business_impact": "사업 영향"}


@dataclass(frozen=True)
class RoleTools:
    """역할 하나가 쓰는 도구 이름과 그 도구들의 안내 글."""
    tools: tuple[str, ...]
    guide: str


class Toolset(Protocol):
    """자료 도구 묶음. 한국판은 xcheck.research.korea.KoreaToolset."""
    guide: str  # 자료의 범위와 한계. 단일 에이전트의 조사 프롬프트에 붙는다
    scope_note: str  # 자료를 어디까지 읽은 것인지(본문, 요약). 두 방식의 종합 프롬프트에 붙는다
    roles: Mapping[str, RoleTools]  # ROLES 의 키마다 하나. build() 의 모든 도구가 적어도 한 역할에 들어간다

    def build(self, ctx: ToolContext) -> list:
        """이번 실행에 쓸 도구(anthropic.beta_tool 로 만든 것). 여러 에이전트가 같은 도구를 동시에 부를 수 있다."""

"""FinDVer 판정 세 가지: 엔진 영어 공시 모드(engine), 같은 모델 프롬프트 하나 대조군(control), Opus judge(judge).

engine — 엔진 판정 코어(xcheck.verify.narrative)의 방식을 영어 10-K/10-Q 문단에 옮겼다.
  - 같은 모델·같은 설정: role "extract"(claude-sonnet-5-5), effort low(엔진 서술 판정 기본값).
  - LLM 은 주장을 검증 가능한 조각으로 나누고 조각마다 판정, 인용 문단 번호, 문단에서 그대로 옮긴 근거 span 을 낸다.
  - 코드가 근거 span 을 인용 문단에서 찾는다. 없으면 그 조각 판정을 버리고 판단불가로 둔다(엔진 _checked 와 같은 규칙).
    10-K 문단은 "$ 120.5", 표 "| 5,000 |" 처럼 공백·세로줄이 섞여 있어 비교할 때 공백과 '|' 는 무시한다.
  - 조각 판정을 코드가 합친다: 불일치가 하나라도 있으면 불일치, 모두 일치면 일치, 그 밖은 판단불가.
    조각마다 kind(fact | interpretation)를 받고, 근거로 판정되지 않은 해석 조각(판단불가)은 합칠 때 뺀다 —
    엔진이 전망·추정 주장을 판정하지 않는 규칙(verify.engine NOT_A_FACT)과 같다. 사실 조각이 없으면 일치를 내지 않는다.
  - 숫자는 엔진 라벨 가이드 v2 의 표기 정밀도 규칙(반올림 또는 절사 범위)으로 비교하라고 지시한다.
  엔진의 기사 → 주장 추출, as-of 공시 조회, 정정 연결, 결정론 금액 비교(한국어 단위)는 FinDVer 에 맞지 않아 쓰지 않는다.
control — 같은 모델(role "extract", effort low)에 FinDVer 논문의 CoT 시스템 프롬프트 그대로, 엔진 규칙·span 검사 없이.
judge — 정답 라벨러와 같은 모델·설정(role "judge" = claude-opus-5-5, effort medium). 라벨 가이드의 판정 원칙(근거 값 인용,
  표기 정밀도, 근거 없으면 판단불가)을 FinDVer 에 맞게 옮긴 프롬프트. DART 전용 가이드 본문은 그대로 쓸 수 없다.

라벨 변환(티켓 16): 일치·정정 후 일치 → entailed, 불일치 → refuted, 판단불가 → None(오답, 비율은 따로 보고).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from .data import Item

MODES = ("engine", "control", "judge")
TO_FINDVER = {"일치": "entailed", "정정 후 일치": "entailed", "불일치": "refuted", "판단불가": None}
CHECK_LABEL = {"supported": "일치", "contradicted": "불일치", "not_determinable": "판단불가"}

ENGINE_SYSTEM = """You verify a statement about a company against paragraphs retrieved from its SEC 10-K/10-Q filing.
The input is the statement and the retrieved paragraphs, each tagged "[paragraph id = N]". Tables are flattened into
paragraphs with "|" separators.

Split the statement into the smallest independently checkable parts (each number, date, entity, relationship or
conclusion it asserts), and judge every part:
- "supported": the paragraphs state or imply it. For a calculation (growth rate, ratio, sum, difference), compute it
  from the paragraph values and write the calculation in reason.
- "contradicted": the paragraphs give a different value or fact for the same item (same metric, same period, same
  entity, same unit), or the calculation from the paragraph values gives a different result, or the conclusion does
  not follow from the paragraph facts under standard accounting and finance knowledge.
- "not_determinable": the paragraphs do not contain the information needed. Do not use outside facts about the
  company; you may use general accounting and finance knowledge to interpret the paragraph facts.

Number comparison (precision rule): a statement number matches a paragraph value if the value lies within the
rounding range or the truncation range of the statement number's last significant digit. "$1.2 million" matches
1,150,000 up to (but not including) 1,300,000. Trailing zeros are not significant digits. "About", "approximately"
use the same range. Convert units first (thousands, millions, billions, %). Check the period (fiscal year, quarter,
as-of date) and the line item carefully: the same number for a different period or line item is a contradiction
only if the statement's own period/item has a different value in the paragraphs.

Give every part a kind:
- "fact": a value, date, entity, event, relationship, cause or attribution the filing could state.
- "interpretation": an opinion, assessment, forecast or possibility the statement adds on top of the facts
  ("could", "may", "potentially", "robust", "significant risk", "emphasizing ...", "reflecting ...").
  Judge an interpretation part only when the paragraphs clearly support or clearly contradict it; otherwise mark it
  not_determinable. Like forecasts in news claims, an interpretation the paragraphs neither support nor contradict is
  not a fact to check.

For every part output:
- claim_part: the part, copied verbatim from the statement.
- kind: fact | interpretation.
- label: supported | contradicted | not_determinable.
- paragraph_ids: the paragraph ids your judgment relies on (empty if not_determinable).
- evidence_span: a substring copied character for character from one of those paragraphs that holds the value or fact
  you compared (for a table, copy the row text including its numbers). Empty if not_determinable.
- reason: one or two sentences, with the calculation if any.
Never invent facts that are not in the paragraphs."""

ENGINE_SCHEMA = {
    "type": "object",
    "properties": {
        "checks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim_part": {"type": "string"},
                    "kind": {"type": "string", "enum": ["fact", "interpretation"]},
                    "label": {"type": "string", "enum": list(CHECK_LABEL)},
                    "paragraph_ids": {"type": "array", "items": {"type": "integer"}},
                    "evidence_span": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["claim_part", "kind", "label", "paragraph_ids", "evidence_span", "reason"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["checks"],
    "additionalProperties": False,
}

# FinDVer 저장소 utils/model_input_utils.py prepare_cot_model_input 의 시스템 프롬프트(논문 RAG + CoT 기준선과 같은 지시)
CONTROL_SYSTEM = """
As a financial expert, your task is to assess the truthfulness of the given statement by determining whether it is entailed or refuted based on the provided financial document. Follow these steps:
1. Carefully read the given context and the statement.
2. Analyze the document, focusing on the relevant financial data or facts that related to the statement.
3. Document each step of your reasoning process to ensure your assessment is clear and thorough.
4. Conclude your analysis with a final determination. In your last sentence, clearly state your conclusion in the following format: "Therefore, the statement is {entailment_label}." Replace {entailment_label} with either 'entailed' (if the statement is supported by the document) or 'refuted' (if the statement contradicts the document).
"""

CONTROL_SCHEMA = {
    "type": "object",
    "properties": {
        "reasoning": {"type": "string"},
        "entailment_label": {"type": "string", "enum": ["entailed", "refuted"]},
    },
    "required": ["reasoning", "entailment_label"],
    "additionalProperties": False,
}

JUDGE_SYSTEM = """You are the ground-truth labeler for claim verification against SEC 10-K/10-Q filings. You receive a
statement and paragraphs retrieved from the company's filing ("[paragraph id = N]", tables flattened with "|").
Compare every value, date, entity and conclusion in the statement with the paragraphs and give one label:

| label | condition |
|---|---|
| 일치 | Every part of the statement agrees with the paragraphs (values within the precision rule below, computations correct, conclusions follow under standard accounting and finance knowledge). |
| 불일치 | The paragraphs cover the statement and at least one part disagrees: a different value for the same item and period, a wrong computation result, a wrong entity/period/direction, or a conclusion that does not follow. |
| 판단불가 | The paragraphs do not contain what is needed to decide any disagreeing or all agreeing parts. |

Precision rule: a statement number matches if the paragraph value lies within the rounding range or the truncation
range of the statement number's last significant digit ("$1.2 million" ↔ 1,150,000 or more and less than 1,300,000).
Trailing zeros are not significant. "About"/"approximately" use the same range. Convert units first.
Do not use outside facts about the company; general accounting and finance knowledge is allowed.

Output: evidence = for each paragraph that decided the label, its paragraph_id and the value or fact you compared;
reason = one or two sentences with the calculation if any; label = 일치 | 불일치 | 판단불가."""

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"paragraph_id": {"type": "integer"}, "value": {"type": "string"}},
                "required": ["paragraph_id", "value"],
                "additionalProperties": False,
            },
        },
        "reason": {"type": "string"},
        "label": {"type": "string", "enum": ["일치", "불일치", "판단불가"]},
    },
    "required": ["evidence", "reason", "label"],
    "additionalProperties": False,
}

SETTINGS = {
    # role, effort, max_tokens. engine·control 은 같은 모델·같은 effort(엔진 서술 판정 기본값 low)
    "engine": ("extract", "low", 8000),
    "control": ("extract", "low", 8000),
    "judge": ("judge", "medium", 16000),  # label/judge.py 의 EFFORT·MAX_TOKENS 와 같다
}
SYSTEMS = {"engine": ENGINE_SYSTEM, "control": CONTROL_SYSTEM, "judge": JUDGE_SYSTEM}
SCHEMAS = {"engine": ENGINE_SCHEMA, "control": CONTROL_SCHEMA, "judge": JUDGE_SCHEMA}


@dataclass
class Prediction:
    example_id: str
    mode: str
    label: Optional[str]  # entailed | refuted | None(판단불가)
    engine_label: str  # 일치 | 불일치 | 판단불가 (control 은 entailed/refuted 를 같은 뜻의 라벨로)
    reason: str = ""
    checks: list[dict] = field(default_factory=list)
    cited: list[int] = field(default_factory=list)  # 인용 문단 번호(근거 인용 재현율용)

    def to_json(self) -> dict:
        return {"example_id": self.example_id, "mode": self.mode, "label": self.label,
                "engine_label": self.engine_label, "reason": self.reason, "checks": self.checks,
                "cited": self.cited}


def user_prompt(item: Item, mode: str) -> str:
    if mode == "control":  # 논문 CoT 사용자 입력과 같은 형식
        return (f"Financial Document:\n{item.context()}\n\nStatement to verify: {item.statement}\n\n"
                "Let's think step by step to verify the given statement.")
    return f"Statement: {item.statement}\n\nRetrieved paragraphs:\n{item.context()}"


def request(item: Item, mode: str) -> dict:
    """llm.json / llm.prepare 인자(purpose 제외). 동기 호출과 Batch 가 같은 캐시 키를 쓴다."""
    role, effort, max_tokens = SETTINGS[mode]
    return dict(role=role, system=SYSTEMS[mode], user=user_prompt(item, mode), schema=SCHEMAS[mode],
                effort=effort, max_tokens=max_tokens, cache_system=True)


def _squash(s: str) -> str:
    return re.sub(r"[\s|]+", "", s or "")


def parse_engine(item: Item, out: dict) -> Prediction:
    checks = []
    for c in out.get("checks", []):
        label = CHECK_LABEL.get(c.get("label"), "판단불가")
        cited = [p for pid in dict.fromkeys(c.get("paragraph_ids") or []) if (p := item.paragraph(pid))]
        note = ""
        if label != "판단불가":
            span = _squash(c.get("evidence_span", ""))
            if not span or not any(span in _squash(p.text) for p in cited):
                note = (f"근거 span 없음: 인용 문단 {[p.id for p in cited] or c.get('paragraph_ids')}에 "
                        f"'{c.get('evidence_span', '')}'이(가) 없음")
                label = "판단불가"
        checks.append({**c, "engine_label": label, "note": note})
    # 엔진이 전망·추정 주장을 판정하지 않듯, 근거로 판정되지 않은 해석 조각은 합칠 때 뺀다
    labels = [c["engine_label"] for c in checks
              if not (c.get("kind") == "interpretation" and c["engine_label"] == "판단불가")]
    if not any(c.get("kind", "fact") == "fact" for c in checks):
        labels = [lb for lb in labels if lb != "일치"] or ["판단불가"]
    if "불일치" in labels:
        final = "불일치"
    elif labels and all(lb == "일치" for lb in labels):
        final = "일치"
    else:
        final = "판단불가"
    deciding = [c for c in checks if c["engine_label"] == final] if final != "판단불가" else checks
    reason = " / ".join(c.get("reason", "") for c in deciding if c.get("reason"))
    cited = sorted({pid for c in checks if c["engine_label"] != "판단불가" for pid in c.get("paragraph_ids") or []})
    return Prediction(item.example_id, "engine", TO_FINDVER[final], final, reason, checks, cited)


def parse_control(item: Item, out: dict) -> Prediction:
    label = out.get("entailment_label")
    label = label if label in ("entailed", "refuted") else None
    engine_label = {"entailed": "일치", "refuted": "불일치"}.get(label, "판단불가")
    return Prediction(item.example_id, "control", label, engine_label, out.get("reasoning", ""))


def parse_judge(item: Item, out: dict) -> Prediction:
    label = out.get("label", "판단불가")
    cited = sorted({e["paragraph_id"] for e in out.get("evidence", []) if item.paragraph(e["paragraph_id"])})
    return Prediction(item.example_id, "judge", TO_FINDVER.get(label), label, out.get("reason", ""),
                      cited=cited)


PARSERS = {"engine": parse_engine, "control": parse_control, "judge": parse_judge}


def parse(item: Item, mode: str, out: dict) -> Prediction:
    return PARSERS[mode](item, out)

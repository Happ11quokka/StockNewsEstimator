"""서술 필드(계약상대방, 계약 내용) LLM 판정. 기사 한 건의 서술 주장을 한 번에 묻는다.

LLM 은 주장마다 라벨, 근거 공시 접수번호, 공시 필드 값에서 그대로 옮긴 근거 span 을 낸다.
근거 span 이 인용한 공시의 해당 필드에 실제로 없으면 판정을 버리고 판단불가로 둔다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from xcheck.llm import LLM
from xcheck.verify.disclosures import Filing
from xcheck.verify.schema import Article, Claim, Evidence, Verdict

NARRATIVE_FIELDS = ("계약상대방", "계약 내용")

SYSTEM = """너는 기사 속 주장을 DART 단일판매·공급계약 공시와 대조하는 판정기다.
입력은 기사, 판정할 주장 목록(id, 필드, span), 후보 공시 목록(접수번호, 접수일, 구분, 계약상대방, 계약명)이다.

주장마다 판정한다.
- 계약상대방: 기사 속 상대방과 같은 회사인 공시를 모두 rcept_nos 에 넣고 "일치"로 한다. 국문·영문 표기, 약칭,
  같은 회사의 현지 법인·자회사는 같은 회사다(예: 기사 "BMS" ↔ 공시 "SWORDS LABORATORIES UNLIMITED COMPANY"는
  BMS 의 아일랜드 법인이라 일치). 같은 회사의 공시가 하나도 없으면 "판단불가", rcept_nos 는 빈 배열로 한다.
  other_rcept_nos 에는 상대방이 기사 상대방과 분명히 다른 회사인 공시만 넣는다(예: 기사 "화이자", 공시 "Roche").
  같은 회사인지 확신할 수 없는 공시는 어느 쪽에도 넣지 않는다.
- 공시 상대방이 익명(예: "유럽 소재 제약사", "오세아니아 지역 선주")이면 기사 표기에 따라 정한다.
  - 기사도 공시와 같은 수준의 익명 표기이고 지역·업종이 공시와 맞으면 "일치"다(예: 기사 "오세아니아 선주" ↔
    공시 "오세아니아 지역 선주", 기사 "유럽 소재 제약사" ↔ 공시 "유럽소재제약사"). 띄어쓰기·"소재"·"지역" 유무 차이는 같다.
  - 기사의 지역·국가·업종이 공시와 명백히 다르면 "불일치"다. 기사가 익명 표기든 실명이든 같다(예: 기사 "미국 제약사"
    ↔ 공시 "유럽 소재 제약사", 기사 그리스 해운사 "마란가스" ↔ 공시 "오세아니아 지역 선주").
  - 기사가 실명 회사를 쓰면 익명 공시로는 같은 회사인지 확인할 수 없으므로, 지역이 맞아도 "판단불가"다
    (예: 기사 대만 해운사 "에버그린" ↔ 공시 "아시아 지역 선주"). 기사 익명 표기가 공시보다 더 구체적이어서
    (국가 ↔ 지역) 공시로 확인할 수 없을 때도 판단불가다.
  - 일치·불일치면 그 공시를 rcept_nos 에 넣고 other_rcept_nos 에는 넣지 않는다.
- 계약 내용: 기사 상대방과 같은 상대방의 공시 가운데 계약명이 기사의 계약 대상(제품·선박·설비·공사·용역)과
  같으면 "일치"로 한다. 계약명이 기사보다 넓거나 좁게, 또는 프로젝트 이름으로 쓰였어도 같은 대상을 가리키면 일치다
  (예: 기사 "에틸렌 생산시설과 유틸리티 기반시설 건설 공사" ↔ 공시 "사우디 아미랄 프로젝트 PKG #1,4" → 일치).
  같은 대상인데 수량(척수·대수)이 공시 계약명과 다르면 "불일치"다. 단 같은 날 공시 여러 건의 수량을 합쳐
  기사 수량과 같으면(공시 "VLGC 2척" 두 건 ↔ 기사 "4척") 일치다. 대상이 분명히 다른 종류(예: 기사 "배터리 공급",
  공시 "의약품 위탁생산계약")면 기사가 후보 공시와 다른 계약을 말하는 것이므로 "판단불가"다.
  주장에 공시 계약명에 없는 세부 사양(배터리 규격 "4680", 화학 조성 "LFP", 선박 추진 방식·톤수 같은 세부 사양,
  의약품 세부 종류)이 들어 있으면 공시로 확인할 수 없으므로 "판단불가"다. 공시와 비교하는 것은 대상(품목·공사 종류)과
  수량뿐이다. 그 사양이 공시 계약명에 있으면 평소대로 비교한다.
  공시만으로 알 수 없을 때도 "판단불가"로 한다.
  근거 공시를 rcept_nos 에 넣는다. other_rcept_nos 는 빈 배열.
- disclosure_span: 근거가 된 공시 필드 값(계약상대방이면 계약상대방, 계약 내용이면 계약명)에서
  한 글자도 바꾸지 않고 옮긴 부분 문자열. 판단불가면 빈 문자열.
- reason: 판정 이유 한 문장.
공시에 없는 사실을 지어내지 않는다.
예시의 BMS(EV20230918800025), 마란가스·오세아니아 지역 선주(EV20230314800431), 에버그린(EV20230717800218),
VLGC 4척(EV20230907800149), 아미랄(EV20230626800002)은 모두 학습 분할 사건이다."""

SCHEMA = {
    "type": "object",
    "properties": {
        "judgments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim_id": {"type": "string"},
                    "label": {"type": "string", "enum": ["일치", "불일치", "판단불가"]},
                    "rcept_nos": {"type": "array", "items": {"type": "string"}},
                    "other_rcept_nos": {"type": "array", "items": {"type": "string"}},
                    "disclosure_span": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["claim_id", "label", "rcept_nos", "other_rcept_nos", "disclosure_span", "reason"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["judgments"],
    "additionalProperties": False,
}

FIELD_LABEL = {"계약상대방": "계약상대방", "계약 내용": "계약명"}


def _flat(s: str | None) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _field_value(f: Filing, field: str) -> str:
    return _flat(f.counterparty if field == "계약상대방" else f.contract_name)


@dataclass
class NarrativeResult:
    verdicts: dict[str, Verdict] = field(default_factory=dict)  # 주장 ID → 판정
    other_counterparty: set[str] = field(default_factory=set)  # 상대방이 기사와 분명히 다른 공시
    other_by_claim: dict[str, set[str]] = field(default_factory=dict)  # 상대방 주장 ID → 분명히 다른 회사 공시
    raw_label: dict[str, str] = field(default_factory=dict)  # 주장 ID → 근거 span 검사 전 판정기 라벨


def judge_narrative(article: Article, claims: list[Claim], filings: list[Filing], llm: LLM) -> NarrativeResult:
    """서술 주장 → 판정. filings 가 비어 있으면 부르지 않는다(호출한 쪽이 공시 없음으로 처리)."""
    if not claims or not filings:
        return NarrativeResult()
    candidates = [{"rcept_no": f.rcept_no, "rcept_dt": f.rcept_dt.isoformat(), "구분": f.status,
                   "계약상대방": _flat(f.counterparty), "계약명": _flat(f.contract_name)} for f in filings]
    items = [{"id": c.id, "field": c.field, "span": c.span} for c in claims]
    out = llm.json(role="extract", system=SYSTEM, schema=SCHEMA, purpose="judge_narrative",
                   user=(f"기사:\n{article.full_text}\n\n"
                         f"주장:\n{json.dumps(items, ensure_ascii=False)}\n\n"
                         f"후보 공시:\n{json.dumps(candidates, ensure_ascii=False)}"))
    by_no = {f.rcept_no: f for f in filings}
    by_id = {c.id: c for c in claims}
    result = NarrativeResult()
    for j in out["judgments"]:
        claim = by_id.get(j["claim_id"])
        if claim is None or claim.id in result.verdicts:
            continue
        result.verdicts[claim.id] = _checked(claim, j, by_no)
        result.raw_label[claim.id] = j["label"]
        if claim.field == "계약상대방":
            others = {n for n in j["other_rcept_nos"] if n in by_no}
            result.other_by_claim[claim.id] = others
            result.other_counterparty |= others
    return result


def _checked(claim: Claim, j: dict, by_no: dict[str, Filing]) -> Verdict:
    """LLM 판정을 근거 span 으로 검사한다."""
    if j["label"] == "판단불가":
        return Verdict(claim=claim, label="판단불가", evidence=[], reason=j["reason"])
    span = _flat(j["disclosure_span"])
    cited = [by_no[n] for n in dict.fromkeys(j["rcept_nos"]) if n in by_no]
    if not span or not any(span in _field_value(f, claim.field) for f in cited):
        return Verdict(claim=claim, label="판단불가", evidence=[],
                       reason=f"근거 span 없음: 판정이 인용한 공시 {FIELD_LABEL[claim.field]}에 "
                              f"'{span}'이(가) 없음")
    evidence = [Evidence(rcept_no=f.rcept_no, field=FIELD_LABEL[claim.field], value=_field_value(f, claim.field),
                         rcept_dt=f.rcept_dt.isoformat(), note=f"근거 span '{span}'") for f in cited]
    label = j["label"]
    holding = [f for f in cited if span in _field_value(f, claim.field)]
    if label == "일치" and all(f.status == "정정" and claim.field in f.changed for f in holding):
        # 그 값이 정정으로 공개·변경된 공시에만 있다 → 정정 후 일치
        label = "정정 후 일치"
    return Verdict(claim=claim, label=label, evidence=evidence, reason=j["reason"])

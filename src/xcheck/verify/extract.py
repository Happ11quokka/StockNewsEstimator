"""주장 추출(LLM). 기사만 입력하고 기준일·공시는 넣지 않는다(같은 기사는 같은 녹화본을 쓴다)."""
from __future__ import annotations

from xcheck.llm import LLM
from xcheck.verify.amounts import parse_amount
from xcheck.verify.schema import FIELDS, Article, Claim

SYSTEM = """너는 한국 경제 기사에서 공급계약 공시와 대조할 수 있는 주장을 뽑는 추출기다.

뽑을 필드: 계약금액, 매출액 대비 비율, 계약기간, 계약상대방, 계약 내용.
규칙
- 기사의 주어 기업이 맺은 특정 공급·판매·수주 계약에 대한 사실 주장만 뽑는다.
- 전망, 추정, 누적·연간 합계(예: "올해 누적 수주 3조"), 다른 회사의 계약은 뽑지 않는다.
- span 은 기사 원문을 한 글자도 바꾸지 않은 부분 문자열이다. 계약금액이면 숫자와 단위가 들어간 최소 표현
  (예: "1조2000억원", "9200억")을 그대로 쓴다.
- 같은 표현이 여러 번 나오면 한 번만 뽑는다. 서로 다른 금액(예: 합계와 구성 금액)은 각각 뽑는다.
- company 에는 기사 속 주어 기업의 이름을 공식 상호에 가깝게 적는다(약칭이면 풀어서)."""

SCHEMA = {
    "type": "object",
    "properties": {
        "company": {"type": "string"},
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "field": {"type": "string", "enum": list(FIELDS)},
                    "span": {"type": "string"},
                },
                "required": ["field", "span"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["company", "claims"],
    "additionalProperties": False,
}


def extract_claims(article: Article, llm: LLM) -> tuple[str, list[Claim]]:
    """(기사 속 기업명, 주장 목록). 원문에 없는 span 은 버린다."""
    out = llm.json(role="extract", system=SYSTEM, schema=SCHEMA, purpose="extract_claims",
                   user=f"기사:\n{article.full_text}")
    text = article.full_text
    claims: list[Claim] = []
    seen: set[tuple[str, str]] = set()
    for c in out["claims"]:
        span = c["span"].strip()
        if span not in text or (c["field"], span) in seen:
            continue
        seen.add((c["field"], span))
        value, unit = None, None
        if c["field"] == "계약금액":
            amt = parse_amount(span)
            if amt is not None:
                value, unit = float(amt.krw), "원"
        claims.append(Claim(id=f"{article.id}#c{len(claims) + 1}", article_id=article.id,
                            field=c["field"], value=value, unit=unit, span=span))
    return out.get("company", ""), claims

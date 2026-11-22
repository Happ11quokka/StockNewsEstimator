"""주장 추출(LLM). 기사만 입력하고 기준일·공시는 넣지 않는다(같은 기사는 같은 녹화본을 쓴다)."""
from __future__ import annotations

from xcheck.llm import LLM
from xcheck.verify.amounts import parse_amount
from xcheck.verify.schema import FIELDS, Article, Claim

SYSTEM = """너는 한국 경제 기사에서 공급계약 공시와 대조할 수 있는 주장을 뽑는 추출기다.

뽑을 필드: 계약금액, 매출액 대비 비율, 계약기간, 계약상대방, 계약 내용.
규칙
- 입력에 "주어 기업"이 있으면 그 회사가 맺은 공급·판매·수주 계약에 대한 주장만 뽑는다(없으면 기사의 주어 기업).
  여러 회사 소식을 모은 기사(공시 모음, 단신 묶음)에서는 주어 기업 문장만 보고, 다른 회사의 계약은 뽑지 않는다.
  실적(매출·영업이익), 주가, 수주 목표도 뽑지 않는다. 주어 기업의 계약 주장이 없으면 claims 는 빈 배열이다.
- kind 는 셋 중 하나다.
  - "사실": 이미 맺은 특정 계약 하나(같은 날 함께 발표된 기존 계약 증액 포함)에 대한 주장. 같은 날 함께 맺은 여러
    계약의 합계("3건 합계 9927억", "1조원 규모 수주")도 사실이다. 계약서에 정한 인도·완료 시점("2027년 6월까지 인도")은
    미래 날짜여도 사실이다.
  - "전망·추정": 예상, 유력, 추진, 협상 중, 우선협상대상자·시공사 선정, 의향서·합의각서(LOI·MOU·MOA)처럼 계약 자체가
    확정되지 않은 내용.
  - "누적·합계": 다른 날 맺은 여러 계약이나 기간에 걸친 누적·연간·반기 합계, 컨소시엄·합작 전체 규모
    ("올해 누적 수주 3조", "상반기에만 1조4200억", "공동 수주한 전체 3조1000억원").
- span 은 기사 원문(제목 포함)을 한 글자도 바꾸지 않은 최소 부분 문자열이다.
  - 계약금액: 숫자와 단위가 든 최소 표현("1조2000억원", "9200억", "6.5조"). 바로 뒤에 "대", "이상", "넘는" 같은
    범위 표현이 붙어 있으면 함께 넣는다("1조원대"). 외화 금액에 원화 환산이 같이 있으면 원화 표현만 뽑는다.
  - 매출액 대비 비율: 퍼센트 숫자가 든 표현("매출의 40%", "매출액 대비 30.7%").
  - 계약기간: 날짜·기간 표현과 붙은 조사까지("2029년까지", "향후 7년간", "2023년 7월부터 2029년 12월까지").
  - 계약상대방: 기사에 쓰인 상대방 이름 그대로("화이자", "BMS", "유럽 소재 선사").
  - 계약 내용: 계약 대상을 나타내는 짧은 명사구("의약품 위탁생산(CMO) 계약", "LNG선 2척", "석유화학 플랜트").
    "~을 공급", "~에 대한 건조 계약"처럼 뒤에 붙는 서술은 넣지 않는다.
- 같은 필드에 글자까지 같은 표현이 여러 번 나오면 한 번만 뽑는다. 표기가 조금이라도 다르면 같은 계약의 같은 값이라도
  제목과 본문에서 각각 뽑는다. 서로 다른 금액(예: 합계와 구성 금액)도 각각 뽑는다.
- company 에는 기사 속 주어 기업의 이름을 공식 상호에 가깝게 적는다(약칭·별칭이면 풀어서, 예: 삼바 → 삼성바이오로직스).

예시(모두 학습 분할 사건)
- EV20230109800082 제목 "삼성엔지니어링, 카타르서 1.6조 에틸렌 사업 수주", 본문 "약 1조6000억원", "44개월",
  "CTCI와 공동 수주한 전체 계약금액 3조1000억원" → 계약금액 "1.6조"(사실), "1조6000억원"(사실),
  계약기간 "44개월"(사실), 계약금액 "3조1000억원"(누적·합계).
- EV20230626800002 제목 "6.5조 수주 '잭팟' 현대건설", 본문 "6조5545억원" → 계약금액 "6.5조"(사실), "6조5545억원"(사실).
- EV20230403800067 제목 "LNG선 2척 수주", 본문 "액화천연가스(LNG) 운반선 2척" → 계약 내용 "LNG선 2척",
  "액화천연가스(LNG) 운반선 2척"(둘 다 사실).
- EV20230414800076 "같은 날 3건 계약, 합계 9927억원(1조원 규모)" → 계약금액 "9927억원", "1조원"(둘 다 사실, 같은 날 합계).
- EV20230710800001 "의향서(LOI)를 맺은 1005억원 규모 추가 계약" → 계약금액 "1005억원"(전망·추정)."""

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
                    "kind": {"type": "string", "enum": ["사실", "전망·추정", "누적·합계"]},
                },
                "required": ["field", "span", "kind"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["company", "claims"],
    "additionalProperties": False,
}


def extract_claims(article: Article, llm: LLM, subject: str | None = None) -> tuple[str, list[Claim]]:
    """(기사 속 기업명, 주장 목록). 원문에 없는 span 은 버린다.
    subject: 종목코드로 이미 아는 주어 기업 이름(여러 회사 소식을 모은 기사에서 다른 회사 계약을 뽑지 않게)."""
    head = f"주어 기업: {subject}\n\n" if subject else ""
    out = llm.json(role="extract", system=SYSTEM, schema=SCHEMA, purpose="extract_claims",
                   user=f"{head}기사:\n{article.full_text}")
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
                            field=c["field"], value=value, unit=unit, span=span, kind=c["kind"]))
    return out.get("company", ""), claims

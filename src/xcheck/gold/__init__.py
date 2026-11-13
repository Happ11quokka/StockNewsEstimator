"""규칙 기반 숫자 정답(티켓 17, LLM 없음). 엔진(xcheck.verify)·judge 프롬프트와 독립인 구현이다.

기사 문장에서 금액·매출액 대비 비율·계약기간 표현을 정규식으로 뽑고, 기준일까지의 사건 공시 필드와
라벨 가이드 v2(notes/05-label-guide.md) §3·§4 숫자 규칙으로 결정론적으로 비교해 주장별 정답 라벨을 만든다.

공개 진입점
- parse_amount(text)                     금액 표현 → 값과 같은 값으로 보는 범위
- extract_claims(title, text, company=)  기사 → 숫자 주장(span·위치·필드·kind·값)
- label_claim(claim, filings, as_of)     주장 하나 ↔ 기준일까지 공시 → 정답 라벨·사유 코드·근거
- load_filings(dart_db, rcept_nos)       DART DB → Filing(금액·비율·기간·유보·외화·정정 전 금액)
- build_split(split) / write_split(...)  DATA_DIR/gold/<split>.jsonl + summary
- agreement(gold, judge) / agreement_split(split)  judge 숫자 라벨과 혼동표(dev·train)
"""
from .build import agreement, agreement_split, agreement_table, build_split, load_filings, write_split
from .compare import Filing, GoldVerdict, label_claim
from .extract import Claim, extract_claims
from .numbers import Amount, Period, Ratio, parse_amount, parse_period, parse_ratio

__all__ = ["Amount", "Claim", "Filing", "GoldVerdict", "Period", "Ratio", "extract_claims", "label_claim",
           "parse_amount", "parse_period", "parse_ratio"]

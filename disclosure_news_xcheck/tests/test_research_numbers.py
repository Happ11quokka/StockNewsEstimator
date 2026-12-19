"""수치 검사(research/numbers.py)의 표: 실제로 쓰일 법한 문장과 근거. 걸러야 할 문장과 통과해야 할 문장을 같은 수로 둔다.

느슨하게 고치면 지어낸 수치가 통과하고, 조이면 맞는 문장이 빠진다. 규칙을 바꿀 때는 두 표에 같이 더한다.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from xcheck.research.calculator import CalcInput, resolve
from xcheck.research.numbers import find_numbers, unsupported
from xcheck.research.types import Evidence, ToolError, Value

# (문장, 근거 글)
PASS = [
    # 라벨처럼 보이지만 근거에 있는 수치
    ("영업이익은 실제 5,000억원을 기록했다", "영업이익 5,000억원"),
    ("매출은 2012.5억원이다", "매출액 2,012.5억원"),
    ("재고자산회전율은 9.99회다", "재고자산회전율 9.99회"),
    ("재고자산회전율은 10회다", "재고자산회전율(회) | 10"),
    ("금리가 25bp 올랐다", "기준금리를 0.25%p 인상"),
    ("영업이익률이 102bp 낮아졌다", "영업이익률 변화 -1.02%p"),
    ("EV/EBITDA는 8.5x다", "EV/EBITDA 8.5배"),
    ("수주액이 '5,000억원'에 이른다", "수주액 5,000억원"),
    ("계약금액은 KRW5,000억이다", "계약금액 5,000억원"),
    # 순번, 조문, 기간, 모델명, 횟수
    ("제3대 회장이 제57기 주주총회에서 선임됐다", "회장 선임"),
    ("상법 제398조에 따라 승인했다", "이사회 승인"),
    ("2025.12.31 기준이며 2025.3분기 보고서를 봤다", "보고서"),
    ("이사회를 12회 열었고 제15회 회사채를 발행했다", "이사회 개최"),
    ("KF-21 대당 가격은 확인되지 않았다", "KF-21"),
    ("'24년 2x nm급 공정을 도입했다", "공정 도입"),
    # 작은 개수
    ("보통주 1주당 1,500원을 배당한다", "주당 배당금 1,500원"),
    ("4개 분기 연속 흑자다", "1분기부터 4분기까지 모두 영업흑자"),
    ("3개 부문으로 나뉜다", "사업부문은 조선, 해양, 토건"),
    ("4대 은행이 참여했다", "국민, 신한, 하나, 우리은행"),
    ("30대 그룹에 들고 15개국에 진출했다", "대기업집단. 해외 법인"),
    ("5명 중 1명이 연구직이다", "연구 인력 비중 20%"),
    ("24시간 가동한다", "상시 가동"),
    # 달러 배수
    ("매출은 12억 달러다", "Revenue was $1.2B in 2024, up from $900M in 2023."),
    ("매출은 전년 9억 달러에서 늘었다", "Revenue was $1.2B in 2024, up from $900M in 2023."),
    ("순이익은 14억 달러다", "net income of US$1.4bn으로 집계"),
    ("Revenue was $1.4B", "Revenue | $1.4 billion"),
    ("수수료는 5,000달러다", "a fee of $5K"),
    ("Capex rose to $500M", "(in millions)\nCapital expenditures | $500 | $420"),
    # 반올림
    ("매출은 약 2조원이다", "매출 1조 9,400억원"),
    ("매출은 11조원이다", "매출 10조 6,500억원"),
    ("영업이익률은 약 5%다", "영업이익률 4.7%"),
    ("Margin was about 25%", "operating margin of 24.6%"),
]
FAIL = [
    # 라벨로 잘못 읽히던 지어낸 수치
    ("영업이익은 실제 5,000억원을 기록했다", "영업이익 1,000억원"),
    ("영업이익이 실제 30% 늘었다", "영업이익 증가율 12%"),
    ("매출은 2012.5억원이다", "매출액 1,500억원"),
    ("재고자산회전율은 9.99회다", "재고자산회전율 4.20회"),
    ("재고자산회전율은 10회다", "재고자산회전율 4회"),
    ("금리가 999bp 올랐다", "기준금리를 0.25%p 인상"),
    ("영업이익률이 102bp 낮아졌다", "영업이익률 변화 -0.5%p"),
    ("EV/EBITDA는 8.5x다", "EV/EBITDA 6.1배"),
    ("과제 5,000억원을 수주했다", "수주액 1,000억원"),
    ("수주액이 '5,000억원'에 이른다", "수주액 1,000억원"),
    ("계약금액은 KRW5,000억이다", "계약금액 1,000억원"),
    ("점유율은 A30%다", "점유율 12%"),
    ("K9 5,000억원을 수출했다", "K9 1,000억원 수출"),
    ("수익은 12배다", "이사회 개최(회) | 12"),
    # 크기가 있는 수량
    ("선박 3척을 수주했다", "선박 2척 수주"),
    ("직원은 3,000명이다", "직원 2,500명"),
    ("차량 1,234대를 팔았다", "차량 판매 1,100대"),
    ("자사주 45주를 소각했다", "자사주 54주 소각"),
    ("점포는 45개다", "점포 54개"),
    ("보통주 1주당 2,500원을 배당한다", "주당 배당금 1,500원"),
    # 달러 배수
    ("매출은 12억 달러다", "Revenue was $1.2M in 2024"),
    ("매출은 1.2달러다", "Revenue was $1.2B in 2024"),
    ("순이익은 14억 달러다", "net income of $1.4mn"),
    ("Revenue was $1.4B", "Revenue | $1.4 million"),
    ("수수료는 5,000달러다", "a fee of $5M"),
    ("Capex rose to $500B", "(in millions)\nCapital expenditures | $500 | $420"),
    # 반올림
    ("매출은 1조원이다", "매출 5,000억원"),
    ("매출은 1조원이다", "매출 1조 4,900억원"),
    ("매출은 약 2조원이다", "매출 1조 6,000억원"),
    ("이자보상배율은 1배다", "이자보상배율 0.6배"),
    ("Margin was about 1%", "operating margin of 0.5%"),
    ("매출은 12조원이다", "매출 10조 6,500억원"),
]


@pytest.mark.parametrize("said, source", PASS)
def test_supported_sentences_pass(said, source):
    assert unsupported(said, [(source, ())]) == []


@pytest.mark.parametrize("said, source", FAIL)
def test_unsupported_numbers_are_caught(said, source):
    assert unsupported(said, [(source, ())]) != []


def test_the_two_tables_stay_balanced():
    assert len(PASS) == len(FAIL)


def test_turnover_and_basis_points_match_calculated_values():
    """계산 도구는 회전율을 '배'로, 비율의 차이를 '%p'로 낸다."""
    assert unsupported("회전율은 9.99회다", [("", (Value("값", "9.9912", "배"),))]) == []
    assert unsupported("102bp 낮아졌다", [("", (Value("값", "-1.02", "%p"),))]) == []
    assert unsupported("150bp 낮아졌다", [("", (Value("값", "-1.02", "%p"),))]) == ["150bp"]


@pytest.mark.parametrize("text, number, amount, unit", [
    ("Revenue was $1.2B in 2024", "$1.2B", "1200000000", "달러"),
    ("Revenue was $900M in 2023", "$900M", "900000000", "달러"),
    ("Revenue was $1.4bn", "$1.4bn", "1400000000", "달러"),
    ("The fee was $5K", "$5K", "5000", "달러"),
    ("금리 인상 폭 25bp", "25bp", "0.25", "%p"),
    ("재고자산회전율 9.99회", "9.99회", "9.99", "회"),
])
def test_calculator_reads_the_written_multiplier(text, number, amount, unit):
    got = resolve(CalcInput(evidence_id="E1", quote=text, number=number), Evidence("E1", "웹 문서", "t", "2025-01-01", "", text))
    assert (got.number, got.unit) == (Decimal(amount), unit)


def test_unknown_suffix_leaves_the_unit_unconfirmed():
    text = "Revenue was $1.25Z last year"
    assert [(n.units, n.label) for n in find_numbers(text)] == [((), False)]
    with pytest.raises(ToolError, match="단위를 근거에서 확인할 수 없어"):
        resolve(CalcInput(evidence_id="E1", quote=text, number="$1.25"), Evidence("E1", "웹 문서", "t", "2025-01-01", "", text))

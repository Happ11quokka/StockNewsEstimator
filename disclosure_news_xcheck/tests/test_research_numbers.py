"""수치 검사(research/numbers.py)의 표: 실제로 쓰일 법한 문장과 근거. 

맞는 문장이 빠지지 않는 것이 먼저다(사용자 결정, 2026-12-19). 애매하면 통과시키고, 어떤 반올림이나 표기로도 설명되지 않는 값만 거른다.
그래서 통과할 문장의 표가 더 길다. 계산 도구는 그대로 엄격하다: 단위나 배수를 읽지 못하면 거절한다.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from xcheck.research.calculator import CalcInput, resolve
from xcheck.research.numbers import unsupported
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
    ("영업이익률은 0.3%다", "영업이익률 0.27%"),
    ("매출이 약 2% 늘었다", "매출 증가율 1.7%"),
    ("약 3조원 규모다", "2조 6,000억원"),
    ("매출이 약 2배로 늘었다", "매출 2.3배"),
    ("매출의 약 3배다", "매출의 2.63배"),
    ("이익률이 0.1%p 올랐다", "이익률 0.08%p 상승"),
    ("매출은 약 2조원이다", "매출 1조 6,000억원"),
    ("revenue of about $2 billion", "revenue of $1,750 million"),
    # 어림하는 말
    ("약 7,000억원 규모다", "6,722억원"),
    ("부채비율은 200%를 넘는다", "부채비율 203.4%"),
    ("매출이 5,000억원 가까이 됐다", "매출 4,870억원"),
    ("매출이 5,000억원을 웃돌았다", "매출 5,340억원"),
    ("직원은 300명 남짓이다", "직원 312명"),
    ("점유율은 40% 안팎이다", "점유율 38.2%"),
    ("주가는 1,500원대다", "1,523원"),
    ("직원 200여 명이 일한다", "직원 203명"),
    ("5,000여억원을 들였다", "투자액 5,120억원"),
    ("nearly $5 billion in sales", "sales of $4.8 billion"),
    ("over $1 billion in sales", "sales of $1.2 billion"),
    # 단위를 달리 쓰거나 한쪽에 적지 않음
    ("마진이 50bp 하락했다", "gross margin decreased 50 basis points"),
    ("Net debt/EBITDA was 2.5x", "leverage of 2.5 times"),
    ("PER은 18.5배다", "PER | 18.5 | 17.2"),
    ("P/E of 18x", "P/E ratio 18"),
    ("총자산회전율은 0.8회다", "총자산회전율 0.8"),
    ("ROE는 15.2%다", "ROE 15.2"),
    ("재고자산이 연 4회 회전한다", "재고자산회전율 4.0회"),
    ("약 3,000~4,000억원을 쓴다", "3,000억~4,000억원"),
    ("2 x 600MW gas turbines ordered", "two 600MW gas turbines"),
    # 띄어 쓰거나 줄인 배수
    ("매출은 12억 달러다", "Revenue was $1.2 B"),
    ("매출은 9억 달러다", "Revenue was $900 M in 2023"),
    ("매출은 12억 달러다", "a $1.2-billion deal"),
    ("매출은 12억 달러다", "Revenue was $1.2 bil. in 2024"),
    ("매출은 €1.2B다", "sales of 1.2 billion euros"),
    # 개수와 순위, 기간, 이름에 든 수
    ("17개 국가에 진출했다", "17개국 진출"),
    ("12개 회사를 거느린다", "계열사 12개사"),
    ("12개 계열사를 거느린다", "계열사 12곳"),
    ("100여 개국에 수출한다", "100개국에 수출"),
    ("정관제10조에 따라 배당한다", "정관에 따른 배당"),
    ("글로벌 100대 제약사에 들었다", "세계 상위 제약사"),
    ("30대 고객이 늘었다", "젊은 고객 증가"),
    ("15주 연속 올랐고 48시간 파업이 있었다", "상승세, 파업"),
    ("S&P 500에 편입됐고 ASC 606을 적용한다", "지수 편입, 수익 기준서"),
]
PASS += [
    # 기준을 넘거나 밑돈다는 말
    ("이자보상배율은 1배 미만이다", "이자보상배율 0.6배"),
    ("이자보상배율이 1배를 밑돈다", "이자보상배율 0.6배"),
    ("부채비율이 100%를 넘는다", "부채비율 148%"),
    ("부채비율은 200% 이하다", "부채비율 110%"),
    ("유동비율은 100%를 웃돈다", "유동비율 141%"),
    ("매출이 10% 이상 늘었다", "매출 증가율 14.2%"),
    ("매출이 5,000억원을 돌파했다", "매출 5,340억원"),
    ("수주가 10조원을 돌파", "수주 11조 2,000억원"),
    ("영업이익률이 5%에 못 미쳤다", "영업이익률 3.1%"),
    ("Backlog rose to over $1 billion", "backlog of $1.6 billion"),
    # 배수와 증가율
    ("매출이 두 배로 늘었다", "매출 증가율 98%"),
    ("매출이 2.1배가 됐다", "매출 증가율 110%"),
    ("부채비율은 1.2배다", "부채비율 120%"),
    # 범위로 적은 영문 금액
    ("Revenue of $1.2-$1.5 billion is expected", "We expect revenue of $1.2-$1.5 billion"),
    ("가이던스는 12억~15억 달러다", "revenue of $1.2 billion to $1.5 billion"),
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
    ("약 3조원 규모다", "2조 2,000억원"),
    ("revenue of about $2 billion", "revenue of $1,200 million"),
    ("매출이 5,000억원을 넘는다", "매출 1,000억원"),
    ("이자보상배율은 1배다", "이자보상배율 0.6배"),
    ("Margin was about 1%", "operating margin of 0.5%"),
    ("매출은 12조원이다", "매출 10조 6,500억원"),
    ("마진이 50bp 하락했다", "gross margin decreased 120 basis points"),
    ("Net debt/EBITDA was 2.5x", "leverage of 4.5 times"),
    ("PER은 18.5배다", "PER | 12.1 | 17.2"),
    ("재고자산이 연 99회 회전한다", "재고자산회전율 4.0회"),
    ("매출은 $1.2 M이다", "Revenue was $1.2 B"),
    ("매출은 12억 달러다", "a $1.2-million deal"),
    ("매출은 €1.2B다", "sales of €900M"),
]


FAIL += [
    ("매출이 5,000억원을 넘는다", "매출 1,000억원"),
    ("부채비율이 200%를 넘는다", "부채비율 148%"),
    ("부채비율은 100% 미만이다", "부채비율 148%"),
    ("매출이 1,000억원을 돌파했다", "매출 9,000억원"),
    ("매출이 5배로 늘었다", "매출 증가율 98%"),
]


@pytest.mark.parametrize("said, source", PASS)
def test_supported_sentences_pass(said, source):
    assert unsupported(said, [(source, ())]) == []


@pytest.mark.parametrize("said, source", FAIL)
def test_unsupported_numbers_are_caught(said, source):
    assert unsupported(said, [(source, ())]) != []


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
    ("Revenue was $1.2 B in 2024", "$1.2 B", "1200000000", "달러"),
    ("Revenue was $1.2 bil. in 2024", "$1.2 bil.", "1200000000", "달러"),
    ("a $1.2-billion deal", "$1.2-billion", "1200000000", "달러"),
    ("margin fell 50 basis points", "50 basis points", "0.5", "%p"),
    ("inventory turned 9.5 times", "9.5 times", "9.5", "배"),
])
def test_calculator_reads_the_written_multiplier(text, number, amount, unit):
    got = resolve(CalcInput(evidence_id="E1", quote=text, number=number), Evidence("E1", "웹 문서", "t", "2025-01-01", "", text))
    assert (got.number, got.unit) == (Decimal(amount), unit)


@pytest.mark.parametrize("text, number, why", [
    ("Revenue was $1.25Z last year", "$1.25", "단위를 근거에서 확인할 수 없어"),
    ("Revenue was $1.25 Z last year", "$1.25", "단위를 근거에서 확인할 수 없어"),
    ("Revenue was $1.2 B", "$1.2", "수치가 없습니다"),   # 배수를 빼고 옮김
    ("P/E ratio was 18.5", "18.5", "단위를 근거에서 확인할 수 없어"),
    ("투자액은 5,000여억원", "5,000여억원", "어림한 수치"),
])
def test_calculator_stays_strict(text, number, why):
    """문장 검사는 느슨하지만, 계산은 틀린 배수가 조용히 틀린 결과가 되므로 읽지 못한 것을 쓰지 않는다."""
    with pytest.raises(ToolError, match=why):
        resolve(CalcInput(evidence_id="E1", quote=text, number=number), Evidence("E1", "웹 문서", "t", "2025-01-01", "", text))


@pytest.mark.parametrize("text, number", [
    ("We expect revenue of $1.2-$1.5 billion", "$1.2"), ("revenue between $1.2 and $1.5 billion", "$1.2"),
    ("revenue of $10-15 million", "$10"), ("revenue of $38 to $40 billion", "$38"),
    ("revenue of $1.2, $1.3 and $1.5 billion", "$1.2")])
def test_calculator_refuses_the_low_end_of_a_range(text, number):
    e = Evidence("E1", "공시 원문", "10-K", "2025-02-01", "https://x.test", text)
    with pytest.raises(ToolError):
        resolve(CalcInput(evidence_id="E1", quote=text, number=number), e)


def test_calculator_still_reads_plain_dollars_and_the_high_end():
    for text, number, amount in (("dividends of $2.50 per share", "$2.50", "2.50"), ("revenue of $1.2-$1.5 billion", "$1.5 billion", "1500000000")):
        e = Evidence("E1", "공시 원문", "10-K", "2025-02-01", "https://x.test", text)
        assert resolve(CalcInput(evidence_id="E1", quote=text, number=number), e).number == Decimal(amount)


TABLE = "(Dollars in millions) | Net Sales | % of Total | Income\nHealth Care | 8,421 | 24.6 | 1,815"


@pytest.mark.parametrize("sentence,source,ok", [
    ("헬스케어는 전체의 24.6%다", TABLE, True), ("헬스케어는 전체의 24.7%다", TABLE, False), ("헬스케어는 전체의 1,815%다", TABLE, False),
    ("영업이익률은 5.02%다", "(In millions, except per share data) | 2022\nNet sales | $9,100\nDiluted EPS | 5.02", False),
    ("영업현금흐름은 $7,454M이다", "(Millions) | 2022 | 2021\nNet cash | $5,591 | $7,454", True),
    ("영업현금흐름은 $7,454B이다", "(Millions) | 2022 | 2021\nNet cash | $5,591 | $7,454", False),
    ("영업현금흐름은 $7,454M이다", "Sales (millions) | $18,400 | $9,901\nNet cash | $5,591 | $7,454", False)])
def test_percent_columns_and_bare_scale_headings(sentence, source, ok):
    assert (unsupported(sentence, [(source, ())]) == []) is ok


def test_average_of_ratios():
    from xcheck.research.calculator import compute
    from xcheck.research.types import Value
    got = compute("평균", [Value("값", x, "%", "원가율") for x in ("56.2", "55.4", "53.8")])
    assert (round(got[0], 2), got[1]) == (Decimal("55.13"), "%")


@pytest.mark.parametrize("text, source, missing", [
    ("주당 가치는 8만 8,047원이다", "주당 가치 88,047원", []),
    ("11만 2,320원에서 7만 992원까지다", "112,320원, 70,992원", []),
    ("주당 가치는 8만 8,047원이다", "주당 가치 98,047원", ["8만 8,047원"]),
    ("생산량은 3만 500대다", "생산량 3만대, 500대", [])])
def test_spaced_amounts_after_man_are_one_number(text, source, missing):
    assert unsupported(text, [(source, ())]) == missing

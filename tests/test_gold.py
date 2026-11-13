"""17: 규칙 기반 숫자 정답(LLM 없음). 기대값은 라벨 가이드 v2(notes/05-label-guide.md) §3·§4·§6 예시에서 가져온다.

엔진(xcheck.verify)과 독립인지가 이 모듈의 존재 이유라 엔진 코드를 import 하지 않는다.
"""
from __future__ import annotations

import pytest

from xcheck.gold import parse_amount

억 = 10**8
조 = 10**12


@pytest.mark.parametrize("text, lo, hi", [
    ("1조2천억", 1_1500 * 억, 1_3000 * 억),
    ("6.5조", 6_4500 * 억, 6_6000 * 억),
    ("22조", 21_5000 * 억, 23 * 조),
    ("1357억", 1356.5 * 억, 1358 * 억),
    ("3,040억원", 3035 * 억, 3050 * 억),
    ("1조810억", 1_0805 * 억, 1_0820 * 억),
    ("8500억", 8450 * 억, 8600 * 억),
    ("3300억", 3250 * 억, 3400 * 억),
    ("2.9조", 2_8500 * 억, 3 * 조),
    ("1.6조", 1_5500 * 억, 1_7000 * 억),
    ("약 1조6000억원", 1_5500 * 억, 1_7000 * 억),
    ("3593억원", 3592.5 * 억, 3594 * 억),
    ("3억2000만원", 3_1500 * 10**4, 3_3000 * 10**4),
    ("1,602,984백만원", 1_602_983_500_000, 1_602_985_000_000),
])
def test_amount_range_is_rounding_or_truncation_of_the_last_significant_digit(text, lo, hi):
    a = parse_amount(text)
    assert (a.low, a.high) == (pytest.approx(lo), pytest.approx(hi))
    assert a.high_inclusive is False


@pytest.mark.parametrize("text, lo, hi", [
    ("3500억원대", 3500 * 억, 3600 * 억),
    ("1조원대", 1 * 조, 2 * 조),
    ("1조여원", 1 * 조, 2 * 조),
    ("3000여억원", 3000 * 억, 4000 * 억),
])
def test_dae_and_yeo_mean_at_least_the_value_below_the_next_unit(text, lo, hi):
    a = parse_amount(text)
    assert (a.low, a.high) == (pytest.approx(lo), pytest.approx(hi))


@pytest.mark.parametrize("text", ["1조 이상", "1조원 이상", "1조원을 돌파", "1조원 넘는", "1조원이 넘는"])
def test_isang_and_dolpa_are_lower_bounds_only(text):
    a = parse_amount(text)
    assert a.low == pytest.approx(1 * 조) and a.high is None


# ---------- 추출 ----------

from xcheck.gold import extract_claims  # noqa: E402


def _by_span(claims):
    return {c.span: c for c in claims}


def test_extracts_amounts_period_and_marks_joint_total_as_aggregate():
    """가이드 예시 5(EV20230109800082)."""
    title = "삼성엔지니어링, 카타르서 1.6조 에틸렌 사업 수주"
    text = ("삼성엔지니어링은 대만 CTCI와 조인트 벤처를 구성해 계약을 따냈다.\n"
            "전체 계약금액 3조1000억원 가운데 삼성엔지니어링 계약 규모는 약 1조6000억원이고, 계약기간은 44개월이다.\n"
            "완공되면 세계 최대 규모인 연간 208만톤 에틸렌을 생산한다.")
    c = _by_span(extract_claims(title, text))
    assert set(c) == {"1.6조", "3조1000억원", "1조6000억원", "44개월"}
    assert (c["1.6조"].source, c["1.6조"].start) == ("title", title.index("1.6조"))
    assert text[c["44개월"].start:c["44개월"].end] == "44개월"
    assert c["1.6조"].field == c["1조6000억원"].field == "계약금액"
    assert c["1조6000억원"].kind == "사실" and c["1조6000억원"].amount.qualifier == "약"
    assert c["3조1000억원"].kind == "누적·합계"
    assert c["44개월"].field == "계약기간" and c["44개월"].period.months == 44


def test_extracts_ratio_and_end_date_and_amount():
    """가이드 예시 7(EV20240318800128)."""
    title = "HD현대중공업, 암모니아 운반선 3척 4896억원에 수주"
    text = "계약금액은 최근 매출액 대비 5.41% 규모다.\n이 선박들은 2027년 12월까지 선주사에 인도될 예정이다."
    c = _by_span(extract_claims(title, text))
    assert c["4896억원"].field == "계약금액"
    r = next(x for x in c.values() if x.field == "매출액 대비 비율")
    assert r.span == "5.41%" and r.ratio.value == pytest.approx(5.41)
    p = next(x for x in c.values() if x.field == "계약기간")
    assert p.span.startswith("2027년 12월") and (p.period.end_year, p.period.end_month) == (2027, 12)
    assert not any("3척" in s for s in c)


def test_same_expression_in_one_field_is_extracted_once():
    c = extract_claims("A사, 3000억 수주", "A사가 3000억 규모 공급계약을 맺었다.\n3000억 규모다.")
    assert [x.span for x in c] == ["3000억"]
    assert c[0].source == "title"


def test_non_contract_numbers_are_out_of_scope_or_not_extracted():
    text = ("회사의 지난해 매출 2조5622억원의 절반 수준이다.\n주가는 5% 올랐다.\n"
            "연간 2만대를 생산하고 208만톤을 처리한다.")
    c = _by_span(extract_claims("", text))
    assert c["2조5622억원"].field == "범위 밖" and c["2조5622억원"].reason.startswith("out_of_scope")
    assert c["5%"].field == "범위 밖"
    assert not any("2만" in s or "208만" in s for s in c)


def test_forecast_context_makes_the_claim_a_forecast():
    c = _by_span(extract_claims("", "B사는 3조원 규모 사업 수주를 추진하고 있다."))
    assert c["3조원"].kind == "전망·추정"


def test_foreign_amount_with_won_conversion_keeps_only_the_won_expression():
    c = _by_span(extract_claims("", "계약 규모는 2억4200만달러(약 3213억원)이다."))
    assert set(c) == {"3213억원"}
    c = _by_span(extract_claims("", "계약 규모는 3213억원(2억4200만 달러)이다."))
    assert set(c) == {"3213억원"}


def test_foreign_only_amount_is_a_foreign_amount_claim():
    c = _by_span(extract_claims("", "C사가 2억7063만달러 규모 공급계약을 체결했다."))
    a = c["2억7063만달러"]
    assert a.field == "계약금액" and a.amount.currency == "USD"
    assert a.amount.value == pytest.approx(270_630_000)


def test_lower_bound_qualifier_is_part_of_the_span():
    c = extract_claims("D사, 1조원대 수주", "D사가 1조원 이상 규모 계약을 맺었다.")
    assert {x.span: x.amount.qualifier for x in c} == {"1조원대": "대", "1조원 이상": "이상"}


@pytest.mark.parametrize("text, span, field, kind", [
    ("삼성바이오로직스가 화이자로부터 1조2000억원(작년 매출의 40%)에 달하는 물량을 수주했다.", "1조2000억원", "계약금액", "사실"),
    ("현대로템 2분기 매출액은 전년 동기 대비 25.6% 증가한 9868억원이다.", "9868억원", "범위 밖", "사실"),
    ("전 거래일보다 9000원(1.17%) 오른 78만1000원에 거래되고 있다.", "78만1000원", "범위 밖", "사실"),
    ("전 거래일보다 9000원(1.17%) 오른 78만1000원에 거래되고 있다.", "9000원", "범위 밖", "사실"),
    ("이번에 215억원을 수주받으면서 누적 2000억원을 넘어섰다.", "215억원", "계약금액", "사실"),
    ("이번에 215억원을 수주받으면서 누적 2000억원을 넘어섰다.", "2000억원을 넘어", "계약금액", "누적·합계"),
    ("HD현대일렉트릭은 미국·유럽에서만 2928억원대 수주를 따냈다고 밝혔다.", "2928억원대", "계약금액", "누적·합계"),
    ("삼성바이오, 연간 최대 수주액 달성하나...화이자와 1조2000억원 규모 CMO 계약", "1조2000억원", "계약금액", "사실"),
    ("현대건설, 사우디서 50억달러 수주 임박", "50억달러", "계약금액", "전망·추정"),
])
def test_local_context_decides_field_and_kind(text, span, field, kind):
    c = _by_span(extract_claims("", text))[span]
    assert (c.field, c.kind) == (field, kind)


@pytest.mark.parametrize("text, span, field, kind", [
    ("효성중공업 CI 효성중공업이 노르웨이 송전청과 3035억원 규모의 초고압 변압기 공급계약을 맺었다는 소식에 주가가 올랐다.",
     "3035억원", "계약금액", "사실"),
    ("삼성重, 역대 최대 수주 컨테이너선 4조원 잭팟", "4조원", "계약금액", "사실"),
    ("삼성중공업이 4조원 규모의 메탄올 추진 컨테이너선 16척을 수주했다.", "4조원", "계약금액", "사실"),
    ("이번 계약은 각각 유럽 제약사와 2420억원, 아시아 제약사와 1985억원 규모다.", "2420억원", "계약금액", "사실"),
    ("HD한국조선해양, 암모니아 운반선 6000억 수주 올해 수주목표 달성", "6000억", "계약금액", "사실"),
    ("삼성바이오로직스 유럽 아시아서 4400억 수주 연간 누적 3조 돌파", "3조 돌파", "계약금액", "누적·합계"),
])
def test_more_local_context_cases(text, span, field, kind):
    c = _by_span(extract_claims("", text))[span]
    assert (c.field, c.kind) == (field, kind)


@pytest.mark.parametrize("text, end", [
    ("이 선박은 옥포조선소에서 건조돼 오는 2027년 상반기 선주 측에 인도될 예정이다.", (2027, None, None, "상반기")),
    ("2031년 해군에 인도 예정", (2031, None, None, None)),
    ("모든 공정을 일괄 수행하는 방식으로 진행해 오는 2026년 8월 준공할 예정이다.", (2026, 8, None, None)),
    ("지난해 매출액의 39%에 달하는 규모로 오는 2025년 말까지 순차적으로 납품한다.", (2025, None, None, "말")),
])
def test_delivery_or_completion_date_is_an_end_date_claim(text, end):
    [p] = [c for c in extract_claims("", text) if c.field == "계약기간"]
    assert p.period.end == end and p.kind == "사실"


def test_won_conversion_after_a_comma_is_the_twin_of_a_foreign_amount():
    assert {c.span for c in extract_claims("", "삼성E&A 수주 규모(60억달러, 약 8조원)가 가장 크다.")} == {"8조원"}


def test_digest_name_matches_listed_name_or_known_former_name():
    line = "◇LIG넥스원=1222억원 규모 판매 계약."
    assert extract_claims("", line, company=("LIG디펜스앤에어로스페이스", "LIG넥스원"))[0].field == "계약금액"
    line = "◇삼성엔지니어링=삼성바이오로직스에서 1조2320억원 규모 공장 수주."
    assert extract_claims("", line, company="삼성E&A")[0].field == "계약금액"


def test_digest_line_of_another_company_is_out_of_scope():
    line = "◇현대건설=1조2263억원 규모 GTX-C 민간투자시설사업 수주."
    assert extract_claims("", line, company="현대건설")[0].field == "계약금액"
    other = extract_claims("", line, company="삼성바이오로직스")[0]
    assert (other.field, other.reason) == ("범위 밖", "out_of_scope:other_company")


def test_period_needs_contract_words_in_its_own_clause():
    text = "입주 시 취득세 75% 감면 및 5년간 재산세 75% 감면 혜택 등 세금 인센티브도 제공된다."
    assert all(c.field != "계약기간" for c in extract_claims("", text))
    assert any(c.field == "계약기간" for c in extract_claims("", "향후 5년간 부품을 공급하는 계약이다."))


# ---------- 공시와 비교 ----------

from xcheck.gold import Filing, label_claim  # noqa: E402


def F(rcept_no, rcept_dt, status="체결", amount=None, **kw):
    return Filing(rcept_no=rcept_no, rcept_dt=rcept_dt, status=status, amount=amount, **kw)


def one(title_or_text, span=None, field=None):
    """문장 하나 → 그 문장의 (span 이 맞는) 주장 하나."""
    cs = extract_claims("", title_or_text)
    cs = [c for c in cs if (span is None or c.span == span) and (field is None or c.field == field)]
    assert len(cs) == 1, [c.span for c in cs]
    return cs[0]


def test_example1_rounding_match():
    g = label_claim(one("KAI, 말레이에 경공격기 1조2천억 수출"),
                    [F("20230224800251", "20230224", amount=1_195_242_120_000)], "2023-02-24")
    assert g.label == "일치" and [e["rcept_no"] for e in g.evidence] == ["20230224800251"]


def test_example2_same_day_signings_are_summed():
    fs = [F("20230329801108", "20230329", amount=2_338_117_950_000),
          F("20230329801112", "20230329", amount=532_040_000_000)]
    g = label_claim(one("두산에너빌리티, 2.9조 규모 신한울 3 4호기 주기기 공급"), fs, "2023-03-29")
    assert g.label == "일치" and g.reason == "match_same_day_sum"
    assert {e["rcept_no"] for e in g.evidence} == {"20230329801108", "20230329801112"}


def test_filings_of_different_days_are_not_summed():
    fs = [F("1", "20230301", amount=1000 * 억), F("2", "20230305", amount=2000 * 억)]
    g = label_claim(one("E사가 3000억원 규모 공급계약을 맺었다."), fs, "2023-03-05")
    assert g.label == "불일치"


HYUNDAI_ROTEM = [F("20230629800753", "20230629", amount=None, withheld=True),
                 F("20230630800366", "20230630", status="정정", amount=1_216_444_225_023,
                   orig_rcept_no="20230629800753")]


def test_example3_withheld_amount_revealed_by_correction():
    c = one("현대로템, 호주 전동차사업 수주 계약규모 1조2천억")
    g = label_claim(c, HYUNDAI_ROTEM, "2023-06-30")
    assert g.label == "정정 후 일치"
    assert {e["rcept_no"] for e in g.evidence} == {"20230629800753", "20230630800366"}
    before = label_claim(c, HYUNDAI_ROTEM, "2023-06-29")
    assert before.label == "판단불가" and before.reason == "withheld"
    assert before.corrected_after and before.later_corrections == ["20230630800366"]


SAMBA_BMS = [F("20230918800025", "20230918", amount=321_261_410_160),
             F("20230925800301", "20230925", status="정정", amount=359_295_822_560,
               orig_rcept_no="20230918800025", amount_before=321_261_410_160)]


def test_example4_increase_correction_and_as_of_rule():
    g = label_claim(one("계약금액은 3593억원으로 확정됐다."), SAMBA_BMS, "2023-09-25")
    assert g.label == "정정 후 일치" and "20230925800301" in {e["rcept_no"] for e in g.evidence}
    early = label_claim(one("삼바가 약 3213억원 규모 위탁생산 계약을 맺었다."), SAMBA_BMS, "2023-09-18")
    assert early.label == "일치" and early.corrected_after is True


SAMSUNG_ENG = [F("20230109800082", "20230109", status="정정", amount=1_602_984_616_747,
                 start_date="2022-12-19", end_date="2026-08-19")]


def test_example5_correction_only_event_amount_and_period():
    cs = {c.span: c for c in extract_claims(
        "삼성엔지니어링, 카타르서 1.6조 에틸렌 사업 수주",
        "전체 계약금액 3조1000억원 가운데 삼성엔지니어링 계약 규모는 약 1조6000억원이고, 계약기간은 44개월이다.")}
    labels = {s: label_claim(c, SAMSUNG_ENG, "2023-01-09") for s, c in cs.items()}
    assert {s: g.label for s, g in labels.items()} == {
        "1.6조": "정정 후 일치", "1조6000억원": "정정 후 일치", "44개월": "정정 후 일치", "3조1000억원": "판단불가"}
    assert labels["3조1000억원"].reason.startswith("kind")


def test_example6_mismatch_and_match_in_one_article():
    fs = [F("20240708800058", "20240708", amount=303_510_750_840)]
    title = label_claim(one("효성重, 노르웨이 국영 송전청과 3300억 초고압변압기 공급계약"), fs, "2024-07-08")
    body = label_claim(one("이번 계약은 3,040억원 규모의 물량이다."), fs, "2024-07-08")
    assert (title.label, body.label) == ("불일치", "일치")


def test_example7_ratio_and_end_date():
    fs = [F("20240318800128", "20240318", amount=489_600_000_000, sales_ratio=5.41,
            start_date="2024-03-15", end_date="2027-12-31")]
    for text, span_field in (("암모니아 운반선 3척 4896억원에 수주", "계약금액"),
                             ("계약금액은 최근 매출액 대비 5.41% 규모다.", "매출액 대비 비율"),
                             ("이 선박들은 2027년 12월까지 선주사에 인도될 예정이다.", "계약기간")):
        assert label_claim(one(text, field=span_field), fs, "2024-03-18").label == "일치", text


def test_example8_no_corresponding_filing_is_unknown():
    fs = [F("20231207800142", "20231207", amount=165_800_000_000)]
    g = label_claim(one("K-방산, 3조원 '잭팟' 레드백 129대 호주 수출"), fs, "2023-12-08")
    assert g.label == "판단불가" and g.reason == "far_from_filings"


def test_example9_later_correction_is_invisible():
    fs = [F("20230626800002", "20230626", amount=6_554_463_847_260),
          F("20231201800001", "20231201", status="정정", amount=7_000_000_000_000, orig_rcept_no="20230626800002")]
    g = label_claim(one("6.5조 수주 '잭팟' 현대건설 사우디서 일냈다"), fs, "2023-06-26")
    assert g.label == "일치" and g.corrected_after and g.later_corrections == ["20231201800001"]


def test_no_filing_visible_by_the_as_of_date():
    g = label_claim(one("F사가 3000억원 규모 공급계약을 맺었다."), [F("1", "20230305", amount=3000 * 억)], "2023-03-04")
    assert g.label == "판단불가" and g.reason == "no_filing"


def test_lower_bound_compares_only_the_minimum():
    c = one("G사가 1조원 이상 규모 공급계약을 맺었다.")
    assert label_claim(c, [F("1", "20230305", amount=1_2000 * 억)], "2023-03-05").label == "일치"
    assert label_claim(c, [F("1", "20230305", amount=8000 * 억)], "2023-03-05").label == "불일치"


def test_same_day_original_plus_correction_increment():
    fs = [F("1", "20240102", amount=2000 * 억),
          F("2", "20240102", status="정정", amount=1500 * 억, orig_rcept_no="0", amount_before=1000 * 억)]
    g = label_claim(one("H사가 2500억원 규모 공급계약을 맺었다."), fs, "2024-01-02")
    assert g.label == "정정 후 일치" and g.reason == "match_corrected_same_day_sum"


def test_ratio_with_fewer_digits_and_years_period():
    fs = [F("1", "20230329", amount=1000 * 억, sales_ratio=21.41, start_date="2023-03-29", end_date="2030-03-28")]
    assert label_claim(one("이는 지난해 매출의 21%에 해당한다."), fs, "2023-03-29").label == "일치"
    assert label_claim(one("향후 7년간 공급하는 계약이다."), fs, "2023-03-29").label == "일치"
    assert label_claim(one("향후 9년간 공급하는 계약이다."), fs, "2023-03-29").label == "불일치"


def test_foreign_amount_compares_with_filing_foreign_amount_or_is_unknown():
    c = one("I사가 2억4199만달러 규모 위탁생산 계약을 맺었다.")
    fs = [F("1", "20230918", amount=321_261_410_160, fx=(("USD", 241_986_600.0),))]
    assert label_claim(c, fs, "2023-09-18").label == "일치"
    g = label_claim(c, [F("1", "20230918", amount=321_261_410_160)], "2023-09-18")
    assert g.label == "판단불가" and g.reason == "foreign_no_filing_value"


def test_period_with_month_precision_and_far_dates():
    fs = [F("1", "20230329", amount=1000 * 억, start_date="2023-03-29", end_date="2027-12-31")]
    assert label_claim(one("2027년 말까지 공급하는 계약이다."), fs, "2023-03-29").label == "일치"
    assert label_claim(one("2026년 12월까지 공급하는 계약이다."), fs, "2023-03-29").label == "불일치"
    assert label_claim(one("2035년까지 공급하는 계약이다."), fs, "2023-03-29").reason == "far_from_filings"


def test_withheld_filing_without_disclosure_keeps_mismatches_unknown():
    fs = [F("1", "20230301", amount=2000 * 억), F("2", "20230305", withheld=True)]
    g = label_claim(one("J사가 2500억원 규모 공급계약을 맺었다."), fs, "2023-03-05")
    assert g.label == "판단불가" and g.reason == "withheld"


def test_mismatch_about_a_past_or_other_contract_is_unknown():
    fs = [F("1", "20230705", amount=268_000_000_000, fx=(("USD", 202_261_032.0),))]
    c = one("삼성바이오로직스는 지난 3월 처음으로 화이자와 1억8300만달러 규모의 CMO 계약을 체결했다.")
    g = label_claim(c, fs, "2023-07-05")
    assert g.label == "판단불가" and g.reason == "other_contract_hint"


def test_correction_increment_alone_matches_after_correction():
    fs = [F("1", "20230704", amount=9227 * 억),
          F("2", "20230704", status="정정", amount=495_278_073_440, orig_rcept_no="0", amount_before=240_993_039_040)]
    g = label_claim(one("9200억 규모 계약에 기존 계약 2500억 추가", span="2500억"), fs, "2023-07-04")
    assert g.label == "정정 후 일치" and g.reason == "match_corrected_increment"


def test_out_of_scope_expression_is_unknown_with_its_reason():
    g = label_claim(one("회사의 지난해 매출 2조5622억원의 절반이다."), [F("1", "20230305", amount=3000 * 억)],
                    "2023-03-05")
    assert g.label == "판단불가" and g.reason == "out_of_scope:매출"


# ---------- 분할 파일과 judge 일치도 ----------

import json  # noqa: E402

from test_label import HEADLINE, frozen, samsung_db  # noqa: E402,F401
from xcheck.gold import agreement, load_filings, write_split  # noqa: E402


def test_filings_loader_reads_correction_before_value_and_foreign_amounts(samsung_db):
    fs = load_filings(samsung_db, ["20230704800001", "20230704800004"])
    corr = fs["20230704800001"]
    assert corr.status == "정정" and corr.amount == 495_278_073_440
    assert corr.amount_before == pytest.approx(240_993_039_040)
    assert ("USD", 182_681_200.0) in corr.fx
    assert fs["20230704800004"].status == "체결" and fs["20230704800004"].amount == 922_746_708_000


def test_write_split_labels_the_samsung_article(tmp_path, frozen):
    from xcheck.dataset import load_split
    evs = load_split(frozen["split"], dart_db=frozen["dart_db"], news_db=frozen["news_db"],
                     manifest_path=frozen["manifest_path"])
    summary = write_split(frozen["split"], evs, frozen["dart_db"], tmp_path)
    rows = [json.loads(l) for l in (tmp_path / f"{frozen['split']}.jsonl").read_text().splitlines()]
    by = {r["span"]: r for r in rows}
    amt = by["1조2000억원"]
    assert (amt["source"], amt["start"]) == ("title", HEADLINE.index("1조2000억원"))
    # 원공시 9,227억 + 같은 날 정정 증액 2,543억 = 1조1770억 → 1조2000억(1조1500억~1조3000억) 안
    assert amt["label"] == "정정 후 일치" and amt["reason"] == "match_corrected_same_day_sum"
    assert {e["rcept_no"] for e in amt["evidence"]} == {"20230704800001", "20230704800004"}
    assert by["3조원 돌파"]["label"] == "판단불가" and by["3조원 돌파"]["kind"] == "누적·합계"
    assert by["2029년 12월까지"]["field"] == "계약기간"
    assert summary["claims"] == 3 and sum(summary["labels"].values()) == 3
    assert summary["unknown_rate"] == pytest.approx(len([r for r in rows if r["label"] == "판단불가"]) / 3, abs=1e-3)


def _judge(url, title, text, *verdicts):
    return {"url": url, "article": {"title": title, "text": text},
            "verdicts": [{"claim": {"field": f, "span": s, "kind": "사실"}, "label": l, "reason": ""}
                         for f, s, l in verdicts]}


def _gold(url, cid, source, start, span, field, label, reason="x"):
    return {"url": url, "claim_id": cid, "source": source, "start": start, "end": start + len(span),
            "span": span, "field": field, "label": label, "reason": reason, "detail": ""}


def test_agreement_pairs_claims_by_span_overlap_and_records_disagreement_types():
    title, text = "K사, 1조2천억 수주", "계약 규모는 약 1조2천억원이다.\n기간은 2029년 12월까지다.\n주가는 5% 올랐다."
    judge = [_judge("u", title, text,
                    ("계약금액", "1조2천억", "일치"),  # 제목 정답과 겹침
                    ("계약기간", "2029년 12월", "일치"),  # 정답 "2029년 12월까지" 와 겹침, 라벨 다름
                    ("계약금액", "1조2천억원", "일치"),  # 본문 표현
                    ("계약상대방", "K사", "일치"),  # 숫자 아님 → 제외
                    ("매출액 대비 비율", "5%", "판단불가"))]  # 정답은 범위 밖
    gold = [_gold("u", "g1", "title", 3, "1조2천억", "계약금액", "일치"),
            _gold("u", "g2", "text", text.index("2029"), "2029년 12월까지", "계약기간", "불일치", "out_of_range"),
            _gold("u", "g3", "text", text.index("5%"), "5%", "범위 밖", "판단불가", "out_of_scope:percent"),
            _gold("u", "g4", "text", text.index("1조2천억원"), "1조2천억원", "계약금액", "일치")]
    a = agreement(gold, judge)
    assert a["confusion"]["일치"]["일치"] == 2
    assert a["confusion"]["불일치"]["일치"] == 1
    assert a["types"] == {"agree": 2, "label_differs": 1, "gold_out_of_scope": 1}
    assert a["disagreements"]["불일치(out_of_range) / judge 일치"] == 1
    assert a["matched_pairs"] == 4 and a["label_agreement"] == pytest.approx(3 / 4)


def test_gold_package_never_imports_the_engine_or_judge():
    import re
    from pathlib import Path
    import xcheck.gold as gold
    bad = re.compile(r"^\s*(?:from|import)\s+xcheck\.(?:verify|llm|llm_batch|label\.judge)\b", re.M)
    for py in Path(gold.__file__).parent.glob("*.py"):
        assert not bad.search(py.read_text(encoding="utf-8")), py


def test_cli_agree_refuses_the_test_split():
    from xcheck.cli import build_parser
    with pytest.raises(SystemExit):
        build_parser().parse_args(["gold", "agree", "--split", "test"])
    args = build_parser().parse_args(["gold", "build", "--split", "test"])
    assert args.func.__name__ == "run_build"


def test_agreement_counts_unpaired_claims_on_each_side():
    judge = [_judge("u", "", "L사가 3000억원 계약을 맺었다.", ("계약금액", "3000억원", "일치"))]
    gold = [_gold("u", "g1", "text", 0, "L사", "계약금액", "불일치"),
            _gold("other", "g2", "text", 0, "x", "계약금액", "일치")]  # judge 가 안 본 기사 → 세지 않음
    a = agreement(gold, judge)
    assert a["types"] == {"judge_only": 1, "gold_only": 1}
    assert a["confusion"]["(없음)"]["일치"] == 1 and a["confusion"]["불일치"]["(없음)"] == 1

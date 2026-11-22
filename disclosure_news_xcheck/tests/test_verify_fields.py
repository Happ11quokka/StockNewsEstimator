"""경계 1 (티켓 04): 금액 외 필드, 대응 공시 없음·전망, 사후 정정 플래그. verify 입력과 출력만 본다.

기사는 매일경제 실제 기사(제목 + 기업 등장 문장, 300자에서 잘린 끝 문장은 뺌)이고,
표기 규칙을 따로 보는 몇 건만 짧게 만든 기사다.
"""
from __future__ import annotations

import pytest

from test_verify import SAMSUNG_BIO
from xcheck.llm import LLM
from xcheck.verify import Article, verify

PFIZER_NEW = "20230704800004"  # 화이자 신규 9,227억, 매출 대비 30.74%, 2023-06-30 ~ 2029-12-31
PFIZER_CORRECTION = "20230704800001"  # 같은 날 3월 화이자 계약 정정 +2,543억
BMS_SIGNED = "20230918800025"  # SWORDS LABORATORIES(BMS 아일랜드 법인) 3,213억, 2023-09-17 ~ 2030-12-31
BMS_LATER_CORRECTION = "20230925800301"  # 기사 1주 뒤 3,593억으로 정정

# mk.co.kr/article/10832338 (2023-09-18 17:41)
BMS = Article(
    id="mk-10832338",
    stock_code="207940",
    title="삼바, BMS와 3213억 계약",
    text=(
        "면역 항암제 7년간 위탁 생산 올해 수주액 3조원 돌파 유력 삼성바이오로직스가 첫 고객사였던 글로벌 제약사 "
        "'브리스톨마이어스스퀴브(BMS)'와 새로운 파트너십을 맺었다. "
        "삼성바이오로직스는 BMS와 총 2억4200만달러(약 3213억원) 규모 면역항암제 의약품을 향후 7년간 "
        "위탁생산(CMO)하는 계약을 맺었다고 18일 밝혔다. "
        "BMS 측은 세계 최대 생산능력을 갖춘 삼성바이오로직스에 대해 생산 속도와 납기 준수 등에서 "
        "큰 신뢰를 보인 것으로 알려졌다."
    ),
)


def claim_verdict(verdicts, field, span_part):
    hits = [v for v in verdicts if v.claim.field == field and span_part in v.claim.span]
    assert hits, [(v.claim.field, v.claim.span) for v in verdicts]
    return hits[0]


def test_correction_filed_after_the_article_keeps_the_verdict_and_raises_the_flag(dart_db_2023h2):
    v = claim_verdict(verify(BMS, "2023-09-18"), "계약금액", "3213억")

    assert v.label == "일치"
    assert [e.rcept_no for e in v.evidence] == [BMS_SIGNED]
    assert v.corrected_after is True
    assert v.later_corrections == [BMS_LATER_CORRECTION]


def test_forecast_in_the_article_is_not_judged(dart_db_2023h2):
    v = claim_verdict(verify(BMS, "2023-09-18"), "계약금액", "3조원")  # "올해 수주액 3조원 돌파 유력"

    assert v.label == "판단불가"
    assert v.evidence == []
    assert "전망" in v.reason


# mk.co.kr/article/10776362 (2023-07-04 17:36). 종목코드 없이 넣는다(제목은 약칭 '삼바').
RECORD_HIGH = Article(
    id="mk-10776362",
    title="삼바, 1조2천억원 수주 K제약 바이오 사상최대",
    text=(
        "화이자 바이오의약품 CMO 기술이전 시간, 평균의 절반 생산성공률도 98%로 높아 바이오 위탁생산 1위 굳히기 "
        "삼성바이오로직스가 글로벌 1위 제약사 화이자에서 1조2000억원에 달하는 바이오의약품 위탁생산(CMO) 물량을 "
        "수주했다. 삼성바이오로직스는 4일 화이자와 1조1770억원 규모 바이오의약품 CMO 본계약을 체결했다고 밝혔다. "
        "글로벌 1위 제약사 화이자가 올해 상반기에만 1조4200억원에 달하는 물량을 삼성바이오로직스에 맡긴 데에는 "
        "압도적인 생산능력, 빠른 속도, 우수한 품질 관리 등이 영향을 미쳤다는 분석이 나온다"
    ),
)


def test_half_year_total_across_contracts_is_not_judged_rather_than_called_a_mismatch(dart_db):
    # 1조4200억 ≈ 3월 계약 정정 후 4,953억 + 7월 신규 9,227억: 서로 다른 계약의 누적이라 같은 날 합산 규칙 밖
    v = claim_verdict(verify(RECORD_HIGH, "2023-07-04"), "계약금액", "1조4200억")

    assert v.label == "판단불가"
    assert v.evidence == []
    assert "누적" in v.reason


def test_company_written_by_short_name_without_stock_code_is_found(dart_db):
    # 1조1770억(표기 정밀도 10억) ∋ 9,227억 + 같은 날 정정 증가분 2,543억 = 1조1,770억
    v = claim_verdict(verify(RECORD_HIGH, "2023-07-04"), "계약금액", "1조1770억")

    assert v.label == "정정 후 일치"
    assert sorted(e.rcept_no for e in v.evidence) == sorted([PFIZER_NEW, PFIZER_CORRECTION])


# mk.co.kr/article/10776448 (2023-07-05 07:01, 매경이 전하는 세상의 지식)
DIGEST = Article(
    id="mk-10776448",
    stock_code="207940",
    title="매경이 전하는 세상의 지식 (매-세-지, 7월 5일)",
    text=(
        "삼성바이오로직스가 글로벌 제약사인 화이자로부터 1조2000억원(작년 매출의 40%)에 달하는 바이오의약품 "
        "위탁생산(CMO) 물량을 수주했음. 이번 계약에 따라 삼성바이오로직스는 화이자의 염증·종양·면역치료제 등을 "
        "오는 2029년까지 생산하게 됨."
    ),
)


def test_sales_ratio_written_to_whole_percent_mismatches_outside_half_a_point(dart_db):
    # 비율은 쓴 자릿수에서 반올림: '40%' → 39.5 ~ 40.5 (금액처럼 끝자리 0을 거친 표기로 보지 않음).
    # 공시 30.74%, 같은 날 합산 (9,227억 + 2,543억) / 최근 매출 3조13억 = 39.22% → 모두 범위 밖
    v = claim_verdict(verify(DIGEST, "2023-07-05"), "매출액 대비 비율", "40%")

    assert v.label == "불일치"
    assert sorted(e.rcept_no for e in v.evidence) == sorted([PFIZER_NEW, PFIZER_CORRECTION])
    assert "39.22%" in v.reason


def test_contract_end_written_as_a_year_matches_any_day_of_that_year(dart_db):
    v = claim_verdict(verify(DIGEST, "2023-07-05"), "계약기간", "2029년까지")  # 공시 종료일 2029-12-31

    assert v.label == "일치"
    assert PFIZER_NEW in [e.rcept_no for e in v.evidence]


def test_contract_length_in_years_is_compared_by_date_arithmetic(dart_db_2023h2):
    # 2023-09-17 ~ 2030-12-31 = 7년 3개월 → '7년간'(년 단위, ±6개월) 범위 안
    v = claim_verdict(verify(BMS, "2023-09-18"), "계약기간", "7년간")

    assert v.label == "일치"
    assert [e.rcept_no for e in v.evidence] == [BMS_SIGNED]


def headline(title: str) -> Article:
    """표기 규칙만 보려고 만든 제목 한 줄짜리 기사(2023-07-04 화이자 계약)."""
    return Article(stock_code="207940", title=title)


# 화이자 7/4 공시: 신규 9,227억 + 같은 날 정정 증가분 2,543억 = 1조1,770억(1.18조)
@pytest.mark.parametrize("title, span, label", [
    ("삼성바이오로직스, 화이자와 약 1조2천억원 규모 CMO 계약", "1조2천억", "정정 후 일치"),  # 1조1500억 이상 1조3000억 미만
    ("삼성바이오로직스, 화이자와 1조5천억원 규모 CMO 계약", "1조5천억", "불일치"),
    # 끝자리를 버린 표기(가이드 v2): 반올림 또는 절사 범위 → 1조500억 이상 1조2000억 미만이라 1조1,770억은 같다
    ("삼성바이오로직스, 화이자와 1조1천억원 규모 CMO 계약", "1조1천억", "정정 후 일치"),
    # '대'·'이상'·'넘는'이 붙으면 버림 표기: 1조1천억원대 = 1조1천억 이상 1조2천억 미만
    ("삼성바이오로직스, 화이자와 1조1천억원대 CMO 계약", "1조1천억원대", "정정 후 일치"),
])
def test_amount_is_equal_within_the_precision_it_is_written_in(dart_db, title, span, label):
    assert claim_verdict(verify(headline(title), "2023-07-04"), "계약금액", span).label == label


def test_sales_ratio_written_to_one_decimal_matches_the_filing(dart_db):
    article = headline("삼성바이오로직스, 화이자와 9227억 CMO 계약…최근 매출액 대비 30.7% 규모")
    v = claim_verdict(verify(article, "2023-07-04"), "매출액 대비 비율", "30.7%")

    assert v.label == "일치"
    assert [(e.rcept_no, e.value) for e in v.evidence] == [(PFIZER_NEW, 30.74)]


def test_contract_end_in_a_different_year_mismatches(dart_db):
    article = headline("삼성바이오로직스, 화이자와 2027년까지 의약품 위탁생산 계약")
    v = claim_verdict(verify(article, "2023-07-04"), "계약기간", "2027년까지")

    assert v.label == "불일치"
    assert v.evidence[0].rcept_no == PFIZER_NEW


def test_counterparty_written_in_korean_matches_the_english_name_in_the_filing(dart_db):
    v = claim_verdict(verify(SAMSUNG_BIO, "2023-07-04"), "계약상대방", "화이자")

    assert v.label == "일치"
    assert PFIZER_NEW in [e.rcept_no for e in v.evidence]
    assert {e.value for e in v.evidence} == {"Pfizer Ireland Pharmaceuticals"}


def test_contract_content_is_judged_against_the_contract_name_in_the_filing(dart_db):
    v = claim_verdict(verify(SAMSUNG_BIO, "2023-07-04"), "계약 내용", "위탁생산")

    assert v.label == "일치"
    assert {e.value for e in v.evidence} == {"의약품 위탁생산계약"}


# mk.co.kr/article/10755529 (2023-06-08 17:03). 이날 화이자 건은 투자판단 공시(의향서)뿐이고 공급계약 공시가 없다.
# 3일 안 공급계약 공시는 2023-06-05 Roche 계약 정정(2,344억) 하나.
NO_FILING = Article(
    id="mk-10755529",
    stock_code="207940",
    title="삼바, 美 화이자 치료제 5천억 수주 '잭팟'",
    text=(
        "역대최대 위탁생산 계약 체결 화이자와 장기 파트너십 구축 4공장서 종양·염증약 등 제조 상반기 누적수주 "
        "1조3000억 '글로벌 초격차' 가시적 성과 사진 확대 삼성바이오로직스가 미국 화이자로부터 수주 대박을 터뜨렸다. "
        "삼성바이오로직스의 올해 누적 수주 금액은 이미 10억달러(약 1조3000억원)를 넘어셨다. "
        "삼성바이오로직스는 8일 화이자와 다품종 의약품 장기 위탁생산(CMO)을 위한 전략적 파트너십을 맺었다고 밝혔다."
    ),
)


def test_order_report_without_a_supply_contract_filing_is_not_judged_even_if_another_contract_was_filed(dart_db):
    verdicts = verify(NO_FILING, "2023-06-08")

    amount = claim_verdict(verdicts, "계약금액", "5천억")
    assert amount.label == "판단불가"  # Roche 정정 2,344억과 맞대어 불일치로 내지 않는다
    assert amount.evidence == []
    assert claim_verdict(verdicts, "계약상대방", "화이자").label == "판단불가"
    assert {v.label for v in verdicts} == {"판단불가"}


class QuotesWhatIsNotInTheFiling(LLM):
    """녹화된 서술 판정을 그대로 쓰되, 근거 span 을 공시에 없는 말로 바꾼 가짜 어댑터."""

    def json(self, **kw):
        out = super().json(**kw)
        if kw["purpose"] == "judge_narrative":
            out = {"judgments": [{**j, "disclosure_span": "화이자 본사"} for j in out["judgments"]]}
        return out


def test_narrative_verdict_without_a_span_from_the_filing_cannot_judge(dart_db):
    llm = QuotesWhatIsNotInTheFiling(**vars(LLM.from_env()))
    verdicts = verify(SAMSUNG_BIO, "2023-07-04", llm=llm)

    for field in ("계약상대방", "계약 내용"):
        v = next(v for v in verdicts if v.claim.field == field)
        assert v.label == "판단불가"
        assert v.evidence == []
        assert "근거 span" in v.reason


# ---------- 라벨 가이드 v2: 익명 상대방, 공시에 없는 세부 사양 ----------
# 2023-08-31 정정 공시 하나: 계약상대 "글로벌 제약사의 스위스 소재 자회사", 계약명 "의약품 위탁생산계약"(익명 공시).
SWISS_ANONYMOUS = "20230831800001"


class GivenClaims(LLM):
    """주장 추출은 정해 둔 주장을 돌려주고, 서술 판정만 녹화된 실제 LLM 응답을 쓴다(서술 판정 프롬프트만 보려고)."""

    def __init__(self, claims: list[tuple[str, str]], **kw):
        super().__init__(**kw)
        self.claims = claims

    def json(self, **kw):
        if kw["purpose"] == "extract_claims":
            return {"company": "삼성바이오로직스",
                    "claims": [{"field": f, "span": s, "kind": "사실"} for f, s in self.claims]}
        return super().json(**kw)


def narrative_verdict(text: str, field: str, span: str):
    llm = GivenClaims([(field, span)], **vars(LLM.from_env()))
    article = Article(id="v2-narrative", stock_code="207940", title="삼성바이오로직스 위탁생산 계약 금액 증액", text=text)
    return claim_verdict(verify(article, "2023-08-31", llm=llm), field, span)


@pytest.mark.parametrize("text, span, label", [
    # 기사도 같은 수준의 익명 표기이고 지역·업종이 맞으면 일치
    ("삼성바이오로직스가 스위스 소재 글로벌 제약사와 맺은 의약품 위탁생산 계약 금액을 늘렸다고 31일 공시했다.",
     "스위스 소재 글로벌 제약사", "일치"),
    # 지역(국가)이 명백히 다르면 불일치
    ("삼성바이오로직스가 미국 소재 글로벌 제약사와 맺은 의약품 위탁생산 계약 금액을 늘렸다고 31일 공시했다.",
     "미국 소재 글로벌 제약사", "불일치"),
    # 기사가 실명을 쓰면 익명 공시로 확인할 수 없어 판단불가(지역이 맞아도)
    ("삼성바이오로직스가 스위스 제약사 노바티스와 맺은 의약품 위탁생산 계약 금액을 늘렸다고 31일 공시했다.",
     "노바티스", "판단불가"),
])
def test_anonymous_counterparty_matches_same_level_description_and_cannot_confirm_a_real_name(
        dart_db_2023h2, text, span, label):
    v = narrative_verdict(text, "계약상대방", span)

    assert v.label == label
    if label != "판단불가":
        assert [e.rcept_no for e in v.evidence] == [SWISS_ANONYMOUS]


@pytest.mark.parametrize("span, label", [
    ("의약품 위탁생산", "일치"),  # 공시에 있는 대상(품목)만 비교
    ("항체-약물 접합체(ADC) 위탁생산", "판단불가"),  # 공시 계약명에 없는 세부 사양
])
def test_contract_detail_not_in_the_filing_cannot_be_judged_only_the_object_is_compared(dart_db_2023h2, span, label):
    text = f"삼성바이오로직스가 스위스 소재 글로벌 제약사와 맺은 {span} 계약 금액을 늘렸다고 31일 공시했다."

    assert narrative_verdict(text, "계약 내용", span).label == label

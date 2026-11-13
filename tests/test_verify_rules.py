"""경계 1 (티켓 11 튜닝): 결정론 판정 규칙. verify 입력과 출력만 본다.

LLM 은 정해 둔 추출·서술 판정을 돌려주는 가짜로 바꾼다(규칙만 보려고). 기사는 합성 문장이다.
"""
from __future__ import annotations

import sqlite3

import pytest

from xcheck.verify import Article, verify

PFIZER_NEW = "20230704800004"  # 화이자 신규 9,227억(922,746,708,000원)
PFIZER_CORRECTION = "20230704800001"  # 같은 날 3월 화이자 계약 정정 240,993,039,040 → 495,278,073,440원
BMS_LATER_CORRECTION = "20230925800301"  # BMS 정정 321,261,410,160 → 359,295,822,560원


class FakeLLM:
    """주장 추출과 서술 판정을 정해 둔 값으로 돌려주는 LLM 대역(네트워크 없음)."""

    def __init__(self, spans: list[tuple[str, str]], narrative: list[dict] | None = None):
        self.spans = spans
        self.narrative = narrative or []

    def json(self, *, purpose: str, **kw) -> dict:
        if purpose == "extract_claims":
            return {"company": "삼성바이오로직스",
                    "claims": [{"field": f, "span": s, "kind": "사실"} for f, s in self.spans]}
        if purpose == "judge_narrative":
            return {"judgments": self.narrative}
        raise AssertionError(purpose)


def article(text: str) -> Article:
    return Article(id="a-test", stock_code="207940", title="삼성바이오로직스 수주", text=text)


def run(text, spans, as_of, narrative=None):
    verdicts = verify(article(text), as_of, llm=FakeLLM(spans, narrative))
    return {v.claim.span: v for v in verdicts}


def test_amount_more_than_twice_off_every_filing_value_is_unknown_not_a_mismatch(dart_db):
    """기사 숫자가 모든 공시 값과 2배 넘게 다르면 다른 계약 금액일 가능성이 커서 판단불가."""
    text = "화이자와 1조5000억원 계약. 올해 다른 계약은 5조원, 기술이전은 100억원이다."
    v = run(text, [("계약금액", "1조5000억원"), ("계약금액", "5조원"), ("계약금액", "100억원")], "2023-07-04")

    assert v["1조5000억원"].label == "불일치"  # 가장 가까운 1조1,770억과 1.27배 → 여전히 불일치
    assert v["5조원"].label == "판단불가"
    assert v["100억원"].label == "판단불가"
    assert v["5조원"].evidence == []
    assert "2배" in v["5조원"].reason


def test_article_amount_equal_to_the_pre_correction_value_matches_the_original_amount(dart_db_2023h2):
    """정정 공시만 보이는 날, 기사가 정정 전 금액을 말하면 그 값은 원공시 값이라 일치(정정 공시가 근거)."""
    text = "BMS 계약 금액이 기존 3213억원에서 3593억원으로 늘었다."
    v = run(text, [("계약금액", "3213억원"), ("계약금액", "3593억원")], "2023-09-25")

    assert v["3213억원"].label == "일치"
    assert [e.rcept_no for e in v["3213억원"].evidence] == [BMS_LATER_CORRECTION]
    assert "정정 전" in v["3213억원"].reason
    assert v["3593억원"].label == "정정 후 일치"


@pytest.mark.parametrize("span,expected", [
    ("9227억여 원", "일치"),  # '여' = 그 값을 조금 넘는다(버림 표기)
    ("9230억원에 육박하는", "일치"),
    ("6억9000만달러(약 9227억원)", "일치"),  # 외화와 원화 환산이 같이 있으면 원화로 비교
])
def test_amount_wordings_with_trailing_modifiers_or_foreign_currency_are_parsed(dart_db, span, expected):
    v = run(f"화이자와 {span} 규모 계약.", [("계약금액", span)], "2023-07-04")

    assert v[span].label == expected


def reveal_counterparty_in_correction(db_path):
    """정정 공시에 계약상대방 정정 항목을 넣는다(원공시는 상대방을 밝히지 않았다는 설정)."""
    con = sqlite3.connect(db_path)
    con.execute("INSERT INTO correction_items VALUES(?,?,?,?,?,?,?)",
                (PFIZER_CORRECTION, 9, "2. 계약내역 - 계약상대방", "상대방 공개", "미국 소재 제약사",
                 "Pfizer Ireland Pharmaceuticals", "text"))
    con.commit()
    con.close()


@pytest.mark.parametrize("cited,expected", [
    ([PFIZER_CORRECTION], "정정 후 일치"),  # 정정으로 공개된 상대방
    ([PFIZER_NEW], "일치"),  # 원공시에 처음부터 있던 상대방
])
def test_counterparty_matched_only_through_a_correction_that_revealed_it_is_match_after_correction(
        dart_db, cited, expected):
    reveal_counterparty_in_correction(dart_db)
    narrative = [{"claim_id": "a-test#c1", "label": "일치", "rcept_nos": cited, "other_rcept_nos": [],
                  "disclosure_span": "Pfizer", "reason": "같은 회사"}]

    v = run("화이자와 계약.", [("계약상대방", "화이자")], "2023-07-04", narrative)

    assert v["화이자"].label == expected
    assert [e.rcept_no for e in v["화이자"].evidence] == cited


@pytest.mark.parametrize("spans", [
    [("계약금액", "9227억원"), ("계약상대방", "화이자")],  # 금액이 맞은 공시로 좁힌다
    [("계약상대방", "화이자")],  # 금액 주장이 없으면 체결 공시를 정정 공시보다 먼저
])
def test_narrative_evidence_cites_the_filing_the_article_is_about_not_every_filing_of_that_counterparty(
        dart_db, spans):
    """같은 상대방 공시가 여럿이면(화이자 신규 체결 + 3월 계약 정정) 기사가 말하는 공시만 근거로 남긴다."""
    narrative = [{"claim_id": f"a-test#c{len(spans)}", "label": "일치",
                  "rcept_nos": [PFIZER_CORRECTION, PFIZER_NEW], "other_rcept_nos": [],
                  "disclosure_span": "Pfizer", "reason": "같은 회사"}]

    v = run("화이자와 9227억원 계약.", spans, "2023-07-04", narrative)

    assert v["화이자"].label == "일치"
    assert [e.rcept_no for e in v["화이자"].evidence] == [PFIZER_NEW]


# 라벨 가이드 v2 §3: 기사 숫자의 마지막 유효 자리 기준 반올림 범위 또는 절사 범위면 같다(끝자리 0은 유효 자리 아님).
# 화이자 7/4: 신규 9,227.5억, 같은 날 정정 증가분 2,542.9억, 합계 1조1,770.3억.
@pytest.mark.parametrize("span,expected", [
    ("9220억원", "일치"),  # 끝자리 0 비유효 → 유효 자리 십억 → 9,215억 이상 9,230억 미만
    ("9230억원", "일치"),  # 반올림 쪽(9,225억~)
    ("9300억원", "불일치"),  # 9,250억 이상 9,400억 미만 밖
    ("1조1천억원", "정정 후 일치"),  # 절사 표기: 1조500억 이상 1조2000억 미만 → 합계 1조1,770억
    ("1.1조", "정정 후 일치"),
    ("9200억원대", "일치"),  # '대' = 9,200억 이상 9,300억 미만(반올림 아래쪽 반 단위는 안 붙는다)
    ("9300억원대", "불일치"),
    ("9220억여 원", "일치"),  # '여' = 그 값을 조금 넘는다 → 9,220억 이상 9,230억 미만
    ("9230억여 원", "불일치"),  # '여'에 반올림 아래쪽을 다시 더하지 않는다(9,230억 미만은 밖)
    ("9220억원에 육박하는", "불일치"),  # '육박' = 아래에서 다가감 → 절사(위쪽) 범위를 쓰지 않는다
])
def test_amount_matches_within_the_rounding_or_truncation_range_of_its_last_significant_digit(
        dart_db, span, expected):
    v = run(f"화이자와 {span} 규모 계약.", [("계약금액", span)], "2023-07-04")

    assert v[span].label == expected


def test_amount_reason_states_the_combined_range_from_the_guide(dart_db):
    v = run("화이자와 9220억원 계약.", [("계약금액", "9220억원")], "2023-07-04")

    assert "9,215억 이상 9,230억 미만" in v["9220억원"].reason


# ---------- 티켓 20: 기업 별칭 ----------

class RecordingLLM(FakeLLM):
    """FakeLLM + 받은 요청(user 메시지)을 목적별로 남긴다."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.users: dict[str, list[str]] = {}

    def json(self, *, purpose: str, **kw) -> dict:
        self.users.setdefault(purpose, []).append(kw.get("user", ""))
        return super().json(purpose=purpose, **kw)


def test_extractor_is_told_the_listed_name_when_the_company_was_renamed(dart_db):
    """DB 상호(LIG디펜스앤에어로스페이스)와 기사 표기(LIG넥스원, 상장명)가 다르면 추출기에 둘 다 알려
    공시 모음 기사의 '◇LIG넥스원=…' 문장도 주어 기업 문장으로 읽게 한다."""
    llm = RecordingLLM([])
    verify(Article(id="a-lig", stock_code="079550", title="[유가증권시장 공시] LIG넥스원 등",
                   text="◇LIG넥스원=665억원 레이더 공급계약."), "2023-06-14", llm=llm)

    [user] = llm.users["extract_claims"]
    subject = user.split("기사:")[0]
    assert "LIG디펜스앤에어로스페이스" in subject and "LIG넥스원" in subject


def test_extractor_subject_is_unchanged_when_the_listed_name_is_the_same(dart_db):
    llm = RecordingLLM([])
    verify(article("화이자와 계약."), "2023-07-04", llm=llm)

    [user] = llm.users["extract_claims"]
    assert user.startswith("주어 기업: 삼성바이오로직스\n\n")


# ---------- 티켓 20: 계약상대방 실명 ↔ 다른 실명 (가이드 v2.1 §3) ----------
# 2023-07-04: 화이자 신규 9,227억(PFIZER_NEW) + 같은 날 3월 화이자 계약 정정(PFIZER_CORRECTION). 둘 다 실명 상대방.

def other_company(claim_id: str, label: str = "불일치") -> list[dict]:
    """서술 판정기가 '기사 상대방과 같은 회사 공시는 없고, 기간 안 공시 둘은 분명히 다른 회사'라고 낸 판정."""
    return [{"claim_id": claim_id, "label": label, "rcept_nos": [],
             "other_rcept_nos": [PFIZER_NEW, PFIZER_CORRECTION], "disclosure_span": "", "reason": "다른 회사"}]


def test_real_name_counterparty_differs_from_the_one_filing_the_amount_points_to_is_a_mismatch(dart_db):
    """기사 금액(9227억)으로 대응 공시가 화이자 신규 하나로 정해지는데 기사 상대방이 다른 실명 회사 → 불일치,
    근거는 그 공시의 계약상대방. 금액 주장은 그 공시로 그대로 판정한다."""
    v = run("노바티스와 9227억원 규모 위탁생산 계약.", [("계약상대방", "노바티스"), ("계약금액", "9227억원")],
            "2023-07-04", other_company("a-test#c1"))

    assert v["노바티스"].label == "불일치"
    [ev] = v["노바티스"].evidence
    assert (ev.rcept_no, ev.field) == (PFIZER_NEW, "계약상대방")
    assert "Pfizer" in ev.value
    assert v["9227억원"].label == "일치"


@pytest.mark.parametrize("text,spans", [
    ("노바티스와 위탁생산 계약.", [("계약상대방", "노바티스")]),  # 금액이 없어 대응 공시를 못 정함
    ("노바티스와 1조1770억원 규모 계약.", [("계약상대방", "노바티스"), ("계약금액", "1조1770억원")]),  # 같은 날 두 계약 합계
    ("노바티스와 3조원 규모 계약.", [("계약상대방", "노바티스"), ("계약금액", "3조원")]),  # 어느 공시와도 안 맞음
])
def test_real_name_counterparty_cannot_be_judged_when_no_single_filing_is_pinned_down(dart_db, text, spans):
    v = run(text, spans, "2023-07-04", other_company("a-test#c1"))

    assert v["노바티스"].label == "판단불가"
    assert v["노바티스"].evidence == []


def test_counterparty_of_another_contract_in_the_article_is_not_a_mismatch_even_if_the_amount_pins_a_filing(dart_db):
    """기사가 그 상대방을 다른 계약(앞선 계약 등)의 상대방으로 쓰면(판정기 판단불가) 금액이 공시 하나를 가리켜도 판단불가."""
    v = run("앞서 노바티스와 계약한 데 이어 9227억원 규모 위탁생산 계약을 맺었다.",
            [("계약상대방", "노바티스"), ("계약금액", "9227억원")], "2023-07-04",
            other_company("a-test#c1", label="판단불가"))

    assert v["노바티스"].label == "판단불가"


def test_real_name_mismatch_from_the_narrative_judge_needs_a_pinned_filing_too(dart_db):
    """판정기가 다른 회사 공시를 인용해 바로 불일치를 내도, 기사 금액으로 그 공시가 정해지지 않으면 판단불가."""
    cited = [{"claim_id": "a-test#c1", "label": "불일치", "rcept_nos": [PFIZER_NEW],
              "other_rcept_nos": [PFIZER_NEW, PFIZER_CORRECTION], "disclosure_span": "Pfizer", "reason": "다른 회사"}]
    v = run("노바티스와 위탁생산 계약.", [("계약상대방", "노바티스")], "2023-07-04", cited)

    assert v["노바티스"].label == "판단불가"
    assert v["노바티스"].evidence == []


def test_counterparty_not_called_clearly_different_stays_unknown_even_when_the_amount_pins_a_filing(dart_db):
    """현지 법인명처럼 같은 회사인지 확신할 수 없는 공시(other 에 없음)는 불일치로 만들지 않는다."""
    unsure = [{"claim_id": "a-test#c1", "label": "판단불가", "rcept_nos": [], "other_rcept_nos": [],
               "disclosure_span": "", "reason": "확신 못 함"}]
    v = run("노바티스와 9227억원 규모 계약.", [("계약상대방", "노바티스"), ("계약금액", "9227억원")],
            "2023-07-04", unsure)

    assert v["노바티스"].label == "판단불가"

"""경계 1: verify(기사, 기준일) → 판정 목록. 입력과 출력만 본다."""
from __future__ import annotations

import pytest

from conftest import build_dart_db
from xcheck.verify import Article, verify

# 매일경제 2023-07-04 11:25 (mk.co.kr/article/10775880) 제목 + 기업 등장 문장
SAMSUNG_BIO = Article(
    id="mk-10775880",
    stock_code="207940",
    title="삼성바이오, 연간 최대 수주액 달성하나...화이자와 1조2000억원 규모 CMO 계약",
    text=(
        "9200억 규모 계약에 기존 계약 2500억 추가 사진 확대 (삼성바이오로직스 제공) "
        "바이오의약품 위탁생산개발(CDMO) 기업 삼성바이오로직스가 다국적 제약사 화이자와 "
        "1조2000억원 규모의 의약품 위탁생산(CMO) 계약을 체결했다. "
        "현재 삼성바이오로직스의 총 생산능력은 60.4만ℓ로 전 세계 1위에 해당한다."
    ),
)

ORIGINAL = "20230704800004"  # 단일판매ㆍ공급계약체결 9,227억
CORRECTION = "20230704800001"  # 같은 날 [기재정정] 계약금액 +2,543억


def headline_amount(verdicts):
    """기사 제목의 '1조2000억원' 계약금액 주장에 대한 판정."""
    hits = [v for v in verdicts if v.claim.field == "계약금액" and "1조2000억" in v.claim.span]
    assert hits, [v.claim for v in verdicts]
    return hits[0]


def test_same_day_correction_makes_headline_amount_match_after_correction(dart_db):
    v = headline_amount(verify(SAMSUNG_BIO, "2023-07-04"))

    assert v.label == "정정 후 일치"
    assert sorted(e.rcept_no for e in v.evidence) == sorted([ORIGINAL, CORRECTION])
    assert v.claim.value == 1_200_000_000_000
    assert v.claim.unit == "원"
    assert v.reason
    assert v.corrected_after is False


def test_without_the_correction_headline_amount_mismatches(tmp_path, monkeypatch):
    db = build_dart_db(tmp_path / "no_correction.sqlite", drop_rcept_nos=(CORRECTION,))
    monkeypatch.setenv("XCHECK_DART_DB", str(db))

    v = headline_amount(verify(SAMSUNG_BIO, "2023-07-04"))

    assert v.label == "불일치"
    assert [e.rcept_no for e in v.evidence] == [ORIGINAL]
    assert v.evidence[0].value == 922_746_708_000


def test_as_of_the_day_before_the_filings_uses_no_later_filing_and_cannot_judge(dart_db):
    verdicts = verify(SAMSUNG_BIO, "2023-07-03")

    assert [e for v in verdicts for e in v.evidence if e.rcept_dt > "2023-07-03"] == []
    assert headline_amount(verdicts).label == "판단불가"
    assert {v.label for v in verdicts if v.claim.field == "계약금액"} == {"판단불가"}

"""기업 찾기(xcheck.company_search): 종목코드."""
from __future__ import annotations

import pytest

from xcheck.company_search import CompanyFinder, Found
from xcheck.dart_api.corp_codes import CorpEntry

ENTRIES = [CorpEntry("00000001", "에이비씨", "0126Z0"), CorpEntry("00000002", "삼성중공업", "010140", "SAMSUNG HEAVY"),
           CorpEntry("00000003", "ABC123", "000003"), CorpEntry("00000004", "ABC123홀딩스", "000004")]


@pytest.mark.parametrize("query, corp_code", [
    ("0126Z0", "00000001"), ("0126z0", "00000001"), (" 0126Z0 ", "00000001"),
    ("010140", "00000002"), ("10140", "00000002"), ("에이비씨", "00000001"),
    ("ABC123", "00000003"),  # 종목코드처럼 생긴 이름은 전처럼 이름으로 찾는다
])
def test_stock_codes_with_letters_are_found_exactly(query, corp_code):
    hit = CompanyFinder(ENTRIES).find(query)
    assert isinstance(hit, Found) and hit.company.corp_code == corp_code


def test_unknown_code_with_letters_is_not_found():
    assert CompanyFinder(ENTRIES).find("9999Z9").kind == "not_found"

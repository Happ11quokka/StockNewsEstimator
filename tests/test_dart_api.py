"""OpenDART 실시간 공급계약 수집 (티켓 10). 녹화 응답으로만 돈다."""
from __future__ import annotations

import sqlite3

import httpx
import pytest

from conftest import DART_FIXTURES
from xcheck.dart_api import (DartApiError, DartClient, compare_with_reference, counts_by_month,
                             fetch_contracts, read_contracts)

SHI = "00126478"  # 삼성중공업


def by_rcept(filings):
    return {f.rcept_no: f for f in filings}


def test_fetch_extracts_contract_fields_from_signed_filing(dart_client, tmp_path):
    filings = fetch_contracts(dart_client, [SHI], "20260620", "20261113",
                              store_path=tmp_path / "live.sqlite")

    f = by_rcept(filings)["20260702800158"]
    assert f.corp_code == SHI
    assert f.rcept_dt == "20260702"
    assert f.contract_status == "체결"
    assert f.contract_name == "유조선 2척"
    assert f.counterparty == "오세아니아 지역 선주"
    assert f.amount_krw == 273_400_000_000
    assert f.recent_sales == 10_650_000_000_000
    assert f.sales_ratio == 2.6
    assert (f.start_date, f.end_date) == ("2026-07-01", "2029-06-30")
    assert f.signing_date == "2026-07-01"
    assert f.correction_items == []


def test_correction_filing_keeps_before_and_after_values(dart_client, tmp_path):
    filings = fetch_contracts(dart_client, [SHI], "20260620", "20261113",
                              store_path=tmp_path / "live.sqlite")

    f = by_rcept(filings)["20260728800579"]
    assert f.contract_status == "정정"
    assert f.amount_krw == 607_786_300_000  # 정정 후 본문 값
    assert f.counterparty == "삼성전자(주)"
    assert f.orig_submit_date == "20250924"
    assert f.correction_reason == "계약금액 변경"
    assert [(i.item, i.before_val, i.after_val, i.value_kind) for i in f.correction_items] == [
        ("2.계약내역-계약금액(원)", "499,950,000,000", "607,786,300,000", "numeric")]


def test_collects_only_supply_contracts_across_all_list_pages(dart_client, dart_replay, tmp_path):
    filings = fetch_contracts(dart_client, [SHI], "20260620", "20261113",
                              store_path=tmp_path / "live.sqlite")

    assert dart_replay.count("list.json") == 3  # 25건 / 10건씩
    assert [f.rcept_no for f in filings] == [
        "20260702800158", "20260708800164", "20260728800579", "20260803800398",
        "20260831800071", "20260831800178", "20260911800485", "20260914800075",
        "20260930800054", "20261002800245"]
    assert {m: dict(c) for m, c in counts_by_month(filings).items()} == {
        "2026-07": {"체결": 2, "정정": 1},
        "2026-08": {"체결": 2, "정정": 1},
        "2026-09": {"체결": 2, "정정": 1},
        "2026-10": {"체결": 1},
    }


def test_empty_period_returns_nothing(dart_client, dart_replay, tmp_path):
    filings = fetch_contracts(dart_client, [SHI], "20260620", "20260621",
                              store_path=tmp_path / "live.sqlite")

    assert filings == []
    assert dart_replay.count("document.xml") == 0


def test_rerun_reuses_saved_originals(dart_client, dart_replay, tmp_path):
    kw = dict(store_path=tmp_path / "live.sqlite", raw_dir=tmp_path / "raw")
    first = fetch_contracts(dart_client, [SHI], "20260620", "20261113", **kw)
    calls = dart_replay.count("document.xml")
    second = fetch_contracts(dart_client, [SHI], "20260620", "20261113", **kw)

    assert calls == 10
    assert dart_replay.count("document.xml") == 10  # 두 번째는 원문 호출 없음
    assert second == first
    assert read_contracts(tmp_path / "live.sqlite") == first  # 중복 저장 없음


def test_termination_filing(dart_client, tmp_path):
    filings = fetch_contracts(dart_client, [SHI], "20260316", "20260316",
                              store_path=tmp_path / "live.sqlite")

    f = by_rcept(filings)["20260316801038"]
    assert f.contract_status == "해지"
    assert f.counterparty == "오세아니아 지역 선주"


def test_api_error_status_is_raised(tmp_path):
    def limit_exceeded(request):
        return httpx.Response(200, json={"status": "020", "message": "요청 제한을 초과하였습니다."})

    client = DartClient("k", http=httpx.Client(transport=httpx.MockTransport(limit_exceeded),
                                               base_url="https://opendart.fss.or.kr/api/"),
                        delay=0)
    with pytest.raises(DartApiError) as e:
        fetch_contracts(client, [SHI], "20260620", "20261113", store_path=tmp_path / "x.sqlite")
    assert e.value.status == "020"


# ---------------------------------------------------------------- 기존 DB 와 대조
REF_DOCS = {  # (corp_code, 접수일) → 기존 DB 에 있는 2026-01~03 공시
    ("00126478", "20260102"): ["20260102800222"],                    # 체결
    ("01316245", "20260108"): ["20260108800480"],                    # 정정
    ("00126478", "20260316"): ["20260316801038", "20260316801067"],  # 해지, 정정
}


@pytest.fixture
def reference_db(tmp_path):
    """기존 DART DB 에서 대조 대상 4건만 떠 온 조각(tests/fixtures/dart/reference_db.sql)."""
    path = tmp_path / "reference.sqlite"
    con = sqlite3.connect(path)
    con.executescript((DART_FIXTURES / "reference_db.sql").read_text(encoding="utf-8"))
    con.close()
    return path


def refetch_reference_docs(client, store):
    for (corp, day), _ in REF_DOCS.items():
        fetch_contracts(client, [corp], day, day, store_path=store)
    return [rn for rns in REF_DOCS.values() for rn in rns]


def test_refetched_db_filings_match_existing_fields(dart_client, tmp_path, reference_db):
    store = tmp_path / "live.sqlite"
    rcept_nos = refetch_reference_docs(dart_client, store)

    assert compare_with_reference(store, reference_db, rcept_nos) == []
    hyosung = by_rcept(read_contracts(store))["20260108800480"]
    assert hyosung.amount_krw == 359_775_039_360
    assert [(i.before_val, i.after_val) for i in hyosung.correction_items][:3] == [
        ("310,731,797,530", "359,775,039,360"), ("7.23", "8.37"),
        ("2030-10-30", "2032-01-30")]


def test_comparison_reports_a_changed_field(dart_client, tmp_path, reference_db):
    store = tmp_path / "live.sqlite"
    rcept_nos = refetch_reference_docs(dart_client, store)
    con = sqlite3.connect(reference_db)
    con.execute("UPDATE exchange_fields SET value_num=1 WHERE rcept_no='20260102800222'"
                " AND label LIKE '계약금액%'")
    con.commit()
    con.close()

    diffs = compare_with_reference(store, reference_db, rcept_nos)

    assert [(d.rcept_no, d.field, d.live, d.reference) for d in diffs] == [
        ("20260102800222", "amount_krw", 721_100_000_000, 1)]

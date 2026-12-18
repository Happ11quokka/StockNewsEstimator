"""OpenDART 실시간 공급계약 수집 (티켓 10).

    client = DartClient(api_key)
    filings = fetch_contracts(client, corp_codes, "20260620", "20261113",
                              store_path=..., raw_dir=...)

받은 공시는 기존 DART DB 와 같은 표·뷰(contract_events, correction_items …)를 가진
별도 SQLite(store_path)에 쌓인다. 원본 DB 는 읽기만 한다.
"""
from .client import DartApiError, DartClient
from .contracts import (
    ContractFiling,
    CorrectionItem,
    Mismatch,
    compare_with_reference,
    counts_by_month,
    fetch_contracts,
    is_contract_filing,
    read_contracts,
)
from .sync import CompanyRef, SyncResult, fetch_company_filings, merge_new_filings, register_company

__all__ = [
    "ContractFiling", "CorrectionItem", "DartApiError", "DartClient", "Mismatch",
    "compare_with_reference", "counts_by_month", "fetch_contracts", "is_contract_filing",
    "read_contracts", "CompanyRef", "SyncResult", "fetch_company_filings", "merge_new_filings",
    "register_company",
]

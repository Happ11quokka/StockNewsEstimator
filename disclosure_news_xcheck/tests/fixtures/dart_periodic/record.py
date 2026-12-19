"""정기보고서 녹화 응답 만들기(재무제표, 정기공시 목록, 보고서 원문). 네트워크와 DART_API_KEY 필요.

    uv run python tests/fixtures/dart_periodic/record.py

삼성중공업의 실제 응답이다. 크기를 줄이려고 재무제표는 ACCOUNTS 의 행만, 원문은 KEEP 의 절만 남겼고 남긴 부분은 고치지 않았다.
응답에는 키가 없다(키는 요청 쪽에만 있다).
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

from xcheck.dart_api.command import make_client

HERE = Path(__file__).resolve().parent
CORP = "00126478"
STATEMENTS = [(2024, "11011", "CFS"), (2025, "11011", "CFS"), (2025, "11011", "OFS"), (2026, "11014", "CFS")]
ACCOUNTS = {"ifrs-full_Revenue", "ifrs-full_GrossProfit", "dart_OperatingIncomeLoss", "ifrs-full_ProfitLoss", "ifrs-full_Assets",
            "ifrs-full_Liabilities", "ifrs-full_Equity", "ifrs-full_Inventories", "ifrs-full_BasicEarningsLossPerShare",
            "ifrs-full_CashFlowsFromUsedInOperatingActivities"}
DOCS = ["20250312001048", "20260312001037"]
KEEP = ("II. 사업의 내용", "1. 사업의 개요", "2. 주요 제품 및 서비스", "3. 원재료 및 생산설비", "4. 매출 및 수주상황",
        "III. 재무에 관한 사항", "1. 요약재무정보")


def main() -> None:
    dart = make_client()
    for year, code, fs in STATEMENTS:
        rows = dart.financial_statements(CORP, year, code, fs)
        kept = [r for r in rows if r["account_id"] in ACCOUNTS]
        _save(f"fnlttSinglAcntAll_{year}_{code}_{fs}.json", {"status": "000", "message": "정상", "list": kept})
    _save("list_A.json", {"status": "000", "message": "정상", "page_no": 1, "total_page": 1,
                          "list": dart.list_filings(CORP, "20240101", "20261219", "A")})
    for no in DOCS:
        doc = dart.document(no).decode("utf-8")
        marks = list(re.finditer(r'<TITLE\b[^>]*ATOC="Y"[^>]*>(.*?)</TITLE>', doc, re.S))
        ends = [m.start() for m in marks[1:]] + [len(doc)]
        body = "".join(doc[m.start():end] for m, end in zip(marks, ends) if m.group(1).strip() in KEEP)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(f"{no}.xml", body)
        (HERE / f"document_{no}.zip").write_bytes(buf.getvalue())


def _save(name: str, body: dict) -> None:
    (HERE / name).write_text(json.dumps(body, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

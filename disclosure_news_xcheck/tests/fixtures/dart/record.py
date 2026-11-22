"""OpenDART 녹화 응답 만들기 (테스트가 재생하는 원본). 네트워크와 DART_API_KEY 필요.

    uv run python tests/fixtures/dart/record.py

응답 본문만 저장한다(키는 요청 쪽에만 있고 응답에는 없다). 파일 이름 규칙은
tests/conftest.py 의 fixture_name 과 같다.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))  # tests/
from conftest import fixture_name  # noqa: E402

from xcheck import config  # noqa: E402

BASE = "https://opendart.fss.or.kr/api/"

LISTS = [
    # 삼성중공업, 실시간 기간, 10건씩 → 여러 쪽
    dict(corp_code="00126478", bgn_de="20260620", end_de="20261113", pblntf_ty="I",
         page_no=p, page_count=10) for p in (1, 2, 3)
] + [
    # 공시 없는 이틀 → status 013
    dict(corp_code="00126478", bgn_de="20260620", end_de="20260621", pblntf_ty="I",
         page_no=1, page_count=10),
] + [
    # DB 대조용 3건이 나온 날의 목록 (체결·정정·해지)
    dict(corp_code=cc, bgn_de=d, end_de=d, pblntf_ty="I", page_no=1, page_count=10)
    for cc, d in (("00126478", "20260102"), ("01316245", "20260108"), ("00126478", "20260316"))
]
# 삼성중공업 실시간 기간 공급계약 + DB 대조용 4건(체결·정정 2·해지, 2026-01~03)
DOCS = ["20260702800158", "20260708800164", "20260728800579", "20260803800398",
        "20260831800071", "20260831800178", "20260911800485", "20260914800075",
        "20260930800054", "20261002800245",
        "20260102800222", "20260108800480", "20260316801038", "20260316801067"]
REF_DOCS = ["20260102800222", "20260108800480", "20260316801038", "20260316801067"]


def main() -> None:
    key = os.environ["DART_API_KEY"]
    with httpx.Client(base_url=BASE, timeout=30) as http:
        for params in LISTS:
            r = http.get("list.json", params={"crtfc_key": key, **params})
            r.raise_for_status()
            (HERE / fixture_name(r.request)).write_bytes(r.content)
            time.sleep(0.3)
        for rn in DOCS:
            r = http.get("document.xml", params={"crtfc_key": key, "rcept_no": rn})
            r.raise_for_status()
            (HERE / fixture_name(r.request)).write_bytes(r.content)
            time.sleep(0.3)
    dump_reference_db()


def dump_reference_db() -> None:
    """기존 DB(읽기 전용)에서 대조용 3건의 행만 SQL 로 떠 둔다."""
    src = sqlite3.connect(f"file:{config.DART_DB}?mode=ro", uri=True)
    dst = sqlite3.connect(":memory:")
    for table in ("documents", "exchange_fields", "correction_items", "corrections"):
        ddl = src.execute("SELECT sql FROM sqlite_master WHERE name=?", (table,)).fetchone()[0]
        dst.execute(ddl)
        q = ",".join("?" * len(REF_DOCS))
        rows = src.execute(f"SELECT * FROM {table} WHERE rcept_no IN ({q})", REF_DOCS).fetchall()
        if rows:
            ph = ",".join("?" * len(rows[0]))
            dst.executemany(f"INSERT INTO {table} VALUES ({ph})", rows)
    dst.execute("UPDATE documents SET dir_path=NULL")  # 로컬 절대경로는 빼 둔다
    view = src.execute("SELECT sql FROM sqlite_master WHERE name='contract_events'").fetchone()[0]
    dst.execute(view)
    dst.commit()
    (HERE / "reference_db.sql").write_text("\n".join(dst.iterdump()) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

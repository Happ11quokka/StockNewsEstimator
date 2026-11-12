"""공용 픽스처: 작은 DART DB 조각 + 뉴스 조각 + 녹화된 LLM 응답.

테스트는 네트워크와 3.2GB 원본 DB, 143MB 뉴스 xlsx 없이 돈다. LLM 응답을 다시 녹화하려면
`XCHECK_RECORD=1 uv run pytest` (루트 .env 의 ANTHROPIC_API_KEY 사용).
"""
from __future__ import annotations

import csv
import os
import sqlite3
from pathlib import Path

import openpyxl
import pytest

FIXTURES = Path(__file__).parent / "fixtures"


def build_dart_db(path: Path, drop_rcept_nos: tuple[str, ...] = ()) -> Path:
    con = sqlite3.connect(path)
    con.executescript((FIXTURES / "dart_samsung_bio.sql").read_text(encoding="utf-8"))
    for rno in drop_rcept_nos:
        for table in ("documents", "exchange_fields", "corrections", "correction_items"):
            con.execute(f"delete from {table} where rcept_no=?", (rno,))
    con.commit()
    con.close()
    return path


@pytest.fixture
def dart_db(tmp_path, monkeypatch):
    """삼성바이오로직스 2023-02 ~ 07 공시 조각을 가리키도록 환경을 맞춘다."""
    db = build_dart_db(tmp_path / "dart.sqlite")
    monkeypatch.setenv("XCHECK_DART_DB", str(db))
    return db


@pytest.fixture(autouse=True)
def recorded_llm(tmp_path, monkeypatch):
    monkeypatch.setenv("XCHECK_LLM_CACHE", str(FIXTURES / "llm"))
    monkeypatch.setenv("XCHECK_LLM_LOG", str(tmp_path / "llm_calls.jsonl"))
    monkeypatch.setenv("XCHECK_LLM_OFFLINE", "0" if os.environ.get("XCHECK_RECORD") == "1" else "1")


# --- 사건 데이터셋(xcheck.dataset) 용: 공급계약 공시 조각 + 뉴스 조각 ---

def news_rows() -> list[dict]:
    with open(FIXTURES / "news_slice.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_news_xlsx(rows: list[dict], path: Path) -> Path:
    """원본 merged_sentiment.xlsx 와 같은 열 순서로 쓴다. 일자·matched_isin 은 원본처럼 정수."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(list(rows[0].keys()))
    for r in rows:
        ws.append([int(v) if k in ("일자", "matched_isin") and v.isdigit() else v
                   for k, v in r.items()])
    wb.save(path)
    return path


@pytest.fixture
def contract_db(tmp_path) -> Path:
    """dart.sqlite 에서 사건 구성이 읽는 표(companies, contract_events, corrections, contract_chain) 조각."""
    path = tmp_path / "contracts.sqlite"
    con = sqlite3.connect(path)
    con.executescript((FIXTURES / "dart_slice.sql").read_text(encoding="utf-8"))
    con.commit()
    con.close()
    return path


@pytest.fixture
def news_xlsx(tmp_path) -> Path:
    return write_news_xlsx(news_rows(), tmp_path / "news.xlsx")

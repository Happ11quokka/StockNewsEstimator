"""공용 픽스처: 작은 DART DB 조각 + 녹화된 LLM 응답.

테스트는 네트워크와 3.2GB 원본 DB 없이 돈다. LLM 응답을 다시 녹화하려면
`XCHECK_RECORD=1 uv run pytest` (루트 .env 의 ANTHROPIC_API_KEY 사용).
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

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

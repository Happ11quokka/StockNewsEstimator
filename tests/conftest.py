"""데이터셋 픽스처: tests/fixtures 의 작은 조각으로 원본과 같은 모양의 파일을 tmp 에 만든다.

테스트는 3.2GB DART DB 나 143MB 뉴스 xlsx 를 절대 읽지 않는다.
"""
from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

import openpyxl
import pytest

FIXTURES = Path(__file__).parent / "fixtures"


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
def dart_db(tmp_path) -> Path:
    path = tmp_path / "dart.sqlite"
    con = sqlite3.connect(path)
    con.executescript((FIXTURES / "dart_slice.sql").read_text(encoding="utf-8"))
    con.commit()
    con.close()
    return path


@pytest.fixture
def news_xlsx(tmp_path) -> Path:
    return write_news_xlsx(news_rows(), tmp_path / "news.xlsx")

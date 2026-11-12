"""뉴스 xlsx → 로컬 SQLite 적재.

규칙(이 모듈 안에서만 한다):
- 발행 시각은 `published_datetime_raw`(KST, +09:00 원본)만 쓴다. `published_datetime` 은 KST−9h 버그값이라 읽지 않는다.
- 종목코드는 6자리 문자열(`matched_isin` 의 앞 0 복원, zfill(6)).
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import openpyxl

KST = timezone(timedelta(hours=9))

SCHEMA = """
CREATE TABLE news(
  url TEXT NOT NULL,
  stock_code TEXT NOT NULL,      -- 6자리 문자열
  company TEXT,
  title TEXT,
  published_at TEXT NOT NULL,    -- KST ISO8601 원본 (published_datetime_raw)
  published_date TEXT NOT NULL,  -- KST 날짜 YYYY-MM-DD
  sentences TEXT,                -- company_exact_sentences
  context TEXT,                  -- company_context
  PRIMARY KEY (url, stock_code)
);
CREATE INDEX ix_news_stock_date ON news(stock_code, published_date);
"""


def normalize_stock_code(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    if not s:
        return None
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    return s.zfill(6)


def to_kst(raw) -> str | None:
    """published_datetime_raw → KST ISO 문자열. 시간대가 없으면 KST 로 본다. 읽을 수 없으면 None."""
    if isinstance(raw, datetime):
        dt = raw
    else:
        try:
            dt = datetime.fromisoformat(str(raw).strip())
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(KST).isoformat()


def load_news(xlsx: Path, news_db: Path) -> int:
    """xlsx 전체를 news_db 로 새로 적재하고 적재한 행 수를 돌려준다."""
    xlsx, news_db = Path(xlsx), Path(news_db)
    news_db.parent.mkdir(parents=True, exist_ok=True)
    tmp = news_db.with_suffix(news_db.suffix + ".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    wb = openpyxl.load_workbook(xlsx, read_only=True)
    ws = wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    header = [str(h) for h in next(rows)]
    ix = {name: header.index(name) for name in (
        "제목", "matched_company", "matched_isin", "URL", "published_datetime_raw",
        "company_exact_sentences", "company_context")}
    batch = []
    for r in rows:
        url = r[ix["URL"]]
        code = normalize_stock_code(r[ix["matched_isin"]])
        raw = r[ix["published_datetime_raw"]]
        if not url or not code or not raw:
            continue
        kst = to_kst(raw)
        if kst is None:  # 시각을 모르는 행은 추정하지 않고 버린다
            continue
        batch.append((str(url).strip(), code, r[ix["matched_company"]], r[ix["제목"]],
                      kst, kst[:10], r[ix["company_exact_sentences"]], r[ix["company_context"]]))
        if len(batch) >= 5000:
            con.executemany("INSERT OR IGNORE INTO news VALUES (?,?,?,?,?,?,?,?)", batch)
            batch.clear()
    con.executemany("INSERT OR IGNORE INTO news VALUES (?,?,?,?,?,?,?,?)", batch)
    con.commit()
    n = con.execute("SELECT COUNT(*) FROM news").fetchone()[0]
    con.close()
    wb.close()
    tmp.replace(news_db)
    return n

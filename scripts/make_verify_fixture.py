"""테스트용 DART DB 조각(SQL 텍스트)을 만든다. 원본 DB는 읽기 전용으로만 연다.

사용: uv run python scripts/make_verify_fixture.py [원본 dart.sqlite]
출력: tests/fixtures/dart_samsung_bio.sql (삼성바이오로직스 2023-02 ~ 2023-07 공시 + 기업 목록)
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xcheck import config  # noqa: E402

CORP = "00877059"  # 삼성바이오로직스
SINCE, UNTIL = "20230201", "20230731"
TABLES = ["companies", "documents", "exchange_fields", "corrections", "correction_items"]
OUT = ROOT / "tests/fixtures/dart_samsung_bio.sql"


def q(v):
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else config.DART_DB
    con = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    lines = ["-- 자동 생성: scripts/make_verify_fixture.py (원본 해커톤 DART DB 조각)", "BEGIN;"]
    for t in TABLES + ["contract_events"]:
        lines.append(con.execute("select sql from sqlite_master where name=?", (t,)).fetchone()[0] + ";")
    docs = [r[0] for r in con.execute(
        "select rcept_no from documents where corp_code=? and rcept_dt between ? and ? order by rcept_no",
        (CORP, SINCE, UNTIL))]
    marks = ",".join("?" * len(docs))
    selects = {
        "companies": ("select * from companies order by corp_code", ()),
        "documents": (f"select * from documents where rcept_no in ({marks}) order by rcept_no", docs),
        "exchange_fields": (f"select * from exchange_fields where rcept_no in ({marks}) order by rcept_no, seq", docs),
        "corrections": (f"select * from corrections where rcept_no in ({marks}) order by rcept_no", docs),
        "correction_items": (f"select * from correction_items where rcept_no in ({marks}) order by rcept_no, seq", docs),
    }
    for t, (sql, args) in selects.items():
        for row in con.execute(sql, args):
            lines.append(f"INSERT INTO {t} VALUES(" + ",".join(q(v) for v in row) + ");")
    lines.append("COMMIT;")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}: documents {len(docs)}")


if __name__ == "__main__":
    main()

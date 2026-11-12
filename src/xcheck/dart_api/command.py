"""`xcheck dart-fetch` 하위 명령.

    xcheck dart-fetch --start 2026-06-20 --end 2026-11-13       # 70개사 수집 + 월×유형 건수
    xcheck dart-fetch --compare 20260102800222 ...              # 기존 DB 공시를 API 로 다시 받아 대조

결과: <data-dir>/dart_live.sqlite (기존 DB 와 같은 표·뷰), 원문 캐시 <data-dir>/dart_raw/.
대조용 재수신은 <data-dir>/dart_refetch.sqlite 에 따로 쌓는다.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from collections import Counter
from pathlib import Path

from .. import config
from .client import DartClient
from .contracts import compare_with_reference, counts_by_month, fetch_contracts

STATUSES = ("체결", "정정", "해지")


def make_client() -> DartClient:
    key = os.environ.get("DART_API_KEY")
    if not key:
        raise SystemExit("DART_API_KEY 가 없습니다 (.env 확인)")
    return DartClient(key)


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("dart-fetch", help="OpenDART 공급계약(체결·정정·해지) 수집")
    p.add_argument("--start", help="시작 접수일 (YYYY-MM-DD)")
    p.add_argument("--end", help="끝 접수일 (YYYY-MM-DD)")
    p.add_argument("--corp", nargs="+", help="corp_code (기본: 기존 DB companies 70개사)")
    p.add_argument("--compare", nargs="+", metavar="RCEPT_NO",
                   help="기존 DB 에 있는 공시를 API 로 다시 받아 필드 대조")
    p.add_argument("--db", type=Path, default=config.DART_DB, help="기존 DART DB (읽기 전용)")
    p.add_argument("--data-dir", type=Path, default=config.DATA_DIR)
    p.set_defaults(func=run)


def _ymd(s: str) -> str:
    return s.replace("-", "")


def _ro(db: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True)


def _progress(corp_code: str, n_listed: int, n_contracts: int) -> None:
    print(f"  {corp_code}: 목록 {n_listed}, 공급계약 {n_contracts}", file=sys.stderr)


def run(args: argparse.Namespace) -> int:
    client = make_client()
    raw_dir = args.data_dir / "dart_raw"
    if args.compare:
        return _compare(client, args, raw_dir)
    if not (args.start and args.end):
        print("--start, --end 가 필요합니다", file=sys.stderr)
        return 2
    corps = args.corp
    if not corps:
        con = _ro(args.db)
        corps = [r[0] for r in con.execute("SELECT corp_code FROM companies ORDER BY corp_code")]
        con.close()
    filings = fetch_contracts(client, corps, _ymd(args.start), _ymd(args.end),
                              store_path=args.data_dir / "dart_live.sqlite", raw_dir=raw_dir,
                              progress=_progress)
    print(f"OpenDART 공급계약 {args.start} ~ {args.end}, {len(corps)}개사, "
          f"API 호출 {client.calls}회")
    print("월       " + "  ".join(STATUSES) + "  합계")
    total: Counter = Counter()
    for ym, c in counts_by_month(filings).items():
        total.update(c)
        print(f"{ym}  " + "  ".join(str(c[s]) for s in STATUSES) + f"  {sum(c.values())}")
    print("합계     " + "  ".join(str(total[s]) for s in STATUSES) + f"  {sum(total.values())}")
    print(f"저장: {args.data_dir / 'dart_live.sqlite'}")
    return 0


def _compare(client: DartClient, args: argparse.Namespace, raw_dir: Path) -> int:
    con = _ro(args.db)
    q = ",".join("?" * len(args.compare))
    rows = con.execute(f"SELECT rcept_no, corp_code, rcept_dt FROM documents WHERE rcept_no IN ({q})",
                       args.compare).fetchall()
    con.close()
    missing = set(args.compare) - {r[0] for r in rows}
    if missing:
        print(f"기존 DB 에 없는 접수번호: {sorted(missing)}", file=sys.stderr)
        return 2
    store = args.data_dir / "dart_refetch.sqlite"
    for corp, day in sorted({(cc, dt) for _, cc, dt in rows}):
        fetch_contracts(client, [corp], day, day, store_path=store, raw_dir=raw_dir)
    diffs = compare_with_reference(store, args.db, args.compare)
    for d in diffs:
        print(f"  {d.rcept_no} {d.field}: API={d.live!r} DB={d.reference!r}")
    print(f"대조 {len(args.compare)}건: 불일치 {len(diffs)}")
    return 0 if not diffs else 1

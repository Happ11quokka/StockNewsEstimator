"""`xcheck dataset ...` 하위 명령."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from xcheck import config


def _news_db_default() -> Path:
    return config.DATA_DIR / "news.sqlite"


def add_parser(sub: argparse._SubParsersAction) -> None:
    from . import MANIFEST_PATH

    p = sub.add_parser("dataset", help="사건 데이터셋: 뉴스 적재, 사건 구성·분할, manifest, 감사표")
    dsub = p.add_subparsers(dest="dataset_cmd", required=True)

    ln = dsub.add_parser("load-news", help="뉴스 xlsx → 로컬 SQLite")
    ln.add_argument("--xlsx", type=Path, default=config.NEWS_XLSX)
    ln.add_argument("--news-db", type=Path, default=None)

    for name, help_ in (("build", "사건 구성·분할 + 감사표 (--freeze 로 manifest 동결)"),
                        ("check", "다시 만든 분할이 동결 manifest 와 같은지 확인")):
        sp = dsub.add_parser(name, help=help_)
        sp.add_argument("--dart-db", type=Path, default=config.DART_DB)
        sp.add_argument("--news-db", type=Path, default=None)
        sp.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
        if name == "build":
            sp.add_argument("--freeze", action="store_true", help="분할을 manifest 로 동결")
            sp.add_argument("--audit-out", type=Path, default=None,
                            help="감사표 마크다운 저장 경로 (기본: DATA_DIR/audit.md)")
    p.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    from . import ManifestError, build_dataset, freeze_manifest, load_news, load_split

    news_db = args.news_db or _news_db_default()
    if args.dataset_cmd == "load-news":
        n = load_news(args.xlsx, news_db)
        print(f"뉴스 {n}행 적재 → {news_db}")
        return 0
    if args.dataset_cmd == "build":
        ds = build_dataset(dart_db=args.dart_db, news_db=news_db)
        md = ds.audit().markdown()
        out = args.audit_out or (config.DATA_DIR / "audit.md")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(md)
        print(f"감사표 → {out}")
        if args.freeze:
            try:
                print(f"manifest 동결 → {freeze_manifest(ds, args.manifest)}")
            except ManifestError as e:
                print(f"거부: {e}", file=sys.stderr)
                return 2
        return 0
    if args.dataset_cmd == "check":
        try:
            sizes = {s: len(load_split(s, dart_db=args.dart_db, news_db=news_db,
                                       manifest_path=args.manifest))
                     for s in ("train", "dev", "test")}
        except ManifestError as e:
            print(f"거부: {e}", file=sys.stderr)
            return 2
        print(f"manifest 일치: {sizes}")
        return 0
    return 1

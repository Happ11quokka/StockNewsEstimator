"""CLI 진입점. 하위 명령은 각 티켓에서 추가한다."""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from xcheck.dataset import cli as dataset_cli


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="xcheck", description="공시·뉴스 교차검증")
    sub = parser.add_subparsers(dest="command")
    dataset_cli.add_parser(sub)

    v = sub.add_parser("verify", help="기사 주장을 기준일까지의 공시와 대조해 판정")
    v.add_argument("--as-of", required=True, type=date.fromisoformat, help="기준일 YYYY-MM-DD (기사 발행일, KST)")
    src = v.add_mutually_exclusive_group()
    src.add_argument("--text", help="기사 본문(또는 문장)")
    src.add_argument("--file", type=Path, help="기사 본문 파일 (- 이면 표준입력)")
    v.add_argument("--title", default="", help="기사 제목")
    v.add_argument("--stock-code", help="종목코드 6자리 (없으면 기사 속 회사명으로 찾음)")
    v.add_argument("--id", default="", help="기사 ID")
    v.set_defaults(func=cmd_verify)
    return parser


def cmd_verify(args: argparse.Namespace) -> int:
    from xcheck.api import run_verify
    from xcheck.verify import Article

    if args.file:
        text = sys.stdin.read() if str(args.file) == "-" else args.file.read_text(encoding="utf-8")
    else:
        text = args.text or ""
    if not (text or args.title):
        print("기사 본문(--text/--file)이나 제목(--title)이 필요합니다.", file=sys.stderr)
        return 2
    article = Article(id=args.id, title=args.title, text=text.strip(), stock_code=args.stock_code)
    print(run_verify(article, args.as_of).model_dump_json(indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    return args.func(args)

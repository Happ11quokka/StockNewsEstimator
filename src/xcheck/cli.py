"""CLI 진입점. 하위 명령은 각 티켓에서 추가한다."""
from __future__ import annotations

import argparse

from xcheck.dataset import cli as dataset_cli


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="xcheck", description="공시·뉴스 교차검증")
    sub = parser.add_subparsers(dest="cmd")
    dataset_cli.add_parser(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "func", None) is None:
        parser.print_help()
        return 0
    return args.func(args)

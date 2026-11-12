"""CLI 진입점. 하위 명령은 각 티켓에서 추가한다."""
from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(prog="xcheck", description="공시·뉴스 교차검증")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0

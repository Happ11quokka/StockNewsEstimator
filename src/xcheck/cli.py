"""CLI 진입점. 하위 명령은 각 티켓에서 추가한다(add_parser 후 set_defaults(func=...))."""
from __future__ import annotations

import argparse
import json
from datetime import date


def _news_search(args: argparse.Namespace) -> int:
    from xcheck import config, news_api

    if args.rcept_no:
        d = news_api.load_contract_disclosure(args.db or config.DART_DB, args.rcept_no)
    else:
        if not (args.corp and args.date):
            raise SystemExit("--rcept-no 또는 --corp 와 --date 가 필요합니다")
        d = news_api.ContractDisclosure(
            rcept_no="", corp_name=args.corp, rcept_dt=date.fromisoformat(args.date),
            aliases=tuple(args.alias), counterparty=args.counterparty, amount_krw=args.amount)
    source = (news_api.NaverHubNewsClient.from_env() if args.source == "naver"
              else news_api.GoogleNewsRssClient())
    for n in news_api.find_related_news(d, source, window_days=args.window):
        print(json.dumps({"rcept_no": d.rcept_no, "source": n.source,
                          "published_at": n.published_at.isoformat(),
                          "title": n.title, "url": n.url}, ensure_ascii=False))
    return 0


def _add_news_search(sub) -> None:
    p = sub.add_parser("news-search", help="공급계약 공시의 공시일 ±N일 관련 기사 후보(저장하지 않고 출력만)")
    p.add_argument("--rcept-no", help="DART DB 접수번호")
    p.add_argument("--db", help="DART DB 경로(기본 XCHECK_DART_DB)")
    p.add_argument("--corp", help="기업명(--rcept-no 대신)")
    p.add_argument("--date", help="공시일 YYYY-MM-DD(--rcept-no 대신)")
    p.add_argument("--alias", action="append", default=[], help="다른 기업 표기(상장명 등)")
    p.add_argument("--counterparty")
    p.add_argument("--amount", type=float, help="계약금액(원)")
    p.add_argument("--source", choices=["naver", "google"], default="naver")
    p.add_argument("--window", type=int, default=3, help="공시일 ± 일수")
    p.set_defaults(func=_news_search)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="xcheck", description="공시·뉴스 교차검증")
    sub = parser.add_subparsers(dest="command")
    _add_news_search(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "func", None) is None:
        parser.print_help()
        return 0
    return args.func(args)

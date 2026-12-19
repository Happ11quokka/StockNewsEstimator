"""CLI 진입점. 하위 명령은 각 티켓에서 추가한다(add_parser 후 set_defaults(func=...))."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from xcheck.dataset import cli as dataset_cli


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

    _add_news_search(sub)

    from xcheck.label import cli as label_cli
    label_cli.add_parser(sub)

    from xcheck.evaluate import cli as eval_cli
    eval_cli.add_parser(sub)

    from xcheck.metamorphic import cli as metamorphic_cli
    metamorphic_cli.add_parser(sub)

    from xcheck.audit import cli as audit_cli
    audit_cli.add_parser(sub)

    from xcheck.findver import cli as findver_cli
    findver_cli.add_parser(sub)

    from xcheck.dart_api import command as dart_command
    dart_command.register(sub)

    from xcheck.gold import cli as gold_cli
    gold_cli.add_parser(sub)

    from xcheck.research import cli as research_cli
    research_cli.add_parser(sub)

    from xcheck.krnum import cli as krnum_cli
    krnum_cli.add_parser(sub)

    from xcheck.research_eval import cli as research_eval_cli
    research_eval_cli.add_parser(sub)

    w = sub.add_parser("web", help="실시간 뉴스·공시·질문 챗봇 웹 화면")
    w.add_argument("--host", default="127.0.0.1")
    w.add_argument("--port", type=int, default=8000)
    w.set_defaults(func=cmd_web)
    return parser


def cmd_web(args: argparse.Namespace) -> int:
    import uvicorn

    print(f"http://{args.host}:{args.port}")
    uvicorn.run("xcheck.web.app:app", host=args.host, port=args.port)
    return 0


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

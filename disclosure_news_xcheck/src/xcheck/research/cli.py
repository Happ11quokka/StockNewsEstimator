"""`xcheck research`: 기업과 질문으로 종합 분석 보고서를 만든다. 기본은 dry-run, --send 일 때만 API 를 부른다.

    xcheck research --company 삼성중공업 --question "수주 상황은?" --send
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date

from xcheck import config
from xcheck.timeutil import now_kst

from . import centralized, us
from .agent import MAX_CALLS, MAX_TOKENS, MAX_TOOL_CALLS, model
from .budget import CAP_USD, SYNTHESIS_USD
from .core import DEFAULT_QUESTION, MODES, Deps, research
from .engine_tool import EngineToolset
from .korea import KoreaToolset
from .types import Company, ProgressEvent, ResearchResult

STOP = {"completed": "조사 완료", "max_calls": "호출 횟수 상한", "max_tokens": "출력 길이 상한", "budget": "조사 비용 상한",
        "time": "조사 시간 상한", "agent_failed": "일부 조사 실패", "failed": "실패"}
STATUS = {"started": "시작", "finished": "끝", "failed": "실패"}


def add_parser(sub) -> None:
    p = sub.add_parser("research", help="종합 분석: 공시와 뉴스를 조사해 근거가 달린 보고서를 쓴다")
    p.add_argument("--company", required=True, help="기업명, 약칭 또는 종목코드")
    p.add_argument("--question", default="", help=f"질문 (기본: {DEFAULT_QUESTION})")
    p.add_argument("--as-of", type=date.fromisoformat, help="기준일 YYYY-MM-DD (기본: 오늘, KST)")
    p.add_argument("--sources", choices=("kr", "us"), default="kr",
                   help=f"자료 도구 묶음. us 는 연구용 미국 자료(기준일 {us.LAST_DAY} 까지, --company 는 티커·CIK·영문 이름)")
    p.add_argument("--mode", choices=MODES, default="single",
                   help="single: 에이전트 하나가 모두 조사, centralized: 메인이 세 전문 에이전트에게 나눠 맡김 (기본: %(default)s)")
    p.add_argument("--json", action="store_true", help="결과 전체를 JSON 으로 출력")
    p.add_argument("--send", action="store_true", help="실제로 API 를 부른다(비용 발생). 없으면 계획만 출력")
    p.set_defaults(func=cmd)


def make_deps() -> Deps:
    from xcheck.dart_api.command import make_client
    from xcheck.llm import LLM
    from xcheck.news_api import NaverHubNewsClient

    missing = [k for k in ("ANTHROPIC_API_KEY", "DART_API_KEY", "NAVER_HUB_CLIENT_ID", "NAVER_HUB_CLIENT_SECRET")
               if not os.environ.get(k)]
    if missing:
        raise SystemExit(f"{', '.join(missing)} 가 없습니다 (.env 확인)")
    llm, dart = LLM.from_env(), make_client()
    return Deps(llm=llm, toolset=EngineToolset(KoreaToolset(dart, NaverHubNewsClient.from_env()), llm, dart,
                                               config.DATA_DIR))


def find_company(query: str, dart) -> Company | None:
    """상장사 목록(없으면 DART 에서 받음)에서 기업 하나. 못 정하면 후보를 표준오류에 쓰고 None."""
    from xcheck.company_search import Candidates, CompanyFinder, Found, default_aliases
    from xcheck.dart_api.corp_codes import load_corp_list, update_corp_list

    path = config.DATA_DIR / "live" / "corp_list.json"
    if load_corp_list(path) is None:
        update_corp_list(dart, path)
    entries, _ = load_corp_list(path)
    hit = CompanyFinder(entries, default_aliases()[0]).find(query)
    if isinstance(hit, Found):
        c = hit.company
        return Company(c.corp_name, c.stock_code, c.corp_code)
    near = hit.candidates if isinstance(hit, Candidates) else hit.similar
    print(f"기업을 하나로 정하지 못했습니다: {query}", file=sys.stderr)
    for c in near:
        print(f"  {c.stock_code} {c.corp_name}", file=sys.stderr)
    return None


def render(r: ResearchResult) -> str:
    out = [f"# {r.company.name} 종합 분석", f"질문: {r.question}", f"기준일: {r.as_of.isoformat()}"]
    if r.report:
        if r.partial:
            out += ["", "부분 보고서: 아래 '빠진 영역'을 확인하세요."]
        for head, rows in r.report.sections():
            out += ["", f"## {head}"]
            out += [f"- [{s.kind}] {s.text}" + (f" ({', '.join(s.evidence_ids)})" if s.evidence_ids else "")
                    for s in rows] or ["- 없음"]
    else:
        out += ["", f"보고서를 만들지 못했습니다. {r.error.stage} 단계: {r.error.message}"]
        out += [f"\n## 조사 메모 ({f.agent})\n{f.text}" for f in r.findings]
    if r.missing:
        out += ["", "## 빠진 영역"] + [f"- {m.area}: {m.reason}" for m in r.missing]
    if r.review and r.review.follow_ups:
        out += ["", "## 추가 조사"] + [f"- {x.area}: {x.problem}" + (f" (하지 않음: {x.skipped})" if x.skipped else "")
                                    for x in r.review.follow_ups]
    out += ["", "## 근거"]
    out += [f"- {e.id} {e.kind} · {e.title} · {e.date or '날짜 확인 안 됨'} · {e.url or '입력 ' + ', '.join(e.inputs)}" for e in r.evidence] or ["- 없음"]
    out += ["", "## 사용량"]
    out += [f"- {agent}: 호출 {u['calls']}회, 입력 {u['input_tokens']:,} · 출력 {u['output_tokens']:,} 토큰, "
            f"${u['cost_usd']:.4f}, {u['seconds']:.0f}초" for agent, u in r.usage_by_agent().items()]
    unsure = f" (청구 여부를 모르는 호출 최대 ${r.unconfirmed_usd:.4f} 별도)" if r.unconfirmed_usd else ""
    out.append(f"- 전체 {r.seconds:.0f}초, ${r.cost_usd:.4f}{unsure}, 종료 이유: {STOP.get(r.stop_reason, r.stop_reason)}")
    return "\n".join(out)


def _progress(e: ProgressEvent) -> None:
    print(f"  [{e.agent}] {e.stage}{' (추가)' if e.round > 1 else ''} {STATUS.get(e.status) or e.tool}", file=sys.stderr)


def cmd(args: argparse.Namespace) -> int:
    is_us = args.sources == "us"
    as_of = args.as_of or (us.LAST_DAY if is_us else now_kst().date())
    if is_us and as_of > us.LAST_DAY:
        print(f"미국 자료의 기준일은 {us.LAST_DAY} 를 넘을 수 없습니다", file=sys.stderr)
        return 2
    if not args.send:
        team = args.mode == "centralized"
        plan = f"계획 1회(출력 {centralized.PLAN_MAX_TOKENS:,} 토큰), 전문 에이전트 셋이 각각 " if team else ""
        again = "점검 1회와 추가 조사 한 번까지, " if team else ""
        print(f"dry-run: {args.company} · 질문 \"{args.question.strip() or DEFAULT_QUESTION}\" · 기준일 {as_of} · "
              f"{args.mode} · {model()}\n{plan}조사 호출 최대 {MAX_CALLS}회(호출당 출력 {MAX_TOKENS:,} 토큰), "
              f"도구 최대 {MAX_TOOL_CALLS}회, {again}종합 1회. "
              f"LLM 비용 상한 ${CAP_USD:.2f}(종합 몫 ${SYNTHESIS_USD:.2f} 포함). 보내려면 --send")
        for reason in us.missing_settings() if is_us else ():
            print(f"지금은 보낼 수 없음: {reason}")
        return 0
    deps = us.make_deps() if is_us else make_deps()
    company = us.find_company(args.company, deps.toolset.sec) if is_us else find_company(args.company, deps.toolset.dart)
    if company is None:
        return 2
    try:
        r = research(args.question, company, as_of, args.mode, _progress, deps=deps)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    print(json.dumps(r.to_json(), ensure_ascii=False, indent=2) if args.json else render(r))
    return 0 if r.report else 1

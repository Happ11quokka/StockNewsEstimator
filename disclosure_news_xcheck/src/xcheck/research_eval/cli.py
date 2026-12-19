"""`xcheck research-eval`: 단일·중앙형 비교 연구(multi-agent-analysis 티켓 14).

    fetch-us → freeze → run --stage pilot → cost → (승인) → run --stage rest → report

FinanceBench 는 따로 고정하고 따로 돌린다(실험 폴더도 다르다): fetch-fb → freeze --study fb → run --study fb …

run 은 기본이 dry-run 이고, --send 와 --total-cap-usd 를 함께 줄 때만 API 를 부른다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from xcheck import config
from xcheck.paths import Paths
from xcheck.timeutil import now_kst

from . import financebench, grading, results
from .frozen import Experiment, FrozenError
from .kits import CorpusKit, KoreaKit, USKit
from .schedule import Task, schedule
from .sets import PILOT, PILOT_RULE, STUDIES, US_URL, Bench, SetError, load_bench, parse_us, us_ids


SHORT = {"us": "미국", "kr": "한국", "fb": "FinanceBench"}


def add_parser(sub) -> None:
    p = sub.add_parser("research-eval", help="종합 분석 연구: 단일·중앙형을 같은 문항으로 비교(기본 dry-run)")
    ssub = p.add_subparsers(dest="research_eval_command", required=True)

    def command(name, func, text):
        c = ssub.add_parser(name, help=text)
        c.add_argument("--dir", type=Path, help="실험 폴더 (기본: 데이터 폴더의 research_eval, FinanceBench 는 research_eval_fb)")
        if name != "fetch-us":
            c.add_argument("--study", choices=tuple(STUDIES), default="main", help="main: 미국·한국 문항, fb: FinanceBench")
        c.set_defaults(func=func, **({"study": "main"} if name == "fetch-us" else {}))
        return c

    f = command("fetch-us", cmd_fetch, "미국 문항을 고정한 커밋에서 받아 해시 확인")
    f.add_argument("--from", dest="source", type=Path, help="이미 받은 public.csv")
    b = command("fetch-fb", cmd_fetch_fb, "FinanceBench 문항과 공시 PDF(약 470MB)를 고정한 커밋에서 받아 글을 추출")
    b.set_defaults(study="fb")
    z = command("freeze", cmd_freeze, "지금 문항·프롬프트·모델·도구·상한·채점 규칙을 해시로 고정")
    z.add_argument("--new-config", action="store_true", help="이미 결과가 있어도 새 설정으로 시작(시범 문항은 본 결과에서 빠진다)")
    r = command("run", cmd_run, "실행과 채점. 끝난 것은 건너뛰고 이어서 한다")
    r.add_argument("--stage", choices=("pilot", "rest", "all"), required=True, help="pilot: 고정한 시범 문항(세트마다 5개), rest: 나머지")
    r.add_argument("--set", choices=("us", "kr", "both"), default="both")
    r.add_argument("--send", action="store_true", help="실제로 API 를 부른다(비용 발생)")
    r.add_argument("--total-cap-usd", type=float, help="이 실험 폴더에서 지금까지 쓴 금액과 채점까지 합친 총액 상한. --send 에 꼭 필요")
    command("cost", cmd_cost, "방식별 비용·시간·실패와 남은 예상 비용(정답 여부는 보여 주지 않음)")
    t = command("report", cmd_report, "세트별 정답률, 문항별 차이, 신뢰구간(정답 여부가 나온다)")
    t.add_argument("--json", action="store_true")
    for c in ssub.choices.values():
        if c.prog.split()[-1] in ("run", "cost", "report"):
            c.add_argument("--questions", type=int, help="정해 둔 순서에서 앞의 N문항만(세트마다). 시범 문항이 먼저다")


def _exp(args) -> Experiment:
    return Experiment(args.dir or config.DATA_DIR / ("research_eval_fb" if args.study == "fb" else "research_eval"))


def _bench(args, exp: Experiment) -> Bench:
    return financebench.load(exp.folder) if args.study == "fb" else load_bench(exp.us_path)


def _tasks(args, exp: Experiment) -> list[Task]:
    """정해 둔 순서의 실행들. --questions 는 결과와 상관없이 정해진 순서의 앞에서 자른다."""
    if args.study == "fb":
        bench = financebench.load(exp.folder)
        tasks = schedule(bench.ids, bench.pilot)
    else:
        tasks = schedule(_ids(), PILOT)
    if args.questions is None:
        return tasks
    if args.questions < 1:
        raise SetError("--questions 는 1 이상입니다")
    keep = {(s, i) for s in STUDIES[args.study]
            for i in list(dict.fromkeys(t.id for t in tasks if t.set == s))[:args.questions]}
    return [t for t in tasks if (t.set, t.id) in keep]


def _ids() -> dict[str, list[str]]:
    from xcheck import krnum
    return {"us": us_ids(), "kr": [q["id"] for q in krnum.load_questions()]}


def _fail(e: Exception) -> int:
    print(e, file=sys.stderr)
    return 2


def cmd_fetch(args) -> int:
    exp = _exp(args)
    if args.source:
        data = args.source.read_bytes()
    else:
        import httpx
        r = httpx.get(US_URL, timeout=60)
        r.raise_for_status()
        data = r.content
    try:
        n = len(parse_us(data))
    except SetError as e:
        return _fail(e)
    exp.folder.mkdir(parents=True, exist_ok=True)
    exp.us_path.write_bytes(data)
    print(f"미국 {n}문항과 채점 기준을 확인했습니다: {exp.us_path}")
    return 0


def cmd_fetch_fb(args) -> int:
    import httpx

    exp = _exp(args)
    with httpx.Client(timeout=120, follow_redirects=True, transport=httpx.HTTPTransport(retries=3)) as http:
        def get(url: str) -> bytes:
            r = http.get(url)
            r.raise_for_status()
            return r.content
        try:
            financebench.need_pdftotext()
            financebench.fetch(exp.folder, get)
        except (SetError, httpx.HTTPError) as e:
            return _fail(e)
    return 0


def cmd_freeze(args) -> int:
    exp = _exp(args)
    try:
        bench = _bench(args, exp)
        with exp.lock():
            row = exp.freeze(bench, source_db=Paths(config.DATA_DIR).dart_db, at=now_kst(), new_config=args.new_config)
    except (SetError, FrozenError) as e:
        return _fail(e)
    print(f"고정함: 실행 설정 {row['run_id']}, 채점 설정 {row['grade_id']} ({row['frozen_at']})")
    for part in ("run", "grade"):
        for name, value in row[part].items():
            if name != "sources":
                print(f"  {part}.{name}: {json.dumps(value, ensure_ascii=False)}")
        print(f"  {part}.sources: 파일 {len(row[part]['sources'])}개")
    return 0


def cmd_run(args) -> int:
    from xcheck.research.agent import MAX_TOOL_CALLS

    exp = _exp(args)
    if args.send and not (args.total_cap_usd and args.total_cap_usd > 0):
        return _fail(ValueError("--send 에는 --total-cap-usd 로 승인받은 총액 상한을 함께 주어야 합니다(기본값 없음)"))
    try:
        tasks = [t for t in _tasks(args, exp) if args.stage in (t.stage, "all") and (args.study == "fb" or args.set in (t.set, "both"))]
    except SetError as e:
        return _fail(e)
    problems, bench, frozen = [], None, exp.frozen()
    try:
        bench = _bench(args, exp)
        exp.check(bench)
    except (SetError, FrozenError) as e:
        problems.append(str(e))
    if args.study == "fb":
        kits = {"fb": CorpusKit(exp.folder / "corpus")}
    else:
        kits = {"us": USKit(tuple(i.question for i in bench.items["us"]) if bench else ()),
                "kr": KoreaKit(exp.db_path, Paths(config.DATA_DIR).corp_list)}
    problems += [m for s in kits if args.study == "fb" or args.set in (s, "both") for m in kits[s].missing()]
    if os.environ.get("XCHECK_LLM_OFFLINE") == "1":
        problems.append("XCHECK_LLM_OFFLINE=1 입니다(LLM 을 부르지 않는 설정)")
    problems = list(dict.fromkeys(problems))

    e = results.estimate(exp, tasks, frozen and frozen["run_id"], frozen and frozen["grade_id"])
    count = {s: len({t.id for t in tasks if t.set == s}) for s in STUDIES[args.study]}
    web = sum(t.set == "us" for t in tasks) // 2 * MAX_TOOL_CALLS
    basis = "앞선 실행에서 잰 평균" if e["observed_range_usd"] else "재기 전의 어림"
    print(f"{args.stage}: {', '.join(f'{SHORT[s]} {n}문항' for s, n in count.items())} × 두 방식. 남은 조사 {e['runs']}회, 채점만 남은 것 {e['grade_only']}회\n"
          f"최대 비용 ${e['worst_usd']:.2f} (조사 하나 ${results.CAP_USD:.2f}, Claude 채점 하나 ${grading.CAP_USD:.2f}), "
          f"예상 ${e['expected_usd']:.2f} ({basis})")
    if exp.folder.exists():
        print(f"이 실험 폴더에서 지금까지 쓴 금액: ${exp.ledger.used():.2f}")
    if count.get("us"):
        print(f"Tavily 크레딧은 이 금액에 들어가지 않습니다. 검색 한 번에 1, 이론상 최대 {web * 5:,}"
              f"(에이전트마다 도구 {MAX_TOOL_CALLS}회까지, 단일 1·중앙형은 웹을 쓰는 둘이 두 번까지)")
    for m in problems:
        print(f"지금은 보낼 수 없음: {m}")
    if not args.send:
        if args.stage == "pilot":
            print(f"시범 문항 규칙: {PILOT_RULE}")
        print("dry-run 입니다. 보내려면 --send --total-cap-usd <승인받은 총액>")
        return 0
    if problems:
        return 2

    from xcheck.evaluate.log import git_commit

    from .runner import run
    try:
        out = run(exp, bench, tasks, kits, cap_usd=args.total_cap_usd, commit=git_commit())
    except FrozenError as err:
        return _fail(err)
    print(f"조사 {out.ran}회, 채점 {out.graded}회, 채점하지 못한 것 {len(out.ungraded)}회. 지금까지 ${exp.ledger.used():.2f}")
    if out.stopped:
        print(f"멈춤: {out.stopped}\n같은 명령으로 이어서 할 수 있습니다", file=sys.stderr)
    return 1 if out.stopped or out.ungraded else 0


def cmd_cost(args) -> int:
    exp = _exp(args)
    if (frozen := exp.frozen()) is None:
        return _fail(FrozenError("고정한 설정이 없습니다"))
    try:
        tasks = _tasks(args, exp)
    except SetError as e:
        return _fail(e)
    print(results.cost_text(exp, tasks, frozen))
    return 0


def cmd_report(args) -> int:
    exp = _exp(args)
    if (frozen := exp.frozen()) is None:
        return _fail(FrozenError("고정한 설정이 없습니다"))
    try:
        tasks = _tasks(args, exp)
    except SetError as e:
        return _fail(e)
    t = results.tables(exp, tasks, frozen)
    print(json.dumps(t, ensure_ascii=False, indent=1) if args.json else results.report_text(t))
    return 0

"""`xcheck metamorphic` 하위 명령. 기본은 dry-run(사례 수·어림 비용만, 아무것도 보내지 않음).

사례 파일(DATA_DIR/metamorphic/<split>.jsonl)이 없으면 분할(load_split, manifest 검증)에서 만들어 저장하고,
있으면 그대로 읽는다(--regenerate 로 다시 만듦). 실제 실행은 --send 가 있을 때만(변형 기사가 LLM 으로 나간다).
테스트 분할(--split test)은 사례 생성·dry-run 만 한다. 실제 실행은 `xcheck eval --split test` 가 judge 비교 기사와
같은 테스트 접근 1회 안에서 변형 사례까지 돌린다(ticket 19, 접근을 두 번 쓰지 않게).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SPLITS = ["dev", "train", "test", "live"]


def add_parser(sub) -> None:
    p = sub.add_parser("metamorphic", help="변형(메타모픽) 테스트: 유형별 통과율(기본 dry-run, --send 로 실제 실행)")
    p.add_argument("--split", choices=SPLITS, required=True)
    p.add_argument("--send", action="store_true", help="실제로 verify 를 돌린다(변형 기사가 API 로 나간다)")
    p.add_argument("--dry-run", action="store_true", help="사례 수·어림 비용만 본다(--send 보다 우선)")
    p.add_argument("--regenerate", action="store_true", help="사례 파일이 있어도 다시 만든다")
    p.add_argument("--seed", type=int, default=None, help="변형 시드(기본 xcheck.metamorphic.generate.SEED)")
    p.add_argument("--types", nargs="*", default=None, help="이 유형만 실행(기본 전부)")
    p.add_argument("--workers", type=int, default=1, help="verify 동시 실행 수")
    p.add_argument("--purpose", default="", help="실행 목적(테스트 분할은 필수)")
    p.add_argument("--note", default="", help="요약 로그에 남길 메모")
    p.add_argument("--cases", type=Path, default=None, help="사례 파일(기본 DATA_DIR/metamorphic/<split>.jsonl)")
    p.add_argument("--dart-db", type=Path, default=None, help="기본: 분할별(split_paths)")
    p.add_argument("--news-db", type=Path, default=None, help="기본: 분할별(split_paths)")
    p.add_argument("--manifest", type=Path, default=None, help="기본: 분할별(split_paths)")
    p.add_argument("--log", type=Path, default=None, help="요약 로그(기본 runs/metamorphic.jsonl)")
    p.add_argument("--out", type=Path, default=None, help="사례별 상세 폴더(기본 runs/metamorphic)")
    p.add_argument("--access-log", type=Path, default=None, help="테스트 접근 기록(기본 runs/test_access.jsonl)")
    p.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    from xcheck.dataset import load_split, split_paths

    from . import build_cases, default_cases_path, estimate, load_cases, run_metamorphic, save_cases
    from .generate import SEED

    d = split_paths(args.split)
    dart_db = args.dart_db or d["dart_db"]
    path = Path(args.cases or default_cases_path(args.split))
    if args.regenerate or not path.exists():
        events = load_split(args.split, dart_db=dart_db, news_db=args.news_db or d["news_db"],
                            manifest_path=args.manifest or d["manifest_path"])
        cases = build_cases(events, dart_db=dart_db, split=args.split,
                            seed=SEED if args.seed is None else args.seed)
        save_cases(cases, path)
        print(f"사례 {len(cases)}건을 만들어 저장: {path}")
    else:
        cases = load_cases(path)
        print(f"사례 {len(cases)}건 읽음: {path}")
    if args.types:
        cases = [c for c in cases if c["type"] in set(args.types)]

    if args.dry_run or not args.send:
        est = estimate(cases)
        print(f"[dry-run] {args.split}: 사례 {est['cases']} · 원본 기사 {est['groups']} · verify {est['verify_calls']}회"
              f"(LLM 약 {est['llm_calls_est']}회, {est['model']}) · 어림 비용 ${est['cost_usd_est']}"
              f"(캐시 적중 빼지 않은 상한) — 보내지 않음, 실제 실행은 --send")
        for t, n in est["by_type"].items():
            print(f"  {t}: {n}")
        if args.split == "test":
            from xcheck.evaluate import TestAccess
            access = TestAccess(args.access_log)
            print(f"[테스트 접근] {access.used()}/{access.limit}회 사용 — dry-run 은 횟수를 쓰지 않음")
        return 0

    if args.split == "test":
        # 테스트 변형 사례는 judge 비교 기사와 같은 접근 1회 안에서만 돈다(ticket 19). 따로 돌리면 접근을 한 번 더 쓴다.
        print("거부: 테스트 분할 변형 사례는 따로 돌리지 않는다 — `xcheck eval --split test --send --purpose ...` 가 "
              "같은 테스트 접근 1회 안에서 변형 사례까지 돌린다(DATA_DIR/metamorphic/test.jsonl).", file=sys.stderr)
        return 2
    guard = None
    report = run_metamorphic(args.split, cases=cases, dart_db=dart_db, guard=guard, purpose=args.purpose,
                             note=args.note, workers=args.workers, log_path=args.log, out_dir=args.out,
                             manifest_path=args.manifest or d["manifest_path"])
    m = report["metrics"]
    print(f"{args.split}: 사례 {m['cases']} · 전체 통과율 {_fmt(m['overall'])} · 비용 ${m['cost']['cost_usd_spent']:.4f}"
          f"(명목 ${m['cost']['cost_usd_nominal']:.4f})")
    for t, s in m["by_type"].items():
        print(f"  {t:<20} {_fmt(s)}  missing {s['missing']} · 예측 {json.dumps(s['pred'], ensure_ascii=False)}")
    print(f"상세: {report['detail_path']}\n실패 사례: {report['failures_path']}")
    return 0


def _fmt(s: dict) -> str:
    if not s["n"]:
        return "-"
    lo, hi = s["ci95"]
    return f"{s['passed']}/{s['n']} = {s['pass_rate']:.3f} [95% CI {lo:.3f}–{hi:.3f}]"

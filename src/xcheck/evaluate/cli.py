"""`xcheck eval` 하위 명령. 기본은 dry-run(verify 호출 수·어림 비용만, 아무것도 보내지 않음).

실제 평가는 --send 가 있을 때만 한다(기사 원문이 주장 추출 LLM 으로 나간다). --dry-run 은 --send 보다 우선한다.
테스트 분할(--split test)은 접근 관문(TestAccess: 최대 2회, runs/test_access.jsonl 에 기록)을 거치고 --purpose 가 필요하다.
dry-run 은 접근 횟수를 쓰지 않는다. 실제 실행 뒤에는 통과 기준(runs/gate.json) 판정을 기준별로 출력한다.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


SPLITS = ["dev", "train", "test", "live"]  # live = 실시간 검증(티켓 13), 테스트 관문 없음


def add_parser(sub) -> None:
    p = sub.add_parser("eval", help="분할 평가 run_eval(기본 dry-run, --send 로 실제 실행)")
    p.add_argument("--split", choices=SPLITS, required=True)
    p.add_argument("--send", action="store_true",
                   help="실제로 verify 를 돌린다(기사 원문이 API 로 나간다). 없으면 dry-run")
    p.add_argument("--dry-run", action="store_true", help="verify 호출 수·어림 비용만 본다(--send 보다 우선)")
    p.add_argument("--label-run", type=int, default=1, help="비교할 judge 라벨 실행 번호(<split>.run<n>.jsonl)")
    p.add_argument("--note", default="", help="실험 로그에 남길 메모(무엇을 바꿨나)")
    p.add_argument("--purpose", default="", help="실행 목적(테스트 분할은 필수, 예: '중간 점검', '최종')")
    p.add_argument("--dart-db", type=Path, default=None, help="기본: 분할별(split_paths, live 는 합친 2026 DB)")
    p.add_argument("--news-db", type=Path, default=None, help="기본: 분할별(DATA_DIR/news.sqlite, live 는 NAVER DB)")
    p.add_argument("--manifest", type=Path, default=None, help="기본: 분할별(splits/manifest.json, live_manifest.json)")
    p.add_argument("--labels", type=Path, default=None, help="judge 라벨 폴더(기본 DATA_DIR/labels)")
    p.add_argument("--log", type=Path, default=None, help="실험 로그(기본 runs/experiments.jsonl)")
    p.add_argument("--out", type=Path, default=None, help="주장별 상세 파일 폴더(기본 runs/eval)")
    p.add_argument("--access-log", type=Path, default=None, help="테스트 접근 기록(기본 runs/test_access.jsonl)")
    p.add_argument("--thresholds", type=Path, default=None, help="통과 기준 설정(기본 runs/gate.json)")
    p.add_argument("--workers", type=int, default=1, help="verify 동시 실행 수(지표는 같고 시간만 줄어든다)")
    p.set_defaults(func=run)

    g = sub.add_parser("gate", help="통과 기준(D11) 숫자·조정 기록·테스트 접근 횟수 보기, 기준 숫자 1회 조정")
    g.add_argument("--set", action="append", default=[], metavar="이름=값",
                   help="조정할 기준(max_dev_drop_pp, min_macro_f1, min_citation_precision). 기준선 뒤 딱 1회")
    g.add_argument("--reason", default="", help="조정 이유(필수)")
    g.add_argument("--thresholds", type=Path, default=None, help="통과 기준 설정(기본 runs/gate.json)")
    g.add_argument("--log", type=Path, default=None, help="실험 로그(기본 runs/experiments.jsonl)")
    g.add_argument("--access-log", type=Path, default=None, help="테스트 접근 기록(기본 runs/test_access.jsonl)")
    g.set_defaults(func=run_gate)


def run(args: argparse.Namespace) -> int:
    from xcheck.dataset import split_paths

    from . import TestAccess, estimate, run_eval

    access = TestAccess(args.access_log)

    d = split_paths(args.split)
    kw = dict(dart_db=args.dart_db or d["dart_db"], news_db=args.news_db or d["news_db"],
              manifest_path=args.manifest or d["manifest_path"], labels_dir=args.labels, label_run=args.label_run)
    if args.dry_run or not args.send:
        est = estimate(args.split, **kw)
        labeled = "라벨 파일 없음 → 전체 기사 기준" if est["labeled_articles"] is None else \
            f"라벨 있는 기사 {est['labeled_articles']}"
        print(f"[dry-run] {args.split}: 사건 {est['events']} · 기사 {est['articles']} ({labeled}) · "
              f"verify {est['verify_calls']}회(LLM 약 {est['llm_calls_est']}회, {est['model']}) · "
              f"어림 비용 ${est['cost_usd_est']} (기사당 ${est['cost_usd_per_article_est']}) — 보내지 않음, 실제 실행은 --send")
        if est["few_shot_leak"]:
            print(f"[경고] 실제 실행은 거부됨: {est['few_shot_leak']}")
        if args.split == "test":
            print(f"[테스트 접근] {access.used()}/{access.limit}회 사용 — dry-run 은 횟수를 쓰지 않음")
        print(json.dumps(est, ensure_ascii=False))
        return 0
    report = run_eval(args.split, note=args.note, purpose=args.purpose, log_path=args.log, out_dir=args.out,
                      guard=access if args.split == "test" else None, thresholds_path=args.thresholds,
                      workers=args.workers, **kw)
    m = report["metrics"]
    c = m["citations"]
    print(f"{args.split}: macro-F1 {m['macro_f1']:.3f} · 주장 {m['claims']} · 인용 정밀도 "
          f"{c['precision'] if c['precision'] is not None else '-'} · as-of 위반 {m['as_of_violations']} · "
          f"기사당 ${m['cost']['per_article_usd_nominal']:.4f} · 지연 평균 {m['latency_s']['mean']:.1f}s")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    from .gate import format_lines
    print("\n".join(format_lines(report["gate"])))
    if args.split == "test":
        print(f"[테스트 접근] {access.used()}/{access.limit}회 사용, 기록: {access.path} (커밋할 것)")
    return 0


def run_gate(args: argparse.Namespace) -> int:
    from . import TestAccess, gate

    if args.set:
        changes = {}
        for item in args.set:
            name, sep, value = item.partition("=")
            if not sep:
                raise SystemExit(f"--set 은 이름=값 형식: {item}")
            changes[name.strip()] = float(value)
        cfg = gate.adjust(changes, args.reason, thresholds_path=args.thresholds, log_path=args.log,
                          access_log=args.access_log)
        print(f"기준 숫자 조정 완료(1회, 이후 조정 불가): {args.thresholds or gate.default_thresholds_path()} 를 커밋할 것")
    else:
        cfg = gate.load(args.thresholds)
    print("통과 기준(D11):")
    for k, v in cfg["thresholds"].items():
        print(f"  {k} = {v}")
    for a in cfg.get("adjustments", []):
        print(f"조정 {a['ts']} (기준선 {a['baseline_run_id']}): {a['before']} → {a['after']} — 이유: {a['reason']}")
    if not cfg.get("adjustments"):
        print("조정 기록 없음(기준선 dev 측정 뒤, 테스트 접근 전 1회 가능)")
    access = TestAccess(args.access_log)
    print(f"테스트 접근 {access.used()}/{access.limit}회 사용")
    return 0

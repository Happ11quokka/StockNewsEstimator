"""`xcheck eval` 하위 명령. 기본은 dry-run(verify 호출 수·어림 비용만, 아무것도 보내지 않음).

실제 평가는 --send 가 있을 때만 한다(기사 원문이 주장 추출 LLM 으로 나간다). --dry-run 은 --send 보다 우선한다.
테스트 분할(--split test)은 티켓 07 의 접근 관문과 함께 이 명령에 추가한다(SPLITS, guard 연결 지점).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from xcheck import config

SPLITS = ["dev", "train"]  # 티켓 07: "test" 추가 + guard=<접근 기록·2회 제한> 연결


def add_parser(sub) -> None:
    from xcheck.dataset import MANIFEST_PATH

    p = sub.add_parser("eval", help="분할 평가 run_eval(기본 dry-run, --send 로 실제 실행)")
    p.add_argument("--split", choices=SPLITS, required=True)
    p.add_argument("--send", action="store_true",
                   help="실제로 verify 를 돌린다(기사 원문이 API 로 나간다). 없으면 dry-run")
    p.add_argument("--dry-run", action="store_true", help="verify 호출 수·어림 비용만 본다(--send 보다 우선)")
    p.add_argument("--label-run", type=int, default=1, help="비교할 judge 라벨 실행 번호(<split>.run<n>.jsonl)")
    p.add_argument("--note", default="", help="실험 로그에 남길 메모(무엇을 바꿨나)")
    p.add_argument("--dart-db", type=Path, default=config.DART_DB)
    p.add_argument("--news-db", type=Path, default=None, help="기본 DATA_DIR/news.sqlite")
    p.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
    p.add_argument("--labels", type=Path, default=None, help="judge 라벨 폴더(기본 DATA_DIR/labels)")
    p.add_argument("--log", type=Path, default=None, help="실험 로그(기본 runs/experiments.jsonl)")
    p.add_argument("--out", type=Path, default=None, help="주장별 상세 파일 폴더(기본 runs/eval)")
    p.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    from . import estimate, run_eval

    kw = dict(dart_db=args.dart_db, news_db=args.news_db or (config.DATA_DIR / "news.sqlite"),
              manifest_path=args.manifest, labels_dir=args.labels, label_run=args.label_run)
    if args.dry_run or not args.send:
        est = estimate(args.split, **kw)
        labeled = "라벨 파일 없음 → 전체 기사 기준" if est["labeled_articles"] is None else \
            f"라벨 있는 기사 {est['labeled_articles']}"
        print(f"[dry-run] {args.split}: 사건 {est['events']} · 기사 {est['articles']} ({labeled}) · "
              f"verify {est['verify_calls']}회(LLM 약 {est['llm_calls_est']}회, {est['model']}) · "
              f"어림 비용 ${est['cost_usd_est']} (기사당 ${est['cost_usd_per_article_est']}) — 보내지 않음, 실제 실행은 --send")
        if est["few_shot_leak"]:
            print(f"[경고] 실제 실행은 거부됨: {est['few_shot_leak']}")
        print(json.dumps(est, ensure_ascii=False))
        return 0
    report = run_eval(args.split, note=args.note, log_path=args.log, out_dir=args.out, **kw)
    m = report["metrics"]
    c = m["citations"]
    print(f"{args.split}: macro-F1 {m['macro_f1']:.3f} · 주장 {m['claims']} · 인용 정밀도 "
          f"{c['precision'] if c['precision'] is not None else '-'} · as-of 위반 {m['as_of_violations']} · "
          f"기사당 ${m['cost']['per_article_usd_nominal']:.4f} · 지연 평균 {m['latency_s']['mean']:.1f}s")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0

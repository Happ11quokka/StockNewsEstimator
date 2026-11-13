"""`xcheck label` 하위 명령. 기본은 dry-run(호출 수·비용 어림만, 아무것도 보내지 않음)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path



def add_parser(sub) -> None:
    p = sub.add_parser("label", help="Opus judge 정답 라벨(기본 dry-run, --send 로 실제 호출)")
    p.add_argument("--split", choices=["train", "dev", "test", "live"], action="append", required=True,
                   help="여러 번 줄 수 있음(--split dev --split train). live = 실시간 검증 사건(티켓 13)")
    p.add_argument("--runs", type=int, default=2, help="같은 입력 반복 횟수(일관성 측정은 2)")
    p.add_argument("--send", action="store_true",
                   help="실제로 judge 를 호출한다(기사 원문이 API 로 나간다). 없으면 dry-run")
    p.add_argument("--dart-db", type=Path, default=None, help="기본: 분할별(split_paths)")
    p.add_argument("--news-db", type=Path, default=None, help="기본: 분할별(split_paths)")
    p.add_argument("--manifest", type=Path, default=None, help="기본: 분할별(split_paths)")
    p.add_argument("--out", type=Path, default=None, help="라벨 출력 폴더(기본 DATA_DIR/labels)")
    p.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    from xcheck.dataset import split_paths

    from .run import estimate, label_split

    for split in args.split:
        d = split_paths(split)
        kw = dict(dart_db=args.dart_db or d["dart_db"], news_db=args.news_db or d["news_db"],
                  manifest_path=args.manifest or d["manifest_path"])
        if not args.send:
            est = estimate(split, runs=args.runs, **kw)
            print(f"[dry-run] {split}: 사건 {est['events']} · 기사 {est['articles']} · "
                  f"judge 호출 {est['judge_calls']}회 × {args.runs} · 어림 비용 ${est['cost_usd_est_total']}"
                  f" (보내지 않음, 실제 실행은 --send)")
            print(json.dumps(est, ensure_ascii=False))
            continue
        summary = label_split(split, out_dir=args.out, runs=args.runs, **kw)
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0

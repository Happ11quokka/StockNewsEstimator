"""xcheck findver: FinDVer 외부 벤치마크(티켓 16). 기본은 dry-run, --send 일 때만 API 호출."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from xcheck import config


def default_dir() -> Path:
    return config.DATA_DIR / "findver"


def add_parser(sub) -> None:
    p = sub.add_parser("findver", help="FinDVer(SEC 10-K/10-Q, 전문가 정답)로 엔진 판정 코어·대조군·judge 채점")
    p.add_argument("--split", choices=["testmini", "test"], required=False)
    p.add_argument("--mode", choices=["engine", "control", "judge"], default="engine")
    p.add_argument("--send", action="store_true", help="실제로 보낸다(없으면 dry-run 견적만)")
    p.add_argument("--no-batch", action="store_true", help="Batch 대신 동기 호출")
    p.add_argument("--sample", type=int, help="고르게 퍼진 N건만(개발용, testmini 만)")
    p.add_argument("--items", type=Path, help="compact 문항 파일(기본 data/findver/items_{split}.jsonl)")
    p.add_argument("--out", type=Path, help="결과 디렉터리(기본 data/findver/results)")
    p.add_argument("--prepare", type=Path, metavar="RAW_DIR",
                   help="FinDVer 원본 저장소 배치에서 items_{testmini,test}.jsonl 을 만든다")
    p.add_argument("--report", action="store_true", help="결과표(마크다운)만 출력")
    p.set_defaults(func=cmd)


def cmd(args: argparse.Namespace) -> int:
    from .data import build_items, save_items
    from .run import TestSplitUsed, run

    if args.prepare:
        for split in ("testmini", "test"):
            path = save_items(build_items(args.prepare, split), default_dir() / f"items_{split}.jsonl")
            print(f"{split}: {path}")
        return 0
    if not args.split:
        raise SystemExit("--split 이 필요합니다")
    if args.sample and args.split == "test":
        raise SystemExit("--sample 은 testmini 에서만 쓴다(test 는 전체 1회)")
    items = args.items or default_dir() / f"items_{args.split}.jsonl"
    out = args.out or default_dir() / "results"
    if args.report:
        from .report import report_table
        print(report_table(out, args.split, items_path=items, raw_dir=default_dir() / "raw"))
        return 0
    try:
        rep = run(args.split, args.mode, items_path=items, out_dir=out, send=args.send, sample=args.sample,
                  batch=not args.no_batch)
    except TestSplitUsed as e:
        print(f"거부: {e}")
        return 2
    if rep.get("dry_run"):
        print(f"dry-run {args.split}/{args.mode}: 요청 {rep['requests']} (캐시 {rep['already_cached']}, "
              f"보낼 것 {rep['to_send']}), 모델 {rep['model']}, 어림 입력 {rep['input_tokens_est']:,} · "
              f"출력 {rep['output_tokens_est']:,} 토큰, 비용 어림 Batch ${rep['cost_usd_est_batch']} "
              f"(동기 ${rep['cost_usd_est_sync']}). 보내려면 --send")
        return 0
    s = rep["score"]
    print(json.dumps({"split": rep["split"], "mode": rep["mode"], "accuracy": s["accuracy"],
                      "ci95": s["accuracy_ci95"], "undetermined_rate": s["undetermined_rate"],
                      "by_subset": {k: v["accuracy"] for k, v in s["by_subset"].items()},
                      "spend_usd": rep["spend_usd"]}, ensure_ascii=False))
    return 0

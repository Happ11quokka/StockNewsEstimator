"""`xcheck gold build --split ...` / `xcheck gold agree --split dev|train`.

build 는 엔진을 돌리지 않으므로 테스트 분할이어도 테스트 접근(runs/test_access.jsonl)이 아니다.
출력은 집계만 찍는다(주장별 내용은 파일에만).
"""
from __future__ import annotations

import argparse
import json

SPLITS = ("dev", "train", "test", "live")


def add_parser(sub) -> None:
    p = sub.add_parser("gold", help="규칙 기반 숫자 정답(LLM 없음) 만들기·judge 라벨과 일치도")
    gsub = p.add_subparsers(dest="gold_command", required=True)
    b = gsub.add_parser("build", help="DATA_DIR/gold/<split>.jsonl + summary")
    b.add_argument("--split", choices=(*SPLITS, "all"), required=True)
    b.set_defaults(func=run_build)
    a = gsub.add_parser("agree", help="정답 ↔ Claude judge(run1) 숫자 라벨 혼동표(dev·train 만)")
    a.add_argument("--split", choices=("dev", "train"), required=True)
    a.set_defaults(func=run_agree)


def run_build(args: argparse.Namespace) -> int:
    from .build import build_split

    for split in SPLITS if args.split == "all" else (args.split,):
        s = build_split(split)
        print(json.dumps({k: s[k] for k in ("split", "articles", "expressions", "out_of_scope", "claims", "labels",
                                            "unknown_rate", "unknown_reasons")}, ensure_ascii=False))
    return 0


def run_agree(args: argparse.Namespace) -> int:
    from .build import agreement_split, agreement_table

    a = agreement_split(args.split)
    print(agreement_table(a))
    print(json.dumps({k: a[k] for k in ("matched_pairs", "label_agreement", "both_decided_pairs",
                                        "both_decided_agreement", "types", "disagreements")},
                     ensure_ascii=False, indent=1))
    return 0

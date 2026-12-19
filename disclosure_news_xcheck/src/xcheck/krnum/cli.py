"""`xcheck krnum fetch | build | grade`. 네트워크는 fetch 만 쓴다."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def add_parser(sub) -> None:
    p = sub.add_parser("krnum", help="한국판 수치 문항 만들기·규칙 채점(LLM 없음)")
    ksub = p.add_subparsers(dest="krnum_command", required=True)
    f = ksub.add_parser("fetch", help="OpenDART 공식 수치 스냅샷 새로 받기(약 250회 호출)")
    f.set_defaults(func=run_fetch)
    b = ksub.add_parser("build", help="스냅샷 → questions.jsonl, gold.jsonl, selection.json(오프라인)")
    b.set_defaults(func=run_build)
    g = ksub.add_parser("grade", help="답안 JSONL(id, answer) 채점(오프라인)")
    g.add_argument("--answers", type=Path, required=True)
    g.add_argument("--out", type=Path, help="문항별 결과까지 담은 JSON")
    g.set_defaults(func=run_grade)


def run_fetch(args: argparse.Namespace) -> int:
    from xcheck import config  # noqa: F401  (.env 읽기)
    from xcheck.dart_api.client import DartClient
    from xcheck.fsutil import atomic_write_text

    from .data import DATA_DIR
    from .fetch import dump_snapshot, fetch_snapshot

    key = os.environ.get("DART_API_KEY")
    if not key:
        raise SystemExit("DART_API_KEY 가 없습니다")
    text = dump_snapshot(fetch_snapshot(DartClient(key)))
    if key in text:
        raise SystemExit("스냅샷에 인증키가 섞여 저장하지 않았습니다")
    atomic_write_text(DATA_DIR / "snapshot.json", text)
    return 0


def run_build(args: argparse.Namespace) -> int:
    from .data import load_snapshot, write_set
    from .gold import build

    questions, golds, selection = build(load_snapshot())
    write_set(questions, golds, selection)
    for t in selection["templates"]:
        print(f"{t['template']:<20}{len(t['picked'])}문항, 제외 {len(t['dropped'])}")
    print(f"모두 {selection['total']}문항")
    return 0


def run_grade(args: argparse.Namespace) -> int:
    from .data import load_answers, load_gold, load_questions
    from .grade import grade_all, summarize

    summary = summarize(load_questions(), grade_all(load_gold(), load_answers(args.answers)))
    if args.out:
        args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, ensure_ascii=False, indent=1))
    return 0

"""문항 세트 파일 읽기·쓰기. 문항과 정답은 다른 파일이라 문항 파일만 에이전트 쪽에 넘길 수 있다."""
from __future__ import annotations

import json
from pathlib import Path

from xcheck import config
from xcheck.fsutil import atomic_write_text

DATA_DIR = config.ROOT / "benchmarks/kr_numeric"


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_questions(folder: Path = DATA_DIR) -> list[dict]:
    return _jsonl(folder / "questions.jsonl")


def load_gold(folder: Path = DATA_DIR) -> list[dict]:
    return _jsonl(folder / "gold.jsonl")


def load_snapshot(folder: Path = DATA_DIR) -> dict:
    return json.loads((folder / "snapshot.json").read_text(encoding="utf-8"))


def load_answers(path: Path) -> dict[str, str | None]:
    """답안 JSONL(줄마다 id, answer). 같은 ID 가 두 번 나오면 오류다."""
    out: dict[str, str | None] = {}
    for row in _jsonl(path):
        if row["id"] in out:
            raise ValueError(f"답안에 같은 ID 가 두 번 있음: {row['id']}")
        out[row["id"]] = row.get("answer")
    return out


def write_set(questions: list[dict], golds: list[dict], selection: dict, folder: Path = DATA_DIR) -> None:
    for name, rows in (("questions.jsonl", questions), ("gold.jsonl", golds)):
        atomic_write_text(folder / name, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    atomic_write_text(folder / "selection.json", json.dumps(selection, ensure_ascii=False, indent=1) + "\n")

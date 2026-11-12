"""실험 로그: runs/experiments.jsonl 에 실행마다 한 줄.

한 줄 형식(키 순서 고정)
  ts        UTC ISO 시각
  run_id    실행 ID(상세 파일 이름과 같음)
  split     평가 분할
  commit    {"sha": HEAD, "dirty": 추적 파일에 커밋 안 한 변경이 있는가}
  config    설정: 모델, 라벨 파일(run 번호·SHA-256), manifest SHA-256, few-shot 사건, 메모
  metrics   요약 지표(혼동행렬·라벨별 지표 포함; 주장 span 같은 기사 원문은 넣지 않는다)

기사 원문 조각이 든 주장별 짝 목록은 runs/eval/<run_id>.json(커밋하지 않음)에 따로 쓴다.
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from xcheck import config


def default_log_path() -> Path:
    return config.ROOT / "runs" / "experiments.jsonl"


def default_out_dir() -> Path:
    return config.ROOT / "runs" / "eval"


def git_commit(root: Path = config.ROOT) -> dict:
    def git(*args):
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False).stdout.strip()
    sha = git("rev-parse", "HEAD") or None
    return {"sha": sha, "dirty": bool(git("status", "--porcelain", "--untracked-files=no")) if sha else None}


def append(path: Path, *, run_id: str, split: str, config: dict, metrics: dict) -> dict:
    line = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "run_id": run_id, "split": split,
            "commit": git_commit(), "config": config, "metrics": metrics}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return line

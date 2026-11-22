"""테스트 분할 접근 관문: 최대 2회, 접근마다 시각·커밋·manifest·목적을 커밋 대상 로그에 남긴다.

로그 runs/test_access.jsonl(커밋 대상, 덧붙이기만). 한 줄 = 사건 하나:
  {"kind": "access", "n", "ts", "split", "commit": {sha, dirty}, "manifest_sha256", "purpose", "events"}
  {"kind": "result", "n", "ts", "run_id", "gate": {...}}   ← 실행이 끝까지 갔을 때만
접근 횟수 = kind=="access" 줄 수.

언제 1회로 세나(접근 소모 규칙)
- 관문 검사(run_eval 실행 전 검사 단계)에서는 남은 횟수·목적·로그 무결성만 확인하고 기록하지 않는다.
- 라벨 파일 확인·사건 로드가 끝나고 **verify 를 처음 부르기 직전**에 access 줄을 쓴다(= 1회 소모).
  그래서 dry-run, 실행 전 거부(manifest·few-shot·라벨 없음 등), 그 사이 오류는 횟수를 쓰지 않는다.
- verify 를 시작한 뒤 도중에 죽은 실행도 1회로 센다(테스트 기사 예측을 이미 일부 봤을 수 있으므로).
  이때는 result 줄이 없어 로그에서 "끝나지 않은 접근"으로 보인다.

덧붙이기만 검사: 로그 파일이 git 에 커밋돼 있으면 HEAD 의 내용이 지금 파일의 앞부분과 같아야 한다
(줄을 지우거나 고친 흔적이 있으면 TestAccessTampered 로 거부).
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from xcheck import config

from .run import EvalRefused

MAX_TEST_ACCESSES = 2


class TestAccessDenied(EvalRefused):
    """테스트 분할 접근 거부(횟수 소진, 목적 없음)."""
    __test__ = False


class TestAccessTampered(TestAccessDenied):
    """커밋된 접근 기록이 지워지거나 고쳐졌다."""


def default_access_log_path() -> Path:
    return config.ROOT / "runs" / "test_access.jsonl"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_log(path: Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def _committed_content(path: Path) -> Optional[str]:
    """git HEAD 에 커밋된 로그 내용. git 밖이거나 추적하지 않는 파일이면 None."""
    path = Path(path).resolve()
    if not path.parent.exists():
        return None

    def git(*args):
        return subprocess.run(["git", *args], cwd=path.parent, capture_output=True, text=True, check=False)

    top = git("rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return None
    rel = path.relative_to(Path(top.stdout.strip()).resolve()).as_posix()
    shown = git("show", f"HEAD:{rel}")
    return shown.stdout if shown.returncode == 0 else None


class _Ticket:
    """관문을 통과한 실행 하나. start() = 1회 소모(verify 직전), done(report) = 결과 줄."""

    def __init__(self, access: "TestAccess", split: str, info: dict):
        self.access, self.split, self.info, self.n = access, split, info, None

    def start(self) -> int:
        self.access.check(self.info.get("purpose", ""))  # 검사와 기록 사이에 다른 실행이 끼었을 때 대비
        self.n = self.access.used() + 1
        self.access._append({"kind": "access", "n": self.n, "ts": _now(), "split": self.split,
                             "commit": self.info.get("commit"), "manifest_sha256": self.info.get("manifest_sha256"),
                             "purpose": self.info.get("purpose", ""), "events": self.info.get("events"),
                             **{k: self.info[k] for k in ("metamorphic_cases", "metamorphic_cases_sha256")
                                if k in self.info}})
        return self.n

    def done(self, report: dict) -> None:
        if self.n is not None:
            self.access._append({"kind": "result", "n": self.n, "ts": _now(), "run_id": report.get("run_id"),
                                 "gate": report.get("gate")})


class TestAccess:
    """run_eval(guard=...) 에 넘기는 테스트 분할 관문."""
    __test__ = False

    def __init__(self, path: Optional[Path] = None, limit: int = MAX_TEST_ACCESSES):
        self.path = Path(path or default_access_log_path())
        self.limit = limit

    def entries(self) -> list[dict]:
        return [r for r in read_log(self.path) if r.get("kind") == "access"]

    def used(self) -> int:
        return len(self.entries())

    def check(self, purpose: str) -> None:
        self._check_append_only()
        if not (purpose or "").strip():
            raise TestAccessDenied("테스트 분할 평가에는 목적(purpose, 예: '중간 점검', '최종')이 필요하다.")
        past = self.entries()
        if len(past) >= self.limit:
            seen = "; ".join(f"{a['n']}회차 {a['ts']} {(a.get('commit') or {}).get('sha', '')[:8]} "
                             f"'{a.get('purpose', '')}'" for a in past)
            raise TestAccessDenied(f"테스트 분할은 최대 {self.limit}회만 평가할 수 있다(이미 {len(past)}회: {seen}). "
                                   f"기록: {self.path}")

    def __call__(self, split: str, info: dict) -> _Ticket:
        self.check(info.get("purpose", ""))
        return _Ticket(self, split, info)

    def _check_append_only(self) -> None:
        committed = _committed_content(self.path)
        if committed is None:
            return
        current = self.path.read_text(encoding="utf-8") if self.path.exists() else ""
        if not current.startswith(committed):
            raise TestAccessTampered(f"커밋된 테스트 접근 기록({self.path})의 줄이 지워지거나 고쳐졌다. "
                                     f"기록은 덧붙이기만 한다(git 이력으로 되돌린 뒤 다시 실행).")

    def _append(self, row: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

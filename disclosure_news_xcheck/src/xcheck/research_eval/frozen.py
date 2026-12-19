"""설정 고정과 실험 폴더.

설정은 두 부분이고 해시도 따로다: 실행(run: 문항, 프롬프트, 모델, 도구, 상한, 코드)과 채점(grade: 정답, 채점 프롬프트와 규칙).
결과는 해시 이름의 폴더에 저장하므로 설정이 다른 결과가 섞이지 않는다. 고정한 것과 지금 코드가 다르면 실행하지 않는다.

    <실험 폴더>/frozen.json                          지금 설정과 앞선 설정들
                dart_2026.sqlite                    고정할 때 복사한 공시 DB(대조 엔진이 쓴다)
                ledger.sqlite                       총액 장부(설정이 바뀌어도 하나)
                runs/<실행 해시>/<세트>/<문항>.<방식>/  result.json, grade-<채점 해시>.json, attempt-N/
"""
from __future__ import annotations

import fcntl
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from typing import Iterator

from xcheck import config
from xcheck.fsutil import atomic_write_text
from xcheck.llm import FALLBACK_BETA, FALLBACK_MODELS, PRICES, model_for
from xcheck.research import CAP_USD, MODES, SYNTHESIS_USD, TIME_LIMIT_S, agent, centralized, core, synthesis, types

from . import grading
from .kits import US_LIMITS, describe_toolsets
from .ledger import Ledger
from .schedule import ORDER_SEED, Task, schedule
from .sets import Bench, sha256

SRC = config.ROOT / "src" / "xcheck"
# 조사나 채점 결과를 바꿀 수 있는 코드. 주석만 바꿔도 해시가 바뀐다(모르고 섞는 것보다 낫다)
# 실행이 닿는 모듈이 빠지면 tests/test_research_eval.py 의 시험이 깨진다
RUN_SOURCES = ("research/*.py", "verify/*.py", "dart_api/*.py", "llm.py", "news_api.py", "timeutil.py", "fsutil.py", "config.py", "paths.py",
               "krnum/data.py", "research_eval/kits.py", "research_eval/runner.py", "research_eval/schedule.py", "research_eval/sets.py", "research_eval/financebench.py")
GRADE_SOURCES = ("research_eval/grading.py", "research_eval/fb_rubric.py", "krnum/grade.py")
NOT_USED = ("cli.py",)  # 명령줄은 실행에 쓰이지 않는다


class FrozenError(RuntimeError):
    """고정한 설정과 맞지 않아 진행할 수 없다."""


def digest(value) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True))


def _sources(patterns: tuple[str, ...]) -> dict[str, str]:
    files = sorted({p for pattern in patterns for p in SRC.glob(pattern) if p.name not in NOT_USED})
    return {p.relative_to(SRC).as_posix(): sha256(p.read_bytes()) for p in files}


def compute(bench: Bench, db_sha256: str | None) -> dict:
    """지금 코드와 환경의 설정. run_id 와 grade_id 는 각 부분의 해시다."""
    model = agent.model()
    run = {
        "questions": {**{k: v for k, v in bench.hashes.items() if not k.endswith("_gold") and k != "fb_corpus"},
                      "pilot": digest(bench.pilot), "order": digest([vars(t) for t in schedule(bench.ids, bench.pilot)]),
                      "order_seed": ORDER_SEED,
                      "tasks": digest({f"{s}/{i.id}": core.task_text(i.question, i.company, i.as_of)
                                       for s, rows in bench.items.items() for i in rows}),
                      "as_of": {s: sorted({i.as_of.isoformat() for i in rows}) for s, rows in bench.items.items()}},
        "prompts": {k: digest(v) for k, v in {
            "조사": agent.INVESTIGATE, "마지막 호출": agent.LAST_CALL, "계획": centralized.PLAN_SYSTEM, "역할 범위": centralized.SCOPES,
            "점검": centralized.REVIEW_SYSTEM, "종합": synthesis.SYSTEM, "보고서 형식": types.Report.model_json_schema()}.items()},
        "models": {"research": model, "fallback": list(FALLBACK_MODELS.get(model, ())), "engine": model_for("extract"),
                   "beta": FALLBACK_BETA},
        "tools": {name: digest(spec) for name, spec in describe_toolsets(bench.items).items()},
        "limits": {"modes": list(MODES), "run_cap_usd": CAP_USD, "synthesis_usd": SYNTHESIS_USD, "time_limit_s": TIME_LIMIT_S,
                   "max_calls": agent.MAX_CALLS, "max_tool_calls": agent.MAX_TOOL_CALLS, "max_tokens": agent.MAX_TOKENS,
                   "plan_max_tokens": centralized.PLAN_MAX_TOKENS, "review_max_tokens": centralized.REVIEW_MAX_TOKENS,
                   "synthesis_max_tokens": synthesis.MAX_TOKENS, "keep_usd": centralized.KEEP_USD,
                   "follow_up_usd": centralized.FOLLOW_UP_USD, "follow_up_extra_usd": centralized.FOLLOW_UP_EXTRA_USD, **US_LIMITS},
        "data": {"dart_db": db_sha256} if db_sha256 else {"fb_corpus": bench.hashes["fb_corpus"]},
        "packages": {p: version(p) for p in ("anthropic", "httpx", "pydantic")},
        "sources": _sources(RUN_SOURCES),
    }
    grade = {
        "gold": {s: bench.hashes.get(f"{s}_gold") or bench.hashes[s] for s in bench.items},
        "us_grader": {"model": grading.MODEL, "fallback": list(FALLBACK_MODELS[grading.MODEL]), "effort": grading.EFFORT,
                      "max_tokens": grading.MAX_TOKENS, "cap_usd": grading.CAP_USD, "prompt": digest(grading.SYSTEM),
                      "schema": digest(grading.Verdicts.model_json_schema())},
        "rules": dict(grading.RULES),
        "sources": _sources(GRADE_SOURCES),
    }
    return {"run_id": digest(run)[:12], "grade_id": digest(grade)[:12], "run": run, "grade": grade}


def differences(a: dict, b: dict, path: str = "") -> list[str]:
    """두 설정에서 다른 항목의 이름."""
    if not (isinstance(a, dict) and isinstance(b, dict)):
        return [] if a == b else [path]
    return [x for k in sorted(a.keys() | b.keys()) for x in differences(a.get(k), b.get(k), f"{path}.{k}" if path else k)]


class Experiment:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.us_path = self.folder / "us_public.csv"
        self.db_path = self.folder / "dart_2026.sqlite"
        self._frozen = self.folder / "frozen.json"

    @property
    def ledger(self) -> Ledger:
        return Ledger(self.folder / "ledger.sqlite")

    @contextmanager
    def lock(self) -> Iterator[None]:
        """한 번에 한 실행만. 두 프로세스가 같은 문항을 함께 돌면 비용이 두 번 든다."""
        self.folder.mkdir(parents=True, exist_ok=True)
        with (self.folder / ".lock").open("w") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise FrozenError("이 실험 폴더에서 다른 실행이 돌고 있습니다") from None
            yield

    # ---------- 설정 ----------

    def db_sha256(self) -> str:
        if not self.db_path.exists():
            raise FrozenError("고정한 공시 DB 가 없습니다. `xcheck research-eval freeze` 를 먼저 하세요")
        return sha256(self.db_path.read_bytes())

    def _db_hash(self, bench: Bench) -> str | None:
        return self.db_sha256() if "kr" in bench.items else None  # 공시 DB 는 한국 문항만 쓴다

    def frozen(self) -> dict | None:
        """지금 쓰는 고정 설정. 없으면 None."""
        return json.loads(self._frozen.read_text(encoding="utf-8"))[-1] if self._frozen.exists() else None

    def freeze(self, bench: Bench, *, source_db: Path, at: datetime, new_config: bool = False) -> dict:
        """지금 설정을 고정한다. 결과가 이미 있는데 설정이 다르면 new_config 없이는 거부한다."""
        if "kr" in bench.items and not self.db_path.exists():
            if not source_db.exists():
                raise FrozenError(f"공시 DB 가 없습니다({source_db.name}). 대조 엔진 도구가 쓰므로 먼저 받아야 합니다")
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self.db_path.with_suffix(".tmp")
            tmp.unlink(missing_ok=True)
            with closing(sqlite3.connect(f"{source_db.resolve().as_uri()}?mode=ro", uri=True)) as a, closing(sqlite3.connect(tmp)) as b:
                a.backup(b)
            tmp.replace(self.db_path)
        now, before = compute(bench, self._db_hash(bench)), self.frozen()
        if before and (before["run_id"], before["grade_id"]) == (now["run_id"], now["grade_id"]):
            return before
        if before and any((self.folder / "runs").glob("*/*/*/result.json")) and not new_config:
            raise FrozenError("이미 실행한 결과가 있는데 설정이 바뀌었습니다: " + ", ".join(differences(before, now))
                              + "\n새 설정으로 시작하려면 --new-config (시범 문항은 본 결과에서 빠지고 따로 보고됩니다)")
        history = json.loads(self._frozen.read_text(encoding="utf-8")) if before else []
        row = {**now, "frozen_at": at.isoformat(timespec="seconds")}
        atomic_write_text(self._frozen, json.dumps([*history, row], ensure_ascii=False, indent=1) + "\n")
        return row

    def check(self, bench: Bench) -> dict:
        """고정한 설정. 지금 코드·환경과 다르면 FrozenError."""
        before = self.frozen()
        if before is None:
            raise FrozenError("설정을 고정하지 않았습니다. `xcheck research-eval freeze` 를 먼저 하세요")
        now = compute(bench, self._db_hash(bench))
        if changed := [d for part in ("run", "grade") for d in differences(before[part], now[part], part)]:
            raise FrozenError("고정한 설정과 지금이 다릅니다: " + ", ".join(changed))
        return before

    # ---------- 결과 ----------

    def task_dir(self, run_id: str, t: Task) -> Path:
        return self.folder / "runs" / run_id / t.set / f"{t.id}.{t.mode}"

    def finished(self, run_id: str, grade_id: str | None) -> Iterator[tuple[dict, dict | None]]:
        """이 설정으로 끝난 모든 실행의 (result.json, 채점). 채점하지 않았으면 None."""
        for f in sorted((self.folder / "runs").glob(f"{run_id}/*/*/result.json")):
            yield self._read(f), self._read(f.parent / f"grade-{grade_id}.json")

    @staticmethod
    def _read(path: Path) -> dict | None:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def result(self, run_id: str, t: Task) -> dict | None:
        return self._read(self.task_dir(run_id, t) / "result.json")

    def grade(self, run_id: str, grade_id: str, t: Task) -> dict | None:
        return self._read(self.task_dir(run_id, t) / f"grade-{grade_id}.json")

    def other_configs(self, tasks: list[Task], run_id: str, grade_id: str) -> list[tuple[str, str]]:
        """tasks 의 결과가 있는 다른 설정들 (실행 해시, 채점 해시)."""
        found = {(f.parent.parent.parent.name, f.stem.removeprefix("grade-")) for t in tasks
                 for f in (self.folder / "runs").glob(f"*/{t.set}/{t.id}.{t.mode}/grade-*.json")}
        return sorted(found - {(run_id, grade_id)})

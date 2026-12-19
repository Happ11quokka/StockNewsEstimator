"""실행과 채점. 문항·방식 하나마다 결과 파일 하나를 남기고, 파일이 있으면 다시 부르지 않는다.

- 시작 전에 조사 상한($1)과 채점 상한을 함께 총액 장부에 잡는다. 잡지 못하면 거기서 멈춘다.
- 실패와 상한 도달도 끝난 실행이다. 다시 돌리지 않는다(한쪽만 기회를 더 얻지 않게).
- 끝난 것으로 치지 않는 경우는 셋뿐이다: 프로세스가 죽음, 계정·키·한도 문제, 첫 호출부터 응답이 하나도 없음. 앞의 둘은 조사
  품질과 상관없고 이어지는 실행도 모두 망치므로, 시도 기록과 비용만 남기고 전체를 멈춘다. 마지막 것은 세 번째 시도부터 실패로 센다.
- 화면에는 비용, 시간, 종료 이유만 쓴다. 정답 여부는 결과표(results)를 열 때까지 보이지 않는다.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Mapping, Sequence

from xcheck.fsutil import atomic_write_text
from xcheck.llm import LLM
from xcheck.research import CAP_USD, Budget, Report, ResearchResult, StageError, research
from xcheck.timeutil import now_kst

from . import grading
from .frozen import Experiment
from .kits import Kit
from .schedule import Task
from .sets import Bench, Item

MAX_SILENT = 3  # 응답이 하나도 없던 실행을 실패로 세기까지의 시도 수
SILENT = "첫 호출부터 응답이 없음"
# 사용 한도 문구는 공식 문서(platform.claude.com/docs/en/api/rate-limits)의 셋: 직접 정한 조직 한도와 워크스페이스 한도(400),
# 등급의 월 한도(429). 402 billing_error 는 같은 문서의 errors 쪽. "credit balance" 는 공식 문서에서 문구를 확인하지 못했다
_ACCOUNT = re.compile(r"AuthenticationError|PermissionDeniedError|credit balance|billing_error"
                      r"|reached your (?:specified )?(?:workspace )?API usage limits", re.I)


class Stopped(RuntimeError):
    """이어서 해도 안 되는 문제. 고친 뒤 같은 명령으로 이어 간다."""


@dataclass
class Outcome:
    ran: int = 0
    graded: int = 0
    ungraded: list[str] = field(default_factory=list)  # 채점 호출이 실패한 실행. 다음에 다시 채점한다
    stopped: str = ""  # 다 하지 못하고 멈춘 이유


@dataclass
class _Runner:
    exp: Experiment
    frozen: dict
    bench: Bench
    kits: Mapping[str, Kit]
    cap_usd: float
    client: Any
    clock: Callable[[], datetime]
    sleep: Callable[[float], None]
    log: Callable[[str], None]
    commit: dict | None

    def __post_init__(self):
        self.ledger = self.exp.ledger
        self.items: dict[tuple[str, str], Item] = {(s, i.id): i for s, rows in self.bench.items.items() for i in rows}
        self._gold: dict[str, dict] = {}

    def research(self, t: Task, entry: int) -> None:
        """조사 하나. 끝난 실행이면 result.json 을 쓴다. 끝난 것으로 칠 수 없으면 시도 기록만 남기고 Stopped."""
        item, folder = self.items[t.set, t.id], self.exp.task_dir(self.frozen["run_id"], t)
        attempt = len(list(folder.glob("attempt-*"))) + 1
        here = folder / f"attempt-{attempt}"
        silent_before = sum(SILENT in f.read_text(encoding="utf-8") for f in folder.glob("attempt-*/result.json"))
        here.mkdir(parents=True)
        budget = Budget(CAP_USD)
        try:
            llm = LLM(here / "llm_cache", here / "llm_calls.jsonl", _client=self.client)
            session = self.kits[t.set].open(item, llm, here)
            r = research(item.question, session.company, item.as_of, t.mode, deps=session.deps, budget=budget)
            problem = _problem(r, session.fatal)
            if not problem and not r.calls and r.report is None and silent_before < MAX_SILENT - 1:
                problem = f"{SILENT}({r.error.message if r.error else r.stop_reason})"
            row = {"set": t.set, "id": t.id, "mode": t.mode, "stage": t.stage, "first": t.first, "attempt": attempt,
                   "run_id": self.frozen["run_id"], "commit": self.commit, "tavily_credits": session.credits(),
                   "blocked": session.blocked(), **({"discarded": problem} if problem else {}), "result": r.to_json()}
            atomic_write_text((here if problem else folder) / "result.json", json.dumps(row, ensure_ascii=False, indent=1))
        finally:
            spent = budget.spent_usd
            self.ledger.settle(entry, spent, max(0.0, budget.committed_usd - spent))
            shutil.rmtree(here / "work", ignore_errors=True)
        if problem:
            raise Stopped(problem)
        self.log(f"  ${r.cost_usd:.3f}" + (f"(+확인 못 한 ${r.unconfirmed_usd:.3f})" if r.unconfirmed_usd else "")
                 + f" · {r.seconds:.0f}초 · {r.stop_reason}" + ("" if r.report else " · 보고서 없음"))

    def grade(self, t: Task, entry: int | None) -> str:
        """저장한 보고서를 채점한다. 정답은 여기서 처음 읽는다. 채점하지 못하면 이유를 돌려준다."""
        folder = self.exp.task_dir(self.frozen["run_id"], t)
        if t.set not in self._gold:
            self._gold[t.set] = self.bench.gold(t.set)
        gold = self._gold[t.set][t.id]
        saved = self.exp.result(self.frozen["run_id"], t)["result"]["report"]
        text = grading.answer_text(Report.model_validate(saved)) if saved else None
        budget, error = Budget(grading.CAP_USD, 0.0), ""
        try:
            if text is None:
                grade = grading.no_report(t.set, gold)
            elif t.set == "kr":
                grade = grading.grade_kr(gold, text)
            else:
                llm = LLM(folder / "llm_cache", folder / "grade_calls.jsonl", _client=self.client)
                grade = grading.grade_us(llm, budget, self.clock, self.sleep, self.items[t.set, t.id].question, gold, text)
            row = {"grade_id": self.frozen["grade_id"], "at": self.clock().isoformat(timespec="seconds"), "text": text,
                   "cost_usd": round(budget.spent_usd, 6), **grade}
            atomic_write_text(folder / f"grade-{self.frozen['grade_id']}.json", json.dumps(row, ensure_ascii=False, indent=1))
        except StageError as e:
            error = e.message
        finally:
            if entry is not None:
                spent = budget.spent_usd
                self.ledger.settle(entry, spent, max(0.0, budget.committed_usd - spent))
        return error


def _problem(r: ResearchResult, fatal: list[str]) -> str:
    """실행을 버리고 전체를 멈춰야 하는 이유. 조사 품질과 상관없는 계정·키·한도 문제만 본다."""
    if fatal:
        return "자료 서비스의 키나 한도 문제: " + ", ".join(sorted(set(fatal)))
    texts = [r.error.message if r.error else "", *(f.reason for f in r.findings), r.review.reason if r.review else ""]
    return next((f"LLM 계정 문제: {x[:200]}" for x in texts if _ACCOUNT.search(x)), "")


def run(exp: Experiment, bench: Bench, tasks: Sequence[Task], kits: Mapping[str, Kit], *, cap_usd: float, client: Any = None,
        clock: Callable[[], datetime] = now_kst, sleep: Callable[[float], None] = time.sleep,
        log: Callable[[str], None] = print, commit: dict | None = None) -> Outcome:
    """tasks 를 차례로 실행하고 채점한다. 끝난 것은 건너뛴다. 설정이 고정한 것과 다르면 시작하지 않는다(FrozenError)."""
    out = Outcome()
    with exp.lock():
        frozen = exp.check(bench)
        runner = _Runner(exp, frozen, bench, kits, cap_usd, client, clock, sleep, log, commit)
        if n := runner.ledger.recover():
            log(f"정산하지 못한 예약 {n}건을 확인 못 한 비용으로 남겼습니다")
        for n, t in enumerate(tasks, 1):
            have = exp.result(frozen["run_id"], t)
            if have and exp.grade(frozen["run_id"], frozen["grade_id"], t):
                continue
            key = f"{frozen['run_id']}/{t.set}/{t.id}.{t.mode}"
            wants = [] if have else [("조사", key, CAP_USD)]
            paid = t.set == "us" and not (have and have["result"]["report"] is None)
            wants += [("채점", key, grading.CAP_USD)] if paid else []
            entries = runner.ledger.reserve(cap_usd, wants)
            if entries is None:
                out.stopped = (f"총액 상한 ${cap_usd:.2f} 안에서 더 시작할 수 없습니다(지금까지 ${runner.ledger.used():.2f}, "
                               f"다음 실행의 최대 ${sum(w[2] for w in wants):.2f})")
                break
            by_kind = {w[0]: e for w, e in zip(wants, entries)}
            log(f"[{n}/{len(tasks)}] {t.id} {t.mode}" + (" (채점만)" if have else ""))
            try:
                if not have:
                    runner.research(t, by_kind["조사"])
                    out.ran += 1
                error = runner.grade(t, by_kind.get("채점"))
            except Stopped as e:
                out.stopped = str(e)
                break
            finally:  # 여기까지 오지 못한 채점 예약은 쓰지 않은 것이다. 이미 정산했으면 바뀌지 않는다
                if "채점" in by_kind:
                    runner.ledger.settle(by_kind["채점"], 0.0)
            if error:
                out.ungraded.append(key)
                log(f"  채점하지 못함: {error}")
                if _ACCOUNT.search(error):
                    out.stopped = f"LLM 계정 문제: {error[:200]}"
                    break
            else:
                out.graded += 1
    return out

"""비용 장부: 실시간 분석(과 챗봇)의 LLM 비용을 KST 날짜별로 누적해 하루 상한·질문당 상한을 지킨다.

장부(데이터 폴더 live/cost_ledger.sqlite, 볼륨이라 재배포해도 남는다)
- spend(day, at, kind, cost_usd, note): 기록 한 줄. day 는 KST 날짜라 KST 자정에 하루 사용액이 0 에서 시작한다.
- 시계(clock)를 주입한다. 테스트는 고정 시계로 날짜 바뀜을 확인한다.

쓰는 쪽
- 기업 분석: QuestionBudget(장부, 기사당 예상 비용).allow(기사) 를 판정 전에, charge(실제 비용) 를 판정 뒤에 부른다.
  허락 조건: 이번 질문 사용액 + 예상 ≤ 질문당 상한, 그리고 오늘 남은 금액 ≥ 예상.
- 챗봇(티켓 08): 부르기 전에 ledger.remaining() 을 보고, 부른 뒤 ledger.record(cost, kind="chat").
- 상태 응답: ledger.status() → {date, spent_usd, remaining_usd, daily_cap_usd, question_cap_usd}.

기사 1건 예상 비용: LLM 호출 로그(xcheck.llm, jsonl)의 최근 엔진 호출(캐시 재생 제외) 비용 합 ÷ 주장 추출 호출 수
(기사 하나에 추출 1회 + 서술 판정 0~1회). 로그에 엔진 호출이 없으면 DEFAULT_ARTICLE_COST_USD.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from xcheck.web.runtime import KST

QUESTION_CAP_USD = 0.30   # 질문 하나(기업 분석 한 번)
DAILY_CAP_USD = 5.0       # KST 하루 전체(분석 + 챗봇)
DEFAULT_ARTICLE_COST_USD = 0.02  # 로그에 엔진 호출이 없을 때 기사 1건 예상 비용
RECENT_LOG_BYTES = 512 * 1024    # 예상 비용은 로그 끝부분(최근 호출)만 본다
ENGINE_PURPOSES = ("extract_claims", "judge_narrative")  # 엔진이 LLM 을 부르는 호출(비용 로그 purpose)
EPS = 1e-9  # 부동소수 오차
DAILY_CAP_NOTICE = "오늘 비용 상한에 닿아 캐시된 판정만 보여 줍니다. 새 판정은 내일 가능합니다."

Clock = Callable[[], datetime]


def ledger_path(data_dir: Path) -> Path:
    return Path(data_dir) / "live" / "cost_ledger.sqlite"


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ[name])
    except (KeyError, ValueError):
        return default


class CostLedger:
    def __init__(self, path: Path, *, daily_cap_usd: float = DAILY_CAP_USD,
                 question_cap_usd: float = QUESTION_CAP_USD, clock: Clock | None = None):
        self.path = Path(path)
        self.daily_cap_usd = daily_cap_usd
        self.question_cap_usd = question_cap_usd
        self.clock = clock or (lambda: datetime.now(KST))
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._con()) as con:
            con.execute("create table if not exists spend(day TEXT NOT NULL, at TEXT NOT NULL, kind TEXT NOT NULL,"
                        " cost_usd REAL NOT NULL, note TEXT)")
            con.execute("create index if not exists spend_day on spend(day)")
            con.commit()

    @classmethod
    def for_data_dir(cls, data_dir: Path, **kw) -> "CostLedger":
        """볼륨의 장부. 상한은 XCHECK_DAILY_CAP_USD / XCHECK_QUESTION_CAP_USD 로 바꿀 수 있다."""
        kw.setdefault("daily_cap_usd", _env_float("XCHECK_DAILY_CAP_USD", DAILY_CAP_USD))
        kw.setdefault("question_cap_usd", _env_float("XCHECK_QUESTION_CAP_USD", QUESTION_CAP_USD))
        return cls(ledger_path(data_dir), **kw)

    def _con(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=30)

    def today(self) -> date:
        now = self.clock()
        return (now.astimezone(KST) if now.tzinfo else now).date()

    def record(self, cost_usd: float, *, kind: str = "analysis", note: str = "") -> None:
        """실제로 쓴 비용을 오늘(KST) 장부에 더한다. 0 이하는 적지 않는다."""
        if not cost_usd or cost_usd <= 0:
            return
        now = self.clock()
        with self._lock, closing(self._con()) as con:
            con.execute("insert into spend values (?,?,?,?,?)",
                        (self.today().isoformat(), now.isoformat(timespec="seconds"), kind, float(cost_usd), note))
            con.commit()

    def spent_today(self) -> float:
        with closing(self._con()) as con:
            (s,) = con.execute("select coalesce(sum(cost_usd), 0) from spend where day=?",
                               (self.today().isoformat(),)).fetchone()
        return float(s)

    def remaining(self) -> float:
        """오늘 남은 금액(0 미만이면 0)."""
        return max(0.0, self.daily_cap_usd - self.spent_today())

    def status(self) -> dict:
        spent = self.spent_today()
        return {"date": self.today().isoformat(), "spent_usd": round(spent, 6),
                "remaining_usd": round(max(0.0, self.daily_cap_usd - spent), 6),
                "daily_cap_usd": self.daily_cap_usd, "question_cap_usd": self.question_cap_usd}


def estimate_article_cost(log_path: Path | None, default: float = DEFAULT_ARTICLE_COST_USD) -> float:
    """최근 엔진 호출로 본 기사 1건 예상 비용(USD)."""
    if log_path is None or not Path(log_path).exists():
        return default
    p = Path(log_path)
    with p.open("rb") as f:
        size = p.stat().st_size
        f.seek(max(0, size - RECENT_LOG_BYTES))
        data = f.read()
    if size > RECENT_LOG_BYTES:
        data = data.split(b"\n", 1)[-1]  # 잘린 첫 줄 버림
    total, articles = 0.0, 0
    for line in data.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("purpose") not in ENGINE_PURPOSES or rec.get("cached"):
            continue
        total += rec.get("cost_usd", 0.0) or 0.0
        articles += rec["purpose"] == "extract_claims"
    return total / articles if articles and total > 0 else default


class QuestionBudget:
    """질문 하나의 예산. allow(기사) → 판정해도 되는지, charge(비용) → 실제 비용을 질문·장부에 더한다."""

    def __init__(self, ledger: CostLedger, estimate_usd: float):
        self.ledger = ledger
        self.estimate_usd = estimate_usd
        self.spent_usd = 0.0
        self.daily_cap_reached = False
        self.question_cap_reached = False

    def allow(self, _item=None) -> bool:
        if self.ledger.remaining() + EPS < self.estimate_usd:
            self.daily_cap_reached = True
            return False
        if self.spent_usd + self.estimate_usd > self.ledger.question_cap_usd + EPS:
            self.question_cap_reached = True
            return False
        return True

    def charge(self, cost_usd: float, note: str = "") -> None:
        self.spent_usd += cost_usd
        self.ledger.record(cost_usd, kind="analysis", note=note)

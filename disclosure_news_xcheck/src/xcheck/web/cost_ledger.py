"""비용 장부: 실시간 분석(과 챗봇)의 LLM 비용을 KST 날짜별로 누적해 하루 상한·질문당 상한을 지킨다.

장부(데이터 폴더 live/cost_ledger.sqlite, 볼륨이라 재배포해도 남는다)
- spend(day, at, kind, cost_usd, note): 기록 한 줄. day 는 KST 날짜라 KST 자정에 하루 사용액이 0 에서 시작한다.
- holds(id, day, at_ts, kind, cost_usd, note): 예약. LLM 을 부르기 전에 예상 비용을 잡아 두고(reserve), 부른 뒤
  실제 비용으로 정산한다(settle). 남은 금액 = 상한 - 사용액 - 살아 있는 예약. 확인과 예약을 쓰기 트랜잭션 하나로 해서
  동시에 도는 분석·챗봇(장부 객체가 달라도, 프로세스가 달라도)이 같은 남은 금액을 둘 다 쓰지 못한다.
  정산되지 못한 예약(프로세스가 죽음)은 HOLD_TTL 뒤 무시하고, 다음 예약 때 지운다.
  draw(예약, 비용) 는 쓴 비용을 적으면서 그만큼 예약을 줄인다(도는 동안 사용액과 예약을 겹쳐 세지 않는다).
- leases(id, at_ts, kind, cost_usd, note): 오래 도는 작업(종합 분석)의 예약. 도는 동안 작업이 Lease.renew 로 살아 있음을
  알리며 쓴 만큼 사용액으로 옮긴다. 소식이 LEASE_TTL 동안 없으면(프로세스가 죽음) 무시한다. 날짜와 상관없이 세므로
  KST 자정을 넘겨 도는 작업은 새 날의 남은 금액도 잡는다(그 뒤에 쓴 비용은 새 날에 적힌다).
- 시계(clock)를 주입한다. 테스트는 고정 시계로 날짜 바뀜을 확인한다.

쓰는 쪽
- 기업 분석: QuestionBudget(장부, 기사당 예상 비용).allow(기사) 를 판정 전에, charge(실제 비용) 를 판정 뒤에 부른다.
  허락 조건: 오늘 남은 금액(예약 포함) ≥ 예상이라 예상만큼 예약했고, 이번 질문 사용액 + 예상 ≤ 질문당 상한.
  charge 는 그 예약을 실제 비용으로 정산한다.
- 챗봇(티켓 08): 부르기 전에 답 하나 예상 비용(xcheck.web.app.CHAT_ESTIMATE_USD)을 예약하고(못 하면 거절),
  응답마다 ledger.draw(예약, cost, kind="chat"), 쓴 비용이 예약에 닿으면 도구 루프를 멈추고, 끝나면(실패해도)
  남은 예약을 푼다.
- 종합 분석(xcheck.web.research_jobs): lease = ledger.lease(실행 하나의 상한) → 도는 동안 renew → settle(쓴 금액).
- 상태 응답: ledger.status() → {date, spent_usd, remaining_usd, daily_cap_usd, question_cap_usd}.

기사 1건 예상 비용: LLM 호출 로그(xcheck.llm, jsonl)의 최근 엔진 호출(캐시 재생 제외) 비용 합 ÷ 주장 추출 호출 수
(기사 하나에 추출 1회 + 서술 판정 0~1회). 로그에 엔진 호출이 없으면 DEFAULT_ARTICLE_COST_USD.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from xcheck.timeutil import KST

QUESTION_CAP_USD = 0.30   # 질문 하나(기업 분석 한 번)
DAILY_CAP_USD = 5.0       # KST 하루 전체(분석 + 챗봇)
DEFAULT_ARTICLE_COST_USD = 0.02  # 로그에 엔진 호출이 없을 때 기사 1건 예상 비용
RECENT_LOG_BYTES = 512 * 1024    # 예상 비용은 로그 끝부분(최근 호출)만 본다
ENGINE_PURPOSES = ("extract_claims", "judge_narrative")  # 엔진이 LLM 을 부르는 호출(비용 로그 purpose)
EPS = 1e-9  # 부동소수 오차
HOLD_TTL = timedelta(minutes=30)  # 정산되지 않은 예약이 남은 금액을 잡고 있는 최대 시간
LEASE_TTL = timedelta(minutes=10)  # 소식이 끊긴 작업의 예약이 남은 금액을 잡고 있는 최대 시간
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
            con.execute("create table if not exists holds(id INTEGER PRIMARY KEY, day TEXT NOT NULL, at_ts REAL NOT NULL,"
                        " kind TEXT NOT NULL, cost_usd REAL NOT NULL, note TEXT)")
            con.execute("create table if not exists leases(id TEXT PRIMARY KEY, at_ts REAL NOT NULL,"
                        " kind TEXT NOT NULL, cost_usd REAL NOT NULL, note TEXT)")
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

    def _insert_spend(self, con: sqlite3.Connection, cost_usd: float, kind: str, note: str) -> None:
        if cost_usd and cost_usd > 0:
            con.execute("insert into spend values (?,?,?,?,?)", (self.today().isoformat(),
                        self.clock().isoformat(timespec="seconds"), kind, float(cost_usd), note))

    def record(self, cost_usd: float, *, kind: str = "analysis", note: str = "") -> None:
        """실제로 쓴 비용을 오늘(KST) 장부에 더한다. 0 이하는 적지 않는다."""
        with self._lock, closing(self._con()) as con:
            self._insert_spend(con, cost_usd, kind, note)
            con.commit()

    def _spent(self, con: sqlite3.Connection) -> float:
        (s,) = con.execute("select coalesce(sum(cost_usd), 0) from spend where day=?",
                           (self.today().isoformat(),)).fetchone()
        return float(s)

    def _held(self, con: sqlite3.Connection) -> float:
        (h,) = con.execute("select coalesce(sum(cost_usd), 0) from holds where day=? and at_ts>=?",
                           (self.today().isoformat(), (self.clock() - HOLD_TTL).timestamp())).fetchone()
        (leased,) = con.execute("select coalesce(sum(cost_usd), 0) from leases where at_ts>=?",
                                ((self.clock() - LEASE_TTL).timestamp(),)).fetchone()
        return float(h) + float(leased)

    def _remaining(self, con: sqlite3.Connection, spent: float | None = None) -> float:
        """오늘 남은 금액 = 상한 - 사용액 - 살아 있는 예약(0 미만이면 0). remaining·status·reserve 가 같이 쓴다."""
        spent = self._spent(con) if spent is None else spent
        return max(0.0, self.daily_cap_usd - spent - self._held(con))

    def spent_today(self) -> float:
        with closing(self._con()) as con:
            return self._spent(con)

    def remaining(self) -> float:
        with closing(self._con()) as con:
            return self._remaining(con)

    def reserve(self, amount_usd: float, *, kind: str, note: str = "") -> int | None:
        """오늘 남은 금액이 amount_usd 이상이면 그만큼 예약하고 예약 번호를, 아니면 None. 확인과 예약은 한 트랜잭션."""
        with self._lock, closing(self._con()) as con:
            con.isolation_level = None
            con.execute("begin immediate")
            try:
                # 지난 예약(TTL 이 지났거나 다른 날)은 지운다. 남은 금액 계산에서는 이미 빠져 있다
                con.execute("delete from holds where day<>? or at_ts<?",
                            (self.today().isoformat(), (self.clock() - HOLD_TTL).timestamp()))
                if self._remaining(con) + EPS < amount_usd:
                    con.execute("commit")
                    return None
                cur = con.execute("insert into holds (day, at_ts, kind, cost_usd, note) values (?,?,?,?,?)",
                                  (self.today().isoformat(), self.clock().timestamp(), kind, float(amount_usd), note))
                con.execute("commit")
                return cur.lastrowid
            except BaseException:
                con.execute("rollback")
                raise

    def lease(self, amount_usd: float, *, kind: str, note: str = "") -> "Lease | None":
        """reserve 와 같지만, 부른 쪽이 renew 하는 동안 계속 살아 있는 예약. 남은 금액이 모자라면 None."""
        with self._lock, closing(self._con()) as con:
            con.isolation_level = None
            con.execute("begin immediate")
            try:
                con.execute("delete from leases where at_ts<?", ((self.clock() - LEASE_TTL).timestamp(),))
                lease = None
                if self._remaining(con) + EPS >= amount_usd:
                    lease = Lease(self, uuid.uuid4().hex, float(amount_usd), kind, note)
                    con.execute("insert into leases values (?,?,?,?,?)",
                                (lease.id, self.clock().timestamp(), kind, lease.amount_usd, note))
                con.execute("commit")
                return lease
            except BaseException:
                con.execute("rollback")
                raise

    def _write_lease(self, lease: "Lease", total_usd: float, *, close: bool) -> None:
        """새로 쓴 만큼 사용액에 적고 예약을 줄이거나(close 면 지우고) 시각을 새로 적는다. 한 트랜잭션."""
        with self._lock, closing(self._con()) as con:
            con.execute("delete from leases where id=?", (lease.id,))
            if not close:  # 잠자기 등으로 지워졌던 예약도 작업이 살아 있으면 다시 잡는다
                con.execute("insert into leases values (?,?,?,?,?)", (
                    lease.id, self.clock().timestamp(), lease.kind, max(0.0, lease.amount_usd - total_usd), lease.note))
            self._insert_spend(con, total_usd - lease.recorded_usd, lease.kind, lease.note)
            con.commit()

    def settle(self, hold: int | None, cost_usd: float, *, kind: str, note: str = "") -> None:
        """예약을 지우고 실제 비용을 적는다(한 트랜잭션). hold 가 None 이면 기록만."""
        with self._lock, closing(self._con()) as con:
            if hold is not None:
                con.execute("delete from holds where id=?", (hold,))
            self._insert_spend(con, cost_usd, kind, note)
            con.commit()

    def draw(self, hold: int | None, cost_usd: float, *, kind: str, note: str = "") -> None:
        """쓴 비용을 적고 그만큼 예약을 줄인다(0 아래로는 안 감). 한 트랜잭션. 예약은 그대로 남아 release 로 푼다."""
        with self._lock, closing(self._con()) as con:
            if hold is not None and cost_usd and cost_usd > 0:
                con.execute("update holds set cost_usd=max(0, cost_usd - ?) where id=?", (float(cost_usd), hold))
            self._insert_spend(con, cost_usd, kind, note)
            con.commit()

    def release(self, hold: int | None) -> None:
        """쓰지 않은 예약을 푼다(지운다)."""
        if hold is None:
            return
        with self._lock, closing(self._con()) as con:
            con.execute("delete from holds where id=?", (hold,))
            con.commit()

    def status(self) -> dict:
        with closing(self._con()) as con:
            spent = self._spent(con)
            remaining = self._remaining(con, spent)
        return {"date": self.today().isoformat(), "spent_usd": round(spent, 6),
                "remaining_usd": round(remaining, 6),
                "daily_cap_usd": self.daily_cap_usd, "question_cap_usd": self.question_cap_usd}


class Lease:
    """오래 도는 작업의 예약 하나(CostLedger.lease). 금액은 모두 작업을 시작한 뒤의 합계로 준다."""

    def __init__(self, ledger: CostLedger, id: str, amount_usd: float, kind: str, note: str):
        self.ledger, self.id, self.amount_usd, self.kind, self.note = ledger, id, amount_usd, kind, note
        self.recorded_usd = 0.0  # 이미 사용액에 적은 금액
        self._closed = False
        self._lock = threading.Lock()

    def renew(self, spent_usd: float = 0.0) -> None:
        """아직 돌고 있다. 지금까지 쓴 금액을 사용액에 적는다(프로세스가 죽어도 남는다)."""
        self._write(spent_usd, close=False)

    def settle(self, cost_usd: float) -> None:
        """끝났다. 쓴 금액만 남기고 예약을 푼다. 그 뒤의 renew 와 settle 은 무시한다."""
        self._write(cost_usd, close=True)

    def _write(self, total_usd: float, *, close: bool) -> None:
        with self._lock:
            if self._closed:
                return
            self.ledger._write_lease(self, total_usd, close=close)
            self.recorded_usd = max(self.recorded_usd, total_usd)
            self._closed = close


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
    """질문 하나의 예산. allow(기사) → 판정해도 되는지(그렇다면 예상 비용을 장부에 예약), charge(비용) → 그 예약을
    실제 비용으로 정산하고 질문 사용액에 더한다. 기사는 하나씩 판정하므로 예약은 한 번에 하나다."""

    def __init__(self, ledger: CostLedger, estimate_usd: float):
        self.ledger = ledger
        self.estimate_usd = estimate_usd
        self.spent_usd = 0.0
        self.daily_cap_reached = False
        self.question_cap_reached = False
        self._hold: int | None = None

    def allow(self, _item=None) -> bool:
        self.ledger.release(self._hold)  # 정산되지 않은 앞 예약(판정까지 가지 못함)
        self._hold = self.ledger.reserve(self.estimate_usd, kind="analysis")
        if self._hold is None:
            self.daily_cap_reached = True
            return False
        if self.spent_usd + self.estimate_usd > self.ledger.question_cap_usd + EPS:
            self.question_cap_reached = True
            self.ledger.release(self._hold)
            self._hold = None
            return False
        return True

    def charge(self, cost_usd: float, note: str = "") -> None:
        self.spent_usd += cost_usd
        self.ledger.settle(self._hold, cost_usd, kind="analysis", note=note)
        self._hold = None

    def close(self) -> None:
        """남은 예약을 푼다(판정이 끝났거나 실패했을 때)."""
        self.ledger.release(self._hold)
        self._hold = None

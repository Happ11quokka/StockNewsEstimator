"""판정에 필요한 DART 조회(읽기 전용, 결정론). 대상은 단일판매·공급계약 체결·정정·해지뿐.

기준일 규칙: rcept_dt ≤ 기준일만 근거가 될 수 있다(같은 날 허용). 기준일 이후 공시는 조회하지 않는다.
"""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from xcheck import config


@dataclass
class Filing:
    rcept_no: str
    rcept_dt: date
    status: str  # 체결 / 정정 / 해지
    contract_name: Optional[str]
    counterparty: Optional[str]
    amount_krw: Optional[float]  # 정정이면 정정 후 계약금액
    orig_rcept_no: Optional[str] = None  # 정정 대상 원공시(알 때만)
    amount_before: Optional[float] = None  # 정정 전 계약금액(계약금액이 정정 항목일 때만)

    @property
    def amount_delta(self) -> Optional[float]:
        """정정으로 늘어난(줄어든) 계약금액."""
        if self.status == "정정" and self.amount_krw is not None and self.amount_before is not None:
            return self.amount_krw - self.amount_before
        return None


@dataclass
class Company:
    corp_code: str
    stock_code: str
    corp_name: str


def _num(s: Optional[str]) -> Optional[float]:
    if not s:
        return None
    t = re.sub(r"[,\s원]", "", s)
    try:
        return float(t)
    except ValueError:
        return None


def _d(yyyymmdd: str) -> date:
    return date(int(yyyymmdd[:4]), int(yyyymmdd[4:6]), int(yyyymmdd[6:8]))


@dataclass
class DartStore:
    path: Path
    _con: sqlite3.Connection | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls) -> "DartStore":
        return cls(Path(os.environ.get("XCHECK_DART_DB", config.DART_DB)))

    def connect(self) -> sqlite3.Connection:
        if not self.path.exists():
            raise FileNotFoundError(f"DART DB 없음: {self.path}")
        return sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)

    def snapshot_date(self) -> Optional[str]:
        """데이터 스냅샷 날짜 = DB 안 가장 늦은 접수일."""
        with closing(self.connect()) as con:
            (mx,) = con.execute("select max(rcept_dt) from documents").fetchone()
        return _d(mx).isoformat() if mx else None

    def company(self, *, stock_code: Optional[str] = None, name: Optional[str] = None) -> Optional[Company]:
        with closing(self.connect()) as con:
            rows = con.execute("select corp_code, stock_code, corp_name, listed_name from companies").fetchall()
        if stock_code:
            hits = [r for r in rows if (r[1] or "").zfill(6) == stock_code.zfill(6)]
        elif name:
            key = re.sub(r"\s|\(주\)|㈜|주식회사", "", name)
            hits = [r for r in rows if key in (r[2], r[3])] or \
                   [r for r in rows if key and any((n or "").startswith(key) for n in (r[2], r[3]))]
        else:
            hits = []
        if len(hits) != 1:
            return None
        r = hits[0]
        return Company(corp_code=r[0], stock_code=(r[1] or "").zfill(6), corp_name=r[2])

    def contract_filings(self, corp_code: str, since: date, until: date) -> list[Filing]:
        """기간 [since, until] 에 접수된 공급계약 체결·정정·해지 공시. until 이후는 절대 포함하지 않는다."""
        with closing(self.connect()) as con:
            rows = con.execute(
                """select ce.rcept_no, ce.rcept_dt, ce.contract_status, ce.contract_name, ce.counterparty,
                          ce.amount_krw, c.orig_rcept_no
                   from contract_events ce left join corrections c on c.rcept_no = ce.rcept_no
                   where ce.corp_code = ? and ce.rcept_dt between ? and ?
                   order by ce.rcept_dt, ce.rcept_no""",
                (corp_code, since.strftime("%Y%m%d"), until.strftime("%Y%m%d")),
            ).fetchall()
            before = dict(con.execute(
                f"""select rcept_no, before_val from correction_items
                    where item like '%계약금액%' and rcept_no in ({','.join('?' * len(rows))})""",
                [r[0] for r in rows],
            ).fetchall()) if rows else {}
        return [
            Filing(rcept_no=r[0], rcept_dt=_d(r[1]), status=r[2], contract_name=r[3], counterparty=r[4],
                   amount_krw=r[5], orig_rcept_no=r[6], amount_before=_num(before.get(r[0])))
            for r in rows
        ]


def window(as_of: date, lookback_days: int) -> tuple[date, date]:
    return as_of - timedelta(days=lookback_days), as_of

"""공시 DB(화면·엔진이 읽는 dart_2026.sqlite)에 OpenDART 공급계약 공시를 기업 단위로 받아 합친다.

    res = fetch_company_filings(client, dart_db, company, since, until, work_dir=...)

- 한 기업의 [since, until] 공시 목록을 받아 단일판매·공급계약(체결·정정·해지)만 고른다.
- 공시 DB에 이미 있는 접수번호는 원문을 다시 받지 않고, 새 접수번호만 넣는다(중복 없음).
  늦게 올라온 정정은 새 접수번호라 기간 안에만 있으면 잡힌다. 겹치는 기간(며칠 앞부터 다시 받기)은 부르는 쪽이 정한다.
- 기업 표(companies)에 없는 기업이면 한 행(corp_code, stock_code, corp_name)을 넣는다. 엔진은 이 표의 기업을 판정한다.

스키마·파서는 fetch_contracts(기존 OpenDART 수집 경로)를 그대로 쓴다.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .client import DartClient
from .contracts import fetch_contracts

_TABLES = ("documents", "exchange_fields", "corrections", "correction_items")


@dataclass(frozen=True)
class CompanyRef:
    """공시 DB에 넣을 기업. stock_code·corp_name 은 기업 표에 새로 넣을 때만 쓴다."""
    corp_code: str
    stock_code: str | None = None
    corp_name: str | None = None


@dataclass
class SyncResult:
    corp_code: str
    since: date
    until: date
    listed: int = 0  # 기간 안 공급계약 공시 수(이미 있던 것 포함)
    downloaded: int = 0  # 이번에 원문을 받은 공시 수
    new_filings: list[str] = field(default_factory=list)  # 공시 DB에 새로 넣은 접수번호
    registered: bool = False  # 기업 표에 새로 넣었나


def _ymd(d: date) -> str:
    return d.strftime("%Y%m%d")


def merge_new_filings(dart_db: Path, fetched_db: Path) -> list[str]:
    """fetched_db(OpenDART 수집본, 같은 표)의 공급계약 공시 중 dart_db 에 없는 접수번호만 넣는다.
    "없는 번호 읽기 → 넣기" 를 쓰기 트랜잭션(BEGIN IMMEDIATE) 하나로 해서, 다른 연결(자동 갱신·기업 분석)이 같은 공시를
    동시에 합쳐도 한 번씩만 들어간다. 기본키가 있는 표는 INSERT OR IGNORE 로 한 번 더 막는다."""
    with closing(sqlite3.connect(f"file:{Path(dart_db).resolve()}", uri=True, timeout=60,
                                 isolation_level=None)) as con:
        con.execute("attach database ? as src", (f"file:{Path(fetched_db).resolve()}?mode=ro",))
        try:
            con.execute("begin immediate")
            try:
                new = [r[0] for r in con.execute(
                    "select rcept_no from src.contract_events where rcept_no not in (select rcept_no from main.documents)"
                    " order by rcept_no")]
                if new:
                    q = ",".join("?" * len(new))
                    for t in _TABLES:
                        cols = [r[1] for r in con.execute(f"pragma main.table_info({t})")]
                        have = {r[1] for r in con.execute(f"pragma src.table_info({t})")}
                        sel = ", ".join(c if c in have else "NULL" for c in cols)
                        con.execute(f"insert or ignore into main.{t} ({', '.join(cols)}) select {sel} from src.{t}"
                                    f" where rcept_no in ({q})", new)
                con.execute("commit")
            except BaseException:
                con.execute("rollback")
                raise
        finally:
            con.execute("detach database src")
    return new


def known_rcept_nos(dart_db: Path, corp_code: str) -> set[str]:
    """공시 DB에 이미 있는 그 기업의 접수번호."""
    with closing(sqlite3.connect(f"file:{Path(dart_db).resolve()}?mode=ro", uri=True)) as con:
        return {r[0] for r in con.execute("select rcept_no from documents where corp_code=?", (corp_code,))}


def register_company(dart_db: Path, company: CompanyRef) -> bool:
    """기업 표에 없으면 넣는다(나머지 열은 비움). 새로 넣었으면 True. 이름을 모르면 넣지 않는다."""
    if not company.corp_name:
        return False
    with closing(sqlite3.connect(f"file:{Path(dart_db).resolve()}", uri=True, timeout=60)) as con:
        cur = con.execute("insert into companies (corp_code, stock_code, corp_name, listed_name) select ?,?,?,?"
                          " where not exists (select 1 from companies where corp_code=?)",  # 확인과 넣기를 한 문장으로
                          (company.corp_code, (company.stock_code or "").zfill(6) if company.stock_code else None,
                           company.corp_name, company.corp_name, company.corp_code))
        con.commit()
    return cur.rowcount == 1


def fetch_company_filings(client: DartClient, dart_db: Path, company: CompanyRef | str, since: date, until: date,
                          *, work_dir: Path, raw_dir: Path | None = None) -> SyncResult:
    """한 기업의 [since, until] 공급계약 공시를 OpenDART 에서 받아 공시 DB에 합친다."""
    company = CompanyRef(company) if isinstance(company, str) else company
    res = SyncResult(company.corp_code, since, until)
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    store = work_dir / f"dart_fetch_{company.corp_code}.sqlite"
    store.unlink(missing_ok=True)

    def progress(_corp, _n_listed, n_targets):
        res.listed = n_targets

    try:
        got = fetch_contracts(client, [company.corp_code], _ymd(since), _ymd(until), store_path=store,
                              raw_dir=raw_dir, progress=progress, skip=known_rcept_nos(dart_db, company.corp_code))
        res.downloaded = len(got)
        res.registered = register_company(dart_db, company)
        res.new_filings = merge_new_filings(dart_db, store)
    finally:
        store.unlink(missing_ok=True)
    return res

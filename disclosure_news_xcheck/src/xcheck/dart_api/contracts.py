"""OpenDART 로 받은 단일판매·공급계약(체결·정정·해지)을 기존 DART DB 와 같은 모양으로 저장한다.

저장소는 기존 DB 와 같은 표(documents, exchange_fields, correction_items, corrections)와
같은 뷰(contract_events)를 가진 별도 SQLite 다. 원본 DB 에는 절대 쓰지 않는다.
"""
from __future__ import annotations

import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from . import _p3_parser as p3
from .client import DartClient

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents(rcept_no TEXT PRIMARY KEY, corp_code TEXT, corp_name TEXT,
  doc_group TEXT, doc_subtype TEXT, report_nm TEXT, report_nm_norm TEXT, rcept_dt TEXT, flr_nm TEXT,
  is_correction INT, base_year INT, base_month INT, dir_path TEXT, body_file TEXT, n_files INT);
CREATE TABLE IF NOT EXISTS exchange_fields(rcept_no TEXT, item_no TEXT, seq INT, label TEXT,
  value TEXT, value_num REAL, value_kind TEXT, extract_mode TEXT);
CREATE INDEX IF NOT EXISTS ix_ex_doc ON exchange_fields(rcept_no);
CREATE TABLE IF NOT EXISTS correction_items(rcept_no TEXT, seq INT, item TEXT, reason TEXT,
  before_val TEXT, after_val TEXT, value_kind TEXT);
CREATE INDEX IF NOT EXISTS ix_corr_doc ON correction_items(rcept_no);
CREATE TABLE IF NOT EXISTS corrections(rcept_no TEXT PRIMARY KEY, doc_group TEXT, corp_code TEXT,
  orig_submit_date TEXT, orig_submit_date_src TEXT, orig_rcept_no TEXT, reason TEXT,
  label_seen TEXT);
"""

# 기존 DB(mirae_ai_hackathon/pipeline/out/dart.sqlite)의 뷰 정의 그대로.
CONTRACT_EVENTS_VIEW = """
CREATE VIEW IF NOT EXISTS contract_events AS
        SELECT d.rcept_no, d.corp_code, d.report_nm, d.rcept_dt, d.doc_subtype,
               CASE WHEN d.is_correction=1 THEN '정정'
                    WHEN d.doc_subtype='단일판매공급계약해지' THEN '해지' ELSE '체결' END AS contract_status,
               MAX(CASE WHEN e.label LIKE '%체결계약명%' THEN e.value END) AS contract_name,
               MAX(CASE WHEN e.label LIKE '%계약상대%' AND e.label NOT LIKE '%관계%' THEN e.value END) AS counterparty,
               MAX(CASE WHEN e.label LIKE '계약금액%' THEN e.value_num END) AS amount_krw,
               MAX(CASE WHEN e.label LIKE '최근매출액%' THEN e.value_num END) AS recent_sales,
               MAX(CASE WHEN e.label LIKE '매출액대비%' THEN e.value_num END) AS sales_ratio,
               MAX(CASE WHEN e.label='시작일' THEN e.value END) AS start_date,
               MAX(CASE WHEN e.label='종료일' THEN e.value END) AS end_date,
               MAX(CASE WHEN e.label LIKE '%계약(수주)일자%' THEN e.value END) AS signing_date,
               MAX(CASE WHEN e.label LIKE '%유보사유%' THEN e.value END) AS withhold_reason,
               MAX(CASE WHEN e.label LIKE '%유보기한%' THEN e.value END) AS withhold_until
        FROM documents d JOIN exchange_fields e ON e.rcept_no = d.rcept_no
        WHERE d.doc_group='exchange' AND d.doc_subtype LIKE '단일판매공급계약%'
        GROUP BY d.rcept_no
"""

EVENT_COLUMNS = ("rcept_no", "corp_code", "report_nm", "rcept_dt", "doc_subtype",
                 "contract_status", "contract_name", "counterparty", "amount_krw",
                 "recent_sales", "sales_ratio", "start_date", "end_date", "signing_date",
                 "withhold_reason", "withhold_until")
ITEM_COLUMNS = ("item", "reason", "before_val", "after_val", "value_kind")
CORRECTION_COLUMNS = ("orig_submit_date", "orig_rcept_no", "reason")


@dataclass(frozen=True)
class CorrectionItem:
    item: str
    reason: str | None
    before_val: str
    after_val: str
    value_kind: str


@dataclass(frozen=True)
class ContractFiling:
    """contract_events 한 행 + 정정 전후 값. 필드 이름은 기존 DB 뷰와 같다."""
    rcept_no: str
    corp_code: str
    report_nm: str
    rcept_dt: str
    doc_subtype: str
    contract_status: str  # 체결 / 정정 / 해지
    contract_name: str | None
    counterparty: str | None
    amount_krw: float | None
    recent_sales: float | None
    sales_ratio: float | None
    start_date: str | None
    end_date: str | None
    signing_date: str | None
    withhold_reason: str | None
    withhold_until: str | None
    corp_name: str | None = None
    orig_submit_date: str | None = None
    orig_rcept_no: str | None = None
    correction_reason: str | None = None
    correction_items: list[CorrectionItem] = field(default_factory=list)


# ------------------------------------------------------------------ 목록 → 대상 공시
_PREFIX_RE = re.compile(r"^\[[^\]]*\]")


def _norm_name(report_nm: str) -> str:
    return re.sub(r"[\sㆍ·•]", "", _PREFIX_RE.sub("", report_nm or ""))


def is_contract_filing(report_nm: str) -> bool:
    return _norm_name(report_nm).startswith("단일판매공급계약")


def _doc_meta(item: dict) -> dict:
    nm = (item.get("report_nm") or "").strip()
    prefix = _PREFIX_RE.match(nm)
    return dict(
        rcept_no=item["rcept_no"], corp_code=item["corp_code"], corp_name=item.get("corp_name"),
        doc_group="exchange",
        doc_subtype="단일판매공급계약해지" if "해지" in _norm_name(nm) else "단일판매공급계약체결",
        report_nm=nm, report_nm_norm=_norm_name(nm), rcept_dt=item["rcept_dt"],
        flr_nm=item.get("flr_nm"),
        is_correction=1 if prefix and "정정" in prefix.group(0) else 0,
    )


# ------------------------------------------------------------------ 원문 → 행
_AMOUNT_LABEL_RE = re.compile(r"금액")


def _ws(s: str | None) -> str:
    return re.sub(r"[\s\xa0　]+", " ", s or "").strip()


def _field_rows(rcept_no: str, fields: list[dict]) -> list[tuple]:
    """p3_exchange.main 의 행 적재 규칙(유보 문서의 금액 '-' → undisclosed, 숫자만 value_num)."""
    reserve_reason = None
    for f in fields:
        lab = f["label"] or ""
        if "유보사유" in lab or "유보사항" in lab:
            if p3.classify(f["value"]) != "na":
                reserve_reason = f["value"]
    rows = []
    for f in fields:
        lab, val = f["label"], f["value"]
        kind = p3.classify(val)
        if kind == "na" and reserve_reason and lab and _AMOUNT_LABEL_RE.search(lab):
            kind = "undisclosed"
        vnum = p3.to_num(val) if kind == "numeric" else None
        rows.append((rcept_no, f["item_no"], f["seq"], lab, val, vnum, kind, f["extract_mode"]))
    return rows


def _correction(rcept_no: str, fields: list[dict], links: list[dict]) -> tuple[dict, list[tuple]]:
    """정정 머리표: 원공시 제출일·정정사유·정정항목(전/후). p6 의 exchange 분기와 같은 출력."""
    fm: dict[str, str] = {}
    for f in fields:
        key = p3.nsp(f["label"] or "")
        if key and f["extract_mode"] != "matrix" and key not in fm:
            fm[key] = f["value"]
    raw_date = next((v for k, v in fm.items() if "정정관련공시서류제출일" in k), None)
    odate = p3.parse_date_lenient(raw_date)[0] if raw_date else None
    reason = fm.get("3.정정사유")
    by_seq: dict[int, dict[str, str]] = {}
    for f in fields:
        if f["extract_mode"] == "matrix":
            by_seq.setdefault(f["seq"], {})[p3.nsp(f["label"] or "")] = _ws(f["value"])
    items = []
    for i, seq in enumerate(sorted(by_seq)):
        row = by_seq[seq]
        bv, av = row.get("정정전", ""), row.get("정정후", "")
        items.append((rcept_no, i, row.get("정정항목", ""), reason, bv, av,
                      p3.correction_value_kind(bv, av)))
    acptnos = [lk["ref_acptno"] for lk in links]
    head = dict(orig_submit_date=odate,
                orig_submit_date_src="exchange:2. 정정관련 공시서류제출일",
                reason=reason, label_seen="2. 정정관련 공시서류제출일" if raw_date else None,
                acptnos=acptnos)
    return head, items


def _acptno_candidates(acpt: str) -> list[str]:
    """KIND acptno → DART rcept_no: 9번째 자리 0 ↔ 8(유가)/9(코스닥) (p6 acptno_candidates 와 같다)."""
    if len(acpt) != 14:
        return [acpt]
    return [acpt, acpt[:8] + "8" + acpt[9:], acpt[:8] + "9" + acpt[9:]]


# ------------------------------------------------------------------ 저장소
def open_store(path: str | Path) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.executescript(SCHEMA)
    con.execute(CONTRACT_EVENTS_VIEW)
    return con


def _save(con: sqlite3.Connection, meta: dict, field_rows: list[tuple],
          corr: dict | None, items: list[tuple]) -> None:
    rn = meta["rcept_no"]
    con.execute("DELETE FROM exchange_fields WHERE rcept_no=?", (rn,))
    con.execute("DELETE FROM correction_items WHERE rcept_no=?", (rn,))
    con.execute("DELETE FROM corrections WHERE rcept_no=?", (rn,))
    con.execute(
        "INSERT OR REPLACE INTO documents(rcept_no, corp_code, corp_name, doc_group, doc_subtype,"
        " report_nm, report_nm_norm, rcept_dt, flr_nm, is_correction, body_file, n_files)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,1)",
        (rn, meta["corp_code"], meta["corp_name"], meta["doc_group"], meta["doc_subtype"],
         meta["report_nm"], meta["report_nm_norm"], meta["rcept_dt"], meta["flr_nm"],
         meta["is_correction"], f"{rn}.xml"))
    con.executemany("INSERT INTO exchange_fields VALUES (?,?,?,?,?,?,?,?)", field_rows)
    if corr is not None:
        con.execute("INSERT INTO corrections VALUES (?,?,?,?,?,?,?,?)",
                    (rn, "exchange", meta["corp_code"], corr["orig_submit_date"],
                     corr["orig_submit_date_src"], corr.get("orig_rcept_no"), corr["reason"],
                     corr["label_seen"]))
        con.executemany("INSERT INTO correction_items VALUES (?,?,?,?,?,?,?)", items)


def read_contracts(store_path: str | Path,
                   rcept_nos: Iterable[str] | None = None) -> list[ContractFiling]:
    """저장소(또는 같은 스키마의 기존 DB)에서 공급계약 공시를 읽는다."""
    con = sqlite3.connect(f"file:{Path(store_path)}?mode=ro", uri=True)
    try:
        cols = ", ".join(f"e.{c}" for c in EVENT_COLUMNS)
        sql = (f"SELECT {cols}, d.corp_name, c.orig_submit_date, c.orig_rcept_no, c.reason"
               " FROM contract_events e JOIN documents d USING (rcept_no)"
               " LEFT JOIN corrections c USING (rcept_no)")
        args: list[str] = []
        if rcept_nos is not None:
            args = list(rcept_nos)
            sql += f" WHERE e.rcept_no IN ({','.join('?' * len(args))})"
        sql += " ORDER BY e.rcept_dt, e.rcept_no"
        out = []
        for row in con.execute(sql, args).fetchall():
            ev = dict(zip(EVENT_COLUMNS, row[:len(EVENT_COLUMNS)]))
            corp_name, odate, orn, reason = row[len(EVENT_COLUMNS):]
            items = [CorrectionItem(*r) for r in con.execute(
                "SELECT item, reason, before_val, after_val, value_kind FROM correction_items"
                " WHERE rcept_no=? ORDER BY seq", (ev["rcept_no"],))]
            out.append(ContractFiling(**ev, corp_name=corp_name, orig_submit_date=odate,
                                      orig_rcept_no=orn, correction_reason=reason,
                                      correction_items=items))
        return out
    finally:
        con.close()


# ------------------------------------------------------------------ 수집
def fetch_contracts(client: DartClient, corp_codes: Iterable[str], bgn_de: str, end_de: str,
                    *, store_path: str | Path, raw_dir: str | Path | None = None,
                    progress=None, skip: Iterable[str] = ()) -> list[ContractFiling]:
    """기업별 목록 조회 → 공급계약 원문 수신(raw_dir 에 있으면 재사용) → 필드 추출 → 저장.

    skip: 이미 가진 접수번호. 원문을 받지 않고 저장·반환하지도 않는다(정정의 원공시 찾기에는 목록을 그대로 쓴다).
    반환: 이번 기간에 받은 공급계약 공시(체결·정정·해지), 접수일 순.
    """
    skip = set(skip)
    raw = Path(raw_dir) if raw_dir else None
    if raw:
        raw.mkdir(parents=True, exist_ok=True)
    con = open_store(store_path)
    got: list[str] = []
    try:
        for corp_code in corp_codes:
            listed = client.list_filings(corp_code, bgn_de, end_de)
            listed_by_no = {x["rcept_no"]: x for x in listed}
            targets = [x for x in listed if is_contract_filing(x.get("report_nm", ""))]
            for item in targets:
                meta = _doc_meta(item)
                rn = meta["rcept_no"]
                if rn in skip:
                    continue
                cached = raw / f"{rn}.xml" if raw else None
                if cached is not None and cached.exists():
                    body = cached.read_bytes()
                else:
                    body = client.document(rn)
                    if cached is not None:
                        cached.write_bytes(body)
                html = body.decode("utf-8", errors="replace")
                fields, links, _, _ = p3.parse_doc(rn, html)
                corr, items = None, []
                if meta["is_correction"]:
                    corr, items = _correction(rn, fields, links)
                    corr["orig_rcept_no"] = _resolve_original(corr, meta, listed_by_no)
                _save(con, meta, _field_rows(rn, fields), corr, items)
                got.append(rn)
            con.commit()
            if progress:
                progress(corp_code, len(listed), len(targets))
    finally:
        con.close()
    return read_contracts(store_path, got)


def _resolve_original(corr: dict, meta: dict, listed_by_no: dict[str, dict]) -> str | None:
    """원공시 접수번호: 관련공시 링크(제출일 일치) → 같은 날·같은 이름 목록 순. 기간 밖이면 None."""
    odate = corr["orig_submit_date"]
    if not odate:
        return None
    for a in corr["acptnos"]:
        if a[:8] == odate:
            for c in _acptno_candidates(a):
                if c in listed_by_no and c != meta["rcept_no"]:
                    return c
    same = [x["rcept_no"] for x in listed_by_no.values()
            if x["rcept_dt"] == odate and x["rcept_no"] != meta["rcept_no"]
            and _norm_name(x.get("report_nm", "")) == meta["report_nm_norm"]]
    return same[0] if len(same) == 1 else None


# ------------------------------------------------------------------ 보고
def counts_by_month(filings: Iterable[ContractFiling]) -> dict[str, Counter]:
    """{YYYY-MM: Counter(체결=, 정정=, 해지=)}"""
    out: dict[str, Counter] = {}
    for f in filings:
        ym = f"{f.rcept_dt[:4]}-{f.rcept_dt[4:6]}"
        out.setdefault(ym, Counter())[f.contract_status] += 1
    return dict(sorted(out.items()))


@dataclass(frozen=True)
class Mismatch:
    rcept_no: str
    field: str
    live: object
    reference: object


def compare_with_reference(live_store: str | Path, reference_db: str | Path,
                           rcept_nos: Iterable[str]) -> list[Mismatch]:
    """같은 공시를 API 로 다시 받은 값과 기존 DB 값을 필드별로 대조. 빈 목록 = 모두 같음."""
    rcept_nos = list(rcept_nos)
    live = {f.rcept_no: f for f in read_contracts(live_store, rcept_nos)}
    ref = {f.rcept_no: f for f in read_contracts(reference_db, rcept_nos)}
    out: list[Mismatch] = []
    for rn in rcept_nos:
        a, b = live.get(rn), ref.get(rn)
        if a is None or b is None:
            out.append(Mismatch(rn, "(문서)", a is not None, b is not None))
            continue
        for col in EVENT_COLUMNS + CORRECTION_COLUMNS[:1]:
            if getattr(a, col) != getattr(b, col):
                out.append(Mismatch(rn, col, getattr(a, col), getattr(b, col)))
        if a.correction_reason != b.correction_reason:
            out.append(Mismatch(rn, "correction_reason", a.correction_reason,
                                b.correction_reason))
        if len(a.correction_items) != len(b.correction_items):
            out.append(Mismatch(rn, "correction_items(건수)", len(a.correction_items),
                                len(b.correction_items)))
        for i, (x, y) in enumerate(zip(a.correction_items, b.correction_items)):
            for col in ITEM_COLUMNS:
                if getattr(x, col) != getattr(y, col):
                    out.append(Mismatch(rn, f"correction_items[{i}].{col}",
                                        getattr(x, col), getattr(y, col)))
    return out

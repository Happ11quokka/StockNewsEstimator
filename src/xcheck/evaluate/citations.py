"""인용 정밀도와 as-of 위반.

엔진 판정의 근거(Evidence) 하나하나를 검사한다. judge 와 짝이 없는 엔진 주장의 근거도 센다.

결정론 대조 (모든 근거)
- not_found       접수번호가 DART DB 공급계약 공시(contract_events)에 없음
- after_as_of     공시 접수일 > 기준일 → as-of 위반(인용도 틀린 것으로 센다)
- date_mismatch   근거에 적힌 접수일이 DB 와 다름
- unknown_field   대조할 수 없는 필드 이름
- value_mismatch  근거 값이 그 공시의 DB 필드 값과 다름
    계약금액(원) = amount_krw(±1원), 매출액 대비(%) = sales_ratio, 계약기간 = 시작일·종료일,
    계약상대방 = counterparty, 계약명 = contract_name(공백 정규화)
서술 필드(계약상대방, 계약명)는 값이 맞아도 judge 확인을 한 번 더 거친다
- judge 가 같은 주장(짝)에서 같은 접수번호를 근거로 들었으면 맞음
- judge 가 다른 공시만 근거로 들었으면 judge_disagrees(틀림)
- 짝이 없거나 judge 근거가 비어 있으면 확인 불가(unconfirmed): precision 분모에서 빼고,
  precision_strict 에서는 틀린 것으로 센다.
"""
from __future__ import annotations

import re
import sqlite3
from collections import Counter
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Optional

from .metrics import Pair

NARRATIVE = {"계약상대방": "counterparty", "계약명": "contract_name"}


def _flat(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _date(s) -> Optional[str]:
    m = re.search(r"(\d{4})[-.]?(\d{1,2})[-.]?(\d{1,2})", str(s or ""))
    return f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}" if m else None


def _num(v) -> Optional[float]:
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(re.sub(r"[,\s원%]", "", str(v)))
    except ValueError:
        return None


class FilingLookup:
    """접수번호 → contract_events 한 줄(읽기 전용)."""

    def __init__(self, dart_db: Path):
        self.path = Path(dart_db)
        self._get = lru_cache(maxsize=None)(self._fetch)

    def _fetch(self, rcept_no: str) -> Optional[dict]:
        with closing(sqlite3.connect(f"file:{self.path.resolve()}?mode=ro", uri=True)) as con:
            row = con.execute("select rcept_dt, amount_krw, sales_ratio, start_date, end_date, counterparty,"
                              " contract_name from contract_events where rcept_no = ?", (rcept_no,)).fetchone()
        if row is None:
            return None
        keys = ("rcept_dt", "amount_krw", "sales_ratio", "start_date", "end_date", "counterparty", "contract_name")
        return dict(zip(keys, row), rcept_dt=_date(row[0]))

    def __call__(self, rcept_no: str) -> Optional[dict]:
        return self._get(rcept_no)


def _value_ok(field: str, value, row: dict) -> Optional[bool]:
    """None = 대조할 수 없는 필드."""
    if field == "계약금액(원)":
        a, b = _num(value), row["amount_krw"]
        return a is not None and b is not None and abs(a - b) <= 1
    if field == "매출액 대비(%)":
        a, b = _num(value), row["sales_ratio"]
        return a is not None and b is not None and abs(a - b) <= 1e-6
    if field == "계약기간":
        dates = re.findall(r"\d{4}-\d{2}-\d{2}|\?", str(value or ""))[:2]
        want = [_date(row["start_date"]) or "?", _date(row["end_date"]) or "?"]
        return dates == want
    if field in NARRATIVE:
        return _flat(value) == _flat(row[NARRATIVE[field]])
    return None


def check_pair(pair: Pair, as_of: str, lookup: FilingLookup) -> list[str]:
    """엔진 판정 근거마다 결과 하나: ok / unconfirmed / 오류 사유."""
    if pair.pred is None:
        return []
    out = []
    judge_cited = {e.rcept_no for e in pair.gold.evidence} if pair.gold else set()
    for e in pair.pred.evidence:
        row = lookup(e.rcept_no)
        if row is None:
            out.append("not_found")
        elif row["rcept_dt"] > as_of:
            out.append("after_as_of")
        elif _date(e.rcept_dt) != row["rcept_dt"]:
            out.append("date_mismatch")
        else:
            ok = _value_ok(e.field, e.value, row)
            if ok is None:
                out.append("unknown_field")
            elif not ok:
                out.append("value_mismatch")
            elif e.field in NARRATIVE:
                out.append("unconfirmed" if not judge_cited else
                           "ok" if e.rcept_no in judge_cited else "judge_disagrees")
            else:
                out.append("ok")
    return out


def summarize(results: list[list[str]]) -> dict:
    flat = Counter(r for rs in results for r in rs)
    total = sum(flat.values())
    correct, unconfirmed = flat["ok"], flat["unconfirmed"]
    checked = total - unconfirmed
    return {
        "total": total, "checked": checked, "correct": correct, "unconfirmed": unconfirmed,
        "precision": correct / checked if checked else None,
        "precision_strict": correct / total if total else None,
        "errors": {k: v for k, v in flat.items() if k not in ("ok", "unconfirmed")},
        "as_of_violations": flat["after_as_of"],
        "as_of_violation_claims": sum(1 for rs in results if "after_as_of" in rs),
    }

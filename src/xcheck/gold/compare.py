"""숫자 주장 하나 ↔ 기준일까지의 사건 공시 → 정답 라벨(라벨 가이드 v2 §2·§3·§4).

후보 값
- 원공시(체결) 하나, 같은 날 체결 공시 여러 건의 합 → 맞으면 "일치"
- 정정공시 하나(정정 후 값), 같은 날 묶음을 정정 후 값으로 바꾼 합, 같은 날 원공시 + 정정 증액분,
  정정 증감분 자체(가이드 밖 확장) → "정정 후 일치"
원공시 후보가 맞으면 정정 후보는 보지 않는다. 날짜가 다른 공시는 더하지 않는다. 해지 공시는 쓰지 않는다.

안 맞을 때
- 기준일까지 공시가 없음 → 판단불가 no_filing / 원공시 금액 유보(정정 없음) → withheld
- 공시에 그 필드 값이 없음 → no_filing_value / 외화 금액인데 공시에 외화 금액 없음 → foreign_no_filing_value
- 가장 가까운 후보가 기사 값의 1/2~2배 안 → 불일치, 밖 → 판단불가 far_from_filings(다른 계약·합계를 말하는 것으로 본다)
- 1/2~2배 안이어도 같은 절에 앞선·다른 계약 낱말(지난 3월, 기존, 당시 …)이 있으면 → 판단불가 other_contract_hint
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from itertools import groupby

from .extract import AMOUNT, FACT, OUT, PERIOD, RATIO, Claim
from .numbers import Period

MATCH, CORRECTED, MISMATCH, UNKNOWN = "일치", "정정 후 일치", "불일치", "판단불가"
FAR_FACTOR = 2.0


@dataclass(frozen=True)
class Filing:
    rcept_no: str
    rcept_dt: str  # YYYYMMDD
    status: str  # 체결 / 정정 / 해지
    amount: float | None = None
    sales_ratio: float | None = None
    start_date: str | None = None  # YYYY-MM-DD
    end_date: str | None = None
    fx: tuple[tuple[str, float], ...] = ()  # 기타사항의 외화 금액
    orig_rcept_no: str | None = None  # 정정: 원공시 접수번호
    amount_before: float | None = None  # 정정: 계약금액 정정 전 값
    withheld: bool = False  # 금액 유보


@dataclass
class GoldVerdict:
    label: str
    reason: str
    evidence: list[dict] = field(default_factory=list)
    detail: str = ""
    corrected_after: bool = False
    later_corrections: list[str] = field(default_factory=list)


@dataclass
class _Cand:
    value: object
    kind: str  # plain / same_day_sum / corrected / corrected_day_view_sum / corrected_same_day_sum
    filings: list[Filing]

    @property
    def corrected(self) -> bool:
        return self.kind.startswith("corrected")


def _ymd(as_of: str) -> str:
    return as_of.replace("-", "")[:8]


def _won(x: float) -> str:
    return f"{x:,.0f}"


# ---------- 후보 ----------

def _amount_cands(visible: list[Filing]) -> list[_Cand]:
    orig = [f for f in visible if f.status == "체결" and f.amount]
    corr = [f for f in visible if f.status == "정정" and f.amount]
    out = [_Cand(f.amount, "plain", [f]) for f in orig]
    for _, day in groupby(sorted(orig, key=lambda f: f.rcept_dt), key=lambda f: f.rcept_dt):
        day = list(day)
        if len(day) >= 2:
            out.append(_Cand(sum(f.amount for f in day), "same_day_sum", day))
    latest = {}
    for c in sorted(corr, key=lambda f: (f.rcept_dt, f.rcept_no)):
        if c.orig_rcept_no:
            latest[c.orig_rcept_no] = c
    by_no = {f.rcept_no: f for f in visible}
    for c in corr:
        o = by_no.get(c.orig_rcept_no or "")
        out.append(_Cand(c.amount, "corrected", [o, c] if o else [c]))
    # 같은 날 체결 묶음을 정정 후 값으로 바꾼 합
    all_orig = [f for f in visible if f.status == "체결"]
    for _, day in groupby(sorted(all_orig, key=lambda f: f.rcept_dt), key=lambda f: f.rcept_dt):
        day = list(day)
        if len(day) < 2 or not any(f.rcept_no in latest for f in day):
            continue
        vals = [latest[f.rcept_no].amount if f.rcept_no in latest else f.amount for f in day]
        if all(vals):
            fs = day + [latest[f.rcept_no] for f in day if f.rcept_no in latest]
            out.append(_Cand(sum(vals), "corrected_day_view_sum", fs))
    # 같은 날 원공시 + 정정 증액분
    by_day = defaultdict(list)
    for f in visible:
        by_day[f.rcept_dt].append(f)
    for day in by_day.values():
        o = [f for f in day if f.status == "체결" and f.amount]
        inc = [f for f in day if f.status == "정정" and f.amount and f.amount_before is not None]
        if o and inc:
            v = sum(f.amount for f in o) + sum(f.amount - f.amount_before for f in inc)
            out.append(_Cand(v, "corrected_same_day_sum", o + inc))
    # 정정 증액·감액분 자체("기존 계약 2500억 추가") — 가이드에 따로 없는 확장, 정정공시 값이라 정정 후 일치로 둔다
    for c in corr:
        if c.amount_before and c.amount != c.amount_before:
            out.append(_Cand(abs(c.amount - c.amount_before), "corrected_increment", [c]))
    return out


def _simple_cands(visible: list[Filing], getter) -> list[_Cand]:
    out = []
    for f in visible:
        if f.status not in ("체결", "정정"):
            continue
        v = getter(f)
        if v not in (None, "", "-") and v != (None, None):
            out.append(_Cand(v, "plain" if f.status == "체결" else "corrected", [f]))
    return out


def _fx_cands(visible: list[Filing], currency: str) -> list[_Cand]:
    out = []
    for f in visible:
        if f.status not in ("체결", "정정"):
            continue
        for cur, v in f.fx:
            if cur == currency:
                out.append(_Cand(v, "plain" if f.status == "체결" else "corrected", [f]))
    return out


# ---------- 맞춤 ----------

def _date(s: str | None) -> date | None:
    try:
        return date.fromisoformat((s or "").strip()[:10])
    except ValueError:
        return None


def _months_between(a: date, b: date) -> float:
    return (b.year - a.year) * 12 + (b.month - a.month) + (b.day - a.day) / 30.44


def _date_ok(t, d: date | None) -> bool:
    if d is None:
        return False
    y, m, dd, h = t
    if d.year != y or (m and d.month != m) or (dd and d.day != dd):
        return False
    if h == "상반기":
        return d.month <= 6
    if h == "하반기" or h == "말":
        return d.month >= 7 if h == "하반기" else d.month == 12
    return True


def _period_ok(p: Period, se) -> bool:
    s, e = _date(se[0]), _date(se[1])
    if p.months is not None:
        if not (s and e):
            return False
        actual = _months_between(s, e)
        if p.length_unit == "년":
            n, actual = p.months / 12, actual / 12
        else:
            n = p.months
        return n - 0.5 <= actual < n + 1
    return _date_ok(p.end, e) and (p.start is None or _date_ok(p.start, s))


def _period_distance_ok(p: Period, se) -> bool:
    """불일치로 볼 만큼 가까운가(길이 2배 안, 날짜 2년 안)."""
    s, e = _date(se[0]), _date(se[1])
    if p.months is not None:
        if not (s and e):
            return False
        actual = max(_months_between(s, e), 1e-9)
        return 1 / FAR_FACTOR <= p.months / actual <= FAR_FACTOR
    return e is not None and abs(e.year - p.end[0]) <= 2


def _evidence(c: _Cand, field_name: str, fmt) -> list[dict]:
    if len(c.filings) == 1:
        vals = [fmt(c.value)]
    else:  # 여러 공시 근거는 금액(합산·원공시+정정)뿐이다
        vals = [fmt(f.amount) if f.amount else "-" for f in c.filings]
    return [{"rcept_no": f.rcept_no, "rcept_dt": f.rcept_dt, "status": f.status, "field": field_name,
             "value": v} for f, v in zip(c.filings, vals)]


def label_claim(claim: Claim, filings: list[Filing], as_of: str) -> GoldVerdict:
    """주장 하나의 정답 라벨. as_of = 기사 발행일(YYYY-MM-DD, KST). 같은 날 공시는 보인다."""
    ymd = _ymd(as_of)
    later = sorted(f.rcept_no for f in filings if f.status == "정정" and f.rcept_dt > ymd)
    v = _verdict(claim, [f for f in filings if f.rcept_dt <= ymd])
    v.corrected_after, v.later_corrections = bool(later), later
    return v


def _verdict(claim: Claim, visible: list[Filing]) -> GoldVerdict:
    if claim.field == OUT:
        return GoldVerdict(UNKNOWN, claim.reason or "out_of_scope")
    if claim.kind != FACT:
        return GoldVerdict(UNKNOWN, claim.reason or "kind")
    if claim.reason in ("upper_bound", "ratio_base_differs"):
        return GoldVerdict(UNKNOWN, claim.reason)
    if not [f for f in visible if f.status in ("체결", "정정")]:
        return GoldVerdict(UNKNOWN, "no_filing")

    if claim.field == AMOUNT:
        a = claim.amount
        if a.currency == "KRW":
            cands, fname, fmt = _amount_cands(visible), "계약금액(원)", _won
        else:
            cands, fname, fmt = _fx_cands(visible, a.currency), f"기타사항({a.currency})", _won
        ok = lambda c: a.contains(c.value)  # noqa: E731
        near = lambda c: (c.value >= a.value / FAR_FACTOR if a.high is None  # noqa: E731
                          else 1 / FAR_FACTOR <= c.value / a.value <= FAR_FACTOR)
        dist = lambda c: abs(c.value - a.value)  # noqa: E731
        shown = f"{claim.span} [{_won(a.low)}, {'∞' if a.high is None else _won(a.high)})"
    elif claim.field == RATIO:
        r = claim.ratio
        cands, fname, fmt = _simple_cands(visible, lambda f: f.sales_ratio), "매출액대비(%)", lambda x: f"{x:g}"
        ok = lambda c: r.contains(c.value)  # noqa: E731
        near = lambda c: c.value > 0 and 1 / FAR_FACTOR <= r.value / c.value <= FAR_FACTOR  # noqa: E731
        dist = lambda c: abs(c.value - r.value)  # noqa: E731
        shown = f"{claim.span} [{r.low:g}, {r.high:g})"
    elif claim.field == PERIOD:
        p = claim.period
        cands = _simple_cands(visible, lambda f: (f.start_date, f.end_date) if (f.start_date or f.end_date) else None)
        cands = [c for c in cands if _date(c.value[0]) or _date(c.value[1])]
        fname, fmt = "계약기간", lambda se: f"{se[0]}~{se[1]}"
        ok = lambda c: _period_ok(p, c.value)  # noqa: E731
        near = lambda c: _period_distance_ok(p, c.value)  # noqa: E731
        dist = lambda c: 0  # noqa: E731
        shown = f"{claim.span} ({p.describe()})"
    else:
        return GoldVerdict(UNKNOWN, "unsupported_field")

    for want in (False, True):
        hits = [c for c in cands if c.corrected == want and ok(c)]
        if hits:
            best = sorted(hits, key=lambda c: (len(c.filings), c.kind))[0]
            return GoldVerdict(CORRECTED if want else MATCH, f"match_{best.kind}", _evidence(best, fname, fmt),
                               f"{shown} ∋ {fmt(best.value)}")

    withheld_open = [f for f in visible if f.status == "체결" and f.withheld
                     and not any(c.orig_rcept_no == f.rcept_no for c in visible if c.status == "정정")]
    if withheld_open:
        return GoldVerdict(UNKNOWN, "withheld", detail=f"유보 {', '.join(f.rcept_no for f in withheld_open)}")
    if not cands:
        if claim.field == AMOUNT and claim.amount.currency != "KRW":
            return GoldVerdict(UNKNOWN, "foreign_no_filing_value")
        return GoldVerdict(UNKNOWN, "no_filing_value")
    close = [c for c in cands if near(c)]
    if not close:
        best = min(cands, key=dist)
        return GoldVerdict(UNKNOWN, "far_from_filings", detail=f"{shown}, 가장 가까운 공시 값 {fmt(best.value)}")
    best = sorted(close, key=lambda c: (dist(c), c.corrected))[0]
    if claim.hint:
        return GoldVerdict(UNKNOWN, "other_contract_hint",
                           detail=f"'{claim.hint}' — 앞선·다른 계약일 수 있음. {shown} ∌ {fmt(best.value)}")
    return GoldVerdict(MISMATCH, "out_of_range", _evidence(best, fname, fmt), f"{shown} ∌ {fmt(best.value)}")

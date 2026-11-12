"""verify(기사, 기준일) → 판정 목록.

흐름: 주장 추출(LLM) → 기업 식별 → 후보 공시 조회(결정론: 기업·기간·기준일)
     → 정정 연결(재검색 1회) → 필드별 판정(숫자 필드는 결정론 동치 규칙).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from itertools import combinations
from typing import Callable, Optional

from xcheck.llm import LLM
from xcheck.verify.amounts import Amount, fmt_krw, parse_amount
from xcheck.verify.disclosures import DartStore, Filing, window
from xcheck.verify.extract import extract_claims
from xcheck.verify.schema import Article, Claim, Evidence, Verdict

LOOKBACK_DAYS = 3  # 기사는 공시일부터 3일 안에 나온다고 본다(사건 구성 규칙과 같음)
MAX_SAME_DAY_SUM = 5  # 같은 날 공시 합산 조합을 만들 최대 공시 수


@dataclass
class Context:
    as_of: date
    company_name: str
    filings: list[Filing]  # 기준일까지(같은 날 포함) 기간 안의 공급계약 공시


@dataclass
class Hypothesis:
    """공시에서 만들 수 있는 '기사 숫자 후보' 하나."""
    value: float
    label: str  # 맞으면 줄 라벨: 일치 / 정정 후 일치
    evidence: list[Evidence]
    how: str  # 사유 문장에 쓰는 설명


def verify(article: Article | dict, as_of: str | date, *, store: Optional[DartStore] = None,
           llm: Optional[LLM] = None) -> list[Verdict]:
    article = Article.model_validate(article) if isinstance(article, dict) else article
    as_of = date.fromisoformat(as_of) if isinstance(as_of, str) else as_of
    store = store or DartStore.from_env()
    llm = llm or LLM.from_env()

    company_name, claims = extract_claims(article, llm)
    company = store.company(stock_code=article.stock_code) if article.stock_code \
        else store.company(name=company_name)
    if company is None:
        who = article.stock_code or company_name or "?"
        return [_unknown(c, f"기업을 식별할 수 없음({who}): 대상 70개사 밖이거나 이름이 모호함") for c in claims]

    since, until = window(as_of, LOOKBACK_DAYS)
    ctx = Context(as_of=as_of, company_name=company.corp_name,
                  filings=store.contract_filings(company.corp_code, since, until))
    return [JUDGES.get(c.field, _unsupported)(c, ctx) for c in claims]


# ---------- 계약금액 ----------

def judge_amount(claim: Claim, ctx: Context) -> Verdict:
    amt = parse_amount(claim.span)
    if amt is None:
        return _unknown(claim, f"금액 표기를 원화로 해석할 수 없음('{claim.span}')")
    hyps = amount_hypotheses(ctx.filings)
    if not hyps:
        return _unknown(claim, f"기준일({ctx.as_of}) 이전 {LOOKBACK_DAYS}일 안에 접수된 "
                               f"{ctx.company_name} 공급계약 공시가 없음")
    rng = f"표기 정밀도 기준 {fmt_krw(amt.low)}~{fmt_krw(amt.high)}"
    for h in hyps:
        if amt.matches(h.value):
            return Verdict(claim=claim, label=h.label, evidence=h.evidence,
                           reason=f"{h.how}, 기사 '{claim.span}'({rng}) 범위 안")
    best = min(hyps, key=lambda h: abs(h.value - float(amt.krw)))
    return Verdict(claim=claim, label="불일치", evidence=best.evidence,
                   reason=f"가장 가까운 공시 값은 {best.how}, 기사 '{claim.span}'({rng}) 범위 밖")


def amount_hypotheses(filings: list[Filing]) -> list[Hypothesis]:
    """단순한 것부터: 원공시 단독 → 정정 반영 값 → 같은 날 공시 합산."""
    hyps: list[Hypothesis] = []
    signed = [f for f in filings if f.status == "체결" and f.amount_krw]
    corrections = [f for f in filings if f.status == "정정" and f.amount_krw]

    for f in signed:
        hyps.append(Hypothesis(f.amount_krw, "일치", [_ev(f)], f"공시 {fmt_krw(f.amount_krw)}"))
    for f in signed:  # 정정 재검색: 기간 안 원공시에 붙은 이후 정정
        later = [c for c in corrections if _corrects(c, f)]
        if later:
            last = later[-1]
            hyps.append(Hypothesis(last.amount_krw, "정정 후 일치", [_ev(f), _ev(last)],
                                   f"정정 후 계약금액 {fmt_krw(last.amount_krw)}"))
    for c in corrections:
        hyps.append(Hypothesis(c.amount_krw, "정정 후 일치", [_ev(c)], f"정정 후 계약금액 {fmt_krw(c.amount_krw)}"))
        if c.amount_delta:
            hyps.append(Hypothesis(c.amount_delta, "정정 후 일치", [_ev(c)],
                                   f"정정 증감분 {fmt_krw(c.amount_delta)}"))

    by_day: dict[date, list[Filing]] = {}
    for f in filings:
        if _contribution(f):
            by_day.setdefault(f.rcept_dt, []).append(f)
    for day, fs in by_day.items():
        fs.sort(key=lambda f: (f.status != "체결", f.rcept_no))  # 사유 문장은 체결 → 정정 순
        sizes = range(2, len(fs) + 1) if len(fs) <= MAX_SAME_DAY_SUM else [len(fs)]
        for k in sizes:
            for combo in combinations(fs, k):
                total = sum(_contribution(f) for f in combo)
                parts = " + ".join(
                    (f"같은 날 정정 증가분 {fmt_krw(_contribution(f))}" if f.status == "정정"
                     else f"공시 {fmt_krw(f.amount_krw)}") for f in combo)
                label = "정정 후 일치" if any(f.status == "정정" for f in combo) else "일치"
                hyps.append(Hypothesis(total, label, [_ev(f) for f in combo], f"{parts} = {fmt_krw(total)}"))
    return hyps


def _contribution(f: Filing) -> Optional[float]:
    """같은 날 합산에서 공시 하나가 보태는 금액: 체결은 계약금액, 정정은 증감분."""
    if f.status == "체결":
        return f.amount_krw
    if f.status == "정정":
        return f.amount_delta
    return None


def _corrects(c: Filing, f: Filing) -> bool:
    if c.rcept_dt < f.rcept_dt or c.rcept_no == f.rcept_no:
        return False
    if c.orig_rcept_no:
        return c.orig_rcept_no == f.rcept_no
    return (c.counterparty, c.contract_name) == (f.counterparty, f.contract_name)


def _ev(f: Filing) -> Evidence:
    if f.status == "정정" and f.amount_before is not None:
        note = f"정정 전 {f.amount_before:,.0f} → 정정 후 {f.amount_krw:,.0f}"
        if f.orig_rcept_no:
            note += f" (원공시 {f.orig_rcept_no})"
    else:
        note = None
    return Evidence(rcept_no=f.rcept_no, field="계약금액(원)", value=f.amount_krw,
                    rcept_dt=f.rcept_dt.isoformat(), note=note)


# ---------- 공통 ----------

def _unknown(claim: Claim, reason: str) -> Verdict:
    return Verdict(claim=claim, label="판단불가", evidence=[], reason=reason)


def _unsupported(claim: Claim, ctx: Context) -> Verdict:
    return _unknown(claim, f"'{claim.field}' 필드 판정은 아직 지원하지 않음")


# 필드별 판정기. 매출액 대비 비율·계약기간·계약상대방·계약 내용은 티켓 04에서 여기에 더한다.
JUDGES: dict[str, Callable[[Claim, Context], Verdict]] = {
    "계약금액": judge_amount,
}

"""verify(기사, 기준일) → 판정 목록.

흐름: 주장 추출(LLM) → 기업 식별 → 후보 공시 조회(결정론: 기업·기간·기준일)
     → 서술 필드 판정(LLM, 근거 span 필수) → 실명 상대방 불일치(기사 금액으로 대응 공시가 하나일 때)
     → 기사 상대방과 같은 상대방 공시로 좁힘
     → 정정 연결(재검색 1회) → 숫자 필드 판정(결정론 동치 규칙) → 사후 정정 플래그.

전망·추정, 여러 계약·기간 누적·합계 주장은 판정하지 않는다(판단불가).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from itertools import combinations
from typing import Callable, Optional

from xcheck.llm import LLM
from xcheck.verify.amounts import fmt_krw, parse_amount, parse_decimal
from xcheck.verify.disclosures import DartStore, Filing, window
from xcheck.verify.extract import extract_claims
from xcheck.verify.narrative import NARRATIVE_FIELDS, NarrativeResult, judge_narrative
from xcheck.verify.periods import length_months, parse_period
from xcheck.verify.schema import Article, Claim, Evidence, Verdict

# 판정 규칙·프롬프트(추출, 서술 판정)를 바꾸면 올린다. 실시간 분석의 판정 캐시 키(기사 URL, ENGINE_VERSION)라
# 올리면 다음 질문 때 다시 판정한다(xcheck.web.verdicts).
ENGINE_VERSION = "engine-2026-12-18"
LOOKBACK_DAYS = 3  # 기사는 공시일부터 3일 안에 나온다고 본다(사건 구성 규칙과 같음)
OTHER_CONTRACT_RATIO = 2.0  # 기사 금액이 모든 공시 값과 이 배수보다 더 다르면 다른 계약 금액으로 보고 판단불가
MAX_SAME_DAY_SUM = 5  # 같은 날 공시 합산 조합을 만들 최대 공시 수


@dataclass
class Context:
    as_of: date
    company_name: str
    filings: list[Filing]  # 판정에 쓸 공시: 기준일까지 기간 안, 기사 상대방이 있으면 같은 상대방 공시만
    all_filings: list[Filing] = field(default_factory=list)  # 기간 안 공시 전부
    narrative: NarrativeResult = field(default_factory=NarrativeResult)  # 서술 주장 LLM 판정
    no_match: Optional[str] = None  # 기사 상대방과 같은 상대방 공시가 없을 때 그 사유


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

    known = store.company(stock_code=article.stock_code) if article.stock_code else None
    company_name, claims = extract_claims(article, llm, subject=known.subject if known else None)
    company = known if article.stock_code else store.company(name=company_name)
    if company is None:
        who = article.stock_code or company_name or "?"
        return [_unknown(c, f"기업을 식별할 수 없음({who}): 공시 DB에 없는 기업이거나 이름이 모호함") for c in claims]

    since, until = window(as_of, LOOKBACK_DAYS)
    filings = store.contract_filings(company.corp_code, since, until)
    ctx = Context(as_of=as_of, company_name=company.corp_name, filings=filings, all_filings=filings)
    facts = [c for c in claims if c.kind == "사실"]
    ctx.narrative = judge_narrative(article, [c for c in facts if c.field in NARRATIVE_FIELDS], filings, llm)
    counterparty_claims = [c for c in facts if c.field == "계약상대방"]
    mismatch_on_pinned_filing(ctx, counterparty_claims, pinned_contract(facts, filings))
    narrow_to_counterparty(ctx, counterparty_claims)
    verdicts = [_not_a_fact(c) if c.kind != "사실" else JUDGES.get(c.field, _unsupported)(c, ctx)
                for c in claims]
    focus_narrative_evidence(verdicts, ctx)
    return flag_later_corrections(verdicts, ctx, store.corrections_after(company.corp_code, as_of))


def focus_narrative_evidence(verdicts: list[Verdict], ctx: Context) -> None:
    """서술 판정이 같은 상대방 공시를 여럿 인용하면 기사가 말하는 공시로 좁힌다.
    1) 같은 기사 숫자 주장이 맞은(일치·정정 후 일치) 공시와 겹치면 그 공시만,
    2) 일치 판정에 체결 공시가 있으면 체결 공시만(같은 상대방의 다른 계약 정정은 뺀다)."""
    status = {f.rcept_no: f.status for f in ctx.all_filings}
    matched = {e.rcept_no for v in verdicts if v.claim.field not in NARRATIVE_FIELDS
               and v.label in ("일치", "정정 후 일치") for e in v.evidence}
    for v in verdicts:
        if v.claim.field not in NARRATIVE_FIELDS or len(v.evidence) < 2:
            continue
        ev = [e for e in v.evidence if e.rcept_no in matched] or v.evidence
        if v.label == "일치":
            ev = [e for e in ev if status.get(e.rcept_no) == "체결"] or ev
        v.evidence = ev


def pinned_contract(facts: list[Claim], filings: list[Filing]) -> list[Filing]:
    """기사 금액(사실 주장)이 가리키는 공시가 계약 하나로 정해지면 그 계약의 공시들, 아니면 빈 목록.
    금액이 맞는 가설(단독·정정·같은 날 합산)의 근거 공시를 모두 모아 같은 계약 열쇠를 공유할 때만 하나로 본다."""
    hyps = amount_hypotheses(filings)
    hit: set[str] = set()
    for c in facts:
        amt = parse_amount(c.span) if c.field == "계약금액" else None
        if amt is not None:
            hit |= {e.rcept_no for h in hyps if amt.matches(h.value) for e in h.evidence}
    pinned = [f for f in filings if f.rcept_no in hit]
    if not pinned or not set.intersection(*(f.contract_keys for f in pinned)):
        return []
    return pinned


def mismatch_on_pinned_filing(ctx: Context, counterparty_claims: list[Claim], pinned: list[Filing]) -> None:
    """가이드 v2.1 §3 계약상대방 실명 ↔ 실명: 기사 금액으로 대응 공시가 하나로 정해지고, 서술 판정기가 그 계약의
    상대방이 다르다고 본 주장(라벨 불일치, 그 공시를 '분명히 다른 회사'로 넣음)은 불일치. 근거 = 그 공시 계약상대방
    (공시 필드 값 전체라 근거 span 검사와 같은 조건을 만족한다). 판정기가 기사 상대방을 다른 계약의 상대방으로 본
    경우(판단불가)는 그대로 둔다. 익명 공시는 판정기가 다른 회사로 넣지 않으므로 여기에 걸리지 않는다."""
    pinned_nos = {f.rcept_no for f in pinned}
    for c in counterparty_claims:
        v = ctx.narrative.verdicts.get(c.id)
        if v is not None and v.label in ("일치", "정정 후 일치"):
            continue
        others = ctx.narrative.other_by_claim.get(c.id, set())
        said_differs = ctx.narrative.raw_label.get(c.id) == "불일치"
        cited = [f for f in sorted(pinned, key=lambda f: f.status != "체결")
                 if said_differs and f.rcept_no in others and f.counterparty]
        if not cited:
            if v is not None and v.label == "불일치" and {e.rcept_no for e in v.evidence} & others - pinned_nos:
                # 판정기가 실명 다른 회사 공시로 바로 불일치를 냈지만 기사 금액이 그 공시를 가리키지 않는다
                ctx.narrative.verdicts[c.id] = Verdict(
                    claim=c, label="판단불가", evidence=[],
                    reason="기사 상대방과 같은 회사의 공시가 없고, 기사 금액으로 대응 공시를 하나로 정할 수 없음")
            continue
        f = cited[0]
        name = " ".join(f.counterparty.split())
        ctx.narrative.verdicts[c.id] = Verdict(
            claim=c, label="불일치",
            evidence=[Evidence(rcept_no=f.rcept_no, field="계약상대방", value=name, rcept_dt=f.rcept_dt.isoformat(),
                               note="기사 금액으로 정해진 대응 공시")],
            reason=f"기사 금액으로 대응 공시가 {f.rcept_no} 하나로 정해지는데 공시 계약상대방 '{name}'은(는) "
                   f"기사 상대방 '{c.span}'과(와) 다른 회사")


def narrow_to_counterparty(ctx: Context, counterparty_claims: list[Claim]) -> None:
    """기사가 상대방을 밝히면 숫자 필드는 같은 상대방 공시로만 판정한다.
    같은 3일 안에 다른 상대방과 맺은 계약 공시가 엉뚱하게 짝지어지는 일을 막는다.
    같은 상대방으로 확인된 공시가 있으면 그것만, 없으면 분명히 다른 상대방 공시만 뺀다
    (현지 법인명처럼 같은 회사인지 확인 못 한 공시는 남긴다)."""
    if not counterparty_claims or not ctx.filings:
        return
    matched = {e.rcept_no for c in counterparty_claims
               if (v := ctx.narrative.verdicts.get(c.id)) and v.label == "일치" for e in v.evidence}
    # 상대방 불일치로 판정한 대응 공시는 기사가 말하는 계약이라 숫자 판정에 남긴다
    pinned = {e.rcept_no for c in counterparty_claims
              if (v := ctx.narrative.verdicts.get(c.id)) and v.label == "불일치" for e in v.evidence}
    if matched:
        ctx.filings = [f for f in ctx.filings if f.rcept_no in matched]
    else:
        ctx.filings = [f for f in ctx.filings if f.rcept_no not in ctx.narrative.other_counterparty - pinned]
    if not ctx.filings:
        named = ", ".join(f"'{c.span}'" for c in counterparty_claims)
        others = ", ".join(dict.fromkeys(" ".join((f.counterparty or "?").split()) for f in ctx.all_filings))
        ctx.no_match = (f"기준일({ctx.as_of}) 이전 {LOOKBACK_DAYS}일 안에 기사 상대방 {named}과(와) 같은 상대방의 "
                        f"{ctx.company_name} 공급계약 공시가 없음(기간 안 공시 상대방: {others})")


def flag_later_corrections(verdicts: list[Verdict], ctx: Context, later: list[Filing]) -> list[Verdict]:
    """근거 공시의 계약에 기준일 이후 정정공시가 있으면 판정은 그대로 두고 플래그만 켠다."""
    by_no = {f.rcept_no: f for f in ctx.all_filings}
    for v in verdicts:
        keys = set().union(*(by_no[e.rcept_no].contract_keys for e in v.evidence if e.rcept_no in by_no))
        hits = [c.rcept_no for c in later if c.contract_keys & keys]
        if hits:
            v.corrected_after, v.later_corrections = True, hits
    return verdicts


# ---------- 계약금액 ----------

def judge_amount(claim: Claim, ctx: Context) -> Verdict:
    amt = parse_amount(claim.span)
    if amt is None:
        return _unknown(claim, f"금액 표기를 원화로 해석할 수 없음('{claim.span}')")
    hyps = amount_hypotheses(ctx.filings)
    if not hyps:
        return _no_filing(claim, ctx)
    rng = amt.describe()
    for h in hyps:
        if amt.matches(h.value):
            return Verdict(claim=claim, label=h.label, evidence=h.evidence,
                           reason=f"{h.how}, 기사 '{claim.span}'({rng}) 범위 안")
    best = min(hyps, key=lambda h: abs(h.value - float(amt.krw)))
    ratio = float(amt.krw) / best.value if best.value else float("inf")
    if not 1 / OTHER_CONTRACT_RATIO <= ratio <= OTHER_CONTRACT_RATIO:
        return _unknown(claim, f"기사 '{claim.span}'이(가) 가장 가까운 공시 값({best.how})과도 "
                               f"{OTHER_CONTRACT_RATIO:g}배 넘게 달라 같은 계약의 금액으로 보기 어려움"
                               f"(다른 계약·합계 금액일 가능성)")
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
        if c.amount_before and not any(_corrects(c, f) for f in signed):
            # 원공시는 기간 밖이고 정정 공시만 보일 때: 정정 전 금액 = 원공시 값
            hyps.append(Hypothesis(c.amount_before, "일치", [_ev(c)],
                                   f"정정 공시의 정정 전 계약금액(원공시 값) {fmt_krw(c.amount_before)}"))
        if c.amount_delta:
            hyps.append(Hypothesis(c.amount_delta, "정정 후 일치", [_ev(c)],
                                   f"정정 증감분 {fmt_krw(c.amount_delta)}"))

    for combo, total in same_day_sums(filings):
        parts = " + ".join(
            (f"같은 날 정정 증가분 {fmt_krw(_contribution(f))}" if f.status == "정정"
             else f"공시 {fmt_krw(f.amount_krw)}") for f in combo)
        label = "정정 후 일치" if any(f.status == "정정" for f in combo) else "일치"
        hyps.append(Hypothesis(total, label, [_ev(f) for f in combo], f"{parts} = {fmt_krw(total)}"))
    return hyps


def same_day_sums(filings: list[Filing]) -> list[tuple[tuple[Filing, ...], float]]:
    """같은 날 접수된 공시 2건 이상의 금액 합(체결은 계약금액, 정정은 증감분). 체결 → 정정 순으로 놓는다."""
    by_day: dict[date, list[Filing]] = {}
    for f in filings:
        if _contribution(f):
            by_day.setdefault(f.rcept_dt, []).append(f)
    sums = []
    for fs in by_day.values():
        fs.sort(key=lambda f: (f.status != "체결", f.rcept_no))
        sizes = range(2, len(fs) + 1) if len(fs) <= MAX_SAME_DAY_SUM else [len(fs)]
        for k in sizes:
            for combo in combinations(fs, k):
                sums.append((combo, sum(_contribution(f) for f in combo)))
    return sums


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


# ---------- 매출액 대비 비율 ----------

def judge_ratio(claim: Claim, ctx: Context) -> Verdict:
    r = parse_decimal(claim.span, unit="%")
    if r is None:
        return _unknown(claim, f"비율 표기를 해석할 수 없음('{claim.span}')")
    claim.value, claim.unit = float(r.value), "%"
    hyps = ratio_hypotheses(ctx.filings)
    if not hyps:
        return _no_filing(claim, ctx)
    return _pick(claim, hyps, r, rng=f"표기 자릿수 기준 {r.low}~{r.high}%")


def ratio_hypotheses(filings: list[Filing]) -> list[Hypothesis]:
    hyps = []
    for f in sorted(filings, key=lambda f: f.status != "체결"):
        if f.sales_ratio is None or f.status == "해지":
            continue
        label = "정정 후 일치" if "매출액 대비 비율" in f.changed else "일치"
        hyps.append(Hypothesis(f.sales_ratio, label, [_ratio_ev(f)], f"공시 매출액 대비 {f.sales_ratio}%"))
    for combo, total in same_day_sums(filings):  # 같은 날 합산 금액 ÷ 체결 공시의 최근 매출액
        base = next((f.recent_sales for f in combo if f.status == "체결" and f.recent_sales), None)
        if base:
            ratio = round(total / base * 100, 2)
            label = "정정 후 일치" if any(f.status == "정정" for f in combo) else "일치"
            hyps.append(Hypothesis(ratio, label, [_ratio_ev(f) for f in combo],
                                   f"같은 날 합산 {fmt_krw(total)} ÷ 최근 매출액 {fmt_krw(base)} = {ratio}%"))
    return hyps


def _ratio_ev(f: Filing) -> Evidence:
    return Evidence(rcept_no=f.rcept_no, field="매출액 대비(%)", value=f.sales_ratio, rcept_dt=f.rcept_dt.isoformat())


# ---------- 계약기간 ----------

def judge_period(claim: Claim, ctx: Context) -> Verdict:
    w = parse_period(claim.span)
    if w is None:
        return _unknown(claim, f"계약기간 표기를 해석할 수 없음('{claim.span}')")
    fs = [f for f in sorted(ctx.filings, key=lambda f: f.status != "체결")
          if f.status != "해지" and (f.start_date or f.end_date)]
    if not fs:
        return _no_filing(claim, ctx)
    for f in fs:
        if w.matches(f.start_date, f.end_date):
            label = "정정 후 일치" if "계약기간" in f.changed else "일치"
            return Verdict(claim=claim, label=label, evidence=[_period_ev(f)],
                           reason=f"공시 계약기간 {_period(f)}, 기사 '{claim.span}'({w.describe()}) 범위 안")
    f = fs[0]
    return Verdict(claim=claim, label="불일치", evidence=[_period_ev(f)],
                   reason=f"공시 계약기간 {_period(f)}, 기사 '{claim.span}'({w.describe()}) 범위 밖")


def _period(f: Filing) -> str:
    n = length_months(f.start_date, f.end_date)
    return f"{f.start_date or '?'} ~ {f.end_date or '?'}" + (f"(약 {n:g}개월)" if n else "")


def _period_ev(f: Filing) -> Evidence:
    return Evidence(rcept_no=f.rcept_no, field="계약기간", value=_period(f), rcept_dt=f.rcept_dt.isoformat())


# ---------- 계약상대방 · 계약 내용 (LLM) ----------

def judge_narrative_claim(claim: Claim, ctx: Context) -> Verdict:
    if claim.id in ctx.narrative.verdicts:
        return ctx.narrative.verdicts[claim.id]
    if ctx.all_filings:
        return _unknown(claim, "서술 판정기가 이 주장에 대한 판정을 내지 않음")
    return _no_filing(claim, ctx)


# ---------- 공통 ----------

def _pick(claim: Claim, hyps: list[Hypothesis], written, rng: str) -> Verdict:
    """단순한 가설부터 기사 값의 표기 범위에 드는 첫 가설을 고른다. 없으면 가장 가까운 가설로 불일치."""
    for h in hyps:
        if written.matches(h.value):
            return Verdict(claim=claim, label=h.label, evidence=h.evidence,
                           reason=f"{h.how}, 기사 '{claim.span}'({rng}) 범위 안")
    best = min(hyps, key=lambda h: abs(h.value - float(written.value)))
    return Verdict(claim=claim, label="불일치", evidence=best.evidence,
                   reason=f"가장 가까운 공시 값은 {best.how}, 기사 '{claim.span}'({rng}) 범위 밖")


def _no_filing(claim: Claim, ctx: Context) -> Verdict:
    if ctx.no_match:
        return _unknown(claim, ctx.no_match)
    return _unknown(claim, f"기준일({ctx.as_of}) 이전 {LOOKBACK_DAYS}일 안에 접수된 "
                           f"{ctx.company_name} 공급계약 공시가 없음")



def _unknown(claim: Claim, reason: str) -> Verdict:
    return Verdict(claim=claim, label="판단불가", evidence=[], reason=reason)


NOT_A_FACT = {
    "전망·추정": "기사가 전망·추정으로 쓴 내용이라 공시와 대조하지 않음",
    "누적·합계": "여러 계약·기간을 합친 누적·합계 주장이라 판정하지 않음"
                 "(합산은 같은 기업·같은 날 공시만 허용)",
}


def _not_a_fact(claim: Claim) -> Verdict:
    return _unknown(claim, NOT_A_FACT[claim.kind])


def _unsupported(claim: Claim, ctx: Context) -> Verdict:
    return _unknown(claim, f"'{claim.field}' 필드 판정은 아직 지원하지 않음")


# 필드별 판정기: 숫자 필드는 결정론 동치 규칙, 서술 필드는 LLM 판정(근거 span 검사).
JUDGES: dict[str, Callable[[Claim, Context], Verdict]] = {
    "계약금액": judge_amount,
    "매출액 대비 비율": judge_ratio,
    "계약기간": judge_period,
    "계약상대방": judge_narrative_claim,
    "계약 내용": judge_narrative_claim,
}

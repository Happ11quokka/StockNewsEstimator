"""과거 재무 정리: OpenDART 전체 재무제표 → 최근 5년의 매출·영업이익·투하자본, 순부채, 주식 수. LLM 없음.

계정 이름은 회사마다 다르다. 규칙은 실제 사업보고서(2025 사업연도, 비금융 상장사 30곳 남짓)의 재무상태표를 보고 정했다.
- 차입금은 표준 코드 없이 적는 회사가 있어(삼성전자) 이름으로 찾는다.
- 차입금을 '금융부채' 한 줄에 넣는 회사가 있다(셀트리온, 한국전력). 차입 줄이 하나도 없을 때만 그 줄을 부채로 보고 notes 에 적는다.
- 어느 줄을 썼는지 items 에 남겨 화면에 보인다.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from xcheck.dart_api.client import DartApiError, DartClient
from xcheck.research.dart_text import PeriodicReport, filing_url, periodic_reports
from xcheck.research.types import Company, EvidenceStore, Value

from .model import DEFAULTS, Anchor

KIND = "재무 정리"
MIN_YEARS = 3
ANNUAL, HALF = "11011", "11012"
COLUMNS = (("thstrm_amount", 0), ("frmtrm_amount", 1), ("bfefrmtrm_amount", 2))
DEFAULT_TAX = 25.0
TAX_RANGE = (15.0, 27.5)
DEFAULT_SPREAD = 1.5  # 이자비용을 찾지 못했을 때 무위험이자율에 더하는 값(가정)

_DEBT = re.compile(r"차입금|차입부채|사채|리스부채|유동성장기부채")
_NOT_DEBT = re.compile(r"파생|할인|할증|자산")
_FINANCIAL_DEBT = re.compile(r"(?<!비)금융부채")
_ASSET = re.compile(r"현금및현금성자산|(?<!비)금융자산|금융상품|관계기업|공동기업")
_NOT_ASSET = re.compile(r"채권|부채|차입|사채|파생|손익$|자본")
_INTANGIBLE = re.compile(r"영업권|무형자산")
_LENDING = re.compile(r"금융업채권|대출채권|예수부채")
LENDING_SHARE = 0.2  # 금융업 자산·예수부채가 자산의 이만큼을 넘으면 영업과 금융의 부채를 가를 수 없다
CAPITAL_RANGE = (0.3, 5.0)  # 매출/투하자본. 합병 직후나 자산이 거의 없는 회사의 극단값을 막는다
_CASH_ID = "ifrs-full_CashAndCashEquivalents"  # 이름을 '현금과예금' 처럼 적는 회사가 있어 코드로도 찾는다
_HELD_ASSET = "ifrs-full_NoncurrentAssetsOrDisposalGroupsClassifiedAsHeldForSale"
_HELD_DEBT = "ifrs-full_LiabilitiesIncludedInDisposalGroupsClassifiedAsHeldForSale"
_FINANCE_NAME = re.compile(r"^신한지주$|금융|은행|보험|증권|캐피탈|카드|저축|생명|화재|손해|투자신탁|자산운용|리츠$|부동산투자회사|스팩\d*호?$|기업인수목적")
_HOLDING_NAME = re.compile(r"지주|홀딩스")


def plain(name: str) -> str:
    return re.sub(r"\s", "", name)


def amount(text: str | None) -> float | None:
    try:
        return float(Decimal((text or "").replace(",", "").strip()))
    except InvalidOperation:
        return None


@dataclass
class Year:
    year: int
    revenue: float | None = None
    operating_profit: float | None = None
    pretax: float | None = None
    tax: float | None = None
    interest: float | None = None
    non_operating: float | None = None
    debt: float | None = None
    minority: float = 0.0
    intangible: float = 0.0  # 무형자산과 영업권
    lending_share: float = 0.0
    equity: float | None = None  # 비지배지분을 포함한 자본총계
    items: dict = field(default_factory=dict)  # {"debt": [[이름, 금액]], "non_operating": [...]}

    @property
    def invested_capital(self) -> float | None:
        if None in (self.equity, self.debt, self.non_operating):
            return None
        return self.equity + self.debt - self.non_operating

    @property
    def margin(self) -> float | None:
        return self.operating_profit / self.revenue * 100 if self.revenue and self.operating_profit is not None else None


@dataclass
class Baseline:
    years: list[Year] = field(default_factory=list)  # 오래된 해부터
    scope: str = ""                                  # 연결 / 별도
    shares: float | None = None
    shares_date: str = ""
    sources: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)   # 읽는 사람이 알아야 할 한계
    blocked: str | None = None                       # 주당 가치를 내지 않는 이유
    evidence_id: str = ""

    @property
    def last(self) -> Year:
        return self.years[-1]

    def growths(self) -> list[float]:
        return [(b.revenue / a.revenue - 1) * 100 for a, b in zip(self.years, self.years[1:]) if a.revenue and b.revenue and b.year == a.year + 1]

    def margins(self) -> list[float]:
        return [y.margin for y in self.years if y.margin is not None]

    def tax_rate(self) -> tuple[float, str]:
        rates = [y.tax / y.pretax * 100 for y in self.years if y.pretax and y.pretax > 0 and y.tax is not None]
        if not rates:
            return DEFAULT_TAX, "과거 세율을 계산할 수 없어 25%로 가정"
        rate = min(max(statistics.median(rates), TAX_RANGE[0]), TAX_RANGE[1])
        return round(rate, 1), f"과거 실효세율의 중앙값({TAX_RANGE[0]:g}~{TAX_RANGE[1]:g}% 안으로 맞춤)"

    def sales_to_capital(self) -> float | None:
        """매출 / (투하자본 - 무형자산·영업권)의 중앙값. 인수로 생긴 영업권은 앞으로의 성장에 다시 드는 돈이 아니라서 뺀다.
        남는 자본이 0 이하인 해는 자산이 거의 필요 없는 것으로 보고 상한을 쓴다."""
        low, high = CAPITAL_RANGE
        ratios = []
        for y in self.years:
            if y.revenue and y.invested_capital is not None:
                used = y.invested_capital - y.intangible
                ratios.append(min(max(y.revenue / used, low), high) if used > 0 else high)
        return round(statistics.median(ratios), 2) if ratios else None

    def cost_of_debt(self, rf: float) -> tuple[float, str]:
        fallback = rf + DEFAULT_SPREAD, f"이자비용에서 계산할 수 없어 무위험이자율 + {DEFAULT_SPREAD}%p로 가정"
        if len(self.years) < 2 or not self.last.interest or not self.last.debt:
            return fallback
        debts = [y.debt for y in self.years[-2:] if y.debt]
        rate = abs(self.last.interest) / (sum(debts) / len(debts)) * 100
        return (round(rate, 1), "마지막 해의 이자비용 ÷ 평균 부채") if 1.0 <= rate <= 15.0 else fallback

    def anchor(self, as_of: date) -> Anchor:
        y = self.last
        return Anchor(revenue=y.revenue, non_operating=y.non_operating, debt=y.debt, minority=y.minority,
                      book_equity=y.equity - y.minority, shares=self.shares,
                      elapsed_years=max(0, (as_of - date(y.year, 12, 31)).days) / 365)

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "Baseline":
        return cls(**{**d, "years": [Year(**y) for y in d["years"]]})


def is_financial(name: str, induty: str) -> bool:
    """은행·보험·증권 등. 64992(지주회사)에는 금융지주와 일반지주가 함께 있어 이름으로 가른다."""
    if induty.startswith("64992"):
        return bool(_FINANCE_NAME.search(name))
    return induty[:2] in ("64", "65", "66") or bool(re.search(r"기업인수목적|스팩\d*호?$|리츠$|부동산투자회사", name))


def is_holding(name: str, induty: str) -> bool:
    return induty.startswith("64992") or bool(_HOLDING_NAME.search(name))


def read_year(rows: list[dict], column: str, year: int) -> Year:
    """한 보고서의 한 열(당기·전기·전전기) → Year. 손익은 IS 를 먼저, 없으면 CIS."""
    y = Year(year)
    income = [r for r in rows if r["sj_div"] == "IS"] or [r for r in rows if r["sj_div"] == "CIS"]
    balance = [r for r in rows if r["sj_div"] == "BS"]
    cash = [r for r in rows if r["sj_div"] == "CF"]

    def pick(where: list[dict], ids: tuple[str, ...], name: str | None = None) -> float | None:
        for wanted in ids:
            for r in where:
                if r["account_id"] == wanted and (v := amount(r.get(column))) is not None:
                    return v
        if name:
            for r in where:
                if re.search(name, re.sub(r"^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩIVX\d]+\.", "", plain(r["account_nm"]))) and (v := amount(r.get(column))) is not None:
                    return v
        return None

    y.revenue = pick(income, ("ifrs-full_Revenue",), r"^(매출액|매출|영업수익|수익\(매출액\))$")
    y.operating_profit = pick(income, ("dart_OperatingIncomeLoss", "ifrs-full_ProfitLossFromOperatingActivities"), r"^영업(이익|손실|손익)")
    y.pretax = pick(income, ("ifrs-full_ProfitLossBeforeTax",), r"^법인세비용차감전")
    y.tax = pick(income, ("ifrs-full_IncomeTaxExpenseContinuingOperations",), r"^법인세비용(?!차감전)")
    y.interest = (pick(cash, ("dart_AdjustmentsForInterestExpenses", "ifrs-full_AdjustmentsForInterestExpense"), r"^이자비용$")
                  or pick(income, ("ifrs-full_InterestExpense",), r"^이자비용$")
                  or pick(cash, ("ifrs-full_InterestPaidClassifiedAsOperatingActivities",
                                 "ifrs-full_InterestPaidClassifiedAsFinancingActivities"), r"^이자의?지급"))
    y.equity = pick(balance, ("ifrs-full_Equity",), r"^자본총계$")
    y.minority = pick(balance, ("ifrs-full_NoncontrollingInterests",), r"^비지배(주주)?지분$") or 0.0
    if not any(amount(r.get(column)) is not None for r in balance):
        return y

    def matched(wanted: re.Pattern, unwanted: re.Pattern) -> list[list]:
        return [[r["account_nm"].strip(), v] for r in balance if wanted.search(plain(r["account_nm"])) and not unwanted.search(plain(r["account_nm"]))
                and r["account_id"] not in (_HELD_ASSET, _HELD_DEBT) and (v := amount(r.get(column)))]

    total = pick(balance, ("ifrs-full_Assets",), r"^자산총계$")
    y.intangible = sum(v for _, v in matched(_INTANGIBLE, re.compile("부채|채권")))
    lending = sum(v for _, v in matched(_LENDING, re.compile("충당금")))
    y.lending_share = lending / total if total else 0.0
    debt = matched(_DEBT, _NOT_DEBT)
    if not any(not re.search("리스부채", plain(n)) for n, _ in debt) and (other := matched(_FINANCIAL_DEBT, _NOT_DEBT)):
        debt += other
        y.items["debt_from_financial_liabilities"] = True
    assets = matched(_ASSET, _NOT_ASSET)
    cash_row = next((r for r in balance if r["account_id"] == _CASH_ID), None)
    if cash_row and not any(n == cash_row["account_nm"].strip() for n, _ in assets) and (v := amount(cash_row.get(column))):
        assets.append([cash_row["account_nm"].strip(), v])
    y.items["cash_found"] = cash_row is not None or any("현금" in n for n, _ in assets)
    held = (pick(balance, (_HELD_ASSET,)) or 0.0) - (pick(balance, (_HELD_DEBT,)) or 0.0)
    if held:
        assets.append(["매각예정 순자산", held])
    y.debt, y.non_operating = sum(v for _, v in debt), sum(v for _, v in assets)
    y.items |= {"debt": debt, "non_operating": assets}
    return y


def build(dart: DartClient, company: Company, as_of: date, evidence: EvidenceStore) -> Baseline:
    """과거 재무를 정리하고 근거 하나로 적는다. 주당 가치를 낼 수 없으면 blocked 에 이유를 남긴다(예외가 아니다)."""
    out = Baseline()
    info = dart.company_info(company.corp_code)
    listed = periodic_reports(dart, company.corp_code, as_of.year - 6, as_of)
    annual = [r for r in listed if r.kind == "사업보고서"]
    if is_holding(company.name, str(info.get("induty_code") or "")):
        out.blocked = "지주회사는 자회사 지분을 따로 평가해야 해서 주당 가치를 계산하지 않았습니다"
    if not annual:
        out.blocked = out.blocked or "기준일까지 나온 사업보고서를 찾지 못했습니다"
        return out
    if annual[0].month != 12:
        out.blocked = "12월 결산이 아닌 회사는 주당 가치 계산을 지원하지 않습니다"
        return out
    latest = annual[0].year
    by_year: dict[int, Year] = {}
    used: dict[str, PeriodicReport] = {}
    currency = None
    for report_year in (latest, latest - 2):  # 한 보고서에 3년이 있다. 겹치는 해로 재작성 여부를 본다
        for scope, code in ((out.scope, {"연결": "CFS", "별도": "OFS"}.get(out.scope)),) if out.scope else (("연결", "CFS"), ("별도", "OFS")):
            rows = dart.financial_statements(company.corp_code, report_year, ANNUAL, code)
            if rows:
                out.scope = scope
                break
        known = {r.rcept_no: r for r in annual}
        if not rows or not {r["rcept_no"] for r in rows} <= set(known):
            if rows:
                out.notes.append(f"{report_year} 사업보고서의 값은 기준일 뒤에 정정된 것일 수 있어 쓰지 않았습니다")
            continue
        used |= {r["rcept_no"]: known[r["rcept_no"]] for r in rows}
        currency = rows[0].get("currency") or "KRW"
        for column, back in COLUMNS:
            y = read_year(rows, column, report_year - back)
            if y.revenue is None and y.equity is None:
                continue
            old = by_year.get(y.year)
            if old is None:
                by_year[y.year] = y
            elif old.revenue and y.revenue and abs(old.revenue / y.revenue - 1) > 0.05:
                out.notes.append(f"{y.year}년 매출이 뒤 보고서에서 다시 작성됐습니다. 그 앞 해와는 기준이 다를 수 있습니다")
    out.years = [by_year[k] for k in sorted(by_year)][-5:]
    _shares(dart, company, as_of, listed, out)
    if not out.years:
        out.blocked = out.blocked or "재무제표를 찾지 못했습니다"
        return out
    _notes(out, latest, currency)
    out.sources = [{"name": r.name, "date": r.date, "url": filing_url(r.rcept_no)} for r in used.values()]
    out.evidence_id = _evidence(out, used, evidence)
    return out


def _shares(dart: DartClient, company: Company, as_of: date, listed: list[PeriodicReport], out: Baseline) -> None:
    """가장 최근 반기·사업보고서의 유통주식수(보통주 + 우선주)."""
    known = {r.rcept_no for r in listed}
    for r in [r for r in listed if r.kind in ("사업보고서", "반기보고서")][:6]:
        try:
            rows = dart.share_counts(company.corp_code, r.year, ANNUAL if r.kind == "사업보고서" else HALF)
        except DartApiError:
            continue
        rows = [x for x in rows if x.get("rcept_no") in known]
        total = next((x for x in rows if x.get("se") == "합계"), {})
        if count := amount(total.get("distb_stock_co")):
            out.shares, out.shares_date = count, total.get("stlm_dt") or r.date
            return


def _notes(out: Baseline, latest: int, currency: str | None) -> None:
    last = out.last
    if last.items.get("debt_from_financial_liabilities"):
        out.notes.append("차입금이 따로 적혀 있지 않아 금융부채 전체를 부채로 봤습니다. 실제 차입금보다 클 수 있습니다")
    if last.items.get("cash_found") is False:
        out.notes.append("재무상태표에서 현금을 찾지 못해 영업 밖 자산에서 빠졌을 수 있습니다")
    if not any("리스부채" in plain(n) for n, _ in last.items.get("debt", [])):
        out.notes.append("재무상태표에 리스부채가 따로 적혀 있지 않아 부채에서 빠졌을 수 있습니다")
    if not out.blocked:
        usable = [y for y in out.years if y.revenue and y.operating_profit is not None]
        if currency not in (None, "KRW"):
            out.blocked = "재무제표가 원화가 아니어서 주당 가치를 계산하지 않았습니다"
        elif len(usable) < MIN_YEARS:
            out.blocked = f"비교할 수 있는 실적이 {len(usable)}년뿐이라 주당 가치를 계산하지 않았습니다"
        elif last.year != latest or not last.revenue or last.operating_profit is None:
            out.blocked = "마지막 사업연도의 실적을 확인하지 못했습니다"
        elif last.debt is None or last.equity is None:
            out.blocked = "마지막 사업연도의 순부채를 확인하지 못했습니다"
        elif not out.shares:
            out.blocked = "유통주식수를 확인하지 못했습니다"
        elif last.lending_share > LENDING_SHARE:
            out.blocked = "금융업 자산이 커서 영업에 쓰는 부채와 금융업 부채를 가를 수 없습니다"
        elif out.sales_to_capital() is None:
            out.blocked = "투하자본을 확인하지 못했습니다"


def _evidence(out: Baseline, used: dict[str, PeriodicReport], store: EvidenceStore) -> str:
    """정리한 값을 근거로 적는다. 글이 쓸 수 있는 수치는 모두 values 에 있다."""
    values, lines = [], []

    def add(key: str, v: float | None, unit: str, label: str, year: int | None) -> None:
        if v is None:
            return
        digits = 0 if unit in ("원", "주") else 2
        values.append(Value(key, f"{v:.{digits}f}", unit, label, year, 4 if year else None))
        lines.append(f"{label}: {v:,.{digits}f}{unit}")

    for prev, y in zip([None, *out.years], out.years):
        n = y.year
        add(f"매출{n}", y.revenue, "원", f"{n}년 매출", n)
        add(f"영업이익{n}", y.operating_profit, "원", f"{n}년 영업이익", n)
        add(f"영업이익률{n}", y.margin, "%", f"{n}년 영업이익률", n)
        if prev and prev.revenue and y.revenue and n == prev.year + 1:
            add(f"성장률{n}", (y.revenue / prev.revenue - 1) * 100, "%", f"{n}년 매출 성장률", n)
        add(f"투하자본{n}", y.invested_capital, "원", f"{n}년 말 투하자본", n)
    n = out.last.year
    add("부채", out.last.debt, "원", f"{n}년 말 부채(차입금·사채·리스)", n)
    add("영업밖자산", out.last.non_operating, "원", f"{n}년 말 영업 밖 자산(현금·금융자산·관계기업 투자)", n)
    add("주식수", out.shares, "주", f"유통주식수({out.shares_date})", None)
    add("이자비용", abs(out.last.interest) if out.last.interest else None, "원", f"{n}년 이자비용", n)
    for key, (rate, why) in {"세율": out.tax_rate(), "차입이자율": out.cost_of_debt(DEFAULTS["rf"])}.items():
        add(key, rate, "%", f"기본 {key}({why})", None)
    add("매출투하자본", out.sales_to_capital(), "배", "기본 매출/투하자본(과거 중앙값, 무형자산·영업권 제외)", None)
    src = max(used.values(), key=lambda r: (r.year, r.rcept_dt))
    return store.add(kind=KIND, title=f"{out.scope} 재무제표로 정리한 과거 실적 · {src.name}", date=src.date, url=filing_url(src.rcept_no),
                     content="\n".join(lines), source_id=src.rcept_no, values=tuple(values), quotable=False).id

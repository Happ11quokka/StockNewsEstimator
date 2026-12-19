"""스냅샷의 공식 수치에서 문항과 정답을 만든다(네트워크·LLM 없음, 같은 스냅샷이면 같은 결과).

규칙은 benchmarks/kr_numeric/README.md. 정답을 하나로 정할 수 없으면 Drop 을 던지고 이유를 남긴다.
에이전트의 재무·계산 도구(티켓 03)와 코드를 나눠 쓰지 않는다.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Callable

PER_TEMPLATE = 5
STEP = 7
CLOSE = Decimal("0.001")   # 같은 값으로 보는 상대 차이(0.1%)

REV = "ifrs-full_Revenue"
COGS = "ifrs-full_CostOfSales"
GROSS = "ifrs-full_GrossProfit"
OP = "dart_OperatingIncomeLoss"
PRETAX = "ifrs-full_ProfitLossBeforeTax"
TAX = "ifrs-full_IncomeTaxExpenseContinuingOperations"
CONT = "ifrs-full_ProfitLossFromContinuingOperations"
NET = "ifrs-full_ProfitLoss"
OWNERS = "ifrs-full_ProfitLossAttributableToOwnersOfParent"
INVENTORY = "ifrs-full_Inventories"
CFO = "ifrs-full_CashFlowsFromUsedInOperatingActivities"
CAPEX = "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"

REPORT_NAMES = {("2025", "11011"): "사업보고서 (2025.12)", ("2024", "11011"): "사업보고서 (2024.12)",
                ("2023", "11011"): "사업보고서 (2023.12)", ("2026", "11012"): "반기보고서 (2026.06)",
                ("2026", "11014"): "분기보고서 (2026.09)"}
COLUMNS = {"2025": "thstrm_amount", "2024": "frmtrm_amount", "2023": "bfefrmtrm_amount"}


class Drop(Exception):
    """이 기업으로는 정답을 하나로 정할 수 없다."""


def _close(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= CLOSE * max(abs(a), abs(b))


class Figures:
    """기업 하나의 공식 수치. 값을 꺼낼 때마다 출처를 쌓는다."""

    def __init__(self, snapshot: dict, corp_code: str):
        self.as_of = snapshot["as_of"].replace("-", "")
        self.facts = [f for f in snapshot["facts"] if f["corp_code"] == corp_code]
        self.filings = [f for f in snapshot["filings"] if f["corp_code"] == corp_code]
        self.sources: list[dict] = []

    def _check_filing(self, fact: dict) -> str:
        """기준일까지 정정 없이 하나로 확정된 보고서의 값인지 보고 접수일을 돌려준다."""
        name = REPORT_NAMES[(fact["year"], fact["report"])]
        if any("기재정정" in f["report_nm"] and f["report_nm"].endswith(name) and f["rcept_dt"] <= self.as_of
               for f in self.filings):
            raise Drop(f"{name} 기재정정 있음")
        date = next((f["rcept_dt"] for f in self.filings if f["rcept_no"] == fact["rcept_no"]), None)
        if date is None or date > self.as_of:
            raise Drop(f"{name} 값의 접수번호를 기준일까지의 공시 목록에서 찾지 못함")
        return date

    def _cite(self, fact: dict, what: str, column: str) -> None:
        self.sources.append({
            "api": fact["api"], "report": REPORT_NAMES[(fact["year"], fact["report"])],
            "rcept_no": fact["rcept_no"], "rcept_dt": self._check_filing(fact),
            **({"fs": fact["fs"], "account_id": fact["account_id"]} if "fs" in fact else {}),
            "item": what, "column": column, "value": fact[column],
            "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={fact['rcept_no']}"})

    def _find(self, account: str, year: str, report: str, fs: str) -> list[dict]:
        return [f for f in self.facts if f["api"] == "fnlttSinglAcntAll" and f["account_id"] == account
                and (f["year"], f["report"], f["fs"]) == (year, report, fs)]

    def amount(self, account: str, column: str = "thstrm_amount", *, year: str = "2025", report: str = "11011",
               fs: str = "CFS", cite: bool = True) -> Decimal:
        rows = self._find(account, year, report, fs)
        where = f"{year}/{report}/{fs}"
        if len(rows) != 1 or not rows[0].get(column):
            raise Drop(f"{account} 이(가) {where} 에 {len(rows)}줄이거나 값이 빔")
        if rows[0]["currency"] != "KRW":
            raise Drop(f"{where} 통화가 {rows[0]['currency']}")
        if cite:
            self._cite(rows[0], rows[0]["account_nm"], column)
        return Decimal(rows[0][column].replace(",", ""))

    def yearly(self, account: str, year: str) -> Decimal:
        """2025년 사업보고서에 적힌 그해(당기·전기·전전기) 값. 그해 사업보고서 값과 다르면 재작성으로 보고 뺀다."""
        value = self.amount(account, COLUMNS[year])
        if year != "2025":
            original = self.amount(account, year=year, cite=False)
            if not _close(abs(value), abs(original)):
                raise Drop(f"{account} {year}년 값 재작성: {original} → {value}")
        return value

    def item(self, api: str, se: str, column: str) -> Decimal:
        rows = [f for f in self.facts if f["api"] == api and f["se"] == se]
        if len(rows) != 1 or (rows[0][column] or "-") == "-":
            raise Drop(f"{api} '{se}' {column} 값이 없거나 여러 줄")
        self._cite(rows[0], se, column)
        return Decimal(rows[0][column].replace(",", ""))


def _amount_slot(period: str, value: Decimal) -> dict:
    value = value.quantize(Decimal(1))
    tolerance = max((abs(value) * Decimal("0.005")).quantize(Decimal(1)), Decimal(50_000_000))
    return {"period": period, "value": str(value), "unit": "원", "tolerance": str(tolerance)}


def _slot(period: str, value: Decimal, unit: str, tolerance: str, digits: str = "0.0001") -> dict:
    return {"period": period, "value": str(value.quantize(Decimal(digits))), "unit": unit, "tolerance": tolerance}


def _positive(value: Decimal, what: str) -> Decimal:
    if value <= 0:
        raise Drop(f"{what} 이(가) 0 이하: {value}")
    return value


def annual_op(f: Figures) -> list[dict]:
    return [_amount_slot("2025", f.amount(OP))]


def quarter_revenue(f: Figures) -> list[dict]:
    three = f.amount(REV, year="2026", report="11014")
    nine = f.amount(REV, "thstrm_add_amount", year="2026", report="11014")
    six = f.amount(REV, "thstrm_add_amount", year="2026", report="11012")
    if not _close(three, nine - six):
        raise Drop(f"3개월 값 {three} 이 누적 차이 {nine - six} 와 다름")
    return [_amount_slot("2026Q3", three)]


def separate_net(f: Figures) -> list[dict]:
    return [_amount_slot("2025", f.amount(NET, fs="OFS"))]


def float_shares(f: Figures) -> list[dict]:
    rows = [x for x in f.facts if x["api"] == "stockTotqySttus"]
    if len(rows) != 1 or rows[0]["stlm_dt"] != "2025-12-31":
        raise Drop("보통주 줄이 하나가 아니거나 기준 시점이 2025-12-31 이 아님")
    row = rows[0]
    number = {k: Decimal((row[k] or "-").replace(",", "").replace("-", "") or 0)
              for k in ("istc_totqy", "tesstk_co", "distb_stock_co")}
    if number["istc_totqy"] - number["tesstk_co"] != number["distb_stock_co"]:
        raise Drop("발행주식총수 − 자기주식수 ≠ 유통주식수")
    value = _positive(number["distb_stock_co"], "유통주식수")
    f._cite(row, row["se"], "distb_stock_co")
    return [_slot("2025-12-31", value, "주", str((value / 1000).quantize(Decimal(1))), "1")]


def revenue_cagr(f: Figures) -> list[dict]:
    first, last = _positive(f.yearly(REV, "2023"), "매출액"), _positive(f.yearly(REV, "2025"), "매출액")
    return [_slot("2023-2025", ((last / first).sqrt() - 1) * 100, "%", "0.1")]


def _gross(f: Figures) -> tuple[Decimal, Decimal]:
    revenue, cogs, gross = _positive(f.amount(REV), "매출액"), abs(f.amount(COGS)), f.amount(GROSS)
    if not _close(revenue - cogs, gross):
        raise Drop("매출액 − 매출원가 ≠ 매출총이익")
    return revenue, gross


def inventory_turnover(f: Figures) -> list[dict]:
    _gross(f)
    f.sources.clear()
    average = _positive((f.yearly(INVENTORY, "2025") + f.yearly(INVENTORY, "2024")) / 2, "평균 재고")
    return [_slot("2025", abs(f.amount(COGS)) / average, "회", "0.05")]


def effective_tax(f: Figures) -> list[dict]:
    rates = {}
    for year in ("2024", "2025"):
        pretax, tax = _positive(f.yearly(PRETAX, year), f"{year}년 세전이익"), f.yearly(TAX, year)
        after = f.amount(CONT if f._find(CONT, "2025", "11011", "CFS") else NET, COLUMNS[year], cite=False)
        if not _close(pretax - tax, after):
            raise Drop(f"{year}년 세전이익 − 법인세비용 ≠ 계속영업이익")
        rates[year] = tax / pretax * 100
        if not 0 <= rates[year] <= 100:
            raise Drop(f"{year}년 유효법인세율이 0~100% 밖")
    return [_slot("2024", rates["2024"], "%", "0.1"), _slot("2025", rates["2025"], "%", "0.1"),
            _slot("2024-2025", (rates["2025"] - rates["2024"]) * 100, "bp", "10", "0.01")]


def fcf_margin(f: Figures) -> list[dict]:
    return [_slot(y, (f.yearly(CFO, y) - abs(f.yearly(CAPEX, y))) / _positive(f.yearly(REV, y), "매출액") * 100,
                  "%", "0.1") for y in ("2023", "2024", "2025")]


def payout(f: Figures) -> list[dict]:
    dividends = _positive(f.item("alotMatter", "현금배당금총액(백만원)", "thstrm"), "현금배당금") * 1_000_000
    value = dividends / _positive(f.amount(OWNERS), "지배주주 순이익") * 100
    reported = f.item("alotMatter", "(연결)현금배당성향(%)", "thstrm")
    if abs(value - reported) > Decimal("0.2"):
        raise Drop(f"다시 계산한 배당성향 {value:.2f}% 이 회사 기재값 {reported}% 과 다름")
    return [_slot("2025", value, "%", "0.2")]


def gross_projection(f: Figures) -> list[dict]:
    revenue, gross = _gross(f)
    margin = _positive(gross / revenue - Decimal("0.02"), "낮춘 매출총이익률")
    return [_amount_slot("2027", revenue * Decimal("1.1") ** 2 * margin)]


@dataclass(frozen=True)
class Template:
    name: str
    type: str          # Finance Agent 공개본의 Question Type
    borrowed_from: int  # 공개본에서의 순번(1부터)
    text: str
    solve: Callable[[Figures], list[dict]]


_SIMPLE, _REASON = "Simple retrieval - Quantitative", "Numerical Reasoning"
_ANNUAL = "2025년 사업보고서"
TEMPLATES = (
    Template("annual_op", _SIMPLE, 28, f"{{name}}의 2025년 연간 영업이익은 얼마인가? {_ANNUAL}의 연결 재무제표 기준. "
             "손실이면 음수로 적는다.", annual_op),
    Template("quarter_revenue", _SIMPLE, 41,
             "{name}의 2026년 3분기 매출액(영업수익)은 얼마인가? 1~9월 누적이 아니라 7~9월 3개월 값이며, "
             "2026년 3분기보고서의 연결 재무제표 기준.", quarter_revenue),
    Template("separate_net", _SIMPLE, 37,
             f"{{name}}의 2025년 연간 당기순이익은 얼마인가? 연결이 아니라 {_ANNUAL}의 별도 재무제표 기준. 손실이면 음수로 적는다.",
             separate_net),
    Template("float_shares", _SIMPLE, 11,
             f"2025년 12월 31일 현재 {{name}}의 보통주 유통주식수는 몇 주인가? {_ANNUAL} '주식의 총수'의 "
             "발행주식총수에서 자기주식수를 뺀 값.", float_shares),
    Template("revenue_cagr", _REASON, 10,
             f"{{name}}의 2023년부터 2025년까지 2년간 매출액(영업수익) 연평균 성장률(CAGR)은 몇 %인가? {_ANNUAL}의 연결 재무제표에 "
             "적힌 연도별 금액 기준.", revenue_cagr),
    Template("inventory_turnover", _REASON, 15,
             f"{{name}}의 2025년 재고자산회전율은 몇 회인가? 매출원가를 2024년 말과 2025년 말 재고자산의 평균으로 나눈다. "
             f"{_ANNUAL}의 연결 재무제표 기준.", inventory_turnover),
    Template("effective_tax", _REASON, 20,
             f"{{name}}의 2024년과 2025년 유효법인세율은 각각 몇 %이고, 2024년에서 2025년 사이에 몇 bp 변했는가? "
             f"법인세비용을 법인세비용차감전순이익으로 나눈다. {_ANNUAL}의 연결 재무제표에 적힌 연도별 금액 기준이며, "
             "변화는 하락이면 음수로 적는다.", effective_tax),
    Template("fcf_margin", "Trends", 14,
             f"{{name}}의 2023년, 2024년, 2025년 잉여현금흐름(FCF) 마진은 각각 몇 %인가? FCF는 영업활동현금흐름에서 유형자산의 "
             f"취득만 뺀 값이고(무형자산 취득은 빼지 않는다), 이를 매출액(영업수익)으로 나눈다. {_ANNUAL}의 연결 재무제표에 적힌 "
             "연도별 금액 기준.", fcf_margin),
    Template("payout", "Market Analysis", 42,
             f"{{name}}의 2025년 현금배당성향은 몇 %인가? {_ANNUAL}의 현금배당금총액을 연결 지배기업 소유주지분 순이익으로 나눈다.",
             payout),
    Template("gross_projection", "Financial Modeling  Projections", 31,
             f"{{name}}의 매출액이 2025년 이후 매년 10%씩 늘고, 2027년 매출총이익률이 2025년보다 200bp 낮다고 가정하면 2027년 "
             f"매출총이익은 얼마인가? {_ANNUAL}의 연결 재무제표에서 출발하고 중간값은 반올림하지 않는다.", gross_projection),
)

ANSWER_FORMAT = (
    "\n\n답의 맨 앞에 '정답: 기간=값과 단위' 형식의 한 줄을 적는다. 답이 여러 개면 세미콜론(;)으로 나눈다. "
    "기간은 '2020년', '2020년 1분기', '2020년 12월 31일', '2019~2020년'처럼 적는다. 금액은 억원 단위까지, 비율(%)과 회전율(회)은 "
    "소수 둘째 자리까지, 변화(bp)는 정수로, 주식수는 1주 단위까지 적고 음수에는 '-'를 붙인다. "
    "예: '정답: 2019년=1조 2,345억원; 2020년=-678억원'")


def build(snapshot: dict) -> tuple[list[dict], list[dict], dict]:
    """(문항, 정답, 선정 기록). 문항에는 정답이 들어가지 않는다."""
    companies = snapshot["companies"]
    questions, golds, record = [], [], []
    for k, t in enumerate(TEMPLATES):
        picked, dropped, seen = [], [], set()
        for j in range(len(companies)):
            c = companies[(k + STEP * j) % len(companies)]
            if len(picked) == PER_TEMPLATE or c["corp_code"] in seen:
                break
            seen.add(c["corp_code"])
            figures = Figures(snapshot, c["corp_code"])
            try:
                with localcontext() as ctx:
                    ctx.prec = 40
                    slots = t.solve(figures)
            except Drop as e:
                dropped.append({"stock_name": c["stock_name"], "reason": str(e)})
                continue
            qid = f"kr-{t.name}-{c['stock_code']}"
            questions.append({"id": qid, "type": t.type, "template": t.name, "stock_code": c["stock_code"],
                              "stock_name": c["stock_name"], "as_of": snapshot["as_of"],
                              "question": t.text.format(name=c["stock_name"]) + ANSWER_FORMAT})
            golds.append({"id": qid, "slots": slots, "sources": figures.sources})
            picked.append(c["stock_name"])
        record.append({"template": t.name, "type": t.type, "borrowed_from": t.borrowed_from, "picked": picked,
                       "dropped": dropped})
    return questions, golds, {"total": len(questions), "templates": record}

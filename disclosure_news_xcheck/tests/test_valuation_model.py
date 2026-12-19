"""가치평가의 계산과 과거 재무 정리 (report-agent 티켓 01, 02). 계산의 기대값은 손으로 푼 식을 그대로 적었다."""
from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from xcheck.research.types import Company, EvidenceStore
from xcheck.dart_api.corp_codes import CorpEntry
from xcheck.valuation import baseline as bl
from xcheck.valuation.news import companies_in, names_by_stock
from xcheck.valuation.model import Anchor, Assumptions, NoValue, check_limits, drivers, evaluate, implied_growth, sensitivity, value

ANCHOR = Anchor(revenue=1000, non_operating=200, debt=0, minority=50, book_equity=800, shares=10)
A = Assumptions(growth=(10,) * 5, margin=(20,) * 5, tax=25, sales_to_capital=2, cost_of_debt=5, rf=3, mrp=7, beta=1, terminal_growth=2)


def test_value_matches_the_hand_calculation():
    v = value(ANCHOR, A)  # 부채가 없어 WACC = 3 + 7 = 10%
    revenue = [1000 * 1.1**n for n in range(1, 6)]
    fcf = [r * 0.2 * 0.75 - r / 1.1 * 0.1 / 2 for r in revenue]  # 첫해: 1100×15% - 100÷2 = 115
    assert fcf[0] == pytest.approx(115) and [r["fcf"] for r in v["rows"]] == pytest.approx(fcf)
    explicit = sum(f / 1.1**n for n, f in enumerate(fcf, 1))
    last = revenue[-1] * 0.15 * 1.02 - revenue[-1] * 0.02 / 2
    terminal = last / 0.08 / 1.1**5
    assert explicit == pytest.approx(115 / 1.1 * 5)  # 성장률과 할인율이 같아 해마다 현재가치가 같다
    assert terminal == pytest.approx(1000 * (0.153 - 0.01) / 0.08)
    assert v["operating_value"] == pytest.approx(explicit + terminal)
    assert v["per_share"] == pytest.approx((explicit + terminal + 200 - 0 - 50) / 10)


def test_debt_weight_tax_shield_and_roll_forward():
    anchor = replace(ANCHOR, debt=200, elapsed_years=0.5)
    book = value(anchor, A)  # 장부: 200 / (200+800) = 20%
    assert book["wacc"] == pytest.approx(0.8 * 10 + 0.2 * 5 * 0.75)
    priced = value(anchor, replace(A, price=180))  # 시가총액 1800: 10%
    assert priced["wacc"] == pytest.approx(0.9 * 10 + 0.1 * 5 * 0.75)
    assert book["equity_value"] == pytest.approx(book["equity_at_year_end"] * 1.1**0.5)


def test_losses_pay_no_tax_and_turnaround_is_valued():
    v = value(ANCHOR, replace(A, margin=(-5, 0, 5, 10, 10)))
    assert v["rows"][0]["nopat"] == pytest.approx(-55) and v["per_share"] > 0


@pytest.mark.parametrize("anchor, a, why", [
    (ANCHOR, replace(A, margin=(-5,) * 5), "영업이익"),
    (ANCHOR, replace(A, rf=1, mrp=1, terminal_growth=2), "WACC"),
    (replace(ANCHOR, debt=50_000), A, "0 이하"),
    (replace(ANCHOR, book_equity=-1), A, "장부 자본"),
    (ANCHOR, replace(A, margin=(0.1,) * 5), "현금흐름")])
def test_impossible_cases_say_why(anchor, a, why):
    with pytest.raises(NoValue, match=why):
        value(anchor, a)
    assert evaluate(anchor, a, a, a)["value"] is None and why in evaluate(anchor, a, a, a)["reason"]


def test_growth_that_destroys_value_is_explained():
    thin = replace(A, margin=(6,) * 5, sales_to_capital=1)
    c = evaluate(ANCHOR, thin, replace(thin, growth=(7,) * 5), replace(thin, growth=(13,) * 5))
    assert c["low"]["per_share"] > c["value"]["per_share"] > c["high"]["per_share"] and "재투자" in c["range_note"]
    assert evaluate(ANCHOR, A, replace(A, margin=(18,) * 5), replace(A, margin=(22,) * 5))["range_note"] is None


def test_implied_growth_reproduces_the_price():
    target = value(ANCHOR, replace(A, growth=(7.3,) * 5))["per_share"]
    assert implied_growth(ANCHOR, replace(A, price=target))["growth"] == pytest.approx(7.3, abs=0.01)  # 부채가 없어 주가가 WACC 를 바꾸지 않는다
    assert implied_growth(ANCHOR, A) is None and implied_growth(ANCHOR, replace(A, price=1e8)) == {"growth": None}


def test_sensitivity_center_and_limits():
    s = sensitivity(ANCHOR, A)
    assert s["per_share"][1][1] == pytest.approx(value(ANCHOR, A)["per_share"])
    assert s["per_share"][0][1] > s["per_share"][1][1] > s["per_share"][2][1]
    assert sensitivity(ANCHOR, replace(A, terminal_growth=3))["per_share"][1][2] is None  # 무위험이자율 3% 를 넘는 칸
    assert check_limits(A) == [] and "영구성장률" in check_limits(replace(A, terminal_growth=3.5))[0]
    assert check_limits(replace(A, growth=(1, 2)))


# ---------- 과거 재무 ----------

def row(sj, account_id, name, *amounts, rcept="20260310000001"):
    cols = dict(zip(("thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount"), map(str, amounts)))
    return {"sj_div": sj, "account_id": account_id, "account_nm": name, "rcept_no": rcept, "currency": "KRW", **cols}


NONE = "-표준계정코드 미사용-"


def statements(scale=1.0, rcept="20260310000001", **kw):
    """세 해치 작은 재무제표. 실제 공시에서 본 이름을 쓴다(표준 코드 없는 단기차입금, 괄호가 붙은 사채 이름)."""
    r = lambda *a: row(*a[:3], *(x * scale for x in a[3:]), rcept=rcept)  # noqa: E731
    return [
        r("BS", "ifrs-full_Assets", "자산총계", 3000, 2800, 2600), r("BS", "ifrs-full_CashAndCashEquivalents", "현금및현금성자산", 300, 250, 200),
        r("BS", "ifrs-full_TradeReceivables", "매출채권 및 기타금융자산", 900, 900, 900),
        r("BS", "ifrs-full_OtherCurrentAssets", "유동비금융자산", 70, 70, 70),
        r("BS", "ifrs-full_InvestmentAccountedForUsingEquityMethod", "관계기업및공동기업투자", 100, 100, 100),
        r("BS", "ifrs-full_IntangibleAssetsAndGoodwill", "무형자산", 200, 200, 200),
        r("BS", NONE, kw.get("debt_name", "단기차입금"), 400, 350, 300),
        r("BS", "ifrs-full_NoncurrentPortionOfNoncurrentBondsIssued", kw.get("bond_name", "비유동 사채의 비유동성 부분"), 200, 200, 200),
        r("BS", "ifrs-full_CurrentLeaseLiabilities", "유동 리스부채", 50, 50, 50),
        r("BS", "ifrs-full_CurrentDerivativeFinancialLiabilities", "파생상품금융부채", 33, 33, 33),
        r("BS", "ifrs-full_Equity", "자본총계", 1500, 1400, 1300), r("BS", "ifrs-full_NoncontrollingInterests", "비지배지분", 100, 90, 80),
        r("IS", "ifrs-full_Revenue", "매출액", 2000, 1600, 1280), r("IS", "dart_OperatingIncomeLoss", "영업이익(손실)", 200, 160, -64),
        r("IS", "ifrs-full_ProfitLossBeforeTax", "법인세비용차감전순이익", 200, 150, -80),
        r("IS", "ifrs-full_IncomeTaxExpenseContinuingOperations", "법인세비용", 40, 33, 0),
        r("CF", "dart_AdjustmentsForInterestExpenses", "이자비용", 25, 20, 20)]


class Dart:
    """build 가 부르는 것만 있는 가짜 OpenDART."""

    def __init__(self, **kw):
        self.info = {"induty_code": "3111", "acc_mt": "12"}
        self.reports = [("20260310000001", "사업보고서 (2025.12)"), ("20240310000001", "사업보고서 (2023.12)"),
                        ("20261114000001", "분기보고서 (2026.09)"), ("20260814000001", "반기보고서 (2026.06)")]
        self.rows = {2025: statements(), 2023: statements(0.64, "20240310000001")}
        self.shares = {("11012", 2026): [{"se": "보통주", "distb_stock_co": "90", "rcept_no": "20260814000001"},
                                        {"se": "합계", "distb_stock_co": "1,000", "stlm_dt": "2026-06-30", "rcept_no": "20260814000001"}]}
        self.__dict__.update(kw)

    def company_info(self, corp):
        return self.info

    def list_filings(self, corp, start, end, kind=None):
        return [{"report_nm": n, "rcept_no": r, "rcept_dt": r[:8]} for r, n in self.reports]

    def financial_statements(self, corp, year, code, fs):
        return self.rows.get(year, []) if fs == "CFS" else []

    def share_counts(self, corp, year, code):
        return self.shares.get((code, year), [])


CO, AS_OF = Company("가나다중공업", "010140", "00126478"), date(2026, 12, 19)


def test_baseline_reads_five_years_and_net_debt():
    store = EvidenceStore()
    b = bl.build(Dart(), CO, AS_OF, store)
    assert b.blocked is None and b.scope == "연결" and [y.year for y in b.years] == [2021, 2022, 2023, 2024, 2025]
    y = b.last
    assert (y.revenue, y.operating_profit, y.debt, y.non_operating, y.minority) == (2000, 200, 650, 400, 100)  # 매출채권·비금융자산·파생부채는 빠진다
    assert y.invested_capital == 1500 + 650 - 400 and b.shares == 1000 and b.shares_date == "2026-06-30"
    assert b.growths()[-1] == pytest.approx(25) and b.cost_of_debt(3.7)[0] == pytest.approx(4.0)  # 25 ÷ (650+600)/2
    assert b.tax_rate()[0] == pytest.approx(22.0) and b.sales_to_capital() == pytest.approx(1.2, abs=0.2)
    a = b.anchor(AS_OF)
    assert a.book_equity == 1400 and a.elapsed_years == pytest.approx(353 / 365)
    [e] = store.all()
    assert "기본 차입이자율(마지막 해의 이자비용 ÷ 평균 부채): 4.00%" in e.content and "2025년 이자비용: 25원" in e.content
    assert e.id == b.evidence_id and "2025년 매출: 2,000원" in e.content and not e.quotable
    assert bl.Baseline.from_json(b.to_json()) == b


def test_debt_inside_financial_liabilities_is_used_only_when_nothing_else_is_there():
    """셀트리온처럼 차입금을 '단기금융부채' 에 넣는 회사."""
    b = bl.build(Dart(rows={2025: statements(debt_name="단기금융부채", bond_name="장기금융부채")}), CO, AS_OF, EvidenceStore())
    assert b.last.debt == 400 + 200 + 50 and any("금융부채 전체" in n for n in b.notes)


@pytest.mark.parametrize("change, why", [
    ({"info": {"induty_code": "64992"}}, "지주회사"),
    ({"reports": [("20260630000001", "사업보고서 (2026.03)")]}, "12월 결산"),
    ({"shares": {}}, "주식수"),
    ({"rows": {2025: [{**r, "frmtrm_amount": "", "bfefrmtrm_amount": ""} for r in statements()]}}, "1년뿐"),
    ({"rows": {2025: [*statements(), row("BS", NONE, "금융업채권", 1500, 1500, 1500)]}}, "금융업"),
    ({"reports": []}, "사업보고서"), ({"rows": {}}, "재무제표")])
def test_reasons_for_no_value(change, why):
    assert why in bl.build(Dart(**change), CO, AS_OF, EvidenceStore()).blocked


def test_unusual_account_names():
    rows = [{**r, "account_nm": "현금과예금"} if r["account_id"].endswith("CashAndCashEquivalents") else
            {**r, "account_id": NONE} if r["account_nm"] == "법인세비용" else r for r in statements()]
    b = bl.build(Dart(rows={2025: rows}), CO, AS_OF, EvidenceStore())
    assert b.last.non_operating == 400 and b.last.tax == 40  # 법인세비용차감전순이익을 세금으로 읽지 않는다


def test_company_names_with_particles():
    e = [CorpEntry("1", n, c, "") for n, c in (("한화오션", "042660"), ("삼성전자", "005930"), ("현대로템", "064350"), ("대상", "001680"))]
    for text, code in (("한화오션과의 계약", "042660"), ("삼성전자에서는", "005930"), ("현대로템에는", "064350"), ("한화오션이며", "042660")):
        assert [c.stock_code for c, _ in companies_in(text, e)] == [code]
    cars = [CorpEntry("1", "현대자동차", "005380"), CorpEntry("2", "한온시스템", "018880"), CorpEntry("3", "NAVER", "035420")]
    assert [c.stock_code for c, _ in companies_in("현대차가 한온시스템과 계약을 맺었다", cars, names_by_stock())] == ["005380", "018880"]
    assert companies_in("네이버는", cars, names_by_stock({"035420": ("엔에이버",)}))[0][0].stock_code == "035420"
    assert companies_in("대상자와 한화오션건설", e) == [] and companies_in("대상은", e)[0][1] is False


def test_values_restated_after_the_date_are_not_used():
    b = bl.build(Dart(rows={2025: statements(rcept="20270301000001"), 2023: statements(0.64, "20240310000001")}), CO, AS_OF, EvidenceStore())
    assert [y.year for y in b.years] == [2021, 2022, 2023] and "마지막 사업연도" in b.blocked


def test_financial_and_holding_companies():
    assert bl.is_financial("KB금융", "64992") and bl.is_financial("신한지주", "64992") and not bl.is_financial("LG", "64992") and bl.is_holding("LG", "64992")
    assert not bl.is_financial("블리츠웨이엔터테인먼트", "59114") and bl.is_financial("신한알파리츠", "68112") and bl.is_financial("하나33호스팩", "")
    assert bl.is_financial("미래에셋증권", "66121") and not bl.is_financial("NAVER", "63120")


def test_drivers_move_one_assumption_at_a_time():
    rows = drivers(ANCHOR, A)
    base = value(ANCHOR, A)["per_share"]
    by = {r["name"]: r for r in rows}
    assert by["영업이익률"]["up"] == pytest.approx(value(ANCHOR, replace(A, margin=(22,) * 5))["per_share"])
    assert by["WACC"]["down"] == pytest.approx(value(ANCHOR, A, rate=9)["per_share"]) and by["WACC"]["up"] < base
    swing = [max(abs(r[k] - base) for k in ("down", "up")) for r in rows]
    assert swing == sorted(swing, reverse=True)
    assert {r["name"]: r for r in drivers(ANCHOR, replace(A, terminal_growth=3))}["영구성장률"]["up"] is None  # 무위험이자율을 넘는다

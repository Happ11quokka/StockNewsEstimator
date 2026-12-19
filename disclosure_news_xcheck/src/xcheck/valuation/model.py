"""DCF 계산. LLM 도 외부 자료도 없다. 비율은 모두 % 단위(5.0 = 5%), 금액은 원.

마지막 사업연도 말을 0 으로 두고 5년을 예측한다. 해마다
    매출 = 전년 매출 × (1 + 성장률),  NOPAT = 매출 × 영업이익률 × (1 - 세율)  (적자면 세금 0),
    재투자 = 매출 증가액 ÷ (매출/투하자본),  FCF = NOPAT - 재투자
6년째부터는 영구성장률로 자라고 재투자 규칙은 같다. 할인은 연말 기준이다.
주주가치 = 영업가치 + 영업 밖 자산 - 부채 - 비지배지분 을 사업연도 말로 구한 뒤 자기자본비용으로 기준일까지 굴린다.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace

YEARS = 5
DEFAULTS = {"rf": 3.7, "mrp": 8.0, "beta": 1.0, "terminal_growth": 1.5}
ALT_MRP = 5.0  # 낮은 시장위험프리미엄으로 다시 계산해 함께 보여 준다
LIMITS = {"growth": (-60.0, 150.0), "margin": (-100.0, 80.0), "tax": (0.0, 50.0), "sales_to_capital": (0.05, 50.0),
          "rf": (0.0, 15.0), "mrp": (1.0, 15.0), "beta": (0.1, 4.0), "cost_of_debt": (0.0, 25.0),
          "terminal_growth": (-5.0, 10.0)}
NAMES = {"growth": "매출 성장률", "margin": "영업이익률", "tax": "세율", "sales_to_capital": "매출/투하자본",
         "rf": "무위험이자율", "mrp": "시장위험프리미엄", "beta": "베타", "cost_of_debt": "차입 이자율",
         "terminal_growth": "영구성장률"}


class NoValue(Exception):
    """주당 가치를 낼 수 없는 이유(그대로 보고서에 적는다)."""


@dataclass(frozen=True)
class Anchor:
    """마지막 사업연도 말의 실제 값."""
    revenue: float
    non_operating: float  # 현금, 금융자산, 관계기업 투자(장부가)
    debt: float           # 차입금, 사채, 리스부채
    minority: float       # 비지배지분(장부가)
    book_equity: float    # 지배기업 소유주 지분
    shares: float
    elapsed_years: float = 0.0  # 사업연도 말부터 기준일까지


@dataclass(frozen=True)
class Assumptions:
    growth: tuple[float, ...]
    margin: tuple[float, ...]
    tax: float
    sales_to_capital: float
    cost_of_debt: float
    rf: float = DEFAULTS["rf"]
    mrp: float = DEFAULTS["mrp"]
    beta: float = DEFAULTS["beta"]
    terminal_growth: float = DEFAULTS["terminal_growth"]
    price: float | None = None  # 사용자가 넣은 현재 주가

    @property
    def cost_of_equity(self) -> float:
        return self.rf + self.beta * self.mrp

    def to_json(self) -> dict:
        return {**asdict(self), "growth": list(self.growth), "margin": list(self.margin)}

    @classmethod
    def from_json(cls, d: dict) -> "Assumptions":
        return cls(**{**d, "growth": tuple(d["growth"]), "margin": tuple(d["margin"])})


def check_limits(a: Assumptions) -> list[str]:
    """입력할 수 없는 값의 이유."""
    bad = []
    for key, (low, high) in LIMITS.items():
        v = getattr(a, key)
        values = v if isinstance(v, tuple) else (v,)
        if key in ("growth", "margin") and len(values) != YEARS:
            bad.append(f"{NAMES[key]}은 {YEARS}년치여야 합니다")
        elif not all(low <= x <= high for x in values):
            bad.append(f"{NAMES[key]}은 {low:g}~{high:g} 사이여야 합니다")
    if a.terminal_growth > a.rf:
        bad.append("영구성장률은 무위험이자율보다 높을 수 없습니다")
    if a.price is not None and not 0 < a.price < 1e9:
        bad.append("현재 주가는 0보다 커야 합니다")
    return bad


def debt_weight(anchor: Anchor, a: Assumptions) -> float:
    equity = a.price * anchor.shares if a.price else anchor.book_equity
    if equity <= 0:
        raise NoValue("장부 자본이 0 이하여서 부채 비중을 정할 수 없습니다. 현재 주가를 넣으면 시가총액으로 계산합니다")
    return anchor.debt / (anchor.debt + equity)


def wacc(anchor: Anchor, a: Assumptions) -> float:
    w = debt_weight(anchor, a)
    return (1 - w) * a.cost_of_equity + w * a.cost_of_debt * (1 - a.tax / 100)


def value(anchor: Anchor, a: Assumptions, *, rate: float | None = None) -> dict:
    """가정 하나의 결과. 성립하지 않으면 NoValue. rate 는 WACC 를 직접 정할 때(민감도)만 쓴다."""
    if anchor.revenue <= 0 or anchor.shares <= 0:
        raise NoValue("매출이나 주식 수가 0 이하입니다")
    r, g = wacc(anchor, a) if rate is None else rate, a.terminal_growth
    if r <= g:
        raise NoValue(f"WACC({r:.1f}%)가 영구성장률({g:.1f}%)보다 크지 않습니다")
    rows, revenue, pv = [], anchor.revenue, 0.0
    for n, (growth, margin) in enumerate(zip(a.growth, a.margin), 1):
        new = revenue * (1 + growth / 100)
        profit = new * margin / 100
        nopat = profit * (1 - a.tax / 100) if profit > 0 else profit
        reinvest = (new - revenue) / a.sales_to_capital
        fcf = nopat - reinvest
        present = fcf / (1 + r / 100) ** n
        pv += present
        rows.append({"growth": growth, "margin": margin, "revenue": new, "operating_profit": profit, "nopat": nopat,
                     "reinvestment": reinvest, "fcf": fcf, "present_value": present})
        revenue = new
    if rows[-1]["operating_profit"] <= 0:
        raise NoValue("예측 마지막 해에도 영업이익이 나지 않아 그 뒤의 가치를 계산할 수 없습니다")
    last_fcf = rows[-1]["nopat"] * (1 + g / 100) - revenue * g / 100 / a.sales_to_capital
    if last_fcf <= 0:
        raise NoValue("예측 기간 뒤의 현금흐름이 0 이하입니다")
    terminal = last_fcf / ((r - g) / 100) / (1 + r / 100) ** YEARS
    operating = pv + terminal
    equity = (operating + anchor.non_operating - anchor.debt - anchor.minority)
    if equity <= 0:
        raise NoValue("부채와 비지배지분을 빼면 주주가치가 0 이하입니다")
    at_date = equity * (1 + a.cost_of_equity / 100) ** anchor.elapsed_years
    return {"rows": rows, "wacc": r, "cost_of_equity": a.cost_of_equity, "explicit_value": pv, "terminal_value": terminal,
            "operating_value": operating, "terminal_share": terminal / operating * 100 if operating > 0 else None,
            "equity_at_year_end": equity, "equity_value": at_date, "per_share": at_date / anchor.shares}


def per_share(anchor: Anchor, a: Assumptions, *, rate: float | None = None) -> float | None:
    try:
        return value(anchor, a, rate=rate)["per_share"]
    except NoValue:
        return None


def sensitivity(anchor: Anchor, a: Assumptions) -> dict:
    """WACC ±1%p × 영구성장률 ±0.5%p 의 주당 가치. 성립하지 않는 칸과 무위험이자율을 넘는 성장률은 None."""
    r = wacc(anchor, a)
    rates, growths = [r - 1, r, r + 1], [a.terminal_growth - 0.5, a.terminal_growth, a.terminal_growth + 0.5]
    return {"wacc": rates, "terminal_growth": growths,
            "per_share": [[per_share(anchor, replace(a, terminal_growth=g), rate=x) if g <= a.rf else None for g in growths]
                          for x in rates]}


def drivers(anchor: Anchor, a: Assumptions) -> list[dict]:
    """가정 하나만 움직였을 때의 주당 가치(나머지는 그대로). 영향이 큰 것부터. 한도 밖이거나 성립하지 않는 쪽은 None."""
    def moved(key: str, step: float) -> Assumptions:
        v = getattr(a, key)
        return replace(a, **{key: tuple(x + step for x in v) if isinstance(v, tuple) else v + step})

    def one(b: Assumptions, rate: float | None = None) -> float | None:
        return None if check_limits(b) else per_share(anchor, b, rate=rate)

    r, capital = wacc(anchor, a), a.sales_to_capital * 0.2
    out = [{"name": "WACC", "step": "1%p", "down": one(a, r - 1), "up": one(a, r + 1)}]
    for key, step, label in (("growth", 2, "해마다 2%p"), ("margin", 2, "해마다 2%p"), ("terminal_growth", 0.5, "0.5%p"), ("mrp", 2, "2%p"),
                             ("beta", 0.2, "0.2"), ("sales_to_capital", capital, "20%"), ("tax", 3, "3%p"), ("cost_of_debt", 1, "1%p")):
        out.append({"name": NAMES[key], "step": label, "down": one(moved(key, -step)), "up": one(moved(key, step))})
    base = per_share(anchor, a) or 0.0
    return sorted(out, key=lambda d: -max((abs(v - base) for v in (d["down"], d["up"]) if v is not None), default=0.0))


def implied_growth(anchor: Anchor, a: Assumptions) -> dict | None:
    """현재 주가가 나오는 5년 동안의 매출 성장률(해마다 같다고 봄, 나머지 가정은 그대로). 주가가 없으면 None.

    성장이 가치를 늘리지 않는 회사도 있어 -30~60% 를 1%p 간격으로 훑어 주가를 지나는 첫 구간을 좁힌다.
    지금 고른 평균 성장률에 가까운 구간부터 본다."""
    if not a.price:
        return None

    def gap(g: float) -> float | None:
        v = per_share(anchor, replace(a, growth=(g,) * YEARS))
        return None if v is None else v - a.price

    points = [(float(g), gap(float(g))) for g in range(-30, 61)]
    spans = [(x, y) for x, y in zip(points, points[1:]) if x[1] is not None and y[1] is not None and x[1] * y[1] <= 0]
    if not spans:
        return {"growth": None}
    mean = sum(a.growth) / YEARS
    (low, at_low), (high, _) = min(spans, key=lambda s: abs((s[0][0] + s[1][0]) / 2 - mean))
    for _ in range(50):
        mid = (low + high) / 2
        at_mid = gap(mid)
        if at_mid is None:
            return {"growth": None}
        if at_low * at_mid <= 0:
            high = mid
        else:
            low, at_low = mid, at_mid
    return {"growth": (low + high) / 2}


def evaluate(anchor: Anchor, selected: Assumptions, low: Assumptions, high: Assumptions) -> dict:
    """보고서에 싣는 계산 전부. 기준 조합이 성립하지 않으면 value=None 과 이유."""
    def one(a: Assumptions) -> dict:
        try:
            v = value(anchor, a)
            return {"per_share": v["per_share"], "equity_value": v["equity_value"]}
        except NoValue as e:
            return {"per_share": None, "reason": str(e)}

    out = {"value": None, "reason": None, "low": one(low), "high": one(high), "range_note": None, "sensitivity": None, "alt_mrp": None, "implied": None}
    try:
        out["value"] = value(anchor, selected)
    except NoValue as e:
        return {**out, "reason": str(e)}
    order = [x for x in (out["low"]["per_share"], out["value"]["per_share"], out["high"]["per_share"]) if x is not None]
    if any(a > b + 0.5 for a, b in zip(order, order[1:])):
        out["range_note"] = ("이 가정에서는 매출이 늘수록 이익보다 재투자가 더 커져 가치가 줄어듭니다. "
                             "그래서 비관·낙관의 순서와 주당 가치의 순서가 다릅니다")
    return {**out, "debt_weight": debt_weight(anchor, selected) * 100, "sensitivity": sensitivity(anchor, selected), "drivers": drivers(anchor, selected),
            "alt_mrp": {"mrp": ALT_MRP, "per_share": per_share(anchor, replace(selected, mrp=ALT_MRP))},
            "implied": implied_growth(anchor, selected)}

"""미국 기업의 재무 수치: SEC 의 XBRL companyfacts 에서 필요한 항목과 기간만 돌려준다.

같은 기간의 값이 여러 공시에 나온다(다음 해 비교 표시, 재작성). 기준일까지 제출된 것만 남기고 그중 가장 늦은 공시의 값을
쓰며, 앞서 다른 값으로 보고했으면 함께 알린다. 응답의 fy·fp 는 값의 기간이 아니라 그 공시의 회계연도라서 쓰지 않고,
기간은 시작일과 종료일로 정한다.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Literal

from anthropic import beta_tool

from .sec_client import Filing, SecClient, SecError
from .sec_tools import resolve_company
from .types import ToolContext, ToolError, Value
from .tool_common import dump

FACTS = "SEC 재무 수치"
MAX_CONCEPTS = 16
MAX_PERIODS = 12
TOOL_NAMES = ("get_sec_financials",)
GUIDE = """- SEC 재무 수치(get_sec_financials): 10-K, 10-Q 에 보고된 회사 전체의 수치입니다. 부문별 값과 회사가 정한 지표(조정 이익 등)는 없으니 공시 원문에서 읽습니다.
- 4분기만의 값은 보통 없습니다. 12개월 값에서 9개월 값을 calculate 로 뺍니다."""
ANNUAL = ("10-K", "20-F", "40-F")
UNITS = {"USD": "달러", "EUR": "유로", "JPY": "엔", "CNY": "위안", "KRW": "원", "shares": "주"}
ALIASES: dict[str, tuple[str, ...]] = {
    "매출액": ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"),
    "매출원가": ("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"),
    "매출총이익": ("GrossProfit",),
    "영업이익": ("OperatingIncomeLoss",),
    "당기순이익": ("NetIncomeLoss", "ProfitLoss"),
    "희석주당순이익": ("EarningsPerShareDiluted",),
    "자산총계": ("Assets",),
    "부채총계": ("Liabilities",),
    "자본총계": ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
    "현금및현금성자산": ("CashAndCashEquivalentsAtCarryingValue",),
    "영업활동현금흐름": ("NetCashProvidedByUsedInOperatingActivities",),
    "유형자산취득": ("PaymentsToAcquirePropertyPlantAndEquipment",),
}
ENGLISH = {"revenue": "매출액", "sales": "매출액", "cost of revenue": "매출원가", "gross profit": "매출총이익",
           "operating income": "영업이익", "net income": "당기순이익", "eps": "희석주당순이익", "diluted eps": "희석주당순이익",
           "assets": "자산총계", "liabilities": "부채총계", "equity": "자본총계", "cash": "현금및현금성자산",
           "operating cash flow": "영업활동현금흐름", "capex": "유형자산취득"}


def _unit(name: str) -> str:
    """'USD/shares' 또는 'USD-per-shares' → '달러/주'."""
    return "/".join(UNITS.get(x, x) for x in name.replace("-per-", "/").split("/"))


def _span(start: date | None, end: date) -> str:
    if start is None:
        return "시점"
    days = (end - start).days + 1
    for months, low, high in ((3, 80, 100), (6, 170, 192), (9, 260, 283), (12, 350, 380)):
        if low <= days <= high:
            return f"{months}개월"
    return f"{round(days / 7)}주간"


def _quarter(end: date) -> tuple[int, int]:
    """종료일이 든 해와 분기. 52·53주 회계연도는 종료일이 월말에서 며칠씩 움직이므로 보름 앞당겨 같은 달로 모은다."""
    d = end - timedelta(days=15)
    return d.year, (d.month - 1) // 3 + 1


def _rows(units: dict, as_of: str) -> list[dict]:
    """기준일까지 제출된 값. (단위, 기간)마다 가장 늦게 제출된 것 하나와, 앞서 보고한 다른 값."""
    groups: dict[tuple, list[dict]] = {}
    for unit, facts in units.items():
        for x in facts:
            try:
                row = {"unit": unit, "end": date.fromisoformat(x["end"]), "amount": Decimal(str(x["val"])), "accn": x["accn"],
                       "start": date.fromisoformat(x["start"]) if x.get("start") else None, "form": x["form"], "filed": x["filed"]}
                date.fromisoformat(row["filed"])
            except (KeyError, TypeError, ValueError, InvalidOperation):
                continue
            if row["filed"] <= as_of:
                groups.setdefault((unit, row["start"], row["end"]), []).append(row)
    out = []
    for rows in groups.values():
        rows.sort(key=lambda r: (r["filed"], r["accn"]))
        last = rows[-1]
        last["before"] = next((r for r in reversed(rows) if r["amount"] != last["amount"]), None)
        last["annual"] = any(r["form"].startswith(ANNUAL) for r in rows)
        out.append(last)
    return sorted(out, key=lambda r: (r["end"], r["start"] or r["end"]), reverse=True)


def _pick(concepts: dict[str, dict], wanted: str) -> list[str]:
    """항목 이름(쉼표로 여럿) → XBRL 항목. 통하는 이름은 최근까지 쓴 항목부터 둘까지."""
    def newest(tag: str) -> str:
        return max((str(x.get("end", "")) for xs in concepts[tag]["units"].values() for x in xs), default="")

    names = [w.strip() for w in wanted.split(",") if w.strip()]
    out: list[str] = []
    lower = {t.lower(): t for t in concepts}
    for name in names or ALIASES:
        key = ENGLISH.get(name.lower(), name)
        if name.lower() in lower:
            out.append(lower[name.lower()])
        elif key in ALIASES:
            out += sorted((t for t in ALIASES[key] if t in concepts), key=newest, reverse=True)[:2 if names else 1]
    return list(dict.fromkeys(out))


def build(sec: SecClient, ctx: ToolContext) -> list:
    @beta_tool
    def get_sec_financials(company: str = "", concepts: str = "", period: Literal["연간", "분기", "전체"] = "연간",
                           end_from: str = "", end_to: str = "", limit: int = 5) -> str:
        """SEC 에 보고된 재무 수치를 기간별로 돌려줍니다. 기준일까지 제출된 값만 나옵니다.

        Args:
            company: 티커 또는 CIK. 비우면 조사 대상 기업.
            concepts: 항목. 쉼표로 여럿. 매출액, 영업이익, 당기순이익, 희석주당순이익, 자산총계 같은 이름이나 XBRL 이름(예: InventoryNet). 비우면 주요 항목.
            period: 연간은 12개월 값과 회계연도 말 잔액, 분기는 3개월 값과 분기 말 잔액, 전체는 누적 값까지.
            end_from: 기간 종료일의 시작 YYYY-MM-DD.
            end_to: 기간 종료일의 끝 YYYY-MM-DD.
            limit: 항목마다 돌려줄 기간 수. 최근부터(기본 5, 최대 12).
        """
        cik = resolve_company(sec, ctx, company)
        as_of = ctx.as_of.isoformat()
        try:
            data = sec.facts(cik)
            name = str(data.get("entityName") or cik)
            found = {tag: body for taxonomy in ("dei", "ifrs-full", "us-gaap")
                     for tag, body in (data["facts"].get(taxonomy) or {}).items() if isinstance(body.get("units"), dict)}
        except SecError as e:
            raise ToolError(str(e)) from e
        except (AttributeError, KeyError, TypeError):
            raise ToolError("SEC 재무 수치의 형식이 예상과 다릅니다.") from None
        tags = _pick(found, concepts)
        if not tags:
            words = [w.strip().lower() for w in concepts.split(",") if w.strip()]
            near = [t for t, b in found.items() if any(w in t.lower() or w in str(b.get("label") or "").lower() for w in words)]
            raise ToolError("맞는 항목이 없습니다. " + (f"비슷한 항목: {', '.join(near[:40])}" if near else "영어 낱말 하나로 다시 찾거나 공시 원문에서 읽으세요."))
        year_ends = {r["end"] for t in ALIASES["당기순이익"] + ALIASES["매출액"] + tuple(tags) if t in found
                     for r in _rows(found[t]["units"], as_of) if r["annual"] and _span(r["start"], r["end"]) == "12개월"}
        out = []
        for tag in tags[:MAX_CONCEPTS]:
            rows = []
            for r in _rows(found[tag]["units"], as_of):
                span = _span(r["start"], r["end"])
                if (end_from and r["end"].isoformat() < end_from) or (end_to and r["end"].isoformat() > end_to):
                    continue
                if period == "전체" or span == ("12개월" if period == "연간" else "3개월") \
                        or span == "시점" and (period == "분기" or r["end"] in year_ends):
                    rows.append((r, span))
            rows = rows[:max(1, min(limit, MAX_PERIODS))]
            label = str(found[tag].get("label") or tag)
            by_filing: dict[tuple, list] = {}
            for r, span in rows:
                by_filing.setdefault((r["accn"], r["filed"], r["form"]), []).append((r, span))
            many = len({r["unit"] for r, _ in rows}) > 1
            shown = []
            for (accn, filed, form), picked in by_filing.items():
                values, lines = [], []
                for r, span in picked:
                    unit, (y, q), end = _unit(r["unit"]), _quarter(r["end"]), r["end"].isoformat()
                    when = f"{end} 시점" if span == "시점" else f"{r['start'].isoformat()}~{end} ({span})"
                    v = Value(f"{end} {span}" + (f" {unit}" if many else ""), f"{r['amount']:f}", unit, f"{label} {when}", y, q, span)
                    if any(v.key == x.key for x in values):  # 종료일과 길이가 같은데 시작일만 하루 이틀 다른 기간
                        continue
                    old = r["before"]
                    values.append(v)
                    lines.append(f"{v.label}: {r['amount']:,f}{unit}" + (
                        f" [앞서 {old['filed']} {old['form']} 에는 {old['amount']:,f}{unit}]" if old else ""))
                src = Filing(cik, name, accn, form, filed)
                ev = ctx.evidence.add(kind=FACTS, title=f"{name} {label} ({tag}) · {form}", date=filed, url=src.url(),
                                      content="\n".join(lines), source_id=accn, values=tuple(values))
                shown.append({"evidence_id": ev.id, "form": form, "filed": filed, "accession_no": accn,
                              "values": [{"key": v.key, "amount": v.amount, "unit": v.unit, "text": t}
                                         for v, t in zip(values, lines)]})
            out.append({"concept": tag, "label": label, "filings": shown})
        return dump({"company": name, "cik": cik, "period": period, "concepts": out})

    return [get_sec_financials]

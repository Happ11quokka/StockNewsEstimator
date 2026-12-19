"""재무제표 도구: OpenDART 전체 재무제표에서 필요한 계정만 돌려준다.

OpenDART 는 같은 보고서가 여러 번 정정돼도 마지막 정정본의 값만 준다(실제 응답으로 확인: 삼성중공업 2024 사업보고서는
3번 접수됐고 마지막 접수번호만 나온다. 공식 안내에는 이 동작이 적혀 있지 않다). 그래서 행에 든 접수번호가 기준일까지의
공시 목록에 있을 때만 값을 쓴다.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Literal

from anthropic import beta_tool

from xcheck.dart_api.client import DartApiError, DartClient

from .dart_text import PeriodicReport, filing_url, periodic_reports
from .types import ToolContext, ToolError, Value

FINANCIALS = "재무제표"
MAX_ROWS = 30
GUIDE = ("- 재무제표(get_financials): 계정마다 근거 ID 와 기간별 값이 나옵니다. 값은 calculate 에 evidence_id 와 key 로 넘깁니다. "
         "기준일 뒤에 정정된 값은 나오지 않습니다.")

REPORTS = {"1분기": ("11013", 1), "반기": ("11012", 2), "3분기": ("11014", 3), "사업보고서": ("11011", 4)}
KINDS = {"1분기": "분기보고서", "반기": "반기보고서", "3분기": "분기보고서", "사업보고서": "사업보고서"}
SCOPES = {"연결": "CFS", "별도": "OFS"}
STATEMENTS = {"재무상태표": ("BS",), "손익계산서": ("IS", "CIS"), "현금흐름표": ("CF",), "자본변동표": ("SCE",)}
# 이름이 회사와 해마다 다른 주요 계정(매출액 / 영업수익 / 수익(매출액) …)은 표준 계정 ID 로 찾는다
MAIN = {"매출액": "ifrs-full_Revenue", "매출총이익": "ifrs-full_GrossProfit", "영업이익": "dart_OperatingIncomeLoss",
        "당기순이익": "ifrs-full_ProfitLoss", "자산총계": "ifrs-full_Assets", "부채총계": "ifrs-full_Liabilities",
        "자본총계": "ifrs-full_Equity", "영업활동현금흐름": "ifrs-full_CashFlowsFromUsedInOperatingActivities",
        "투자활동현금흐름": "ifrs-full_CashFlowsFromUsedInInvestingActivities",
        "재무활동현금흐름": "ifrs-full_CashFlowsFromUsedInFinancingActivities"}
SAME = {"매출": "매출액", "영업수익": "매출액", "순이익": "당기순이익", "자산": "자산총계", "부채": "부채총계", "자본": "자본총계",
        "영업현금흐름": "영업활동현금흐름"}


def _plain(name: str) -> str:
    return re.sub(r"\s|\(손실\)|\(.*?\)", "", name)


def _amount(text: str | None) -> str | None:
    try:
        return str(Decimal((text or "").replace(",", "").strip()))
    except InvalidOperation:  # 빈칸, '-'
        return None


def _unit(row: dict) -> str:
    unit = "원" if row.get("currency", "KRW") == "KRW" else row["currency"]
    unit = {"USD": "달러", "EUR": "유로", "JPY": "엔", "CNY": "위안"}.get(unit, unit)
    return f"{unit}/주" if "PerShare" in row["account_id"] or "주당" in row["account_nm"] else unit


def values_of(row: dict, year: int, quarter: int, scope: str) -> tuple[Value, ...]:
    """OpenDART 의 행 하나 → 기간별 값.

    분·반기 손익계산서의 thstrm_amount 는 3개월, thstrm_add_amount 는 누적이다. 현금흐름표와 자본변동표는 thstrm_amount 가
    누적이다(반기 값이 1분기를 포함하는 것을 실제 응답으로 확인). 분·반기 재무상태표의 전기는 직전 연말이다."""
    sj, point = row["sj_div"], row["sj_div"] == "BS"
    total = f"{quarter * 3}개월"
    if quarter == 4:
        cols = [("당기", "thstrm_amount", year, 4, total), ("전기", "frmtrm_amount", year - 1, 4, total),
                ("전전기", "bfefrmtrm_amount", year - 2, 4, total)]
    elif point:
        cols = [("당기", "thstrm_amount", year, quarter, ""), ("전기", "frmtrm_amount", year - 1, 4, "")]
    elif sj in ("IS", "CIS"):
        cols = [("당기3개월", "thstrm_amount", year, quarter, "3개월"), ("당기누적", "thstrm_add_amount", year, quarter, total),
                ("전기3개월", "frmtrm_q_amount", year - 1, quarter, "3개월"),
                ("전기누적", "frmtrm_add_amount", year - 1, quarter, total)]
    else:
        cols = [("당기누적", "thstrm_amount", year, quarter, total), ("전기누적", "frmtrm_q_amount", year - 1, quarter, total)]
    out = []
    for key, col, y, q, span in cols:
        amount = _amount(row.get(col))
        if amount is None:
            continue
        span = "시점" if point else span
        when = f"{y} 사업연도" + ("" if q == 4 else f" {q}분기") + (" 말" if point else "" if q == 4 else f" {span}")
        out.append(Value(key, amount, _unit(row), f"{_name(row)} {when} ({scope})", y, q, span, scope))
    return tuple(out)


def _name(row: dict) -> str:
    detail = row.get("account_detail") or "-"
    return row["account_nm"].strip() + ("" if detail == "-" else f" [{detail}]")


def select(rows: list[dict], accounts: str, statement: str) -> list[dict]:
    """계정 이름(쉼표로 여럿)으로 고른다. 비우면 주요 계정만."""
    if statement:
        rows = [r for r in rows if r["sj_div"] in STATEMENTS[statement]]
    wanted = [_plain(a) for a in accounts.split(",") if a.strip()]
    if not wanted and statement:
        return rows
    if not statement:  # 자본변동표는 같은 계정이 구성요소마다 되풀이돼, 달라고 할 때만 준다
        rows = [r for r in rows if r["sj_div"] != "SCE"]
    out = []
    for want in wanted or MAIN:
        main = MAIN.get(SAME.get(want, want))
        hits = [r for r in rows if main and r["account_id"] == main]
        if main == MAIN["당기순이익"] and not statement:  # 포괄손익계산서와 현금흐름표에도 같은 줄이 있다
            hits = [r for r in hits if r["sj_div"] == "IS"] or [r for r in hits if r["sj_div"] == "CIS"]
        out += hits or [r for r in rows if want in _plain(r["account_nm"])]
    seen: set[int] = set()
    return [r for r in out if not (id(r) in seen or seen.add(id(r)))]


def _refuse(listed: list[PeriodicReport], year: int, report: str, as_of: str) -> ToolError:
    same = [r for r in listed if r.kind == KINDS[report] and r.year == year]
    if not same:
        return ToolError(f"기준일 {as_of} 까지 접수된 {year} 사업연도 {report} 를 찾지 못했습니다. 값을 쓸 수 없습니다.")
    names = "; ".join(f"{r.name} {r.date} 접수 {r.rcept_no}" for r in same[:6])
    return ToolError(f"확인할 수 없음: OpenDART 는 마지막 정정본의 값만 주는데, 그 접수를 기준일 {as_of} 까지의 공시 목록에서 "
                     f"확인하지 못해 값을 쓰지 않았습니다. 기준일까지 접수된 보고서: {names}. 사업보고서라면 원문의 값을 "
                     "read_business_report(topic=\"요약재무\") 로, 그 도구가 없으면 "
                     "read_disclosure 의 keyword 로 읽을 수 있습니다.")


def build(dart: DartClient, ctx: ToolContext) -> list:
    @beta_tool
    def get_financials(year: int, report: Literal["사업보고서", "1분기", "반기", "3분기"] = "사업보고서",
                       scope: Literal["연결", "별도"] = "연결", accounts: str = "",
                       statement: Literal["", "재무상태표", "손익계산서", "현금흐름표", "자본변동표"] = "") -> str:
        """이 기업의 재무제표에서 계정별 금액을 돌려줍니다(2015 사업연도부터). 전기 값도 함께 나오므로 해마다 부를 필요가 없습니다.

        분·반기 손익은 3개월 값과 누적 값이 따로 나옵니다. 사업보고서 값은 1년 전체라 4분기만의 값이 아닙니다.

        Args:
            year: 사업연도(예: 2025).
            report: 어느 보고서의 값인지.
            scope: 연결 또는 별도 재무제표. 종속회사가 없는 기업은 별도만 있습니다.
            accounts: 계정 이름. 쉼표로 여럿(예: 매출액, 재고자산). 비우면 주요 계정만.
            statement: 재무제표 하나로 좁힙니다. accounts 를 비우면 그 표의 앞쪽 계정부터 돌려줍니다.
        """
        if not ctx.company.corp_code:
            raise ToolError("이 기업의 DART 고유번호를 몰라 재무제표를 조회할 수 없습니다.")
        if not 2015 <= year <= ctx.as_of.year + 1:
            raise ToolError("year 는 2015 부터 기준일의 사업연도까지입니다.")
        code, quarter = REPORTS[report]
        try:
            rows = dart.financial_statements(ctx.company.corp_code, year, code, SCOPES[scope])
            listed = periodic_reports(dart, ctx.company.corp_code, year - 1, ctx.as_of)
        except DartApiError as e:
            raise ToolError(str(e)) from e
        by_no = {r.rcept_no: r for r in listed}
        found = {r["rcept_no"] for r in rows}
        if rows and not found <= set(by_no):
            raise _refuse(listed, year, report, ctx.as_of.isoformat())
        if not rows:
            raise ToolError(f"{year} 사업연도 {report} 의 {scope} 재무제표가 OpenDART 에 없습니다. "
                            + ("별도 재무제표만 내는 기업일 수 있으니 scope=별도 로 확인하세요." if scope == "연결" else ""))
        picked = select(rows, accounts, statement)
        if not picked:
            names = list(dict.fromkeys(r["account_nm"].strip() for r in rows if r["sj_div"] != "SCE"))
            raise ToolError(f"맞는 계정이 없습니다. 이 보고서의 계정: {', '.join(names)[:1500]}")
        out = []
        for row in picked[:MAX_ROWS]:
            values = values_of(row, year, quarter, scope)
            if not values:
                continue
            src = by_no[row["rcept_no"]]
            content = "\n".join(f"{v.label}: {Decimal(v.amount):,f}{v.unit}" for v in values)
            ev = ctx.evidence.add(kind=FINANCIALS, title=f"{scope} {row['sj_nm']} {_name(row)} · {src.name}", date=src.date,
                                  url=filing_url(src.rcept_no), content=content, source_id=src.rcept_no, values=values)
            out.append({"evidence_id": ev.id, "statement": row["sj_nm"], "account": _name(row), "unit": values[0].unit,
                        "values": [{"key": v.key, "period": v.label.removeprefix(_name(row)).strip(), "amount": v.amount}
                                   for v in values]})
        sources = [{"report": by_no[n].name, "rcept_no": n, "date": by_no[n].date} for n in sorted(found)]
        return json.dumps({"scope": scope, "source": sources, "total": len(picked), "shown": len(out), "accounts": out},
                          ensure_ascii=False)

    return [get_financials]

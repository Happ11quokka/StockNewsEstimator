"""OpenDART 공식 수치를 한 번 받아 스냅샷으로 고정한다(네트워크를 쓰는 유일한 모듈).

기업은 benchmarks/kr_numeric/README.md 의 선정 규칙대로 뽑는다. 요청을 보내는 일만 DartClient 에 맡기고
응답 해석은 여기서 따로 한다. 에이전트용 재무 도구(티켓 03)와 코드를 나눠 쓰지 않는다.
"""
from __future__ import annotations

import json
import time
import xml.etree.ElementTree as ET
from datetime import date

import httpx

from xcheck.dart_api.client import NO_DATA, DartApiError, DartClient

AS_OF = date(2026, 11, 30)
TOP_N = 100
BLOCK = 5
FINANCE_PREFIXES = ("64", "65", "66")
ANNUAL, HALF, Q3 = "11011", "11012", "11014"
ACCOUNTS = {
    "ifrs-full_Revenue", "ifrs-full_CostOfSales", "ifrs-full_GrossProfit", "dart_OperatingIncomeLoss",
    "ifrs-full_ProfitLossBeforeTax", "ifrs-full_IncomeTaxExpenseContinuingOperations",
    "ifrs-full_ProfitLossFromContinuingOperations", "ifrs-full_ProfitLoss",
    "ifrs-full_ProfitLossAttributableToOwnersOfParent", "ifrs-full_Inventories",
    "ifrs-full_CashFlowsFromUsedInOperatingActivities",
    "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
}
_REV, _INV = "ifrs-full_Revenue", "ifrs-full_Inventories"
_PRETAX, _TAX = "ifrs-full_ProfitLossBeforeTax", "ifrs-full_IncomeTaxExpenseContinuingOperations"
_CFO = "ifrs-full_CashFlowsFromUsedInOperatingActivities"
_CAPEX = "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"
# 보고서별로 남길 (계정, 금액 열). 정답 계산과 확인에 쓰는 것만 고정한다.
KEEP = {
    ("2025", ANNUAL, "CFS"): (ACCOUNTS, ("thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount")),
    ("2024", ANNUAL, "CFS"): ({_REV, _INV, _PRETAX, _TAX, _CFO, _CAPEX}, ("thstrm_amount",)),
    ("2023", ANNUAL, "CFS"): ({_REV, _CFO, _CAPEX}, ("thstrm_amount",)),
    ("2026", HALF, "CFS"): ({_REV}, ("thstrm_add_amount",)),
    ("2026", Q3, "CFS"): ({_REV}, ("thstrm_amount", "thstrm_add_amount")),
    ("2025", ANNUAL, "OFS"): ({"ifrs-full_ProfitLoss"}, ("thstrm_amount",)),
}


class Redirected(RuntimeError):
    """OpenDART 가 JSON 대신 오류 화면을 돌려줬다."""


class Api:
    """JSON 엔드포인트 조회. 오류 문구에 요청 URL(인증키 포함)이 섞이지 않게 바꿔 던진다."""

    def __init__(self, client: DartClient):
        self.client = client

    def rows(self, endpoint: str, **params) -> list[dict]:
        for left in (2, 1, 0):
            try:
                d = self.client._get(endpoint, **params).json()
                break
            except httpx.HTTPStatusError as e:
                if e.response.is_redirect:  # 오류 화면(error1.html)으로 넘긴 것이라 다시 보내도 같다
                    raise Redirected(f"OpenDART {endpoint} 가 오류 화면으로 넘김") from None
                error = f"HTTP {e.response.status_code}"
            except httpx.HTTPError as e:
                error = type(e).__name__
            if not left:
                raise RuntimeError(f"OpenDART {endpoint} 요청 실패: {error}")
            time.sleep(3)
        if d.get("status") == NO_DATA:
            return []
        if d.get("status") != "000":
            raise DartApiError(d.get("status", "?"), d.get("message", ""))
        return d["list"] if "list" in d else [d]


def _listed(xml: bytes) -> list[str]:
    root = ET.fromstring(xml)
    return sorted(e.findtext("corp_code", "").strip() for e in root.iter("list")
                  if e.findtext("stock_code", "").strip())


def _main_accounts(api: Api, corp_codes: list[str], failed: list[str]) -> list[dict]:
    """여러 기업의 2025년 주요계정. 오류가 나는 묶음은 반씩 나눠 문제 기업만 failed 에 남긴다."""
    try:
        return api.rows("fnlttMultiAcnt.json", corp_code=",".join(corp_codes), bsns_year="2025", reprt_code=ANNUAL)
    except Redirected:
        if len(corp_codes) == 1:
            failed += corp_codes
            return []
        mid = len(corp_codes) // 2
        return _main_accounts(api, corp_codes[:mid], failed) + _main_accounts(api, corp_codes[mid:], failed)


def rank_by_revenue(api: Api, corp_codes: list[str], failed: list[str]) -> list[dict]:
    """2025년 연결 매출액(원화) 내림차순. 같은 값이면 고유번호 순."""
    found: dict[str, dict] = {}
    for i in range(0, len(corp_codes), 100):
        for r in _main_accounts(api, corp_codes[i:i + 100], failed):
            amount = (r.get("thstrm_amount") or "").replace(",", "")
            if (r["fs_div"], r["account_nm"], r.get("currency")) == ("CFS", "매출액", "KRW") and amount.isdigit():
                found.setdefault(r["corp_code"], {"corp_code": r["corp_code"], "revenue_2025": int(amount),
                                                  "rcept_no": r["rcept_no"]})
    ranked = sorted(found.values(), key=lambda r: (-r["revenue_2025"], r["corp_code"]))
    return [{"rank": i, **r} for i, r in enumerate(ranked, 1)]


def _ineligible(info: dict) -> str | None:
    if info["corp_cls"] not in ("Y", "K"):
        return "유가증권·코스닥 상장이 아님"
    if info["acc_mt"] != "12":
        return f"{info['acc_mt']}월 결산"
    if info["induty_code"].startswith(FINANCE_PREFIXES):
        return f"금융·보험업(업종코드 {info['induty_code']})"
    return None


def _wanted(row: dict, rows: list[dict], accounts: set[str]) -> bool:
    """남길 줄인가. 손익 계정은 손익계산서(IS)에 있으면 거기서만, 없으면 포괄손익계산서(CIS)에서 읽는다."""
    account, sj = row["account_id"], row["sj_div"]
    if account not in accounts:
        return False
    if account == _INV:
        return sj == "BS"
    if account in (_CFO, _CAPEX):
        return sj == "CF"
    return sj == "IS" or (sj == "CIS" and not any(r["account_id"] == account and r["sj_div"] == "IS" for r in rows))


def _statements(api: Api, corp_code: str) -> tuple[list[dict], str | None]:
    facts: list[dict] = []
    for year, code, fs in KEEP:
        rows = api.rows("fnlttSinglAcntAll.json", corp_code=corp_code, bsns_year=year, reprt_code=code, fs_div=fs)
        if not rows and fs == "CFS":
            return [], f"{year}/{code} 연결 재무제표 없음"
        accounts, columns = KEEP[(year, code, fs)]
        for r in rows:
            if _wanted(r, rows, accounts):
                facts.append({"corp_code": corp_code, "api": "fnlttSinglAcntAll", "year": year, "report": code,
                              "fs": fs, "sj": r["sj_div"], "account_id": r["account_id"],
                              "account_nm": r["account_nm"], "currency": r.get("currency"),
                              "rcept_no": r["rcept_no"], **{k: r[k] for k in columns if r.get(k)}})
    return facts, None


def _annual_items(api: Api, corp_code: str) -> list[dict]:
    """2025년 사업보고서의 배당·주식총수 항목."""
    out = []
    for name, keep in (("alotMatter", ("thstrm",)),
                       ("stockTotqySttus", ("istc_totqy", "tesstk_co", "distb_stock_co"))):
        for r in api.rows(f"{name}.json", corp_code=corp_code, bsns_year="2025", reprt_code=ANNUAL):
            if name == "alotMatter" and not (r["se"].startswith("현금배당금총액") or "현금배당성향" in r["se"]):
                continue
            if name == "stockTotqySttus" and "보통주" not in r["se"]:
                continue
            out.append({"corp_code": corp_code, "api": name, "year": "2025", "report": ANNUAL, "se": r["se"],
                        "stlm_dt": r.get("stlm_dt"), "rcept_no": r["rcept_no"], **{k: r.get(k) for k in keep}})
    return out


def fetch_snapshot(client: DartClient, *, log=print) -> dict:
    api = Api(client)
    codes = _listed(client.corp_code_xml())
    failed: list[str] = []
    ranking = rank_by_revenue(api, codes, failed)[:TOP_N]
    log(f"순위 {len(ranking)}곳, 호출 {client.calls}회")
    companies, skipped, filings, facts = [], [], [], []
    for start in range(0, len(ranking), BLOCK):
        for r in ranking[start:start + BLOCK]:
            corp = r["corp_code"]
            info = api.rows("company.json", corp_code=corp)[0]
            reason = _ineligible(info)
            rows: list[dict] = []
            if reason is None:
                rows, reason = _statements(api, corp)
            if reason:
                skipped.append({"rank": r["rank"], "corp_code": corp, "stock_name": info["stock_name"],
                                "reason": reason})
                continue
            companies.append({"rank": r["rank"], "corp_code": corp, "stock_code": info["stock_code"],
                              "stock_name": info["stock_name"], "corp_cls": info["corp_cls"],
                              "induty_code": info["induty_code"], "acc_mt": info["acc_mt"]})
            facts += rows + _annual_items(api, corp)
            filings += [{"corp_code": corp, "report_nm": " ".join(f["report_nm"].split()),
                         "rcept_no": f["rcept_no"], "rcept_dt": f["rcept_dt"]}
                        for f in client.list_filings(corp, "20260101", AS_OF.strftime("%Y%m%d"), pblntf_ty="A")]
            log(f"{r['rank']}위 {info['stock_name']} (호출 {client.calls}회)")
            break
    return {"as_of": AS_OF.isoformat(), "fetched_on": date.today().isoformat(),
            "source": "금융감독원 OpenDART (https://opendart.fss.or.kr): corpCode, fnlttMultiAcnt, company, "
                      "fnlttSinglAcntAll, alotMatter, stockTotqySttus, list",
            "ranking_failed": failed, "ranking": ranking, "companies": companies, "skipped": skipped, "filings": filings, "facts": facts}


def dump_snapshot(snapshot: dict) -> str:
    """항목마다 한 줄로 적어 diff 를 읽을 수 있게 한다."""
    parts = []
    for k, v in snapshot.items():
        if isinstance(v, list):
            body = ",\n".join("  " + json.dumps(x, ensure_ascii=False) for x in v)
            parts.append(f" {json.dumps(k)}: [\n{body}\n ]")
        else:
            parts.append(f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}")
    return "{\n" + ",\n".join(parts) + "\n}\n"

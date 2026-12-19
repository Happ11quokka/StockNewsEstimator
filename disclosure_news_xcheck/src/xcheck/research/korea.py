"""한국 기업 자료 도구: OpenDART 공시 목록·원문, NAVER 뉴스 검색. 재무제표, 사업보고서, 계산은 각자의 모듈에 있다.

기준일 뒤의 자료는 여기서 걸러 낸다. 공시 목록의 비고(rm)는 '나중에 정정됨' 같은 기준일 뒤 정보가 섞여 돌려주지 않는다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from anthropic import beta_tool

from xcheck.dart_api.client import DartApiError, DartClient
from xcheck.news_api import KST, NaverHubError, NaverHubNewsClient, NewsItem

from . import business_report, calculator, financials
from .dart_text import PART_CHARS, document_text, filing_url, split_parts
from .types import RoleTools, ToolContext, ToolError

LISTING, DOCUMENT, NEWS = "공시 목록", "공시 원문", "뉴스"
MAX_FILINGS = 40
MAX_NEWS = 20
NEWS_PAGE, NEWS_PAGES = 100, 3
DEFAULT_DAYS = 365
DART_GUIDE = "- DART: 이 기업의 공시 목록과 공시 원문입니다."
NEWS_GUIDE = "- NAVER 뉴스: 제목과 짧은 요약만 있고 기사 전문은 없습니다. 요약에 없는 내용을 기사에 있다고 쓰지 않습니다."
ROLE_TOOLS = {
    "news_regulation": RoleTools(("search_news", "calculate"), "\n".join([NEWS_GUIDE, calculator.GUIDE])),
    "filings_finance": RoleTools(("list_disclosures", "read_disclosure", "get_financials", "calculate"),
                                 "\n".join([DART_GUIDE, financials.GUIDE, calculator.GUIDE])),
    "business_impact": RoleTools(("read_business_report", "list_disclosures", "read_disclosure", "search_news", "calculate"),
                                 "\n".join([business_report.GUIDE, DART_GUIDE, NEWS_GUIDE, calculator.GUIDE])),
}


def _day(text: str, default: date) -> date:
    if not text:
        return default
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ToolError(f"날짜는 YYYY-MM-DD 로 씁니다: {text}") from None


def _period(date_from: str, date_to: str, as_of: date) -> tuple[date, date]:
    until = min(_day(date_to, as_of), as_of)
    since = _day(date_from, until - timedelta(days=DEFAULT_DAYS))
    if since > until:
        raise ToolError(f"시작일이 끝일보다 늦습니다(기준일 {as_of.isoformat()} 뒤는 조회할 수 없음)")
    return since, until


def _dump(x) -> str:
    return json.dumps(x, ensure_ascii=False)


@dataclass(frozen=True)
class KoreaToolset:
    dart: DartClient
    naver: NaverHubNewsClient
    guide: str = "\n".join([DART_GUIDE, NEWS_GUIDE, financials.GUIDE, business_report.GUIDE, calculator.GUIDE])
    scope_note: str = "- 기사는 제목과 요약만 봤으므로 그 범위를 넘지 않습니다."

    @property
    def roles(self) -> dict[str, RoleTools]:
        return dict(ROLE_TOOLS)

    def build(self, ctx: ToolContext) -> list:
        texts: dict[str, str] = {}  # 접수번호 → 원문 글

        @beta_tool
        def list_disclosures(date_from: str = "", date_to: str = "", keyword: str = "", limit: int = 20) -> str:
            """이 기업이 DART 에 낸 공시 목록을 최신순으로 돌려줍니다. 원문은 read_disclosure 로 읽습니다.

            Args:
                date_from: 시작일 YYYY-MM-DD. 비우면 끝일의 1년 전.
                date_to: 끝일 YYYY-MM-DD. 비우면 기준일.
                keyword: 보고서 이름에 든 말(예: 공급계약, 사업보고서). 비우면 전체.
                limit: 최대 건수(기본 20, 최대 40).
            """
            if not ctx.company.corp_code:  # 비우면 OpenDART 가 모든 기업의 공시를 돌려준다
                raise ToolError("이 기업의 DART 고유번호를 몰라 공시를 조회할 수 없습니다.")
            since, until = _period(date_from, date_to, ctx.as_of)
            try:
                listed = self.dart.list_filings(ctx.company.corp_code, since.strftime("%Y%m%d"),
                                                until.strftime("%Y%m%d"), None)
            except DartApiError as e:
                raise ToolError(str(e)) from e
            kw = re.sub(r"[\sㆍ·]", "", keyword)
            rows = [x for x in listed if since.strftime("%Y%m%d") <= x["rcept_dt"] <= until.strftime("%Y%m%d")
                    and kw in re.sub(r"[\sㆍ·]", "", x["report_nm"])]
            rows.sort(key=lambda x: (x["rcept_dt"], x["rcept_no"]), reverse=True)
            out = []
            for x in rows[:max(1, min(limit, MAX_FILINGS))]:
                name, filer, d = x["report_nm"].strip(), x.get("flr_nm", ""), x["rcept_dt"]
                ev = ctx.evidence.add(kind=LISTING, title=name, date=f"{d[:4]}-{d[4:6]}-{d[6:8]}",
                                      url=filing_url(x["rcept_no"]), content=f"제출인 {filer}" if filer else "",
                                      source_id=x["rcept_no"])
                out.append({"evidence_id": ev.id, "rcept_no": x["rcept_no"], "date": ev.date, "report": name,
                            "filer": filer})
            return _dump({"total": len(rows), "shown": len(out), "filings": out})

        @beta_tool
        def read_disclosure(rcept_no: str, part: int = 1, keyword: str = "") -> str:
            """공시 원문을 나눠 읽습니다. 먼저 list_disclosures 로 찾은 접수번호만 읽을 수 있습니다.

            Args:
                rcept_no: 접수번호 14자리.
                part: 몇 번째 부분인지(1부터). 전체 부분 수는 total_parts 로 알려 줍니다.
                keyword: 원문에서 찾을 말. 주면 part 이후 그 말이 처음 나오는 부분을 돌려줍니다.
            """
            listed = ctx.evidence.find(kind=LISTING, source_id=rcept_no)
            if listed is None:
                raise ToolError("목록에서 확인한 공시가 아닙니다. list_disclosures 로 먼저 찾으세요.")
            if rcept_no not in texts:
                try:
                    texts[rcept_no] = document_text(self.dart.document(rcept_no))
                except DartApiError as e:
                    raise ToolError(str(e)) from e
            text = texts[rcept_no]
            parts = split_parts(text, PART_CHARS)
            if not parts:
                raise ToolError("원문에 읽을 글이 없습니다.")
            if not 1 <= part <= len(parts):
                raise ToolError(f"part 는 1~{len(parts)} 입니다.")
            extra = {}
            if keyword:
                hits = [i for i, x in enumerate(parts, 1) if keyword in x]
                after = [h for h in hits if h >= part]
                if not after:
                    raise ToolError(f"'{keyword}' 가 {part}번째 부분부터 없습니다. 나온 부분: {hits[:20] or '없음'}")
                part, extra = after[0], {"keyword_parts": hits[:20]}
            ev = ctx.evidence.add(kind=DOCUMENT, title=f"{listed.title} ({part}/{len(parts)})", date=listed.date,
                                  url=listed.url, content=parts[part - 1], source_id=rcept_no)
            return _dump({"evidence_id": ev.id, "report": listed.title, "date": listed.date, "part": part,
                          "total_parts": len(parts), **extra, "text": ev.content})

        @beta_tool
        def search_news(query: str, date_from: str = "", date_to: str = "", sort: Literal["sim", "date"] = "sim",
                        limit: int = 10) -> str:
            """NAVER 뉴스를 검색해 제목과 요약을 돌려줍니다. 기사 전문은 없습니다.

            Args:
                query: 검색어. 기업 이름과 주제를 함께 씁니다(예: 삼성중공업 LNG선 수주).
                date_from: 시작일 YYYY-MM-DD. 비우면 끝일의 1년 전.
                date_to: 끝일 YYYY-MM-DD. 비우면 기준일.
                sort: sim 은 관련도순, date 는 최신순.
                limit: 최대 건수(기본 10, 최대 20).
            """
            since, until = _period(date_from, date_to, ctx.as_of)
            limit = max(1, min(limit, MAX_NEWS))
            found: dict[str, NewsItem] = {}
            try:
                for page in range(NEWS_PAGES):  # API 에 날짜 조건이 없어 받아서 거른다
                    items = self.naver.search(query, display=NEWS_PAGE, start=page * NEWS_PAGE + 1, sort=sort)
                    for n in items:
                        if since <= n.published_at.astimezone(KST).date() <= until:
                            found.setdefault(n.url, n)
                    if len(found) >= limit or len(items) < NEWS_PAGE:
                        break
            except NaverHubError as e:
                raise ToolError(str(e)) from e
            out = []
            for n in list(found.values())[:limit]:
                ev = ctx.evidence.add(kind=NEWS, title=n.title, date=n.published_at.astimezone(KST).date().isoformat(),
                                      url=n.url, content=n.description)
                out.append({"evidence_id": ev.id, "date": ev.date, "title": n.title, "summary": n.description})
            note = {} if out else {"note": "이 기간에서 찾은 기사가 없습니다. 검색 상위 300건만 보므로 기사가 없다는 뜻은 아닙니다."}
            return _dump({"shown": len(out), "articles": out, **note})

        return [list_disclosures, read_disclosure, search_news, *financials.build(self.dart, ctx),
                *business_report.build(self.dart, ctx), *calculator.build(ctx)]

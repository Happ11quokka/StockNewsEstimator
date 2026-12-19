"""SEC 공시 도구: 기업 찾기, 제출 목록, 전문 검색, 공시 원문. 기준일 뒤에 제출된 공시는 돌려주지 않고 읽지도 않는다."""
from __future__ import annotations

import re
import threading
from datetime import date

from anthropic import beta_tool

from .dart_text import PART_CHARS, split_parts
from .html_text import parse_html
from .sec_client import Filing, SecClient, SecError
from .tool_common import day, dump, period, pick_part
from .types import ToolContext, ToolError

LISTING, DOCUMENT = "SEC 공시 목록", "SEC 공시 원문"
MAX_FILINGS = 40
MAX_COMPANIES = 10
FULL_TEXT_FROM = date(2001, 1, 1)  # 전문 검색이 되는 첫 해
TOOL_NAMES = ("find_sec_company", "list_sec_filings", "search_sec_filings", "list_sec_documents", "read_sec_filing")
GUIDE = """- SEC 공시: company 에는 티커나 CIK 를 씁니다. 비우면 조사 대상 기업입니다. 다른 기업의 공시도 볼 수 있습니다.
- 8-K 는 본문이 짧고 실적 발표 같은 내용은 첨부(EX-99 등)에 있습니다. list_sec_documents 로 파일을 찾아 read_sec_filing 의 document 로 읽습니다.
- 공시 원문은 길어 나뉘어 나옵니다. keyword 에 영어 낱말을 넣어 필요한 부분을 찾습니다.
- 공시의 표는 대개 백만달러나 천달러 단위입니다. 주당 값이나 주식 수가 섞인 표의 수치를 계산할 때는 unit 을 함께 줍니다(백만달러, 천달러, 달러/주, 백만주, 천주, 주)."""


def resolve_company(sec: SecClient, ctx: ToolContext, company: str) -> int:
    """티커, CIK → CIK. 비우면 조사 대상 기업(Company.stock_code 가 티커 또는 CIK)."""
    want = company.strip() or ctx.company.stock_code.strip()
    if not want:
        raise ToolError("company 에 티커나 CIK 를 주세요. 모르면 find_sec_company 로 찾습니다.")
    if m := re.fullmatch(r"(?:CIK)?\s*0*(\d{1,10})", want, re.I):
        return int(m[1])
    ticker = want.upper().replace(".", "-")
    try:
        hit = next((c for c in sec.companies() if c["ticker"].upper() == ticker), None)
    except SecError as e:
        raise ToolError(str(e)) from e
    if hit is None:
        raise ToolError(f"'{want[:40]}' 티커가 SEC 의 현재 목록에 없습니다. find_sec_company 로 찾거나 CIK 를 쓰세요.")
    return hit["cik"]


def find_companies(sec: SecClient, query: str) -> list[dict]:
    """티커가 같은 기업, 없으면 이름에 낱말이 모두 든 기업."""
    rows = sec.companies()
    ticker = query.strip().upper().replace(".", "-")
    if hit := [c for c in rows if c["ticker"].upper() == ticker]:
        return hit
    words = re.findall(r"[a-z0-9]+", query.lower())
    if not words:
        return []
    found = [c for c in rows if all(w in re.findall(r"[a-z0-9]+", c["name"].lower()) for w in words)]
    return sorted(found, key=lambda c: len(c["name"]))


def _matches(form: str, forms: str) -> bool:
    wanted = [f.strip().upper() for f in forms.split(",") if f.strip()]
    return not wanted or form.upper() in wanted or form.upper().removesuffix("/A") in wanted


def build(sec: SecClient, ctx: ToolContext) -> list:
    seen: dict[str, Filing] = {}  # 이번 실행에서 확인한 공시. 모두 기준일까지 제출된 것
    in_list: set[str] = set()     # 그 가운데 기업의 공시 목록에서 본 것. 전문 검색의 document 는 첨부일 수 있다
    texts: dict[tuple[str, str], list[str]] = {}
    lock = threading.Lock()
    as_of = ctx.as_of.isoformat()

    def record(f: Filing, *, searched: bool = False):
        with lock:
            if searched:
                seen.setdefault(f.accession, f)
            else:  # 대표 문서, 서식, 기간은 공시 목록의 것이 맞다
                seen[f.accession] = f
                in_list.add(f.accession)
        about = "; ".join(x for x in (f"기간 {f.report_date}" if f.report_date else "", f.description,
                                      f"항목 {f.items}" if f.items else "") if x)
        return ctx.evidence.add(kind=LISTING, title=f"{f.company} {f.form}", date=f.filed, url=f.url(), content=about,
                                source_id=f.accession)

    def in_filing_list(f: Filing) -> Filing:
        """전문 검색에서만 본 공시면 기업의 공시 목록에서 다시 찾는다(대표 문서를 안다). 목록에 없으면 그대로."""
        if f.accession in in_list:
            return f
        try:
            hit = next((x for x in sec.filings(f.cik, f"{f.filed[:4]}-01-01") if x.accession == f.accession and x.filed <= as_of), None)
        except SecError as e:
            raise ToolError(str(e)) from e
        if hit is None:
            return f
        record(hit)
        return hit

    def days(date_from: str, date_to: str, first: date) -> tuple[str, str]:
        since, until = period(date_from, date_to, ctx.as_of, first)
        return since.isoformat(), until.isoformat()

    def listed(accession_no: str, company: str) -> Filing:
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession_no):
            raise ToolError("accession_no 는 0000320193-24-000123 꼴입니다.")
        if f := seen.get(accession_no):
            return f
        cik = resolve_company(sec, ctx, company)
        try:
            # 오래된 묶음까지 모두 받지 않게, 접수번호에 든 해의 1월 1일부터만 찾는다
            yy = int(accession_no[11:13])
            rows = sec.filings(cik, f"{1900 + yy if yy > 90 else 2000 + yy}-01-01")
        except SecError as e:
            raise ToolError(str(e)) from e
        f = next((f for f in rows if f.accession == accession_no and f.filed <= as_of), None)
        if f is None:
            raise ToolError(f"이 기업이 기준일 {as_of} 까지 낸 공시에서 찾지 못했습니다. 목록이나 검색으로 먼저 확인하세요.")
        record(f)
        return f

    @beta_tool
    def find_sec_company(query: str) -> str:
        """미국 상장사를 이름이나 티커로 찾아 CIK 를 돌려줍니다. 지금 상장된 기업만 나옵니다.

        Args:
            query: 영어 기업 이름 또는 티커.
        """
        try:
            found = find_companies(sec, query)
        except SecError as e:
            raise ToolError(str(e)) from e
        note = {} if found else {"note": "지금 목록에 없습니다. 이름이 바뀌었거나 상장폐지된 기업이면 search_sec_filings 결과의 CIK 를 쓰세요."}
        return dump({"total": len(found), "companies": found[:MAX_COMPANIES], **note})

    @beta_tool
    def list_sec_filings(company: str = "", forms: str = "", date_from: str = "", date_to: str = "", limit: int = 20) -> str:
        """기업이 SEC 에 낸 공시 목록을 최신순으로 돌려줍니다. 원문은 read_sec_filing 으로 읽습니다.

        Args:
            company: 티커 또는 CIK. 비우면 조사 대상 기업.
            forms: 서식. 쉼표로 여럿(예: 10-K, 10-Q, 8-K, DEF 14A). 정정본(/A)도 함께 나옵니다. 비우면 전체.
            date_from: 제출일의 시작 YYYY-MM-DD. 비우면 끝일의 2년 전.
            date_to: 제출일의 끝 YYYY-MM-DD. 비우면 기준일.
            limit: 최대 건수(기본 20, 최대 40).
        """
        cik = resolve_company(sec, ctx, company)
        until = min(day(date_to, ctx.as_of), ctx.as_of)
        since, last = days(date_from, date_to, date(until.year - 2, until.month, 1))
        try:
            rows = [f for f in sec.filings(cik, since) if since <= f.filed <= last and _matches(f.form, forms)]
        except SecError as e:
            raise ToolError(str(e)) from e
        out = [{"evidence_id": record(f).id, "accession_no": f.accession, "form": f.form, "filed": f.filed,
                "period": f.report_date, "document": f.document, "description": f.description,
                **({"items": f.items} if f.items else {})} for f in rows[:max(1, min(limit, MAX_FILINGS))]]
        return dump({"company": rows[0].company if rows else "", "cik": cik, "since": since, "total": len(rows),
                     "shown": len(out), "filings": out})

    @beta_tool
    def search_sec_filings(query: str, company: str = "", forms: str = "", date_from: str = "", date_to: str = "",
                           limit: int = 10) -> str:
        """SEC 공시와 첨부의 전문을 검색합니다(2001년부터). 본문은 나오지 않으니 read_sec_filing 으로 읽습니다.

        Args:
            query: 영어 검색어. 낱말은 모두 들어 있어야 하고, 정확한 구절은 큰따옴표로 묶습니다.
            company: 티커 또는 CIK 로 좁힙니다. 비우면 모든 기업.
            forms: 서식. 쉼표로 여럿(예: 10-K, 8-K).
            date_from: 제출일의 시작 YYYY-MM-DD.
            date_to: 제출일의 끝 YYYY-MM-DD. 비우면 기준일.
            limit: 최대 건수(기본 10, 최대 40).
        """
        if not query.strip():
            raise ToolError("검색어가 비어 있습니다.")
        since, until = days(date_from, date_to, FULL_TEXT_FROM)
        cik = resolve_company(sec, ctx, company) if company.strip() else None
        try:
            rows = sec.full_text(query.strip(), start=since, end=until, cik=cik,
                                 forms=",".join(f.strip().upper() for f in forms.split(",") if f.strip()))
        except SecError as e:
            raise ToolError(str(e)) from e
        rows = [f for f in rows if since <= f.filed <= until]
        out = [{"evidence_id": record(f, searched=True).id, "company": f.company, "cik": f.cik, "accession_no": f.accession,
                "form": f.form, "filed": f.filed, "period": f.report_date, "document": f.document,
                "description": f.description} for f in rows[:max(1, min(limit, MAX_FILINGS))]]
        return dump({"shown": len(out), "filings": out})

    @beta_tool
    def list_sec_documents(accession_no: str, company: str = "") -> str:
        """공시 하나에 든 파일(본문과 첨부)의 이름과 크기를 돌려줍니다. main_document 는 본문이고, 모르면 비어 있습니다.

        Args:
            accession_no: 접수번호(예: 0000320193-24-000123).
            company: 목록이나 검색에서 보지 않은 접수번호면 그 기업의 티커나 CIK.
        """
        f = in_filing_list(listed(accession_no, company))
        try:
            names = [d for d in sec.documents(f) if re.search(r"\.(?:html?|txt)$", d["name"], re.I)
                     and not re.fullmatch(r"R\d+\.htm|.*-index(?:-headers)?\.html?", d["name"], re.I)]
        except SecError as e:
            raise ToolError(str(e)) from e
        return dump({"accession_no": f.accession, "form": f.form, "filed": f.filed, "main_document": f.document if f.accession in in_list else "",
                     "documents": names[:100]})

    @beta_tool
    def read_sec_filing(accession_no: str, document: str = "", company: str = "", part: int = 1, keyword: str = "") -> str:
        """SEC 공시의 본문이나 첨부를 나눠 읽습니다.

        Args:
            accession_no: 접수번호(예: 0000320193-24-000123).
            document: 파일 이름. 비우면 공시의 본문. 검색에서 나온 첨부는 그 이름을 줍니다.
            company: 목록이나 검색에서 보지 않은 접수번호면 그 기업의 티커나 CIK.
            part: 몇 번째 부분인지(1부터). 전체 부분 수는 total_parts 로 알려 줍니다.
            keyword: 본문에서 찾을 영어 말. 주면 part 이후 그 말이 처음 나오는 부분을 돌려줍니다.
        """
        f = listed(accession_no, company)
        if not document.strip():
            f = in_filing_list(f)
        name = document.strip() or (f.document if f.accession in in_list else "")
        if not name:
            raise ToolError("대표 문서를 알 수 없습니다. list_sec_documents 로 파일 이름을 찾아 document 에 주세요.")
        if not re.fullmatch(r"(?:[\w\-]+/)?[\w\-][\w.\-]*\.(?:html?|txt)", name, re.I | re.A):
            raise ToolError("document 는 이 공시에 든 .htm 또는 .txt 파일 이름입니다.")
        key = (f.accession, name)
        if key not in texts:
            try:
                raw = sec.document(f, name)
            except SecError as e:
                raise ToolError(str(e)) from e
            is_html = re.search(r"<(?:html|table|div|p)\b", raw[:200_000], re.I)
            texts[key] = split_parts(parse_html(raw).text if is_html else raw, PART_CHARS)
        parts = texts[key]
        if not parts:
            raise ToolError("문서에 읽을 글이 없습니다.")
        part, extra = pick_part(parts, part, keyword)
        period_text = f" (기간 {f.report_date})" if f.report_date else ""
        ev = ctx.evidence.add(kind=DOCUMENT, title=f"{f.company} {f.form}{period_text} · {name} ({part}/{len(parts)})",
                              date=f.filed, url=f.url(name), content=parts[part - 1], source_id=f.accession)
        return dump({"evidence_id": ev.id, "company": f.company, "form": f.form, "filed": f.filed, "period": f.report_date,
                     "document": name, "part": part, "total_parts": len(parts), **extra, "text": ev.content})

    return [find_sec_company, list_sec_filings, search_sec_filings, list_sec_documents, read_sec_filing]

"""웹 검색과 웹 문서 읽기 도구. 막은 주소와 기준일 뒤의 자료는 모델에게 주지 않고 기록만 남긴다.

날짜는 검색 서비스가 어림한 게시일과 문서에 적힌 게시일·수정일로 본다. 하나라도 기준일 뒤면 쓰지 않는다: 지금 읽는 글은
마지막으로 고친 글이라, 게시일이 앞서도 기준일 뒤의 내용이 섞였을 수 있다. 날짜 칸이 있는데 읽지 못하면 기준일까지의 자료인지
확인할 수 없으므로 쓰지 않고, 날짜 칸이 없거나 비어 있으면(null, 해만 적음) 제목 앞에 UNDATED 를 붙인다.
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Literal

from anthropic import beta_tool

from .blocklist import BlockLog, Blocklist
from .dart_text import PART_CHARS, split_parts
from .html_text import parse_day, parse_html, unreadable_day
from .types import ToolContext, ToolError
from .tool_common import day, dump, pick_part
from .web_client import AddressRefused, FetchError, PageFetcher, TavilyClient, TavilyError, parse_url

SEARCH, PAGE = "웹 검색", "웹 문서"
UNDATED = "[날짜 확인 안 됨]"
MAX_RESULTS = 10
MAX_SNIPPET = 2000
TOOL_NAMES = ("web_search", "read_web_page")
GUIDE = f"""- 웹 검색(web_search): 제목과 발췌만 나옵니다. 중요한 내용은 read_web_page 로 본문을 읽고 확인합니다.
- 웹 문서(read_web_page): HTML 과 일반 글만 읽습니다(PDF 는 읽지 못함). SEC 공시는 SEC 도구로 읽습니다.
- 제목에 {UNDATED} 이 붙은 자료는 기준일까지 나온 것인지 알 수 없습니다. 다른 자료로 확인하고, 그 자료만 있으면 날짜를 확인하지 못했다고 씁니다."""


_UNREAD = "날짜 칸을 읽지 못함: "


class _Blocked(FetchError):
    pass


def _url_day(url: str) -> date | None:
    m = re.search(r"/((?:19|20)\d\d)[/-](\d{1,2})[/-](\d{1,2})(?=[/-]|$)", url)
    return parse_day(f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}") if m else None


def build(search: TavilyClient, fetcher: PageFetcher, blocklist: Blocklist, log: BlockLog, ctx: ToolContext) -> list:
    pages: dict[str, tuple] = {}         # 요청한 주소 → (제목, 날짜, 마지막 주소, 부분들)
    hinted: dict[str, date | None] = {}  # 검색에 나온 주소 → 어림한 게시일
    about = {"company": ctx.company.name, "as_of": ctx.as_of.isoformat()}

    def refuse(tool: str, where: str, url: str, reason: str) -> None:
        log.add(tool=tool, where=where, url=url, reason=reason, **about)

    @beta_tool
    def web_search(query: str, date_from: str = "", date_to: str = "", topic: Literal["general", "news", "finance"] = "general",
                   limit: int = 8) -> str:
        """웹을 검색해 제목, 주소, 본문 발췌를 돌려줍니다. 기준일까지의 자료만 나옵니다.

        Args:
            query: 검색어. 영어로 쓰고 기업 이름과 주제를 함께 넣습니다.
            date_from: 게시일의 시작 YYYY-MM-DD. 비우면 제한 없음.
            date_to: 게시일의 끝 YYYY-MM-DD. 비우면 기준일.
            topic: news 는 최근 보도, finance 는 금융 자료, general 은 전체.
            limit: 최대 건수(기본 8, 최대 10).
        """
        if not query.strip():
            raise ToolError("검색어가 비어 있습니다.")
        until = min(day(date_to, ctx.as_of), ctx.as_of)
        since = day(date_from, None)
        if since and since > until:
            raise ToolError(f"시작일이 끝일보다 늦습니다(기준일 {ctx.as_of.isoformat()} 뒤는 검색할 수 없음)")
        try:
            rows = search.search(query.strip(), end_date=until.isoformat(), start_date=since.isoformat() if since else "",
                                 topic=topic, max_results=max(1, min(limit, MAX_RESULTS)))
        except TavilyError as e:
            raise ToolError(str(e)) from e
        out = []
        for x in rows:
            url, title, text = x["url"], str(x.get("title") or ""), str(x.get("content") or "")[:MAX_SNIPPET]
            try:
                u = parse_url(url)
            except AddressRefused as e:
                refuse("web_search", "검색 결과", url, str(e))
                continue
            if reason := blocklist.url(str(u), u.host) or blocklist.text(f"{title}\n{text}"):
                refuse("web_search", "검색 결과", url, reason)
                continue
            stated = parse_day(x.get("published_date"))
            if unreadable_day(x.get("published_date")):
                refuse("web_search", "검색 결과", url, _UNREAD + str(x["published_date"])[:80])
                continue
            days = [d for d in (stated, _url_day(url)) if d]
            hinted[str(u)] = max(days, default=None)
            if any(d > until for d in days):
                if max(days) > ctx.as_of:
                    refuse("web_search", "검색 결과", url, f"기준일 뒤 자료({max(days).isoformat()})")
                continue
            if since and days and max(days) < since:
                continue
            when = days[0].isoformat() if days else ""
            ev = ctx.evidence.add(kind=SEARCH, title=title if when else f"{UNDATED} {title}", date=when, url=url, content=text)
            out.append({"evidence_id": ev.id, "date": when or "확인 안 됨", "title": title, "url": url, "excerpt": text})
        return dump({"shown": len(out), "results": out, **({} if out else {"note": "쓸 수 있는 결과가 없습니다. 검색어를 바꿔 보세요."})})

    def load(url: str) -> tuple:
        def check(hop_url: str, host: str, hop: int) -> None:
            where = "이동한 주소" if hop else "요청 주소"
            if reason := blocklist.url(hop_url, host):
                refuse("read_web_page", where, hop_url, reason)
                raise _Blocked("이 조사에서 쓸 수 없는 주소입니다. 다른 자료를 찾으세요.")
            if host == "sec.gov" or host.endswith(".sec.gov"):
                m = re.search(r"/data/0*(\d+)/(\d{10})-?(\d{2})-?(\d{6})", hop_url)
                hint = f'(company="{m[1]}", accession_no="{m[2]}-{m[3]}-{m[4]}")' if m else ""
                raise _Blocked(f"SEC 자료는 SEC 도구로 읽습니다: read_sec_filing{hint}")
            late = max((d for d in (_url_day(hop_url), hinted.get(hop_url)) if d), default=None)
            if late and late > ctx.as_of:
                refuse("read_web_page", where, hop_url, f"기준일 뒤 자료({late.isoformat()})")
                raise _Blocked("기준일 뒤에 나온 자료라 읽지 않습니다.")

        try:
            page = fetcher.fetch(url, check)
        except _Blocked as e:
            raise ToolError(str(e)) from e
        except AddressRefused as e:
            refuse("read_web_page", "주소 검사", url, str(e))
            raise ToolError(str(e)) from e
        except FetchError as e:
            raise ToolError(str(e)) from e
        if page.content_type == "text/plain":
            title, text, days, unread = "", page.text, [], []
        else:
            doc = parse_html(page.text)
            title, text, days, unread = doc.title, doc.text, doc.published + doc.modified, doc.unread_dates
        if reason := blocklist.text(page.text) or blocklist.text(f"{title}\n{text}"):
            refuse("read_web_page", "본문", page.url, reason)
            raise ToolError("이 조사에서 쓸 수 없는 문서입니다. 다른 자료를 찾으세요.")
        if days and max(days) > ctx.as_of:
            refuse("read_web_page", "본문", page.url, f"기준일 뒤 자료({max(days).isoformat()})")
            raise ToolError("기준일 뒤에 나왔거나 고친 문서라 읽지 않습니다.")
        if unread:
            refuse("read_web_page", "본문", page.url, _UNREAD + unread[0][:80])
            raise ToolError("문서의 날짜를 읽을 수 없어 기준일까지 나온 것인지 확인하지 못했습니다. 다른 자료를 찾으세요.")
        days = days or [d for d in (_url_day(page.url), hinted.get(page.url), hinted.get(str(parse_url(url)))) if d]
        if not days and (d := parse_day(page.last_modified)) and d <= ctx.as_of:
            days = [d]  # 그 뒤로 바뀌지 않았다는 서버의 표시. 기준일 뒤면 요청마다 새로 만드는 문서일 수 있어 보지 않는다
        parts = split_parts(text, PART_CHARS)
        if not parts:
            raise ToolError("문서에 읽을 글이 없습니다(화면을 스크립트로 그리는 사이트일 수 있습니다).")
        return title or page.url, days[0].isoformat() if days else "", page.url, parts

    @beta_tool
    def read_web_page(url: str, part: int = 1, keyword: str = "") -> str:
        """웹 문서의 본문을 나눠 읽습니다.

        Args:
            url: 문서 주소(http 또는 https).
            part: 몇 번째 부분인지(1부터). 전체 부분 수는 total_parts 로 알려 줍니다.
            keyword: 본문에서 찾을 말. 주면 part 이후 그 말이 처음 나오는 부분을 돌려줍니다.
        """
        if url not in pages:
            pages[url] = load(url)
        title, when, final, parts = pages[url]
        part, extra = pick_part(parts, part, keyword)
        name = f"{title} ({part}/{len(parts)})"
        ev = ctx.evidence.add(kind=PAGE, title=name if when else f"{UNDATED} {name}", date=when, url=final, content=parts[part - 1])
        return dump({"evidence_id": ev.id, "title": title, "date": when or "확인 안 됨", "url": final, "part": part,
                     "total_parts": len(parts), **extra, "text": ev.content})

    return [web_search, read_web_page]

"""사업보고서 도구: 정기보고서 원문(수 MB)에서 사업부문·수주·생산능력 같은 항목만 찾아 크기를 제한해 돌려준다."""
from __future__ import annotations

import json
import re
from typing import Literal

from anthropic import beta_tool

from xcheck.dart_api.client import DartApiError, DartClient

from .dart_text import PeriodicReport, document_text, filing_url, periodic_reports, split_parts
from .types import ToolContext, ToolError

BUSINESS_REPORT = "사업보고서"
EXCERPT_CHARS = 4000  # 한 번에 돌려주는 크기
GUIDE = ("- 사업보고서(read_business_report): 사업부문, 수주, 생산능력 같은 항목만 골라 읽습니다. "
         "금융회사처럼 양식이 다른 기업에는 없는 항목이 있습니다.")

_BUSINESS, _FINANCE = "사업의 내용", "재무에 관한 사항"
# 항목 → (장, 절 제목에 든 말, 그 안에서 읽기 시작할 말). 절을 못 찾으면 장 전체에서 시작할 말을 찾는다
TOPICS = {
    "사업부문": (_BUSINESS, ("사업의 개요", "제품 및 서비스", "영업의 현황", "기타 참고사항"), ()),
    "매출": (_BUSINESS, ("매출 및 수주", "영업의 현황"), ("매출실적", "매출 실적", "매출에 관한")),
    "수주": (_BUSINESS, ("매출 및 수주",), ("수주상황", "수주 상황", "수주현황", "수주 현황", "수주잔고", "수주")),
    "생산능력": (_BUSINESS, ("생산설비", "영업설비"), ("생산능력", "생산 능력", "생산실적", "가동률")),
    "요약재무": (_FINANCE, ("요약재무정보",), ()),
}
_TITLE = re.compile(r'<TITLE\b[^>]*ATOC="Y"[^>]*>(.*?)</TITLE>', re.S | re.I)
_CHAPTER = re.compile(r"^\s*[IVXⅠ-Ⅻ]+\s*\.")


def sections(raw: bytes) -> list[tuple[str, str, str]]:
    """원문 → [(장, 절 제목, 절의 원문 XML)]. 목차에 오르는 제목만 본다."""
    try:
        doc = raw.decode("utf-8")
    except UnicodeDecodeError:
        doc = raw.decode("cp949", errors="replace")
    marks = [(m.start(), document_text(m.group(1).encode()).replace("\n", " ")) for m in _TITLE.finditer(doc)]
    out, chapter = [], ""
    for (start, title), end in zip(marks, [m[0] for m in marks[1:]] + [len(doc)]):
        if _CHAPTER.match(title):
            chapter = title
        out.append((chapter, title, doc[start:end]))
    return out


def excerpt(raw: bytes, topic: str) -> tuple[list[str], str] | None:
    """(절 제목들, 그 항목의 글). 항목이 없으면 None."""
    chapter, titles, starts = TOPICS[topic]
    rows = [s for s in sections(raw) if chapter in s[0]]
    picked = [s for s in rows if any(t in s[1] for t in titles)]
    for group in ([picked, rows] if starts else [picked or rows]):  # 장 전체에서 찾을 때는 소제목만 믿는다
        text = "\n".join(document_text(x.encode()) for _, _, x in group)
        if not starts:
            return ([t for _, t, _ in group], text) if text else None
        if (at := _start(text, starts, group is rows)) is not None:
            return [t for _, t, _ in group], text[at:]
    return None


def _start(text: str, words: tuple[str, ...], heading_only: bool) -> int | None:
    """항목이 시작하는 줄의 위치: 앞의 말부터 차례로, 그 말이 든 첫 줄(표의 행과 절 제목은 뺀다)."""
    for word in words:
        at = 0
        for line in text.splitlines(keepends=True):
            if word in line and "|" not in line and not re.match(r"\s*\d+\. .*(및 수주상황|생산설비)\s*$", line) \
                    and (len(line) <= 60 or not heading_only):
                return at
            at += len(line)
    return None


def build(dart: DartClient, ctx: ToolContext) -> list:
    raws: dict[str, bytes] = {}

    def load(report: PeriodicReport) -> bytes:
        if report.rcept_no not in raws:
            raws[report.rcept_no] = dart.document(report.rcept_no)
        return raws[report.rcept_no]

    @beta_tool
    def read_business_report(topic: Literal["사업부문", "매출", "수주", "생산능력", "요약재무"], year: int = 0,
                             report: Literal["사업보고서", "반기보고서", "분기보고서"] = "사업보고서", part: int = 1) -> str:
        """정기보고서에서 항목 하나를 찾아 읽습니다. 기준일까지 접수된 것 중 가장 최근 보고서(정정본 포함)를 봅니다.

        Args:
            topic: 읽을 항목. 요약재무는 보고서에 적힌 최근 3개년 요약 재무정보입니다.
            year: 결산 기간이 끝나는 해(예: 2025.12 보고서는 2025). 0 이면 가장 최근.
            report: 보고서 종류. 최근 분기의 수주상황은 분기·반기보고서에 있습니다.
            part: 길어서 나뉜 글의 몇 번째 부분인지(1부터).
        """
        if not ctx.company.corp_code:
            raise ToolError("이 기업의 DART 고유번호를 몰라 사업보고서를 조회할 수 없습니다.")
        if year and not 1999 <= year <= ctx.as_of.year:
            raise ToolError("year 는 기준일의 해까지입니다.")
        try:
            listed = periodic_reports(dart, ctx.company.corp_code, year or ctx.as_of.year - 2, ctx.as_of)
            same = [r for r in listed if r.kind == report and (not year or r.year == year)]
            if not same:
                raise ToolError(f"기준일 {ctx.as_of.isoformat()} 까지 접수된 {str(year) + '년 ' if year else ''}{report}가 없습니다.")
            latest = [r for r in same if (r.year, r.month) == (same[0].year, same[0].month)]
            for src in latest:  # 첨부만 고친 정정본처럼 본문이 없으면 그 앞의 접수를 본다
                if found := excerpt(load(src), topic):
                    break
            else:
                raise ToolError(f"{latest[0].name} 에서 '{topic}' 항목을 찾지 못했습니다. 회사가 적지 않았거나 양식이 다를 수 있습니다. "
                                "read_disclosure 의 keyword 로 원문을 찾아볼 수 있습니다.")
        except DartApiError as e:
            raise ToolError(str(e)) from e
        titles, text = found
        parts = split_parts(text, EXCERPT_CHARS)
        if not 1 <= part <= len(parts):
            raise ToolError(f"part 는 1~{len(parts)} 입니다.")
        ev = ctx.evidence.add(kind=BUSINESS_REPORT, title=f"{src.name} · {topic} ({part}/{len(parts)})", date=src.date,
                              url=filing_url(src.rcept_no), content=parts[part - 1], source_id=src.rcept_no)
        return json.dumps({"evidence_id": ev.id, "report": src.name, "rcept_no": src.rcept_no, "date": src.date,
                           "sections": titles[:10], "part": part, "total_parts": len(parts), "text": ev.content},
                          ensure_ascii=False)

    return [read_business_report]

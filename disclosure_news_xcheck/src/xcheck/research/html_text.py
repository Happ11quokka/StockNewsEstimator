"""HTML → 읽을 글과 날짜. SEC 공시 원문과 웹 문서가 함께 쓴다.

표는 한 행을 한 줄로, 칸은 ' | ' 로 나누고, 표가 끝나면 TABLE_END 줄을 넣는다(표 위의 '(in millions)' 가 어디까지 걸리는지
numbers.py 가 안다). 빈칸만 있는 칸은 뺀다. 미국 공시의 표는 $, 숫자, %, 닫는 괄호를 서로 다른 칸에 적으므로 하나로 합친다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

from .numbers import TABLE_END

_SKIP = {"script", "style", "noscript", "template", "svg", "ix:header"}  # ix:header 는 화면에 안 보이는 XBRL 정보
_BLOCK = {"p", "div", "li", "ul", "ol", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "header",
          "footer", "nav", "main", "aside", "blockquote", "pre", "dt", "dd", "title", "figure", "figcaption", "form"}
_LONG_CELL = 300  # 이보다 긴 칸은 자료 표가 아니라 화면 배치용 표로 보고 줄을 살린다
_PUBLISHED = {"article:published_time", "datepublished", "date", "dc.date", "dc.date.issued", "dcterms.issued",
              "dcterms.created", "dcterms.date", "pubdate", "publishdate", "publish-date", "publish_date",
              "publication_date", "parsely-pub-date", "sailthru.date", "citation_publication_date", "og:published_time"}
_MODIFIED = {"article:modified_time", "datemodified", "og:updated_time", "last-modified", "dcterms.modified",
             "dc.date.modified", "lastmod", "revised"}


@dataclass
class Document:
    title: str
    text: str
    published: list[date] = field(default_factory=list)  # 문서에 적힌 게시일
    modified: list[date] = field(default_factory=list)   # 문서에 적힌 수정일
    unread_dates: list[str] = field(default_factory=list)  # 날짜 칸에 있지만 읽지 못한 글


_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_MON = rf"({'|'.join(_MONTHS)})[a-z]*\.?"
_SEP = r"[\s,/\-]+"
_CLOCK = r"(?:\d{1,2}:\d{2}(?::\d{2})?\s+(?:[A-Z]{2,4}\s+)?)?"
# (모양, 년·월·일이 몇 번째 묶음인지). 시각이 사이에 낀 'Wed Apr 09 10:00:00 2025' 도 읽는다
_NAMED = [(re.compile(p, re.I), order) for p, order in (
    (rf"\b{_MON}{_SEP}(\d{{1,2}})(?:st|nd|rd|th)?{_SEP}{_CLOCK}(\d{{4}})\b", (3, 1, 2)),
    (rf"\b(\d{{1,2}})(?:st|nd|rd|th|\.)?{_SEP}(?:of\s+)?{_MON}{_SEP}(\d{{4}}|\d{{2}}(?![\d:]))", (3, 2, 1)),
    (rf"\b(\d{{4}}){_SEP}{_MON}{_SEP}(\d{{1,2}})\b", (1, 2, 3)))]
FIRST_YEAR = 1980  # 이보다 앞선 날짜는 0001-01-01, 1970-01-01 같은 빈칸 표시로 본다


def _day(y, m, d) -> list[date]:
    """날짜 하나 또는 빈 목록. 두 자리 해는 2000년대, d 가 0 이면 그달 마지막 날."""
    y, m, d = int(y) + (2000 if len(str(y)) == 2 else 0), int(m), int(d)
    try:
        found = date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1) if d == 0 and 1 <= m <= 12 else date(y, m, d)
    except ValueError:
        return []
    return [found] if found.year >= FIRST_YEAR else []


def parse_day(text: object) -> date | None:
    """날짜 칸의 글 → 날짜. ISO, 20250407(뒤에 시각이 붙어도), 2025-4-7, 2025년 4월 7일, April 7, 2025, 7-Apr-25, 2025 Apr 7,
    RFC 822, 유닉스 시각(초, 밀리초). 시간대는 바꾸지 않고 적힌 날짜를 그대로 쓴다(유닉스 시각은 UTC).

    하나로 정할 수 없으면 가능한 날짜 가운데 가장 늦은 쪽이다: 하나라도 기준일 뒤면 막기 위해서다. 04/07/2025 처럼 월과 일의
    순서를 알 수 없는 것, 2025-04 처럼 일이 없는 것(그달 마지막 날)이 그렇다. 해만 있으면 None."""
    s = str(text or "").strip()
    if m := re.match(r"((?:19|20)\d{2})(\d{2})(\d{2})(?:(?:\d{2}){0,3}$|(?!\d))", s):  # 1712102400 은 유닉스 시각이다
        if found := _day(*m.groups()):
            return found[0]
    if m := re.match(r"(\d{4})(?:([-/.])\s?(\d{1,2})\2\s?(\d{1,2})(?!\d)|[년年]\s?(\d{1,2})[월月]\s?(\d{1,2})[일日])", s):
        return next(iter(_day(m[1], m[3] or m[5], m[4] or m[6])), None)
    if m := re.match(r"(\d{1,2})([-/.])(\d{1,2})\2(\d{4}|\d{2})(?!\d)", s):
        a, b, c = m[1], m[3], m[4]
        year_first = _day(a, b, c) if len(c) == 2 and 20 <= int(a) < 40 else []
        return max(_day(c, a, b) + _day(c, b, a) + year_first, default=None)
    if re.fullmatch(r"\d{10}(?:\.\d+)?|\d{13}", s):
        return datetime.fromtimestamp(float(s[:10]), timezone.utc).date()
    named = [d for p, (y, mon, d_) in _NAMED for m in p.finditer(s) for d in _day(m[y], _MONTHS[m[mon].lower()], m[d_])]
    if named:
        return max(named)
    if m := re.fullmatch(r"(\d{4})[-/.](\d{1,2})", s):
        return next(iter(_day(m[1], m[2], 0)), None)
    if m := re.fullmatch(rf"{_MON}{_SEP}(\d{{4}})", s, re.I):
        return next(iter(_day(m[2], _MONTHS[m[1].lower()], 0)), None)
    try:
        found = parsedate_to_datetime(s).date()
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    return found if found.year >= FIRST_YEAR else None


def unreadable_day(text: object) -> bool:
    """날짜가 적힌 것 같은데 읽지 못했는지. 숫자가 없는 글(null, {{date}}, 사람 이름), 0, 해만 있는 것, 1970-01-01 같은 빈칸 표시는
    날짜 칸이 없는 것과 같다."""
    s = str(text or "").strip()
    if not re.search(r"[1-9]", s) or re.fullmatch(r"\d{4}", s) or re.match(r"(?:0\d{3}|19[0-7]\d)[-/.]", s):
        return False
    return parse_day(s) is None


def _join_cells(cells: list[str]) -> list[str]:
    out: list[str] = []
    glue = False
    for c in (re.sub(r"\s+", " ", x).strip() for x in cells):
        if not c:
            continue
        if out and (glue or re.fullmatch(r"\)?\s?%?|\)\s?%", c)):
            out[-1] += c
        else:
            out.append(c)
        glue = re.fullmatch(r"(?:US|U\.S\.)?\s?[$€£¥]\s?\(?|\(", c) is not None
    return [re.sub(r"^([$€£¥])\s?\((.*)", r"(\1\2", re.sub(r"^([$€£¥])\s+", r"\1", c)) for c in out]


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.buf: list[str] = []           # 표 밖에서 쓰는 중인 줄
        self.tables: list[dict] = []       # 겹친 표. {"row": [...], "cell": [...] | None, "data": bool}
        self.skip, self.depth = "", 0
        self.ld: list[str] | None = None
        self.ld_blocks: list[str] = []
        self.in_title, self.title = False, []
        self.meta: list[tuple[str, str]] = []

    # --- 줄과 칸 ---
    def _line(self, text: str) -> None:
        for x in text.split("\n"):
            if x := re.sub(r"\s+", " ", x).strip():
                self.lines.append(x)

    def _flush(self) -> None:
        self._line("".join(self.buf).replace("\n", " "))
        self.buf = []

    def _end_cell(self) -> None:
        t = self.tables[-1] if self.tables else None
        if t and t["cell"] is not None:
            text, t["cell"] = "".join(t["cell"]), None
            if len(text) > _LONG_CELL:
                self._end_row()
                self._line(text)
            else:
                t["row"].append(text)

    def _end_row(self) -> None:
        t = self.tables[-1]
        cells, t["row"] = _join_cells(t["row"]), []
        if cells:
            t["data"] = t["data"] or len(cells) > 1
            self._line(" | ".join(cells))

    def _break(self) -> None:
        if self.tables and self.tables[-1]["cell"] is not None:
            self.tables[-1]["cell"].append("\n")
        else:
            self._flush()

    # --- HTMLParser ---
    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "meta" or a.get("itemprop"):
            name = a.get("property") or a.get("name") or a.get("itemprop") or a.get("http-equiv") or ""
            self.meta.append((name.lower(), a.get("content") or a.get("datetime") or ""))
        if tag == "script" and "ld+json" in a.get("type", "").lower():
            self.ld = []
        if self.skip:
            self.depth += tag == self.skip
            return
        if tag in _SKIP:
            self.skip, self.depth = tag, 1
            return
        if tag == "title" and not self.title:
            self.in_title = True
        if tag == "table":
            if self.tables:
                self._end_cell()
                self._end_row()
            else:
                self._flush()
            self.tables.append({"row": [], "cell": None, "data": False})
        elif self.tables and tag in ("td", "th"):
            self._end_cell()
            self.tables[-1]["cell"] = []
        elif self.tables and tag == "tr":
            self._end_cell()
            self._end_row()
        elif tag in _BLOCK:
            self._break()

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in ("br", "hr", "meta"):
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "script" and self.ld is not None:
            self.ld_blocks.append("".join(self.ld))
            self.ld = None
        if self.skip:
            if tag == self.skip:
                self.depth -= 1
                if not self.depth:
                    self.skip = ""
            return
        if tag == "title":
            self.in_title = False
        if self.tables and tag == "table":
            self._end_cell()
            self._end_row()
            if self.tables.pop()["data"]:
                self.lines.append(TABLE_END)
        elif self.tables and tag in ("td", "th"):
            self._end_cell()
        elif self.tables and tag == "tr":
            self._end_cell()
            self._end_row()
        elif tag in _BLOCK:
            self._break()

    def handle_data(self, data):
        if self.ld is not None:
            self.ld.append(data)
        if self.skip:
            return
        if self.in_title:
            self.title.append(data)
            return
        data = re.sub(r"\s+", " ", data)
        if self.tables:
            if self.tables[-1]["cell"] is not None:
                self.tables[-1]["cell"].append(data)
            elif data.strip():  # 칸 밖의 글(표 제목 등)
                self._line(data)
        else:
            self.buf.append(data)

    def finish(self) -> None:
        self.close()
        while self.tables:
            self._end_cell()
            self._end_row()
            self.tables.pop()
        self._flush()


def _ld_dates(blocks: list[str]) -> tuple[list, list]:
    """JSON-LD 의 맨 위 항목과 @graph 만 본다. 더 안쪽에는 관련 기사처럼 다른 문서의 날짜가 있다."""
    published, modified = [], []
    for raw in blocks:
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        items = data if isinstance(data, list) else [data]
        for x in [y for i in items if isinstance(i, dict)
                  for y in [i, *(i["@graph"] if isinstance(i.get("@graph"), list) else [])]]:
            if isinstance(x, dict):
                published.append(x.get("datePublished"))
                modified.append(x.get("dateModified"))
    return published, modified


_HIDDEN = re.compile(r"<!--|<(script|style)\b", re.I)
_CLOSE = {tag: re.compile(rf"</{tag}\b[^<>]*>?", re.I) for tag in ("script", "style")}


def _tidy(html: str) -> str:
    """스크립트와 스타일, 주석, 선언(<!DOCTYPE>, <![if …]>), 닫히지 않은 태그를 치운다. HTMLParser 는 이런 글에서 예외를 내거나,
    길이의 제곱만큼 오래 걸린다. 여기서는 길이에 비례하는 시간만 쓴다.

    앞에서부터 먼저 나온 것을 뺀다: 스크립트 안의 '<!--' 는 주석이 아니고, 주석 안의 '<script>' 는 스크립트가 아니다.
    날짜가 든 JSON-LD 는 남기되, 뒤의 정리가 건드리지 않게 '<' 를 이스케이프한다."""
    out, at = [], 0
    while m := _HIDDEN.search(html, at):
        out.append(html[at:m.start()])
        if not m[1]:
            end = html.find("-->", m.end())
            at = end + 3 if end >= 0 else len(html)
            continue
        opened = html.find(">", m.end())
        if opened < 0:
            at = len(html)
            break
        at, tag = opened + 1, html[m.start():opened + 1]
        if tag.endswith("/>"):
            continue
        close = _CLOSE[m[1].lower()].search(html, at)
        body, at = (html[at:close.start()], close.end()) if close else ("", len(html))
        if "ld+json" in tag.lower():
            out.append(tag + body.replace("<", "\\u003c") + "</script>")
    html = re.sub(r"<[!?][^<>]*>?", " ", "".join(out) + html[at:])
    return re.sub(r"<(?=[^<>]*(?:<|$))", "&lt;", html)


def parse_html(html: str) -> Document:
    r = _Reader()
    r.feed(_tidy(html))
    r.finish()
    published, modified = _ld_dates(r.ld_blocks)
    published += [v for k, v in r.meta if k in _PUBLISHED]
    modified += [v for k, v in r.meta if k in _MODIFIED]

    def days(xs):
        return list(dict.fromkeys(d for d in map(parse_day, xs) if d))

    unread = [str(x).strip() for x in published + modified if unreadable_day(x)]
    return Document(re.sub(r"\s+", " ", "".join(r.title)).strip(), "\n".join(r.lines), days(published), days(modified), unread)

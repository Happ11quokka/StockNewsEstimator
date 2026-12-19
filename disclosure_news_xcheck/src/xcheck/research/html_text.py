"""HTML → 읽을 글과 날짜. SEC 공시 원문과 웹 문서가 함께 쓴다.

표는 한 행을 한 줄로, 칸은 ' | ' 로 나누고, 표가 끝나면 TABLE_END 줄을 넣는다(표 위의 '(in millions)' 가 어디까지 걸리는지
numbers.py 가 안다). 빈칸만 있는 칸은 뺀다. 미국 공시의 표는 $, 숫자, %, 닫는 괄호를 서로 다른 칸에 적으므로 하나로 합친다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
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


def parse_day(text: object) -> date | None:
    """ISO, 20250407, 2025/04/07, RFC 822 날짜. 시간대는 바꾸지 않고 적힌 날짜를 그대로 쓴다."""
    s = str(text or "").strip()
    m = re.match(r"(\d{4})([-/.]?)(\d{2})\2(\d{2})(?!\d)", s)
    try:
        if m:
            return date(int(m.group(1)), int(m.group(3)), int(m.group(4)))
        return parsedate_to_datetime(s).date()
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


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


def _tidy(html: str) -> str:
    """주석, 선언(<!DOCTYPE>, <![if …]>), 닫히지 않은 태그를 치운다. HTMLParser 는 이런 글에서 예외를 내거나, 길이의 제곱만큼
    오래 걸린다. 여기서는 길이에 비례하는 시간만 쓴다."""
    out, at = [], 0
    while (start := html.find("<!--", at)) >= 0:
        out.append(html[at:start])
        end = html.find("-->", start + 4)
        if end < 0:
            at = len(html)
            break
        at = end + 3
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

    return Document(re.sub(r"\s+", " ", "".join(r.title)).strip(), "\n".join(r.lines), days(published), days(modified))

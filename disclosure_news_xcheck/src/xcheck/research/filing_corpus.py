"""내려받아 둔 공시 PDF 만 쓰는 도구 묶음(FinanceBench 연구용). 네트워크도 키도 쓰지 않는다.

    toolset = CorpusToolset(load_company(folder, "3M"))

기업 하나의 여러 해 공시를 목록 보기, 낱말 검색, 쪽 단위 읽기로 조사한다. 어느 문서에 답이 있는지는 알려 주지 않는다.
제출일은 원본 데이터에 없어 비워 두고, 기간과 서식을 제목에 적는다.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from anthropic import beta_tool

from . import calculator
from .tool_common import dump
from .types import RoleTools, ToolContext, ToolError

DOCUMENT = "공시 원문"
MAX_PAGES = 3       # 한 번에 읽는 쪽 수
PAGE_CHARS = 15000  # 한 쪽에서 돌려주는 글자 수
MAX_HITS = 10
SNIPPET = 240
TOOL_NAMES = ("list_filings", "search_filings", "read_filing")
GUIDE = """- 공시 목록(list_filings): 이 기업의 연차·분기보고서, 8-K, 실적 발표 목록입니다. 조사할 수 있는 자료는 이것이 전부입니다.
- 공시 검색(search_filings): 영어 낱말로 관련 있는 쪽을 찾습니다. 표의 줄 이름(예: total current assets)을 그대로 쓰면 잘 찾습니다. 결과는 쪽 번호와 짧은 발췌이고 근거로 쓸 수 없으니 read_filing 으로 읽습니다.
- 공시 읽기(read_filing): 문서의 쪽을 읽습니다. 표의 칸은 | 로 나뉩니다. 단위(millions 등)와 어느 해의 열인지 확인합니다.
- 질문은 여기 있는 공시가 다루는 기간에 대한 것입니다. 그 뒤부터 기준일까지의 일은 알 수 없는 것이 당연하므로 결론에 단서로 붙이지 않습니다."""
_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")


def clean_page(text: str) -> str:
    """pdftotext -layout 의 한 쪽을 읽기 쉬운 글로: 넓은 빈칸은 표의 칸 나눔(|)으로, 빈 줄은 하나로."""
    out = []
    for line in text.splitlines():
        line = re.sub(r"([$€£])\s+(?=[\d(—–-])", r"\1", line.strip())
        line = re.sub(r"([$€£])\((?=\d)", r"(\1", line)  # $(4,869) → ($4,869). 괄호가 칸의 맨 앞에 있어야 음수로 읽는다
        line = re.sub(r"(?<=\d)\s+(?=\))", "", line)
        line = re.sub(r"(?<=\d)(?<!\b(?:19|20)\d\d)\s+(?=%(?:\s{2}|\)|$))", "", line)  # 연도 뒤의 % 와 '% Change' 는 다음 칸의 제목이다
        line = re.sub(r"\((\d[\d,.]*)\)\s?%", r"(\1%)", line)  # (14.1)% → (14.1%)
        line = re.sub(r"[ \t\u00a0]{3,}", " | ", line)
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower().replace(",", ""))


@dataclass(frozen=True)
class Filing:
    name: str      # 원본의 문서 이름(예: 3M_2018_10K)
    company: str
    form: str
    period: str
    url: str
    pages: tuple[str, ...]


def load_company(folder: Path, company: str) -> list[Filing]:
    rows = json.loads((folder / company_file(company)).read_text(encoding="utf-8"))
    return [Filing(**{**r, "pages": tuple(r["pages"])}) for r in rows]


def company_file(company: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", company).strip("_") + ".json"


def rank(query: str, pages: list[tuple[Filing, int]]) -> list[tuple[Filing, int]]:
    """BM25 로 쪽을 줄 세운다. 검색어의 낱말이 하나도 없는 쪽은 뺀다."""
    want = list(dict.fromkeys(words(query)))
    counts = [Counter(words(f.pages[n - 1])) for f, n in pages]
    sizes = [sum(c.values()) for c in counts]
    average = (sum(sizes) / len(sizes) if sizes else 0) or 1
    idf = {w: math.log(1 + (len(pages) - (df := sum(w in c for c in counts)) + 0.5) / (df + 0.5)) for w in want}
    scored = []
    for (f, n), c, size in zip(pages, counts, sizes):
        s = sum(idf[w] * c[w] * 2.2 / (c[w] + 1.2 * (0.25 + 0.75 * size / average)) for w in want if c[w])
        if s:
            scored.append((-s, f.name, n, f))
    return [(f, n) for _, _, n, f in sorted(scored, key=lambda x: x[:3])]


def snippet(text: str, query: str) -> str:
    """검색어의 낱말이 가장 많이 든 줄 둘레."""
    want, lines = set(words(query)), text.splitlines()
    best = max(range(len(lines)), key=lambda i: len(want & set(words(lines[i]))), default=0)
    return "\n".join(lines[max(0, best - 1):best + 2])[:SNIPPET] if lines else ""


@dataclass(frozen=True)
class CorpusToolset:
    filings: list[Filing] = field(default_factory=list)
    guide: str = "\n".join((GUIDE, calculator.GUIDE))
    scope_note: str = ("- 공시 원문은 읽은 쪽만 확인한 것입니다. 뉴스나 주가 같은 바깥 자료는 조회하지 않았습니다.\n"
                       "- 질문은 이 공시들이 다루는 기간에 대한 것입니다. 그 뒤의 일을 모른다는 말은 결론에 넣지 않습니다.")

    @property
    def roles(self) -> dict[str, RoleTools]:
        """자료가 공시뿐이라 세 담당이 같은 도구를 쓴다. 맡은 영역만 다르다."""
        role = RoleTools((*TOOL_NAMES, "calculate"), self.guide)
        return {"news_regulation": role, "filings_finance": role, "business_impact": role}

    def build(self, ctx: ToolContext) -> list:
        by_name = {f.name: f for f in self.filings}

        def filing(name: str) -> Filing:
            if (f := by_name.get(name.strip())) is None:
                raise ToolError(f"없는 문서입니다: {name[:80]}. list_filings 의 document 를 그대로 씁니다.")
            return f

        @beta_tool
        def list_filings() -> str:
            """조사할 수 있는 이 기업의 공시를 모두 돌려줍니다(문서 이름, 서식, 기간, 쪽 수)."""
            return dump({"filings": [{"document": f.name, "form": f.form, "period": f.period, "pages": len(f.pages)}
                                     for f in sorted(self.filings, key=lambda f: (f.period, f.name), reverse=True)]})

        @beta_tool
        def search_filings(query: str, document: str = "", limit: int = 6) -> str:
            """공시에서 낱말이 많이 나오는 쪽을 찾습니다. 발췌만 나오므로 read_filing 으로 읽어야 합니다.

            Args:
                query: 영어 검색어(예: total current assets balance sheet).
                document: 문서 하나로 좁힙니다(list_filings 의 document). 비우면 이 기업의 모든 공시.
                limit: 최대 건수(기본 6, 최대 10).
            """
            if not words(query):
                raise ToolError("검색어는 영어 낱말이나 숫자로 씁니다.")
            where = [filing(document)] if document.strip() else self.filings
            hits = rank(query, [(f, n) for f in where for n in range(1, len(f.pages) + 1)])
            return dump({"total": len(hits), "hits": [
                {"document": f.name, "page": n, "snippet": snippet(f.pages[n - 1], query)}
                for f, n in hits[:max(1, min(limit, MAX_HITS))]]})

        @beta_tool
        def read_filing(document: str, page: int, pages: int = 1) -> str:
            """공시의 쪽을 읽습니다. 표가 다음 쪽으로 이어지면 pages 를 늘립니다.

            Args:
                document: list_filings 나 search_filings 의 document.
                page: 읽기 시작할 쪽(1부터).
                pages: 이어서 읽을 쪽 수(기본 1, 최대 3).
            """
            f = filing(document)
            if not 1 <= page <= len(f.pages):
                raise ToolError(f"page 는 1~{len(f.pages)} 입니다.")
            out = []
            for n in range(page, min(page + max(1, min(pages, MAX_PAGES)), len(f.pages) + 1)):
                text = f.pages[n - 1]
                if not text:
                    out.append({"page": n, "text": "", "note": "글을 읽을 수 없는 쪽입니다"})
                    continue
                ev = ctx.evidence.add(kind=DOCUMENT, title=f"{f.company} {f.form} {f.period} · {f.name} ({n}/{len(f.pages)}쪽)", date="",
                                      url=f.url, content=text[:PAGE_CHARS], source_id=f.name)
                out.append({"evidence_id": ev.id, "page": n, "text": ev.content, **({"truncated": True} if len(text) > PAGE_CHARS else {})})
            return dump({"document": f.name, "form": f.form, "period": f.period, "total_pages": len(f.pages), "pages": out})

        return [list_filings, search_filings, read_filing, *calculator.build(ctx)]

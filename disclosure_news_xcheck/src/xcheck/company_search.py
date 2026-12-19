"""기업 찾기: 기업명·종목코드·약칭·영문명 → 상장사 하나 / 후보 목록 / 찾을 수 없음(비슷한 이름). LLM 없음, 결정론.

데이터
- 상장사 목록(xcheck.dart_api.corp_codes, OpenDART 기업 고유번호 목록 중 종목코드 있는 것): 사명, 영문명, 종목코드
- 별칭: 엔진·기사 검색이 쓰는 기업 표기 변형 표(xcheck.dataset.live.NAME_VARIANTS, 종목코드 기준)와
  공시 DB 기업 표의 상장명(listed_name). 별칭은 상장사 목록에 있는 기업에만 붙는다.

순서
1. 숫자만이면 종목코드(앞 0 생략 허용)로 정확히 찾는다. 글자가 섞인 여섯 자리(0126Z0)도 같은 종목코드가 있으면 그 기업이다.
2. 정규화한 이름(공백·(주)·주식회사·문장부호 제거, 영문은 소문자 + CO.,LTD 같은 꼬리 제거)이 정확히 같은 것.
3. 없으면 그 이름으로 시작하는 것, 그래도 없으면 그 이름을 포함하는 것(두 글자 이상).
한 곳과 맞으면 그 회사, 여럿이면 후보, 없으면 비슷한 이름(difflib) 몇 개.
"""
from __future__ import annotations

import difflib
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from xcheck.dart_api.corp_codes import CorpEntry, load_or_fetch
from xcheck.paths import Paths

MAX_CANDIDATES = 20
MAX_SIMILAR = 5
# 영문 사명 꼬리: 'CO.,LTD', 'CO,.LTD', 'Corp.', 'Inc.' … (앞에 공백·쉼표가 있을 때만: POSCO 는 그대로)
_ENG_TAIL = re.compile(r"[\s,]+(co[\s.,]*ltd|corporation|corp|inc|ltd|limited|plc|co)[\s.,]*$", re.I)


def normalize(name: str) -> str:
    s = re.sub(r"\(주\)|㈜|주식회사", "", name or "")
    s = _ENG_TAIL.sub("", s)
    return re.sub(r"[\s.,·\-_&'()\[\]]", "", s).casefold()


@dataclass
class Found:
    company: CorpEntry
    kind: str = "found"


@dataclass
class Candidates:
    query: str
    candidates: list[CorpEntry]
    kind: str = "candidates"

    def to_json(self) -> dict:
        return {"kind": self.kind, "query": self.query, "candidates": [c.to_json() for c in self.candidates]}


@dataclass
class NotFound:
    query: str
    similar: list[CorpEntry]
    kind: str = "not_found"

    def to_json(self) -> dict:
        return {"kind": self.kind, "query": self.query, "similar": [c.to_json() for c in self.similar]}


def default_aliases(dart_db: Path | None = None) -> tuple[dict[str, tuple[str, ...]], dict[str, tuple[str, ...]]]:
    """(종목코드 → 별칭, corp_code → 별칭). 표기 변형 표와 공시 DB 상장명."""
    from xcheck.dataset.live import NAME_VARIANTS

    by_stock = {code: tuple(v.get("query", ())) + tuple(v.get("mention", ())) for code, v in NAME_VARIANTS.items()}
    by_corp: dict[str, tuple[str, ...]] = {}
    if dart_db is not None and Path(dart_db).exists():
        with closing(sqlite3.connect(f"file:{Path(dart_db).resolve()}?mode=ro", uri=True)) as con:
            for corp, listed in con.execute("select corp_code, listed_name from companies"):
                if listed:
                    by_corp[corp] = (listed,)
    return by_stock, by_corp


def load_finder(paths: Paths, dart=None) -> CompanyFinder:
    """상장사 목록과 별칭으로 만든 기업 찾기. 목록이 없거나 깨졌으면 dart 로 받아 저장한다(안 되면 CorpListError)."""
    entries = load_or_fetch(paths.corp_list, dart)
    return CompanyFinder(entries, *default_aliases(paths.dart_db))


@dataclass
class CompanyFinder:
    entries: list[CorpEntry]
    aliases_by_stock: dict[str, tuple[str, ...]] = field(default_factory=dict)
    aliases_by_corp: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._names: list[tuple[str, CorpEntry]] = []  # (정규화 이름, 기업)
        for e in self.entries:
            raw = [e.corp_name, e.eng_name, *self.aliases_by_stock.get(e.stock_code, ()),
                   *self.aliases_by_corp.get(e.corp_code, ())]
            for n in dict.fromkeys(normalize(r) for r in raw if r):
                if n:
                    self._names.append((n, e))
        self._by_stock = {e.stock_code: e for e in self.entries}

    def find(self, query: str) -> Found | Candidates | NotFound:
        q = (query or "").strip()
        if re.fullmatch(r"\d{1,6}", q):
            hit = self._by_stock.get(q.zfill(6))
            return Found(hit) if hit else NotFound(q, [])
        if re.fullmatch(r"[0-9A-Za-z]{6}", q) and (hit := self._by_stock.get(q.upper())):
            return Found(hit)
        key = normalize(q)
        if not key:
            return NotFound(q, [])
        for match in (lambda n: n == key, lambda n: n.startswith(key),
                      lambda n: len(key) >= 2 and key in n):
            hits = self._unique(e for n, e in self._names if match(n))
            if len(hits) == 1:
                return Found(hits[0])
            if hits:
                hits.sort(key=lambda e: (len(e.corp_name), e.corp_name))
                return Candidates(q, hits[:MAX_CANDIDATES])
        close = difflib.get_close_matches(key, [n for n, _ in self._names], n=MAX_SIMILAR * 2, cutoff=0.5)
        by_name: dict[str, CorpEntry] = {}
        for n, e in self._names:
            by_name.setdefault(n, e)
        return NotFound(q, self._unique(by_name[n] for n in close)[:MAX_SIMILAR])

    @staticmethod
    def _unique(it) -> list[CorpEntry]:
        return list({e.corp_code: e for e in it}.values())

"""실행 하나가 쓸 도구 묶음. 앞 실행의 흔적이 다음 실행을 싸게 하거나 답을 알려 주지 않도록 실행마다 새로 만든다.

- LLM 응답 캐시, 받은 공시, 웹·SEC 응답 캐시, 차단 기록은 실행마다 빈 것에서 시작한다.
- 대조 엔진에는 고정해 둔 공시 DB 의 사본만 준다. 사이트에 저장된 판정과 분석은 보이지 않는다.
- 키가 틀렸거나 한도가 끝난 것처럼 실행을 계속하면 안 되는 자료 오류는 fatal 에 남는다. 도구는 모델에게 오류를 돌려주고 조사를
  계속하므로, 여기서 보지 않으면 자료 없이 쓴 답이 그 방식의 오답으로 남는다.
"""
from __future__ import annotations

import os
import re
import shutil
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, Iterable, Protocol

from xcheck.dart_api.corp_codes import load_or_fetch
from xcheck.llm import LLM
from xcheck.news_api import NaverHubError, NaverHubNewsClient
from xcheck.paths import Paths
from xcheck.research import Budget, Company, Deps, EngineToolset, EvidenceStore, KoreaToolset, ToolContext, USToolset, us
from xcheck.research.filing_corpus import CorpusToolset, load_company
from xcheck.research.blocklist import BlockLog, Blocklist
from xcheck.research.sec_client import CONTACT_ENV, SecClient
from xcheck.research.web_client import MAX_BYTES, MAX_SECONDS, TavilyClient

from .sets import Item

NAVER_WAITS = (1.0, 3.0, 8.0)  # 429 뒤에 물러나는 초. 사이트의 호출은 그대로 두고 연구에서만 감싼다
NAVER_QUOTA = "400"  # 게이트웨이의 errorCode: 400 Quota Exceeded(한도를 다 씀), 410 Throttle Limited, 420 Rate Limited
US_LIMITS = {"page_max_bytes": MAX_BYTES, "page_max_seconds": MAX_SECONDS}


@dataclass
class Session:
    deps: Deps
    company: Company
    credits: Callable[[], float] = lambda: 0  # Tavily 크레딧. LLM 비용에 넣지 않고 따로 보고한다
    blocked: Callable[[], int] = lambda: 0
    fatal: list[str] = field(default_factory=list)


class Kit(Protocol):
    def missing(self) -> list[str]:
        """지금 실행할 수 없는 이유."""

    def open(self, item: Item, llm: LLM, folder: Path) -> Session:
        """folder 는 이 시도만 쓰는 빈 폴더. 끝나면 folder/work 는 지워진다."""


class Watched:
    """client 를 그대로 쓰되, 계속하면 안 되는 오류가 나면 사유를 fatal 에 적고 다시 던진다."""

    def __init__(self, client, fatal: list[str], reason: Callable[[Exception], str | None]):
        self._client, self._fatal, self._reason = client, fatal, reason

    def __getattr__(self, name):
        value = getattr(self._client, name)
        if not callable(value):
            return value

        def call(*args, **kw):
            try:
                return value(*args, **kw)
            except Exception as e:
                if why := self._reason(e):
                    self._fatal.append(why)
                raise
        return call


def _dart_reason(e: Exception) -> str | None:
    code = getattr(e, "status", None)  # 010~012·901 키 문제, 020·021 한도, 800 점검, 900 서버 오류
    return f"OpenDART {code}" if code in ("010", "011", "012", "020", "800", "901") else None


def _naver_reason(e: Exception) -> str | None:
    code = getattr(e, "status", None)
    return f"NAVER {code}" if code in (401, 403, 429) else None


def _sec_reason(e: Exception) -> str | None:
    code = getattr(e, "status", None)  # 403 은 연락처나 접속 차단, 429 는 SecClient 가 물러나 다시 불러도 남은 것
    return f"SEC {code}" if code in (403, 429) else None


class _PatientNews:
    """NAVER 검색. 잠깐 몰려서 난 429 는 물러났다 다시 부른다. 한도를 다 쓴 429 는 다시 불러도 같으므로 바로 던진다."""

    def __init__(self, client, sleep: Callable[[float], None]):
        self._client, self._sleep = client, sleep

    def search(self, query: str, **kw):
        for wait in NAVER_WAITS:
            try:
                return self._client.search(query, **kw)
            except NaverHubError as e:
                if e.status != 429 or str(e.code) == NAVER_QUOTA:
                    raise
            self._sleep(wait)
        return self._client.search(query, **kw)


def watched_news(client, fatal: list[str], sleep: Callable[[float], None] = time.sleep) -> Watched:
    """물러나도 남은 429 와 키 문제만 fatal 에 적는 NAVER 클라이언트."""
    return Watched(_PatientNews(client, sleep), fatal, _naver_reason)


def _tavily_reason(e: Exception) -> str | None:
    m = re.search(r"HTTP (401|403|432|433)\b", str(e))
    return f"Tavily {m[1]}" if m else None


class USKit:
    def __init__(self, questions: tuple[str, ...]):
        self._questions = questions  # 문항 글이 든 페이지를 막는다. 정답은 넘기지 않는다

    def missing(self) -> list[str]:
        return us.missing_settings()

    def open(self, item: Item, llm: LLM, folder: Path) -> Session:
        fatal: list[str] = []
        search = TavilyClient(os.environ["TAVILY_API_KEY"])
        log = BlockLog(folder / "blocked.jsonl")
        toolset = USToolset(Watched(SecClient(os.environ[CONTACT_ENV]), fatal, _sec_reason), Watched(search, fatal, _tavily_reason),
                            blocklist=Blocklist(self._questions), log=log)
        return Session(Deps(llm, toolset), item.company, lambda: search.credits, lambda: len(log.rows), fatal)


class KoreaKit:
    KEYS = ("ANTHROPIC_API_KEY", "DART_API_KEY", "NAVER_HUB_CLIENT_ID", "NAVER_HUB_CLIENT_SECRET")

    def __init__(self, db_path: Path, corp_list: Path):
        self._db, self._corp_list = db_path, corp_list

    def missing(self) -> list[str]:
        out = [f"{k} 가 없습니다" for k in self.KEYS if not os.environ.get(k, "").strip()]
        return out if self._db.exists() else [*out, "고정한 공시 DB 가 없습니다(freeze 를 먼저)"]

    def open(self, item: Item, llm: LLM, folder: Path) -> Session:
        from xcheck.dart_api.command import make_client

        fatal: list[str] = []
        dart = Watched(make_client(), fatal, _dart_reason)
        work = folder / "work"
        db = Paths(work).dart_db
        db.parent.mkdir(parents=True)
        shutil.copyfile(self._db, db)
        base = KoreaToolset(dart, watched_news(NaverHubNewsClient.from_env(), fatal))
        return Session(Deps(llm, EngineToolset(base, llm, dart, work)), self._company(item, dart), fatal=fatal)

    def _company(self, item: Item, dart) -> Company:
        code = next((e.corp_code for e in load_or_fetch(self._corp_list, dart) if e.stock_code == item.company.stock_code), None)
        if code is None:
            raise LookupError(f"상장사 목록에 없는 종목코드: {item.company.stock_code}")
        return Company(item.company.name, item.company.stock_code, code)


class CorpusKit:
    """FinanceBench: 내려받아 둔 그 기업의 공시만. 바깥 서비스를 쓰지 않는다."""

    def __init__(self, corpus: Path):
        self._corpus = corpus

    def missing(self) -> list[str]:
        return [] if os.environ.get("ANTHROPIC_API_KEY", "").strip() else ["ANTHROPIC_API_KEY 가 없습니다"]

    def open(self, item: Item, llm: LLM, folder: Path) -> Session:
        return Session(Deps(llm, CorpusToolset(load_company(self._corpus, item.company.name))), item.company)


def describe_toolsets(names: Iterable[str] = ("us", "kr")) -> dict[str, dict]:
    """세트마다의 도구 설명·입력 형식, 안내 글, 역할 나누기. 네트워크를 쓰지 않는다(설정 해시용)."""
    toolsets = {"us": (USToolset(None, None), us.LAST_DAY),
                "kr": (EngineToolset(KoreaToolset(None, None), None, None, Path("-")), date(2026, 11, 30)),
                "fb": (CorpusToolset(), date(2024, 12, 31))}
    out = {}
    for name in names:
        toolset, day = toolsets[name]
        tools = toolset.build(ToolContext(Company("-"), day, EvidenceStore(), Budget(), lambda _: None))
        out[name] = {"tools": [t.to_dict() for t in tools], "guide": toolset.guide, "scope_note": toolset.scope_note,
                     "roles": {k: [list(r.tools), r.guide] for k, r in toolset.roles.items()}}
    return out

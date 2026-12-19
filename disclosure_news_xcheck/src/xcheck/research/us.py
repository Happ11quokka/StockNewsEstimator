"""미국 기업 자료 도구 묶음: 웹 검색(Tavily), 웹 문서, SEC 공식 공시와 수치, 계산. 연구에서만 쓰고 사이트에는 넣지 않는다.

    toolset = USToolset(SecClient(contact), TavilyClient(key), log=BlockLog(path))

기준일은 2025-04-07 을 넘을 수 없다(원본 벤치마크의 기준일). 근거 기록과 계산은 한국판과 같은 것을 쓴다.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from datetime import date

from xcheck import config

from . import calculator, sec_facts, sec_tools, web_tools
from .blocklist import BlockLog, Blocklist
from .core import Deps
from .sec_client import CONTACT_ENV, NO_CONTACT, SecClient, SecError, check_contact
from .types import Company, RoleTools, ToolContext
from .web_client import PageFetcher, TavilyClient

LAST_DAY = date(2025, 4, 7)


@dataclass(frozen=True)
class USToolset:
    sec: SecClient
    search: TavilyClient
    pages: PageFetcher = field(default_factory=PageFetcher)
    blocklist: Blocklist = field(default_factory=Blocklist)
    log: BlockLog = field(default_factory=BlockLog)
    guide: str = "\n".join((web_tools.GUIDE, sec_tools.GUIDE, sec_facts.GUIDE, calculator.GUIDE))
    scope_note: str = (f"- 웹 문서와 SEC 공시 원문은 본문을 읽은 것입니다(길면 나눠 읽은 부분만). kind 가 \"{web_tools.SEARCH}\" 인 자료는 "
                       f"제목과 발췌뿐이고 \"{sec_tools.LISTING}\" 은 목록의 정보뿐이므로 그 범위를 넘지 않습니다.")

    @property
    def roles(self) -> dict[str, RoleTools]:
        """SEC 공시는 셋 모두 찾고 읽는다. 웹은 뉴스·규제와 사업 영향, 재무 수치는 공시·재무만 쓴다."""
        web = RoleTools((*web_tools.TOOL_NAMES, *sec_tools.TOOL_NAMES, "calculate"),
                        "\n".join((web_tools.GUIDE, sec_tools.GUIDE, calculator.GUIDE)))
        finance = RoleTools((*sec_tools.TOOL_NAMES, *sec_facts.TOOL_NAMES, "calculate"),
                            "\n".join((sec_tools.GUIDE, sec_facts.GUIDE, calculator.GUIDE)))
        return {"news_regulation": web, "filings_finance": finance, "business_impact": web}

    def build(self, ctx: ToolContext) -> list:
        if ctx.as_of > LAST_DAY:
            raise ValueError(f"미국 자료의 기준일은 {LAST_DAY.isoformat()} 를 넘을 수 없습니다")
        return [*web_tools.build(self.search, self.pages, self.blocklist, self.log, ctx), *sec_tools.build(self.sec, ctx),
                *sec_facts.build(self.sec, ctx), *calculator.build(ctx)]


def missing_settings() -> list[str]:
    """실행할 수 없는 이유. 비어 있으면 실행할 수 있다."""
    out = [f"{k} 가 없습니다({what})" for k, what in (("ANTHROPIC_API_KEY", "LLM"), ("TAVILY_API_KEY", "웹 검색"))
           if not os.environ.get(k, "").strip()]
    if not os.environ.get(CONTACT_ENV, "").strip():
        return out + [NO_CONTACT]
    try:
        check_contact(os.environ[CONTACT_ENV])
    except ValueError as e:
        out.append(str(e))
    return out


def make_deps() -> Deps:
    from xcheck.llm import LLM

    if missing := missing_settings():
        raise SystemExit("\n".join(missing) + "\n(.env 확인)")
    toolset = USToolset(SecClient(os.environ[CONTACT_ENV]), TavilyClient(os.environ["TAVILY_API_KEY"]),
                        log=BlockLog(config.DATA_DIR / "research" / "blocked.jsonl"))
    return Deps(llm=LLM.from_env(), toolset=toolset)


def find_company(query: str, sec: SecClient) -> Company | None:
    """티커, CIK, 이름으로 기업 하나. 못 정하면 후보를 표준오류에 쓰고 None. stock_code 에 티커(없으면 CIK)를 넣는다."""
    try:
        if query.strip().isdigit():
            cik = int(query)
            rows = sec.filings(cik, "9999")
            return Company(rows[0].company if rows else f"CIK {cik}", str(cik))
        found = sec_tools.find_companies(sec, query)
    except SecError as e:
        print(e, file=sys.stderr)
        return None
    if len({c["cik"] for c in found}) == 1:  # 주식 종류마다 티커가 따로 있는 기업은 첫 번째
        return Company(found[0]["name"], found[0]["ticker"])
    print(f"기업을 하나로 정하지 못했습니다: {query}", file=sys.stderr)
    for c in found[:10]:
        print(f"  {c['ticker']} {c['name']} (CIK {c['cik']})", file=sys.stderr)
    return None

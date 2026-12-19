"""기업 하나의 공시 카드 → 관련 NAVER 기사(공시일 0~+3일, 카드당 MAX_ARTICLES_PER_CARD 건). LLM 없음.

예전 자동 갱신(xcheck.web.refresh, 티켓 07 에서 DART 전용으로 줄었고 기사 도우미는 08 에서 지움)의 검색 규칙을
한 기업으로 좁혀 옮겨 왔다. 규칙 조각은 xcheck.dataset.live·events, xcheck.news_api 에서 가져온다.

검색어
- 기업 단위: 기업 이름 변형(query_names) × 일반 키워드(공급계약, 수주) × 최신순 DATE_PAGES 쪽
- 공시 단위: 이름 변형 × (상대방, 금액 'N억', 계약명 앞 두 낱말) 정확도순 1쪽
고르기(02·live 규칙과 같음)
- 기사에 그 기업 이름이 나오고(mentions), 제목·요약에 계약 키워드(계약·수주·공급)가 있고
- 카드의 어떤 공시일 기준 0~+3일(KST) 안이며 분석 기준일 이전이고
- 그날까지 나온 카드 공시의 금액이나 상대방을 언급한다(mentions_contract: 다른 계약·주가 기사 거르기)
- 한 기사는 가장 가까운 앞 공시의 카드 하나에만, 카드마다 제목이 다른 이른 기사부터 5건
기사 본문은 제목 + NAVER description 만 쓴다(xcheck.dataset.live 의 데이터 이용 범위).

검색 결과 캐시(ArticleSearchCache, 데이터 폴더 live/article_search_cache.sqlite): 같은 기업·같은 카드 공시 묶음·같은
기준일의 고른 기사를 SEARCH_TTL(6시간) 동안 다시 쓴다. 그 안의 재질문은 NAVER 를 부르지 않는다.
기사가 하나도 없었거나 검색 중 재시도(429)·오류(400)가 있었던 결과는 두지 않는다(다음 질문 때 다시 찾는다).
쓸 때마다 TTL 이 지난 줄은 지운다.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from xcheck.dataset.events import KEYWORDS, NEWS_WINDOW_DAYS, Disclosure, Event
from xcheck.dataset.live import (DISPLAY, GENERIC_KEYWORDS, SearchRequest, _contract_keyword, mention_names,
                                 mentions, mentions_contract, query_names)
from xcheck.news_api import NaverHubError, _amount_keywords, _counterparty_keyword, parse_naver_items
from xcheck.verify.disclosures import Filing
from xcheck.verify.saved import article_id

MAX_ARTICLES_PER_CARD = 5
DATE_PAGES = 2        # 기업 단위 최신순 질의 쪽수(100건 × 2)
NAVER_DELAY = 0.12    # NAVER 호출 사이 쉬는 초(호출 한도 보호)
RETRIES = 4           # 429 재시도
SEARCH_TTL = timedelta(hours=6)  # 기사 검색 결과를 다시 쓰는 시간
_TITLE_KEY = re.compile(r"[^0-9a-z가-힣]")


@dataclass(frozen=True)
class FoundArticle:
    url: str
    title: str
    description: str
    published_at: str  # KST ISO
    link: str
    query: str

    @property
    def as_of(self) -> str:
        """판정 기준일: 기사 날짜(KST). 그날까지 접수된 공시만 근거가 된다."""
        return self.published_at[:10]

    @property
    def article_id(self) -> str:
        return article_id(self.url)

    def to_json(self) -> dict:
        return {"url": self.url, "title": self.title, "description": self.description,
                "published_at": self.published_at, "link": self.link, "as_of": self.as_of}


def company_event(corp_code: str, stock_code: str, corp_name: str, filings: list[Filing]) -> Event:
    """검색 규칙(query_names, mention_names)이 읽는 Event 모양으로."""
    return Event(f"AN{corp_code}", corp_code, stock_code, corp_name, "",
                 [_disclosure(f) for f in filings])


def _disclosure(f: Filing) -> Disclosure:
    return Disclosure(f.rcept_no, f.rcept_dt.strftime("%Y%m%d"), f.status, "", f.contract_name, f.counterparty,
                      f.amount_krw)


def search_requests(ev: Event) -> list[SearchRequest]:
    reqs: dict[str, SearchRequest] = {}
    names = query_names(ev)
    for name in names:
        for kw in GENERIC_KEYWORDS:
            for page in range(DATE_PAGES):
                r = SearchRequest(f"{name} {kw}", ev.stock_code, start=1 + page * DISPLAY, sort="date")
                reqs.setdefault(r.key, r)
    for d in ev.disclosures:
        for kw in (_counterparty_keyword(d.counterparty), *_amount_keywords(d.amount_krw),
                   _contract_keyword(d.contract_name)):
            if kw:
                for name in names:
                    r = SearchRequest(f"{name} {kw}", ev.stock_code)
                    reqs.setdefault(r.key, r)
    return list(reqs.values())


def _send(client, req: SearchRequest, stats: dict | None = None) -> dict:
    """stats 가 있으면 재시도(retries)·빈 결과로 본 오류(errors) 수를 센다."""
    stats = stats if stats is not None else {}
    for attempt in range(RETRIES + 1):
        try:
            return client.search_raw(req.query, display=req.display, start=req.start, sort=req.sort)
        except NaverHubError as e:
            if e.status == 429 and attempt < RETRIES:
                stats["retries"] = stats.get("retries", 0) + 1
                time.sleep(NAVER_DELAY * 10 * (2 ** attempt))
                continue
            if e.status == 400:  # 질의 오류: 빈 결과로 본다
                stats["errors"] = stats.get("errors", 0) + 1
                return {"items": []}
            raise
    raise AssertionError("unreachable")


def find_card_articles(client, ev: Event, cards: list[list[Filing]], as_of: date) -> tuple[list[list[FoundArticle]], dict]:
    """cards: 카드마다 그 카드의 공시(접수 순). 카드 순서대로 고른 기사 목록과 검색 통계
    {requests, candidates, found, retries, errors}."""
    reqs = search_requests(ev)
    names = mention_names(ev)
    seen: dict[str, FoundArticle] = {}
    trouble = {"retries": 0, "errors": 0}
    for i, req in enumerate(reqs):
        if i and NAVER_DELAY:
            time.sleep(NAVER_DELAY)
        for it in parse_naver_items(_send(client, req, trouble)):
            if it.url in seen or not mentions(f"{it.title} {it.description}", names):
                continue
            seen[it.url] = FoundArticle(it.url, it.title, it.description, it.published_at.isoformat(),
                                        it.link or it.url, req.query)

    best: dict[str, tuple[date, int]] = {}  # url → (가까운 앞 공시일, 카드 번호)
    for a in seen.values():
        day = date.fromisoformat(a.as_of)
        if day > as_of or not any(k in f"{a.title} {a.description}" for k in KEYWORDS):
            continue
        for ci, fs in enumerate(cards):
            anchors = [f.rcept_dt for f in fs if f.rcept_dt <= day <= f.rcept_dt + timedelta(days=NEWS_WINDOW_DAYS)]
            if not anchors:
                continue
            shown = [_disclosure(f) for f in fs if f.rcept_dt <= day]
            if not mentions_contract(f"{a.title} {a.description}", shown):
                continue
            old = best.get(a.url)
            if old is None or max(anchors) > old[0]:
                best[a.url] = (max(anchors), ci)

    picked: list[list[FoundArticle]] = [[] for _ in cards]
    titles: list[set] = [set() for _ in cards]
    for a in sorted(seen.values(), key=lambda a: (a.published_at, a.url)):
        if a.url not in best:
            continue
        ci = best[a.url][1]
        key = _TITLE_KEY.sub("", a.title.lower())
        if key in titles[ci] or len(picked[ci]) >= MAX_ARTICLES_PER_CARD:
            continue
        titles[ci].add(key)
        picked[ci].append(a)
    return picked, {"requests": len(reqs), "candidates": len(seen), "found": sum(map(len, picked)), **trouble}


class ArticleSearchCache:
    """고른 기사(카드별 FoundArticle 목록)를 (종목코드, 기준일, 카드별 공시 접수번호) 키로 SEARCH_TTL 동안 둔다."""

    def __init__(self, path: Path, ttl: timedelta = SEARCH_TTL):
        self.path, self.ttl = Path(path), ttl
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._con()) as con:
            cols = [r[1] for r in con.execute("pragma table_info(searches)")]
            if cols and cols != ["key", "searched_at", "picked"]:  # 예전 모양(stock_code 열): 캐시라 버리고 새로
                con.execute("drop table searches")
            con.execute("create table if not exists searches(key TEXT PRIMARY KEY, searched_at REAL NOT NULL,"
                        " picked TEXT NOT NULL)")
            con.commit()

    def _con(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=30)

    @staticmethod
    def key(stock_code: str, as_of: date, cards: list[list[Filing]]) -> str:
        cards_key = ";".join(",".join(f.rcept_no for f in fs) for fs in cards)
        return hashlib.sha256(f"{stock_code}|{as_of.isoformat()}|{cards_key}".encode()).hexdigest()

    def get(self, key: str, now: datetime) -> list[list[FoundArticle]] | None:
        with closing(self._con()) as con:
            row = con.execute("select searched_at, picked from searches where key=?", (key,)).fetchone()
        if row is None or now.timestamp() - row[0] >= self.ttl.total_seconds():
            return None
        return [[FoundArticle(**a) for a in arts] for arts in json.loads(row[1])]

    def put(self, key: str, picked: list[list[FoundArticle]], now: datetime, stats: dict | None = None) -> bool:
        """기사가 있고 검색이 깨끗했으면(stats 의 retries·errors 가 0) 둔다. 둘 때 TTL 이 지난 줄을 지운다.
        두었으면 True."""
        stats = stats or {}
        if not any(picked) or stats.get("retries") or stats.get("errors"):
            return False
        with closing(self._con()) as con:
            con.execute("delete from searches where searched_at <= ?", (now.timestamp() - self.ttl.total_seconds(),))
            con.execute("insert or replace into searches values (?,?,?)",
                        (key, now.timestamp(),
                         json.dumps([[asdict(a) for a in arts] for arts in picked], ensure_ascii=False)))
            con.commit()
        return True

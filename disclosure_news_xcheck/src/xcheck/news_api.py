"""실시간 뉴스 검색 클라이언트(NAVER API HUB, Google 뉴스 RSS)와 공시 → 관련 기사 후보 찾기.

데이터 이용: 스펙 Q18(2026-11-13, Q17 대체) — 사용자가 허락을 받아 NAVER API HUB 검색 결과를
저장하고 엔진·judge 입력과 평가셋에 쓸 수 있다. 저장·캐시는 실시간 검증 사건 구성(xcheck.dataset.live)이 하고,
이 모듈은 검색과 응답 해석만 한다. 쓰는 텍스트는 제목 + description 까지이고, 매체 페이지나 네이버 뉴스 본문은
긁지 않는다(허락 범위 밖). 약관 조사 기록: .scratch/xcheck-v1/notes/09-news-source.md
"""
from __future__ import annotations

import html
import os
import re
import sqlite3
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Protocol

import httpx

KST = timezone(timedelta(hours=9))
_TAG = re.compile(r"<[^>]+>")


def _clean(text: str) -> str:
    return html.unescape(_TAG.sub("", text or "")).strip()


@dataclass(frozen=True)
class NewsItem:
    title: str
    url: str
    description: str
    published_at: datetime  # KST, tz-aware
    source: str  # "naver" | "google"
    link: str = ""  # NAVER: 네이버 뉴스 URL(없으면 원문 URL)
    originallink: str = ""  # NAVER: 매체 원문 URL(비어 있을 수 있음)


def parse_naver_items(data: dict) -> list[NewsItem]:
    """NAVER 뉴스 검색 응답 → NewsItem. 태그·엔티티를 벗기고 pubDate 를 KST 로."""
    return [
        NewsItem(
            title=_clean(it["title"]),
            url=it.get("originallink") or it["link"],
            description=_clean(it.get("description", "")),
            published_at=parsedate_to_datetime(it["pubDate"]).astimezone(KST),
            source="naver",
            link=it.get("link", ""),
            originallink=it.get("originallink", ""),
        )
        for it in data.get("items", [])
    ]


class NaverHubError(RuntimeError):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"NAVER API HUB {status} {code}: {message}")
        self.status, self.code = status, code


class NaverHubNewsClient:
    """GET https://naverapihub.apigw.ntruss.com/search/v1/news (공식 문서: naver-api-hub-search-news)."""

    BASE_URL = "https://naverapihub.apigw.ntruss.com"
    PATH = "/search/v1/news"

    def __init__(self, client_id: str, client_secret: str,
                 transport: httpx.BaseTransport | None = None, timeout: float = 20.0):
        self._http = httpx.Client(
            base_url=self.BASE_URL, transport=transport, timeout=timeout,
            headers={"X-NCP-APIGW-API-KEY-ID": client_id,
                     "X-NCP-APIGW-API-KEY": client_secret})

    @classmethod
    def from_env(cls) -> "NaverHubNewsClient":
        from xcheck import config  # noqa: F401  (루트 .env 를 읽는다)
        return cls(os.environ["NAVER_HUB_CLIENT_ID"], os.environ["NAVER_HUB_CLIENT_SECRET"])

    def search_raw(self, query: str, *, display: int = 100, start: int = 1,
                   sort: str = "sim") -> dict:
        """원 응답(JSON). 200 이 아니면 NaverHubError(status, errorCode)."""
        r = self._http.get(self.PATH, params={
            "query": query, "display": display, "start": start, "sort": sort})
        try:
            data = r.json()
        except ValueError:
            data = {"errorMessage": r.text[:200]}
        if r.status_code != 200:
            err = data.get("error") or {}
            raise NaverHubError(
                r.status_code,
                data.get("errorCode") or err.get("errorCode", ""),
                data.get("errorMessage") or err.get("message", ""))
        return data

    def search(self, query: str, *, display: int = 100, start: int = 1,
               sort: str = "sim") -> list[NewsItem]:
        return parse_naver_items(self.search_raw(query, display=display, start=start, sort=sort))

    def search_between(self, query: str, since: date, until: date) -> list[NewsItem]:
        """날짜 필터가 없는 API라 정확도순 상위 100건을 받아 KST 날짜로 거른다."""
        return [n for n in self.search(query)
                if since <= n.published_at.astimezone(KST).date() <= until]


class GoogleNewsRssClient:
    """Google 뉴스 검색 RSS. 공식 API 문서는 없음. after:/before: 연산자로 날짜를 좁힌다(최대 약 100건)."""

    BASE_URL = "https://news.google.com"
    PATH = "/rss/search"

    def __init__(self, transport: httpx.BaseTransport | None = None, timeout: float = 20.0):
        self._http = httpx.Client(base_url=self.BASE_URL, transport=transport,
                                  timeout=timeout, follow_redirects=True)

    def search_between(self, query: str, since: date, until: date) -> list[NewsItem]:
        # before: 는 그 날짜를 포함하지 않고, 경계는 KST 가 아니어서 하루 넓게 받고 KST 로 다시 거른다
        q = f"{query} after:{since.isoformat()} before:{(until + timedelta(days=1)).isoformat()}"
        r = self._http.get(self.PATH, params={"q": q, "hl": "ko", "gl": "KR", "ceid": "KR:ko"})
        r.raise_for_status()
        out = []
        for it in ET.fromstring(r.content).iter("item"):
            title = (it.findtext("title") or "").strip()
            outlet = (it.findtext("source") or "").strip()
            if outlet and title.endswith(f" - {outlet}"):
                title = title[: -len(outlet) - 3]
            item = NewsItem(
                title=title,
                url=(it.findtext("link") or "").strip(),
                description=_clean(it.findtext("description") or ""),
                published_at=parsedate_to_datetime(it.findtext("pubDate")).astimezone(KST),
                source="google",
            )
            if since <= item.published_at.date() <= until:
                out.append(item)
        return out


class NewsSource(Protocol):
    def search_between(self, query: str, since: date, until: date) -> list[NewsItem]: ...


@dataclass(frozen=True)
class ContractDisclosure:
    """뉴스 검색에 필요한 공급계약 공시 필드만."""
    rcept_no: str
    corp_name: str
    rcept_dt: date
    aliases: tuple[str, ...] = ()  # 예: 상장명(구 사명) 'LIG넥스원'
    counterparty: str | None = None
    amount_krw: float | None = None

    @property
    def names(self) -> list[str]:
        return list(dict.fromkeys(n for n in (self.corp_name, *self.aliases) if n))


def load_contract_disclosure(db_path, rcept_no: str) -> ContractDisclosure:
    """DART DB(읽기 전용)에서 공급계약 공시 하나. 상장명이 사명과 다르면 alias 로 넣는다."""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = con.execute(
            "select d.corp_name, c.listed_name, d.rcept_dt, e.counterparty, e.amount_krw "
            "from documents d left join companies c on c.corp_code = d.corp_code "
            "left join contract_events e on e.rcept_no = d.rcept_no where d.rcept_no = ?",
            (rcept_no,)).fetchone()
    finally:
        con.close()
    if row is None:
        raise KeyError(f"공시 없음: {rcept_no}")
    corp, listed, dt, cp, amount = row
    return ContractDisclosure(
        rcept_no=rcept_no, corp_name=corp, aliases=(listed,) if listed else (),
        rcept_dt=date(int(dt[:4]), int(dt[4:6]), int(dt[6:8])),
        counterparty=cp, amount_krw=amount)


_VAGUE_COUNTERPARTY =("지역", "소재", "선주", "선사", "제약사", "고객", "비공개")
_CORP_MARKS = re.compile(r"주식회사|\(주\)|㈜|\([^)]*\)")


def _counterparty_keyword(counterparty: str | None) -> str | None:
    """'㈜한국종합기술' → '한국종합기술'. '유럽 소재 제약사'처럼 익명 표기면 None."""
    if not counterparty or any(w in counterparty for w in _VAGUE_COUNTERPARTY):
        return None
    tokens = _CORP_MARKS.sub(" ", counterparty).split()
    return tokens[0] if tokens and len(tokens[0]) >= 2 else None


def _amount_keywords(amount_krw: float | None) -> list[str]:
    """기사 표기 '304억', '1조3162억'. 내림·반올림이 다르면 둘 다."""
    if not amount_krw:
        return []
    eok = amount_krw / 1e8
    out = []
    for n in (int(eok), int(eok + 0.5)):
        if n <= 0:
            continue
        jo, rest = divmod(n, 10_000)
        out.append(f"{jo}조{rest}억" if jo and rest else f"{jo}조" if jo else f"{n}억")
    return list(dict.fromkeys(out))


def disclosure_queries(d: ContractDisclosure) -> list[str]:
    keywords = ["공급계약", _counterparty_keyword(d.counterparty), *_amount_keywords(d.amount_krw)]
    return [f"{name} {k}" for name in d.names for k in keywords if k]


def _mentions(item: NewsItem, names: list[str]) -> bool:
    text = (item.title + " " + item.description).replace(" ", "").lower()
    return any(n.replace(" ", "").lower() in text for n in names)


def find_related_news(d: ContractDisclosure, source: NewsSource,
                      window_days: int = 3) -> list[NewsItem]:
    """공시일 ±window_days(KST) 안에 나온, 기업명(또는 alias)을 언급한 기사 후보."""
    since = d.rcept_dt - timedelta(days=window_days)
    until = d.rcept_dt + timedelta(days=window_days)
    found: dict[str, NewsItem] = {}
    for q in disclosure_queries(d):
        for item in source.search_between(q, since, until):
            if _mentions(item, d.names):
                found.setdefault(item.url, item)
    return sorted(found.values(), key=lambda n: n.published_at)

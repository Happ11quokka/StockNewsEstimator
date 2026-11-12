"""공급계약 공시를 사건으로 묶고 뉴스 후보를 붙인다.

사건 = 원공시 + 그 정정 + 해지 + 관련 뉴스. 묶기 규칙(union-find, 규칙별 연결 건수를 남긴다):
1. orig_rcept_no     정정의 원공시 번호가 DB 안에 있으면 그 공시와 연결
2. orig_submit_date  번호가 없으면 같은 기업이 '정정관련 공시서류제출일'에 낸 체결 공시와 연결
                     (그날 체결이 여럿이면 상대방·계약명이 비슷한 것)
3. similar_contract  그래도 없으면 같은 기업·같은 상대방·비슷한 계약명인 직전 공시와 연결(접수일 순)
4. termination_chain 해지는 contract_chain 의 원계약과 연결, 없으면 3번 규칙
5. same_day          같은 기업·같은 접수일 공시는 한 사건 (판정 엔진의 같은 날 합산과 같은 단위)
원공시가 DB 밖이면 DB 안 최초 공시가 사건 시작이 된다(out_of_db_start).
"""
from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path

NEWS_WINDOW_DAYS = 3
KEYWORDS = ("계약", "수주", "공급")


@dataclass(frozen=True)
class Disclosure:
    rcept_no: str
    rcept_dt: str  # YYYYMMDD
    status: str  # 체결 / 정정 / 해지
    report_nm: str
    contract_name: str | None
    counterparty: str | None
    amount_krw: float | None


@dataclass(frozen=True)
class Article:
    url: str
    stock_code: str
    title: str | None
    published_at: str  # KST ISO8601
    sentences: str | None
    context: str | None


@dataclass
class Event:
    event_id: str
    corp_code: str
    stock_code: str
    corp_name: str
    sector: str
    disclosures: list[Disclosure]
    articles: list[Article] = field(default_factory=list)
    split: str | None = None  # train / dev / test, 대상 밖이면 None

    @property
    def start_date(self) -> str:
        return self.disclosures[0].rcept_dt

    @property
    def year(self) -> int:
        return int(self.start_date[:4])


class _UnionFind:
    def __init__(self, items):
        self.parent = {x: x for x in items}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        self.parent[max(ra, rb)] = min(ra, rb)
        return True


def _ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)


def _ymd(d: str) -> date:
    return date(int(d[:4]), int(d[4:6]), int(d[6:8]))


_CORP_NOISE = re.compile(r"\(주\)|㈜|주식회사|co\.?,?\s*ltd\.?|inc\.?|corp(oration)?\.?|limited|llc")
_NON_WORD = re.compile(r"[^0-9a-z가-힣]")


def _norm_party(s: str | None) -> str:
    s = _CORP_NOISE.sub("", (s or "").lower())
    s = re.sub(r"\(.*?\)", "", s)  # 괄호 속 부연(국문 병기, 설명)은 뺀다
    return _NON_WORD.sub("", s)


def _norm_name(s: str | None) -> str:
    return _NON_WORD.sub("", (s or "").lower())


def _similar(a: Disclosure, b: Disclosure) -> bool:
    pa, pb = _norm_party(a.counterparty), _norm_party(b.counterparty)
    if not pa or not pb or not (pa == pb or pa in pb or pb in pa):
        return False
    na, nb = _norm_name(a.contract_name), _norm_name(b.contract_name)
    if not (na and nb):
        return False
    # 숫자(공구·단계·척수 등)가 다르면 다른 계약으로 본다: "[P3 Ph3]" ≠ "[P3 Ph4]"
    if re.findall(r"\d+", na) != re.findall(r"\d+", nb):
        return False
    return na == nb or SequenceMatcher(None, na, nb).ratio() >= 0.8


def group_events(dart_db: Path) -> tuple[list[Event], Counter]:
    """공시를 사건으로 묶는다. (사건 목록, 규칙별 연결 건수)."""
    con = _ro(dart_db)
    companies = {r[0]: r[1:] for r in con.execute(
        "SELECT corp_code, stock_code, corp_name, sector FROM companies")}
    rows = con.execute(
        "SELECT rcept_no, corp_code, rcept_dt, contract_status, report_nm, contract_name,"
        " counterparty, amount_krw FROM contract_events ORDER BY rcept_dt, rcept_no").fetchall()
    corr = {r[0]: (r[1] or "", r[2] or "") for r in con.execute(
        "SELECT rcept_no, orig_rcept_no, orig_submit_date FROM corrections")}
    chain = {r[0]: r[1] or "" for r in con.execute(
        "SELECT termination_rcept_no, signing_rcept_no FROM contract_chain")}
    con.close()

    corp_of = {r[0]: r[1] for r in rows}
    disc = {r[0]: Disclosure(r[0], r[2], r[3], r[4], r[5], r[6], r[7]) for r in rows}
    uf = _UnionFind(disc)
    links: Counter = Counter()

    by_corp = defaultdict(list)
    for d in disc.values():  # 접수일 순
        by_corp[corp_of[d.rcept_no]].append(d)

    def link(a: str, b: str, rule: str) -> None:
        if uf.union(a, b):
            links[rule] += 1

    def similar_prior(d: Disclosure, not_before: str = "") -> Disclosure | None:
        prior = [p for p in by_corp[corp_of[d.rcept_no]]
                 if p.rcept_no != d.rcept_no and not_before <= p.rcept_dt
                 and (p.rcept_dt, p.rcept_no) < (d.rcept_dt, d.rcept_no) and _similar(d, p)]
        return prior[-1] if prior else None

    for d in disc.values():
        if d.status == "정정":
            orig_no, orig_dt = corr.get(d.rcept_no, ("", ""))
            if orig_no in disc and orig_no != d.rcept_no:
                link(d.rcept_no, orig_no, "orig_rcept_no")
                continue
            # 정정관련 공시서류제출일 = 직전 제출본(체결 또는 앞선 정정)의 접수일
            prev = [p for p in by_corp[corp_of[d.rcept_no]]
                    if orig_dt and p.rcept_dt == orig_dt
                    and (p.rcept_dt, p.rcept_no) < (d.rcept_dt, d.rcept_no)]
            if len(prev) > 1:
                prev = [p for p in prev if _similar(d, p)]
            if len(prev) == 1:
                link(d.rcept_no, prev[0].rcept_no, "orig_submit_date")
                continue
            p = similar_prior(d, orig_dt)
            if p:
                link(d.rcept_no, p.rcept_no, "similar_contract")
        elif d.status == "해지":
            signing = chain.get(d.rcept_no, "")
            if signing in disc:
                link(d.rcept_no, signing, "termination_chain")
                continue
            p = similar_prior(d)
            if p:
                link(d.rcept_no, p.rcept_no, "similar_contract")

    by_corp_day = defaultdict(list)
    for d in disc.values():
        by_corp_day[(corp_of[d.rcept_no], d.rcept_dt)].append(d.rcept_no)
    for group in by_corp_day.values():
        for other in group[1:]:
            if uf.union(group[0], other):
                links["same_day"] += 1

    members = defaultdict(list)
    for no in disc:
        members[uf.find(no)].append(disc[no])
    events = []
    for ds in members.values():
        ds.sort(key=lambda x: (x.rcept_dt, x.rcept_no))
        corp = corp_of[ds[0].rcept_no]
        stock, name, sector = companies.get(corp, ("", "", ""))
        events.append(Event(f"EV{ds[0].rcept_no}", corp, (stock or "").zfill(6),
                            name or "", sector or "", ds))
    events.sort(key=lambda e: (e.start_date, e.event_id))
    links["out_of_db_start"] = sum(1 for e in events if e.disclosures[0].status != "체결")
    return events, links


def _has_keyword(*texts) -> bool:
    return any(k in (t or "") for t in texts for k in KEYWORDS)


def attach_news(events: list[Event], news_db: Path) -> None:
    """같은 종목코드, 사건 내 어느 공시일 기준 0~+N일(KST), 제목·기업 문장에 계약 키워드.

    한 기사(URL)는 한 사건에만 붙는다(여러 기업에 매칭된 기사가 분할 사이에 새지 않게):
    기사 날짜 이전 가장 가까운 공시를 가진 사건, 같으면 사건 ID 가 작은 쪽.
    """
    con = _ro(news_db)
    best: dict[str, tuple[str, Event, Article]] = {}
    for ev in events:
        for d0 in sorted({d.rcept_dt for d in ev.disclosures}):
            start = _ymd(d0)
            end = start + timedelta(days=NEWS_WINDOW_DAYS)
            for url, code, title, pub, sents, ctx in con.execute(
                    "SELECT url, stock_code, title, published_at, sentences, context FROM news"
                    " WHERE stock_code=? AND published_date BETWEEN ? AND ?",
                    (ev.stock_code, start.isoformat(), end.isoformat())):
                if not _has_keyword(title, sents):
                    continue
                # 가까운 공시(늦은 d0) 우선, 같으면 사건 ID 가 작은 쪽
                old = best.get(url)
                if old is None or d0 > old[0] or (d0 == old[0] and ev.event_id < old[1].event_id):
                    best[url] = (d0, ev, Article(url, code, title, pub, sents, ctx))
    con.close()
    for ev in events:
        ev.articles = []
    for _, ev, art in best.values():
        ev.articles.append(art)
    for ev in events:
        ev.articles.sort(key=lambda a: (a.published_at, a.url))

"""기업별 실시간 분석: 물어본 기업 하나만 즉석에서. 주 경계는 하나다.

    result = analyze_company(query, as_of, progress, data_dir=..., clients=Clients(...))

결과(kind)는 셋 중 하나다.
- "candidates": 질의가 여러 상장사와 맞는다(Candidates). 사용자가 고른 종목코드로 다시 부른다.
- "not_found":  맞는 상장사가 없다(NotFound, 비슷한 이름 몇 개).
- "analysis":   Analysis — 회사, 최근 ANALYSIS_DAYS 일 공급계약 공시 카드(정정은 원공시 카드에 묶음).
                공급계약 공시가 없으면 최근 공시 목록(제목·날짜·DART 링크).

흐름
1. company  상장사 목록(볼륨 live/corp_list.json, 없으면 OpenDART 에서 받아 저장) + 별칭 표로 기업 찾기. LLM 없음.
2. filings  그 기업의 [기준일-90일, 기준일] 공급계약 공시를 OpenDART 에서 받아 공시 DB에 합친다
            (xcheck.dart_api.sync.fetch_company_filings, 처음 묻는 기업은 기업 표에도 들어감).
            기업마다 마지막으로 받은 날(live/company_fetch.sqlite)을 남겨, 다시 물으면 그날 - 3일부터만 받는다
            (늦게 올라온 정정 확인).
3. 카드     공시 DB(DartStore)에서 기간 안 공시를 읽어 계약별 카드로 묶는다. 기준일 이후 공시는 넣지 않는다.
            기간 안 정정·해지의 원공시가 기간보다 오래됐으면 공시 DB 에서(기간 앞 3년까지) 찾아 카드 앞에 붙인다
            (before_window). DB 에 없고 원공시 날짜(정정이 적은 원공시 번호, 없으면 원공시 제출일)를 알면 그날 하루만
            OpenDART 에서 받아 합친다(기업·날짜마다 한 번). 그래도 없으면 카드에 "원공시 90일 이전" 표시(original_note).
4. articles 카드마다 공시일 0~+3일 NAVER 기사(계약 관련, 카드당 5건) — xcheck.web.article_search.
            같은 기업·카드 공시·기준일의 검색 결과는 6시간 캐시(live/article_search_cache.sqlite, NAVER 안 부름).
5. verdicts 기사마다 튜닝한 엔진 판정, (URL, 종목코드, 엔진 버전) 영구 캐시 — xcheck.web.verdicts.
            카드의 기사마다 judgments: [{source: "engine", source_label: "엔진", status, verdicts, …}].
            ledger(비용 장부, xcheck.web.cost_ledger)가 있으면 기사마다(최신 기사부터) 질문당·하루 남은 예산이
            기사 1건 예상 비용 이상일 때만 그만큼 예약하고 판정하고, 예약을 실제 비용으로 정산한다. 하루 상한이면 캐시만(daily_cap_reached).
6. prior    예전 Opus 라벨(labels/live.run1.jsonl, 읽기만)을 URL 로 찾아 judgments 에
            {source: "opus", source_label: "이전 판정(Opus)", status: "prior"} 로 덧붙인다. 오늘 검색에 없던
            Opus 판정 기사도 그 카드에 더한다(판정·예산 대상 아님) — xcheck.web.prior_labels.

외부 클라이언트는 자동 갱신과 같은 Clients 묶음으로 주입한다. NAVER 키가 없으면 4·5 를, ANTHROPIC 키가 없으면
새 판정을 건너뛰고(캐시 판정은 보여 줌) skipped 에 남긴다. 공시 카드는 그대로 나온다.
진행 보고: progress(stage, info) — "company" {corp_code, stock_code, corp_name} → "filings" {filings, new_filings}
→ "articles" {articles, cards} → "verdicts" {done, total, judged, cached, skipped, failed, unjudged}(기사마다).
부분 결과: on_partial(Analysis JSON) — 공시 카드가 나온 뒤, 기사를 찾은 뒤, 그리고 카드 하나의 기사가 모두 판정될
때마다. 아직 판정이 남은 카드는 pending=True (판정은 카드와 상관없이 최신 기사부터라 카드가 끝나는 순서도 그 순서).
실패하면 AnalysisError(stage, message, partial=그때까지의 Analysis). 백그라운드 실행·조회는 Jobs.
끝까지 간 분석(kind "analysis")은 기업마다 마지막 결과 하나를 live/analyses/<종목코드>.json 에 남긴다(save_analysis).
챗봇(xcheck.web.chat)은 판정 캐시가 기사 URL 키라 기업 단위로 못 찾으므로 이 파일을 읽는다.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import traceback
import uuid
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from xcheck.dart_api.corp_codes import CorpEntry, load_corp_list, update_corp_list
from xcheck.fsutil import atomic_write_text
from xcheck.dart_api.redact import redact
from xcheck.timeutil import now_kst
from xcheck.web.cost_ledger import DAILY_CAP_NOTICE, CostLedger
from xcheck.web.company_search import Candidates, CompanyFinder, Found, NotFound, default_aliases
from xcheck.web.live_data import dart_url
from xcheck.web.refresh import DART_OVERLAP_DAYS
from xcheck.web.runtime import FILINGS_DB_LOCK, Clients, Paths
from xcheck.web.verdicts import Allow

ANALYSIS_DAYS = 90       # 분석 기간: 기준일 - 90일 ~ 기준일
MAX_RECENT_FILINGS = 20  # 공급계약 공시가 없을 때 보여 줄 최근 공시 수
ORIGINAL_BEFORE_WINDOW = f"원공시 {ANALYSIS_DAYS}일 이전"  # 기간 안 정정·해지의 원공시가 공시 DB 에도 없을 때 카드 표시

Progress = Callable[[str, dict], None]
Partial = Callable[[dict], None]


class AnalysisError(RuntimeError):
    def __init__(self, stage: str, message: str, partial: "Analysis | None" = None):
        message = redact(message)  # 화면에 그대로 나간다
        super().__init__(f"{stage}: {message}")
        self.stage = stage
        self.message = message
        self.partial = partial  # 그때까지 나온 결과(있으면)


@dataclass
class FilingCard:
    """계약 하나: 원공시와 그 정정·해지. 머리 값(계약명·상대방·금액·상태)은 가장 늦은 공시 기준.
    filings: [{rcept_no, rcept_dt, status, amount_krw, amount_before, changed, url, before_window}] 접수 순.
    before_window: 분석 기간보다 오래된 원공시(정정이 기간 안이라 공시 DB 에서 붙임)."""
    rcept_no: str           # 카드의 첫 공시(대개 원공시)
    rcept_dt: str           # 카드의 가장 늦은 접수일(ISO) — 카드 정렬 기준
    status: str
    contract_name: str | None
    counterparty: str | None
    amount_krw: float | None
    sales_ratio: float | None
    start_date: str | None
    end_date: str | None
    filings: list[dict] = field(default_factory=list)
    # 기사마다 {url, title, description, published_at, link, as_of, judgments: [{source, source_label, …}]}
    articles: list[dict] = field(default_factory=list)
    pending: bool = False  # 기사 판정이 아직 남음(진행 중 부분 결과에서만 True)
    original_note: str | None = None  # 원공시를 찾지 못한 정정·해지 카드면 ORIGINAL_BEFORE_WINDOW
    source_filings: list = field(default_factory=list, repr=False, compare=False)  # 기사 검색용 Filing

    def to_json(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if k != "source_filings"}


@dataclass
class Analysis:
    company: CorpEntry
    as_of: date
    since: date
    filings: list[FilingCard]
    recent_filings: list[dict] = field(default_factory=list)  # 공급계약 공시가 없을 때만: {rcept_no, date, title, url}
    sync: dict = field(default_factory=dict)  # 이번에 받은 기간·새 공시 수
    articles: dict = field(default_factory=dict)  # {found, judged, cached, skipped, failed, unjudged}
    cost_usd: float = 0.0  # 이번 분석에서 쓴 LLM 비용(엔진 호출)
    skipped: list[str] = field(default_factory=list)  # 건너뛴 단계와 사유(키 없음, 원공시 조회 실패 등)
    prior_labels: dict = field(default_factory=lambda: {"articles": 0, "only": 0})  # 이전 판정(Opus) 합친 수(06)
    daily_cap_reached: bool = False  # 하루 비용 상한 때문에 새 판정을 못 함(캐시만)
    budget: dict = field(default_factory=dict)  # 비용 장부: 예상 기사당 비용, 질문당·하루 상한, 오늘 남은 금액
    kind: str = "analysis"

    @property
    def skipped_articles(self) -> int:
        """예산 때문에 판정하지 않은 기사 수(티켓 04)."""
        return self.articles.get("skipped", 0)

    @property
    def no_contract_filings(self) -> bool:
        return not self.filings

    def to_json(self) -> dict:
        return {"kind": self.kind, "company": self.company.to_json(), "as_of": self.as_of.isoformat(),
                "since": self.since.isoformat(), "no_contract_filings": self.no_contract_filings,
                "filings": [c.to_json() for c in self.filings], "recent_filings": self.recent_filings,
                "sync": self.sync, "articles": self.articles, "skipped_articles": self.skipped_articles,
                "cost_usd": round(self.cost_usd, 6), "skipped": self.skipped,
                "prior_labels": self.prior_labels,
                "daily_cap_reached": self.daily_cap_reached, "budget": self.budget,
                "notice": DAILY_CAP_NOTICE if self.daily_cap_reached else None}


Result = Candidates | NotFound | Analysis


# ---------- 1. 기업 찾기 ----------

def load_finder(paths: Paths, dart=None) -> CompanyFinder:
    """상장사 목록을 읽는다. 볼륨에 없거나 깨졌으면 dart 로 받아 저장한다(dart 가 없으면 AnalysisError)."""
    listing = load_corp_list(paths.corp_list)
    if listing is None:
        if dart is None:
            raise AnalysisError("company", "상장사 목록이 없고(또는 읽을 수 없고) DART 클라이언트도 없습니다")
        try:
            update_corp_list(dart, paths.corp_list)
        except Exception as e:
            raise AnalysisError("company", f"상장사 목록 받기 실패: {type(e).__name__}: {e}") from e
        listing = load_corp_list(paths.corp_list)
        if listing is None:
            raise AnalysisError("company", "받은 상장사 목록을 읽을 수 없습니다")
    entries, _ = listing
    by_stock, by_corp = default_aliases(paths.dart_db)
    return CompanyFinder(entries, by_stock, by_corp)


def find_company(query: str, *, data_dir: Path, dart=None) -> Found | Candidates | NotFound:
    return load_finder(Paths(Path(data_dir)), dart).find(query)


# ---------- 2. 공시 받기 ----------

def _fetch_state_con(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=30)
    con.execute("create table if not exists company_fetch(corp_code TEXT PRIMARY KEY, fetched_from TEXT,"
                " fetched_until TEXT, fetched_at TEXT)")
    con.execute("create table if not exists original_fetch(corp_code TEXT, day TEXT, fetched_at TEXT,"
                " PRIMARY KEY (corp_code, day))")
    return con


def fetched_range(paths: Paths, corp_code: str) -> tuple[date, date] | None:
    """그 기업 공시를 받아 둔 기간 [from, until] (이어진 한 구간으로 본다). 없으면 None."""
    with closing(_fetch_state_con(paths.company_fetch)) as con:
        row = con.execute("select fetched_from, fetched_until from company_fetch where corp_code=?",
                          (corp_code,)).fetchone()
    return (date.fromisoformat(row[0]), date.fromisoformat(row[1])) if row else None


def mark_fetched(paths: Paths, corp_code: str, start: date, until: date) -> None:
    with closing(_fetch_state_con(paths.company_fetch)) as con:
        con.execute("insert into company_fetch values (?,?,?,?) on conflict(corp_code) do update set"
                    " fetched_from=min(fetched_from, excluded.fetched_from),"
                    " fetched_until=max(fetched_until, excluded.fetched_until), fetched_at=excluded.fetched_at",
                    (corp_code, start.isoformat(), until.isoformat(), now_kst().isoformat(timespec="seconds")))
        con.commit()


def fetch_window(paths: Paths, corp_code: str, since: date, as_of: date) -> date:
    """이번에 받을 시작일. 받아 둔 기간이 [since, …] 를 덮으면 마지막 받은 날 - DART_OVERLAP_DAYS 부터
    (늦게 올라온 정정 확인), 아니면 since 부터 전부."""
    got = fetched_range(paths, corp_code)
    if got is None or got[0] > since or got[1] < since:
        return since
    return min(max(since, got[1] - timedelta(days=DART_OVERLAP_DAYS)), as_of)


def sync_filings(paths: Paths, company: CorpEntry, since: date, as_of: date, dart) -> dict:
    from xcheck.dart_api.sync import CompanyRef, fetch_company_filings

    start = fetch_window(paths, company.corp_code, since, as_of)
    with FILINGS_DB_LOCK:  # 자동 갱신(update_dart)과 같은 잠금. 합치기 자체도 트랜잭션 하나라 다른 프로세스와도 안전
        res = fetch_company_filings(dart, paths.dart_db, CompanyRef(company.corp_code, company.stock_code,
                                                                     company.corp_name),
                                    start, as_of, work_dir=paths.work / "analyze",
                                    raw_dir=paths.data_dir / "dart_raw")
    mark_fetched(paths, company.corp_code, start, as_of)
    return {"window": [start.isoformat(), as_of.isoformat()], "listed": res.listed,
            "downloaded": res.downloaded, "new_filings": res.new_filings, "registered": res.registered}


def fetch_original_day(paths: Paths, company: CorpEntry, day: date, dart) -> bool:
    """기간 앞 원공시가 공시 DB 에 없을 때 그날 하루의 공급계약 공시를 OpenDART 에서 받아 합친다(목록 한 번 +
    새 공시 원문). 기업·날짜마다 한 번만(live/company_fetch.sqlite 의 original_fetch). 받았으면 True."""
    from xcheck.dart_api.sync import CompanyRef, fetch_company_filings

    with closing(_fetch_state_con(paths.company_fetch)) as con:
        if con.execute("select 1 from original_fetch where corp_code=? and day=?",
                       (company.corp_code, day.isoformat())).fetchone():
            return False
    with FILINGS_DB_LOCK:
        fetch_company_filings(dart, paths.dart_db, CompanyRef(company.corp_code, company.stock_code, company.corp_name),
                              day, day, work_dir=paths.work / "analyze", raw_dir=paths.data_dir / "dart_raw")
    with closing(_fetch_state_con(paths.company_fetch)) as con:
        con.execute("insert or ignore into original_fetch values (?,?,?)",
                    (company.corp_code, day.isoformat(), now_kst().isoformat(timespec="seconds")))
        con.commit()
    return True


# ---------- 3. 카드 ----------

ORIGINAL_LOOKBACK = timedelta(days=3 * 365)  # 기간 앞 원공시를 공시 DB 에서 거슬러 찾는 한도(원공시 날짜를 알면 그날은 따로 본다)


def _iso(d) -> str | None:
    return d.isoformat() if d else None


def _orig_submit_dates(dart_db: Path, rcept_nos: list[str]) -> dict[str, date]:
    """정정 공시가 적어 둔 원공시 제출일(corrections.orig_submit_date). 원공시 번호를 모를 때 그날을 찾는 단서."""
    if not rcept_nos:
        return {}
    with closing(sqlite3.connect(f"file:{Path(dart_db).resolve()}?mode=ro", uri=True)) as con:
        rows = con.execute(f"select rcept_no, orig_submit_date from corrections"
                           f" where rcept_no in ({','.join('?' * len(rcept_nos))})", rcept_nos).fetchall()
    out = {}
    for rno, d in rows:
        try:
            out[rno] = datetime.strptime(d, "%Y%m%d").date() if d else None
        except ValueError:
            continue
    return {k: v for k, v in out.items() if v}


def _original_ref(in_window: list, submit_dates: dict[str, date]) -> tuple[str | None, date | None]:
    """기간 안 정정·해지가 가리키는 원공시: (접수번호, 접수일). 번호가 있으면 날짜는 번호 앞 8자리."""
    for f in in_window:
        if f.orig_rcept_no:
            try:
                return f.orig_rcept_no, datetime.strptime(f.orig_rcept_no[:8], "%Y%m%d").date()
            except ValueError:
                return f.orig_rcept_no, None
    for f in in_window:
        if f.rcept_no in submit_dates:
            return None, submit_dates[f.rcept_no]
    return None, None


def _match_keys(keys: set) -> set:
    """기간 앞 공시와 맞춰 볼 열쇠: 원공시 번호, 그리고 시작일까지 있는 (상대방, 계약명, 시작일).
    시작일이 없는 설명 열쇠는 해마다 같은 이름의 계약을 잘못 잇는다."""
    return {k for k in keys if k[0] == "no" or k[3] is not None}


def _is_original(f, ref_no: str | None) -> bool:
    return f.status == "체결" and (ref_no is None or f.rcept_no == ref_no)


def _before_window(older: list, keys: set, ref_no: str | None, ref_day: date | None, taken: set) -> list:
    """기간 앞 공시에서 이 계약의 것만(최근 것부터 거슬러) 모은다. 원공시(체결)를 만나면 멈추고, 열쇠는 넓히지 않는다.
    원공시 날짜를 알면 그보다 오래된 공시는 보지 않는다. 이미 다른 카드가 가져간 공시(taken)는 건너뛴다."""
    match = _match_keys(keys)
    if ref_no:
        match.add(("no", ref_no))
    got = []
    for f in reversed(older):
        if ref_day is not None and f.rcept_dt < ref_day:
            break
        if f.rcept_no in taken or not (f.contract_keys & match):
            continue
        if f.status == "체결" and not _is_original(f, ref_no):
            continue
        got.insert(0, f)
        if f.status == "체결":
            break
    return got


def _original_on_day(store, corp_code: str, day: date, in_window: list, ref_no: str | None, taken: set):
    """원공시 날짜 하루의 공시 DB 에서 원공시를 찾는다: 번호가 같거나, 열쇠(그날 안에서는 상대방·계약명)가 맞는 공시가 하나뿐이면 그것.
    열쇠가 맞지 않는 공시는 그날 체결이 하나뿐이어도 붙이지 않는다(엉뚱한 계약을 원공시로 보이지 않게)."""
    same_day = [f for f in store.contract_filings(corp_code, day, day)
                if f.status == "체결" and f.rcept_no not in taken]
    if ref_no:
        return next((f for f in same_day if f.rcept_no == ref_no), None)
    all_keys = set().union(*(f.contract_keys for f in in_window))
    keys = _match_keys(all_keys)
    # 날짜가 정해진 하루 안에서는 시작일 없는 (상대방, 계약명)도 같은 계약으로 본다 — 해마다 반복되는 계약과 섞일 일이 없다
    names = {k[1:3] for k in all_keys if k[0] == "desc"}
    hit = [f for f in same_day
           if f.contract_keys & keys or any(k[0] == "desc" and k[1:3] in names for k in f.contract_keys)]
    return hit[0] if len(hit) == 1 else None


def filing_cards(dart_db: Path, corp_code: str, since: date, as_of: date, *,
                 fetch_day: Callable[[date], None] | None = None) -> list[FilingCard]:
    """기간 안 공급계약 공시를 계약별로 묶는다(정정은 원공시 번호 또는 (상대방, 계약명, 시작일)로 잇는다).
    정정·해지로 시작하는 계약은 원공시를 기간 앞(ORIGINAL_LOOKBACK 까지)에서 찾아 붙인다. 공시 DB 에 없고
    원공시 날짜(정정이 적은 원공시 번호, 없으면 원공시 제출일)를 알면 fetch_day(그날) 로 그날 하루를 OpenDART 에서
    받아 합친 뒤 다시 찾는다. 그래도 없으면 original_note. 옛 공시 하나는 카드 하나에만 붙는다."""
    from xcheck.verify.disclosures import DartStore

    store = DartStore(Path(dart_db))
    groups: list[tuple[set, list]] = []
    for f in store.contract_filings(corp_code, since, as_of):
        g = next((g for g in groups if g[0] & f.contract_keys), None)
        if g is None:
            groups.append((set(f.contract_keys), [f]))
        else:
            g[0].update(f.contract_keys)
            g[1].append(f)
    needs = [i for i, (_, fs) in enumerate(groups) if fs[0].status != "체결"]  # 원공시 없이 정정·해지로 시작
    befores: dict[int, list] = {}
    if needs:
        older = store.contract_filings(corp_code, since - ORIGINAL_LOOKBACK, since - timedelta(days=1))
        submit_dates = _orig_submit_dates(dart_db, [f.rcept_no for i in needs for f in groups[i][1]
                                                    if f.status != "체결"])
        refs = {i: _original_ref(groups[i][1], submit_dates) for i in needs}
        taken: set[str] = set()
        for i in sorted(needs, key=lambda i: refs[i][0] is None):  # 원공시 번호를 가진 카드가 먼저 가져간다
            keys, in_window = groups[i]
            ref_no, ref_day = refs[i]
            before = _before_window(older, keys, ref_no, ref_day, taken)
            if not (before and before[0].status == "체결") and ref_day is not None and ref_day < since:
                orig = _original_on_day(store, corp_code, ref_day, in_window, ref_no, taken)
                if orig is None and fetch_day is not None:
                    fetch_day(ref_day)
                    orig = _original_on_day(store, corp_code, ref_day, in_window, ref_no, taken)
                if orig is not None:
                    before = [orig] + [f for f in before if f.rcept_dt >= orig.rcept_dt]
            taken.update(f.rcept_no for f in before)
            befores[i] = before
    cards = []
    for i, (keys, in_window) in enumerate(groups):
        fs = befores.get(i, []) + in_window
        last = fs[-1]
        amount = next((f.amount_krw for f in reversed(fs) if f.amount_krw is not None), None)
        cards.append(FilingCard(
            rcept_no=fs[0].rcept_no, rcept_dt=last.rcept_dt.isoformat(), status=last.status,
            contract_name=last.contract_name or fs[0].contract_name,
            counterparty=last.counterparty or fs[0].counterparty, amount_krw=amount,
            sales_ratio=next((f.sales_ratio for f in reversed(fs) if f.sales_ratio is not None), None),
            start_date=_iso(last.start_date), end_date=_iso(last.end_date), source_filings=list(in_window),
            original_note=None if fs[0].status == "체결" else ORIGINAL_BEFORE_WINDOW,
            filings=[{"rcept_no": f.rcept_no, "rcept_dt": f.rcept_dt.isoformat(), "status": f.status,
                      "amount_krw": f.amount_krw, "amount_before": f.amount_before,
                      "changed": sorted(f.changed), "orig_rcept_no": f.orig_rcept_no, "url": dart_url(f.rcept_no),
                      "before_window": f.rcept_dt < since}
                     for f in fs]))
    cards.sort(key=lambda c: (c.rcept_dt, c.rcept_no), reverse=True)
    return cards


def recent_filings(dart, corp_code: str, since: date, as_of: date) -> list[dict]:
    rows = dart.list_filings(corp_code, since.strftime("%Y%m%d"), as_of.strftime("%Y%m%d"), pblntf_ty=None)
    rows = [r for r in rows if r.get("rcept_dt", "") <= as_of.strftime("%Y%m%d")]
    rows.sort(key=lambda r: (r["rcept_dt"], r["rcept_no"]), reverse=True)
    return [{"rcept_no": r["rcept_no"], "date": f"{r['rcept_dt'][:4]}-{r['rcept_dt'][4:6]}-{r['rcept_dt'][6:8]}",
             "title": " ".join((r.get("report_nm") or "").split()), "url": dart_url(r["rcept_no"])}
            for r in rows[:MAX_RECENT_FILINGS]]


# ---------- 주 경계 ----------

def analyze_company(query: str | CorpEntry, as_of: date, progress: Progress | None = None, *,
                    data_dir: Path, clients: Clients | None = None, allow: Allow | None = None,
                    on_partial: Partial | None = None, ledger: CostLedger | None = None,
                    clock: Callable[[], datetime] | None = None) -> Result:
    """기업 하나를 분석한다. query 는 기업명·종목코드·별칭, 또는 이미 고른 CorpEntry.
    allow(기사) → False 면 그 기사는 판정하지 않고 생략으로 센다(최신 기사부터 묻는다).
    on_partial(결과 JSON) 은 공시 카드별 부분 결과를 받는다(Jobs 가 작업 조회에 싣는다).
    ledger: 비용 장부(질문당·하루 상한). None 이면 상한 없음(테스트·CLI).
    clock: 기사 검색 캐시(6시간)와 LLM 호출 태그의 시계. 기본은 KST 지금."""
    paths = Paths(Path(data_dir))
    clients = clients or Clients.from_env()
    report = progress or (lambda _stage, _info: None)
    dart = clients.dart()

    if isinstance(query, CorpEntry):
        company = query
    else:
        found = load_finder(paths, dart).find(query)
        if not isinstance(found, Found):
            return found
        company = found.company
    report("company", {"corp_code": company.corp_code, "stock_code": company.stock_code,
                       "corp_name": company.corp_name})

    since = as_of - timedelta(days=ANALYSIS_DAYS)
    if dart is None:
        raise AnalysisError("filings", "DART_API_KEY 없음")
    original_errors: list[str] = []

    def fetch_day(day: date) -> None:  # 원공시 하루 받기가 실패해도 분석은 이어 간다(카드에 원공시 표시가 남는다)
        try:
            fetch_original_day(paths, company, day, dart)
        except Exception as e:
            original_errors.append(redact(f"원공시 {day.isoformat()} 받기: {type(e).__name__}: {e}")[:200])

    try:
        sync = sync_filings(paths, company, since, as_of, dart)
        cards = filing_cards(paths.dart_db, company.corp_code, since, as_of, fetch_day=fetch_day)
        recent = [] if cards else recent_filings(dart, company.corp_code, since, as_of)
    except AnalysisError:
        raise
    except Exception as e:
        raise AnalysisError("filings", f"{type(e).__name__}: {e}") from e
    report("filings", {"filings": sum(len(c.filings) for c in cards), "cards": len(cards),
                       "new_filings": len(sync["new_filings"])})
    result = Analysis(company, as_of, since, cards, recent, sync, skipped=original_errors)
    if cards:
        for c in cards:
            c.pending = True
        emit = (lambda: on_partial(result.to_json())) if on_partial else (lambda: None)
        emit()
        try:
            add_verdicts(result, paths, clients, report, allow, emit, ledger, clock or now_kst)
        finally:  # 실패해도 partial 에 이전 판정을 붙인다
            add_prior_labels(result, paths)
    save_analysis(paths, result.to_json())
    return result


# ---------- 끝난 분석 저장(챗봇 조회용) ----------

def _analysis_file(paths: Paths, stock_code: str) -> Path:
    return paths.analyses / f"{str(stock_code).zfill(6)}.json"


def save_analysis(paths: Paths, result: dict) -> Path:
    """기업의 마지막 분석 결과(Analysis JSON)를 덮어쓴다(saved_at 을 더함). 원자적으로 바꾼다."""
    path = _analysis_file(paths, result["company"]["stock_code"])
    rec = {**result, "saved_at": now_kst().isoformat(timespec="seconds")}
    atomic_write_text(path, json.dumps(rec, ensure_ascii=False, default=str))
    return path


def load_analysis(paths: Paths, stock_code: str) -> dict | None:
    path = _analysis_file(paths, stock_code)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def list_analyses(paths: Paths) -> list[dict]:
    """저장된 분석 전부(종목코드 순). 깨진 파일은 건너뛴다."""
    if not paths.analyses.is_dir():
        return []
    out = []
    for f in sorted(paths.analyses.glob("*.json")):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return out


def add_prior_labels(result: Analysis, paths: Paths) -> None:
    """예전 Opus 라벨을 카드 기사 judgments 에 "이전 판정(Opus)" 출처로 합친다(읽기만, LLM·예산 없음) — 티켓 06."""
    from xcheck.web.prior_labels import merge_prior_labels

    try:
        result.prior_labels = merge_prior_labels(result.filings, labels_path=paths.labels, news_db=paths.news_db,
                                                 stock_code=result.company.stock_code,
                                                 as_of=result.as_of.isoformat())
    except Exception as e:  # 라벨 파일이 깨져도 분석 결과는 낸다
        result.skipped.append(redact(f"이전 판정(Opus): {type(e).__name__}: {e}")[:200])


# ---------- 4~5. 기사 · 판정 ----------

def card_article(article, judgment: dict | None) -> dict:
    """카드에 싣는 기사 JSON. judgments 는 출처별 판정 목록(지금은 엔진 하나, 아직이면 빈 목록)."""
    return {**article.to_json(), "judgments": [judgment] if judgment is not None else []}


def add_verdicts(result: Analysis, paths: Paths, clients: Clients, report: Progress, allow: Allow | None,
                 emit: Callable[[], None] = lambda: None, ledger: CostLedger | None = None,
                 clock: Callable[[], datetime] = now_kst) -> None:
    """카드마다 기사를 찾아 엔진 판정을 붙인다(result 를 고친다). 실패하면 result 를 partial 로 담아 AnalysisError.
    판정 순서는 카드와 상관없이 최신 기사부터(judge_articles). 카드 하나의 기사가 모두 끝나면 그 카드의
    pending 을 풀고 emit() 으로 부분 결과를 낸다. ledger 가 있으면 예산 안에서만 판정하고 실제 비용을 적는다."""
    from xcheck.verify.disclosures import DartStore
    from xcheck.web.article_search import ArticleSearchCache, company_event, find_card_articles
    from xcheck.web.verdicts import VerdictCache, cache_path, judge_articles

    co, cards = result.company, result.filings
    naver = clients.naver()
    if naver is None:
        result.skipped.append("기사: NAVER_HUB_CLIENT_ID/SECRET 없음")
        for c in cards:
            c.pending = False
        return
    search_event = company_event(co.corp_code, co.stock_code, co.corp_name, [f for c in cards for f in c.source_filings])
    card_filings = [c.source_filings for c in cards]
    try:
        searches = ArticleSearchCache(paths.article_search_cache)
        search_key = searches.key(co.stock_code, result.as_of, card_filings)
        picked = searches.get(search_key, clock())  # 6시간 안의 같은 질문이면 NAVER 를 부르지 않는다
        if picked is None:
            picked, stats = find_card_articles(naver, search_event, card_filings, result.as_of)
            searches.put(search_key, picked, clock(), stats)  # 빈 결과·재시도·오류가 있었으면 두지 않는다
    except Exception as e:
        raise AnalysisError("articles", f"{type(e).__name__}: {e}", partial=result) from e
    items = [a for arts in picked for a in arts]
    report("articles", {"articles": len(items), "cards": sum(1 for arts in picked if arts)})
    card_of: dict[str, FilingCard] = {}
    for card, arts in zip(cards, picked):
        card.articles = [card_article(a, None) for a in arts]
        card.pending = bool(arts)
        card_of.update((a.url, card) for a in arts)
    emit()

    def on_judged(item, judgment: dict) -> None:
        card = card_of[item.url]
        for art in card.articles:
            if art["url"] == item.url:
                art["judgments"] = [judgment]
        if all(art["judgments"] for art in card.articles):
            card.pending = False
            emit()

    try:
        llm = clients.llm() if items else None
    except Exception as e:
        raise AnalysisError("verdicts", f"LLM 클라이언트: {type(e).__name__}: {e}", partial=result) from e
    if items and llm is None:
        result.skipped.append("판정: ANTHROPIC_API_KEY 없음")
    if llm is not None and hasattr(llm, "tag"):
        # 기존 LLM 호출 로그에서 이 분석의 호출(과 비용)만 골라내는 열쇠. 로그는 동시에 도는 분석들이 같이 쓴다
        llm.tag = (f"live-analysis:{co.stock_code}:{clock().isoformat(timespec='seconds')}"
                   f":{uuid.uuid4().hex[:6]}")
    budget = on_cost = None
    if ledger is not None and llm is not None:
        allow, budget, on_cost = _with_budget(result, ledger, llm, allow)
    try:
        judged, counts = judge_articles(items, stock_code=co.stock_code, llm=llm, store=DartStore(paths.dart_db),
                                        cache=VerdictCache(cache_path(paths.data_dir)), allow=allow,
                                        report=lambda c: report("verdicts", c), on_judged=on_judged,
                                        on_cost=on_cost)
    except Exception as e:
        raise AnalysisError("verdicts", f"{type(e).__name__}: {e}", partial=result) from e
    finally:
        if budget is not None:
            budget.close()
    for card, arts in zip(cards, picked):
        card.articles = [card_article(a, judged[a.url]) for a in arts]
        card.pending = False
    result.cost_usd = counts.pop("cost_usd")
    result.articles = counts
    if budget is not None:
        result.daily_cap_reached = result.daily_cap_reached or budget.daily_cap_reached
        result.budget["remaining_today_usd"] = round(ledger.remaining(), 6)


def _with_budget(result: Analysis, ledger: CostLedger, llm, allow: Allow | None):
    """비용 장부로 판정 여부를 정하는 allow 와 실제 비용을 적는 on_cost."""
    from xcheck.web.cost_ledger import QuestionBudget, estimate_article_cost

    budget = QuestionBudget(ledger, estimate_article_cost(getattr(llm, "log_path", None)))
    result.daily_cap_reached = ledger.remaining() < budget.estimate_usd
    result.budget = {"estimate_per_article_usd": round(budget.estimate_usd, 6),
                     "question_cap_usd": ledger.question_cap_usd, "daily_cap_usd": ledger.daily_cap_usd}
    corp = result.company.stock_code

    def allow_with_budget(item) -> bool:
        return (allow is None or allow(item)) and budget.allow(item)

    return allow_with_budget, budget, lambda c: budget.charge(c, note=corp)


# ---------- 백그라운드 작업 ----------

@dataclass
class Job:
    """작업 하나. 그 자체가 Progress 다: job(stage, info). 부분 결과는 job.set_partial(JSON).
    조회(to_json): status running 이면 result 는 부분 결과(카드별 pending), done 이면 최종, error 면 그때까지."""
    id: str
    key: str                  # 같은 기업 작업을 찾는 열쇠(corp_code)
    company: dict
    status: str = "running"   # running / done / error
    stage: str | None = None  # 마지막 진행 단계
    info: dict = field(default_factory=dict)
    result: dict | None = None
    error: dict | None = None  # {stage, message}
    started_at: str = ""
    finished_at: str | None = None
    steps: list = field(default_factory=list)  # [{stage, info}] 단계마다 마지막 info, 온 순서대로
    requests: int = 1  # 이 작업에 붙은 요청 수(같은 기업 공유)

    def progress(self, stage: str, info: dict) -> None:
        info = dict(info)
        steps = list(self.steps)
        if steps and steps[-1]["stage"] == stage:
            steps[-1] = {"stage": stage, "info": info}
        else:
            steps.append({"stage": stage, "info": info})
        self.steps, self.stage, self.info = steps, stage, info  # 조회 스레드가 읽으므로 통째로 바꾼다

    __call__ = progress

    def set_partial(self, snapshot: dict) -> None:
        if self.status == "running":
            self.result = snapshot

    def to_json(self) -> dict:
        return {"job_id": self.id, "status": self.status, "company": self.company, "stage": self.stage,
                "info": self.info, "steps": self.steps, "result": self.result, "error": self.error,
                "requests": self.requests, "started_at": self.started_at, "finished_at": self.finished_at}


class Jobs:
    """프로세스 안 백그라운드 분석 작업. 같은 기업 작업이 돌고 있으면 새로 만들지 않고 그 작업을 돌려준다."""

    def __init__(self, keep: int = 200):
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        self._keep = keep

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def running_for(self, *, corp_code: str | None = None, stock_code: str | None = None) -> Job | None:
        """이 기업(corp_code 또는 stock_code)의 돌고 있는 작업. 챗봇이 '분석 진행 중'을 알리는 데 쓴다."""
        for j in list(self._jobs.values()):
            if j.status != "running":
                continue
            if (corp_code and j.key == corp_code) or (stock_code and (j.company or {}).get("stock_code") == stock_code):
                return j
        return None

    def start_or_join(self, key: str, company: dict, run: Callable[[Job], Result],
                      on_done: Callable[[], None] = lambda: None) -> tuple[Job, bool]:
        """(작업, 이미 돌던 작업에 붙었는지). run(job) 의 job 은 Progress 로 넘기면 되고,
        job.set_partial 을 analyze_company(on_partial=…) 에 주면 부분 결과가 조회에 실린다."""
        with self._lock:
            for j in self._jobs.values():
                if j.key == key and j.status == "running":
                    j.requests += 1
                    return j, True
            job = Job(uuid.uuid4().hex[:12], key, company, started_at=now_kst().isoformat(timespec="seconds"))
            self._jobs[job.id] = job
            for old in list(self._jobs)[:-self._keep]:
                if self._jobs[old].status != "running":
                    del self._jobs[old]

        def work():
            try:
                result = run(job).to_json()
                job.result, job.status = result, "done"
            except AnalysisError as e:
                if e.partial is not None:  # 그때까지 나온 결과(없으면 마지막 부분 결과를 둔다)
                    job.result = e.partial.to_json()
                job.error, job.status = {"stage": e.stage, "message": e.message}, "error"
            except Exception as e:
                job.error = {"stage": job.stage or "unknown", "message": redact(f"{type(e).__name__}: {e}"),
                             "trace": redact(traceback.format_exc())[-2000:]}
                job.status = "error"
            finally:
                job.finished_at = now_kst().isoformat(timespec="seconds")
                try:
                    on_done()
                except Exception:
                    pass

        threading.Thread(target=work, name=f"xcheck-analyze-{job.id}", daemon=True).start()
        return job, False

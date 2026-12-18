"""실시간 검증 사건(티켓 13): 2026 공급계약 + NAVER API HUB 뉴스 → `live` 분할.

흐름(모두 `xcheck dataset live-build` 가 한다)
1. build_live_dart_db   원 DART DB + OpenDART 수집본(4~6월, 6월~)의 공급계약 공시를 한 DB 로 합친다.
                        엔진(DartStore)·judge(load_filings)·사건 묶기가 같은 파일을 읽는다.
2. plan_requests        2026 사건 기업별 검색 요청(기업 표기 변형 × 키워드). 응답과 무관하게 정해진다.
3. fetch_requests       NAVER API HUB 원 응답을 캐시(raw_responses)에 쌓는다. 캐시에 있으면 다시 부르지 않는다.
4. build_live           원 응답 → 02 와 같은 모양의 news 표(본문 = NAVER description) → 02 의 묶기·연결 규칙
                        그대로(attach_news) → 최초 공시일 2026-01-01 이후이고 기사가 붙은 사건 = live.
5. freeze_live_manifest live 사건 ID + SHA-256 을 splits/live_manifest.json 에 동결(학습·dev·테스트와 겹치면 거부).

데이터 이용(스펙 Q18, 2026-11-13): NAVER API HUB 검색 결과는 저장·AI 입력·평가에 쓸 수 있다(사용자가 허락받음).
기사 본문은 제목 + NAVER description 만 쓴다. 매체 페이지·네이버 뉴스 본문은 긁지 않는다(허락 범위 밖).
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from xcheck.config import ROOT
from xcheck.news_api import NaverHubError, _amount_keywords, _counterparty_keyword

from .events import KEYWORDS, NEWS_WINDOW_DAYS, Event

_TABLES = ("documents", "exchange_fields", "corrections", "correction_items")

LIVE = "live"
LIVE_START = "20260101"  # 사건 최초 공시일이 이 날 이후면 live 후보(학습·테스트 기간 2023~2025 와 겹치지 않음)
QUERY_RULES = "v1"  # 아래 검색 규칙을 바꾸면 올린다(live manifest rules 에 들어감)
GENERIC_KEYWORDS = ("공급계약", "수주")
GENERIC_PAGES = 10  # 기업 단위 일반 질의는 정확도순 1~1000위(100건 × 10쪽). API 상한 start ≤ 1000
DISPLAY = 100
MAX_ARTICLES_PER_FILING_DAY = 3  # live 기사 선별: 사건 공시일마다 제목이 다른 앞선 3건(select_articles)

# 기업 표기 변형(종목코드 기준). 기사 제목은 약칭·상장명·영문 표기를 쓴다.
# query: 검색어로도 쓰는 이름, mention: 기사에 기업이 나왔는지 볼 때만 쓰는 약칭.
NAME_VARIANTS: dict[str, dict[str, tuple[str, ...]]] = {
    "207940": {"query": ("삼성바이오",), "mention": ("삼바",)},
    "010120": {"query": ("LS일렉트릭", "LS ELECTRIC"), "mention": ()},
    "064400": {"query": ("LG CNS",), "mention": ()},
    "047810": {"query": ("KAI",), "mention": ()},
    "079550": {"query": ("LIG넥스원",), "mention": ("LIG D&A",)},
    "036570": {"query": ("엔씨소프트",), "mention": ()},
    "052690": {"query": ("한국전력기술",), "mention": ()},
    "373220": {"query": (), "mention": ("LG엔솔",)},
    "010140": {"query": (), "mention": ("삼성重",)},
    "329180": {"query": (), "mention": ("HD현대重",)},
    "012450": {"query": (), "mention": ("한화에어로",)},
    "034020": {"query": (), "mention": ("두산에너빌",)},
    "267260": {"query": (), "mention": ("HD현대일렉",)},
    "028050": {"query": (), "mention": ("삼성이앤에이",)},
}
_GENERIC_NAME_TOKENS = {"공급계약", "계약", "공급", "체결", "판매", "단일판매", "공사", "건", "등", "외"}


def _is_short_ascii(name: str) -> bool:
    return name.isascii() and len(name.replace(" ", "")) <= 3


def query_names(ev: Event) -> list[str]:
    """검색어용 기업 이름. 'NC' 처럼 짧은 영문 사명은 검색어로 쓰지 않는다(상장명 엔씨소프트로)."""
    names = [ev.corp_name, *NAME_VARIANTS.get(ev.stock_code, {}).get("query", ())]
    out = [n for n in names if n and not (n == ev.corp_name and n.isascii() and len(n) < 3)]
    return list(dict.fromkeys(out))


def mention_names(ev: Event) -> list[str]:
    return list(dict.fromkeys([ev.corp_name, *query_names(ev),
                               *NAME_VARIANTS.get(ev.stock_code, {}).get("mention", ())]))


def mentions(text: str, names: Sequence[str]) -> bool:
    """기사에 기업이 나오는가. 짧은 영문 표기(KAI, HMM, NC)는 앞뒤가 영문자가 아닐 때만."""
    flat = re.sub(r"\s+", "", text or "").lower()
    for n in names:
        if _is_short_ascii(n):
            if re.search(rf"(?<![A-Za-z]){re.escape(n.replace(' ', ''))}(?![A-Za-z])", text or ""):
                return True
        elif n.replace(" ", "").lower() in flat:
            return True
    return False


def _contract_keyword(name: str | None) -> str | None:
    """'LNG운반선 2척' → 'LNG운반선 2척', '[P3] 초고압 변압기 공급' → 'P3 초고압'. 앞의 일반어가 아닌 두 낱말."""
    tokens = [t for t in re.sub(r"[\[\]()<>「」『』\"',·ㆍ]", " ", name or "").split()
              if t not in _GENERIC_NAME_TOKENS]
    kw = " ".join(tokens[:2])
    return kw if len(kw) >= 2 else None


@dataclass(frozen=True)
class SearchRequest:
    query: str
    stock_code: str
    start: int = 1
    sort: str = "sim"
    display: int = DISPLAY

    @property
    def key(self) -> str:
        return json.dumps([self.query, self.display, self.start, self.sort], ensure_ascii=False)


def live_candidates(events: Sequence[Event]) -> list[Event]:
    return [e for e in events if e.start_date >= LIVE_START]


def plan_requests(events: Sequence[Event]) -> list[SearchRequest]:
    """live 후보 사건(최초 공시일 2026-01-01 이후)의 NAVER 검색 요청. 응답과 무관하게 사건만으로 정해진다.

    - 기업 단위: 이름 변형 × 일반 키워드(공급계약, 수주) × 정확도순 1~10쪽
    - 공시 단위: 이름 변형 × (상대방, 금액 'N억'/'N조M억', 계약명 앞 두 낱말) 1쪽
    NAVER 검색에는 날짜 필터가 없어서, 공시일 근처 기사는 구체 키워드로 정확도순 상위에 올려야 잡힌다.
    """
    out: dict[str, SearchRequest] = {}

    def add(req: SearchRequest) -> None:
        out.setdefault(req.key, req)

    cands = sorted(live_candidates(events), key=lambda e: (e.start_date, e.event_id))
    for ev in cands:
        for name in query_names(ev):
            for kw in GENERIC_KEYWORDS:
                for page in range(GENERIC_PAGES):
                    add(SearchRequest(f"{name} {kw}", ev.stock_code, start=1 + page * DISPLAY))
    for ev in cands:
        for d in ev.disclosures:
            kws = [_counterparty_keyword(d.counterparty), *_amount_keywords(d.amount_krw),
                   _contract_keyword(d.contract_name)]
            for name in query_names(ev):
                for kw in kws:
                    if kw:
                        add(SearchRequest(f"{name} {kw}", ev.stock_code))
    return list(out.values())


# ---------- 원 응답 캐시 ----------

CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS raw_responses(
  key TEXT PRIMARY KEY,      -- [query, display, start, sort] JSON
  query TEXT NOT NULL, display INT, start INT, sort TEXT,
  status INT NOT NULL,       -- HTTP 상태(200, 또는 질의 오류 400)
  body TEXT NOT NULL,        -- 원 응답 JSON 그대로
  fetched_at TEXT NOT NULL   -- UTC ISO
);
"""


def _cache(news_db: Path) -> sqlite3.Connection:
    news_db = Path(news_db)
    news_db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(news_db)
    con.executescript(CACHE_SCHEMA)
    return con


def fetch_requests(requests: Sequence[SearchRequest], news_db: Path, *, client=None, send: bool = False,
                   delay: float = 0.12, backoff: float = 2.0, retries: int = 5) -> dict:
    """캐시에 없는 요청만 NAVER API HUB 에 보낸다. send=False 면 세기만 한다(dry-run).

    응답은 받자마자 한 건씩 커밋한다(중간에 끊겨도 다시 돌리면 이어서 받는다).
    429(호출 한도)는 backoff·2^n 초 쉬고 다시 시도, 질의 오류(400 SE..)는 상태와 함께 저장해 빈 결과로 본다.
    """
    con = _cache(news_db)
    have = {r[0] for r in con.execute("select key from raw_responses")}
    todo = [r for r in requests if r.key not in have]
    stats = {"planned": len(requests), "cached": len(requests) - len(todo), "to_send": len(todo), "sent": 0}
    if not send or not todo:
        con.close()
        return stats
    if client is None:
        from xcheck.news_api import NaverHubNewsClient
        client = NaverHubNewsClient.from_env()
    try:
        for i, req in enumerate(todo):
            if i and delay:
                time.sleep(delay)
            for attempt in range(retries + 1):
                try:
                    status, body = 200, client.search_raw(req.query, display=req.display, start=req.start,
                                                          sort=req.sort)
                    break
                except NaverHubError as e:
                    if e.status == 429 and attempt < retries:
                        time.sleep(backoff * (2 ** attempt))
                        continue
                    if e.status == 400:
                        status, body = 400, {"errorCode": e.code, "errorMessage": str(e)}
                        break
                    raise
            con.execute("insert or replace into raw_responses values (?,?,?,?,?,?,?,?)",
                        (req.key, req.query, req.display, req.start, req.sort, status,
                         json.dumps(body, ensure_ascii=False),
                         datetime.now(timezone.utc).isoformat(timespec="seconds")))
            con.commit()
            stats["sent"] += 1
    finally:
        con.close()
    stats["to_send"] = 0
    return stats


# ---------- 원 응답 → news 표(02 와 같은 모양) → 사건 ----------

class LiveCacheMissing(RuntimeError):
    """계획한 검색 요청 중 캐시에 없는 것이 있다(먼저 `xcheck dataset live-build --send`)."""


NEWS_SCHEMA = """
DROP TABLE IF EXISTS news;
CREATE TABLE news(
  url TEXT NOT NULL,             -- originallink, 없으면 네이버 link
  stock_code TEXT NOT NULL,      -- 검색한 기업(6자리)
  company TEXT,
  title TEXT,                    -- 태그·엔티티를 벗긴 제목
  published_at TEXT NOT NULL,    -- KST ISO8601 (pubDate 를 KST 로)
  published_date TEXT NOT NULL,  -- KST 날짜
  sentences TEXT,                -- = NAVER description (02 의 기업 문장 자리)
  context TEXT,                  -- 없음(본문을 긁지 않는다)
  link TEXT, originallink TEXT,
  query TEXT,                    -- 이 기사를 처음 찾은 검색어(계획 순서 기준)
  PRIMARY KEY (url, stock_code)
);
CREATE INDEX ix_news_stock_date ON news(stock_code, published_date);
"""


def index_responses(events: Sequence[Event], news_db: Path, *,
                    requests: Sequence[SearchRequest] | None = None) -> int:
    """캐시된 원 응답을 02 와 같은 모양의 news 표로 다시 만든다(네트워크 없음). 넣은 행 수를 돌려준다.

    기사 제목·description 에 그 기업 이름(표기 변형 포함)이 있는 결과만 넣는다. 같은 URL 은 계획 순서상
    처음 찾은 검색어로 남긴다. 계획한 요청이 하나라도 캐시에 없으면 LiveCacheMissing.
    requests 를 주면 plan_requests(events) 대신 그 목록을 쓴다(웹 자동 갱신의 최신순 질의 추가용).
    """
    from xcheck.news_api import parse_naver_items

    reqs = list(requests) if requests is not None else plan_requests(events)
    con = _cache(news_db)
    bodies = {k: (s, b) for k, s, b in con.execute("select key, status, body from raw_responses")}
    missing = [r for r in reqs if r.key not in bodies]
    if missing:
        con.close()
        raise LiveCacheMissing(f"캐시에 없는 검색 요청 {len(missing)}건(예: {missing[0].query!r}). "
                               f"먼저 `xcheck dataset live-build --send`.")
    company = {}
    for ev in live_candidates(events):
        company.setdefault(ev.stock_code, ev)
    con.executescript(NEWS_SCHEMA)
    n = 0
    for req in reqs:
        status, body = bodies[req.key]
        if status != 200:
            continue
        ev = company[req.stock_code]
        names = mention_names(ev)
        for it in parse_naver_items(json.loads(body)):
            if not mentions(f"{it.title} {it.description}", names):
                continue
            kst = it.published_at.isoformat()
            cur = con.execute("insert or ignore into news values (?,?,?,?,?,?,?,?,?,?,?)",
                              (it.url, ev.stock_code, ev.corp_name, it.title, kst, kst[:10], it.description,
                               None, it.link, it.originallink, req.query))
            n += cur.rowcount
    con.commit()
    con.close()
    return n


_AMOUNT_SPAN = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:조\s*(?:\d[\d,]*\s*[천백십]?\s*)?억?|[천백십]?\s*억)"
                          r"(?:\s*원)?(?:대|\s*이상|\s*넘는)?")
_TITLE_KEY = re.compile(r"[^0-9a-z가-힣]")


def mentions_contract(text: str, disclosures) -> bool:
    """기사(제목 + description)가 이 계약을 가리키는가: 공시 금액과 표기 정밀도 안에서 같은 금액
    (verify.amounts 규칙, 가이드 v2 반올림·절사)이나 공시 상대방 이름이 나온다. NAVER 는 여러 매체가 같은 기업의 다른 수주·주가 기사를 쏟아내서, 02 의 계약 키워드만으로는
    이 계약 기사와 구분되지 않는다."""
    from xcheck.verify.amounts import parse_amount

    flat = re.sub(r"\s+", "", text or "")
    found = [a for m in _AMOUNT_SPAN.finditer(text or "") if (a := parse_amount(m.group(0)))]
    for d in disclosures:
        if d.amount_krw and any(a.matches(d.amount_krw) for a in found):
            return True
        cp = _counterparty_keyword(d.counterparty)
        if cp and cp.replace(" ", "") in flat:
            return True
    return False


def select_articles(ev: Event) -> list:
    """02 연결 기사 중 live 에 쓸 것: 이 계약을 언급하고(mentions_contract), 기준 공시일(기사 날짜 이전 가장 가까운
    사건 공시일)마다 제목이 다른 앞선 MAX_ARTICLES_PER_FILING_DAY 건. 매경 데이터의 사건당 기사(약 2.9)와 규모를 맞춘다."""
    days = sorted({d.rcept_dt for d in ev.disclosures})
    kept, per_day, titles = [], {}, set()
    for a in sorted(ev.articles, key=lambda a: (a.published_at, a.url)):
        ymd = a.published_at[:10].replace("-", "")
        anchor = max((d for d in days if d <= ymd), default=None)
        if anchor is None:
            continue
        shown = [d for d in ev.disclosures if d.rcept_dt <= ymd]
        if not mentions_contract(f"{a.title or ''} {a.sentences or ''}", shown):
            continue
        key = _TITLE_KEY.sub("", (a.title or "").lower())
        if key in titles or per_day.get(anchor, 0) >= MAX_ARTICLES_PER_FILING_DAY:
            continue
        titles.add(key)
        per_day[anchor] = per_day.get(anchor, 0) + 1
        kept.append(a)
    return kept


def build_live(*, dart_db: Path, news_db: Path, selection: Sequence[Sequence[str]] | None = None):
    """합친 DART DB + news 표 → 사건(02 묶기) + 기사(02 연결: 같은 종목, 공시일 0~+3일 KST, 계약 키워드,
    한 기사는 가장 가까운 앞 공시의 사건 하나에만) → live 선별(select_articles).
    최초 공시일 2026-01-01 이후이고 선별 뒤 기사가 남은 사건 = live. 규칙별 기사 수는 links 에 news_* 로 남긴다.

    selection([(사건 ID, url), ...]) 을 주면 select_articles 대신 그 목록의 기사만 남긴다(동결 manifest 의 선별 목록).
    선별 규칙이 엔진 금액 파서(verify.amounts)를 공유하므로, 동결 뒤 파서가 바뀌어도 분할이 바뀌지 않게 하는 장치다."""
    from . import Dataset
    from .events import attach_news, group_events

    pinned = None if selection is None else {(e, u) for e, u in selection}
    events, links = group_events(dart_db)
    attach_news(events, news_db)
    for ev in events:
        if ev.start_date < LIVE_START:
            ev.split = None
            continue
        links["news_02_rule"] += len(ev.articles)
        if pinned is None:
            ev.articles = select_articles(ev)
        else:
            ev.articles = [a for a in ev.articles if (ev.event_id, a.url) in pinned]
        links["news_selected"] += len(ev.articles)
        ev.split = LIVE if ev.articles else None
    return Dataset(events, links)


LIVE_MANIFEST_PATH = ROOT / "splits" / "live_manifest.json"  # 학습·dev·테스트 manifest 와 따로 커밋해 동결


def live_rules() -> dict:
    from . import RULES

    variants = json.dumps(NAME_VARIANTS, ensure_ascii=False, sort_keys=True)
    return {"start_from": LIVE_START, "news_window_days": NEWS_WINDOW_DAYS, "keywords": list(KEYWORDS),
            "grouping": RULES["grouping"], "news_source": "naver_api_hub", "article_text": "title+description",
            "query_rules": QUERY_RULES, "generic_keywords": list(GENERIC_KEYWORDS), "generic_pages": GENERIC_PAGES,
            "select": {"mentions_contract": "amount_round_equiv|counterparty",
                       "max_articles_per_filing_day": MAX_ARTICLES_PER_FILING_DAY, "dedupe": "title"},
            "name_variants_sha256": hashlib.sha256(variants.encode("utf-8")).hexdigest()}


def check_no_overlap(events: Sequence[Event], main_manifest_path: Path) -> None:
    """live 사건이 학습·dev·테스트 manifest 의 사건과 겹치면 ManifestError. 사건 ID 와 공시 접수번호 둘 다 본다."""
    from .manifest import ManifestError

    path = Path(main_manifest_path)
    if not path.exists():
        return
    m = json.loads(path.read_text(encoding="utf-8"))
    main_ids = set().union(*(s.get("events", []) for s in m.get("splits", {}).values()))
    ours = {ev.event_id for ev in events} | {f"EV{d.rcept_no}" for ev in events for d in ev.disclosures}
    both = sorted(ours & main_ids)
    if both:
        raise ManifestError(f"live 사건이 학습·dev·테스트 분할({path})과 겹친다: {', '.join(both[:5])}")


def selection_of(events: Sequence[Event]) -> list[list[str]]:
    """live 기사 선별 결과 [[사건 ID, url], ...](정렬). manifest 에 고정해 load 가 그대로 따른다."""
    return [list(x) for x in sorted({(ev.event_id, a.url) for ev in events for a in ev.articles})]


def _with_selection(manifest: dict, selection: list[list[str]]) -> dict:
    from .manifest import _sha

    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    body["version"] = 2
    body["splits"] = {**body["splits"], LIVE: {**body["splits"][LIVE], "selection": selection}}
    body["manifest_sha256"] = _sha(body)
    return body


def freeze_live_manifest(ds, path: Path = LIVE_MANIFEST_PATH, *,
                         main_manifest_path: Path | None = None) -> Path:
    """live 분할(사건 ID + SHA-256 + 기사 선별 목록)을 동결한다. 겹침이 있거나 이미 다른 내용으로 동결돼 있으면
    ManifestError. 선별 목록(splits.live.selection)이 있으면 load_live 는 선별 규칙을 다시 돌리지 않고 그 목록을 쓴다."""
    from . import MANIFEST_PATH
    from .manifest import build_manifest, write_frozen

    check_no_overlap(ds.split(LIVE), main_manifest_path or MANIFEST_PATH)
    m = build_manifest(ds, live_rules(), splits=(LIVE,))
    return write_frozen(_with_selection(m, selection_of(ds.split(LIVE))), path)


def pin_live_selection(selection: Sequence[Sequence[str]], *, dart_db: Path, news_db: Path,
                       manifest_path: Path = LIVE_MANIFEST_PATH) -> Path:
    """선별 목록이 없는 예전 live manifest 에 선별 목록을 고정한다(ticket 19 복구).

    목록으로 다시 만든 live 분할의 사건 ID 해시·사건 내용(공시·기사) 해시가 동결본과 **같을 때만** 쓴다 —
    동결 당시 기사 집합을 그대로 적어 넣는 것이지 분할을 바꾸는 것이 아니다. 다르면 ManifestError, 파일은 그대로.
    이미 목록이 있으면 같은 목록일 때만 통과(아무것도 안 씀)."""
    from .manifest import ManifestError, build_manifest, check_against, read_verified

    path = Path(manifest_path)
    frozen = read_verified(path, splits=(LIVE,))
    want = [list(x) for x in sorted({(e, u) for e, u in selection})]
    have = frozen["splits"][LIVE].get("selection")
    if have is not None:
        if have != want:
            raise ManifestError(f"{path} 에는 이미 다른 선별 목록이 동결돼 있다")
        return path
    ds = build_live(dart_db=dart_db, news_db=news_db, selection=want)
    rebuilt = build_manifest(ds, live_rules(), splits=(LIVE,))
    try:
        check_against(frozen, rebuilt, path, splits=(LIVE,))
    except ManifestError as e:
        raise ManifestError(f"고정하려는 기사 목록({len(want)}건)이 동결 당시 live 분할과 다르다: {e}") from e
    if selection_of(ds.split(LIVE)) != want:
        raise ManifestError(f"고정하려는 기사 목록에 live 사건에 붙지 않는 기사가 있다(동결본과 다름): {path}")
    path.write_text(json.dumps(_with_selection(frozen, want), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return path


def load_live(*, dart_db: Path, news_db: Path, manifest_path: Path = LIVE_MANIFEST_PATH,
              main_manifest_path: Path | None = None) -> list[Event]:
    """load_split("live") 의 본체. 다시 만든 live 분할이 동결본과 같고 학습·dev·테스트와 겹치지 않을 때만.
    manifest 에 선별 목록이 있으면 선별 규칙(select_articles) 대신 그 목록을 따른다."""
    from . import MANIFEST_PATH
    from .manifest import build_manifest, check_against, read_verified

    frozen = read_verified(manifest_path, splits=(LIVE,))
    ds = build_live(dart_db=dart_db, news_db=news_db, selection=frozen["splits"][LIVE].get("selection"))
    check_against(frozen, build_manifest(ds, live_rules(), splits=(LIVE,)), manifest_path, splits=(LIVE,))
    events = sorted(ds.split(LIVE), key=lambda e: e.event_id)
    check_no_overlap(events, main_manifest_path or MANIFEST_PATH)
    return events


def default_paths() -> dict:
    """live 분할 기본 경로(config 를 부를 때 읽는다). OpenDART 수집본 두 개는 티켓 10 결과."""
    from xcheck import config

    live_dir = config.DATA_DIR / "live"
    return {"main_db": config.DART_DB,
            "extra_dbs": [config.DATA_DIR / "dart_gap_2026q2" / "dart_live.sqlite",
                          config.DATA_DIR / "dart_live.sqlite"],
            "dart_db": live_dir / "dart_2026.sqlite", "news_db": live_dir / "naver_news.sqlite",
            "manifest_path": LIVE_MANIFEST_PATH}


def _dist(xs: list[int]) -> dict:
    if not xs:
        return {"n": 0}
    xs = sorted(xs)
    q = lambda p: xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))]  # noqa: E731
    return {"n": len(xs), "min": xs[0], "p10": q(0.1), "p25": q(0.25), "median": q(0.5), "p75": q(0.75),
            "p90": q(0.9), "max": xs[-1], "mean": round(sum(xs) / len(xs), 1)}


def summarize_live(ds) -> dict:
    """live 분할 요약: 사건·기사 수, 사건당 기사, 기업, 기간, 제목·설명 길이 분포, 월별 기사 연결 비율."""
    from collections import Counter

    cands = live_candidates(ds.events)
    live = ds.split(LIVE)
    arts = [a for e in live for a in e.articles]
    by_month: dict[str, list[int]] = {}
    for e in cands:
        m = f"{e.start_date[:4]}-{e.start_date[4:6]}"
        by_month.setdefault(m, [0, 0])
        by_month[m][0] += 1
        by_month[m][1] += bool(e.articles)
    hosts = Counter(re.sub(r"^https?://(www\.)?", "", a.url).split("/")[0] for a in arts)
    return {
        "candidates": len(cands), "events": len(live), "articles": len(arts),
        "articles_02_rule": ds.links.get("news_02_rule", 0),
        "disclosures": sum(len(e.disclosures) for e in live),
        "articles_per_event": _dist([len(e.articles) for e in live]),
        "companies": len({e.stock_code for e in live}), "companies_candidates": len({e.stock_code for e in cands}),
        "companies_without_articles": sorted({e.corp_name for e in cands} - {e.corp_name for e in live}),
        "event_start_range": [min((e.start_date for e in live), default=None),
                              max((e.start_date for e in live), default=None)],
        "article_date_range": [min((a.published_at[:10] for a in arts), default=None),
                               max((a.published_at[:10] for a in arts), default=None)],
        "title_chars": _dist([len(a.title or "") for a in arts]),
        "description_chars": _dist([len(a.sentences or "") for a in arts]),
        "text_chars": _dist([len(a.title or "") + len(a.sentences or "") for a in arts]),
        "by_month": {m: {"candidates": c, "with_articles": w} for m, (c, w) in sorted(by_month.items())},
        "top_hosts": hosts.most_common(10), "hosts": len(hosts),
    }


def summary_lines(s: dict) -> list[str]:
    d, t = s["description_chars"], s["title_chars"]
    ape = s["articles_per_event"]
    lines = [f"live 사건 {s['events']} / 후보 {s['candidates']} · 기사 {s['articles']} · 공시 {s['disclosures']}"
             f" · 기업 {s['companies']}/{s['companies_candidates']}"
             f" (02 규칙 연결 {s['articles_02_rule']} → 계약 언급·공시일당 {MAX_ARTICLES_PER_FILING_DAY}건 선별)",
             f"사건 최초 공시일 {s['event_start_range'][0]} ~ {s['event_start_range'][1]}, "
             f"기사 {s['article_date_range'][0]} ~ {s['article_date_range'][1]}"]
    if ape.get("n"):
        lines.append(f"사건당 기사: 중앙 {ape['median']} · 평균 {ape['mean']} · 최대 {ape['max']}")
        lines.append(f"설명 길이(자): 최소 {d['min']} · p25 {d['p25']} · 중앙 {d['median']} · p75 {d['p75']}"
                     f" · 최대 {d['max']}; 제목 중앙 {t['median']}자")
    lines.append("월별(후보 → 기사 있음): " + ", ".join(
        f"{m} {v['candidates']}→{v['with_articles']}" for m, v in s["by_month"].items()))
    if s["companies_without_articles"]:
        lines.append("기사 0건 기업: " + ", ".join(s["companies_without_articles"]))
    return lines


def write_live_articles(ds, news_db: Path) -> int:
    """live 사건에 붙은 기사를 live_articles 표로 남긴다(사람이 보거나 다른 도구가 읽는 용도)."""
    con = sqlite3.connect(news_db)
    con.executescript("""
DROP TABLE IF EXISTS live_articles;
CREATE TABLE live_articles(event_id TEXT, url TEXT, stock_code TEXT, link TEXT, originallink TEXT, title TEXT,
  description TEXT, published_at TEXT, query TEXT, PRIMARY KEY (event_id, url));
""")
    rows = [(ev.event_id, a.url, a.stock_code) for ev in ds.split(LIVE) for a in ev.articles]
    con.executemany("insert into live_articles select ?, n.url, n.stock_code, n.link, n.originallink, n.title,"
                    " n.sentences, n.published_at, n.query from news n where n.url=? and n.stock_code=?", rows)
    con.commit()
    con.close()
    return len(rows)


def _schema(con: sqlite3.Connection, schema: str, name: str) -> str | None:
    row = con.execute(f"select sql from {schema}.sqlite_master where name=?", (name,)).fetchone()
    return row[0] if row else None


def build_live_dart_db(main_db: Path, extra_dbs: Sequence[Path], out: Path) -> dict:
    """원 DB 와 OpenDART 수집본의 공급계약 공시(체결·정정·해지)를 한 DB 로 합친다. 원본은 읽기만 한다.

    같은 접수번호가 여러 소스에 있으면 앞 소스(원 DB → 4~6월 → 6월~)의 행만 쓴다.
    기업 표(companies)와 해지 체인(contract_chain)은 원 DB 에서 가져온다. 소스별로 새로 넣은 공시 수를 돌려준다.
    """
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(f"file:{tmp.resolve()}", uri=True)
    con.execute("attach database ? as src", (f"file:{Path(main_db).resolve()}?mode=ro",))
    for name in ("companies", *_TABLES, "contract_chain"):
        sql = _schema(con, "src", name)
        if sql:
            con.execute(sql)
    if not _schema(con, "main", "contract_chain"):
        con.execute("CREATE TABLE contract_chain(termination_rcept_no TEXT PRIMARY KEY, corp_code TEXT,"
                    " signing_rcept_no TEXT, ref_acptno TEXT, contract_start_date TEXT, counterparty TEXT,"
                    " resolution TEXT)")
    con.execute(_schema(con, "src", "contract_events"))
    con.execute("insert into companies select * from src.companies")
    if _schema(con, "src", "contract_chain"):
        con.execute("insert into contract_chain select * from src.contract_chain")
    con.commit()
    con.execute("detach database src")

    added = {}
    for path in (main_db, *extra_dbs):
        con.execute("attach database ? as src", (f"file:{Path(path).resolve()}?mode=ro",))
        con.execute("create temp table new_nos as select rcept_no from src.contract_events"
                    " where rcept_no not in (select rcept_no from main.documents)")
        for t in _TABLES:
            cols = [r[1] for r in con.execute(f"pragma main.table_info({t})")]
            have = {r[1] for r in con.execute(f"pragma src.table_info({t})")}
            sel = ", ".join(c if c in have else "NULL" for c in cols)
            con.execute(f"insert into main.{t} ({', '.join(cols)}) select {sel} from src.{t}"
                        f" where rcept_no in (select rcept_no from temp.new_nos)")
        added[str(path)] = con.execute("select count(*) from temp.new_nos").fetchone()[0]
        con.execute("drop table temp.new_nos")
        con.commit()
        con.execute("detach database src")
    con.execute("CREATE INDEX IF NOT EXISTS ix_doc_corp ON documents(corp_code, rcept_dt)")
    con.execute("CREATE INDEX IF NOT EXISTS ix_ex_doc ON exchange_fields(rcept_no)")
    con.execute("CREATE INDEX IF NOT EXISTS ix_corr_doc ON correction_items(rcept_no)")
    con.commit()
    con.close()
    tmp.replace(out)
    return added

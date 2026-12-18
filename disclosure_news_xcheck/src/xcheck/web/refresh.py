"""웹 화면 자동 갱신: 새 공급계약 공시(OpenDART) → 관련 기사(NAVER API HUB) → Claude Opus 판정 → 화면 데이터에 덧붙임.

동결된 live 분할(평가용)은 건드리지 않는다. 화면용 데이터 파일(DATA_DIR/live/*.sqlite, labels/live.run1.jsonl)에
**새 것만 덧붙이는** 방식이다. 이미 판정한 기사(URL)는 다시 판정하지 않는다.

한 번 갱신(refresh_once)
1. DART   DB 의 마지막 2026 공시일 - 3일 ~ 오늘(KST), 기존 70개사 공급계약 공시를 받아 dart_2026.sqlite 에 없는 접수번호만 넣는다.
2. 사건   02 묶기 규칙(group_events)으로 다시 묶고, 최근 공시(since 이후)가 있는 2026 사건만 대상으로 한다.
3. 기사   대상 사건의 live 검색 계획(plan_requests) + 기업별 최신순 1쪽을 이번 실행 전용 캐시에 받아,
          02 연결 규칙(attach_news) → live 선별(select_articles, 공시일당 3건)을 그대로 쓴다. 판정한 URL 은 뺀다.
4. 판정   label.judge 와 같은 프롬프트·모델(claude-opus-5-5)로 1회 판정. 한 번에 max_calls 회까지.
5. 기록   live_articles 표와 라벨 jsonl 에 덧붙이고, 결과를 refresh_state.json 에 남긴다.

키가 없는 단계는 건너뛰고 그 사실을 상태에 남긴다(DART_API_KEY, NAVER_HUB_CLIENT_ID/SECRET, ANTHROPIC_API_KEY).
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import threading
import time
import traceback
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

KST = timezone(timedelta(hours=9))
DART_OVERLAP_DAYS = 3       # 마지막 공시일보다 며칠 앞에서부터 다시 받나(늦게 올라온 정정 대비)
RECENT_DAYS = 10            # 이 기간 안에 공시가 있는 사건의 기사를 다시 찾는다(기사 창 0~+3일 + 여유)
MAX_BACK_DAYS = 45          # 오래 멈췄다 다시 돌 때 따라잡는 최대 기간
MAX_CALLS = 60              # 한 번 갱신에서 judge 호출 상한(호출당 약 $0.05~0.1)
HISTORY = 30
NAVER_DELAY = 0.12          # NAVER 호출 사이 쉬는 초(호출 한도 보호)


def now_kst() -> datetime:
    return datetime.now(KST)


def _ymd(d: date) -> str:
    return d.strftime("%Y%m%d")


def _date(ymd: str) -> date:
    return date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))


@dataclass
class Paths:
    data_dir: Path

    @property
    def dart_db(self) -> Path:
        return self.data_dir / "live" / "dart_2026.sqlite"

    @property
    def news_db(self) -> Path:
        return self.data_dir / "live" / "naver_news.sqlite"

    @property
    def labels(self) -> Path:
        return self.data_dir / "labels" / "live.run1.jsonl"

    @property
    def state(self) -> Path:
        return self.data_dir / "live" / "refresh_state.json"

    @property
    def work(self) -> Path:
        return self.data_dir / "live" / "refresh_work"


def seed_state(seed_dir: Path, data_dir: Path) -> list[str]:
    """영구 볼륨(data_dir)이 비어 있으면 이미지에 든 초기 데이터(seed_dir)를 복사한다. 있는 파일은 덮지 않는다."""
    seed_dir, data_dir = Path(seed_dir), Path(data_dir)
    copied = []
    if not seed_dir.is_dir() or seed_dir.resolve() == data_dir.resolve():
        return copied
    for src in sorted(seed_dir.rglob("*")):
        if not src.is_file():
            continue
        dst = data_dir / src.relative_to(seed_dir)
        if dst.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied.append(str(src.relative_to(seed_dir)))
    return copied


# ---------- 1. DART ----------

def last_filing_date(dart_db: Path) -> str:
    with closing(sqlite3.connect(f"file:{dart_db}?mode=ro", uri=True)) as con:
        row = con.execute("select max(rcept_dt) from contract_events where rcept_dt >= '20260101'").fetchone()
    return row[0] or "20260101"


def merge_new_filings(dart_db: Path, fetched_db: Path) -> list[str]:
    """fetched_db(OpenDART 수집본, 같은 표)의 공급계약 공시 중 dart_db 에 없는 접수번호만 넣는다."""
    from xcheck.dataset.live import _TABLES

    with closing(sqlite3.connect(f"file:{Path(dart_db).resolve()}", uri=True)) as con:
        con.execute("attach database ? as src", (f"file:{Path(fetched_db).resolve()}?mode=ro",))
        new = [r[0] for r in con.execute(
            "select rcept_no from src.contract_events where rcept_no not in (select rcept_no from main.documents)"
            " order by rcept_no")]
        if new:
            q = ",".join("?" * len(new))
            for t in _TABLES:
                cols = [r[1] for r in con.execute(f"pragma main.table_info({t})")]
                have = {r[1] for r in con.execute(f"pragma src.table_info({t})")}
                sel = ", ".join(c if c in have else "NULL" for c in cols)
                con.execute(f"insert into main.{t} ({', '.join(cols)}) select {sel} from src.{t}"
                            f" where rcept_no in ({q})", new)
        con.commit()
        con.execute("detach database src")
    return new


def update_dart(paths: Paths, today: date, client) -> dict:
    from xcheck.dart_api.contracts import fetch_contracts

    last = last_filing_date(paths.dart_db)
    start = _date(last) - timedelta(days=DART_OVERLAP_DAYS)
    with closing(sqlite3.connect(f"file:{paths.dart_db}?mode=ro", uri=True)) as con:
        corps = [r[0] for r in con.execute("select corp_code from companies order by corp_code")]
    store = paths.work / "dart_fetch.sqlite"
    store.unlink(missing_ok=True)
    filings = fetch_contracts(client, corps, _ymd(start), _ymd(today), store_path=store,
                              raw_dir=paths.data_dir / "dart_raw")
    new = merge_new_filings(paths.dart_db, store)
    return {"window": [start.isoformat(), today.isoformat()], "companies": len(corps), "api_calls": client.calls,
            "fetched": len(filings), "new_filings": new, "last_before": last}


# ---------- 2~3. 사건 · 기사 ----------

def labeled_urls(labels_path: Path) -> set[str]:
    if not labels_path.exists():
        return set()
    with labels_path.open(encoding="utf-8") as f:
        return {json.loads(line)["url"] for line in f if line.strip()}


def last_labeled_date(labels_path: Path) -> date | None:
    """판정한 기사의 가장 늦은 기준일. 기사 단계가 실패했던 기간을 다음 실행이 따라잡는 기준이다."""
    if not labels_path.exists():
        return None
    with labels_path.open(encoding="utf-8") as f:
        days = [json.loads(line)["as_of"] for line in f if line.strip()]
    return date.fromisoformat(max(days)) if days else None


def news_since(labels_path: Path, today: date) -> date:
    """기사를 다시 찾을 사건의 공시 시작일: 마지막 판정 기사 3일 전과 오늘-RECENT_DAYS 중 이른 날(최대 MAX_BACK_DAYS)."""
    from xcheck.dataset.events import NEWS_WINDOW_DAYS

    recent = today - timedelta(days=RECENT_DAYS)
    last = last_labeled_date(labels_path)
    since = min(recent, last - timedelta(days=NEWS_WINDOW_DAYS)) if last else recent
    return max(since, today - timedelta(days=MAX_BACK_DAYS))


def target_events(dart_db: Path, since: str):
    """2026 사건 중 since(YYYYMMDD) 이후 공시가 하나라도 있는 것."""
    from xcheck.dataset.events import group_events
    from xcheck.dataset.live import LIVE_START

    events, _ = group_events(dart_db)
    return [e for e in events if e.start_date >= LIVE_START and any(d.rcept_dt >= since for d in e.disclosures)]


DATE_PAGES = 2               # 기업 단위 최신순 질의 쪽수(100건 × 2)


def refresh_requests(events):
    """갱신용 검색: live 계획의 공시 단위 구체 질의(상대방·금액·계약명) + 기업별 최신순 DATE_PAGES 쪽.
    live 계획의 기업 단위 정확도순 1~10쪽은 지난 기사가 차지해 새 기사를 잘 못 잡고 호출만 많아서 뺀다."""
    from xcheck.dataset.live import DISPLAY, GENERIC_KEYWORDS, SearchRequest, plan_requests, query_names

    generic = {f"{n} {kw}" for ev in events for n in query_names(ev) for kw in GENERIC_KEYWORDS}
    reqs = {r.key: r for r in plan_requests(events) if r.query not in generic}
    for ev in events:
        for name in query_names(ev):
            for kw in GENERIC_KEYWORDS:
                for page in range(DATE_PAGES):
                    r = SearchRequest(f"{name} {kw}", ev.stock_code, start=1 + page * DISPLAY, sort="date")
                    reqs.setdefault(r.key, r)
    return list(reqs.values())


def find_articles(paths: Paths, events, client, seen_urls: set[str]) -> tuple[list, dict]:
    """대상 사건에 새로 붙는 기사. 이번 실행 전용 캐시(work/news.sqlite)에 새로 받아 02 규칙 + live 선별."""
    from xcheck.dataset.events import attach_news
    from xcheck.dataset.live import fetch_requests, index_responses, select_articles

    cache = paths.work / "news.sqlite"
    cache.unlink(missing_ok=True)
    reqs = refresh_requests(events)
    stats = fetch_requests(reqs, cache, client=client, send=True, delay=NAVER_DELAY)
    indexed = index_responses(events, cache, requests=reqs)
    attach_news(events, cache)
    picked = []
    for ev in events:
        ev.articles = [a for a in select_articles(ev) if a.url not in seen_urls]
        ev.split = "live"
        if ev.articles:
            picked.append(ev)
    return picked, {"requests": len(reqs), "sent": stats["sent"], "indexed": indexed,
                    "new_articles": sum(len(e.articles) for e in picked)}


# ---------- 4~5. 판정 · 기록 ----------

def judge_and_store(paths: Paths, events, llm, max_calls: int = MAX_CALLS) -> dict:
    from xcheck.label.judge import ask, plan_calls

    calls = plan_calls(events, dart_db=paths.dart_db)
    calls.sort(key=lambda c: c.as_of, reverse=True)  # 상한을 넘으면 최근 기사부터
    skipped = max(0, len(calls) - max_calls)
    calls = calls[:max_calls]
    cache = paths.work / "news.sqlite"
    labeled, failed = [], []
    for call in calls:
        try:
            labeled += ask(call, llm)
        except Exception as e:  # 한 호출 실패가 나머지를 막지 않게
            failed.append(f"{call.event.event_id} {call.as_of}: {type(e).__name__}: {e}"[:300])
    if labeled:
        with closing(sqlite3.connect(f"file:{paths.news_db.resolve()}", uri=True)) as con:
            con.execute("attach database ? as w", (f"file:{cache.resolve()}?mode=ro",))
            con.execute("create table if not exists live_articles(event_id TEXT, url TEXT, stock_code TEXT, link TEXT,"
                        " originallink TEXT, title TEXT, description TEXT, published_at TEXT, query TEXT,"
                        " PRIMARY KEY (event_id, url))")
            stock = {e.event_id: e.stock_code for e in events}
            con.executemany(
                "insert or ignore into live_articles select ?, n.url, n.stock_code, n.link, n.originallink, n.title,"
                " n.sentences, n.published_at, n.query from w.news n where n.url=? and n.stock_code=?",
                [(la.event_id, la.url, stock[la.event_id]) for la in labeled])
            con.commit()
            con.execute("detach database w")
        paths.labels.parent.mkdir(parents=True, exist_ok=True)
        with paths.labels.open("a", encoding="utf-8") as f:
            for la in labeled:
                f.write(json.dumps(la.to_json(), ensure_ascii=False) + "\n")
    return {"calls": len(calls), "skipped_over_cap": skipped, "labeled_articles": len(labeled),
            "claims": sum(len(la.verdicts) for la in labeled), "failed": failed}


# ---------- 한 번 갱신 ----------

@dataclass
class Clients:
    """외부 클라이언트 생성기. 테스트에서 대역으로 바꾼다. None 을 돌려주면 그 단계를 건너뛴다."""
    dart: Callable[[], object | None]
    naver: Callable[[], object | None]
    llm: Callable[[], object | None]

    @classmethod
    def from_env(cls) -> "Clients":
        def dart():
            if not os.environ.get("DART_API_KEY"):
                return None
            from xcheck.dart_api.client import DartClient
            return DartClient(os.environ["DART_API_KEY"])

        def naver():
            if not (os.environ.get("NAVER_HUB_CLIENT_ID") and os.environ.get("NAVER_HUB_CLIENT_SECRET")):
                return None
            from xcheck.news_api import NaverHubNewsClient
            return NaverHubNewsClient.from_env()

        def llm():
            if not os.environ.get("ANTHROPIC_API_KEY"):
                return None
            from xcheck.llm import LLM
            return LLM.from_env()

        return cls(dart, naver, llm)


def refresh_once(data_dir: Path, *, clients: Clients | None = None, today: date | None = None,
                 max_calls: int = MAX_CALLS, since: date | None = None) -> dict:
    from xcheck.label.run import _log_cost, _size

    paths = Paths(Path(data_dir))
    paths.work.mkdir(parents=True, exist_ok=True)
    clients = clients or Clients.from_env()
    today = today or now_kst().date()
    res: dict = {"started_at": now_kst().isoformat(timespec="seconds"), "skipped": []}

    errors = res["errors"] = []
    dart = clients.dart()
    if dart is None:
        res["skipped"].append("DART: DART_API_KEY 없음")
    else:
        try:
            res["dart"] = update_dart(paths, today, dart)
        except Exception as e:  # 공시 수집이 실패해도 이미 있는 공시로 기사 찾기는 한다
            errors.append(f"DART: {type(e).__name__}: {e}"[:500])

    since = since or news_since(paths.labels, today)
    events = target_events(paths.dart_db, _ymd(since))
    res["events"] = {"since": since.isoformat(), "targets": len(events)}

    naver = clients.naver() if events else None
    if events and naver is None:
        res["skipped"].append("기사: NAVER_HUB_CLIENT_ID/SECRET 없음")
    picked = []
    if naver is not None:
        try:
            picked, res["news"] = find_articles(paths, events, naver, labeled_urls(paths.labels))
        except Exception as e:
            errors.append(f"기사: {type(e).__name__}: {e}"[:500])

    llm = clients.llm() if picked else None
    if picked and llm is None:
        res["skipped"].append("판정: ANTHROPIC_API_KEY 없음")
    if llm is not None:
        log_path = getattr(llm, "log_path", None)
        start = _size(log_path) if log_path else 0
        res["judge"] = judge_and_store(paths, picked, llm, max_calls=max_calls)
        if log_path:
            res["judge"]["cost_usd"] = round(_log_cost(log_path, start).get("cost_usd", 0.0), 4)
    if errors:
        res["error"] = " / ".join(errors)
    res["finished_at"] = now_kst().isoformat(timespec="seconds")
    return res


# ---------- 상태 · 스케줄 ----------

def read_state(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {"history": []}


def write_state(path: Path, result: dict) -> dict:
    st = read_state(path)
    st["last"] = result
    st["history"] = ([result] + st.get("history", []))[:HISTORY]
    if not result.get("error") and not result.get("skipped"):  # 키가 없어 건너뛴 실행은 성공으로 치지 않는다
        st["last_success_at"] = result.get("finished_at")
    tmp = Path(path).with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    return st


def parse_times(spec: str) -> list[tuple[int, int]]:
    out = []
    for part in (spec or "").split(","):
        part = part.strip()
        if part:
            h, _, m = part.partition(":")
            out.append((int(h), int(m or 0)))
    return sorted(out) or [(7, 30)]


def next_run(now: datetime, times: list[tuple[int, int]]) -> datetime:
    for day in range(0, 2):
        base = (now + timedelta(days=day)).replace(second=0, microsecond=0)
        for h, m in times:
            t = base.replace(hour=h, minute=m)
            if t > now:
                return t
    raise AssertionError("unreachable")


@dataclass
class Refresher:
    """서버 안 백그라운드 갱신기. 정해진 시각(KST)마다 refresh_once, 끝나면 on_done(화면 데이터 다시 읽기)."""
    data_dir: Path
    times: list[tuple[int, int]]
    on_done: Callable[[], None] = lambda: None
    clients: Clients | None = None
    max_calls: int = MAX_CALLS
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _running: bool = False
    _next: datetime | None = None

    @classmethod
    def from_env(cls, data_dir: Path, on_done: Callable[[], None]) -> "Refresher":
        return cls(Path(data_dir), parse_times(os.environ.get("XCHECK_REFRESH_TIMES", "07:30,18:30")), on_done,
                   max_calls=int(os.environ.get("XCHECK_REFRESH_MAX_CALLS", MAX_CALLS)))

    @property
    def state_path(self) -> Path:
        return Paths(self.data_dir).state

    def status(self) -> dict:
        st = read_state(self.state_path)
        return {"running": self._running, "next_run": self._next.isoformat(timespec="minutes") if self._next else None,
                "times_kst": [f"{h:02d}:{m:02d}" for h, m in self.times], "last": st.get("last"),
                "last_success_at": st.get("last_success_at")}

    def run(self) -> dict | None:
        """한 번 갱신. 이미 돌고 있으면 None."""
        if not self._lock.acquire(blocking=False):
            return None
        self._running = True
        try:
            try:
                res = refresh_once(self.data_dir, clients=self.clients, max_calls=self.max_calls)
            except Exception as e:
                res = {"finished_at": now_kst().isoformat(timespec="seconds"),
                       "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-2000:]}
            write_state(self.state_path, res)
            self.on_done()
            return res
        finally:
            self._running = False
            self._lock.release()

    def run_in_background(self) -> bool:
        if self._running:
            return False
        threading.Thread(target=self.run, name="xcheck-refresh-now", daemon=True).start()
        return True

    def _loop(self, startup_delay: float) -> None:
        last_ok = read_state(self.state_path).get("last_success_at")
        stale = not last_ok or now_kst() - datetime.fromisoformat(last_ok) > timedelta(hours=12)
        if stale:  # 배포 직후 한 번(마지막 성공이 12시간보다 오래됐을 때)
            time.sleep(startup_delay)
            self.run()
        while True:
            self._next = next_run(now_kst(), self.times)
            time.sleep(max(1.0, (self._next - now_kst()).total_seconds()))
            self.run()

    def start(self, startup_delay: float = 30.0) -> None:
        threading.Thread(target=self._loop, args=(startup_delay,), name="xcheck-refresh", daemon=True).start()

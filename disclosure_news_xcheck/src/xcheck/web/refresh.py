"""웹 화면 자동 갱신(하루 두 번): 새 공급계약 공시(OpenDART)를 공시 DB 에 합치고, 상장사 목록을 하루 1회 다시 받는다.

기사 검색(NAVER)과 판정(Opus judge)은 하지 않는다. 기사·판정은 기업 분석(xcheck.web.analyze)이 물을 때 한다.
동결된 live 분할(평가용)은 건드리지 않는다.

한 번 갱신(refresh_once)
1. DART      [자동 갱신이 마지막으로 다 받은 날 - 3일, 오늘(KST)], 기업 표(companies)의 기업마다 공급계약 공시를 받아
             dart_2026.sqlite 에 없는 접수번호만 넣는다(xcheck.dart_api.sync.fetch_company_filings).
             마지막으로 다 받은 날은 refresh_state.json 의 dart_fetched_through 에 둔다. DB 의 최대 접수일을 쓰지 않는 까닭:
             기업 분석의 즉석 수집이 한 기업의 최신 공시를 넣으면 다른 기업의 그 사이 공시를 건너뛰게 된다.
2. 상장사    상장사 목록(live/corp_list.json)이 오늘 받은 것이 아니면 다시 받는다(xcheck.dart_api.corp_codes).
3. 기록      결과를 refresh_state.json 에 남긴다(Refresher.run → write_state).

키가 없는 단계는 건너뛰고 그 사실을 상태에 남긴다(DART_API_KEY).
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

from xcheck.dart_api.sync import merge_new_filings  # noqa: F401 (예전 이름 유지: rf.merge_new_filings)

KST = timezone(timedelta(hours=9))
DART_OVERLAP_DAYS = 3       # 마지막 공시일보다 며칠 앞에서부터 다시 받나(늦게 올라온 정정 대비)
HISTORY = 30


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

    @property
    def corp_list(self) -> Path:
        """상장사 목록(OpenDART 기업 고유번호 목록 중 종목코드 있는 것). xcheck.dart_api.corp_codes"""
        return self.data_dir / "live" / "corp_list.json"

    @property
    def company_fetch(self) -> Path:
        """기업별 실시간 분석이 공시를 마지막으로 받은 날(기업마다). xcheck.web.analyze"""
        return self.data_dir / "live" / "company_fetch.sqlite"

    @property
    def analyses(self) -> Path:
        """기업마다 마지막으로 끝난 분석 결과(Analysis JSON, <종목코드>.json). 챗봇이 읽는다. xcheck.web.analyze"""
        return self.data_dir / "live" / "analyses"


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


def dart_fetched_through(paths: Paths) -> date | None:
    """자동 갱신이 기업 표 전체의 공시를 마지막으로 다 받은 날. 기록 키가 없던 상태 파일이면 마지막 성공 실행의 창 끝."""
    st = read_state(paths.state)
    if st.get("dart_fetched_through"):
        return date.fromisoformat(st["dart_fetched_through"])
    for run in st.get("history", []):
        window = (run.get("dart") or {}).get("window")
        if window:
            return date.fromisoformat(window[1])
    return None


def _set_dart_fetched_through(paths: Paths, day: date) -> None:
    st = read_state(paths.state)
    st["dart_fetched_through"] = day.isoformat()
    _write_json(paths.state, st)


def update_dart(paths: Paths, today: date, client) -> dict:
    """기업 표의 기업마다 [마지막으로 다 받은 날 - DART_OVERLAP_DAYS, 오늘] 공급계약 공시를 받아 합친다.
    기록이 없으면(첫 실행) DB 의 마지막 공시일을 기준으로 한다. 모든 기업을 받은 뒤에만 기록을 오늘로 옮긴다."""
    from xcheck.dart_api.sync import fetch_company_filings

    through = dart_fetched_through(paths)
    last = through.strftime("%Y%m%d") if through else last_filing_date(paths.dart_db)
    start = _date(last) - timedelta(days=DART_OVERLAP_DAYS)
    with closing(sqlite3.connect(f"file:{paths.dart_db}?mode=ro", uri=True)) as con:
        corps = [r[0] for r in con.execute("select corp_code from companies order by corp_code")]
    listed, new = 0, []
    for corp in corps:
        r = fetch_company_filings(client, paths.dart_db, corp, start, today, work_dir=paths.work,
                                  raw_dir=paths.data_dir / "dart_raw")
        listed += r.listed
        new += r.new_filings
    _set_dart_fetched_through(paths, today)
    return {"window": [start.isoformat(), today.isoformat()], "companies": len(corps), "api_calls": client.calls,
            "fetched": listed, "new_filings": sorted(new), "last_before": last}


def update_corp_list_daily(paths: Paths, now: datetime, client) -> dict:
    """상장사 목록이 오늘(KST) 받은 것이 아니면 다시 받는다. 기업 찾기는 검색마다 파일을 읽으므로 다음 검색부터 반영된다."""
    from xcheck.dart_api.corp_codes import load_corp_list, update_corp_list

    if paths.corp_list.exists():
        _, fetched_at = load_corp_list(paths.corp_list)
        if fetched_at and fetched_at[:10] >= now.date().isoformat():
            return {"skipped": "오늘 이미 받음"}
    return update_corp_list(client, paths.corp_list, now=now)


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


def refresh_once(data_dir: Path, *, clients: Clients | None = None, today: date | None = None) -> dict:
    """한 번 갱신: 공시 병합 + 상장사 목록(하루 1회). clients.naver / clients.llm 은 부르지 않는다."""
    paths = Paths(Path(data_dir))
    paths.work.mkdir(parents=True, exist_ok=True)
    clients = clients or Clients.from_env()
    now = now_kst()
    if today is not None:
        now = datetime.combine(today, now.timetz())
    today = now.date()
    res: dict = {"started_at": now_kst().isoformat(timespec="seconds"), "skipped": []}

    errors = res["errors"] = []
    dart = clients.dart()
    if dart is None:
        res["skipped"].append("DART: DART_API_KEY 없음")
    else:
        try:
            res["dart"] = update_dart(paths, today, dart)
        except Exception as e:  # 공시 수집이 실패해도 상장사 목록은 받는다
            errors.append(f"DART: {type(e).__name__}: {e}"[:500])
        try:
            res["corp_list"] = update_corp_list_daily(paths, now, dart)
        except Exception as e:
            errors.append(f"상장사 목록: {type(e).__name__}: {e}"[:500])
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
    _write_json(path, st)
    return st


def _write_json(path: Path, obj: dict) -> None:
    tmp = Path(path).with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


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
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _running: bool = False
    _next: datetime | None = None

    @classmethod
    def from_env(cls, data_dir: Path, on_done: Callable[[], None]) -> "Refresher":
        return cls(Path(data_dir), parse_times(os.environ.get("XCHECK_REFRESH_TIMES", "07:30,18:30")), on_done)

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
                res = refresh_once(self.data_dir, clients=self.clients)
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

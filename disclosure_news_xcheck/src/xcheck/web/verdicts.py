"""실시간 분석의 기사 판정: 튜닝한 엔진(xcheck.verify.engine.verify) + 영구 판정 캐시.

캐시(데이터 폴더 live/verdict_cache.sqlite, 볼륨이라 재배포해도 남는다)
- 키: (기사 URL, 종목코드, engine.ENGINE_VERSION). 값: 엔진 판정 목록(Verdict JSON), 기준일, 판정 시각, 비용(USD).
  한 기사가 두 회사를 다루면 회사마다 따로 판정한다(엔진은 종목코드의 공시로 판정). 표 이름은 engine_verdicts —
  종목코드가 없던 예전 표(verdicts)는 읽지 않는다(그 기사는 다음 질문 때 다시 판정).
- 엔진 버전 상수를 올리면 키가 달라져 다음 질문 때 다시 판정한다. 실패한 판정은 넣지 않는다(다음에 다시).
- 예전 Opus 라벨(labels/live.run1.jsonl)은 여기 넣지 않는다. 화면에서 출처를 붙여 합친다(티켓 06).

판정 순서: 캐시에 있는 기사를 먼저 꺼내고, 나머지는 최신 기사부터 하나씩 판정한다. 기사마다 allow(item)를
물어 False 면 판정하지 않고 생략으로 센다 — 티켓 04 비용 장부(질문당·하루 상한)가 들어갈 자리다.

기사별 판정(judgment) 하나 = 출처 하나:
  {source: "engine", source_label: "엔진", engine_version, status, verdicts, as_of, judged_at, cost_usd, cached, error?}
  status: cached(캐시) / judged(이번에 판정) / failed(오류, 캐시 안 함) / skipped(예산) / unjudged(LLM 키 없음)
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Callable

from xcheck.verify import engine
from xcheck.web.article_search import FoundArticle
from xcheck.web.live_data import dart_url
from xcheck.dart_api.redact import redact
from xcheck.web.cost_ledger import ENGINE_PURPOSES
from xcheck.timeutil import now_kst

SOURCE, SOURCE_LABEL = "engine", "엔진"
STATUSES = ("judged", "cached", "skipped", "failed", "unjudged")

Allow = Callable[[FoundArticle], bool]


def cache_path(data_dir: Path) -> Path:
    return Path(data_dir) / "live" / "verdict_cache.sqlite"


class VerdictCache:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._con()) as con:
            con.execute("create table if not exists engine_verdicts(url TEXT NOT NULL, stock_code TEXT NOT NULL,"
                        " engine_version TEXT NOT NULL, as_of TEXT NOT NULL, judged_at TEXT NOT NULL,"
                        " cost_usd REAL NOT NULL, verdicts TEXT NOT NULL, PRIMARY KEY (url, stock_code, engine_version))")
            con.commit()

    def _con(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=30)

    def get(self, url: str, stock_code: str, version: str) -> dict | None:
        with closing(self._con()) as con:
            row = con.execute("select as_of, judged_at, cost_usd, verdicts from engine_verdicts where url=? and"
                              " stock_code=? and engine_version=?", (url, stock_code, version)).fetchone()
        if row is None:
            return None
        return {"as_of": row[0], "judged_at": row[1], "cost_usd": row[2], "verdicts": json.loads(row[3])}

    def put(self, url: str, stock_code: str, version: str, *, as_of: str, judged_at: str, cost_usd: float,
            verdicts: list) -> None:
        with closing(self._con()) as con:
            con.execute("insert or replace into engine_verdicts values (?,?,?,?,?,?,?)",
                        (url, stock_code, version, as_of, judged_at, cost_usd,
                         json.dumps(verdicts, ensure_ascii=False)))
            con.commit()


def verdict_json(v) -> dict:
    """엔진 Verdict → JSON. 근거 공시마다 DART 링크(url)를 더한다."""
    d = v.model_dump(mode="json")
    for e in d["evidence"]:
        e["url"] = dart_url(e["rcept_no"])
    return d


def _log_size(llm) -> int:
    p = getattr(llm, "log_path", None)
    return Path(p).stat().st_size if p is not None and Path(p).exists() else 0


def _log_cost(llm, start: int) -> float:
    """LLM 비용 로그에서 start 바이트 이후 이 클라이언트의 엔진 호출 비용 합(캐시 재생은 0).
    로그는 여러 분석이 같이 쓰므로, 클라이언트에 태그(llm.tag, 분석마다 고유 — analyze.add_verdicts)가 있으면
    그 태그 줄만 센다. 태그가 없는 클라이언트(테스트 대역·CLI)는 엔진 호출 줄을 모두 센다."""
    p = getattr(llm, "log_path", None)
    if p is None or not Path(p).exists():
        return 0.0
    tag = getattr(llm, "tag", None)
    with Path(p).open("rb") as f:
        f.seek(start)
        data = f.read()
    total = 0.0
    for line in data.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:  # 다른 쓰기와 겹쳐 잘린 줄
            continue
        if rec.get("purpose") in ENGINE_PURPOSES and (tag is None or rec.get("tag") == tag):
            total += rec.get("cost_usd", 0.0) or 0.0
    return total


def _judgment(status: str, version: str, item: FoundArticle, **kw) -> dict:
    j = {"source": SOURCE, "source_label": SOURCE_LABEL, "engine_version": version, "status": status,
         "cached": status == "cached", "verdicts": [], "as_of": item.as_of, "judged_at": None, "cost_usd": 0.0}
    j.update(kw)
    return j


def judge_articles(items: list[FoundArticle], *, stock_code: str, llm, store, cache: VerdictCache,
                   allow: Allow | None = None,
                   report: Callable[[dict], None] = lambda _c: None,
                   on_judged: Callable[[FoundArticle, dict], None] | None = None,
                   on_cost: Callable[[float], None] | None = None) -> tuple[dict[str, dict], dict]:
    """기사마다 엔진 판정 하나. ({url: judgment}, 상태별 개수 + cost_usd).
    on_cost(비용) 는 LLM 을 부른 기사마다(실패 포함) 판정 직후 — 비용 장부(티켓 04)가 실제 비용을 적는다.
    기사 하나가 끝날 때마다 on_judged(기사, judgment) 다음에 report(counts) {done, total, judged, cached, skipped,
    failed, unjudged}. 순서: 캐시 적중 먼저, 나머지는 카드와 상관없이 최신 기사부터."""
    version = engine.ENGINE_VERSION  # 부를 때 읽는다(올리면 바로 새 키)
    out: dict[str, dict] = {}
    counts = {"done": 0, "total": len(items), **{s: 0 for s in STATUSES}}
    cost = 0.0

    def done(item: FoundArticle, j: dict) -> None:
        out[item.url] = j
        if on_judged is not None:
            on_judged(item, j)
        counts[j["status"]] += 1
        counts["done"] += 1
        report(dict(counts))

    pending = []
    for item in items:
        hit = cache.get(item.url, stock_code, version)
        if hit is None:
            pending.append(item)
        else:
            done(item, _judgment("cached", version, item, **hit))
    pending.sort(key=lambda a: (a.published_at, a.url), reverse=True)  # 예산이 모자라면 최신 기사부터
    for item in pending:
        if llm is None:
            done(item, _judgment("unjudged", version, item))
            continue
        if allow is not None and not allow(item):
            done(item, _judgment("skipped", version, item))
            continue
        start = _log_size(llm)
        try:
            vs = engine.verify({"id": item.article_id, "title": item.title, "text": item.description,
                                "stock_code": stock_code}, item.as_of, store=store, llm=llm)
        except Exception as e:  # 한 기사 실패가 나머지를 막지 않게. 캐시하지 않아 다음 질문 때 다시 판정
            c = _log_cost(llm, start)
            cost += c
            if on_cost is not None:
                on_cost(c)
            done(item, _judgment("failed", version, item, cost_usd=c, error=redact(f"{type(e).__name__}: {e}")[:300]))
            continue
        c = _log_cost(llm, start)
        cost += c
        if on_cost is not None:
            on_cost(c)
        verdicts = [verdict_json(v) for v in vs]
        at = now_kst().isoformat(timespec="seconds")
        cache.put(item.url, stock_code, version, as_of=item.as_of, judged_at=at, cost_usd=c, verdicts=verdicts)
        done(item, _judgment("judged", version, item, verdicts=verdicts, judged_at=at, cost_usd=c))
    if not items:
        report(dict(counts))
    return out, {**{k: v for k, v in counts.items() if k not in ("done", "total")}, "found": len(items),
                 "cost_usd": cost}


"""이전 판정(Opus): 예전 자동 갱신이 Opus judge 로 만든 기사 판정(labels/live.run1.jsonl)을 분석 카드에 합친다.

읽기만 한다(라벨 파일, live/naver_news.sqlite 의 live_articles 기사 메타). 판정 캐시·비용 장부와 무관하다.

라벨 한 줄(LabeledArticle.to_json) → judgment 하나:
  {source: "opus", source_label: "이전 판정(Opus)", status: "prior", cached: False, engine_version: None,
   verdicts, as_of, judged_at: None, cost_usd: 0.0, event_id}
  verdicts 는 엔진과 같은 Verdict 스키마(xcheck.verify.schema)라 그대로 두고, 근거마다 DART 링크(url)만 더한다.

어느 카드에 붙나: 같은 회사(article.stock_code) + 기준일(as_of) ≤ 분석 기준일 + 라벨의 사건 첫 공시(event_id[2:])
또는 근거 공시 접수번호가 카드의 공시 중 하나. 맞는 카드가 없으면 보이지 않는다.
- 카드에 같은 URL 기사가 이미 있으면(오늘 검색에 나옴) 그 기사의 judgments 끝에 덧붙인다(엔진 판정은 그대로).
- 없으면 Opus 판정만 있는 기사로 카드 끝에 더한다(발행 시각 순). 엔진 판정·예산 대상이 아니다.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from xcheck.web.live_data import dart_url

SOURCE, SOURCE_LABEL, STATUS = "opus", "이전 판정(Opus)", "prior"


def load_labels(labels_path: Path, stock_code: str, as_of: str) -> list[dict]:
    """그 회사의, 기준일까지 나온 기사의 라벨 줄. 같은 URL 이 여러 번이면 마지막 줄."""
    p = Path(labels_path)
    if not p.exists():
        return []
    out: dict[str, dict] = {}
    with p.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            if (rec.get("article", {}).get("stock_code") or "").zfill(6) != stock_code or rec["as_of"] > as_of:
                continue
            out[rec["url"]] = rec
    return list(out.values())


def article_meta(news_db: Path, keys: list[tuple[str, str]]) -> dict[tuple[str, str], dict]:
    """(event_id, url) → {link, published_at, description} (예전 자동 갱신이 남긴 기사 메타). 없으면 빈 dict."""
    p = Path(news_db)
    if not keys or not p.exists():
        return {}
    out = {}
    try:
        with closing(sqlite3.connect(f"file:{p.resolve()}?mode=ro", uri=True)) as con:
            for ev, url in keys:
                row = con.execute("select link, originallink, published_at, description from live_articles"
                                  " where event_id=? and url=?", (ev, url)).fetchone()
                if row:
                    out[(ev, url)] = {"link": row[1] or row[0] or url, "published_at": row[2], "description": row[3]}
    except sqlite3.Error:
        return {}
    return out


def judgment(rec: dict) -> dict:
    verdicts = []
    for v in rec.get("verdicts") or []:
        v = {**v, "evidence": [{**e, "url": dart_url(e["rcept_no"])} for e in v.get("evidence") or []]}
        verdicts.append(v)
    return {"source": SOURCE, "source_label": SOURCE_LABEL, "engine_version": None, "status": STATUS,
            "cached": False, "verdicts": verdicts, "as_of": rec["as_of"], "judged_at": None, "cost_usd": 0.0,
            "event_id": rec["event_id"]}


def merge_prior_labels(cards, *, labels_path: Path, news_db: Path, stock_code: str, as_of: str) -> dict:
    """cards(FilingCard 목록)의 articles 를 고친다. {articles: Opus 판정이 붙은 기사 수, only: 그중 Opus 만 있는 기사 수}."""
    recs = load_labels(labels_path, stock_code, as_of)
    placed = []
    for rec in recs:
        rcepts = {rec["event_id"][2:]} | {e["rcept_no"] for v in rec.get("verdicts") or []
                                          for e in v.get("evidence") or []}
        c = next((c for c in cards if rcepts & {f["rcept_no"] for f in c.filings}), None)
        if c is not None:
            placed.append((c, rec))
    meta = article_meta(news_db, [(r["event_id"], r["url"]) for c, r in placed
                                  if not any(a["url"] == r["url"] for a in c.articles)])
    n_only = 0
    added: dict[int, list] = {}
    for c, rec in placed:
        j = judgment(rec)
        hit = next((a for a in c.articles if a["url"] == rec["url"]), None)
        if hit is not None:
            hit["judgments"] = [*hit.get("judgments", []), j]
            continue
        m = meta.get((rec["event_id"], rec["url"]), {})
        art = rec.get("article") or {}
        added.setdefault(id(c), []).append({
            "url": rec["url"], "title": art.get("title") or "", "description": m.get("description") or art.get("text") or "",
            "published_at": m.get("published_at") or rec["as_of"], "link": m.get("link") or rec["url"],
            "as_of": rec["as_of"], "judgments": [j]})
        n_only += 1
    for c in cards:
        extra = added.get(id(c))
        if extra:
            c.articles = [*c.articles, *sorted(extra, key=lambda a: (a["published_at"], a["url"]))]
    return {"articles": len(placed), "only": n_only}

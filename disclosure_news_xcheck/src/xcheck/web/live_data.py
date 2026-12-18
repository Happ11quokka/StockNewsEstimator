"""웹 화면용 실시간(2026) 데이터: 동결된 live 분할의 기사·판정과 2026 공급계약 공시.

읽기만 한다. 원천
- 공시: data/live/dart_2026.sqlite (원 DB + OpenDART 2026 수집본을 합친 것, 티켓 13)
- 기사: data/live/naver_news.sqlite 의 live_articles (NAVER API HUB 제목 + description)
- 기사별 교차검증 결과: data/labels/live.run1.jsonl (Claude Opus 판정, 근거 접수번호 포함)

숫자는 이 파일들에서 그대로 센다. 화면에 내보내는 지표를 손으로 고치지 않는다.
"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from xcheck import config

LABELS = ("일치", "정정 후 일치", "불일치", "판단불가")

# 중간 테스트(test 접근 1/2, 커밋 6a03ac8) 독립 지표. README '결과' 표와 같은 값.
ENGINE_TEST_METRICS = {
    "run": "중간 테스트 (test 분할, 기사 468건)",
    "decided_precision": 0.995,
    "gold_macro_f1": 0.849,
    "metamorphic_pass_rate": 0.953,
    "citation_validity": 1.0,
    "as_of_violations": 0,
}


def dart_url(rcept_no: str) -> str:
    return f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"


def article_label(labels: list[str]) -> str:
    """기사 하나의 대표 판정: 불일치가 하나라도 있으면 불일치, 다음으로 정정 후 일치, 일치, 판단불가."""
    for lab in ("불일치", "정정 후 일치", "일치"):
        if lab in labels:
            return lab
    return "판단불가"


@dataclass
class LiveData:
    dart_db: Path
    news_db: Path
    labels_path: Path
    companies: dict[str, dict] = field(default_factory=dict)  # corp_code → 회사
    filings: list[dict] = field(default_factory=list)
    articles: list[dict] = field(default_factory=list)
    raw_articles: dict[str, dict] = field(default_factory=dict)  # 기사 id → 판정에 쓴 원 입력(제목·본문·종목코드)

    @classmethod
    def from_config(cls) -> "LiveData":
        d = config.DATA_DIR
        return cls(dart_db=d / "live/dart_2026.sqlite", news_db=d / "live/naver_news.sqlite",
                   labels_path=d / "labels/live.run1.jsonl").load()

    # ---------- 적재 ----------
    def load(self) -> "LiveData":
        with closing(sqlite3.connect(f"file:{self.dart_db}?mode=ro", uri=True)) as con:
            con.row_factory = sqlite3.Row
            self.companies = {r["corp_code"]: {"corp_code": r["corp_code"],
                                               "stock_code": (r["stock_code"] or "").zfill(6),
                                               "name": r["corp_name"], "market": r["market"],
                                               "sector": r["sector"] or r["industry"]}
                              for r in con.execute("select * from companies")}
            orig = {r[0]: r[1] for r in con.execute("select rcept_no, orig_rcept_no from corrections")}
            rows = con.execute("select * from contract_events where rcept_dt >= '20260101' "
                               "order by rcept_dt desc, rcept_no desc").fetchall()
        self.filings = [self._filing(dict(r), orig.get(r["rcept_no"])) for r in rows]

        meta = {}
        with closing(sqlite3.connect(f"file:{self.news_db}?mode=ro", uri=True)) as con:
            for ev, url, link, olink, pub, desc in con.execute(
                    "select event_id, url, link, originallink, published_at, description from live_articles"):
                meta[(ev, url)] = {"link": olink or link or url, "published_at": pub, "description": desc}

        by_stock = {c["stock_code"]: c for c in self.companies.values()}
        out = []
        with self.labels_path.open(encoding="utf-8") as f:
            for line in f:
                rec = json.loads(line)
                self.raw_articles[rec["article"]["id"]] = rec["article"]
                out.append(self._article(rec, meta.get((rec["event_id"], rec["url"]), {}), by_stock))
        self.articles = sorted(out, key=lambda a: (a["published_at"] or a["as_of"], a["id"]), reverse=True)

        news_by_rcept: dict[str, int] = Counter()
        for a in self.articles:
            for r in a["rcept_nos"]:
                news_by_rcept[r] += 1
        for fl in self.filings:
            fl["n_articles"] = news_by_rcept.get(fl["rcept_no"], 0)
        return self

    def _filing(self, r: dict, orig_rcept_no: str | None) -> dict:
        co = self.companies.get(r["corp_code"], {})
        d = r["rcept_dt"]
        return {
            "rcept_no": r["rcept_no"], "date": f"{d[:4]}-{d[4:6]}-{d[6:]}", "status": r["contract_status"],
            "corp_code": r["corp_code"], "company": co.get("name"), "stock_code": co.get("stock_code"),
            "sector": co.get("sector"), "report_nm": r["report_nm"], "contract_name": r["contract_name"],
            "counterparty": r["counterparty"], "amount_krw": r["amount_krw"], "sales_ratio": r["sales_ratio"],
            "start_date": _dash(r["start_date"]), "end_date": _dash(r["end_date"]),
            "orig_rcept_no": orig_rcept_no or None, "url": dart_url(r["rcept_no"]),
        }

    def _article(self, rec: dict, meta: dict, by_stock: dict) -> dict:
        art = rec["article"]
        co = by_stock.get((art.get("stock_code") or "").zfill(6), {})
        claims, rcepts = [], []
        for v in rec["verdicts"]:
            c = v["claim"]
            ev = [{**e, "url": dart_url(e["rcept_no"])} for e in v.get("evidence") or []]
            rcepts += [e["rcept_no"] for e in ev]
            claims.append({"field": c["field"], "span": c["span"], "kind": c["kind"], "label": v["label"],
                           "reason": v["reason"], "evidence": ev, "corrected_after": v.get("corrected_after"),
                           "later_corrections": v.get("later_corrections") or []})
        first = rec["event_id"][2:]
        rcepts = list(dict.fromkeys(rcepts + [first]))
        labels = [c["label"] for c in claims]
        return {
            "id": art["id"], "event_id": rec["event_id"], "as_of": rec["as_of"],
            "published_at": meta.get("published_at"), "title": art.get("title"),
            "text": meta.get("description") or art.get("text"), "url": meta.get("link") or rec["url"],
            "company": co.get("name"), "stock_code": co.get("stock_code"), "sector": co.get("sector"),
            "label": article_label(labels) if claims else "판단불가", "label_counts": dict(Counter(labels)),
            "claims": claims, "rcept_nos": rcepts,
        }

    # ---------- 조회 ----------
    def news(self, *, company: str = "", label: str = "", q: str = "", limit: int = 0) -> list[dict]:
        rows = [a for a in self.articles
                if (not company or company in (a["company"] or ""))
                and (not label or a["label"] == label)
                and (not q or q in (a["title"] or "") or q in (a["text"] or ""))]
        return rows[:limit] if limit else rows

    def disclosures(self, *, company: str = "", status: str = "", date_from: str = "", date_to: str = "",
                    limit: int = 0) -> list[dict]:
        rows = [f for f in self.filings
                if (not company or company in (f["company"] or ""))
                and (not status or f["status"] == status)
                and (not date_from or f["date"] >= date_from) and (not date_to or f["date"] <= date_to)]
        return rows[:limit] if limit else rows

    def article(self, article_id: str) -> dict | None:
        return next((a for a in self.articles if a["id"] == article_id), None)

    # ---------- 요약 지표 ----------
    def news_stats(self) -> dict:
        claim_labels = Counter(c["label"] for a in self.articles for c in a["claims"])
        art_labels = Counter(a["label"] for a in self.articles)
        decided = sum(claim_labels[k] for k in ("일치", "정정 후 일치", "불일치"))
        consistent = claim_labels["일치"] + claim_labels["정정 후 일치"]
        dates = sorted(a["published_at"][:10] for a in self.articles if a["published_at"])
        return {
            "articles": len(self.articles), "events": len({a["event_id"] for a in self.articles}),
            "companies": len({a["company"] for a in self.articles if a["company"]}),
            "date_range": [dates[0], dates[-1]] if dates else None,
            "claims": sum(claim_labels.values()),
            "claim_labels": {k: claim_labels.get(k, 0) for k in LABELS},
            "article_labels": {k: art_labels.get(k, 0) for k in LABELS},
            "decided_rate": round(decided / max(1, sum(claim_labels.values())), 4),
            "consistent_rate_decided": round(consistent / max(1, decided), 4),
            "engine_test": ENGINE_TEST_METRICS,
        }

    def disclosure_stats(self) -> dict:
        status = Counter(f["status"] for f in self.filings)
        signed = [f for f in self.filings if f["status"] == "체결" and f["amount_krw"]]
        with_news = sum(1 for f in self.filings if f["n_articles"])
        by_month = Counter(f["date"][:7] for f in self.filings)
        top = Counter()
        for f in signed:
            top[f["company"]] += f["amount_krw"]
        dates = sorted(f["date"] for f in self.filings)
        return {
            "filings": len(self.filings), "status": {k: status.get(k, 0) for k in ("체결", "정정", "해지")},
            "companies": len({f["corp_code"] for f in self.filings}),
            "signed_amount_krw": sum(f["amount_krw"] for f in signed),
            "with_news": with_news, "with_news_rate": round(with_news / max(1, len(self.filings)), 4),
            "date_range": [dates[0], dates[-1]] if dates else None,
            "by_month": dict(sorted(by_month.items())),
            "top_companies": [{"company": c, "amount_krw": a} for c, a in top.most_common(8)],
        }

    def company_summary(self) -> list[dict]:
        rows: dict[str, dict] = defaultdict(lambda: {"filings": 0, "articles": 0, "labels": Counter()})
        for f in self.filings:
            rows[f["company"]]["filings"] += 1
        for a in self.articles:
            r = rows[a["company"]]
            r["articles"] += 1
            r["labels"][a["label"]] += 1
        return [{"company": c, "filings": r["filings"], "articles": r["articles"], "labels": dict(r["labels"])}
                for c, r in sorted(rows.items(), key=lambda kv: -kv[1]["filings"]) if c]


def _dash(s: str | None) -> str | None:
    return None if s in (None, "", "-") else s

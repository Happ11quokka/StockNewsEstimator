"""분할 전체의 숫자 정답 파일과 Claude judge 라벨과의 일치도 표.

- build_split(split)  → DATA_DIR/gold/<split>.jsonl(주장 한 줄) + <split>.summary.json
- agreement(gold_rows, judge_rows) → 숫자 주장끼리 span 겹침으로 짝지은 혼동표·어긋남 유형(판단하지 않고 기록만)

데이터는 xcheck.dataset(사건·기사)과 DART DB 의 contract_events 보기·정정 표에서만 읽는다.
기사 본문은 judge·엔진과 같은 변환(xcheck.label.to_article)을 써서 span 위치가 맞게 한다.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from .compare import CORRECTED, MATCH, MISMATCH, UNKNOWN, Filing, label_claim
from .extract import AMOUNT, OUT, PERIOD, RATIO, extract_claims
from .numbers import filing_fx_amounts

LABELS = (MATCH, CORRECTED, MISMATCH, UNKNOWN)
NUMERIC_FIELDS = (AMOUNT, RATIO, PERIOD)
NONE = "(없음)"


# ---------- 공시 ----------

def _clean(v):
    return None if v in (None, "", "-") else v


def _num(v) -> float | None:
    s = re.sub(r"[^\d.\-]", "", str(v or ""))
    try:
        return float(s) if s not in ("", "-", ".") else None
    except ValueError:
        return None


def load_filings(dart_db: Path, rcept_nos) -> dict[str, Filing]:
    """접수번호 → Filing(계약금액·매출액대비·기간·유보·외화 금액·정정 전 금액·원공시 번호)."""
    nos = sorted(set(rcept_nos))
    if not nos:
        return {}
    con = sqlite3.connect(f"file:{dart_db}?mode=ro", uri=True)
    q = ",".join("?" * len(nos))
    rows = con.execute(
        "SELECT rcept_no, rcept_dt, contract_status, amount_krw, sales_ratio, start_date, end_date,"
        f" withhold_reason FROM contract_events WHERE rcept_no IN ({q})", nos).fetchall()
    notes = defaultdict(str)
    for rno, val in con.execute(
            f"SELECT rcept_no, value FROM exchange_fields WHERE rcept_no IN ({q})"
            " AND label LIKE '%기타%투자판단%'", nos):
        notes[rno] += "\n" + (val or "")
    orig = dict(con.execute(f"SELECT rcept_no, orig_rcept_no FROM corrections WHERE rcept_no IN ({q})", nos))
    before = {}
    for rno, b in con.execute(
            f"SELECT rcept_no, before_val FROM correction_items WHERE rcept_no IN ({q})"
            " AND item LIKE '%계약금액%' ORDER BY seq", nos):
        before.setdefault(rno, _num(b))
    con.close()
    out = {}
    for rno, dt, status, amount, ratio, s, e, withhold in rows:
        out[rno] = Filing(rcept_no=rno, rcept_dt=dt, status=status, amount=amount, sales_ratio=ratio,
                          start_date=_clean(s), end_date=_clean(e), fx=tuple(filing_fx_amounts(notes.get(rno))),
                          orig_rcept_no=_clean(orig.get(rno)), amount_before=before.get(rno),
                          withheld=amount is None and _clean(withhold) is not None)
    return out


# ---------- 기사 → 정답 줄 ----------

def company_names(dart_db: Path, corp_codes) -> dict[str, tuple[str, ...]]:
    """corp_code → (DART 회사명, 상장명). 요약 줄(◇회사=…)의 회사가 사건 기업인지 볼 때 쓴다."""
    codes = sorted(set(corp_codes))
    if not codes:
        return {}
    con = sqlite3.connect(f"file:{dart_db}?mode=ro", uri=True)
    rows = con.execute(f"SELECT corp_code, corp_name, listed_name FROM companies WHERE corp_code IN"
                       f" ({','.join('?' * len(codes))})", codes).fetchall()
    con.close()
    return {c: tuple(n for n in (a, b) if n) for c, a, b in rows}


def article_rows(event, news, filings: list[Filing], split: str | None = None,
                 names: tuple[str, ...] = ()) -> list[dict]:
    from xcheck.label import to_article  # judge·엔진과 같은 기사 변환(span 위치 맞춤)

    art = to_article(news)
    as_of = news.published_at[:10]
    rows = []
    company = tuple(dict.fromkeys((event.corp_name, *names)))
    for i, c in enumerate(extract_claims(art.title, art.text, company=company), 1):
        g = label_claim(c, filings, as_of)
        a = c.amount
        rows.append({
            "split": split, "event_id": event.event_id, "url": news.url, "article_id": art.id, "as_of": as_of,
            "claim_id": f"{art.id}#g{i}", "source": c.source, "start": c.start, "end": c.end, "span": c.span,
            "field": c.field, "kind": c.kind, "value": c.value, "unit": c.unit,
            "qualifier": a.qualifier if a else "",
            "range": ([a.low, a.high] if a else [c.ratio.low, c.ratio.high] if c.ratio else None),
            "label": g.label, "reason": g.reason, "evidence": g.evidence, "detail": g.detail,
            "corrected_after": g.corrected_after, "later_corrections": g.later_corrections,
        })
    return rows


def events_rows(events, dart_db: Path, split: str | None = None) -> list[dict]:
    filings = load_filings(dart_db, [d.rcept_no for ev in events for d in ev.disclosures])
    names = company_names(dart_db, [ev.corp_code for ev in events])
    rows = []
    for ev in events:
        fs = [filings[d.rcept_no] for d in ev.disclosures if d.rcept_no in filings]
        for news in sorted(ev.articles, key=lambda a: (a.published_at, a.url)):
            rows.extend(article_rows(ev, news, fs, split, names.get(ev.corp_code, ())))
    return rows


def summarize(rows: list[dict], n_articles: int) -> dict:
    scope = [r for r in rows if r["field"] != OUT]
    unknown = [r for r in scope if r["label"] == UNKNOWN]
    return {
        "articles": n_articles,
        "expressions": len(rows),
        "out_of_scope": len(rows) - len(scope),
        "claims": len(scope),
        "labels": {k: sum(r["label"] == k for r in scope) for k in LABELS},
        "by_field": {f: {k: sum(r["label"] == k for r in scope if r["field"] == f) for k in LABELS}
                     for f in NUMERIC_FIELDS},
        "unknown_rate": round(len(unknown) / len(scope), 4) if scope else None,
        "unknown_reasons": dict(Counter(r["reason"].split(":")[0] for r in unknown).most_common()),
        "out_of_scope_reasons": dict(Counter(r["reason"] for r in rows if r["field"] == OUT).most_common(15)),
        "corrected_after": sum(r["corrected_after"] for r in scope),
    }


def _load_events(split: str):
    """load_split 그대로. live 는 동결 뒤 선별 규칙이 바뀌어 manifest 검사가 실패하면(알려진 문제)
    동결 당시 라벨 파일의 (사건, 기사) 목록으로 같은 기사 집합을 다시 만든다."""
    from xcheck import config
    from xcheck.dataset import ManifestError, load_split, split_paths

    paths = split_paths(split)
    try:
        return load_split(split, **paths), paths["dart_db"], None
    except ManifestError as e:
        if split != "live":
            raise
        from xcheck.dataset.events import attach_news, group_events
        keys = {(d["event_id"], d["url"]) for d in _read_jsonl(config.DATA_DIR / "labels" / "live.run1.jsonl")}
        events, _ = group_events(paths["dart_db"])
        attach_news(events, paths["news_db"])
        kept = []
        for ev in events:
            ev.articles = [a for a in ev.articles if (ev.event_id, a.url) in keys]
            if ev.articles:
                ev.split = "live"
                kept.append(ev)
        return kept, paths["dart_db"], f"live manifest 불일치로 라벨 파일의 기사 목록 사용: {e}"


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


def write_split(split: str, events, dart_db: Path, out_dir: Path, note: str | None = None) -> dict:
    rows = events_rows(events, dart_db, split)
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / f"{split}.jsonl").open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    summary = {"split": split, **summarize(rows, sum(len(ev.articles) for ev in events))}
    if note:
        summary["note"] = note
    (out_dir / f"{split}.summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                                   encoding="utf-8")
    return summary


def build_split(split: str, out_dir: Path | None = None) -> dict:
    from xcheck import config

    events, dart_db, note = _load_events(split)
    return write_split(split, events, dart_db, out_dir or config.DATA_DIR / "gold", note)


# ---------- judge 와의 일치도 ----------

def _occurrences(hay: str, needle: str) -> list[tuple[int, int]]:
    if not needle:
        return []
    return [(m.start(), m.start() + len(needle)) for m in re.finditer(re.escape(needle), hay or "")]


def agreement(gold_rows: list[dict], judge_rows: list[dict]) -> dict:
    """같은 기사 안에서 judge 숫자 주장(span 의 모든 등장 위치)과 정답 주장(같은 표현의 모든 등장 위치)이
    겹치면 한 쌍. 혼동표는 정답 라벨(행) × judge 라벨(열), 짝이 없으면 (없음). 누가 맞는지는 판단하지 않는다."""
    gold_by_url = defaultdict(list)
    for r in gold_rows:
        gold_by_url[r["url"]].append(r)
    cats = (*LABELS, NONE)
    confusion = {g: {j: 0 for j in cats} for g in cats}
    types: Counter = Counter()
    pairs_detail: Counter = Counter()
    examples = []
    used = set()
    for d in judge_rows:
        art = d["article"]
        docs = {"title": art.get("title") or "", "text": art.get("text") or ""}
        golds = gold_by_url.get(d["url"], [])
        g_iv = {r["claim_id"]: [(src, iv) for src in docs for iv in _occurrences(docs[src], r["span"])]
                for r in golds}
        for v in d["verdicts"]:
            cl = v["claim"]
            if cl["field"] not in NUMERIC_FIELDS:
                continue
            j_iv = [(src, iv) for src in docs for iv in _occurrences(docs[src], cl["span"])]
            cands = [r for r in golds if r["claim_id"] not in used and any(
                s1 == s2 and a[0] < b[1] and b[0] < a[1] for s1, a in j_iv for s2, b in g_iv[r["claim_id"]])]
            cands.sort(key=lambda r: (r["field"] != cl["field"], r["field"] == OUT))
            if not cands:
                confusion[NONE][v["label"]] += 1
                types["judge_only"] += 1
                examples.append({"type": "judge_only", "url": d["url"], "span": cl["span"], "field": cl["field"],
                                 "judge": v["label"], "judge_kind": cl.get("kind")})
                continue
            g = cands[0]
            used.add(g["claim_id"])
            confusion[g["label"]][v["label"]] += 1
            if g["field"] == OUT:
                t = "gold_out_of_scope"
            elif g["field"] != cl["field"]:
                t = "field_differs"
            elif g["label"] == v["label"]:
                t = "agree"
            else:
                t = "label_differs"
            types[t] += 1
            if t != "agree":
                pairs_detail[f"{g['label']}({g['reason'].split(':')[0]}) / judge {v['label']}"] += 1
                examples.append({"type": t, "url": d["url"], "gold_span": g["span"], "judge_span": cl["span"],
                                 "field": g["field"], "judge_field": cl["field"], "gold": g["label"],
                                 "gold_reason": g["reason"], "gold_detail": g["detail"], "judge": v["label"],
                                 "judge_kind": cl.get("kind"), "judge_reason": v.get("reason", "")})
    judged_urls = {d["url"] for d in judge_rows}
    for r in gold_rows:
        if r["claim_id"] in used or r["field"] == OUT or r["url"] not in judged_urls:
            continue
        confusion[r["label"]][NONE] += 1
        types["gold_only"] += 1
        examples.append({"type": "gold_only", "url": r["url"], "span": r["span"], "field": r["field"],
                         "gold": r["label"], "gold_reason": r["reason"]})
    matched = sum(confusion[g][j] for g in LABELS for j in LABELS)
    agree = sum(confusion[k][k] for k in LABELS)
    decided = [(g, j) for g in LABELS for j in LABELS if g != UNKNOWN and j != UNKNOWN]
    dec_n = sum(confusion[g][j] for g, j in decided)
    dec_agree = sum(confusion[k][k] for k in (MATCH, CORRECTED, MISMATCH))
    return {
        "matched_pairs": matched,
        "label_agreement": round(agree / matched, 4) if matched else None,
        "both_decided_pairs": dec_n,
        "both_decided_agreement": round(dec_agree / dec_n, 4) if dec_n else None,
        "confusion": confusion,
        "types": dict(types),
        "disagreements": dict(pairs_detail.most_common()),
        "examples": examples,
    }


def agreement_table(a: dict) -> str:
    cats = (*LABELS, NONE)
    lines = ["| 정답 \\ judge | " + " | ".join(cats) + " |", "|---" * (len(cats) + 1) + "|"]
    for g in cats:
        lines.append(f"| {g} | " + " | ".join(str(a["confusion"][g][j]) for j in cats) + " |")
    return "\n".join(lines)


def agreement_split(split: str, gold_dir: Path | None = None, labels_dir: Path | None = None) -> dict:
    from xcheck import config

    if split not in ("dev", "train"):
        raise ValueError("일치도 표는 dev·train 에서만 만든다(테스트 주장별 비교를 남기지 않는다)")
    gold_dir = gold_dir or config.DATA_DIR / "gold"
    labels_dir = labels_dir or config.DATA_DIR / "labels"
    a = agreement(_read_jsonl(gold_dir / f"{split}.jsonl"), _read_jsonl(labels_dir / f"{split}.run1.jsonl"))
    (gold_dir / f"{split}.agreement.json").write_text(json.dumps({"split": split, **a}, ensure_ascii=False, indent=1),
                                                       encoding="utf-8")
    return a

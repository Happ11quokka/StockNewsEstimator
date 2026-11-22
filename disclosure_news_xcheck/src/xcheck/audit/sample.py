"""라벨별 층화 표본. 검수 단위는 judge 가 낸 주장(판정) 하나다(코드가 판단불가로 고정한 주장 제외)."""
from __future__ import annotations

import random
from collections import Counter

LABELS = ("일치", "불일치", "정정 후 일치", "판단불가")
SEED = 20240701
N = 50
# judge(05)·엔진(04)이 kind 가 사실이 아니면 라벨을 판단불가로 고정한다 → 검수 모집단에서 뺀다(Q18)
FORCED_UNKNOWN_KINDS = ("전망·추정", "누적·합계")


def allocate(population: dict[str, int], n: int) -> dict[str, int]:
    """층마다 같은 몫. 모자란 층은 전부 넣고 남는 몫을 다른 층에 다시 나눈다(나머지는 큰 층부터)."""
    alloc = {k: 0 for k in population}
    open_ = [k for k in population if population[k] > 0]
    left = min(n, sum(population.values()))
    while left > 0 and open_:
        share, rest = divmod(left, len(open_))
        order = sorted(open_, key=lambda k: (-population[k], LABELS.index(k) if k in LABELS else 99))
        for i, k in enumerate(order):
            give = min(share + (1 if i < rest else 0), population[k] - alloc[k])
            alloc[k] += give
            left -= give
        open_ = [k for k in open_ if alloc[k] < population[k]]
    return alloc


def _item(la, v) -> dict:
    return {
        "id": v.claim.id, "event_id": la.event_id, "url": la.url, "as_of": la.as_of,
        "article": {"id": la.article.id, "title": la.article.title, "text": la.article.text},
        "claim": {"field": v.claim.field, "span": v.claim.span, "value": v.claim.value,
                  "unit": v.claim.unit, "kind": v.claim.kind},
        "judge": {"label": v.label, "reason": v.reason,
                  "evidence": [e.model_dump() for e in v.evidence],
                  "corrected_after": v.corrected_after, "later_corrections": v.later_corrections},
    }


# 주장 필드 → 공시 필드 이름에 들어 있는 말(검수 화면에서 강조)
RELEVANT = {
    "계약금액": ("계약금액",),
    "매출액 대비 비율": ("매출액대비", "최근매출액"),
    "계약기간": ("시작일", "종료일"),
    "계약상대방": ("계약상대",),
    "계약 내용": ("체결계약명", "계약 구분", "주요 계약조건"),
}
CORE = ("체결계약명", "계약금액", "매출액대비", "계약상대", "시작일", "종료일", "유보사유")


def _filing(f, claim_field: str, cited: set[str]) -> dict:
    keys = RELEVANT.get(claim_field, ())
    return {
        "rcept_no": f.rcept_no, "rcept_dt": f.rcept_dt, "status": f.status, "report_nm": f.report_nm,
        "cited": f.rcept_no in cited,
        "fields": [{"label": lb, "value": val, "relevant": any(k in lb for k in keys),
                    "core": any(k in lb for k in CORE)} for lb, val in f.fields],
        "corrections": [{"item": it, "before": b, "after": a,
                         "relevant": any(k in it for k in keys)} for it, b, a in f.corrections],
    }


def attach_filings(items: list[dict], *, events=None, dart_db=None) -> None:
    """judge 가 본 공시(같은 사건, 기준일까지 접수)를 항목마다 붙인다. 사건 정보가 없으면 근거 공시만."""
    if dart_db is None:
        for it in items:
            it["filings"] = []
        return
    from xcheck.label.judge import load_filings

    by_event = {ev.event_id: ev for ev in events or ()}
    wanted: dict[str, list[str]] = {}
    for it in items:
        ev = by_event.get(it["event_id"])
        cited = [e["rcept_no"] for e in it["judge"]["evidence"]]
        if ev is not None:
            day = it["as_of"].replace("-", "")
            wanted[it["id"]] = [d.rcept_no for d in ev.disclosures if d.rcept_dt <= day]
        else:
            wanted[it["id"]] = list(dict.fromkeys(cited))
    all_nos = sorted({r for rs in wanted.values() for r in rs})
    filings = load_filings(dart_db, all_nos) if all_nos else {}
    for it in items:
        cited = {e["rcept_no"] for e in it["judge"]["evidence"]}
        it["filings"] = [_filing(filings[r], it["claim"]["field"], cited)
                         for r in wanted[it["id"]] if r in filings]


def build_sample(labels, *, n: int = N, seed: int = SEED, events=None, dart_db=None) -> dict:
    """라벨 파일 내용(LabeledArticle 목록) → 층화 표본 dict(JSON 으로 저장할 모양).

    코드가 판단불가로 고정한 주장(FORCED_UNKNOWN_KINDS)은 모집단에서 빼고 개수를 excluded 에 적는다.

    dart_db 를 주면 judge 가 본 공시 필드를 붙인다(events 가 있으면 사건 전체, 없으면 근거 공시만).
    """
    pool: dict[str, list] = {k: [] for k in LABELS}
    excluded = Counter()
    for la in labels:
        for v in la.verdicts:
            if v.claim.kind in FORCED_UNKNOWN_KINDS:  # 코드가 판단불가로 고정 → judge 판단이 아님(Q18)
                excluded[v.claim.kind] += 1
                continue
            pool.setdefault(v.label, []).append((la, v))
    population = {k: len(v) for k, v in pool.items()}
    alloc = allocate(population, n)
    rng = random.Random(seed)
    items = []
    for label in LABELS:
        cands = sorted(pool[label], key=lambda p: p[1].claim.id)
        items += [_item(la, v) for la, v in rng.sample(cands, alloc[label])]
    rng.shuffle(items)  # 라벨 순서대로 보면 앞 판정에 끌려간다
    attach_filings(items, events=events, dart_db=dart_db)
    return {"seed": seed, "n": len(items), "population": population, "allocation": alloc,
            "excluded": {"forced_unknown": sum(excluded.values()),
                         "by_kind": {k: excluded.get(k, 0) for k in FORCED_UNKNOWN_KINDS}},
            "items": items}

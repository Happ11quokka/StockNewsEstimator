"""평가 층(ticket 19): 정답 출처별 지표 + 기사 단위 부트스트랩 95% 신뢰구간.

같은 Claude 계열 judge 가 만든 정답으로 Claude 엔진을 채점하면 자기 채점이 된다(스펙 Decisions log, 평가 재설계).
그래서 run_eval 보고서는 정답 출처가 다른 층을 나눠 내고, 층마다 출처와 독립 여부를 적는다.

- gold_numeric     규칙 기반 숫자 정답(xcheck.gold, ticket 17). LLM 없음, 엔진 코드와 별개 구현. 독립.
                   엔진 주장 ↔ 정답 주장은 같은 기사·같은 필드에서 span 위치가 겹치면 1:1 짝(아래 match_gold).
                   짝이 없는 정답 주장 = 엔진 누락 → 예측 판단불가.
                   decided = 정답이 판단불가가 아닌 주장(일치·불일치·정정 후 일치)만, all = 판단불가 정답 포함 4분류.
- metamorphic      변형 사례 통과율(xcheck.metamorphic, ticket 18). 정답 = 변형 구성. 독립. run_eval 이 같은 실행
                   (테스트면 같은 접근 1회) 안에서 돌린다.
- citations        인용 유효성: 근거 공시가 기준일에 보이고, 근거에 적힌 필드 값이 그 공시에 실제로 있는가.
                   DART DB 대조만(LLM·judge 없음). as-of 위반 = 기준일 뒤 공시 인용.
- judge_reference  Claude judge 라벨과의 비교(ticket 05·06). 같은 계열 참고치(독립 아님).
- findver          외부 벤치마크(ticket 16)는 별도 명령·별도 보고.

신뢰구간: 기사(평가 단위의 묶음) 단위로 복원 추출 BOOTSTRAP 번, 지표를 다시 계산한 값의 2.5·97.5 백분위.
같은 기사의 주장끼리는 같이 뽑혀 상관을 반영한다. 시드 고정이라 같은 입력이면 같은 구간.
"""
from __future__ import annotations

import random
import re
from collections import Counter
from typing import Callable, Optional

from .metrics import LABELS, MISSING, classification

BOOTSTRAP = 2000
BOOTSTRAP_SEED = 19
UNKNOWN = "판단불가"
DECIDED = tuple(l for l in LABELS if l != UNKNOWN)
OUT_OF_SCOPE = "범위 밖"

JUDGE_LABEL = "같은 계열 참고치(독립 아님)"
JUDGE_LABEL_GUIDE = "v2"  # 지금 judge 라벨 파일(run1·run2)을 만든 가이드(2026-11-13 재라벨)
CURRENT_GUIDE = "v2.1"  # 지금 가이드: v2 + 계약상대방 실명 ↔ 실명 불일치 규칙(ticket 20). 재라벨 안 함

SOURCES = {
    "gold_numeric": "규칙 기반 숫자 정답(xcheck.gold, ticket 17): 정규식 추출 + 라벨 가이드 v2 숫자 규칙으로 DART 필드와 "
                    "결정론 비교. LLM 없음, 엔진 코드(xcheck.verify)를 쓰지 않는 별개 구현",
    "metamorphic": "변형 구성 정답(xcheck.metamorphic, ticket 18): 실제 기사·공시를 프로그램으로 바꾼 사례, 정답은 공시 값 + "
                   "가이드 v2 규칙으로 구성상 정해짐. 모델 라벨 없음",
    "citations": "DART DB 결정론 대조: 근거 공시가 기준일에 보이고 근거 필드 값이 그 공시에 있는가. LLM·judge 없음",
    "judge_reference": "Claude judge(claude-opus) 라벨 — 엔진과 같은 Claude 계열이라 독립 정답이 아님",
    "findver": "외부 벤치마크 FinDVer(전문가 정답, ticket 16) — 별도 명령·별도 보고",
}


# ---------- 부트스트랩 ----------

def bootstrap_ci(units: dict[str, list], stat: Callable[[list], Optional[float]], *, n: int = BOOTSTRAP,
                 seed: int = BOOTSTRAP_SEED) -> Optional[list[float]]:
    """units = 기사 → 그 기사의 평가 항목 목록. 기사 단위 복원 추출로 stat 의 95% 백분위 구간 [하한, 상한]."""
    keys = sorted(units)
    if not keys:
        return None
    rng = random.Random(seed)
    vals = []
    for _ in range(n):
        v = stat([x for _ in keys for x in units[rng.choice(keys)]])
        if v is not None:
            vals.append(v)
    if not vals:
        return None
    vals.sort()
    return [vals[int(0.025 * (len(vals) - 1))], vals[int(round(0.975 * (len(vals) - 1)))]]


# ---------- 분류 지표(정답·예측 라벨 목록) ----------

def scores(gold: list[str], pred: list[str], labels: tuple[str, ...] = LABELS) -> dict:
    """라벨별 정밀도·재현율·F1 과 macro-F1. macro 는 labels 중 정답이나 예측에 나온 라벨의 F1 평균.
    예측은 labels 밖 라벨(예: decided 에서 판단불가)일 수 있다 — 그 예측은 정답 라벨의 재현율만 깎는다."""
    confusion = {g: {p: 0 for p in LABELS} for g in LABELS}
    for g, p in zip(gold, pred):
        confusion[g][p] += 1
    per_label = {}
    for lab in labels:
        tp = confusion[lab][lab]
        n_gold = sum(confusion[lab].values())
        n_pred = sum(confusion[g][lab] for g in labels)
        prec = tp / n_pred if n_pred else 0.0
        rec = tp / n_gold if n_gold else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        per_label[lab] = {"precision": prec, "recall": rec, "f1": f1, "support": n_gold, "predicted": n_pred}
    present = [l for l in labels if per_label[l]["support"] or per_label[l]["predicted"]]
    return {"claims": len(gold),
            "accuracy": sum(g == p for g, p in zip(gold, pred)) / len(gold) if gold else None,
            "macro_f1": sum(per_label[l]["f1"] for l in present) / len(present) if present else None,
            "labels": present, "per_label": per_label, "confusion": confusion}


# ---------- 숫자 정답 층 ----------

def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def _occurrences(hay: str, needle: str) -> list[tuple[int, int]]:
    if not needle:
        return []
    return [(m.start(), m.start() + len(needle)) for m in re.finditer(re.escape(needle), hay or "")]


def match_gold(article, gold_rows: list[dict], preds: list) -> list[dict]:
    """한 기사의 정답 주장(범위 안 숫자 주장)과 엔진 판정을 1:1 로 짝짓는다.

    같은 필드끼리, 1순위 span 이 같다(공백 무시), 2순위 엔진 span 의 기사 속 등장 위치(제목·본문)가 정답 위치와 겹친다
    (엔진 span 이 원문에 그대로 없으면 공백을 뺀 문자열끼리 포함 관계). 정답 주장 순서·엔진 판정 순서대로 탐욕적으로."""
    docs = {"title": article.title or "", "text": article.text or ""}
    where = [[(src, iv) for src in docs for iv in _occurrences(docs[src], v.claim.span)] for v in preds]

    def same_span(g, i):
        return _squash(g["span"]) == _squash(preds[i].claim.span)

    def overlap(g, i):
        if where[i]:
            return any(src == g["source"] and a < g["end"] and g["start"] < b for src, (a, b) in where[i])
        s, t = _squash(preds[i].claim.span), _squash(g["span"])
        return bool(s) and bool(t) and (s in t or t in s)

    hit: dict[int, int] = {}
    for rule in (same_span, overlap):
        for gi, g in enumerate(gold_rows):
            if gi in hit:
                continue
            for i in range(len(preds)):
                if i not in hit.values() and preds[i].claim.field == g["field"] and rule(g, i):
                    hit[gi] = i
                    break
    out = []
    for gi, g in enumerate(gold_rows):
        p = preds[hit[gi]] if gi in hit else None
        out.append({"claim_id": g["claim_id"], "field": g["field"], "span": g["span"], "gold": g["label"],
                    "gold_reason": g["reason"], "pred": p.label if p else None,
                    "pred_span": p.claim.span if p else None, "pred_claim_id": p.claim.id if p else None})
    return out


def _pred(r: dict) -> str:
    return r["pred"] or MISSING


def _decided_macro(rows):
    d = [r for r in rows if r["gold"] != UNKNOWN]
    return scores([r["gold"] for r in d], [_pred(r) for r in d], DECIDED)["macro_f1"] if d else None


def _all_macro(rows):
    return scores([r["gold"] for r in rows], [_pred(r) for r in rows])["macro_f1"] if rows else None


def _decided_precision(rows):
    """판정 정밀도: 정답이 판정 라벨인 주장 중 엔진도 판정(판단불가 아님)한 것의 정답률. 엔진이 '판정했을 때 맞는가'."""
    said = [r for r in rows if r["gold"] != UNKNOWN and _pred(r) != UNKNOWN]
    return sum(r["pred"] == r["gold"] for r in said) / len(said) if said else None


def _recall(rows):
    return sum(r["pred"] is not None for r in rows) / len(rows) if rows else None


def gold_numeric(by_article: dict[str, list[dict]], *, gold_sha256: str) -> dict:
    """by_article = 기사 ID → match_gold 결과. 지표 + 신뢰구간(기사 원문 조각은 넣지 않는다)."""
    rows = [r for rs in by_article.values() for r in rs]
    decided = [r for r in rows if r["gold"] != UNKNOWN]
    d = scores([r["gold"] for r in decided], [_pred(r) for r in decided], DECIDED)
    a = scores([r["gold"] for r in rows], [_pred(r) for r in rows])
    matched = sum(r["pred"] is not None for r in rows)
    by_field = {}
    for f in sorted({r["field"] for r in rows}):
        fr = [r for r in rows if r["field"] == f]
        fd = [r for r in fr if r["gold"] != UNKNOWN]
        by_field[f] = {"claims": len(fr), "decided": len(fd), "matched": sum(r["pred"] is not None for r in fr),
                       "decided_correct": sum(_pred(r) == r["gold"] for r in fd)}
    return {
        "source": SOURCES["gold_numeric"], "independent": True, "gold_sha256": gold_sha256,
        "articles": len(by_article),
        "decided": {**d, "ci95": bootstrap_ci(by_article, _decided_macro),
                    "abstained": sum(_pred(r) == UNKNOWN for r in decided),
                    "precision": _decided_precision(rows), "precision_ci95": bootstrap_ci(by_article,
                                                                                          _decided_precision)},
        "all": {**a, "ci95": bootstrap_ci(by_article, _all_macro)},
        "extraction": {"gold_claims": len(rows), "matched": matched, "recall": matched / len(rows) if rows else None,
                       "ci95": bootstrap_ci(by_article, _recall),
                       "decided_claims": len(decided),
                       "recall_decided": (sum(r["pred"] is not None for r in decided) / len(decided)
                                          if decided else None),
                       "ci95_decided": bootstrap_ci({k: [r for r in v if r["gold"] != UNKNOWN]
                                                     for k, v in by_article.items()}, _recall)},
        "by_field": by_field,
        "gold_labels": dict(Counter(r["gold"] for r in rows)),
        "gold_unknown_reasons": dict(Counter(r["gold_reason"].split(":")[0] for r in rows
                                             if r["gold"] == UNKNOWN).most_common()),
    }


# ---------- 인용 유효성(기계 검사) ----------

VALID = ("ok", "unconfirmed", "judge_disagrees")  # 값이 DB 와 같음(judge 확인 여부는 보지 않는다)


def _validity(statuses):
    return sum(s in VALID for s in statuses) / len(statuses) if statuses else None


def citations(by_article: dict[str, list[str]]) -> dict:
    """by_article = 기사 ID → 엔진 근거마다 citations.check_pair 결과. judge 확인 단계를 뺀 기계 검사."""
    flat = [s for ss in by_article.values() for s in ss]
    valid = sum(s in VALID for s in flat)
    return {"source": SOURCES["citations"], "independent": True, "total": len(flat), "valid": valid,
            "validity": valid / len(flat) if flat else None, "ci95": bootstrap_ci(by_article, _validity),
            "invalid": dict(Counter(s for s in flat if s not in VALID)),
            "as_of_violations": sum(s == "after_as_of" for s in flat)}


# ---------- judge 참고치 ----------

def judge_reference(pairs, citation_summary: dict) -> dict:
    by: dict[str, list] = {}
    for p in pairs:
        by.setdefault(p.article_id, []).append(p)
    m = classification(pairs)
    return {"source": SOURCES["judge_reference"], "independent": False, "label": JUDGE_LABEL,
            "label_guide": JUDGE_LABEL_GUIDE, "current_guide": CURRENT_GUIDE,
            "guide_note": f"judge 라벨은 가이드 {JUDGE_LABEL_GUIDE} 로 붙였고 지금 가이드는 {CURRENT_GUIDE}"
                          "(계약상대방 실명 ↔ 실명 불일치 규칙 추가). 상대방 주장은 기준이 어긋날 수 있다",
            "macro_f1": m["macro_f1"], "claims": m["claims"],
            "ci95": bootstrap_ci(by, lambda ps: classification(ps)["macro_f1"] if any(p.gold for p in ps) else None),
            "citation_precision_judge_assisted": citation_summary.get("precision")}


# ---------- 머리 지표 ----------

def headline(layers: dict) -> dict:
    """보고서 맨 위에 올릴 지표(값 + 95% CI). 독립 층이 먼저, judge 참고치는 마지막."""
    g, c, j = layers.get("gold_numeric"), layers.get("citations"), layers.get("judge_reference")
    mm = layers.get("metamorphic") or {}
    out = {}
    if g:
        out["gold_macro_f1"] = {"value": g["decided"]["macro_f1"], "ci95": g["decided"]["ci95"]}
        out["gold_macro_f1_with_unknown"] = {"value": g["all"]["macro_f1"], "ci95": g["all"]["ci95"]}
        out["gold_extraction_recall"] = {"value": g["extraction"]["recall"], "ci95": g["extraction"]["ci95"]}
    if mm.get("overall"):
        out["metamorphic_pass_rate"] = {"value": mm["overall"]["pass_rate"], "ci95": mm["overall"]["ci95"]}
    if c:
        out["citation_validity"] = {"value": c["validity"], "ci95": c["ci95"]}
        out["as_of_violations"] = {"value": c["as_of_violations"], "ci95": None}
    if j:
        out["judge_macro_f1_reference"] = {"value": j["macro_f1"], "ci95": j["ci95"]}
    return out

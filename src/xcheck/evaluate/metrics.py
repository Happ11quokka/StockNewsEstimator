"""주장 짝짓기(엔진 ↔ judge)와 4분류 지표.

짝짓기 규칙 (같은 기사 안에서만, 1:1)
1. 필드가 같아야 한다.
2. 우선순위 순서로 남은 주장끼리 탐욕적으로 짝짓는다.
   a. span 이 같다(공백 무시)
   b. span 이 기사 원문에서 겹친다(한쪽이 다른 쪽을 포함하거나 문자 구간이 겹침)
   c. 숫자 필드(계약금액, 매출액 대비 비율)는 정규화 값이 같다(제목 "1조2천억" ↔ 본문 "1조2000억원")
   같은 우선순위 안에서는 judge 주장 순서, 엔진 주장 순서대로 고른다.
3. 짝이 없는 judge 주장 = 엔진 누락 → 예측 '판단불가'로 4분류 지표에 넣는다(놓친 주장이 점수를 깎는다).
   짝이 없는 엔진 주장 = judge 가 뽑지 않은 주장 → 정답이 없으므로 4분류 지표에서 빼고 개수·라벨 분포만 보고한다.

지표
- 혼동행렬: 행 = judge(정답), 열 = 엔진(예측)
- 라벨별 정밀도·재현율·F1, macro-F1 = 정답이나 예측에 한 번이라도 나온 라벨의 F1 평균
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Optional

from xcheck.verify.schema import Verdict

LABELS = ("일치", "불일치", "정정 후 일치", "판단불가")
MISSING = "판단불가"  # 엔진이 놓친 judge 주장에 주는 예측 라벨
NUMERIC_FIELDS = ("계약금액", "매출액 대비 비율")


@dataclass
class Pair:
    article_id: str
    gold: Optional[Verdict]  # judge 판정(없으면 엔진만 뽑은 주장)
    pred: Optional[Verdict]  # 엔진 판정(없으면 엔진 누락)
    rule: str  # same_span / overlap / same_value / missed / extra

    @property
    def gold_label(self) -> Optional[str]:
        return self.gold.label if self.gold else None

    @property
    def pred_label(self) -> str:
        return self.pred.label if self.pred else MISSING


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def _intervals(text: str, span: str) -> list[tuple[int, int]]:
    t, s = _norm(text), _norm(span)
    if not s:
        return []
    out, i = [], t.find(s)
    while i >= 0:
        out.append((i, i + len(s)))
        i = t.find(s, i + 1)
    return out


def _overlap(text: str, a: str, b: str) -> bool:
    na, nb = _norm(a), _norm(b)
    if na and nb and (na in nb or nb in na):
        return True
    return any(x0 < y1 and y0 < x1 for x0, x1 in _intervals(text, a) for y0, y1 in _intervals(text, b))


def _same_value(g: Verdict, p: Verdict) -> bool:
    if g.claim.field not in NUMERIC_FIELDS:
        return False
    a, b = g.claim.value, p.claim.value
    if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        return False
    return abs(a - b) <= 1e-9 * max(abs(a), abs(b), 1.0)


RULES = (
    ("same_span", lambda text, g, p: _norm(g.claim.span) == _norm(p.claim.span)),
    ("overlap", lambda text, g, p: _overlap(text, g.claim.span, p.claim.span)),
    ("same_value", lambda text, g, p: _same_value(g, p)),
)


def match_claims(article_id: str, text: str, gold: list[Verdict], pred: list[Verdict]) -> list[Pair]:
    """한 기사의 judge 판정과 엔진 판정을 1:1 로 짝짓는다(모듈 설명의 규칙)."""
    free_g, free_p = list(range(len(gold))), list(range(len(pred)))
    pairs: list[Pair] = []
    for rule, same in RULES:
        for gi in list(free_g):
            for pi in free_p:
                g, p = gold[gi], pred[pi]
                if g.claim.field == p.claim.field and same(text, g, p):
                    pairs.append(Pair(article_id, g, p, rule))
                    free_g.remove(gi)
                    free_p.remove(pi)
                    break
    pairs += [Pair(article_id, gold[i], None, "missed") for i in free_g]
    pairs += [Pair(article_id, None, pred[i], "extra") for i in free_p]
    return pairs


def classification(pairs: list[Pair]) -> dict:
    """judge 주장이 있는 짝(일치 짝 + 엔진 누락)으로 4분류 지표를 낸다."""
    scored = [p for p in pairs if p.gold is not None]
    confusion = {g: {p: 0 for p in LABELS} for g in LABELS}
    for p in scored:
        confusion[p.gold_label][p.pred_label] += 1
    per_label = {}
    for lab in LABELS:
        tp = confusion[lab][lab]
        n_gold = sum(confusion[lab].values())
        n_pred = sum(confusion[g][lab] for g in LABELS)
        prec = tp / n_pred if n_pred else 0.0
        rec = tp / n_gold if n_gold else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        per_label[lab] = {"precision": prec, "recall": rec, "f1": f1, "support": n_gold, "predicted": n_pred}
    present = [lab for lab in LABELS if per_label[lab]["support"] or per_label[lab]["predicted"]]
    correct = sum(confusion[lab][lab] for lab in LABELS)
    return {
        "claims": len(scored),
        "accuracy": correct / len(scored) if scored else 0.0,
        "macro_f1": sum(per_label[lab]["f1"] for lab in present) / len(present) if present else 0.0,
        "macro_f1_labels": present,
        "per_label": per_label,
        "confusion": confusion,
    }


def extraction(pairs: list[Pair]) -> dict:
    n_gold = sum(p.gold is not None for p in pairs)
    n_pred = sum(p.pred is not None for p in pairs)
    matched = sum(p.gold is not None and p.pred is not None for p in pairs)
    return {
        "gold_claims": n_gold, "engine_claims": n_pred, "matched": matched,
        "missed": n_gold - matched, "extra": n_pred - matched,
        "recall": matched / n_gold if n_gold else 0.0,
        "precision": matched / n_pred if n_pred else 0.0,
        "match_rules": dict(Counter(p.rule for p in pairs if p.gold is not None and p.pred is not None)),
        "extra_labels": dict(Counter(p.pred.label for p in pairs if p.gold is None)),
    }

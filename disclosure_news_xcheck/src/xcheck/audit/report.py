"""검수 결과 → judge 정확도(전체·라벨별·모집단 가중)와 오류 메모."""
from __future__ import annotations

from collections import Counter

from .sample import LABELS

THRESHOLD = 0.85


def _reviewer_label(item: dict, d: dict) -> str:
    return item["judge"]["label"] if d.get("agree") else (d.get("label") or item["judge"]["label"])


def report(sample: dict, review: dict, *, threshold: float = THRESHOLD) -> dict:
    """정확도 = 검수자 라벨이 judge 라벨과 같은 비율(검수한 항목만).

    층화 표본은 드문 라벨을 많이 뽑으므로 accuracy_weighted(모집단 라벨 비중으로 되돌린 추정)도 낸다.
    통과 판단은 둘 중 낮은 값으로 하고, 다 검수하기 전에는 하지 않는다(passed=None).
    """
    decisions = review.get("decisions", {})
    items = sample["items"]
    done = [(it, decisions[it["id"]]) for it in items if it["id"] in decisions]
    missing = [it["id"] for it in items if it["id"] not in decisions]

    by_label = {lb: {"n": 0, "correct": 0, "accuracy": None} for lb in LABELS}
    confusion: dict[str, Counter] = {}
    errors = []
    for it, d in done:
        judge, truth = it["judge"]["label"], _reviewer_label(it, d)
        row = by_label.setdefault(judge, {"n": 0, "correct": 0, "accuracy": None})
        row["n"] += 1
        row["correct"] += judge == truth
        confusion.setdefault(judge, Counter())[truth] += 1
        if judge != truth:
            errors.append({"id": it["id"], "judge": judge, "reviewer": truth, "tag": d.get("tag", ""),
                           "note": d.get("note", ""), "field": it["claim"]["field"], "span": it["claim"]["span"]})
    for row in by_label.values():
        if row["n"]:
            row["accuracy"] = row["correct"] / row["n"]

    correct = sum(r["correct"] for r in by_label.values())
    accuracy = correct / len(done) if done else None
    pop = {lb: sample.get("population", {}).get(lb, 0) for lb, r in by_label.items() if r["n"]}
    total = sum(pop.values())
    weighted = (sum(pop[lb] / total * by_label[lb]["accuracy"] for lb in pop) if total else accuracy)

    complete = not missing
    passed = None
    if complete and accuracy is not None:
        passed = min(accuracy, weighted) >= threshold
    if passed is None:
        next_step = f"검수 {len(done)}/{len(items)}건. 남은 항목을 마저 검수한다."
    elif passed:
        next_step = f"judge 정확도 {threshold:.0%} 이상. 테스트 라벨을 그대로 정답으로 쓴다."
    else:
        next_step = (f"judge 정확도 {threshold:.0%} 미만. 오류 메모를 보고 라벨 가이드(notes/05-label-guide.md)를 "
                     "고친 뒤 05 judge 라벨링을 다시 돌릴지 사용자에게 제시한다.")

    return {
        "n": len(items), "reviewed": len(done), "complete": complete, "missing": missing,
        "accuracy": accuracy, "accuracy_weighted": weighted, "threshold": threshold, "passed": passed,
        "by_label": by_label, "confusion": {k: dict(v) for k, v in confusion.items()},
        "errors": errors, "error_tags": dict(Counter(e["tag"] for e in errors if e["tag"])),
        "next_step": next_step,
    }

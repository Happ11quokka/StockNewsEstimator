"""FinDVer 채점. 논문 evaluation.py 의 get_result(정답 수 / 문항 수 × 100, 하위셋별 같은 식)를 우리 라벨로 직접 계산한다.

공식 평가는 CoT 출력에서 gpt-4o-mini 로 라벨을 뽑는다(utils/evaluation_utils.extract_cot_answers). 우리 세 모드는
구조화 출력으로 라벨을 내므로 그 추출 단계를 쓰지 않는다(다른 회사 모델도 쓰지 않는다).

- accuracy: 판단불가(label None)는 오답(엄격, 주 지표).
- accuracy_official_none_random: 공식 추출기는 'none' 을 무작위로 고른다 → 판단불가를 0.5 정답으로 센 기대값(참고).
- accuracy_on_decided, undetermined_rate: 판정한 문항만의 정확도와 판단불가 비율.
- 95% CI: 문항 단위 부트스트랩(백분위수, 고정 시드). FinDVer 는 문항이 독립 표본이고 기사 묶음이 없다.
"""
from __future__ import annotations

import random
from typing import Iterable

from .data import Item
from .modes import Prediction

N_BOOT = 2000
SEED = 16


def _align(items: list[Item], preds: Iterable[Prediction]) -> list[tuple[Item, Prediction]]:
    by_id = {p.example_id: p for p in preds}
    missing = [it.example_id for it in items if it.example_id not in by_id]
    if missing:
        raise ValueError(f"예측 없음 {len(missing)}건: {missing[:5]}")
    return [(it, by_id[it.example_id]) for it in items]


def _pct(x: float) -> float:
    return round(100 * x, 1)


def _ci(values: list[float], n_boot: int, seed: int) -> list[float]:
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot))
    return [_pct(means[int(0.025 * (n_boot - 1))]), _pct(means[int(0.975 * (n_boot - 1))])]


def _block(pairs: list[tuple[Item, Prediction]], n_boot: int, seed: int) -> dict:
    n = len(pairs)
    correct = [1.0 if p.label == it.gold else 0.0 for it, p in pairs]
    decided = [(it, p) for it, p in pairs if p.label is not None]
    undetermined = n - len(decided)
    return {
        "n": n,
        "accuracy": _pct(sum(correct) / n),
        "accuracy_ci95": _ci(correct, n_boot, seed),
        "undetermined": undetermined,
        "undetermined_rate": _pct(undetermined / n),
        "accuracy_on_decided": _pct(sum(p.label == it.gold for it, p in decided) / len(decided)) if decided else None,
        "accuracy_official_none_random": _pct((sum(correct) + 0.5 * undetermined) / n),
    }


def score(items: list[Item], preds: Iterable[Prediction], *, n_boot: int = N_BOOT, seed: int = SEED) -> dict:
    pairs = _align(items, preds)
    out = _block(pairs, n_boot, seed)
    out["by_subset"] = {s: _block([(it, p) for it, p in pairs if it.subset == s], n_boot, seed)
                        for s in ("ie", "numeric", "knowledge") if any(it.subset == s for it, _ in pairs)}
    # 근거 인용 재현율(공식 지표 아님): 사람 근거 문단 중 검색 결과에 든 것 가운데 판정이 인용한 비율
    recalls = []
    for it, p in pairs:
        reachable = set(it.relevant_context) & {q.id for q in it.paragraphs}
        if reachable and p.cited:
            recalls.append(len(reachable & set(p.cited)) / len(reachable))
    out["citation_recall"] = _pct(sum(recalls) / len(recalls)) if recalls else None
    return out


def paired_difference(items: list[Item], a: Iterable[Prediction], b: Iterable[Prediction], *,
                      n_boot: int = N_BOOT, seed: int = SEED) -> dict:
    """정확도 차이 a − b(%p)와 같은 문항을 함께 다시 뽑는 대응 부트스트랩 95% CI."""
    pa, pb = _align(items, a), _align(items, b)
    d = [float(x.label == it.gold) - float(y.label == it.gold) for (it, x), (_, y) in zip(pa, pb)]
    return {"diff": _pct(sum(d) / len(d)), "ci95": _ci(d, n_boot, seed)}

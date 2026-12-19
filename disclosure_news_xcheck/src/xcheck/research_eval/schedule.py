"""실행 순서. 결과를 보고 정하지 않도록 문항 ID 의 해시로만 정한다.

- 문항 하나를 두 방식이 바로 이어서 푼다. 시간대에 따른 차이(서비스 부하, 검색 결과의 변화)를 같이 겪게 하려는 것이다.
- 먼저 도는 방식은 문항마다 번갈아 바뀌고, 세트마다 절반씩이다. 미국과 한국 문항도 번갈아 돈다.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import zip_longest
from typing import Mapping, Sequence

from xcheck.research import MODES

from .sets import SETS, sha256

ORDER_SEED = "xcheck-order-v1"
STAGES = ("pilot", "rest")


@dataclass(frozen=True)
class Task:
    set: str
    id: str
    mode: str
    stage: str   # pilot / rest
    first: bool  # 이 문항에서 먼저 도는 방식인지


def schedule(ids: Mapping[str, Sequence[str]], pilot: Mapping[str, Sequence[str]]) -> list[Task]:
    """모든 실행을 도는 순서대로. 시범 문항이 먼저다."""
    pairs: dict[str, dict[str, list[list[Task]]]] = {stage: {} for stage in STAGES}
    for k, name in enumerate(SETS):
        order = sorted(ids.get(name, ()), key=lambda i: (i not in pilot.get(name, ()), sha256(f"{ORDER_SEED}:{i}")))
        for n, item in enumerate(order):
            stage = "pilot" if item in pilot.get(name, ()) else "rest"
            modes = MODES if (n + k) % 2 == 0 else MODES[::-1]
            pairs[stage].setdefault(name, []).append([Task(name, item, m, stage, m == modes[0]) for m in modes])
    return [t for stage in STAGES for row in zip_longest(*pairs[stage].values(), fillvalue=[]) for pair in row for t in pair]

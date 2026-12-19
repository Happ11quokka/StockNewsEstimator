"""실행 하나의 금액 상한. 부르기 전에 최대 비용을 예약(reserve)하고, 끝나면 실제 비용으로 정산(settle)한다.

- 종합에 쓸 금액(synthesis_usd)은 처음부터 떼어 둔다. 조사(도구가 부르는 LLM 포함)는 cap_usd - synthesis_usd 까지만 쓴다.
- 남은 금액을 다른 스레드의 예약이 잡고 있으면 그 예약이 정산될 때까지 기다린다. 예약은 최대 비용이라 대개 일부가
  돌아온다. 다 돌아와도 모자라면 기다리지 않고 None. 예약을 쥔 채로 또 예약하면 서로 기다릴 수 있으니 하지 않는다.
- 여러 에이전트가 함께 쓸 때는 split() 으로 몫을 나눈다. 상한은 최대 비용(예약)으로 지키고, 몫은 실제로 쓴 금액으로 센다.
  예약은 대부분 곧 돌아오므로 예약까지 몫으로 나누면 아무도 두 번째 호출을 못 한다.
- 시간 제한도 여기서 막는다(expire_when): 시간이 지나면 조사 예약을 더 내주지 않는다. 이미 보낸 호출은 그대로 정산된다.
- 응답을 못 받아 청구됐는지 모르는 호출은 예약 전액을 '확인 못 한 비용'(unconfirmed_usd)으로 남겨 상한에 계속 넣는다.
- 하루 장부나 연구 총액은 이 위에서 부르는 쪽이 지킨다: cap_usd 를 예약하고, 끝나면(예외로 끝나도) committed_usd 로 정산.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Callable, Iterable

CAP_USD = 1.0
# 종합 한 번의 최대 비용: 거절된 시도와 fallback 이 각각 출력 12,000토큰($0.12) + 입력 약 32,000토큰($0.08)을 쓰는 경우
SYNTHESIS_USD = 0.40
EPS = 1e-9  # 부동소수 오차


class Hold:
    """예약 하나. settle / release / forfeit 중 하나로 한 번만 끝난다(두 번째부터는 무시)."""

    def __init__(self, budget: "Budget", usd: float):
        self._budget, self.usd = budget, usd
        self.part: Part | None = None

    def settle(self, cost_usd: float) -> None:
        """실제 비용만 남긴다."""
        self._budget._close(self, spent=cost_usd)

    def release(self) -> None:
        """쓰지 않았다."""
        self._budget._close(self)

    def forfeit(self) -> None:
        """청구됐는지 모른다. 전액을 확인 못 한 비용으로 남긴다."""
        self._budget._close(self, unconfirmed=self.usd)


class Part:
    """나눈 몫 하나의 사용 기록. Budget 의 잠금 안에서만 바뀐다."""

    def __init__(self):
        self.used = 0.0     # 정산된 금액(확인 못 한 비용 포함)
        self.largest = 0.0  # 지금까지 가장 비쌌던 호출. 다음 호출의 예상 비용으로 쓴다
        self.calls = self.open = 0
        self.done = self.waiting = False


class Split:
    """조사 금액을 똑같이 나눈 것(Budget.split). 몫마다 스레드 하나가 use() 안에서 일한다.

    - 첫 호출은 몫과 상관없이 상한만 본다.
    - 자기 몫을 넘으면, 먼저 끝난 쪽이 남긴 금액이 있을 때만 더 쓴다. 아직 일하는 쪽이 있으면 남길지 기다려 본다.
    """

    def __init__(self, budget: "Budget", names: Iterable[str], pool: float):
        self._budget, self._pool = budget, pool
        self._parts = {name: Part() for name in names}

    @contextmanager
    def use(self, name: str):
        """이 스레드의 예약(도구가 부르는 LLM 포함)을 name 의 몫으로 센다. 나가면 남은 몫이 다른 쪽으로 간다."""
        part, local = self._parts[name], self._budget._local
        local.split, local.part = self, part
        try:
            yield
        finally:
            local.split = local.part = None
            with self._budget._changed:
                part.done = True
                self._budget._changed.notify_all()

    def _allows(self, part: Part) -> bool:
        if not part.calls:
            return True
        share, want = self._pool / len(self._parts), part.used + part.largest
        others = sum(p.used if p.done else max(share, p.used + (p.largest if p.open else 0.0))
                     for p in self._parts.values() if p is not part)
        return want <= max(share, self._pool - others) + EPS

    def _may_grow(self, part: Part) -> bool:
        """기다리면 금액이 남을 수 있는지: 아직 일하는(몫을 기다리지 않는) 쪽이 있다."""
        return any(not p.done and not p.waiting for p in self._parts.values() if p is not part)


class Budget:
    """실행마다 새로 만든다. 여러 스레드가 함께 쓴다."""

    def __init__(self, cap_usd: float = CAP_USD, synthesis_usd: float = SYNTHESIS_USD):
        if not 0 <= synthesis_usd <= cap_usd:
            raise ValueError(f"종합에 떼어 둘 금액(${synthesis_usd})이 상한(${cap_usd})보다 클 수 없습니다")
        self.cap_usd, self.synthesis_usd = cap_usd, synthesis_usd
        self._changed = threading.Condition()
        self._open: set[Hold] = set()
        self._spent = self._unconfirmed = 0.0
        self._closed = False
        self._expired: Callable[[], bool] = lambda: False
        self._local = threading.local()  # 스레드가 쓰고 있는 몫

    @property
    def research_usd(self) -> float:
        """종합 몫을 뺀, 조사에 쓸 수 있는 금액 전체."""
        return self.cap_usd - self.synthesis_usd

    @property
    def research_left_usd(self) -> float:
        """조사에 남은 금액(열린 예약도 뺀다)."""
        return self.research_usd - self.committed_usd

    def split(self, names: Iterable[str], *, keep_usd: float = 0.0) -> Split:
        """남은 조사 금액에서 keep_usd 를 빼고 names 에게 똑같이 나눈다. keep_usd 는 뒤 단계(점검, 추가 조사)의 몫이다."""
        return Split(self, names, max(0.0, self.research_left_usd - keep_usd))

    def expire_when(self, expired: Callable[[], bool]) -> None:
        """expired() 가 참이면 조사 예약을 더 내주지 않는다. 종합은 막지 않는다."""
        self._expired = expired

    @property
    def expired(self) -> bool:
        return self._expired()

    def close(self) -> None:
        """더 예약하지 못하게 한다(실행을 멈출 때). 기다리던 예약도 None 을 받는다. 열린 예약은 그대로 정산된다."""
        with self._changed:
            self._closed = True
            self._changed.notify_all()

    @property
    def closed(self) -> bool:
        with self._changed:
            return self._closed

    @property
    def spent_usd(self) -> float:
        """정산된 실제 비용."""
        with self._changed:
            return self._spent

    @property
    def unconfirmed_usd(self) -> float:
        with self._changed:
            return self._unconfirmed

    @property
    def committed_usd(self) -> float:
        """이 실행이 썼을 수 있는 최대 금액: 실제 비용 + 확인 못 한 비용 + 아직 열린 예약."""
        with self._changed:
            return self._spent + self._unconfirmed + sum(h.usd for h in self._open)

    def reserve(self, usd: float, *, synthesis: bool = False) -> Hold | None:
        """usd 를 예약한다. 상한 안에서 할 수 없거나, 몫이 떨어졌거나, 시간이 지났거나, close() 된 뒤면 None.
        synthesis=True 만 떼어 둔 금액을 쓸 수 있고 시간 제한을 받지 않는다."""
        limit = self.cap_usd - (0.0 if synthesis else self.synthesis_usd) + EPS
        split: Split | None = getattr(self._local, "split", None)
        part: Part | None = getattr(self._local, "part", None)
        with self._changed:
            while True:
                used = self._spent + self._unconfirmed + usd
                if self._closed or used > limit or (not synthesis and self._expired()):
                    return None
                if split and not split._allows(part):
                    if not split._may_grow(part):
                        return None
                    part.waiting = True
                    self._changed.wait()
                    part.waiting = False
                    continue
                if used + sum(h.usd for h in self._open) <= limit:
                    hold = Hold(self, usd)
                    self._open.add(hold)
                    if part:
                        hold.part = part
                        part.calls += 1
                        part.open += 1
                    return hold
                self._changed.wait()

    def _close(self, hold: Hold, *, spent: float = 0.0, unconfirmed: float = 0.0) -> None:
        with self._changed:
            if hold not in self._open:
                return
            self._open.remove(hold)
            self._spent += spent
            self._unconfirmed += unconfirmed
            if part := hold.part:
                part.open -= 1
                part.used += spent + unconfirmed
                part.largest = max(part.largest, spent + unconfirmed)
            self._changed.notify_all()

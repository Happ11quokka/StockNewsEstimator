"""실행 하나의 금액 상한. 부르기 전에 최대 비용을 예약(reserve)하고, 끝나면 실제 비용으로 정산(settle)한다.

- 종합에 쓸 금액(synthesis_usd)은 처음부터 떼어 둔다. 조사(도구가 부르는 LLM 포함)는 cap_usd - synthesis_usd 까지만 쓴다.
- 남은 금액을 다른 스레드의 예약이 잡고 있으면 그 예약이 정산될 때까지 기다린다. 예약은 최대 비용이라 대개 일부가
  돌아온다. 다 돌아와도 모자라면 기다리지 않고 None. 예약을 쥔 채로 또 예약하면 서로 기다릴 수 있으니 하지 않는다.
- 응답을 못 받아 청구됐는지 모르는 호출은 예약 전액을 '확인 못 한 비용'(unconfirmed_usd)으로 남겨 상한에 계속 넣는다.
- 하루 장부나 연구 총액은 이 위에서 부르는 쪽이 지킨다: cap_usd 를 예약하고, 끝나면(예외로 끝나도) committed_usd 로 정산.
"""
from __future__ import annotations

import threading

CAP_USD = 1.0
# 종합 한 번의 최대 비용: 거절된 시도와 fallback 이 각각 출력 12,000토큰($0.12) + 입력 약 32,000토큰($0.08)을 쓰는 경우
SYNTHESIS_USD = 0.40
EPS = 1e-9  # 부동소수 오차


class Hold:
    """예약 하나. settle / release / forfeit 중 하나로 한 번만 끝난다(두 번째부터는 무시)."""

    def __init__(self, budget: "Budget", usd: float):
        self._budget, self.usd = budget, usd

    def settle(self, cost_usd: float) -> None:
        """실제 비용만 남긴다."""
        self._budget._close(self, spent=cost_usd)

    def release(self) -> None:
        """쓰지 않았다."""
        self._budget._close(self)

    def forfeit(self) -> None:
        """청구됐는지 모른다. 전액을 확인 못 한 비용으로 남긴다."""
        self._budget._close(self, unconfirmed=self.usd)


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
        """usd 를 예약한다. 상한 안에서 할 수 없거나 close() 된 뒤면 None. synthesis=True 만 떼어 둔 금액을 쓸 수 있다."""
        limit = self.cap_usd - (0.0 if synthesis else self.synthesis_usd) + EPS
        with self._changed:
            while True:
                used = self._spent + self._unconfirmed + usd
                if self._closed or used > limit:
                    return None
                if used + sum(h.usd for h in self._open) <= limit:
                    hold = Hold(self, usd)
                    self._open.add(hold)
                    return hold
                self._changed.wait()

    def _close(self, hold: Hold, *, spent: float = 0.0, unconfirmed: float = 0.0) -> None:
        with self._changed:
            if hold not in self._open:
                return
            self._open.remove(hold)
            self._spent += spent
            self._unconfirmed += unconfirmed
            self._changed.notify_all()

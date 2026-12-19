"""연구 총액 장부. 사이트의 하루 장부(xcheck.web.cost_ledger)와 파일도 코드도 따로다.

부르기 전에 최대 금액을 잡고(reserve), 끝나면 실제 비용과 확인 못 한 비용으로 바꾼다(settle). 총액은 실험 폴더가 생긴 뒤
쓴 금액 전부(설정을 바꾸기 전의 실행, 버린 시도, 채점 포함)이고 날짜가 바뀌어도 이어진다. 프로세스가 죽어 정산하지 못한
예약은 전액을 확인 못 한 비용으로 남긴다(recover).
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Callable, Sequence

from xcheck.timeutil import now_kst

EPS = 1e-9
_USED = "coalesce(sum(case when spent is null then held else spent + unconfirmed end), 0)"


class Ledger:
    def __init__(self, path: Path, clock: Callable[[], datetime] = now_kst):
        self.path, self._clock = Path(path), clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._con()) as con:
            con.execute("create table if not exists entries(id INTEGER PRIMARY KEY, at TEXT NOT NULL, kind TEXT NOT NULL,"
                        " key TEXT NOT NULL, held REAL NOT NULL, spent REAL, unconfirmed REAL)")

    def _con(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=30, isolation_level=None)

    def reserve(self, cap_usd: float, wants: Sequence[tuple[str, str, float]]) -> list[int] | None:
        """(종류, 이름, 최대 금액) 들을 한꺼번에 잡는다. 모두 합쳐 총액 상한을 넘으면 하나도 잡지 않고 None."""
        with closing(self._con()) as con:
            con.execute("begin immediate")
            try:
                (used,) = con.execute(f"select {_USED} from entries").fetchone()
                ok = used + sum(w[2] for w in wants) <= cap_usd + EPS
                out = [con.execute("insert into entries(at, kind, key, held) values (?,?,?,?)",
                                   (self._clock().isoformat(timespec="seconds"), *w)).lastrowid for w in wants] if ok else None
                con.execute("commit")
                return out
            except BaseException:
                con.execute("rollback")
                raise

    def settle(self, entry: int, spent: float, unconfirmed: float = 0.0) -> None:
        with closing(self._con()) as con:
            con.execute("update entries set spent=?, unconfirmed=? where id=? and spent is null", (spent, unconfirmed, entry))

    def recover(self) -> int:
        """죽은 프로세스가 남긴 예약을 확인 못 한 비용으로 바꾼다. 실험 폴더를 잠근 쪽만 부른다."""
        with closing(self._con()) as con:
            return con.execute("update entries set spent=0, unconfirmed=held where spent is null").rowcount

    def used(self) -> float:
        with closing(self._con()) as con:
            return float(con.execute(f"select {_USED} from entries").fetchone()[0])

    def by_kind(self) -> dict[str, dict[str, float]]:
        with closing(self._con()) as con:
            rows = con.execute("select kind, coalesce(sum(spent), 0), coalesce(sum(unconfirmed), 0) from entries group by kind")
            return {k: {"spent_usd": round(s, 6), "unconfirmed_usd": round(u, 6)} for k, s, u in rows}

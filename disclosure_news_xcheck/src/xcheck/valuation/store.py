"""보고서 저장(sqlite 한 표). 문서 하나는 JSON 이고, 완성본은 고치지 않는다(가정을 바꾸면 새 문서).

상태: running(도는 중) / waiting(시나리오 선택을 기다림) / done / error. 기다림은 WAIT_TTL 동안만 이어갈 수 있다.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

WAIT_TTL = timedelta(days=7)
INTERRUPTED = "서버가 다시 시작됐거나 결과를 저장하지 못해 멈췄습니다."


class ReportStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._con()) as con:
            con.execute("create table if not exists reports(id TEXT PRIMARY KEY, stock_code TEXT NOT NULL, kind TEXT NOT NULL,"
                        " status TEXT NOT NULL, created_ts REAL NOT NULL, updated_ts REAL NOT NULL, doc TEXT NOT NULL)")
            con.commit()

    def _con(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=30)

    def put(self, doc: dict, now: datetime) -> None:
        """새로 넣거나 바꾼다. 지워진 문서를 되살리지 않도록, 이미 있던 문서를 바꿀 때는 update 를 쓴다."""
        with closing(self._con()) as con:
            con.execute("insert into reports values (?,?,?,?,?,?,?)", (
                doc["id"], doc["company"]["stock_code"], doc["kind"], doc["status"], now.timestamp(), now.timestamp(),
                json.dumps(doc, ensure_ascii=False)))
            con.commit()

    def update(self, doc: dict, now: datetime) -> bool:
        with closing(self._con()) as con:
            cur = con.execute("update reports set status=?, updated_ts=?, doc=? where id=?",
                              (doc["status"], now.timestamp(), json.dumps(doc, ensure_ascii=False), doc["id"]))
            con.commit()
            return cur.rowcount > 0

    def get(self, id: str) -> dict | None:
        with closing(self._con()) as con:
            row = con.execute("select doc from reports where id=?", (id,)).fetchone()
        return json.loads(row[0]) if row else None

    def all(self, *, stock_code: str = "") -> list[dict]:
        """최근 것부터."""
        with closing(self._con()) as con:
            rows = con.execute("select doc from reports where ?='' or stock_code=? order by created_ts desc, rowid desc",
                               (stock_code, stock_code)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def delete(self, id: str) -> bool:
        with closing(self._con()) as con:
            cur = con.execute("delete from reports where id=?", (id,))
            con.commit()
            return cur.rowcount > 0

    def recover(self, now: datetime, alive: set[str]) -> None:
        """돌고 있다고 적혀 있지만 실제로 도는 것(alive)에 없는 문서를 정리한다: 서버가 다시 떴거나 마지막 저장이 실패한 것. 이미 고른 시나리오가 있으면 다시 기다림으로 돌려 이어갈 수 있게 한다.
        끊긴 실행이 쓴 금액은 마지막으로 적힌 값만 안다."""
        with closing(self._con()) as con:
            rows = con.execute("select doc from reports where status='running'").fetchall()
        for doc in (json.loads(r[0]) for r in rows):
            if doc["id"] not in alive:
                doc["status"] = "waiting" if doc.get("menu") else "error"
                doc["error"] = {"stage": doc.get("stage") or "시작", "message": INTERRUPTED}
                self.update(doc, now)


def expired(doc: dict, now: datetime) -> bool:
    return doc["status"] == "waiting" and now >= datetime.fromisoformat(doc["waiting_since"]) + WAIT_TTL

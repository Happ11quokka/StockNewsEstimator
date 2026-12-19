"""저장된 판정(데이터 폴더의 live/): 기사별 판정 캐시와 기업마다 마지막으로 끝난 분석. 웹(xcheck.web)과 종합 분석
(xcheck.research)이 같이 쓴다. 무엇을 언제 저장하는지는 xcheck.web.verdicts 와 xcheck.web.analyze 에 있다.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

SOURCE, SOURCE_LABEL = "engine", "엔진"


def article_id(url: str) -> str:
    """엔진에 넣는 기사 ID. 같은 기사는 어디서 판정하든 같은 ID 라 LLM 응답 캐시도 같이 쓴다."""
    return "n-" + hashlib.sha256(url.encode()).hexdigest()[:12]


def analysis_path(data_dir: Path, stock_code: str) -> Path:
    return Path(data_dir) / "live" / "analyses" / f"{str(stock_code).zfill(6)}.json"


def load_analysis(data_dir: Path, stock_code: str) -> dict | None:
    """기업의 마지막 분석(xcheck.web.analyze 의 Analysis JSON). 없거나 깨졌으면 None."""
    try:
        return json.loads(analysis_path(data_dir, stock_code).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def cache_path(data_dir: Path) -> Path:
    return Path(data_dir) / "live" / "verdict_cache.sqlite"


class VerdictCache:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._con()) as con:
            con.execute("create table if not exists engine_verdicts(url TEXT NOT NULL, stock_code TEXT NOT NULL,"
                        " engine_version TEXT NOT NULL, as_of TEXT NOT NULL, judged_at TEXT NOT NULL,"
                        " cost_usd REAL NOT NULL, verdicts TEXT NOT NULL, PRIMARY KEY (url, stock_code, engine_version))")
            con.commit()

    def _con(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=30)

    def get(self, url: str, stock_code: str, version: str) -> dict | None:
        with closing(self._con()) as con:
            row = con.execute("select as_of, judged_at, cost_usd, verdicts from engine_verdicts where url=? and"
                              " stock_code=? and engine_version=?", (url, stock_code, version)).fetchone()
        if row is None:
            return None
        return {"as_of": row[0], "judged_at": row[1], "cost_usd": row[2], "verdicts": json.loads(row[3])}

    def put(self, url: str, stock_code: str, version: str, *, as_of: str, judged_at: str, cost_usd: float,
            verdicts: list) -> None:
        with closing(self._con()) as con:
            con.execute("insert or replace into engine_verdicts values (?,?,?,?,?,?,?)",
                        (url, stock_code, version, as_of, judged_at, cost_usd,
                         json.dumps(verdicts, ensure_ascii=False)))
            con.commit()

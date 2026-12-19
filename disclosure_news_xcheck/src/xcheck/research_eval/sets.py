"""문항과 정답. Item 에는 정답이 없고, 정답은 gold() 로 따로 읽는다(채점 단계만 부른다)."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Iterable, Mapping

from xcheck import krnum
from xcheck.research import Company
from xcheck.research.us import LAST_DAY

SETS = ("us", "kr", "fb")  # fb(FinanceBench)는 따로 고정하고 따로 돌린다
STUDIES = {"main": ("us", "kr"), "fb": ("fb",)}
CLAUDE_GRADED = ("us", "fb")  # 한국 문항은 규칙으로 채점한다
US_COMMIT = "72239d10448c9dc9654f30466372fc932f8b509f"
US_URL = f"https://raw.githubusercontent.com/vals-ai/finance-agent/{US_COMMIT}/data/public.csv"
US_SHA256 = "901e8cff562819007d43ff0c10b43b2e386481eb40f2157ba18da8fbbe05bff5"
US_COUNT = 50
US_COMPANY = Company("(질문에 나온 기업)")  # 문항에 기업이 따로 적혀 있지 않고 여러 기업을 묻기도 한다. 모든 문항에 똑같이 쓴다
US_COLUMNS = ["Question", "Answer", "Question Type", "Expert time (mins)", "Rubric"]
OPERATORS = ("correctness", "contradiction")

PILOT_SIZE = 5
PILOT_SEED = "xcheck-pilot-v1"
PILOT_RULE = ("유형마다 sha256('xcheck-pilot-v1:' + 문항 ID) 가 가장 작은 문항을 하나씩 고르고, 그 가운데 같은 값이 작은 순서로 "
              "5문항을 쓴다. 유형이 다섯보다 적으면 남는 자리는 나머지 문항에서 같은 값이 작은 순서로 채운다")
# 위 규칙의 결과. 어떤 실행 결과도 있기 전에 고정했다. 읽은 문항으로 다시 골라 다르면 멈춘다
PILOT = {"us": ("us-01", "us-37", "us-23", "us-50", "us-19"),
         "kr": ("kr-annual_op-000660", "kr-revenue_cagr-086280", "kr-gross_projection-006400", "kr-fcf_margin-151860",
                "kr-payout-036460")}


class SetError(RuntimeError):
    """문항을 쓸 수 없다(파일 없음, 원본과 다름)."""


@dataclass(frozen=True)
class Item:
    """에이전트 쪽에 넘기는 문항. 정답과 채점 기준은 담지 않는다."""
    set: str
    id: str
    type: str
    question: str
    company: Company
    as_of: date


@dataclass(frozen=True)
class Bench:
    items: Mapping[str, list[Item]]
    gold: Callable[[str], dict[str, dict]]  # 세트 → {문항 ID: 정답}
    pilot: Mapping[str, tuple[str, ...]]
    hashes: Mapping[str, str]  # us, kr_questions, kr_gold / fb, fb_corpus

    @property
    def ids(self) -> dict[str, list[str]]:
        return {s: [i.id for i in rows] for s, rows in self.items.items()}


def sha256(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def us_ids() -> list[str]:
    return [f"us-{n:02d}" for n in range(1, US_COUNT + 1)]


def parse_us(data: bytes) -> list[dict]:
    """고정한 원본인지 확인하고 모든 행을 읽는다. 하나라도 다르면 SetError."""
    if (found := sha256(data)) != US_SHA256:
        raise SetError(f"미국 문항 파일이 고정한 원본과 다릅니다(sha256 {found[:12]}…, 기대 {US_SHA256[:12]}…)")
    reader = csv.DictReader(io.StringIO(data.decode("utf-8"), newline=""))
    rows = []
    for n, r in enumerate(reader, 1):
        try:
            rubric = json.loads(r["Rubric"])
            ok = (list(r) == US_COLUMNS and r["Question"].strip() and r["Answer"].strip()
                  and all(set(x) == {"operator", "criteria"} and x["operator"] in OPERATORS and x["criteria"].strip() for x in rubric)
                  and any(x["operator"] == "correctness" for x in rubric))
        except (ValueError, KeyError, TypeError, AttributeError):
            ok = False
        if not ok:
            raise SetError(f"미국 문항 {n}번 행의 모양이 다릅니다")
        rows.append({"id": f"us-{n:02d}", "type": " ".join(r["Question Type"].split()), "question": r["Question"].strip(),
                     "answer": r["Answer"].strip(), "rubric": rubric})
    if len(rows) != US_COUNT or len({r["question"] for r in rows}) != US_COUNT:
        raise SetError(f"미국 문항이 {US_COUNT}개가 아닙니다: {len(rows)}개")
    return rows


def _us_rows(path: Path) -> list[dict]:
    if not path.exists():
        raise SetError("미국 문항 파일이 없습니다. `xcheck research-eval fetch-us` 로 받으세요")
    return parse_us(path.read_bytes())


def pick_pilot(items: Iterable[Item]) -> tuple[str, ...]:
    def key(item: Item) -> str:
        return sha256(f"{PILOT_SEED}:{item.id}")

    first: dict[str, Item] = {}
    ordered = sorted(items, key=key)
    for item in ordered:
        first.setdefault(item.type, item)
    picked = sorted(first.values(), key=key)[:PILOT_SIZE]
    picked += [i for i in ordered if i not in picked][:PILOT_SIZE - len(picked)]
    return tuple(i.id for i in sorted(picked, key=key))


def load_bench(us_path: Path) -> Bench:
    us = [Item("us", r["id"], r["type"], r["question"], US_COMPANY, LAST_DAY) for r in _us_rows(us_path)]
    kr = [Item("kr", q["id"], " ".join(q["type"].split()), q["question"], Company(q["stock_name"], q["stock_code"]),
               date.fromisoformat(q["as_of"])) for q in krnum.load_questions()]
    items = {"us": us, "kr": kr}
    for name, rows in items.items():
        if pick_pilot(rows) != PILOT[name]:
            raise SetError(f"시범 문항이 고정한 것과 다릅니다({name}). 문항 파일이 바뀌었는지 확인하세요")

    def gold(name: str) -> dict[str, dict]:
        return {r["id"]: r for r in (_us_rows(us_path) if name == "us" else krnum.load_gold())}

    return Bench(items, gold, PILOT, {"us": US_SHA256, **{f"kr_{n}": sha256((krnum.DATA_DIR / f"{n}.jsonl").read_bytes())
                                                         for n in ("questions", "gold")}})

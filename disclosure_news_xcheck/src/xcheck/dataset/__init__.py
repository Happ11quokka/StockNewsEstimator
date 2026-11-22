"""사건 데이터셋: 뉴스 적재 → 사건 묶기 → 시간 분할 + dev → manifest 동결 → 감사표.

공개 진입점
- load_news(xlsx, news_db)            뉴스 파일을 로컬 DB로 적재
- build_dataset(dart_db=, news_db=)    사건 목록 + 분할 + 감사표
- freeze_manifest(ds, path)           분할 결과(사건 ID + SHA-256) 동결
- load_split(split, dart_db=, news_db=, manifest_path=)
                                      run_eval 이 부르는 입구. manifest 와 다르면 ManifestError
                                      split="live" 는 실시간 검증 사건(xcheck.dataset.live, 티켓 13)
- split_paths(split)                  분할별 기본 경로(live 는 경로가 다르다)
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from collections import Counter
from pathlib import Path

from xcheck.config import ROOT

from .audit import Audit, build_audit
from .events import KEYWORDS, NEWS_WINDOW_DAYS, Article, Disclosure, Event, attach_news, group_events
from .manifest import ManifestError, build_manifest, check_against, read_verified, write_frozen
from .news import load_news

CUTOFF = "20240701"  # 사건 최초 공시일 < CUTOFF → 학습, ≥ → 테스트
PERIOD = ("20230101", "20251231")  # 공시·뉴스가 겹치는 기간 (사건 최초 공시일 기준)
DEV_FRACTION = 0.2
SEED = 20240701
MANIFEST_PATH = ROOT / "splits" / "manifest.json"  # 레포에 커밋해 동결
RULES = {
    "cutoff": CUTOFF, "period": list(PERIOD), "dev_fraction": DEV_FRACTION, "seed": SEED,
    "news_window_days": NEWS_WINDOW_DAYS, "keywords": list(KEYWORDS),
    "grouping": ["orig_rcept_no", "orig_submit_date", "similar_contract", "termination_chain",
                 "same_day"],
}

__all__ = ["Article", "Dataset", "Disclosure", "Event", "ManifestError", "build_dataset",
           "freeze_manifest", "load_news", "load_split", "split_paths"]


@dataclass
class Dataset:
    events: list[Event]
    links: Counter

    def split(self, name: str) -> list[Event]:
        return [e for e in self.events if e.split == name]

    def audit(self) -> Audit:
        return build_audit(self.events, self.links, PERIOD)


def _assign_splits(events: list[Event]) -> None:
    """뉴스가 붙은 기간 내 사건만 분할한다. 학습 절반 안에서 (연도, 업종) 층화 80/20 dev."""
    strata: dict[tuple[int, str], list[Event]] = {}
    for ev in events:
        ev.split = None
        if not ev.articles or not (PERIOD[0] <= ev.start_date <= PERIOD[1]):
            continue
        ev.split = "train" if ev.start_date < CUTOFF else "test"
        if ev.split == "train":
            strata.setdefault((ev.year, ev.sector), []).append(ev)

    # 최대 나머지 방식: 층마다 floor(20%) 후 남는 몫을 소수부가 큰 층부터 1건씩
    n_train = sum(len(v) for v in strata.values())
    quota = {k: DEV_FRACTION * len(v) for k, v in strata.items()}
    alloc = {k: int(q) for k, q in quota.items()}
    rest = round(DEV_FRACTION * n_train) - sum(alloc.values())
    for k in sorted(quota, key=lambda k: (-(quota[k] - alloc[k]), k))[:max(rest, 0)]:
        alloc[k] += 1
    for k, evs in strata.items():
        evs = sorted(evs, key=lambda e: e.event_id)
        random.Random(f"{SEED}:{k[0]}:{k[1]}").shuffle(evs)
        for ev in evs[:alloc[k]]:
            ev.split = "dev"


def build_dataset(*, dart_db: Path, news_db: Path) -> Dataset:
    events, links = group_events(dart_db)
    attach_news(events, news_db)
    _assign_splits(events)
    return Dataset(events, links)


def freeze_manifest(ds: Dataset, path: Path = MANIFEST_PATH) -> Path:
    """분할을 동결한다. 이미 다른 내용으로 동결돼 있으면 ManifestError."""
    return write_frozen(build_manifest(ds, RULES), path)


def split_paths(split: str) -> dict:
    """분할별 기본 (dart_db, news_db, manifest_path). live 는 합친 2026 DART DB·NAVER 뉴스 DB·live manifest."""
    from xcheck import config

    if split == "live":
        from .live import default_paths
        d = default_paths()
        return {"dart_db": d["dart_db"], "news_db": d["news_db"], "manifest_path": d["manifest_path"]}
    return {"dart_db": config.DART_DB, "news_db": config.DATA_DIR / "news.sqlite", "manifest_path": MANIFEST_PATH}


def load_split(split: str, *, dart_db: Path, news_db: Path,
               manifest_path: Path = MANIFEST_PATH) -> list[Event]:
    """run_eval 의 데이터 입구. 원본에서 다시 만든 분할이 동결 manifest 와 같을 때만 사건을 돌려준다.

    split="live"(티켓 13 실시간 검증)는 합친 2026 DART DB + NAVER 뉴스 DB + live manifest 를 받는다
    (기본 경로는 split_paths("live")). 학습·dev·테스트와 겹치면 ManifestError.
    """
    if split == "live":
        from .live import load_live
        return load_live(dart_db=dart_db, news_db=news_db, manifest_path=manifest_path)
    if split not in ("train", "dev", "test"):
        raise ValueError(f"알 수 없는 분할: {split}")
    frozen = read_verified(manifest_path)
    ds = build_dataset(dart_db=dart_db, news_db=news_db)
    check_against(frozen, build_manifest(ds, RULES), manifest_path)
    return sorted(ds.split(split), key=lambda e: e.event_id)

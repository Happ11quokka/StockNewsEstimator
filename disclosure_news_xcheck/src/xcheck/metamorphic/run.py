"""변형 사례 실행: 사례마다 verify(기사, 기준일) → 대상 표기에 붙은 판정이 정답 라벨인지 → 유형별 통과율.

- 사례 통과 = 대상 표기(targets)와 겹치는 같은 필드 주장이 하나 이상 있고, 그 판정이 모두 정답 라벨.
  겹치는 주장이 없으면 missing(주장을 못 뽑음)으로 실패.
- 신뢰구간: 원본 기사(group) 단위 부트스트랩 95% 백분위 구간(같은 기사에서 나온 변형끼리는 묶어서 다시 뽑는다).
- 테스트 분할 사례는 테스트 접근 관문(guard, 보통 TestAccess) 없이 돌릴 수 없고, verify 를 처음 부르기 직전이 1회 소모.
- 기록: 요약 한 줄 runs/metamorphic.jsonl(기사 원문 없음, 커밋), 사례별 상세 runs/metamorphic/<run_id>.json(커밋 안 함),
  실패 사례(변형 기사 + 엔진 판정) DATA_DIR/metamorphic/failures/<split>.<run_id>.jsonl.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import time
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional

from xcheck import config
from xcheck.dataset import MANIFEST_PATH
from xcheck.evaluate import log as explog
from xcheck.evaluate.run import (CHARS_PER_TOKEN, EST_LLM_CALLS_PER_ARTICLE, EST_NARRATIVE_EXTRA_CHARS,
                                 EST_OUTPUT_TOKENS_PER_CALL, TestSplitLocked, _llm_usage, _size, check_few_shot,
                                 engine_few_shot_events, train_manifest)

from .generate import TYPES

BOOTSTRAP = 2000
BOOTSTRAP_SEED = 18


def default_dir() -> Path:
    return config.DATA_DIR / "metamorphic"


def default_cases_path(split: str) -> Path:
    return default_dir() / f"{split}.jsonl"


def default_log_path() -> Path:
    return config.ROOT / "runs" / "metamorphic.jsonl"


def default_out_dir() -> Path:
    return config.ROOT / "runs" / "metamorphic"


def save_cases(cases: list[dict], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), encoding="utf-8")
    return path


def load_cases(path: Path) -> list[dict]:
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


def cases_sha256(cases: list[dict]) -> str:
    return hashlib.sha256("".join(json.dumps(c, ensure_ascii=False, sort_keys=True) for c in cases)
                          .encode()).hexdigest()


# ---------- 판정 맞추기 ----------

def _squash(s: str) -> str:
    return re.sub(r"\s", "", s or "")


def _overlaps(span: str, targets: list[str]) -> bool:
    s = _squash(span)
    return len(s) >= 2 and any(t in s or s in t for t in map(_squash, targets))


def outcome(case: dict, verdicts) -> dict:
    """사례 하나의 결과: pass / wrong / missing, 대상 표기에 붙은 판정 목록."""
    matched = [v for v in verdicts if v.claim.field == case["field"] and _overlaps(v.claim.span, case["targets"])]
    rows = [{"span": v.claim.span, "kind": v.claim.kind, "label": v.label, "reason": v.reason,
             "evidence": [e.rcept_no for e in v.evidence]} for v in matched]
    claims = [{"field": v.claim.field, "span": v.claim.span, "kind": v.claim.kind, "label": v.label} for v in verdicts]
    if not matched:
        return {"outcome": "missing", "passed": False, "pred": "missing", "matched": [], "claims": claims}
    labels = {v.label for v in matched}
    ok = labels == {case["expected"]}
    pred = matched[0].label if len(labels) == 1 else "mixed"
    return {"outcome": "pass" if ok else "wrong", "passed": ok, "pred": pred, "matched": rows, "claims": claims}


# ---------- 통계 ----------

def bootstrap_ci(results: list[tuple[str, bool]], *, n: int = BOOTSTRAP, seed: int = BOOTSTRAP_SEED) -> Optional[list]:
    """(group, 통과) 목록 → group 단위 부트스트랩 95% 백분위 구간 [하한, 상한]."""
    if not results:
        return None
    groups: dict[str, list[bool]] = {}
    for g, ok in results:
        groups.setdefault(g, []).append(ok)
    keys = sorted(groups)
    rng = random.Random(seed)
    rates = []
    for _ in range(n):
        pick = [groups[rng.choice(keys)] for _ in keys]
        tot = sum(len(p) for p in pick)
        rates.append(sum(sum(p) for p in pick) / tot)
    rates.sort()
    return [round(rates[int(0.025 * (n - 1))], 4), round(rates[int(round(0.975 * (n - 1)))], 4)]


def _summary(rows: list[dict]) -> dict:
    n = len(rows)
    passed = sum(r["passed"] for r in rows)
    return {"n": n, "passed": passed, "pass_rate": round(passed / n, 4) if n else None,
            "ci95": bootstrap_ci([(r["group"], r["passed"]) for r in rows]),
            "missing": sum(r["outcome"] == "missing" for r in rows),
            "errors": sum(r["outcome"] == "error" for r in rows),
            "groups": len({r["group"] for r in rows}),
            "expected": dict(Counter(r["expected"] for r in rows)),
            "pred": dict(Counter(r["pred"] for r in rows))}


# ---------- 실행 ----------

def run_metamorphic(split: str, *, cases: list[dict], dart_db: Path, verify: Optional[Callable] = None, llm=None,
                    guard=None, purpose: str = "", note: str = "", workers: int = 1,
                    few_shot_events: Optional[Iterable[str]] = None, manifest_path: Path = MANIFEST_PATH,
                    log_path: Optional[Path] = None, out_dir: Optional[Path] = None,
                    failures_dir: Optional[Path] = None) -> dict:
    """사례 목록을 돌려 유형별 통과율 보고서를 돌려준다(실행 전 검사에 걸리면 verify 를 한 번도 부르지 않음)."""
    if {c["split"] for c in cases} - {split}:
        raise ValueError(f"사례 분할이 {split} 이 아니다: {sorted({c['split'] for c in cases})}")
    few_shot = engine_few_shot_events() if few_shot_events is None else {"given": sorted(set(few_shot_events))}
    if any(few_shot.values()):
        check_few_shot(few_shot, train_manifest(split, manifest_path))
    sha = cases_sha256(cases)
    ticket = None
    if split == "test":
        if guard is None:
            raise TestSplitLocked("테스트 분할 변형 사례는 접근 관문(최대 2회, 기록) 없이 돌릴 수 없다(티켓 07).")
        ticket = guard(split, {"kind": "metamorphic", "cases_sha256": sha, "commit": explog.git_commit(),
                               "purpose": purpose, "events": len({c["event_id"] for c in cases}),
                               "manifest_sha256": _manifest_sha(manifest_path)})

    if verify is None:
        from xcheck.verify import verify
    if llm is None:
        from xcheck.llm import LLM
        llm = LLM.from_env()
    from xcheck.verify.disclosures import DartStore
    store = DartStore(Path(dart_db))

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    log = getattr(llm, "log_path", None)
    start = _size(log)
    tag = f"metamorphic:{run_id}" if hasattr(llm, "tag") else None
    prev_tag = getattr(llm, "tag", None)
    if tag:
        llm.tag = tag
    if hasattr(ticket, "start"):
        ticket.start()

    try:
        results = execute(cases, verify=verify, store=store, llm=llm, workers=workers)
    finally:
        if tag:
            llm.tag = prev_tag
    usage = _llm_usage(log, start, tag)

    rows = result_rows(cases, results)
    by_type, overall = pass_rates(rows)
    n = len(rows)
    metrics = {"by_type": by_type, "overall": overall, "cases": n,
               "cost": {**usage, "per_case_usd_nominal": usage["cost_usd_nominal"] / n if n else 0.0,
                        "per_case_usd_spent": usage["cost_usd_spent"] / n if n else 0.0},
               "latency_s": {"mean": sum(r["latency_s"] for r in rows) / n if n else 0.0}}
    from xcheck.llm import models
    cfg = {"kind": "metamorphic", "models": models(), "cases_sha256": sha, "few_shot": few_shot,
           "types": {t: TYPES[t][1] for t in by_type}, "purpose": purpose, "note": note}
    line = explog.append(Path(log_path or default_log_path()), run_id=run_id, split=split, config=cfg,
                         metrics=metrics)

    out_dir = Path(out_dir or default_out_dir())
    out_dir.mkdir(parents=True, exist_ok=True)
    detail = out_dir / f"{run_id}.json"
    detail.write_text(json.dumps({**line, "cases": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    failures_path = save_failures(cases, results, split, run_id, failures_dir)
    report = {**line, "detail_path": str(detail), "failures_path": str(failures_path) if failures_path else None}
    if hasattr(ticket, "done"):
        ticket.done(report)
    return report


def execute(cases: list[dict], *, verify: Callable, store, llm, workers: int = 1) -> list[tuple[dict, float]]:
    """사례마다 verify(변형 기사, 기준일) → (결과, 걸린 초). 순서는 사례 순서 그대로. 사례 하나가 죽으면 error 로 센다.
    run_eval 도 이 함수를 불러, 테스트 분할에서 judge 비교 기사와 변형 사례가 같은 접근 1회 안에서 돈다."""
    from xcheck.verify import Article

    def one(c):
        t0 = time.monotonic()
        try:
            preds = verify(Article(**c["article"]), date.fromisoformat(c["as_of"]), store=store, llm=llm)
            res = outcome(c, preds)
        except Exception as e:  # 사례 하나가 죽어도 나머지는 돈다(실패로 센다)
            res = {"outcome": "error", "passed": False, "pred": "error", "matched": [],
                   "error": f"{type(e).__name__}: {e}"}
        return res, time.monotonic() - t0

    if workers > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(one, cases))
    return [one(c) for c in cases]


def result_rows(cases: list[dict], results: list[tuple[dict, float]]) -> list[dict]:
    """사례별 결과 줄(기사 원문 없음, 대상 표기·엔진 span 은 있음 → 상세 파일용)."""
    return [{**{k: c[k] for k in ("case_id", "type", "group", "event_id", "as_of", "field", "targets", "expected",
                                   "why", "rcept_nos")}, **res, "latency_s": round(lat, 3)}
            for c, (res, lat) in zip(cases, results)]


def pass_rates(rows: list[dict]) -> tuple[dict, dict]:
    """(유형별, 전체) 통과율 + 원본 기사 단위 부트스트랩 95% CI."""
    by_type = {t: _summary([r for r in rows if r["type"] == t]) for t in TYPES if any(r["type"] == t for r in rows)}
    return by_type, _summary(rows)


def save_failures(cases: list[dict], results, split: str, run_id: str,
                  failures_dir: Optional[Path] = None) -> Optional[Path]:
    """실패 사례(변형 기사 + 엔진이 뽑은 주장 전부)를 DATA_DIR/metamorphic/failures/<split>.<run_id>.jsonl 에."""
    failed = [{**c, **res} for c, (res, _) in zip(cases, results) if not res["passed"]]
    if not failed:
        return None
    fdir = Path(failures_dir or default_dir() / "failures")
    fdir.mkdir(parents=True, exist_ok=True)
    return save_cases(failed, fdir / f"{split}.{run_id}.jsonl")


def _manifest_sha(path: Path) -> Optional[str]:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))["manifest_sha256"]
    except (OSError, KeyError, ValueError):
        return None


# ---------- dry-run ----------

def estimate(cases: list[dict]) -> dict:
    """보내지 않고 verify 횟수·어림 비용(run_eval.estimate 와 같은 어림식, 캐시 적중은 빼지 않은 상한)."""
    from xcheck.llm import PRICES, model_for
    from xcheck.verify import extract, narrative

    texts = [c["article"]["title"] + "\n" + c["article"]["text"] for c in cases]
    in_chars = sum(len(extract.SYSTEM) + len(narrative.SYSTEM) + 2 * len(t) + EST_NARRATIVE_EXTRA_CHARS
                   for t in texts)
    in_tok = int(in_chars / CHARS_PER_TOKEN)
    calls = len(texts) * EST_LLM_CALLS_PER_ARTICLE
    out_tok = calls * EST_OUTPUT_TOKENS_PER_CALL
    model = model_for("extract")
    p_in, p_out, _ = PRICES.get(model, (0.0, 0.0, 0.0))
    cost = (in_tok * p_in + out_tok * p_out) / 1e6
    return {"cases": len(cases), "by_type": dict(Counter(c["type"] for c in cases)),
            "groups": len({c["group"] for c in cases}), "verify_calls": len(cases), "llm_calls_est": calls,
            "model": model, "input_tokens_est": in_tok, "output_tokens_est": out_tok,
            "cost_usd_est": round(cost, 4), "sends_nothing": True}

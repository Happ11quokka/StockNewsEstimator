"""FinDVer 실행: 문항 → (dry-run 견적 | Batch 제출·회수) → 예측(jsonl)·채점 결과(json).

- 기본은 dry-run(돈 안 씀). send=True 일 때만 API 를 부른다.
- Batch: llm_batch.run_batches 로 캐시에 없는 요청을 Message Batches(50% 할인)로 받고, 실패분만 동기 호출로 대체.
- test 분할은 모드마다 한 번만 보낸다: 결과 파일(results_test_{mode}.json)이 이미 있으면 거부(TestSplitUsed).
  중단된 실행은 결과 파일이 없으므로 같은 명령으로 이어 간다(Batch 상태 파일로 재개, 캐시 적중은 무료).
- 실지출: 이번 실행이 비용 로그에 남긴 줄(캐시 적중 0원, Batch 50%)의 합.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from xcheck.llm import BATCH_DISCOUNT, LLM, PRICES, model_for

from .data import load_items
from .modes import SETTINGS, parse, request
from .score import score

CHARS_PER_TOKEN = 2.6  # 영어 공시 문단(숫자·표 많음). count_tokens 실측(testmini 30건) 2.63~2.67
EST_OUTPUT_TOKENS = {"engine": 500, "control": 300, "judge": 500}  # testmini 표본 실측 평균 413·233·404 + 여유


class TestSplitUsed(RuntimeError):
    """test 분할을 같은 모드로 두 번 보내려 할 때."""


def purpose(mode: str) -> str:
    return f"findver_{mode}"


def estimate(items, mode: str, llm: LLM) -> dict:
    reqs = [request(it, mode) for it in items]
    keys = [llm.prepare(**r)[0] for r in reqs]
    todo = [r for r, k in zip(reqs, keys) if not llm.cached(k)]
    in_tok = sum(len(r["system"]) + len(r["user"]) for r in todo) / CHARS_PER_TOKEN
    out_tok = len(todo) * EST_OUTPUT_TOKENS[mode]
    p_in, p_out, _ = PRICES.get(model_for(SETTINGS[mode][0]), (0.0, 0.0, 0.0))
    full = (in_tok * p_in + out_tok * p_out) / 1e6
    return {"requests": len(reqs), "already_cached": len(reqs) - len(todo), "to_send": len(todo),
            "model": model_for(SETTINGS[mode][0]), "input_tokens_est": int(in_tok), "output_tokens_est": out_tok,
            "cost_usd_est_sync": round(full, 2), "cost_usd_est_batch": round(full * BATCH_DISCOUNT, 2)}


def _log_size(llm: LLM) -> int:
    return llm.log_path.stat().st_size if llm.log_path.exists() else 0


def _spend(llm: LLM, start: int, mode: str) -> float:
    if not llm.log_path.exists():
        return 0.0
    with llm.log_path.open("rb") as f:
        f.seek(start)
        lines = f.read().decode("utf-8").splitlines()
    return round(sum(d.get("cost_usd", 0.0) for d in map(json.loads, filter(None, lines))
                     if d.get("purpose") == purpose(mode)), 4)


def even_sample(items: list, n: int) -> list:
    """개발용 표본: 분할 전체에 고르게 퍼진 n 건(문항이 하위셋·정답 순으로 정렬돼 있어 앞 n 건은 치우친다)."""
    if n >= len(items):
        return list(items)
    step = len(items) / n
    return [items[int(i * step)] for i in range(n)]


def results_path(out_dir: Path, split: str, mode: str) -> Path:
    return Path(out_dir) / f"results_{split}_{mode}.json"


def run(split: str, mode: str, *, items_path: Path, out_dir: Path, llm: LLM | None = None, send: bool = False,
        sample: int | None = None, batch: bool = True, poll_s: float | None = None,
        log: Callable[[str], None] | None = None) -> dict:
    log = log or (lambda m: print(m, file=sys.stderr))
    llm = llm or LLM.from_env()
    items = load_items(items_path)
    if any(it.split != split for it in items):
        raise ValueError(f"{items_path} 에 {split} 아닌 문항이 있음")
    if sample:
        if split == "test":
            raise ValueError("표본(sample)은 testmini 에서만 쓴다(test 는 전체 1회)")
        items = even_sample(items, sample)
    est = estimate(items, mode, llm)
    if not send:
        return {"dry_run": True, "split": split, "mode": mode, **est}
    out_dir = Path(out_dir)
    if split == "test" and results_path(out_dir, split, mode).exists():
        raise TestSplitUsed(f"test 분할 {mode} 는 이미 한 번 돌렸다({results_path(out_dir, split, mode)})")

    start = _log_size(llm)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    batch_report = None
    if batch:
        from xcheck.llm_batch import BatchJob, run_batches
        jobs = []
        for it in items:
            key, req = llm.prepare(**request(it, mode))
            jobs.append(BatchJob(llm=llm, run=1, purpose=purpose(mode), key=key, request=req))
        batch_report = run_batches(jobs, state_path=out_dir / f"batch_{split}_{mode}.json", poll_s=poll_s, log=log)
    preds = [parse(it, mode, llm.json(purpose=purpose(mode), **request(it, mode))) for it in items]

    out_dir.mkdir(parents=True, exist_ok=True)
    tag = f"_sample{sample}" if sample else ""
    with (out_dir / f"preds_{split}_{mode}{tag}.jsonl").open("w", encoding="utf-8") as f:
        for p in preds:
            f.write(json.dumps(p.to_json(), ensure_ascii=False) + "\n")
    role, effort, max_tokens = SETTINGS[mode]
    result = {"split": split, "mode": mode, "model": model_for(role), "effort": effort, "max_tokens": max_tokens,
              "started_at": started, "n_items": len(items), "sample": sample, "score": score(items, preds),
              "spend_usd": _spend(llm, start, mode), "estimate": est, "batch": batch_report}
    path = out_dir / f"results_{split}_{mode}{tag}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result

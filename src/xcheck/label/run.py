"""분할 단위 라벨링: 라벨 파일(jsonl), 2회 일관성, 라벨 분포, 비용 합계."""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path

from xcheck import config
from xcheck.llm import BATCH_DISCOUNT, CACHE_WRITE_MULT, LLM, PRICES, model_for

from .judge import (EFFORT, LABELS, MAX_TOKENS, PURPOSE, LabeledArticle, ask, guide_prompt,
                    judge_request, plan_calls)


def default_out_dir() -> Path:
    return config.DATA_DIR / "labels"


def judge_llm(run: int) -> LLM:
    """run 1 은 기본 캐시, run n(>1) 은 별도 캐시 디렉터리 → 같은 입력을 실제로 다시 묻는다."""
    llm = LLM.from_env()
    if run > 1:
        llm.cache_dir = llm.cache_dir / f"judge_run{run}"
    return llm


def _key(v) -> tuple[str, str, str]:
    return (v.claim.article_id, v.claim.field, re.sub(r"\s+", "", v.claim.span))


def consistency(run_a: list[LabeledArticle], run_b: list[LabeledArticle]) -> dict:
    """주장 키(기사, 필드, span) 합집합 기준 일치율. 한쪽만 뽑은 주장은 불일치로 센다."""
    a = {_key(v): v.label for la in run_a for v in la.verdicts}
    b = {_key(v): v.label for la in run_b for v in la.verdicts}
    union = a.keys() | b.keys()
    matched = a.keys() & b.keys()
    same = sum(1 for k in matched if a[k] == b[k])
    return {
        "claims_union": len(union), "matched": len(matched), "same_label": same,
        "agreement": same / len(union) if union else 1.0,
        "label_agreement_on_matched": same / len(matched) if matched else 1.0,
    }


def summarize(labels: list[LabeledArticle]) -> dict:
    counts = Counter(v.label for la in labels for v in la.verdicts)
    by_field = Counter(v.claim.field for la in labels for v in la.verdicts)
    dropped = Counter()
    for la in labels:
        dropped.update(la.dropped)
    return {
        "events": len({la.event_id for la in labels}), "articles": len(labels),
        "articles_with_claims": sum(1 for la in labels if la.verdicts),
        "claims": sum(counts.values()), "labels": {k: counts.get(k, 0) for k in LABELS},
        "fields": dict(by_field), "kinds": dict(Counter(v.claim.kind for la in labels for v in la.verdicts)),
        "corrected_after": sum(v.corrected_after for la in labels for v in la.verdicts),
        "dropped": dict(dropped),
    }


def _size(path: Path | None) -> int:
    return path.stat().st_size if path is not None and path.exists() else 0


def _log_lines(log_path: Path, start: int, end: int | None = None):
    if not log_path.exists():
        return
    with log_path.open("rb") as f:
        f.seek(start)
        data = f.read() if end is None else f.read(max(end - start, 0))
    for line in data.splitlines():
        if line.strip():
            rec = json.loads(line)
            if rec.get("purpose") == PURPOSE:
                yield rec


def _log_cost(log_path: Path, start: int) -> dict:
    """LLM 로그에서 start 바이트 이후 judge 호출 줄만 합산(라벨 루프: 동기 호출 + 캐시 재생)."""
    tot = Counter()
    for rec in _log_lines(log_path, start):
        tot["calls"] += 1
        tot["cached"] += bool(rec.get("cached"))
        for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
            tot[k] += rec.get(k, 0) or 0
        tot["cost_usd"] += rec.get("cost_usd", 0.0)
    return dict(tot)


def _batch_cost(log_path: Path, start: int, end: int, run: int) -> dict:
    """Batch 회수 구간 [start, end) 에서 run 번 실행 몫의 응답 수·비용(Batch 단가).

    토큰은 더하지 않는다 — 라벨 루프에서 같은 응답을 캐시로 재생하며 토큰을 이미 센다.
    """
    recs = [r for r in _log_lines(log_path, start, end) if r.get("batch") and r.get("run") == run]
    return {"batch": len(recs), "cost_usd": sum(r.get("cost_usd", 0.0) for r in recs)}


def _batch_jobs(calls, llms):
    from xcheck.llm_batch import BatchJob

    jobs = []
    for n, llm in enumerate(llms, 1):
        for call in calls:
            key, request = llm.prepare(**judge_request(call))
            jobs.append(BatchJob(llm=llm, run=n, purpose=PURPOSE, key=key, request=request))
    return jobs


def _batch_prefetch(split: str, calls, llms, out_dir: Path, batch_opts: dict | None) -> tuple[dict, dict]:
    """모든 실행(run)의 judge 요청을 Message Batches 로 받아 각 실행의 캐시에 넣는다.

    반환: (배치 보고, run 별 Batch 비용). 실패한 요청은 캐시에 없으므로 이어지는 라벨 루프가 동기로 묻는다.
    """
    from xcheck.llm_batch import run_batches

    jobs = _batch_jobs(calls, llms)
    starts = {n: _size(llm.log_path) for n, llm in enumerate(llms, 1)}
    report = run_batches(jobs, state_path=batch_state_path(out_dir, split), **(batch_opts or {}))
    costs = {n: _batch_cost(llm.log_path, starts[n], _size(llm.log_path), n) for n, llm in enumerate(llms, 1)}
    return report, costs


def batch_state_path(out_dir: Path, split: str) -> Path:
    return Path(out_dir) / f"{split}.batch.json"


def submit_batch(split: str, *, dart_db: Path, news_db: Path, out_dir: Path | None = None,
                 manifest_path: Path | None = None, llms=None, runs: int = 2,
                 batch_opts: dict | None = None) -> list[str]:
    """분할의 judge 요청(모든 실행)을 Message Batches 로 제출만 하고 배치 id 를 돌려준다(기다리지 않음).

    이어서 label_split(..., batch=True) 를 부르면 같은 상태 파일로 폴링·회수한다.
    """
    from xcheck.dataset import MANIFEST_PATH, load_split
    from xcheck.llm_batch import run_batches

    out_dir = Path(out_dir or default_out_dir())
    events = load_split(split, dart_db=dart_db, news_db=news_db, manifest_path=manifest_path or MANIFEST_PATH)
    calls = plan_calls(events, dart_db=dart_db)
    llms = list(llms) if llms is not None else [judge_llm(n) for n in range(1, runs + 1)]
    report = run_batches(_batch_jobs(calls, llms), state_path=batch_state_path(out_dir, split),
                         **{**(batch_opts or {}), "wait": False})
    return report["batch_ids"]


def label_split(split: str, *, dart_db: Path, news_db: Path, out_dir: Path | None = None,
                manifest_path: Path | None = None, llms=None, runs: int = 2, batch: bool = False,
                batch_opts: dict | None = None) -> dict:
    """분할 전체를 runs 번 라벨링해 `<split>.run<n>.jsonl` 과 `<split>.summary.json` 을 쓴다.

    llms 를 주지 않으면 실행마다 judge_llm(n) 을 쓴다(실제 API 호출 가능).
    batch=True 면 먼저 모든 실행의 요청을 Message Batches 로 받아 캐시에 넣고(xcheck.llm_batch), 이어서
    평소 경로로 라벨을 만든다(캐시 재생, 배치 실패분만 동기 호출). 배치 id 는 `<split>.batch.json`.
    batch_opts 는 run_batches 로 넘긴다(poll_s, sleep, max_requests, max_bytes, client).
    """
    from xcheck.dataset import MANIFEST_PATH, load_split

    out_dir = Path(out_dir or default_out_dir())
    events = load_split(split, dart_db=dart_db, news_db=news_db, manifest_path=manifest_path or MANIFEST_PATH)
    calls = plan_calls(events, dart_db=dart_db)
    llms = list(llms) if llms is not None else [judge_llm(n) for n in range(1, runs + 1)]
    out_dir.mkdir(parents=True, exist_ok=True)

    batch_report, batch_costs = (_batch_prefetch(split, calls, llms, out_dir, batch_opts) if batch
                                 else (None, {}))

    results, costs = [], []
    for n, llm in enumerate(llms, 1):
        log_path = getattr(llm, "log_path", None)
        start = _size(log_path)
        labels = [la for call in calls for la in ask(call, llm)]
        with (out_dir / f"{split}.run{n}.jsonl").open("w", encoding="utf-8") as f:
            for la in labels:
                f.write(json.dumps(la.to_json(), ensure_ascii=False) + "\n")
        results.append(labels)
        cost = _log_cost(log_path, start) if log_path else {}
        if n in batch_costs:
            cost["batch"] = batch_costs[n]["batch"]
            cost["cost_usd"] = cost.get("cost_usd", 0.0) + batch_costs[n]["cost_usd"]
        costs.append(cost)

    summary = {"split": split, "model": model_for("judge"), "effort": EFFORT, "judge_calls": len(calls),
               **summarize(results[0]), "runs": len(results),
               "cost_usd": round(sum(c.get("cost_usd", 0.0) for c in costs), 4), "cost_by_run": costs}
    if len(results) > 1:
        summary["consistency"] = consistency(results[0], results[1])
        summary["labels_run2"] = summarize(results[1])["labels"]
    if batch_report is not None:
        summary["batch"] = batch_report
    (out_dir / f"{split}.summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                                    encoding="utf-8")
    return summary


# ---------- dry-run: 보내지 않고 규모·비용만 어림 ----------

CHARS_PER_TOKEN = 1.3  # 한국어 위주 텍스트의 보수적 어림(실측 전 값)
EST_OUTPUT_TOKENS_PER_CALL = 1500  # 사고(thinking) 포함 어림
EST_OUTPUT_TOKENS_PER_ARTICLE = 250


def estimate(split: str, *, dart_db: Path, news_db: Path, manifest_path: Path | None = None,
             runs: int = 2) -> dict:
    from xcheck.dataset import MANIFEST_PATH, load_split

    events = load_split(split, dart_db=dart_db, news_db=news_db, manifest_path=manifest_path or MANIFEST_PATH)
    calls = plan_calls(events, dart_db=dart_db)
    system_tok = len(guide_prompt()) / CHARS_PER_TOKEN
    user_tok = sum(len(c.user()) for c in calls) / CHARS_PER_TOKEN
    n_articles = sum(len(c.articles) for c in calls)
    out_tok = len(calls) * EST_OUTPUT_TOKENS_PER_CALL + n_articles * EST_OUTPUT_TOKENS_PER_ARTICLE
    p_in, p_out, p_cache = PRICES.get(model_for("judge"), (0.0, 0.0, 0.0))
    # 시스템 프롬프트(가이드)는 첫 호출에 캐시 쓰기, 이후 연속 호출은 캐시 읽기로 본다
    system_cost = system_tok * (p_in * CACHE_WRITE_MULT + p_cache * max(len(calls) - 1, 0))
    per_run = (system_cost + user_tok * p_in + out_tok * p_out) / 1e6
    # Message Batches: 모든 토큰 50%. 배치 안 프롬프트 캐시 적중은 보장되지 않으므로(best-effort)
    # 캐시가 전혀 안 맞는 경우(가이드를 매번 정가 입력으로)도 상한으로 낸다
    nocache_per_run = ((system_tok * len(calls) + user_tok) * p_in + out_tok * p_out) / 1e6
    # 호출이 1번뿐이면 캐시 쓰기(1.25배)가 정가 입력보다 비싸다 → 상한은 둘 중 큰 쪽
    nocache_per_run = max(nocache_per_run, per_run)
    batch_per_run = per_run * BATCH_DISCOUNT
    # 호출이 적으면 캐시 쓰기 할증(1.25배) 때문에 캐시 쪽 어림이 더 클 수 있다 → 상한은 둘 중 큰 값
    batch_nocache_per_run = max(nocache_per_run, per_run) * BATCH_DISCOUNT
    return {"split": split, "events": len(events), "articles": n_articles, "judge_calls": len(calls),
            "system_tokens_est": int(system_tok), "user_tokens_est": int(user_tok), "output_tokens_est": out_tok,
            "cost_usd_est_per_run": round(per_run, 2), "cost_usd_est_total": round(per_run * runs, 2),
            "cost_usd_est_total_batch": round(batch_per_run * runs, 2),
            "cost_usd_est_total_batch_nocache": round(batch_nocache_per_run * runs, 2),
            "runs": runs, "max_tokens": MAX_TOKENS}


def offline_env() -> bool:
    return os.environ.get("XCHECK_LLM_OFFLINE") == "1"

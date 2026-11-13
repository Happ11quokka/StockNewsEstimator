"""Message Batches 로 LLM 요청을 한꺼번에 보내고, 결과를 동기 경로와 같은 캐시 항목에 쓴다.

흐름: 요청 모으기(LLM.prepare 로 동기 경로와 같은 본문·키) → 이미 캐시에 있는 것은 빼기 →
배치 제출(한도를 넘으면 여러 개) → 상태 파일에 배치 id 저장 → ended 까지 폴링 → 결과를 LLM.store 로
캐시에 쓰기(비용은 Batch 단가). 이후 호출자는 평소처럼 llm.json() 을 부르면 캐시에서 재생된다.

- 실패 처리: errored / expired / canceled / refusal / 출력 JSON 파싱 실패는 캐시에 쓰지 않는다. 호출자가
  이어서 llm.json() 을 부를 때 동기 호출(정가, server-side fallback 포함)로 한 번 더 묻는다 = 동기 대체.
- 재개: 상태 파일(state_path)에 배치 id 와 custom_id 를 제출 직후 저장한다. 중단된 명령을 다시 돌리면
  저장된 배치를 다시 폴링·회수하고, 어떤 배치에도 들어 있지 않은 요청만 새로 제출한다.
- 같은 요청을 여러 실행(run)이 각각 물을 수 있다(run 마다 캐시 디렉터리가 다름). custom_id 에 run 번호를
  넣어 한 배치 안에서도 구분한다.
- Batch 요청에는 fallbacks·betas 를 넣을 수 없다(API 거부). 요청 본문은 캐시 키를 만든 본문 그대로다.
"""
from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .llm import LLM, LLMCacheMiss, response_text, usage_of

MAX_BATCH_REQUESTS = 100_000  # API 한도: 배치당 요청 10만 건
MAX_BATCH_BYTES = 200 * 1024 * 1024  # API 한도 256MB 보다 여유를 둔다
POLL_S = 60.0


@dataclass
class BatchJob:
    """배치 요청 한 건: 어느 LLM(캐시 디렉터리)의 어떤 키에 결과를 쓸지."""
    llm: LLM
    run: int
    purpose: str
    key: str
    request: dict

    @property
    def custom_id(self) -> str:  # ^[A-Za-z0-9_-]{1,64}$
        return f"r{self.run}-{self.key[:56]}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load_state(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"batches": []}


def _save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _chunks(jobs: list[BatchJob], max_requests: int, max_bytes: int) -> list[list[BatchJob]]:
    out: list[list[BatchJob]] = []
    cur: list[BatchJob] = []
    size = 0
    for j in jobs:
        n = len(json.dumps({"custom_id": j.custom_id, "params": j.request}, ensure_ascii=False).encode())
        if cur and (len(cur) >= max_requests or size + n > max_bytes):
            out.append(cur)
            cur, size = [], 0
        cur.append(j)
        size += n
    if cur:
        out.append(cur)
    return out


def _collect(client, batch_id: str, by_id: dict[str, BatchJob]) -> dict[str, int]:
    """배치 결과를 캐시에 쓴다. 이미 캐시에 있는 항목은 다시 쓰지 않는다(비용 이중 기록 방지)."""
    tally = {"succeeded": 0, "failed": 0}
    for res in client.messages.batches.results(batch_id):
        job = by_id.get(res.custom_id)
        if job is None:  # 지금 요청 목록에 없는 옛 요청(가이드가 바뀐 경우 등)
            continue
        if job.llm.cached(job.key):
            tally["succeeded"] += 1
            continue
        r = res.result
        msg = getattr(r, "message", None)
        output = None
        if r.type == "succeeded" and msg is not None and msg.stop_reason != "refusal":
            try:
                output = json.loads(response_text(msg))
            except (StopIteration, json.JSONDecodeError):
                output = None
        if output is None:
            tally["failed"] += 1
            continue
        job.llm.store(job.key, purpose=job.purpose, request=job.request, served_by=msg.model,
                      usage=usage_of(msg), output=output, batch_id=batch_id, run=job.run)
        tally["succeeded"] += 1
    return tally


def run_batches(jobs: list[BatchJob], *, client: Any = None, state_path: Path, poll_s: float | None = None,
                sleep: Callable[[float], None] = time.sleep, max_requests: int = MAX_BATCH_REQUESTS,
                max_bytes: int = MAX_BATCH_BYTES, log: Callable[[str], None] | None = None,
                wait: bool = True) -> dict:
    """jobs 중 캐시에 없는 것을 Message Batches 로 받아 캐시에 쓴다. 실패한 요청은 캐시에 남기지 않는다.

    client 를 주지 않으면 첫 job 의 llm.client(anthropic.Anthropic) 를 쓴다.
    wait=False 면 제출(과 상태 저장)만 하고 돌아온다. 같은 state_path 로 다시 부르면 이어서 폴링한다.
    반환: {"batch_ids", "requests", "already_cached", "succeeded", "failed"}
    """
    log = log or (lambda m: print(m, file=sys.stderr))
    poll_s = POLL_S if poll_s is None else poll_s
    state_path = Path(state_path)
    by_id: dict[str, BatchJob] = {}
    already = 0
    for j in jobs:
        if j.custom_id in by_id:
            continue
        if j.llm.cached(j.key):
            already += 1
            continue
        by_id[j.custom_id] = j

    state = _load_state(state_path)
    covered = {cid for b in state["batches"] for cid in b["custom_ids"]}
    pending = [j for cid, j in by_id.items() if cid not in covered]
    open_batches = [b for b in state["batches"] if not b.get("collected")]
    report = {"batch_ids": [b["id"] for b in state["batches"]], "requests": len(by_id),
              "already_cached": already, "succeeded": 0, "failed": 0}
    if not pending and not open_batches:
        # 모든 배치를 회수했다. 남은 미캐시 요청은 실패분 → 호출자의 동기 대체로 간다
        report["failed"] = len(by_id)
        return report
    if any(j.llm.offline for j in by_id.values()):
        raise LLMCacheMiss(f"오프라인 모드에서는 배치를 보내거나 폴링할 수 없다(대기 {len(pending)}건, "
                           f"미회수 배치 {len(open_batches)}개)")
    client = client if client is not None else next(iter(by_id.values())).llm.client

    for chunk in _chunks(pending, max_requests, max_bytes):
        batch = client.messages.batches.create(
            requests=[{"custom_id": j.custom_id, "params": j.request} for j in chunk])
        entry = {"id": batch.id, "submitted_at": _now(), "custom_ids": [j.custom_id for j in chunk],
                 "collected": False}
        state["batches"].append(entry)
        _save_state(state_path, state)  # 제출 직후 저장 → 중단돼도 다시 제출하지 않는다
        open_batches.append(entry)
        report["batch_ids"].append(batch.id)
        log(f"[batch] 제출 {batch.id}: {len(chunk)}건 (상태 파일 {state_path})")

    if not wait:
        return report
    while open_batches:
        for entry in list(open_batches):
            b = client.messages.batches.retrieve(entry["id"])
            if b.processing_status != "ended":
                counts = getattr(b, "request_counts", None)
                left = getattr(counts, "processing", "?") if counts is not None else "?"
                log(f"[batch] {entry['id']} {b.processing_status} (처리 중 {left}건)")
                continue
            tally = _collect(client, entry["id"], by_id)
            entry.update(collected=True, collected_at=_now(), **tally)
            _save_state(state_path, state)
            open_batches.remove(entry)
            log(f"[batch] 회수 {entry['id']}: 성공 {tally['succeeded']} · 실패 {tally['failed']}")
        if open_batches:
            sleep(poll_s)

    report["succeeded"] = sum(1 for j in by_id.values() if j.llm.cached(j.key))
    report["failed"] = len(by_id) - report["succeeded"]
    return report

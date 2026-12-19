"""단일 LLM 어댑터. 모든 Anthropic 호출은 여기를 거친다.

- 응답 캐시: 요청 본문(모델·시스템·입력·스키마…)의 SHA-256 을 키로 JSON 파일 하나씩 저장.
  같은 입력은 다시 돌려도 돈이 들지 않고, 테스트는 이 캐시를 녹화본으로 재생한다.
- 오프라인 모드(XCHECK_LLM_OFFLINE=1): 캐시에 없으면 네트워크로 가지 않고 LLMCacheMiss.
- 토큰·비용 로그: 호출마다 JSONL 한 줄(캐시 적중은 비용 0, Batch 응답은 batch=true·50% 단가).
- Message Batches: xcheck.llm_batch 가 prepare() 로 같은 요청 본문·키를 만들어 제출하고 store() 로 같은
  캐시 항목에 쓴다 → 이후 동기 경로(json)는 그대로 캐시에서 재생한다.

환경 변수(호출 시점에 읽음)
  XCHECK_LLM_CACHE   캐시 디렉터리 (기본 data/llm_cache)
  XCHECK_LLM_LOG     로그 파일 (기본 runs/llm_calls.jsonl)
  XCHECK_LLM_OFFLINE 1 이면 재생 전용
  XCHECK_MODEL_EXTRACT / XCHECK_MODEL_BULK / XCHECK_MODEL_JUDGE  역할별 모델 덮어쓰기
  (종합 분석의 모델은 XCHECK_MODEL_RESEARCH. xcheck.research.agent.model 이 읽는다)
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from xcheck import config

DEFAULT_MODELS = {
    "extract": "claude-sonnet-5-5",  # 주장 추출·서술 판정
    "bulk": "claude-haiku-5-5",  # 대량 전처리
    "judge": "claude-opus-5-5",  # 정답 라벨러
}

# USD / 1M tokens (input, output, cache read). 캐시 쓰기(5분 TTL)는 입력 단가의 1.25배
PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-sonnet-5": (2.00, 10.00, 0.20),  # Sonnet 5.5 거절 때 서버 쪽 fallback 이 쓰는 모델
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-opus-5": (5.00, 25.00, 0.50),    # Opus 5.5 거절 때 서버 쪽 fallback 이 쓸 수 있는 모델(아래 하나도 같은 단가)
    "claude-opus-4-8": (5.00, 25.00, 0.50),
}

# 거절 때 서버 쪽 fallback("default")이 이어서 부를 수 있는 모델. 최대 비용(max_cost)을 셀 수 있는 모델만 적는다
# (fallback 은 거절 종류에 따라 한 모델로 한 번만 간다. 후보가 여럿이면 가장 비싼 것 하나)
FALLBACK_MODELS = {"claude-sonnet-5-5": ("claude-sonnet-5",), "claude-opus-5-5": ("claude-opus-5",)}

CACHE_WRITE_MULT = 1.25
BATCH_DISCOUNT = 0.5  # Message Batches: 모든 토큰 사용량 50% (캐시 읽기·쓰기 포함)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMCacheMiss(RuntimeError):
    """오프라인 모드에서 녹화본이 없을 때."""


class LLMRefusal(RuntimeError):
    pass


def model_for(role: str) -> str:
    return os.environ.get(f"XCHECK_MODEL_{role.upper()}", DEFAULT_MODELS[role])


def models() -> dict[str, str]:
    return {role: model_for(role) for role in DEFAULT_MODELS}


def cost_usd(model: str, usage: dict[str, int], *, batch: bool = False) -> float:
    """batch=True 면 Message Batches 단가(모든 토큰 BATCH_DISCOUNT 배, 캐시 읽기·쓰기 포함)."""
    p_in, p_out, p_cache = PRICES.get(model, (0.0, 0.0, 0.0))
    full = (usage.get("input_tokens", 0) * p_in
            + usage.get("output_tokens", 0) * p_out
            + usage.get("cache_read_input_tokens", 0) * p_cache
            + usage.get("cache_creation_input_tokens", 0) * p_in * CACHE_WRITE_MULT) / 1e6
    return round(full * (BATCH_DISCOUNT if batch else 1.0), 6)


USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def usage_of(message) -> dict[str, int]:
    return {k: getattr(message.usage, k, 0) or 0 for k in USAGE_KEYS}


def message_cost(message) -> float:
    """응답 하나의 비용. 서버 쪽 fallback 이 있었으면 거절된 시도까지 모델마다의 단가로 더한다
    (message.usage 에는 답을 낸 시도만 있다)."""
    attempts = getattr(message.usage, "iterations", None) or []
    if any(a.type == "fallback_message" for a in attempts):
        return round(sum(cost_usd(getattr(a, "model", None) or message.model,
                                  {k: getattr(a, k, 0) or 0 for k in USAGE_KEYS}) for a in attempts), 6)
    return cost_usd(message.model, usage_of(message))


def max_cost(model: str, input_tokens: int, max_tokens: int) -> float:
    """호출 하나가 낼 수 있는 최대 비용: 입력이 모두 캐시 쓰기(5분 TTL)이고, 거절된 시도와 fallback 이 각각 출력을
    끝까지(thinking 포함) 쓴 경우. SDK 자동 재시도는 넣지 않으므로 max_retries=0 으로 부를 때만 맞다."""
    if model not in FALLBACK_MODELS:
        raise ValueError(f"최대 비용을 계산할 수 없는 모델: {model}")
    return sum(input_tokens * PRICES[m][0] * CACHE_WRITE_MULT + max_tokens * PRICES[m][1]
               for m in (model, *FALLBACK_MODELS[model])) / 1e6


def has_known_prices(message) -> bool:
    """답에 쓰인 모든 모델의 단가를 아는지. 모르면 message_cost 가 그 시도를 $0 으로 센다."""
    attempts = getattr(message.usage, "iterations", None) or []
    return all(m in PRICES for m in {message.model, *(getattr(a, "model", None) or message.model for a in attempts)})


def response_text(message) -> str:
    return next(b.text for b in message.content if b.type == "text")


@dataclass
class LLM:
    cache_dir: Path
    log_path: Path
    offline: bool = False
    _client: Any = field(default=None, repr=False)
    tag: str | None = None  # 있으면 로그 줄마다 기록(같은 로그에 여러 프로세스가 쓸 때 호출 주인 구분, run_eval 이 씀)

    @classmethod
    def from_env(cls) -> "LLM":
        return cls(
            cache_dir=Path(os.environ.get("XCHECK_LLM_CACHE", config.DATA_DIR / "llm_cache")),
            log_path=Path(os.environ.get("XCHECK_LLM_LOG", config.ROOT / "runs/llm_calls.jsonl")),
            offline=os.environ.get("XCHECK_LLM_OFFLINE") == "1",
        )

    def prepare(self, *, role: str, system: str, user: str, schema: dict, max_tokens: int = 4096,
                effort: str = "low", cache_system: bool = False) -> tuple[str, dict]:
        """요청 본문과 캐시 키. 동기 호출(json)과 Message Batches(xcheck.llm_batch)가 같은 키를 쓴다.

        cache_system=True 면 시스템 프롬프트 끝에 프롬프트 캐시 경계를 둔다(같은 가이드로 대량 호출할 때).
        """
        model = model_for(role)
        sys_block = ([{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
                     if cache_system else system)
        request = {
            "model": model, "max_tokens": max_tokens, "system": sys_block,
            "messages": [{"role": "user", "content": user}],
            "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        }
        key = hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        return key, request

    def cached(self, key: str) -> bool:
        return (self.cache_dir / f"{key}.json").exists()

    def store(self, key: str, *, purpose: str, request: dict, served_by: str, usage: dict, output: dict,
              latency_s: float = 0.0, batch_id: str | None = None, run: int | None = None) -> None:
        """새 응답을 캐시에 쓰고 비용 로그를 남긴다. batch_id 가 있으면 Batch 단가(BATCH_DISCOUNT)로 센다."""
        self.write_cache(key, purpose=purpose, request=request, served_by=served_by, usage=usage, output=output,
                         batch_id=batch_id)
        extra = {"batch": True, "batch_id": batch_id, "run": run} if batch_id else {}
        self._log(purpose, served_by, key, usage, cached=False, latency_s=latency_s, **extra)

    def write_cache(self, key: str, *, purpose: str, request: dict, served_by: str, usage: dict, output: dict,
                    batch_id: str | None = None) -> None:
        """응답을 캐시에만 쓴다. 비용 로그를 create() 가 이미 남긴 호출(종합 분석의 대조 엔진)도 쓴다."""
        rec = {"purpose": purpose, "request": request, "served_by": served_by, "usage": usage, "output": output}
        if batch_id:
            rec["batch_id"] = batch_id
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        (self.cache_dir / f"{key}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1),
                                                    encoding="utf-8")

    def json(self, *, role: str, system: str, user: str, schema: dict, purpose: str,
             max_tokens: int = 4096, effort: str = "low", cache_system: bool = False) -> dict:
        """구조화 출력(JSON 스키마) 한 번 호출. 캐시 적중이면 저장된 결과를 돌려준다."""
        key, request = self.prepare(role=role, system=system, user=user, schema=schema, max_tokens=max_tokens,
                                    effort=effort, cache_system=cache_system)
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            rec = json.loads(path.read_text(encoding="utf-8"))
            self._log(purpose, request["model"], key, rec["usage"], cached=True, latency_s=0.0)
            return rec["output"]
        if self.offline:
            raise LLMCacheMiss(f"녹화된 응답 없음({purpose}, {key[:12]}). XCHECK_RECORD=1 로 다시 녹화하세요.")

        t0 = time.monotonic()
        resp = self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **request)
        latency = round(time.monotonic() - t0, 2)
        if resp.stop_reason == "refusal":
            raise LLMRefusal(f"{purpose}: {resp.stop_details}")
        output = json.loads(response_text(resp))
        self.store(key, purpose=purpose, request=request, served_by=resp.model, usage=usage_of(resp),
                   output=output, latency_s=latency)
        return output

    def create(self, *, purpose: str, log: dict | None = None, max_retries: int | None = None, **request):
        """도구 루프처럼 대화를 직접 이어 가는 호출 한 번. 응답을 그대로 돌려준다(거절 확인은 부르는 쪽).
        캐시하지 않는다. 비용 로그에는 log 의 칸(에이전트, 단계 등)을 덧붙인다. max_retries 는 SDK 자동 재시도 횟수
        (None 이면 SDK 기본값)."""
        if self.offline:
            raise LLMCacheMiss(f"오프라인 모드에서는 대화 호출을 할 수 없습니다({purpose}).")
        client = self.client if max_retries is None else self.client.with_options(max_retries=max_retries)
        t0 = time.monotonic()
        resp = client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **request)
        self._log(purpose, resp.model, "", usage_of(resp), cached=False, latency_s=round(time.monotonic() - t0, 2),
                  cost=message_cost(resp), **(log or {}))
        return resp

    def count_tokens(self, **request) -> int:
        """입력 토큰 수(Anthropic 의 어림값, 무료). request 는 create 와 같되 max_tokens 는 뺀다."""
        if self.offline:
            raise LLMCacheMiss("오프라인 모드에서는 토큰을 셀 수 없습니다.")
        client = self.client.with_options(timeout=20, max_retries=1)
        return client.beta.messages.count_tokens(betas=[FALLBACK_BETA], **request).input_tokens

    @property
    def client(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic()
        return self._client

    def _log(self, purpose: str, model: str, key: str, usage: dict, *, cached: bool, latency_s: float,
             batch: bool = False, cost: float | None = None, **extra) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        line = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "purpose": purpose,
            "model": model, "key": key[:16], "cached": cached, "latency_s": latency_s, **usage,
            "cost_usd": 0.0 if cached else cost_usd(model, usage, batch=batch) if cost is None else cost,
            **({"batch": True} if batch else {}), **extra,
            **({"tag": self.tag} if self.tag else {}),
        }
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")

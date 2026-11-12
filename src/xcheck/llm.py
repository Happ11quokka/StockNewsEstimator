"""단일 LLM 어댑터. 모든 Anthropic 호출은 여기를 거친다.

- 응답 캐시: 요청 본문(모델·시스템·입력·스키마…)의 SHA-256 을 키로 JSON 파일 하나씩 저장.
  같은 입력은 다시 돌려도 돈이 들지 않고, 테스트는 이 캐시를 녹화본으로 재생한다.
- 오프라인 모드(XCHECK_LLM_OFFLINE=1): 캐시에 없으면 네트워크로 가지 않고 LLMCacheMiss.
- 토큰·비용 로그: 호출마다 JSONL 한 줄(캐시 적중은 비용 0).

환경 변수(호출 시점에 읽음)
  XCHECK_LLM_CACHE   캐시 디렉터리 (기본 data/llm_cache)
  XCHECK_LLM_LOG     로그 파일 (기본 runs/llm_calls.jsonl)
  XCHECK_LLM_OFFLINE 1 이면 재생 전용
  XCHECK_MODEL_EXTRACT / XCHECK_MODEL_BULK / XCHECK_MODEL_JUDGE  역할별 모델 덮어쓰기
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
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
}

CACHE_WRITE_MULT = 1.25

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMCacheMiss(RuntimeError):
    """오프라인 모드에서 녹화본이 없을 때."""


class LLMRefusal(RuntimeError):
    pass


def model_for(role: str) -> str:
    return os.environ.get(f"XCHECK_MODEL_{role.upper()}", DEFAULT_MODELS[role])


def models() -> dict[str, str]:
    return {role: model_for(role) for role in DEFAULT_MODELS}


def cost_usd(model: str, usage: dict[str, int]) -> float:
    p_in, p_out, p_cache = PRICES.get(model, (0.0, 0.0, 0.0))
    return round((usage.get("input_tokens", 0) * p_in
                  + usage.get("output_tokens", 0) * p_out
                  + usage.get("cache_read_input_tokens", 0) * p_cache
                  + usage.get("cache_creation_input_tokens", 0) * p_in * CACHE_WRITE_MULT) / 1e6, 6)


@dataclass
class LLM:
    cache_dir: Path
    log_path: Path
    offline: bool = False
    _client: Any = field(default=None, repr=False)

    @classmethod
    def from_env(cls) -> "LLM":
        return cls(
            cache_dir=Path(os.environ.get("XCHECK_LLM_CACHE", config.DATA_DIR / "llm_cache")),
            log_path=Path(os.environ.get("XCHECK_LLM_LOG", config.ROOT / "runs/llm_calls.jsonl")),
            offline=os.environ.get("XCHECK_LLM_OFFLINE") == "1",
        )

    def json(self, *, role: str, system: str, user: str, schema: dict, purpose: str,
             max_tokens: int = 4096, effort: str = "low", cache_system: bool = False) -> dict:
        """구조화 출력(JSON 스키마) 한 번 호출. 캐시 적중이면 저장된 결과를 돌려준다.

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
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            rec = json.loads(path.read_text(encoding="utf-8"))
            self._log(purpose, model, key, rec["usage"], cached=True, latency_s=0.0)
            return rec["output"]
        if self.offline:
            raise LLMCacheMiss(f"녹화된 응답 없음({purpose}, {key[:12]}). XCHECK_RECORD=1 로 다시 녹화하세요.")

        t0 = time.monotonic()
        resp = self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **request)
        latency = round(time.monotonic() - t0, 2)
        if resp.stop_reason == "refusal":
            raise LLMRefusal(f"{purpose}: {resp.stop_details}")
        text = next(b.text for b in resp.content if b.type == "text")
        output = json.loads(text)
        usage = {k: getattr(resp.usage, k, 0) or 0 for k in
                 ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")}
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "purpose": purpose, "request": request, "served_by": resp.model,
            "usage": usage, "output": output,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        self._log(purpose, resp.model, key, usage, cached=False, latency_s=latency)
        return output

    @property
    def client(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic()
        return self._client

    def _log(self, purpose: str, model: str, key: str, usage: dict, *, cached: bool, latency_s: float) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        line = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "purpose": purpose,
            "model": model, "key": key[:16], "cached": cached, "latency_s": latency_s, **usage,
            "cost_usd": 0.0 if cached else cost_usd(model, usage),
        }
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")

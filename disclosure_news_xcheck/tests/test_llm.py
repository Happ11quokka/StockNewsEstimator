"""LLM 어댑터: 비용 계산과 시스템 프롬프트 캐시(judge 대량 호출용). Anthropic SDK 는 가짜 클라이언트로 바꾼다."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from xcheck.llm import LLM, cost_usd


def test_cost_counts_cache_writes_at_one_and_a_quarter_input_price():
    usage = {"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 2000,
             "cache_creation_input_tokens": 4000}
    # opus 5.5: 입력 $4, 출력 $20, 캐시 읽기 $0.20, 캐시 쓰기 $5 (/1M)
    assert cost_usd("claude-opus-5-5", usage) == pytest.approx(0.0264)


class FakeClient:
    def __init__(self):
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.requests.append(kw)
        usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0,
                                cache_creation_input_tokens=600)
        return SimpleNamespace(stop_reason="end_turn", model=kw["model"], usage=usage,
                               content=[SimpleNamespace(type="text", text=json.dumps({"ok": True}))])


def test_cache_system_marks_the_system_prompt_as_a_cache_breakpoint(tmp_path):
    client = FakeClient()
    llm = LLM(cache_dir=tmp_path / "c", log_path=tmp_path / "log.jsonl", _client=client)
    llm.json(role="judge", system="가이드", user="입력", schema={"type": "object"}, purpose="t",
             cache_system=True)

    [req] = client.requests
    assert req["system"] == [{"type": "text", "text": "가이드", "cache_control": {"type": "ephemeral"}}]
    [line] = (tmp_path / "log.jsonl").read_text().splitlines()
    assert json.loads(line)["cache_creation_input_tokens"] == 600


def test_without_cache_system_the_request_and_cache_key_are_unchanged(tmp_path):
    client = FakeClient()
    llm = LLM(cache_dir=tmp_path / "c", log_path=tmp_path / "log.jsonl", _client=client)
    llm.json(role="extract", system="s", user="u", schema={"type": "object"}, purpose="t")
    assert client.requests[0]["system"] == "s"

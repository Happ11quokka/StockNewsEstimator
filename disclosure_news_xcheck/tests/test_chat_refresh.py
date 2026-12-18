"""챗봇에서 수동 갱신(티켓 10): 갱신 도구는 갱신 훅이 있을 때만 생기고, 쿨다운 안에서는 다시 시작하지 않는다."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from test_analyze import paths  # noqa: F401 (픽스처)
from test_web import live  # noqa: F401 (픽스처)
from xcheck.timeutil import KST
from xcheck.web import app as web_app
from xcheck.web import chat


class FakeRefresher:
    def __init__(self, running=False):
        self.running, self.starts = running, 0

    def run_in_background(self) -> bool:
        if self.running:
            return False
        self.starts += 1
        self.running = True
        return True

    def status(self) -> dict:
        return {"running": self.running, "next_run": "2026-12-18T18:30", "times_kst": ["07:30", "18:30"],
                "last": None, "last_success_at": "2026-12-18T14:23"}


def test_refresh_tools_exist_only_when_a_refresh_hook_is_given(live, paths):  # noqa: F811
    without = {t.name for t in chat.make_tools(live, paths.data_dir)}
    assert "start_refresh" not in without and "refresh_status" not in without

    calls = []
    hook = chat.RefreshHook(start=lambda: calls.append(1) or {"started": True},
                            status=lambda: {"running": False})
    tools = {t.name: t for t in chat.make_tools(live, paths.data_dir, refresh=hook)}
    assert {"start_refresh", "refresh_status"} <= set(tools)
    assert json.loads(tools["start_refresh"].call({}))["started"] is True and calls == [1]
    assert json.loads(tools["refresh_status"].call({})) == {"running": False}
    # 분석·판정을 시작하는 도구는 여전히 없다
    assert not any(w in n for n in tools for w in ("analyze_company", "judge"))


def test_chat_refresh_hook_starts_once_then_waits_for_the_cooldown(monkeypatch):
    fake = FakeRefresher()
    monkeypatch.setattr(web_app, "refresher", fake)
    now = [datetime(2026, 12, 18, 15, 0, tzinfo=KST)]
    monkeypatch.setattr(web_app, "now_kst", lambda: now[0])
    monkeypatch.setattr(web_app, "_last_chat_refresh", None)
    hook = web_app.chat_refresh_hook()

    first = hook.start()
    assert first["started"] is True and fake.starts == 1

    fake.running = False
    now[0] += timedelta(minutes=3)
    again = hook.start()
    assert again["started"] is False and "분 뒤" in again["message"] and fake.starts == 1

    now[0] += web_app.CHAT_REFRESH_COOLDOWN
    assert hook.start()["started"] is True and fake.starts == 2


def test_chat_refresh_hook_reports_running_and_missing_refresher(monkeypatch):
    monkeypatch.setattr(web_app, "_last_chat_refresh", None)
    monkeypatch.setattr(web_app, "refresher", FakeRefresher(running=True))
    busy = web_app.chat_refresh_hook().start()
    assert busy["started"] is False and "이미" in busy["message"]

    monkeypatch.setattr(web_app, "refresher", None)
    off = web_app.chat_refresh_hook()
    assert off.start()["started"] is False and off.status()["available"] is False


def test_previous_answers_tool_calls_are_shown_to_the_model(live, paths, tmp_path, monkeypatch):  # noqa: F811
    # 다음 턴에 모델이 앞 답의 도구 호출을 못 봐서 "그때는 도구를 부르지 않았다"고 잘못 정정하던 문제
    from test_chat_readonly import fake_client

    monkeypatch.setenv("XCHECK_LLM_LOG", str(tmp_path / "calls.jsonl"))
    seen = {}
    chat.answer(live, [{"role": "user", "content": "지금 새 공시 갱신해줘"},
                       {"role": "assistant", "content": "갱신을 시작했습니다.", "tools": ["start_refresh"]},
                       {"role": "user", "content": "뉴스도 생겼어?"}],
                client=fake_client(seen), data_dir=paths.data_dir)

    prev = seen["messages"][1]
    assert prev["role"] == "assistant" and "갱신을 시작했습니다." in prev["content"]
    assert "start_refresh" in prev["content"] and chat.TOOL_RECORD_MARK in prev["content"]
    assert "tools" not in prev  # API 로는 role/content 만
    assert seen["messages"][0] == {"role": "user", "content": "지금 새 공시 갱신해줘"}  # 질문에는 붙이지 않는다
    assert chat.TOOL_RECORD_MARK in seen["system"]  # 표시의 뜻을 시스템 프롬프트가 설명


def test_chat_route_accepts_tool_names_on_assistant_messages_and_rejects_junk():
    ok = web_app.ChatMessage(role="assistant", content="답", tools=["start_refresh", "refresh_status"])
    assert ok.tools == ["start_refresh", "refresh_status"]
    import pydantic
    import pytest
    with pytest.raises(pydantic.ValidationError):
        web_app.ChatMessage(role="assistant", content="답", tools=["<script>"])

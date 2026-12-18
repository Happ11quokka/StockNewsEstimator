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

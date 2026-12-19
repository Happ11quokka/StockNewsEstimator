"""기업별 실시간 분석 08: 챗봇은 Sonnet 5.5 + 작은 출력 상한, 분석된 결과만 조회(분석 시작 도구 없음),
분석 안 된 기업은 검색창 안내, 비용은 하루 장부에(상한이면 LLM 을 부르지 않고 거절).
LLM 은 가짜 tool runner(받은 인자 기록, 필요하면 도구를 직접 부름). 분석 결과는 임시 데이터 폴더에 저장한다."""
from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from test_analyze import fake_dart, paths, run  # noqa: F401 (픽스처)
from test_web import live  # noqa: F401 (픽스처)
from xcheck.web import analyze as az
from xcheck.web import app as web_app
from xcheck.web import chat
from xcheck.web.cost_ledger import CostLedger, ledger_path
from xcheck.timeutil import KST


def _verdict(label, rcept="20261002800245"):
    return {"claim": {"id": "c1", "article_id": "x", "field": "계약금액", "value": 672_200_000_000.0, "unit": "원",
                      "span": "6722억원", "kind": "사실"},
            "label": label, "reason": "공시와 같음", "corrected_after": False,
            "evidence": [{"rcept_no": rcept, "field": "계약금액(원)", "value": "672200000000",
                          "rcept_dt": "2026-10-02", "note": None, "url": f"https://dart/{rcept}"}]}


ANALYSIS = {
    "kind": "analysis", "as_of": "2026-11-13", "since": "2026-08-15",
    "company": {"corp_code": "00126478", "corp_name": "삼성중공업", "stock_code": "010140", "eng_name": None},
    "no_contract_filings": False, "recent_filings": [], "cost_usd": 0.01, "skipped": [], "skipped_articles": 0,
    "articles": {"found": 1, "judged": 1, "cached": 0, "skipped": 0, "failed": 0, "unjudged": 0},
    "prior_labels": {"articles": 1, "only": 0}, "daily_cap_reached": False, "budget": {}, "notice": None,
    "filings": [{
        "rcept_no": "20261002800245", "rcept_dt": "2026-10-02", "status": "체결", "contract_name": "LNG운반선 2척",
        "counterparty": "아시아 지역 선주", "amount_krw": 672_200_000_000.0, "sales_ratio": 6.7,
        "start_date": "2026-10-01", "end_date": "2029-06-30", "pending": False,
        "filings": [{"rcept_no": "20261002800245", "rcept_dt": "2026-10-02", "status": "체결",
                     "url": "https://dart/20261002800245"}],
        "articles": [{"url": "http://news/lng-0", "title": "삼성중공업, LNG운반선 6722억 수주",
                      "description": "본문 요약", "published_at": "2026-10-02T09:00:00+09:00", "link": "http://news/lng-0",
                      "as_of": "2026-10-02",
                      "judgments": [{"source": "engine", "source_label": "엔진", "status": "judged",
                                     "verdicts": [_verdict("일치")], "as_of": "2026-10-02"},
                                    {"source": "opus", "source_label": "이전 판정(Opus)", "status": "prior",
                                     "verdicts": [_verdict("불일치")], "as_of": "2026-10-02"}]}],
    }],
}


# ---------- 분석 결과 저장 (06 의 열린 점: 판정 캐시는 URL 키라 기업 단위 조회가 안 됨) ----------

def test_finished_analysis_is_saved_per_company_and_read_back(fake_dart, paths):  # noqa: F811
    res = run("삼성중공업", fake_dart, paths)

    saved = az.load_analysis(paths, "010140")
    assert saved is not None and saved["saved_at"]
    assert {k: v for k, v in saved.items() if k != "saved_at"} == json.loads(json.dumps(res.to_json()))
    assert [a["company"]["stock_code"] for a in az.list_analyses(paths)] == ["010140"]
    assert az.load_analysis(paths, "005930") is None


# ---------- 모델 · 도구 ----------

class FakeRunner:
    def __init__(self, messages):
        self.messages = messages

    def __iter__(self):
        return iter(self.messages)


def _msg(blocks, stop="end_turn", model=chat.MODEL):
    usage = SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0,
                            cache_creation_input_tokens=0)
    return SimpleNamespace(content=blocks, stop_reason=stop, usage=usage, model=model)


def fake_client(seen: dict, *, call: tuple[str, dict] | None = None):
    """tool_runner 인자를 seen 에 남긴다. call=(도구 이름, 입력)이면 그 도구를 실제로 부르고 결과의 message 를 답으로."""

    def tool_runner(**kw):
        seen.update(kw)
        seen["calls"] = seen.get("calls", 0) + 1
        text = "답"
        if call:
            tool = next(t for t in kw["tools"] if t.name == call[0])
            seen["tool_result"] = json.loads(tool.call(call[1]))
            text = seen["tool_result"].get("message") or "분석 결과가 있습니다"
        return FakeRunner([_msg([SimpleNamespace(type="tool_use", name=call[0] if call else "x")], "tool_use"),
                           _msg([SimpleNamespace(type="text", text=text)])])

    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(tool_runner=tool_runner)))


@pytest.fixture(autouse=True)
def _llm_log(tmp_path, monkeypatch):
    monkeypatch.setenv("XCHECK_LLM_LOG", str(tmp_path / "calls.jsonl"))


def test_chat_uses_sonnet_5_5_with_a_small_output_cap(live, paths):  # noqa: F811
    seen = {}
    out = chat.answer(live, [{"role": "user", "content": "안녕"}], client=fake_client(seen), data_dir=paths.data_dir)

    assert seen["model"] == "claude-sonnet-5-5" == chat.MODEL
    assert seen["max_tokens"] == chat.MAX_TOKENS and seen["max_tokens"] < 16000
    assert seen["fallbacks"] == "default"
    assert out["model"] == "claude-sonnet-5-5" and out["cost_usd"] > 0


def test_tools_only_read_analysed_results_and_none_starts_an_analysis(live, paths):  # noqa: F811
    names = {t.name for t in chat.make_tools(live, paths.data_dir)}
    assert names == {"list_companies", "search_disclosures", "search_news", "get_article", "live_stats",
                     "list_analyzed_companies", "get_company_analysis"}
    assert not any(w in n for n in names for w in ("analyze_company", "start", "run", "refresh", "judge"))


def test_analysis_tool_returns_engine_and_prior_opus_verdicts_of_a_saved_analysis(live, paths):  # noqa: F811
    az.save_analysis(paths, ANALYSIS)
    tools = {t.name: t for t in chat.make_tools(live, paths.data_dir)}

    listed = json.loads(tools["list_analyzed_companies"].call({}))
    assert [(c["corp_name"], c["stock_code"], c["as_of"]) for c in listed["companies"]] == [
        ("삼성중공업", "010140", "2026-11-13")]
    for query in ("삼성중공업", "010140", "삼성 중공업"):
        got = json.loads(tools["get_company_analysis"].call({"company": query}))
        assert got["analyzed"] is True and got["company"]["stock_code"] == "010140", query
    card = got["cards"][0]
    assert card["rcept_no"] == "20261002800245" and card["amount_krw"] == 672_200_000_000.0
    js = card["articles"][0]["judgments"]
    assert [(j["source_label"], [v["label"] for v in j["verdicts"]]) for j in js] == [
        ("엔진", ["일치"]), ("이전 판정(Opus)", ["불일치"])]
    assert js[0]["verdicts"][0]["evidence"] == ["20261002800245"]


def test_unanalysed_company_question_is_pointed_to_a_proposal(live, paths):  # noqa: F811
    seen = {}
    out = chat.answer(live, [{"role": "user", "content": "삼성전자 공시 기사 맞아?"}], data_dir=paths.data_dir,
                      client=fake_client(seen, call=("get_company_analysis", {"company": "삼성전자"})))

    assert seen["tool_result"]["analyzed"] is False
    assert "propose_task" in seen["tool_result"]["message"] and "propose_task" in chat.SYSTEM and out["text"]
    assert seen["tool_result"]["company"]["stock_code"] == "005930"  # 상장사 목록으로 이름은 알아본다


# ---------- 비용 장부 ----------

@pytest.fixture
def http(live, paths, monkeypatch):  # noqa: F811
    led = CostLedger(ledger_path(paths.data_dir), clock=lambda: datetime(2026, 11, 13, 10, tzinfo=KST))
    seen: dict = {}
    monkeypatch.setattr(web_app, "data", lambda: live)
    monkeypatch.setattr(web_app, "cost_ledger", lambda: led)
    monkeypatch.setattr(web_app, "chat_client", lambda: fake_client(seen))
    return SimpleNamespace(client=TestClient(web_app.app), ledger=led, seen=seen)


def ask(http):
    return http.client.post("/api/chat", json={"messages": [{"role": "user", "content": "불일치 기사?"}]})


def test_chat_cost_is_added_to_the_daily_ledger(http):
    r = ask(http)

    assert r.status_code == 200 and http.seen["calls"] == 1
    assert http.ledger.spent_today() == pytest.approx(r.json()["cost_usd"]) and r.json()["cost_usd"] > 0
    assert http.client.get("/api/refresh").json()["cost"]["spent_usd"] == pytest.approx(r.json()["cost_usd"])


def test_daily_cap_refuses_the_chat_without_calling_the_llm(http):
    http.ledger.record(5.0, kind="analysis")

    r = ask(http)

    assert r.status_code == 200 and "calls" not in http.seen
    body = r.json()
    assert body["refused"] == "daily_cap" and "내일" in body["text"] and body["cost_usd"] == 0
    assert http.ledger.spent_today() == pytest.approx(5.0)


def test_chat_is_refused_when_the_rest_of_the_day_cannot_cover_one_answer(http):
    http.ledger.record(5.0 - web_app.CHAT_ESTIMATE_USD / 2, kind="analysis")

    body = ask(http).json()

    assert body["refused"] == "daily_cap" and "calls" not in http.seen


def test_chat_cost_is_recorded_even_when_the_tool_loop_fails_midway(http, monkeypatch):
    import anthropic
    import httpx

    class Failing:
        def __iter__(self):
            yield _msg([SimpleNamespace(type="tool_use", name="x")], "tool_use")
            raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))

    monkeypatch.setattr(web_app, "chat_client", lambda: SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(
        tool_runner=lambda **kw: Failing()))))

    r = ask(http)

    assert r.status_code == 502
    one_message = (1000 * 2.00 + 200 * 10.00) / 1e6  # Sonnet 5.5 단가, 첫 응답 하나
    assert http.ledger.spent_today() == pytest.approx(one_message)
    assert http.ledger.remaining() == pytest.approx(5.0 - one_message)  # 예약은 풀렸다


ONE_MESSAGE = (1000 * 2.00 + 200 * 10.00) / 1e6  # Sonnet 5.5 단가로 응답 하나(_msg)


def _runner_client(messages_then):
    """tool_runner 가 messages_then() 제너레이터를 돌려주는 클라이언트."""
    return lambda: SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(
        tool_runner=lambda **kw: messages_then())))


def test_answer_stops_the_tool_loop_once_its_budget_is_spent(live, paths):  # noqa: F811
    pulled = []

    def runner():
        for i in range(4):
            pulled.append(i)
            yield _msg([SimpleNamespace(type="tool_use", name="x")], "tool_use")

    out = chat.answer(live, [{"role": "user", "content": "q"}], client=_runner_client(runner)(),
                      data_dir=paths.data_dir, budget_usd=1.5 * ONE_MESSAGE)

    assert pulled == [0, 1]  # 두 번째 응답에서 예산에 닿아 세 번째는 부르지 않는다
    assert out["stopped"] == "budget" and chat.BUDGET_NOTICE in out["text"]
    assert out["cost_usd"] == pytest.approx(2 * ONE_MESSAGE)


def test_http_chat_stops_at_its_reservation_and_counts_spend_once_while_running(http, monkeypatch):
    monkeypatch.setattr(web_app, "CHAT_ESTIMATE_USD", 1.5 * ONE_MESSAGE)
    seen_remaining = []

    def runner():
        yield _msg([SimpleNamespace(type="tool_use", name="x")], "tool_use")
        seen_remaining.append(http.ledger.remaining())
        yield _msg([SimpleNamespace(type="tool_use", name="x")], "tool_use")
        raise AssertionError("예약에 닿았으면 더 부르지 않는다")

    monkeypatch.setattr(web_app, "chat_client", _runner_client(runner))
    body = ask(http).json()

    # 도는 동안: 상한 - 예약(1.5 응답분)만 빠진다(쓴 1 응답분을 예약과 겹쳐 세지 않음)
    assert seen_remaining == [pytest.approx(5.0 - 1.5 * ONE_MESSAGE)]
    assert body["stopped"] == "budget"
    assert http.ledger.spent_today() == pytest.approx(2 * ONE_MESSAGE)  # 끝나면 실제 비용만
    assert http.ledger.remaining() == pytest.approx(5.0 - 2 * ONE_MESSAGE)


def test_http_chat_records_the_model_that_actually_answered(http, monkeypatch):
    import sqlite3

    def runner():
        yield _msg([SimpleNamespace(type="text", text="답")], model="claude-opus-5-5")  # fallback 모델이 답함

    monkeypatch.setattr(web_app, "chat_client", _runner_client(runner))
    body = ask(http).json()

    assert body["model"] == "claude-opus-5-5"
    with sqlite3.connect(http.ledger.path) as con:
        assert [r[0] for r in con.execute("select note from spend where kind='chat'")] == ["claude-opus-5-5"]

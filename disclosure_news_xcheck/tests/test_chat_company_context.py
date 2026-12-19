"""09: 기업 분석 화면과 챗봇을 한 화면으로. 화면은 지금 보고 있는 기업(stock_code/corp_code)을 챗 요청에 실어 보내고,
서버는 그 기업의 저장된 분석 요약(get_company_analysis 와 같은 요약)을 시스템 프롬프트에 넣는다.
분석이 없으면 '아직 분석 안 됨', 분석이 돌고 있으면 '분석 중'을 알린다. 기업이 없으면 지금과 같다.
챗봇은 여전히 분석을 시작하지 않는다(도구 집합 그대로). LLM 은 가짜 tool runner."""
from __future__ import annotations

import json
import threading

import pytest

from conftest import page_text
from test_analyze import paths  # noqa: F401 (픽스처)
from test_chat_readonly import ANALYSIS, fake_client, http  # noqa: F401 (픽스처)
from test_web import live  # noqa: F401 (픽스처)
from xcheck.web import analyze as az
from xcheck.web import app as web_app
from xcheck.web import chat

SHI = {"stock_code": "010140", "corp_code": "00126478", "corp_name": "삼성중공업"}


@pytest.fixture(autouse=True)
def _llm_log(tmp_path, monkeypatch):
    monkeypatch.setenv("XCHECK_LLM_LOG", str(tmp_path / "calls.jsonl"))


@pytest.fixture(autouse=True)
def _jobs(monkeypatch):
    monkeypatch.setattr(web_app, "jobs", az.Jobs())


def ask(http, company=None, q="이 기사 왜 불일치야?"):  # noqa: F811
    body = {"messages": [{"role": "user", "content": q}]}
    if company is not None:
        body["company"] = company
    return http.client.post("/api/chat", json=body)


def test_chat_about_the_shown_company_gets_its_saved_analysis_summary_in_context(http, paths):  # noqa: F811
    az.save_analysis(paths, ANALYSIS)

    r = ask(http, {"stock_code": "010140", "corp_code": "00126478"})

    assert r.status_code == 200
    system = http.seen["system"]
    assert system.startswith(chat.SYSTEM)  # 기본 규칙은 그대로, 뒤에 기업 맥락
    ctx = system[len(chat.SYSTEM):]
    assert "삼성중공업" in ctx and "010140" in ctx and "2026-11-13" in ctx
    assert "20261002800245" in ctx and "불일치" in ctx and "이전 판정(Opus)" in ctx and "엔진" in ctx
    # 화면용 칸(기사 요약·링크·pending)은 넣지 않는다 — 토큰을 늘리지 않게 요약만
    assert "본문 요약" not in ctx and "pending" not in ctx and "description" not in ctx
    payload = json.loads(ctx.strip().splitlines()[-1])  # 마지막 줄: 한 줄 JSON 요약
    assert payload == chat.analysis_brief(az.load_analysis(paths, "010140"))
    # 조회 도구 + 수동 갱신 도구(티켓 10). 제안·보관함 도구. LLM 비용이 드는 일을 시작하는 도구는 없음
    assert {t.name for t in http.seen["tools"]} == {"list_companies", "search_disclosures", "search_news", "get_article",
                                                    "live_stats", "list_analyzed_companies", "get_company_analysis",
                                                    "start_refresh", "refresh_status", "propose_task", "list_library", "read_result",
                                                    "recalculate_report"}


def test_corp_code_alone_finds_the_saved_analysis(http, paths):  # noqa: F811
    az.save_analysis(paths, ANALYSIS)

    assert ask(http, {"corp_code": "00126478"}).status_code == 200

    assert "20261002800245" in http.seen["system"][len(chat.SYSTEM):]


def test_unanalysed_company_is_said_to_be_not_analysed_yet(http, paths):  # noqa: F811
    r = ask(http, {"stock_code": "005930", "corp_code": "00126380", "corp_name": "삼성전자"})

    assert r.status_code == 200 and http.seen["calls"] == 1
    ctx = http.seen["system"][len(chat.SYSTEM):]
    assert "005930" in ctx and "삼성전자" in ctx and "아직 분석되지 않았" in ctx
    assert "20261002800245" not in ctx


def test_company_with_a_running_analysis_is_said_to_be_still_running(http, paths):  # noqa: F811
    release = threading.Event()

    def run(job):
        release.wait(5)
        raise az.AnalysisError("filings", "테스트 끝")

    job, _ = web_app.jobs.start_or_join("00126478", SHI, run)
    try:
        ask(http, {"stock_code": "010140", "corp_code": "00126478"})
        ctx = http.seen["system"][len(chat.SYSTEM):]
        assert "진행 중" in ctx and "20261002800245" not in ctx

        az.save_analysis(paths, ANALYSIS)  # 예전 저장본이 있으면 함께 주되, 새 분석이 돌고 있다고 알린다
        ask(http, {"stock_code": "010140"})
        ctx = http.seen["system"][len(chat.SYSTEM):]
        assert "진행 중" in ctx and "20261002800245" in ctx
    finally:
        release.set()


def test_without_a_company_the_chat_behaves_as_before(http, paths):  # noqa: F811
    az.save_analysis(paths, ANALYSIS)

    assert ask(http).status_code == 200

    assert http.seen["system"] == chat.SYSTEM


@pytest.mark.parametrize("company", [{"stock_code": "../x"}, {"corp_code": "abc"}, {"stock_code": "1234567"}])
def test_malformed_company_codes_are_rejected(http, company):  # noqa: F811
    assert ask(http, company).status_code == 422
    assert "calls" not in http.seen


def test_daily_cap_still_refuses_before_reading_the_company(http, paths):  # noqa: F811
    http.ledger.record(5.0, kind="analysis")

    body = ask(http, {"stock_code": "010140"}).json()

    assert body["refused"] == "daily_cap" and "calls" not in http.seen


def test_page_is_one_chat_with_a_document_panel(http):  # noqa: F811
    html = page_text()
    assert 'id="composer"' in http.client.get("/").text and 'id="view"' in http.client.get("/").text
    assert "body.document" in html  # 패널에 열린 문서를 실어 보냄
    assert "body.company" in html  # 챗 요청에 현재 기업을 실어 보냄


def test_company_whose_stock_code_has_letters_can_be_asked_about(http, paths):  # noqa: F811
    az.save_analysis(paths, {**ANALYSIS, "company": {"stock_code": "0126Z0", "corp_code": "01234567", "corp_name": "에이비씨"}})
    assert ask(http, {"stock_code": "0126Z0", "corp_code": "01234567"}).status_code == 200
    ctx = http.seen["system"][len(chat.SYSTEM):]
    assert "0126Z0" in ctx and "20261002800245" in ctx
    assert ask(http, {"stock_code": "0126z0x"}).status_code == 422

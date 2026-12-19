"""오류 문구, 상태 파일, 로그에 요청의 인증값이 남지 않는다. OpenDART 는 인증키를 주소로 받아 httpx 예외 문구에 주소째 들어간다."""
from __future__ import annotations

import json
import logging
import sqlite3
import time
import traceback
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from test_analyze import FakeDart, paths  # noqa: F401 (픽스처)
from xcheck.dart_api import DartApiError, DartClient
from xcheck.web import analyze, chat
from xcheck.web import app as web_app
from xcheck.web import refresh as rf
from xcheck.web.runtime import Clients

KEY = "fake0dart0key0for0tests0only0000000000ab"
BASE = "https://opendart.fss.or.kr/api/"
URL = f"{BASE}list.json?crtfc_key={KEY}&corp_code=1"


def failing_client(failure):
    def handler(req):
        if isinstance(failure, int):
            return httpx.Response(failure, headers={"location": f"/error1.html?crtfc_key={KEY}"} if failure == 302 else {})
        raise failure(f"failed: {req.url}", request=req)
    return DartClient(KEY, http=httpx.Client(transport=httpx.MockTransport(handler), base_url=BASE), delay=0)


class LeakyDart:
    """주소가 든 예외를 그대로 던지는 대역. 클라이언트가 놓쳐도 내보내는 곳에서 가리는지 본다."""
    calls = 0

    def _fail(self, *a, **kw):
        req = httpx.Request("GET", URL)
        raise httpx.HTTPStatusError(f"Server error '500' for url '{URL}'", request=req, response=httpx.Response(500, request=req))

    list_filings = document = corp_code_xml = _fail


def everything_in(e, seen=()):
    """예외에서 글로 꺼낼 수 있는 것 전부: 문구, 요청과 응답의 주소, 이어진 예외, traceback."""
    if e is None or e in seen:
        return ""
    resp = getattr(e, "response", None)
    parts = [str(e), repr(e), repr(e.args), "".join(traceback.format_exception(e)), str(getattr(e, "_request", None) and e.request.url),
             str(resp is not None and (resp.request.url, resp.headers, resp.next_request and resp.next_request.url))]
    return "\n".join(parts) + everything_in(e.__cause__, (*seen, e)) + everything_in(e.__context__, (*seen, e))


@pytest.mark.parametrize("failure, kind", [
    (400, httpx.HTTPStatusError), (500, httpx.HTTPStatusError), (302, httpx.HTTPStatusError),
    (httpx.ConnectError, httpx.ConnectError), (httpx.ReadTimeout, httpx.ReadTimeout)])
@pytest.mark.parametrize("call", [lambda c: c.list_filings("1", "20260101", "20260102"), lambda c: c.document("1"),
                                  lambda c: c.corp_code_xml()])
def test_client_errors_keep_their_kind_but_not_the_key(failure, kind, call):
    with pytest.raises(kind) as e:
        call(failing_client(failure))
    assert KEY not in everything_in(e.value) and "crtfc_key" not in str(e.value)
    if isinstance(failure, int):
        assert e.value.response.status_code == failure and str(failure) in str(e.value)
        assert e.value.response.is_redirect is (failure == 302)


def test_api_level_errors_are_unchanged():
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"status": "020", "message": "한도 초과"})),
                        base_url=BASE)
    with pytest.raises(DartApiError, match="020: 한도 초과"):
        DartClient(KEY, http=http, delay=0).list_filings("1", "20260101", "20260102")


def test_request_log_does_not_hold_the_key(caplog):
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(httpx.HTTPStatusError):
            failing_client(500).list_filings("1", "20260101", "20260102")
    assert "list.json" in caplog.text and KEY not in caplog.text


# ---------- 내보내는 곳 ----------

@pytest.fixture(params=["client", "leaky"])
def dart(request):
    return failing_client(500) if request.param == "client" else LeakyDart()


@pytest.fixture
def http(monkeypatch, paths, dart):  # noqa: F811
    monkeypatch.setattr(web_app, "analysis_clients", lambda: Clients(lambda: dart, lambda: None, lambda: None))
    return TestClient(web_app.app)


def finished(http, job_id):
    for _ in range(500):
        j = http.get(f"/api/analyze/{job_id}").json()
        if j["status"] != "running":
            return j
        time.sleep(0.01)
    raise AssertionError("끝나지 않음")


def test_analyze_answers_do_not_hold_the_key(http, paths):  # noqa: F811
    j = finished(http, http.post("/api/analyze", json={"query": "삼성중공업"}).json()["job_id"])
    assert j["status"] == "error" and j["error"]["stage"] == "filings" and KEY not in json.dumps(j)
    paths.corp_list.unlink()
    r = http.post("/api/analyze", json={"query": "삼성중공업"})
    assert r.status_code == 502 and "상장사 목록" in r.text and KEY not in r.text


def test_refresh_status_and_its_file_do_not_hold_the_key(http, paths, dart, monkeypatch):  # noqa: F811
    with sqlite3.connect(paths.dart_db) as con:
        con.execute("insert into companies (corp_code, stock_code, corp_name, listed_name) values ('00126478','010140','삼성중공업','삼성중공업')")
    paths.corp_list.unlink()
    runner = rf.Refresher(paths.data_dir, [(7, 30)], clients=Clients(lambda: dart, None, None))
    monkeypatch.setattr(web_app, "refresher", runner)
    assert len(runner.run()["errors"]) == 2
    assert KEY not in paths.state.read_text(encoding="utf-8")
    shown = http.get("/api/refresh").text + json.dumps(web_app.chat_refresh_hook().status())
    assert "HTTPStatusError" in shown and KEY not in shown


def test_crash_in_refresh_is_recorded_without_the_key(paths, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rf, "refresh_once", lambda *a, **kw: LeakyDart()._fail())
    res = rf.Refresher(paths.data_dir, [(7, 30)]).run()
    assert "HTTPStatusError" in res["trace"] and KEY not in json.dumps(res) + paths.state.read_text(encoding="utf-8")


def test_key_already_saved_in_the_state_file_is_not_shown_and_is_removed_by_the_next_write(http, paths, monkeypatch):  # noqa: F811
    old = {"error": f"DART: HTTPStatusError: … for url '{URL}'", "errors": [f"… {URL[:-30]}"], "trace": URL}
    paths.state.write_text(json.dumps({"last": old, "history": [old, old]}), encoding="utf-8")
    monkeypatch.setattr(web_app, "refresher", rf.Refresher(paths.data_dir, [(7, 30)]))
    shown = http.get("/api/refresh").text + json.dumps(web_app.chat_refresh_hook().status())
    assert "HTTPStatusError" in shown and "crtfc_key=***" in shown and KEY[:8] not in shown
    rf.write_state(paths.state, {"finished_at": "2026-12-19T09:00:00+09:00"})
    assert KEY[:8] not in paths.state.read_text(encoding="utf-8")


def test_original_filing_error_on_a_card_does_not_hold_the_key(paths, dart_client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(analyze, "fetch_original_day", lambda *a: LeakyDart()._fail())
    r = analyze.analyze_company("삼성중공업", date(2026, 11, 13), data_dir=paths.data_dir,
                                clients=Clients(lambda: FakeDart(dart_client), lambda: None, lambda: None))
    assert any("원공시" in x and "HTTPStatusError" in x for x in r.skipped)
    assert KEY[:8] not in json.dumps(r.to_json(), default=str) + analyze.load_analysis(paths, "010140")["skipped"][0]


def test_key_in_an_already_saved_analysis_is_not_given_to_the_chatbot():
    brief = chat.analysis_brief({"company": {}, "skipped": [f"원공시 2025-09-24 받기: HTTPStatusError: {URL}"[:150]]})
    assert "원공시" in brief["skipped"][0] and KEY[:8] not in json.dumps(brief)


@pytest.mark.parametrize("name", ["NAVER_HUB_CLIENT_SECRET", "ANTHROPIC_API_KEY", "DART_API_KEY"])
def test_header_value_quoted_by_an_error_is_hidden_too(monkeypatch, name):
    """끝에 줄바꿈이 붙은 값은 보내기 전에 거절되며, 그 예외가 값을 그대로 인용한다."""
    monkeypatch.setenv(name, "fake-header-value\n")
    e = analyze.AnalysisError("articles", "LocalProtocolError: Illegal header value b'fake-header-value\\n'")
    assert "Illegal header value" in e.message and "fake-header-value" not in e.message + str(e)

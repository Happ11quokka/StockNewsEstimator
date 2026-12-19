"""챗봇 하나로(chat-desk): 제안, 카드, 보관함, 스트리밍. LLM 은 가짜이고 도구와 저장소는 실제다."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from test_analyze import paths  # noqa: F401 (픽스처)
from test_chat_readonly import ANALYSIS
from test_reports import site  # noqa: F401 (픽스처)
from test_web import live  # noqa: F401 (픽스처)
from xcheck.web import analyze as az
from xcheck.web import app as web_app
from xcheck.web import chat
from xcheck.web.desk import Desk


@pytest.fixture
def desk(site):  # noqa: F811
    return Desk(site.paths, web_app.report_jobs)


def call(desk, name, **args):
    out = next(t for t in desk.tools() if t.name == name).call(args)
    return json.loads(out)


class Model:
    """도구 하나를 부르고 답하는 가짜 모델. 실제 tool_runner 처럼 도구를 실행한다."""

    def __init__(self, *calls):
        self.calls, self.seen = list(calls), {}
        self.beta = SimpleNamespace(messages=SimpleNamespace(tool_runner=self.run))

    def run(self, **kw):
        self.seen.update(kw)
        usage = SimpleNamespace(input_tokens=100, output_tokens=10, cache_read_input_tokens=0, cache_creation_input_tokens=0)
        for name, args in self.calls:
            self.seen[name] = next(t for t in kw["tools"] if t.name == name).call(args)
            yield SimpleNamespace(content=[SimpleNamespace(type="tool_use", name=name)], stop_reason="tool_use", model="claude-sonnet-5-5", usage=usage)
        yield SimpleNamespace(content=[SimpleNamespace(type="text", text="답")], stop_reason="end_turn", model="claude-sonnet-5-5", usage=usage)


@pytest.fixture
def talk(site, live, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(web_app, "data", lambda: live)

    def _talk(model, text="질문", status=200, **body):
        monkeypatch.setattr(web_app, "chat_client", lambda: model)
        r = site.http.post("/api/chat/stream", json={"messages": [{"role": "user", "content": text}], **body})
        assert r.status_code == status, r.text
        return [json.loads(x) for x in r.text.splitlines()]
    return _talk


# ---------- 제안 ----------

def test_a_proposal_is_only_a_card_and_nothing_starts(site, talk):  # noqa: F811
    lines = talk(Model(("propose_task", {"kind": "valuation", "company": "삼성중공업"})))
    assert lines[0] == {"step": ["propose_task"]} and lines[-1]["done"]["text"] == "답"
    [card] = lines[-1]["done"]["cards"]
    assert card == {"type": "proposal", "kind": "valuation", "company": {"corp_name": "삼성중공업", "stock_code": "010140"}, "question": "", "article_id": ""}
    assert site.llm.requests == [] and site.http.get("/api/reports").json() == [] and site.ledger().status()["spent_usd"] < 0.01


def test_no_tool_can_spend_llm_money(desk, live, site):  # noqa: F811
    names = {t.name for t in chat.make_tools(live, site.paths.data_dir, None, desk)}
    assert {"propose_task", "recalculate_report"} <= names and not any(w in n for n in names for w in ("run", "begin", "analyze_"))
    for kind in ("contract_check", "research", "valuation", "news_report"):
        assert "아직 시작하지 않았습니다" in call(Desk(site.paths, web_app.report_jobs), "propose_task", kind=kind, company="삼성중공업")["note"]
    assert site.llm.requests == []


def test_one_proposal_per_answer_and_unclear_names_become_choices(desk):
    assert "ambiguous" in call(desk, "propose_task", kind="research", company="삼성", question="최근 상황은?")
    [card] = desk.cards
    assert card["type"] == "choices" and card["exact"] and len(card["companies"]) > 1 and card["question"] == "최근 상황은?"
    assert "이미" in call(desk, "propose_task", kind="valuation", company="삼성중공업")["error"] and len(desk.cards) == 1


def test_pasted_news_proposal_needs_no_company(desk):
    call(desk, "propose_task", kind="news_report")
    assert desk.cards == [{"type": "proposal", "company": None, "kind": "news_report", "question": "", "article_id": ""}]


def test_text_written_while_proposing_is_kept(talk):
    class Wordy(Model):
        def run(self, **kw):
            for msg in super().run(**kw):
                if msg.stop_reason == "tool_use":
                    msg.content.insert(0, SimpleNamespace(type="text", text="최근 공시는 15건입니다."))
                yield msg
    assert talk(Wordy(("propose_task", {"kind": "research", "company": "삼성중공업"})))[-1]["done"]["text"] == "최근 공시는 15건입니다.\n\n답"
    assert talk(Wordy(("search_disclosures", {})))[-1]["done"]["text"] == "답"  # 찾아보겠다는 말은 빼고


def test_an_approved_news_report_never_becomes_a_valuation(site):  # noqa: F811
    assert "40자" in site.post(status=422, kind="news", text="", stock_code="010140")["detail"]
    assert "40자" in site.post(status=422, kind="news", text="삼성중공업")["detail"]
    site.post(status=422, kind="valuation", text="가" * 50 + " 삼성중공업")
    assert site.llm.requests == [] and site.http.get("/api/reports").json() == []


# ---------- 조회 카드 ----------

def test_search_results_come_back_as_cards(talk, live):  # noqa: F811
    out = talk(Model(("search_disclosures", {}), ("search_news", {})))[-1]["done"]
    filings, news = out["cards"]
    assert filings["type"] == "filings" and filings["total"] == len(live.filings) and len(filings["rows"]) <= chat.CARD_ROWS
    m = Model(("search_disclosures", {"sort": "금액순"}))
    top = talk(m)[-1]["done"]["cards"][0]["rows"]
    assert top[0]["amount_krw"] == max(f["amount_krw"] or 0 for f in live.filings)
    assert news["type"] == "news" and set(news["rows"][0]) == {"id", "published_at", "company", "title", "label"}


# ---------- 보관함 ----------

def test_library_result_can_be_read_opened_and_recalculated(site, desk):  # noqa: F811
    d = site.settled(site.choose(site.waiting()))
    assert call(desk, "list_library")["rows"][0]["id"] == d["id"]
    for name in ("010140", "삼성 중공업", "삼성"):
        assert call(desk, "list_library", company=name)["total"] == 1, name
    assert call(desk, "list_library", company="삼성전자")["total"] == 0
    got = call(desk, "read_result", id=d["id"])
    assert got["주당 가치(원)"]["고른 시나리오"] == round(d["calc"]["value"]["per_share"]) and got["쟁점"][1]["고른 시나리오"] == "늘어난다"
    assert desk.cards == [{"type": "open", "target": f"report/{d['id']}", "title": "삼성중공업 가치평가 보고서", "note": "기준일 2026-12-19"}]
    calls = len(site.llm.requests)
    new = call(desk, "recalculate_report", id=d["id"], mrp=5)
    assert new["주당 가치"] > new["이전 주당 가치"] and desk.cards[-1]["target"] == f"report/{new['id']}" and len(site.llm.requests) == calls
    assert "영구성장률" in call(desk, "recalculate_report", id=d["id"], terminal_growth=9)["error"]
    assert "없습니다" in call(desk, "read_result", id="없음")["error"]


def test_finished_research_stays_in_the_library(site, desk):  # noqa: F811
    from xcheck.valuation.store import ReportStore
    from xcheck.web.research_jobs import _keep_in_library

    result = {"company": {"corp_name": "삼성중공업", "stock_code": "010140", "corp_code": "00126478"}, "missing": [],
              "report": {"conclusion": {"text": "수주가 늘었다", "kind": "해석", "evidence_ids": ["E1"]}}}
    _keep_in_library(ReportStore(site.paths.reports), SimpleNamespace(id="abc123", as_of="2026-12-19", started_at="2026-12-19T10:00:00+09:00", question="수주는?"), result, site.clock())
    [row] = site.http.get("/api/reports").json()
    assert (row["kind"], row["title"]) == ("research", "수주는?")
    j = site.http.get("/api/research/abc123").json()
    assert j["status"] == "done" and j["result"] == result and site.http.get("/api/reports/abc123").status_code == 404
    assert "수주가 늘었다 (해석)" in json.dumps(call(desk, "read_result", id="abc123"), ensure_ascii=False) and desk.cards[0]["target"] == "research/abc123"
    site.post("/abc123/recalculate", 404, mrp=5)
    assert site.http.delete("/api/reports/abc123").json() == {"deleted": True}


def test_open_document_is_given_to_the_model_as_data(site, talk):  # noqa: F811
    d = site.waiting()
    m = Model()
    talk(m, document=d["id"])
    assert "지금 옆 패널에 열린 문서" in m.seen["system"] and "수주" in m.seen["system"] and "<" not in m.seen["system"].split("열린 문서")[1]
    m = Model()
    talk(m, document="ffffffffffff")
    assert m.seen["system"] == chat.SYSTEM


# ---------- 대화 ----------

def test_old_long_messages_are_cut_and_screen_events_are_passed_on(site, talk):  # noqa: F811
    m = Model()
    news = "가" * 9000
    talk(m, messages=[{"role": "user", "content": news}, {"role": "assistant", "content": "네"}, {"role": "user", "content": news, "events": ["가치평가 완료 (id abc)"]}])
    first, _, last = m.seen["messages"]
    assert len(first["content"]) < 2100 and last["content"].startswith(news) and "[화면: 가치평가 완료 (id abc)]" in last["content"]


def test_stream_reports_errors_without_details(site, talk, monkeypatch):  # noqa: F811
    class Broken:
        @property
        def beta(self):
            raise RuntimeError("sk-secret")
    [line] = talk(Broken())
    assert line["status"] == 500 and "sk-secret" not in json.dumps(line)
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert talk(Model())[0]["status"] == 503


def test_home_suggests_from_data_without_the_llm(site, live, monkeypatch):  # noqa: F811
    monkeypatch.setattr(web_app, "data", lambda: live)
    d = site.waiting()
    az.save_analysis(site.paths, ANALYSIS)
    calls = len(site.llm.requests)
    h = site.http.get("/api/home").json()
    assert h["suggestions"][0]["open"] == f"report/{d['id']}" and all(s.get("ask") or s.get("open") for s in h["suggestions"])
    assert h["analyses"][0]["company"]["corp_name"] == "삼성중공업" and len(site.llm.requests) == calls
    assert site.http.get("/api/analyses/010140").json()["as_of"] == "2026-11-13" and site.http.get("/api/analyses/005930").status_code == 404


def test_find_company_is_free(site):  # noqa: F811
    assert site.http.get("/api/find-company", params={"q": "삼성중공업"}).json()["company"]["stock_code"] == "010140"
    assert site.http.get("/api/find-company", params={"q": "삼성"}).json()["kind"] == "candidates"


def test_library_opens_even_when_live_data_is_broken(site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(web_app, "data", lambda: (_ for _ in ()).throw(OSError("no file")))
    az.save_analysis(site.paths, ANALYSIS)
    h = site.http.get("/api/home").json()
    assert h["suggestions"] == [] and h["analyses"][0]["company"]["stock_code"] == "010140"


def test_page_files_are_served_behind_the_same_password(site, monkeypatch):  # noqa: F811
    r = site.http.get("/static/chat.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    monkeypatch.setenv("XCHECK_WEB_PASSWORD", "pw")
    assert site.http.get("/static/chat.js").status_code == 401 and site.http.get("/api/home").status_code == 401

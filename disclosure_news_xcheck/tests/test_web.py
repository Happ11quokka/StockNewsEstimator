"""웹 화면(xcheck.web): 실시간 데이터 적재·요약, HTTP 경로, 챗봇 도구. 네트워크·실데이터 없이 작은 픽스처로."""
from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from xcheck.web import app as web_app
from xcheck.web import chat
from xcheck.web.live_data import LiveData, article_label

FILINGS = [  # rcept_no, corp_code, rcept_dt, status, contract_name, counterparty, amount
    ("20260102800222", "C1", "20260102", "체결", "LNG운반선 2척", "오세아니아 지역 선주", 721_100_000_000.0),
    ("20260105800010", "C1", "20260105", "정정", "LNG운반선 2척", "오세아니아 지역 선주", 731_100_000_000.0),
    ("20260210800001", "C2", "20260210", "체결", "공동주택 신축공사", "(주)정상시티파크", 524_868_000_000.0),
    ("20251230800001", "C2", "20251230", "체결", "2025년 계약", "누군가", 1.0),  # 2026 이전: 제외
]


def _article(aid, event_id, title, labels, stock="010140"):
    return {"event_id": event_id, "split": "live", "url": f"http://n/{aid}", "as_of": "2026-01-02",
            "article": {"id": aid, "title": title, "text": "본문", "stock_code": stock},
            "verdicts": [{"claim": {"id": f"{aid}#c{i}", "article_id": aid, "field": "계약금액", "value": 1.0,
                                    "unit": "원", "span": "7211억원", "kind": "사실"},
                          "label": lab, "reason": "사유",
                          "evidence": [{"rcept_no": "20260102800222", "field": "계약금액(원)", "value": "1",
                                        "rcept_dt": "2026-01-02", "note": None}]}
                         for i, lab in enumerate(labels)]}


@pytest.fixture
def live(tmp_path) -> LiveData:
    dart = tmp_path / "dart.sqlite"
    with sqlite3.connect(dart) as con:
        con.execute("create table companies(corp_code, stock_code, corp_name, listed_name, market, industry, sector)")
        con.executemany("insert into companies values (?,?,?,?,?,?,?)",
                        [("C1", "10140", "삼성중공업", None, "KOSPI", None, "조선"),
                         ("C2", "294870", "HDC현대산업개발", None, "KOSPI", None, "건설")])
        con.execute("create table corrections(rcept_no, orig_rcept_no)")
        con.execute("insert into corrections values ('20260105800010', '20260102800222')")
        con.execute("create table contract_events(rcept_no, corp_code, report_nm, rcept_dt, contract_status,"
                    " contract_name, counterparty, amount_krw, sales_ratio, start_date, end_date)")
        con.executemany("insert into contract_events values (?,?,'단일판매ㆍ공급계약체결',?,?,?,?,?,7.3,'-','-')",
                        FILINGS)
    news = tmp_path / "news.sqlite"
    with sqlite3.connect(news) as con:
        con.execute("create table live_articles(event_id, url, link, originallink, published_at, description)")
        con.execute("insert into live_articles values ('EV20260102800222', 'http://n/a1', 'naver', 'orig',"
                    " '2026-01-02T09:00:00+09:00', '요약문')")
    labels = tmp_path / "labels.jsonl"
    labels.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [
        _article("a1", "EV20260102800222", "삼성重 7211억 수주", ["일치", "일치"]),
        _article("a2", "EV20260102800222", "삼성重 수주 오보", ["일치", "불일치"]),
        _article("a3", "EV20260210800001", "현산 공사", ["판단불가"], stock="294870"),
    ]), encoding="utf-8")
    return LiveData(dart_db=dart, news_db=news, labels_path=labels).load()


def test_article_label_priority():
    assert article_label(["일치", "불일치"]) == "불일치"
    assert article_label(["일치", "정정 후 일치"]) == "정정 후 일치"
    assert article_label(["판단불가", "일치"]) == "일치"
    assert article_label(["판단불가"]) == "판단불가"


def test_load_and_join(live):
    assert [f["rcept_no"] for f in live.filings] == ["20260210800001", "20260105800010", "20260102800222"]
    fix = next(f for f in live.filings if f["status"] == "정정")
    assert fix["orig_rcept_no"] == "20260102800222" and fix["company"] == "삼성중공업"
    assert fix["url"].endswith("rcpNo=20260105800010") and fix["start_date"] is None
    a1 = live.article("a1")
    assert a1["text"] == "요약문" and a1["url"] == "orig" and a1["company"] == "삼성중공업"
    assert next(f for f in live.filings if f["rcept_no"] == "20260102800222")["n_articles"] == 3  # 세 기사 모두 근거로 인용
    assert live.article("a3")["rcept_nos"] == ["20260102800222", "20260210800001"]


def test_stats_are_counted_not_typed(live):
    s = live.news_stats()
    assert s["articles"] == 3 and s["events"] == 2 and s["claims"] == 5
    assert s["claim_labels"] == {"일치": 3, "정정 후 일치": 0, "불일치": 1, "판단불가": 1}
    assert s["article_labels"]["불일치"] == 1
    assert s["consistent_rate_decided"] == 0.75 and s["decided_rate"] == 0.8
    d = live.disclosure_stats()
    assert d["filings"] == 3 and d["status"] == {"체결": 2, "정정": 1, "해지": 0}
    assert d["signed_amount_krw"] == 721_100_000_000.0 + 524_868_000_000.0
    assert d["top_companies"][0]["company"] == "삼성중공업"


def test_filters(live):
    assert [a["id"] for a in live.news(label="불일치")] == ["a2"]
    assert [a["id"] for a in live.news(q="현산")] == ["a3"]
    assert len(live.disclosures(company="삼성", status="체결")) == 1
    assert len(live.disclosures(date_from="2026-02-01")) == 1


@pytest.fixture
def client(live, monkeypatch):
    monkeypatch.setattr(web_app, "data", lambda: live)
    return TestClient(web_app.app)


def test_http_routes(client):
    assert "실시간 뉴스" in client.get("/").text
    assert client.get("/api/stats").json()["news"]["articles"] == 3
    rows = client.get("/api/news", params={"label": "불일치"}).json()
    assert [r["id"] for r in rows] == ["a2"] and "claims" not in rows[0] and rows[0]["n_claims"] == 2
    assert len(client.get("/api/news/a2").json()["claims"]) == 2
    assert client.get("/api/news/zzz").status_code == 404
    assert len(client.get("/api/disclosures", params={"status": "정정"}).json()) == 1
    assert client.post("/api/chat", json={"messages": [{"role": "assistant", "content": "x"}]}).status_code == 400


def test_chat_tools(live):
    tools = {t.name: t for t in chat.make_tools(live)}
    assert set(tools) == {"list_companies", "search_disclosures", "search_news", "get_article", "live_stats"}
    got = json.loads(tools["search_disclosures"].call({"company": "삼성중공업", "status": "정정"}))
    assert got["total"] == 1 and got["rows"][0]["orig_rcept_no"] == "20260102800222"
    got = json.loads(tools["search_news"].call({"label": "불일치"}))
    assert [r["id"] for r in got["rows"]] == ["a2"]
    assert "error" in json.loads(tools["get_article"].call({"article_id": "nope"}))


class FakeRunner:
    def __init__(self, messages):
        self.messages = messages

    def __iter__(self):
        return iter(self.messages)


def _msg(blocks, stop="end_turn"):
    usage = SimpleNamespace(input_tokens=100, output_tokens=20, cache_read_input_tokens=0,
                            cache_creation_input_tokens=0)
    return SimpleNamespace(content=blocks, stop_reason=stop, usage=usage, model="claude-opus-5-5")


def test_chat_answer_with_fake_client(live, tmp_path, monkeypatch):
    monkeypatch.setenv("XCHECK_LLM_LOG", str(tmp_path / "calls.jsonl"))
    seen = {}

    def tool_runner(**kw):
        seen.update(kw)
        return FakeRunner([_msg([SimpleNamespace(type="tool_use", name="search_news")], "tool_use"),
                           _msg([SimpleNamespace(type="text", text="불일치 기사는 1건입니다 [20260102800222]")])])

    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(tool_runner=tool_runner)))
    out = chat.answer(live, [{"role": "user", "content": "불일치 기사?"}], client=fake)
    assert out["text"].startswith("불일치 기사는 1건") and out["tools"] == ["search_news"]
    assert out["usage"]["input_tokens"] == 200 and out["cost_usd"] > 0
    assert seen["fallbacks"] == "default" and seen["model"] == chat.MODEL
    assert json.loads((tmp_path / "calls.jsonl").read_text())["purpose"] == "web_chat"


def test_password_gate(client, monkeypatch):
    monkeypatch.setenv("XCHECK_WEB_PASSWORD", "s3cret")
    assert client.get("/api/stats").status_code == 401
    assert client.get("/api/stats", auth=("anyone", "wrong")).status_code == 401
    assert client.get("/api/stats", auth=("anyone", "s3cret")).status_code == 200
    monkeypatch.delenv("XCHECK_WEB_PASSWORD")
    assert client.get("/api/stats").status_code == 200


def test_llm_routes_off_without_key(client, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert client.post("/api/chat", json={"messages": [{"role": "user", "content": "x"}]}).status_code == 503
    assert client.post("/api/news/a1/engine").status_code == 503

"""시연용 단일·멀티 비교(multi-agent-analysis 티켓 10): 저장본이 화면에 필요한 것만 담고, 키와 데이터 없이 열린다."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from xcheck.research.types import Report
from xcheck.web import app as web_app
from xcheck.web import research_example as ex

SECRETISH = re.compile(r"sk-ant|crtfc_key|api_key|/Users/|/home/|/private/|[\w.]+@[\w-]+\.\w+", re.I)


def saved_run(mode="single", **kw):
    s = {"text": "매출이 늘었다 [E3]", "kind": "사실", "evidence_ids": ["E2"]}
    ev = dict(date="2026-12-01", url="https://example.com/a", source_id="x", values=[], inputs=[], quotable=True)
    return {"question": "수주는?", "company": {"name": "가", "stock_code": "000001", "corp_code": "1"}, "as_of": "2026-12-19",
            "mode": mode, "started_at": "2026-12-19T15:00:00+09:00", "seconds": 10.0, "stop_reason": "completed", "cost_usd": 0.1,
            "unconfirmed_usd": 0.0, "partial": False, "missing": [], "review": None, "error": None,
            "report": {"conclusion": s, "news_regulation": [], "filings_finance": [], "business_impact": [], "conflicts": [], "unknowns": []},
            "findings": [{"agent": mode, "text": "검사 전 메모"}], "check_failures": [],
            "calls": [{"model": "m", "stage": "종합"}], "usage_by_agent": {mode: {"calls": 1, "cost_usd": 0.1}},
            "evidence": [{"id": "E1", "kind": "공시 원문", "title": "공시", "content": "본문", **ev},
                         {"id": "E2", "kind": "계산", "title": "합", "content": "1+1", **ev, "url": "", "inputs": ["E1"]},
                         {"id": "E3", "kind": "뉴스", "title": "기사", "content": "기사 요약", **ev},
                         {"id": "E4", "kind": "뉴스", "title": "안 쓴 기사", "content": "요약", **ev}], **kw}


def test_only_cited_evidence_is_kept_without_news_text_or_memos():
    out = ex.build(saved_run(), saved_run("centralized"), commit="abc", cap_usd=1.0)
    run = out["runs"]["single"]
    assert {e["id"]: e["excerpt"] for e in run["evidence"]} == {"E1": "본문", "E2": "1+1", "E3": ""}  # 계산의 입력까지
    assert run["evidence_total"] == 4 and "findings" not in run
    assert "검사 전 메모" not in json.dumps(out, ensure_ascii=False) and "기사 요약" not in json.dumps(out, ensure_ascii=False)


@pytest.mark.parametrize("other", [saved_run(), saved_run("centralized", question="다른 질문"), saved_run("centralized", as_of="2026-12-18"),
                                   saved_run("centralized", partial=True), saved_run("centralized", report=None)])
def test_only_complete_runs_under_the_same_conditions_make_a_pair(other):
    with pytest.raises(ValueError):
        ex.build(saved_run(), other, commit="abc", cap_usd=1.0)


def test_saved_example_opens_without_keys_or_data(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "DART_API_KEY", "NAVER_HUB_CLIENT_ID", "NAVER_HUB_CLIENT_SECRET", "XCHECK_WEB_PASSWORD"):
        monkeypatch.delenv(k, raising=False)

    def never(*a, **k):
        raise AssertionError("저장된 예시는 데이터나 API 를 쓰지 않는다")
    for name in ("data", "analysis_clients", "cost_ledger"):
        monkeypatch.setattr(web_app, name, never)
    r = TestClient(web_app.app).get("/api/research-example")
    out = r.json()
    assert r.status_code == 200 and set(out["runs"]) == {"single", "centralized"} and not SECRETISH.search(r.text)
    for mode, run in out["runs"].items():
        Report.model_validate(run["report"])
        assert run["mode"] == mode and not run["partial"] and run["models"] and run["started_at"] and run["cost_usd"] > 0
        assert all(not e["excerpt"] for e in run["evidence"] if e["kind"] == "뉴스")

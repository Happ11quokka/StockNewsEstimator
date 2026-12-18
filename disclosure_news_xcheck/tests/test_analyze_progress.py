"""기업별 실시간 분석 05: 진행 표시, 공시 카드별 부분 결과, 같은 기업 작업 공유, 실패 단계 보고.
analyze_company 경계(on_partial 로 부분 결과)와 HTTP(TestClient) 만 부른다. 가짜는 test_analyze / test_analyze_verdicts 와 같다."""
from __future__ import annotations

import threading
import time

import pytest
from fastapi.testclient import TestClient

from test_analyze import AS_OF, SHI_CORP, FakeDart, paths  # noqa: F401 (픽스처)
from test_analyze_verdicts import JUDGED, LNG, ROUTES, VLGC, FakeEngineLLM, _no_delay, world  # noqa: F401
from test_live import FakeNaver
from xcheck.web import analyze as az
from xcheck.web import app as web_app
from xcheck.web.refresh import Clients


def run_with_partials(world, **kw):
    events = []  # ("progress", stage, info) / ("partial", 결과 JSON) — 오는 순서대로
    clients = Clients(dart=lambda: world["dart"], naver=lambda: world["naver"].client(), llm=lambda: world["llm"])
    res = az.analyze_company("삼성중공업", AS_OF, lambda s, i: events.append(("progress", s, dict(i))),
                             data_dir=world["paths"].data_dir, clients=clients,
                             on_partial=lambda snap: events.append(("partial", snap)), **kw)
    return res, events


def done_cards(snap) -> set[str]:
    return {c["rcept_no"] for c in snap["filings"] if not c["pending"]}


# ---------- analyze_company: 진행 순서와 부분 결과 ----------

def test_partial_results_follow_the_stages_and_cards_appear_as_their_articles_finish(world):
    res, events = run_with_partials(world)

    stages = [e[1] for e in events if e[0] == "progress"]
    assert stages[:3] == ["company", "filings", "articles"] and set(stages[3:]) == {"verdicts"}
    partials = [e[1] for e in events if e[0] == "partial"]
    first = partials[0]
    assert len(first["filings"]) == 6 and done_cards(first) == set()  # 공시 카드가 먼저, 판정은 아직
    assert events.index(("partial", first)) > [e[:2] for e in events].index(("progress", "filings"))

    # 판정이 끝난 카드가 하나씩 늘어나고, 끝난 카드의 기사는 모두 판정을 달고 있다
    grown = [done_cards(p) for p in partials]
    assert all(a <= b for a, b in zip(grown, grown[1:]))
    for p in partials:
        for c in p["filings"]:
            if not c["pending"]:
                assert all(a["judgments"] for a in c["articles"])
    lng_done = next(p for p in partials if LNG in done_cards(p))
    lng = next(c for c in lng_done["filings"] if c["rcept_no"] == LNG)
    assert len(lng["articles"]) == 5 and all(a["judgments"][0]["status"] == "judged" for a in lng["articles"])
    assert VLGC in done_cards(partials[-1])

    final = res.to_json()
    assert done_cards(final) == {c["rcept_no"] for c in final["filings"]}  # 최종 결과는 모두 끝남
    assert partials[-1]["filings"] == final["filings"]


def test_newest_articles_are_still_judged_first_across_cards(world):
    seen = []
    run_with_partials(world, allow=lambda item: seen.append(item.url) or True)
    assert seen[0] == "http://news/lng-4" and seen[-1] == "http://news/vlgc"  # 카드와 상관없이 최신 기사부터
    assert len(seen) == JUDGED


def test_llm_client_failure_reports_the_verdicts_stage_with_cards_and_articles(world):
    def broken_llm():
        raise RuntimeError("anthropic down")

    clients = Clients(dart=lambda: world["dart"], naver=lambda: world["naver"].client(), llm=broken_llm)
    with pytest.raises(az.AnalysisError) as e:
        az.analyze_company("삼성중공업", AS_OF, data_dir=world["paths"].data_dir, clients=clients)
    assert e.value.stage == "verdicts" and "anthropic down" in e.value.message
    partial = e.value.partial.to_json()
    assert len(partial["filings"]) == 6 and sum(len(c["articles"]) for c in partial["filings"]) == JUDGED


# ---------- HTTP: 작업 조회, 공유, 실패 ----------

class GatedLLM(FakeEngineLLM):
    """첫 호출에서 gate 가 열릴 때까지 기다린다(작업이 '진행 중'인 동안 다른 요청을 넣으려고)."""

    def __init__(self, log_path, gate: threading.Event):
        super().__init__(log_path)
        self.gate, self.entered = gate, threading.Event()

    def json(self, **kw):
        self.entered.set()
        assert self.gate.wait(10)
        return super().json(**kw)


@pytest.fixture
def http_world(world, monkeypatch):
    holder = {"naver": lambda: world["naver"].client(), "llm": lambda: world["llm"]}
    monkeypatch.setattr(web_app, "analysis_clients",
                        lambda: Clients(dart=lambda: world["dart"], naver=lambda: holder["naver"](),
                                        llm=lambda: holder["llm"]()))
    monkeypatch.setattr(web_app, "today_kst", lambda: AS_OF)
    monkeypatch.setattr(web_app, "jobs", az.Jobs())
    return TestClient(web_app.app), holder


def poll(http, job_id, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        j = http.get(f"/api/analyze/{job_id}").json()
        if j["status"] != "running":
            return j
        time.sleep(0.02)
    raise AssertionError("작업이 끝나지 않음")


def test_concurrent_requests_for_one_company_share_one_job_and_one_set_of_llm_calls(world, http_world, tmp_path):
    http, holder = http_world
    gate = threading.Event()
    llm = GatedLLM(tmp_path / "gated.jsonl", gate)
    holder["llm"] = lambda: llm

    answers = []
    threads = [threading.Thread(target=lambda q=q: answers.append(http.post("/api/analyze", json={"query": q}).json()))
               for q in ("삼성중공업", "010140")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert llm.entered.wait(10)
    late = http.post("/api/analyze", json={"query": "삼성중공업"}).json()  # 판정 중에 또 묻기

    ids = {a["job_id"] for a in answers} | {late["job_id"]}
    assert len(ids) == 1 and late["joined"] is True
    job_id = ids.pop()

    running = http.get(f"/api/analyze/{job_id}").json()  # 진행 중: 단계, 개수, 부분 결과
    assert running["status"] == "running" and running["finished_at"] is None
    assert [s["stage"] for s in running["steps"]] == ["company", "filings", "articles"]
    assert running["steps"][1]["info"]["filings"] == 6 and running["steps"][2]["info"]["articles"] == JUDGED
    assert len(running["result"]["filings"]) == 6 and all(c["pending"] for c in running["result"]["filings"]
                                                         if c["articles"])

    gate.set()
    done = poll(http, job_id)
    assert done["status"] == "done" and done["error"] is None
    assert [s["stage"] for s in done["steps"]] == ["company", "filings", "articles", "verdicts"]
    assert done["steps"][-1]["info"]["done"] == JUDGED
    assert not any(c["pending"] for c in done["result"]["filings"])
    assert llm.calls.count("extract_claims") == JUDGED  # 기사마다 한 번씩, 한 벌만


def test_stage_failure_returns_the_failed_stage_and_partial_result_and_the_server_keeps_working(world, http_world):
    from xcheck.news_api import NaverHubError

    http, holder = http_world

    class Broken:
        def search_raw(self, *a, **k):
            raise NaverHubError(500, "", "naver boom")

    holder["naver"] = lambda: Broken()
    r = http.post("/api/analyze", json={"query": "삼성중공업"}).json()
    failed = poll(http, r["job_id"])
    assert failed["status"] == "error" and failed["error"]["stage"] == "articles"
    assert "naver boom" in failed["error"]["message"]
    assert len(failed["result"]["filings"]) == 6  # 그때까지의 공시 카드
    assert [s["stage"] for s in failed["steps"]] == ["company", "filings"]

    holder["naver"] = lambda: FakeNaver(ROUTES).client()  # 서버는 계속 동작: 같은 기업 새 작업이 돈다
    again = http.post("/api/analyze", json={"query": "삼성중공업"}).json()
    assert again["job_id"] != r["job_id"] and again["joined"] is False
    ok = poll(http, again["job_id"])
    assert ok["status"] == "done" and ok["result"]["articles"]["judged"] == JUDGED
    assert http.get(f"/api/analyze/{r['job_id']}").json()["status"] == "error"  # 실패한 작업도 그대로 조회


def test_page_draws_step_progress_and_cards_while_running(http_world):
    http, _ = http_world
    html = http.get("/").text
    assert "steps" in html and "pending" in html and "판정 중" in html

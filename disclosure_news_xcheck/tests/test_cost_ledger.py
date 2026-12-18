"""기업별 실시간 분석 04: 비용 장부(질문당 상한, KST 하루 상한). analyze_company 경계와 TestClient 로만 확인한다.
가짜 NAVER·DART·엔진 LLM 은 test_analyze_verdicts 와 같다(기사 1건 = 추출 호출 1회 = $0.004).
장부는 임시 데이터 폴더의 실제 sqlite, 시계는 주입한다."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from test_analyze import AS_OF, FakeDart, paths  # noqa: F401 (픽스처)
from test_analyze_verdicts import JUDGED, ROUTES, FakeEngineLLM, NoLLM, _no_delay  # noqa: F401
from test_live import FakeNaver
from xcheck.web import analyze as az
from xcheck.web import app as web_app
from xcheck.web.cost_ledger import CostLedger, QuestionBudget, ledger_path
from xcheck.timeutil import KST
from xcheck.web.runtime import Clients

COST = FakeEngineLLM.COST
NEWEST = ["http://news/lng-4", "http://news/lng-3", "http://news/lng-2", "http://news/lng-1",
          "http://news/lng-0", "http://news/vlgc"]  # 최신 기사부터


class Clock:
    def __init__(self, now: datetime):
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock():
    return Clock(datetime(2026, 11, 13, 10, 0, tzinfo=KST))


@pytest.fixture
def world(paths, dart_client, tmp_path):  # noqa: F811
    log = tmp_path / "llm_log.jsonl"
    # 최근 엔진 호출: 기사당 추출 1회 $0.004 (캐시 재생은 예상에서 뺀다)
    log.write_text("".join(json.dumps(r) + "\n" for r in [
        {"purpose": "extract_claims", "cost_usd": COST}, {"purpose": "extract_claims", "cost_usd": COST},
        {"purpose": "extract_claims", "cost_usd": 0.0, "cached": True}, {"purpose": "chat", "cost_usd": 1.0}]))
    return {"paths": paths, "dart": FakeDart(dart_client), "naver": FakeNaver(ROUTES), "llm": FakeEngineLLM(log)}


def ledger(world, clock, **caps):
    return CostLedger(ledger_path(world["paths"].data_dir), clock=clock, **caps)


def ask(world, led, *, llm="default"):
    llm = world["llm"] if llm == "default" else llm
    clients = Clients(dart=lambda: world["dart"], naver=lambda: world["naver"].client(), llm=lambda: llm)
    return az.analyze_company("삼성중공업", AS_OF, data_dir=world["paths"].data_dir, clients=clients,
                              ledger=led).to_json()


def statuses(res):
    return {a["url"]: a["judgments"][0]["status"] for c in res["filings"] for a in c["articles"]}


def test_question_cap_judges_newest_articles_first_and_counts_the_rest_as_skipped(world, clock):
    led = ledger(world, clock, question_cap_usd=2.5 * COST)

    res = ask(world, led)

    st = statuses(res)
    assert [u for u in NEWEST if st[u] == "judged"] == NEWEST[:2]
    assert [u for u in NEWEST if st[u] == "skipped"] == NEWEST[2:]
    assert res["skipped_articles"] == JUDGED - 2 and res["daily_cap_reached"] is False
    assert res["cost_usd"] == pytest.approx(2 * COST) and res["cost_usd"] <= 2.5 * COST
    assert led.spent_today() == pytest.approx(2 * COST)  # 장부에 실제 비용이 남는다
    assert res["budget"]["estimate_per_article_usd"] == pytest.approx(COST)


def test_default_caps_judge_everything_and_record_the_cost(world, clock):
    led = ledger(world, clock)

    res = ask(world, led)

    assert res["articles"]["judged"] == JUDGED and res["skipped_articles"] == 0
    assert led.spent_today() == pytest.approx(JUDGED * COST)
    assert led.remaining() == pytest.approx(5.0 - JUDGED * COST)
    # 기존 LLM 호출 로그: 호출마다 비용 줄이 남고, 실제 LLM 이면 줄마다 이 분석의 태그가 붙는다
    recs = [json.loads(x) for x in world["llm"].log_path.read_text().splitlines()]
    assert sum(r["cost_usd"] for r in recs[4:]) == pytest.approx(JUDGED * COST)
    assert world["llm"].tag.startswith("live-analysis:010140:")


class SharedLogLLM(FakeEngineLLM):
    """같은 LLM 로그에 다른 분석(다른 태그)의 엔진 호출 줄이 끼어든다 — 동시에 도는 두 분석."""

    def json(self, **kw):
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"purpose": "extract_claims", "cost_usd": 0.5, "tag": "live-analysis:other"}) + "\n")
        out = super().json(**kw)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"purpose": "judge_narrative", "cost_usd": 0.25, "tag": "live-analysis:other"}) + "\n")
        return out


def test_interleaved_analyses_are_billed_only_for_their_own_calls(world, clock):
    led = ledger(world, clock, question_cap_usd=1.0)
    llm = SharedLogLLM(world["llm"].log_path)

    res = ask(world, led, llm=llm)

    assert res["articles"]["judged"] == JUDGED
    assert res["cost_usd"] == pytest.approx(JUDGED * COST)
    assert led.spent_today() == pytest.approx(JUDGED * COST)  # 다른 분석의 $0.75 x 6 은 들어가지 않는다
    per_article = [a["judgments"][0]["cost_usd"] for c in res["filings"] for a in c["articles"]]
    assert per_article == pytest.approx([COST] * JUDGED)


def test_daily_cap_returns_cached_only_with_a_notice_and_no_llm_call(world, clock):
    led = ledger(world, clock, daily_cap_usd=3 * COST)

    first = ask(world, led)
    assert first["articles"]["judged"] == 3 and first["daily_cap_reached"] is True
    assert led.remaining() == pytest.approx(0)

    again = ask(world, ledger(world, clock, daily_cap_usd=3 * COST), llm=NoLLM())  # 새 장부 객체: sqlite 에서 읽음

    assert again["articles"]["cached"] == 3 and again["articles"]["skipped"] == JUDGED - 3
    assert again["daily_cap_reached"] is True and again["cost_usd"] == 0
    assert "내일" in again["notice"]


def test_spend_resets_at_kst_midnight(world, clock):
    clock.now = datetime(2026, 11, 13, 23, 50, tzinfo=KST)
    led = ledger(world, clock, daily_cap_usd=3 * COST)
    ask(world, led)
    assert led.remaining() == pytest.approx(0)

    clock.now = datetime(2026, 11, 13, 14, 55, tzinfo=timezone.utc)  # = 11-13 23:55 KST, 아직 같은 날
    assert led.remaining() == pytest.approx(0)
    clock.now = datetime(2026, 11, 13, 15, 5, tzinfo=timezone.utc)   # = 11-14 00:05 KST
    assert led.spent_today() == 0 and led.status()["date"] == "2026-11-14"

    res = ask(world, led)
    assert res["articles"]["judged"] == 3 and res["articles"]["cached"] == 3


def test_ledger_is_shared_with_chat_costs(world, clock):
    led = ledger(world, clock, daily_cap_usd=1.0)
    led.record(0.25, kind="chat")
    assert CostLedger(ledger_path(world["paths"].data_dir), clock=clock, daily_cap_usd=1.0).remaining() \
        == pytest.approx(0.75)
    clock.now += timedelta(days=1)
    assert led.remaining() == 1.0


def test_reservations_keep_concurrent_spenders_under_the_daily_cap(world, clock):
    led = ledger(world, clock, daily_cap_usd=1.0)
    other = ledger(world, clock, daily_cap_usd=1.0)  # 다른 요청의 장부 객체(같은 sqlite)

    hold = led.reserve(0.6, kind="chat")
    assert hold is not None and other.remaining() == pytest.approx(0.4)
    assert other.reserve(0.6, kind="chat") is None  # 예약까지 치면 모자란다

    led.settle(hold, 0.5, kind="chat")
    assert other.spent_today() == pytest.approx(0.5) and other.remaining() == pytest.approx(0.5)
    assert other.reserve(0.5, kind="chat") is not None


def test_a_forgotten_reservation_expires(world, clock):
    led = ledger(world, clock, daily_cap_usd=1.0)
    led.reserve(0.9, kind="analysis")
    assert led.remaining() == pytest.approx(0.1)
    clock.now += timedelta(hours=2)  # 프로세스가 죽어 정산하지 못한 예약
    assert led.remaining() == pytest.approx(1.0)


def _rows(world, table):
    import sqlite3
    with sqlite3.connect(ledger_path(world["paths"].data_dir)) as con:
        return con.execute(f"select * from {table}").fetchall()


def test_release_deletes_the_hold_and_writes_no_spend_row(world, clock):
    led = ledger(world, clock, daily_cap_usd=1.0)
    hold = led.reserve(0.4, kind="chat")
    led.release(hold)

    assert _rows(world, "holds") == [] and _rows(world, "spend") == []
    assert led.remaining() == pytest.approx(1.0)


def test_expired_holds_are_pruned_when_reserving(world, clock):
    led = ledger(world, clock, daily_cap_usd=1.0)
    led.reserve(0.3, kind="analysis")
    clock.now += timedelta(hours=2)
    led.reserve(0.1, kind="analysis")

    assert [r[4] for r in _rows(world, "holds")] == [pytest.approx(0.1)]


def test_remaining_status_and_reserve_agree(world, clock):
    led = ledger(world, clock, daily_cap_usd=1.0)
    led.record(0.25, kind="chat")
    led.reserve(0.5, kind="chat")

    assert led.remaining() == pytest.approx(0.25) == led.status()["remaining_usd"]
    assert led.reserve(0.26, kind="chat") is None and led.reserve(0.25, kind="chat") is not None


def test_drawing_on_a_hold_counts_the_spend_once(world, clock):
    led = ledger(world, clock, daily_cap_usd=1.0)
    hold = led.reserve(0.3, kind="chat")

    led.draw(hold, 0.1, kind="chat", note="m")
    assert led.spent_today() == pytest.approx(0.1) and led.remaining() == pytest.approx(0.7)  # 0.1 쓰고 0.2 남은 예약
    led.draw(hold, 0.35, kind="chat", note="m")  # 예약을 넘어선 만큼은 사용액으로만
    assert led.spent_today() == pytest.approx(0.45) and led.remaining() == pytest.approx(0.55)
    led.release(hold)
    assert led.remaining() == pytest.approx(0.55)


def test_two_questions_cannot_both_spend_the_last_article_budget(world, clock):
    led = ledger(world, clock, daily_cap_usd=1.5 * COST)
    first, second = QuestionBudget(led, COST), QuestionBudget(ledger(world, clock, daily_cap_usd=1.5 * COST), COST)

    assert first.allow() is True
    assert second.allow() is False and second.daily_cap_reached  # 첫 질문이 아직 판정 중이라도 예약이 있다
    first.charge(COST)
    assert led.spent_today() == pytest.approx(COST) and led.remaining() == pytest.approx(0.5 * COST)


# ---------- HTTP ----------

def test_status_has_today_spend_and_remaining(world, clock, monkeypatch):
    monkeypatch.setattr(web_app, "cost_ledger", lambda: ledger(world, clock))
    ledger(world, clock).record(1.25)
    http = TestClient(web_app.app)

    cost = http.get("/api/refresh").json()["cost"]
    assert cost == {"date": "2026-11-13", "spent_usd": 1.25, "remaining_usd": 3.75, "daily_cap_usd": 5.0,
                    "question_cap_usd": 0.30}


def test_http_analysis_uses_the_ledger(world, clock, monkeypatch):
    import time

    led = ledger(world, clock, daily_cap_usd=2 * COST)
    monkeypatch.setattr(web_app, "cost_ledger", lambda: led)
    monkeypatch.setattr(web_app, "analysis_clients", lambda: Clients(
        dart=lambda: world["dart"], naver=lambda: world["naver"].client(), llm=lambda: world["llm"]))
    monkeypatch.setattr(web_app, "today_kst", lambda: AS_OF)
    monkeypatch.setattr(web_app, "jobs", az.Jobs())
    http = TestClient(web_app.app)

    job = http.post("/api/analyze", json={"query": "삼성중공업"}).json()
    end = time.time() + 10
    while (j := http.get(f"/api/analyze/{job['job_id']}").json())["status"] == "running" and time.time() < end:
        time.sleep(0.02)
    assert j["status"] == "done"
    assert j["result"]["articles"]["judged"] == 2 and j["result"]["daily_cap_reached"] is True
    assert http.get("/api/refresh").json()["cost"]["remaining_usd"] == 0

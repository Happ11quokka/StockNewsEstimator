"""웹 화면: 기업 분석(+ 그 기업에 대해 묻는 챗봇) · 실시간 뉴스 · 실시간 공시.  실행: uv run xcheck web  (기본 http://127.0.0.1:8000)

기존 HTTP API(POST /verify, GET /health)도 같은 서버에 붙는다.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import queue
import re
import secrets
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
import threading
from functools import lru_cache
from urllib.parse import quote
from typing import Callable, Literal
from pathlib import Path

import anthropic
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from xcheck.api import app as api_app
from xcheck import config
from xcheck.dart_api.redact import redact
from xcheck.timeutil import now_kst
from xcheck.verify import Article, verify
from xcheck.verify.disclosures import DartStore
from xcheck.company_search import default_aliases
from xcheck.dart_api.corp_codes import CorpListError, load_or_fetch
from xcheck.valuation import baseline as valuation_baseline
from xcheck.valuation import news as valuation_news
from xcheck.web import analyze
from xcheck.web import chat
from xcheck.web.cost_ledger import CostLedger
from xcheck.web.live_data import LiveData
from xcheck.web.refresh import Refresher, seed_state
from xcheck.web import research_example
from xcheck.web.desk import Desk, suggestions
from xcheck.web.research_jobs import MAX_QUESTION, ResearchJobs, stored_job
from xcheck.valuation.store import ReportStore
from xcheck.web import report_page
from xcheck.web.report_jobs import FINANCIAL, Refused, ReportJobs, Tools
from xcheck.web.runtime import Clients, Paths

STATIC = Path(__file__).parent / "static"
refresher: Refresher | None = None
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """XCHECK_SEED_DIR 가 있으면 빈 데이터 폴더(영구 볼륨)를 이미지의 초기 데이터로 채운다.
    XCHECK_REFRESH=1 이면 자동 갱신기(xcheck.web.refresh)를 띄운다."""
    global refresher
    if os.environ.get("XCHECK_SEED_DIR"):
        seed_state(Path(os.environ["XCHECK_SEED_DIR"]), config.DATA_DIR)
    refresher = Refresher.from_env(config.DATA_DIR, on_done=data.cache_clear)
    if os.environ.get("XCHECK_REFRESH") == "1":
        refresher.start()
    yield


app = FastAPI(title="xcheck live", description="공시·뉴스 교차검증 — 실시간 화면", lifespan=lifespan)
app.include_router(api_app.router)


class _Fresh(StaticFiles):
    """화면 파일. 배포하면 바로 새 것을 쓰도록 브라우저가 매번 바뀌었는지 묻게 한다."""

    async def get_response(self, path, scope):
        r = await super().get_response(path, scope)
        r.headers["Cache-Control"] = "no-cache"
        return r


app.mount("/static", _Fresh(directory=STATIC), name="static")


@app.middleware("http")
async def password_gate(request: Request, call_next):
    """XCHECK_WEB_PASSWORD 가 있으면 HTTP Basic 인증(사용자 이름은 아무거나)을 요구한다. /health 는 열어 둔다.
    공개 주소에 올릴 때 챗봇·엔진 재검증이 남의 호출로 API 비용을 쓰지 않게 하려는 것."""
    password = os.environ.get("XCHECK_WEB_PASSWORD")
    if password and request.url.path != "/health":
        auth = request.headers.get("authorization", "")
        ok = False
        if auth.startswith("Basic "):
            try:
                _, _, given = base64.b64decode(auth[6:]).decode("utf-8").partition(":")
                ok = secrets.compare_digest(given.encode(), password.encode())
            except (ValueError, UnicodeDecodeError):
                ok = False
        if not ok:
            return Response("인증이 필요합니다", status_code=401,
                            headers={"WWW-Authenticate": 'Basic realm="xcheck", charset="UTF-8"'})
    return await call_next(request)


@lru_cache(maxsize=1)
def data() -> LiveData:
    return LiveData.from_config()


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/stats")
def stats() -> dict:
    d = data()
    return {"news": d.news_stats(), "disclosures": d.disclosure_stats(), "refresh": refresh_status()}


@app.get("/api/refresh")
def refresh_status() -> dict:
    """자동 갱신 상태: 켜짐 여부, 다음 실행 시각, 마지막 결과(새 공시·기사·판정 수, 비용, 건너뛴 단계).
    cost: 오늘(KST) LLM 사용액과 남은 금액(비용 장부) {date, spent_usd, remaining_usd, daily_cap_usd, question_cap_usd}."""
    cost = cost_ledger().status()
    if refresher is None:
        return {"enabled": False, "cost": cost}
    st = refresher.status()
    last = st.get("last") or {}
    st["last"] = {k: v for k, v in last.items() if k != "trace"} if last else None
    return {"enabled": os.environ.get("XCHECK_REFRESH") == "1", **st, "cost": cost}


@app.post("/api/refresh")
def refresh_now() -> dict:
    """지금 한 번 갱신(백그라운드). 이미 돌고 있으면 started=false."""
    if refresher is None:
        raise HTTPException(503, "갱신기가 아직 준비되지 않았습니다")
    return {"started": refresher.run_in_background()}


# ---------- 챗봇에서 수동 갱신(티켓 10) ----------

CHAT_REFRESH_COOLDOWN = timedelta(minutes=10)  # 챗봇으로 시작한 갱신 사이 최소 간격(DART 호출 보호)
_last_chat_refresh: datetime | None = None
_chat_refresh_lock = threading.Lock()


def chat_refresh_hook() -> chat.RefreshHook:
    """챗봇의 start_refresh / refresh_status 도구가 부르는 훅. 갱신기(refresher)가 없으면 '쓸 수 없음'을 돌려준다.
    이미 돌고 있거나, 챗봇으로 시작한 지 CHAT_REFRESH_COOLDOWN 이 안 지났으면 시작하지 않고 이유를 돌려준다."""

    def status() -> dict:
        if refresher is None:
            return {"available": False, "message": "갱신기가 꺼져 있습니다"}
        st = refresher.status()
        last = st.get("last") or {}
        return {"available": True, "running": st.get("running"), "last_success_at": st.get("last_success_at"),
                "next_run": st.get("next_run"),
                "last": {k: last.get(k) for k in ("dart", "corp_list", "error", "finished_at") if k in last} or None}

    def start() -> dict:
        global _last_chat_refresh
        if refresher is None:
            return {"started": False, "message": "갱신기가 꺼져 있어 수동 갱신을 할 수 없습니다"}
        with _chat_refresh_lock:
            now = now_kst()
            if _last_chat_refresh is not None and now - _last_chat_refresh < CHAT_REFRESH_COOLDOWN:
                wait = CHAT_REFRESH_COOLDOWN - (now - _last_chat_refresh)
                return {"started": False,
                        "message": f"방금 갱신했습니다. {max(1, round(wait.total_seconds() / 60))}분 뒤에 다시 요청하세요"}
            if not refresher.run_in_background():
                return {"started": False, "message": "이미 갱신이 돌고 있습니다"}
            _last_chat_refresh = now
        return {"started": True, "message": "갱신을 시작했습니다(DART 새 공시·상장사 목록, 몇 분 걸림)"}

    return chat.RefreshHook(start=start, status=status)


@app.get("/api/news")
def news(company: str = "", label: str = "", q: str = "") -> list[dict]:
    return [{k: v for k, v in a.items() if k != "claims"} | {"n_claims": len(a["claims"])}
            for a in data().news(company=company, label=label, q=q)]


@app.get("/api/news/{article_id}")
def article(article_id: str) -> dict:
    a = data().article(article_id)
    if a is None:
        raise HTTPException(404, "기사 없음")
    return a


@app.post("/api/news/{article_id}/engine")
def engine_verify(article_id: str) -> dict:
    """xcheck 엔진(verify)으로 이 기사를 지금 다시 판정한다. 같은 입력은 LLM 캐시로 재생돼 비용이 들지 않는다."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "엔진 재검증이 꺼져 있습니다: 서버에 ANTHROPIC_API_KEY 가 없습니다")
    d = data()
    raw, a = d.raw_articles.get(article_id), d.article(article_id)
    if raw is None or a is None:
        raise HTTPException(404, "기사 없음")
    try:
        verdicts = verify(Article.model_validate(raw), date.fromisoformat(a["as_of"]), store=DartStore(d.dart_db))
    except anthropic.APIError as e:
        raise HTTPException(502, redact(f"LLM 호출 실패: {e}")) from e
    return {"article_id": article_id, "as_of": a["as_of"], "verdicts": [v.model_dump() for v in verdicts]}


@app.get("/api/disclosures")
def disclosures(company: str = "", status: str = "") -> list[dict]:
    return data().disclosures(company=company, status=status)


@app.get("/api/companies")
def companies() -> list[dict]:
    return data().company_summary()


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=valuation_news.MAX_TEXT)  # 뉴스 본문을 붙여 넣을 수 있다
    # 이전 답에서 부른 도구 이름(화면이 돌려보냄). 모델에게 도구 호출 기록으로 보여 준다(chat.api_message)
    tools: list[Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")]] = Field(default_factory=list, max_length=20)
    # 이 말 뒤에 화면에서 일어난 일("삼성중공업 종합 분석을 시작함"). 모델이 같은 일을 다시 제안하지 않게 한다
    events: list[Annotated[str, StringConstraints(max_length=200)]] = Field(default_factory=list, max_length=5)


class ChatCompany(BaseModel):
    """화면에 떠 있는 기업(기업 분석 화면). 둘 중 하나 이상. corp_name 은 분석 전 기업을 부를 때만 쓴다."""
    stock_code: str | None = Field(default=None, pattern=r"^[0-9A-Z]{6}$")
    corp_code: str | None = Field(default=None, pattern=r"^\d{8}$")
    corp_name: str | None = Field(default=None, max_length=100)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
    company: ChatCompany | None = None  # 있으면 그 기업의 저장된 분석 요약을 맥락으로 넣는다(09)
    document: str = Field(default="", pattern=r"^[0-9a-f]{0,12}$")  # 패널에 열린 보고서나 종합 분석의 id


CHAT_CAP_NOTICE = "오늘 비용 상한에 닿아 챗봇이 쉬고 있습니다. 내일(KST 자정 이후) 다시 물어보세요."
CHAT_ESTIMATE_USD = 0.10  # 답 하나 예약(Sonnet 5.5, 도구 몇 번). 오늘 남은 금액이 이보다 적으면 부르지 않고,
                          # 답 하나가 이만큼 쓰면 도구 루프를 멈춘다


def chat_client():
    """챗봇 LLM 클라이언트. 테스트에서 대역으로 바꾼다."""
    return anthropic.Anthropic()


OLD_MESSAGE_CHARS = 2000  # 마지막 질문 앞의 말은 이만큼만 다시 보낸다(붙여 넣은 뉴스가 질문마다 비용이 되지 않게)


@app.post("/api/chat")
def post_chat(req: ChatRequest) -> dict:
    return run_chat(req, None)


@app.post("/api/chat/stream")
def stream_chat(req: ChatRequest) -> StreamingResponse:
    """post_chat 과 같지만 한 줄에 JSON 하나씩 보낸다: {"step": [도구 이름]} 이 이어지고 {"done": 답} 또는 {"error": 사유, "status": 코드}."""
    lines: queue.Queue = queue.Queue()

    def work() -> None:
        try:
            lines.put({"done": run_chat(req, lambda names: lines.put({"step": names}))})
        except HTTPException as e:
            lines.put({"error": e.detail, "status": e.status_code})
        except Exception as e:  # 예외 문구에 키가 든 주소가 있을 수 있다
            log.error("챗봇 오류 %s", type(e).__name__)
            lines.put({"error": "답을 만들다 오류가 났습니다. 다시 시도하세요.", "status": 500})
        lines.put(None)

    def read():
        while (line := lines.get()) is not None:
            yield json.dumps(line, ensure_ascii=False, default=str) + "\n"

    threading.Thread(target=work, name="xcheck-chat", daemon=True).start()  # 화면이 끊겨도 비용 정산은 끝까지 한다
    return StreamingResponse(read(), media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})


def run_chat(req: ChatRequest, on_step) -> dict:
    """챗봇(Sonnet 5.5). 조회하고 제안한다. 비용이 드는 일은 시작하지 않는다(xcheck.web.desk). 오늘 남은 금액(예약 포함)이 답 하나 예약(CHAT_ESTIMATE_USD)보다 적으면
    LLM 을 부르지 않고 안내(refused="daily_cap")를 돌려준다. 부를 때는 그만큼 장부에 예약하고, 응답마다 실제 비용을
    kind="chat", note=실제로 답한 모델로 적으며 그만큼 예약을 줄인다(도는 동안 겹쳐 세지 않고, 루프가 중간에 실패해도
    쓴 만큼은 남는다). 쓴 비용이 예약에 닿으면 도구 루프를 멈추고(stopped="budget"), 끝나면 남은 예약을 푼다.
    company(선택, 화면의 현재 기업): 그 기업의 저장된 분석 요약(get_company_analysis 와 같은 요약)을 시스템 프롬프트 뒤에
    붙인다. 저장본이 없으면 '아직 분석 안 됨', 그 기업 분석 작업이 돌고 있으면 '진행 중'을 알린다. 분석은 시작하지 않는다."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "챗봇이 꺼져 있습니다: 서버에 ANTHROPIC_API_KEY 가 없습니다")
    if req.messages[-1].role != "user":
        raise HTTPException(400, "마지막 메시지는 질문이어야 합니다")
    ledger = cost_ledger()
    reservation = CHAT_ESTIMATE_USD
    hold = ledger.reserve(reservation, kind="chat")
    if hold is None:
        return {"text": CHAT_CAP_NOTICE, "tools": [], "usage": {}, "cost_usd": 0.0, "model": None,
                "refused": "daily_cap", "cost": ledger.status()}
    try:
        context = None
        if req.company and (req.company.stock_code or req.company.corp_code):
            co = req.company
            context = chat.company_context(
                config.DATA_DIR, stock_code=co.stock_code, corp_code=co.corp_code, corp_name=co.corp_name,
                running=jobs.running_for(corp_code=co.corp_code, stock_code=co.stock_code) is not None)
        desk = Desk(Paths(config.DATA_DIR), report_jobs)
        if req.document and (opened := desk.context(req.document)):
            context = (context or "") + opened
        messages = [m.model_dump() for m in req.messages]
        for m in messages[:-1]:
            if len(m["content"]) > OLD_MESSAGE_CHARS:
                m["content"] = m["content"][:OLD_MESSAGE_CHARS] + " …(뒤는 생략)"
        return chat.answer(data(), messages, client=chat_client(), desk=desk, on_step=on_step,
                           data_dir=config.DATA_DIR, budget_usd=reservation, context=context,
                           refresh=chat_refresh_hook(),
                           on_cost=lambda cost, model: ledger.draw(hold, cost, kind="chat", note=model))
    except anthropic.AuthenticationError as e:
        raise HTTPException(401, "Anthropic 인증 실패: .env 의 ANTHROPIC_API_KEY 를 확인하세요") from e
    except anthropic.APIError as e:
        raise HTTPException(502, redact(f"LLM 호출 실패: {e}")) from e
    finally:
        ledger.release(hold)


# ---------- 기업별 실시간 분석 ----------

analysis_clients: Callable[[], Clients] = Clients.from_env  # 테스트에서 대역으로 바꾼다
jobs = analyze.Jobs()


def cost_ledger() -> CostLedger:
    """볼륨의 비용 장부(분석·챗봇 공용, KST 하루 상한). 테스트에서 대역으로 바꾼다."""
    return CostLedger.for_data_dir(config.DATA_DIR)


def today_kst() -> date:
    return now_kst().date()


class AnalyzeRequest(BaseModel):
    query: str = Field(min_length=1, max_length=100)


@app.post("/api/analyze")
def analyze_start(req: AnalyzeRequest) -> dict:
    """기업명·종목코드·별칭으로 분석 시작. 모호하면 후보(candidates), 없으면 not_found, 정해지면 작업(job_id).
    같은 기업 작업이 돌고 있으면 그 작업을 돌려준다. 결과는 GET /api/analyze/{job_id} 로 조회."""
    clients = analysis_clients()
    dart = clients.dart()
    if dart is None:
        raise HTTPException(503, "기업 분석이 꺼져 있습니다: 서버에 DART_API_KEY 가 없습니다")
    pinned_clients = Clients(dart=lambda: dart, naver=clients.naver, llm=clients.llm)
    data_dir, as_of = config.DATA_DIR, today_kst()
    try:
        found = analyze.find_company(req.query, data_dir=data_dir, dart=dart)
    except analyze.AnalysisError as e:
        raise HTTPException(502, str(e)) from e
    if not isinstance(found, analyze.Found):
        return found.to_json()
    co = found.company
    ledger = cost_ledger()
    job, joined = jobs.start_or_join(
        co.corp_code, co.to_json(),
        lambda job: analyze.analyze_company(co, as_of, job, data_dir=data_dir, clients=pinned_clients,
                                            on_partial=job.set_partial, ledger=ledger),
        on_done=data.cache_clear)
    return {"kind": "job", "job_id": job.id, "company": co.to_json(), "status": job.status, "joined": joined}


@app.get("/api/analyze/{job_id}")
def analyze_job(job_id: str) -> dict:
    """작업 상태: running(stage·info·steps, result=공시 카드별 부분 결과, 카드마다 pending) /
    done(result=최종) / error(error.stage, error.message, result=그때까지의 부분 결과)."""
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "작업 없음")
    return job.to_json()


# ---------- 종합 분석(multi-agent-analysis) ----------

research_jobs = ResearchJobs()


class ResearchRequest(BaseModel):
    stock_code: str = Field(pattern=r"^[0-9A-Z]{6}$")
    question: str = Field(default="", max_length=MAX_QUESTION)  # 비우면 기본 질문
    fresh: bool = False  # 새로 실행: 저장된 결과를 쓰지 않는다


@app.post("/api/research")
def research_start(req: ResearchRequest) -> dict:
    """종합 분석 시작. kind 는 셋 중 하나다.
    - "job": 새 작업, 또는 같은 기업과 질문으로 이미 돌던 작업(joined=true). 조회는 GET /api/research/{job_id}
    - "saved": 6시간 안에 저장된 완전한 결과(LLM 을 부르지 않음)
    - "refused": 시작하지 않음(reason: daily_cap 하루 상한 / busy 동시 실행 상한). 저장된 결과가 있으면 saved 에 담는다"""
    clients = analysis_clients()
    dart, naver, llm = clients.dart(), clients.naver(), clients.llm()
    missing = [name for name, client in (("ANTHROPIC_API_KEY", llm), ("DART_API_KEY", dart),
                                         ("NAVER_HUB_CLIENT_ID/SECRET", naver)) if client is None]
    if missing:
        raise HTTPException(503, f"종합 분석이 꺼져 있습니다: 서버에 {', '.join(missing)} 가 없습니다")
    try:
        found = analyze.find_company(req.stock_code, data_dir=config.DATA_DIR, dart=dart)
    except analyze.AnalysisError as e:  # 사유에 외부 주소가 섞일 수 있어 내보내지 않는다
        raise HTTPException(502, "상장사 목록을 읽지 못했습니다") from e
    if not isinstance(found, analyze.Found) or found.company.stock_code != req.stock_code:
        raise HTTPException(404, "상장사 목록에 없는 종목코드입니다")
    return research_jobs.start(found.company, req.question, fresh=req.fresh, paths=Paths(config.DATA_DIR),
                               ledger=cost_ledger(), llm=llm, dart=dart, naver=naver, on_done=data.cache_clear)


@app.get("/api/research-example")
def research_compare_example() -> dict:
    """저장된 단일·멀티 비교 예시. LLM 도 외부 자료도 부르지 않는다. 모양은 xcheck.web.research_example."""
    return research_example.load()


@app.get("/api/find-company")
def find_company(q: str) -> dict:
    """기업 찾기(무료): found / candidates / not_found."""
    try:
        found = analyze.find_company(q[:100], data_dir=config.DATA_DIR, dart=analysis_clients().dart())
    except analyze.AnalysisError as e:
        raise HTTPException(502, "상장사 목록을 읽지 못했습니다") from e
    return {"kind": "found", "company": found.company.to_json()} if isinstance(found, analyze.Found) else found.to_json()


@app.get("/api/analyses/{stock_code}")
def saved_analysis(stock_code: str) -> dict:
    """그 기업의 마지막 공시·기사 대조 결과."""
    saved = analyze.load_analysis(Paths(config.DATA_DIR), stock_code) if re.fullmatch(r"[0-9A-Z]{6}", stock_code) else None
    if saved is None:
        raise HTTPException(404, "저장된 결과가 없습니다")
    return saved


@app.get("/api/home")
def home() -> dict:
    """첫 화면: 먼저 해 볼 일(LLM 없음)과 보관함의 공시·기사 대조 목록."""
    paths = Paths(config.DATA_DIR)
    try:
        tips = suggestions(paths, report_jobs, data())
    except Exception as e:  # 뉴스·공시 데이터를 못 읽어도 보관함은 열려야 한다
        log.error("첫 화면 제안 오류 %s", type(e).__name__)
        tips = []
    return {"suggestions": tips,
            "analyses": [{"company": a["company"], "as_of": a.get("as_of"), "cards": len(a.get("filings") or [])} for a in analyze.list_analyses(paths)]}


@app.get("/api/research/{job_id}")
def research_job(job_id: str) -> dict:
    """종합 분석 작업 상태(running / done / error). 모양은 xcheck.web.research_jobs.ResearchJob.to_json."""
    job = research_jobs.get(job_id)
    if job is None and (doc := ReportStore(Paths(config.DATA_DIR).reports).get(job_id)) and doc["kind"] == "research":
        return stored_job(doc)
    if job is None:
        raise HTTPException(404, "작업 없음")
    return job.to_json()


# ---------- 보고서 에이전트(report-agent) ----------

report_jobs = ReportJobs()


class ReportRequest(BaseModel):
    text: str = Field(default="", max_length=valuation_news.MAX_TEXT)  # 기업명·종목코드 또는 뉴스 본문
    article_id: str = ""                                   # 사이트에 있는 기사
    stock_code: str = Field(default="", pattern=r"^([0-9A-Z]{6})?$")  # 후보에서 고른 기업
    kind: Literal["", "valuation", "news"] = ""            # 사용자가 승인한 일. 있으면 다른 일로 시작하지 않는다
    from_report: str = ""                                  # 이 뉴스 보고서에서 가치평가로 이어간다
    fresh: bool = False


class AssumptionChanges(BaseModel):
    """바꿀 가정만 넣는다. 비율은 % 단위. price 는 null 이면 주가를 쓰지 않는다."""
    growth: list[float] | None = None
    margin: list[float] | None = None
    tax: float | None = None
    sales_to_capital: float | None = None
    rf: float | None = None
    mrp: float | None = None
    beta: float | None = None
    cost_of_debt: float | None = None
    terminal_growth: float | None = None
    price: float | None = None


class ReportChoice(BaseModel):
    choices: list[str] = Field(max_length=4)
    changes: AssumptionChanges = AssumptionChanges()


def _report_call(fn):
    try:
        return fn()
    except Refused as e:
        raise HTTPException(e.status, e.message) from e


def _report_tools() -> Tools:
    clients = analysis_clients()
    tools = Tools(clients.llm(), clients.dart(), clients.naver())
    missing = [n for n, c in (("ANTHROPIC_API_KEY", tools.llm), ("DART_API_KEY", tools.dart),
                              ("NAVER_HUB_CLIENT_ID/SECRET", tools.naver)) if c is None]
    if missing:
        raise HTTPException(503, f"보고서 에이전트가 꺼져 있습니다: 서버에 {', '.join(missing)} 가 없습니다")
    return tools


@app.post("/api/reports")
def report_start(req: ReportRequest) -> dict:
    """보고서 시작. kind: job(새 작업) / existing(오늘 만들었거나 이어갈 보고서) / candidates(기업을 골라야 함) /
    not_found / need_text(링크만 보냄). 뒤의 셋은 LLM 을 부르지 않는다. 글이 길면 뉴스로, 짧으면 기업명으로 본다."""
    paths, text, news = Paths(config.DATA_DIR), req.text.strip(), None
    kind = "valuation"
    if req.from_report:
        source = report_jobs.get(req.from_report, paths)
        if source is None or source["kind"] != "news":
            raise HTTPException(404, "뉴스 보고서가 없습니다")
        news, code = source["news"], source["company"]["stock_code"]
    elif req.article_id:
        a = data().article(req.article_id)
        if a is None:
            raise HTTPException(404, "기사 없음")
        kind, code = "news", req.stock_code or a["stock_code"] or ""
        news = {"title": a["title"] or "", "text": a["text"] or a["title"] or "", "url": a["url"] or "",
                "date": (a["published_at"] or a["as_of"] or "")[:10], "summary": True}  # 저장된 글은 검색 요약이다
    elif valuation_news.only_link(text):
        return {"kind": "need_text", "message": "링크의 기사는 읽어 오지 않습니다. 기사 본문을 붙여 넣어 주세요."}
    elif valuation_news.looks_like_news(text):
        kind, code = "news", req.stock_code
        news = {"title": text.splitlines()[0][:120], "text": text, "url": "", "date": ""}
    elif not (code := req.stock_code) and not text:
        raise HTTPException(422, "기업명이나 뉴스를 입력하세요")
    if req.kind and req.kind != kind:  # 상한이 다른 일을 승인 없이 시작하지 않게
        raise HTTPException(422, "뉴스 본문을 40자 이상 붙여 넣어 주세요" if req.kind == "news" else "기업명이나 종목코드를 입력하세요")
    tools = _report_tools()
    try:
        if not code and kind == "news":
            entries = load_or_fetch(paths.corp_list, tools.dart)
            by_stock, by_corp = default_aliases(paths.dart_db)
            listed = {e.stock_code: by_corp[e.corp_code] for e in entries if e.corp_code in by_corp}
            found = valuation_news.companies_in(news["text"], entries, valuation_news.names_by_stock(by_stock, listed))
            if not found:
                return {"kind": "not_found", "similar": [], "message": "글에서 상장사를 찾지 못했습니다. 본문 첫 줄에 기업의 정식 이름을 적어 다시 시도하세요."}
            if len(found) > 1 or not found[0][1]:
                return {"kind": "candidates", "candidates": [e.to_json() for e, _ in found]}
            code = found[0][0].stock_code
        hit = analyze.find_company(code or text, data_dir=config.DATA_DIR, dart=tools.dart)
    except (analyze.AnalysisError, CorpListError) as e:
        raise HTTPException(502, "상장사 목록을 읽지 못했습니다") from e
    if not isinstance(hit, analyze.Found):
        return hit.to_json()
    company = hit.company
    try:
        induty = str(tools.dart.company_info(company.corp_code).get("induty_code") or "")
    except Exception:  # 예외 문구에 인증키가 든 주소가 있을 수 있다
        raise HTTPException(502, "OpenDART 에서 기업 정보를 받지 못했습니다") from None
    if kind == "valuation" and valuation_baseline.is_financial(company.corp_name, induty):
        raise HTTPException(422, FINANCIAL)
    return _report_call(lambda: report_jobs.start(kind, company, news=news, fresh=req.fresh, paths=paths, ledger=cost_ledger(), tools=tools))


@app.get("/api/reports")
def report_list() -> list[dict]:
    return report_jobs.list(Paths(config.DATA_DIR))


@app.get("/api/reports/{report_id}")
def report_get(report_id: str) -> dict:
    doc = report_jobs.get(report_id, Paths(config.DATA_DIR))
    if doc is None:
        raise HTTPException(404, "보고서 없음")
    return doc


@app.get("/api/reports/{report_id}/page")
def report_page_get(report_id: str, download: bool = False) -> Response:
    """완성된 보고서를 독립 HTML 문서로. download 면 파일로 저장한다. 종합 분석도 여기서 연다."""
    paths = Paths(config.DATA_DIR)
    doc = report_jobs.get(report_id, paths)
    if doc is None and (found := ReportStore(paths.reports).get(report_id)) and found["kind"] == "research":
        doc = found
    if doc is None:
        raise HTTPException(404, "보고서 없음")
    try:
        body = report_page.render(doc)
    except ValueError:
        raise HTTPException(409, "아직 완성되지 않은 보고서입니다") from None
    headers = {"Content-Security-Policy": report_page.CSP + "; frame-ancestors 'self'", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
    if download:
        name = quote(f"{doc['company']['corp_name']}_{report_page.KIND[doc['kind']]}_{doc['as_of']}.html".replace(" ", "_"))
        headers["Content-Disposition"] = f"attachment; filename=\"report-{doc['as_of']}.html\"; filename*=UTF-8''{name}"
    return Response(body, media_type="text/html; charset=utf-8", headers=headers)


@app.delete("/api/reports/{report_id}")
def report_delete(report_id: str) -> dict:
    paths = Paths(config.DATA_DIR)
    if not _report_call(lambda: report_jobs.delete(report_id, paths)):
        raise HTTPException(404, "보고서 없음")
    research_jobs.forget(report_id, paths)  # 종합 분석이면 메모리와 6시간 저장에서도 지운다
    return {"deleted": True}


@app.post("/api/reports/{report_id}/preview")
def report_preview(report_id: str, req: ReportChoice) -> dict:
    """고른 시나리오가 만드는 가정(무료). 주당 가치는 주지 않는다."""
    return _report_call(lambda: report_jobs.preview(report_id, req.choices, req.changes.model_dump(exclude_unset=True), Paths(config.DATA_DIR)))


@app.post("/api/reports/{report_id}/choose")
def report_choose(report_id: str, req: ReportChoice) -> dict:
    """시나리오를 정하고 계산·검토·글쓰기를 이어간다(LLM 을 부른다)."""
    tools = _report_tools()
    return _report_call(lambda: report_jobs.choose(report_id, req.choices, req.changes.model_dump(exclude_unset=True),
                                                   Paths(config.DATA_DIR), cost_ledger(), tools))


@app.post("/api/reports/{report_id}/recalculate")
def report_recalculate(report_id: str, req: AssumptionChanges) -> dict:
    """가정만 바꿔 새 판을 만든다(무료, LLM 을 부르지 않음)."""
    return _report_call(lambda: report_jobs.recalculate(report_id, req.model_dump(exclude_unset=True), Paths(config.DATA_DIR)))

"""웹 화면: 실시간 뉴스 · 실시간 공시 · 질문 챗봇.  실행: uv run xcheck web  (기본 http://127.0.0.1:8000)

기존 HTTP API(POST /verify, GET /health)도 같은 서버에 붙는다.
"""
from __future__ import annotations

import base64
import os
import secrets
from contextlib import asynccontextmanager
from datetime import date
from functools import lru_cache
from pathlib import Path

import anthropic
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from xcheck.api import app as api_app
from xcheck import config
from xcheck.verify import Article, verify
from xcheck.verify.disclosures import DartStore
from xcheck.web import chat
from xcheck.web.live_data import LiveData
from xcheck.web.refresh import Refresher, seed_state

STATIC = Path(__file__).parent / "static"
refresher: Refresher | None = None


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
    """자동 갱신 상태: 켜짐 여부, 다음 실행 시각, 마지막 결과(새 공시·기사·판정 수, 비용, 건너뛴 단계)."""
    if refresher is None:
        return {"enabled": False}
    st = refresher.status()
    last = st.get("last") or {}
    st["last"] = {k: v for k, v in last.items() if k != "trace"} if last else None
    return {"enabled": os.environ.get("XCHECK_REFRESH") == "1", **st}


@app.post("/api/refresh")
def refresh_now() -> dict:
    """지금 한 번 갱신(백그라운드). 이미 돌고 있으면 started=false."""
    if refresher is None:
        raise HTTPException(503, "갱신기가 아직 준비되지 않았습니다")
    return {"started": refresher.run_in_background()}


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
        raise HTTPException(502, f"LLM 호출 실패: {e}") from e
    return {"article_id": article_id, "as_of": a["as_of"], "verdicts": [v.model_dump() for v in verdicts]}


@app.get("/api/disclosures")
def disclosures(company: str = "", status: str = "") -> list[dict]:
    return data().disclosures(company=company, status=status)


@app.get("/api/companies")
def companies() -> list[dict]:
    return data().company_summary()


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)


@app.post("/api/chat")
def post_chat(req: ChatRequest) -> dict:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "챗봇이 꺼져 있습니다: 서버에 ANTHROPIC_API_KEY 가 없습니다")
    if req.messages[-1].role != "user":
        raise HTTPException(400, "마지막 메시지는 질문이어야 합니다")
    try:
        return chat.answer(data(), [m.model_dump() for m in req.messages])
    except anthropic.AuthenticationError as e:
        raise HTTPException(401, "Anthropic 인증 실패: .env 의 ANTHROPIC_API_KEY 를 확인하세요") from e
    except anthropic.APIError as e:
        raise HTTPException(502, f"LLM 호출 실패: {e}") from e

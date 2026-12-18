"""웹 화면: 실시간 뉴스 · 실시간 공시 · 질문 챗봇.  실행: uv run xcheck web  (기본 http://127.0.0.1:8000)

기존 HTTP API(POST /verify, GET /health)도 같은 서버에 붙는다.
"""
from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path

import anthropic
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from xcheck.api import app as api_app
from xcheck.verify import Article, verify
from xcheck.verify.disclosures import DartStore
from xcheck.web import chat
from xcheck.web.live_data import LiveData

STATIC = Path(__file__).parent / "static"

app = FastAPI(title="xcheck live", description="공시·뉴스 교차검증 — 실시간 화면")
app.include_router(api_app.router)


@lru_cache(maxsize=1)
def data() -> LiveData:
    return LiveData.from_config()


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/stats")
def stats() -> dict:
    d = data()
    return {"news": d.news_stats(), "disclosures": d.disclosure_stats()}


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
    if req.messages[-1].role != "user":
        raise HTTPException(400, "마지막 메시지는 질문이어야 합니다")
    try:
        return chat.answer(data(), [m.model_dump() for m in req.messages])
    except anthropic.AuthenticationError as e:
        raise HTTPException(401, "Anthropic 인증 실패: .env 의 ANTHROPIC_API_KEY 를 확인하세요") from e
    except anthropic.APIError as e:
        raise HTTPException(502, f"LLM 호출 실패: {e}") from e

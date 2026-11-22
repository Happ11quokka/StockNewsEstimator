"""HTTP API: POST /verify, GET /health.  실행: uv run uvicorn xcheck.api:app"""
from __future__ import annotations

from datetime import date

from fastapi import FastAPI
from pydantic import BaseModel

from xcheck import llm
from xcheck.verify import Article, Verdict, verify
from xcheck.verify.disclosures import DartStore

app = FastAPI(title="xcheck", description="공시·뉴스 교차검증")


class VerifyRequest(BaseModel):
    article: Article
    as_of: date  # 기준일(기사 발행일, KST)


class VerifyResponse(BaseModel):
    article_id: str
    as_of: date
    verdicts: list[Verdict]


def run_verify(article: Article, as_of: date) -> VerifyResponse:
    """CLI 와 API 가 공유하는 단일 경로."""
    return VerifyResponse(article_id=article.id, as_of=as_of, verdicts=verify(article, as_of))


@app.post("/verify", response_model=VerifyResponse)
def post_verify(req: VerifyRequest) -> VerifyResponse:
    return run_verify(req.article, req.as_of)


@app.get("/health")
def health() -> dict:
    store = DartStore.from_env()
    try:
        snapshot, status = store.snapshot_date(), "ok"
    except FileNotFoundError:
        snapshot, status = None, "no-data"
    return {"status": status, "models": llm.models(), "data_snapshot": snapshot, "dart_db": store.path.name}

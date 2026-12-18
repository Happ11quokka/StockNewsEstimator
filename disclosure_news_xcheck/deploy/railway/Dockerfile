# xcheck 웹 화면(실시간 뉴스·실시간 공시·질문 챗봇) — Railway 배포용.
# 이 파일은 scripts/build-railway-bundle.sh 가 만든 번들 폴더 안에서 쓰인다(데이터는 git 밖).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN uv sync --frozen --no-dev
COPY data ./data
ENV XCHECK_DATA_DIR=/app/data \
    XCHECK_DART_DB=/app/data/live/dart_2026.sqlite \
    XCHECK_LLM_LOG=/app/data/llm_calls.jsonl \
    PATH="/app/.venv/bin:$PATH"
CMD ["sh", "-c", "uvicorn xcheck.web.app:app --host 0.0.0.0 --port ${PORT:-8000}"]

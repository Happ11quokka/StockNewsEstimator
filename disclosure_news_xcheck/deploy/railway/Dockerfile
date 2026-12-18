# xcheck 웹 화면(실시간 뉴스·실시간 공시·질문 챗봇) — Railway 배포용.
# 이 파일은 scripts/build-railway-bundle.sh 가 만든 번들 폴더 안에서 쓰인다(데이터는 git 밖).
#
# 데이터: 이미지의 /app/seed 는 초기본이다. 서버는 /data(Railway 볼륨)에 데이터를 두고, 비어 있으면 seed 를 복사한다.
# 자동 갱신(XCHECK_REFRESH=1): 매일 07:30·18:30(KST) 새 공시와 상장사 목록만 받아 /data 에 합친다(xcheck.web.refresh, NAVER·LLM 없음).
# 필요한 서버 변수: DART_API_KEY, NAVER_HUB_CLIENT_ID, NAVER_HUB_CLIENT_SECRET, ANTHROPIC_API_KEY(+ XCHECK_WEB_PASSWORD).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN uv sync --frozen --no-dev
COPY .scratch ./.scratch
COPY data ./seed
ENV XCHECK_DATA_DIR=/data \
    XCHECK_SEED_DIR=/app/seed \
    XCHECK_DART_DB=/data/live/dart_2026.sqlite \
    XCHECK_LLM_LOG=/data/llm_calls.jsonl \
    XCHECK_REFRESH=1 \
    PATH="/app/.venv/bin:$PATH"
CMD ["sh", "-c", "uvicorn xcheck.web.app:app --host 0.0.0.0 --port ${PORT:-8000}"]

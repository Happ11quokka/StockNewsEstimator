"""공용 픽스처: 작은 DART DB 조각 + 뉴스 조각 + 녹화된 LLM 응답 + 녹화된 OpenDART 응답.

테스트는 네트워크와 3.2GB 원본 DB, 143MB 뉴스 xlsx 없이 돈다. LLM 응답을 다시 녹화하려면
`XCHECK_RECORD=1 uv run pytest` (루트 .env 의 ANTHROPIC_API_KEY 사용).
OpenDART 응답은 `uv run python tests/fixtures/dart/record.py` 로 다시 녹화한다.
"""
from __future__ import annotations

import csv
import os
import sqlite3
from pathlib import Path

import httpx
import openpyxl
import pytest

FIXTURES = Path(__file__).parent / "fixtures"
DART_FIXTURES = FIXTURES / "dart"
FAKE_DART_KEY = "test-key-not-real"


# --- OpenDART(xcheck.dart_api) 용: 녹화 응답 재생 ---

def fixture_name(request: httpx.Request) -> str:
    """요청 → 녹화 파일 이름. 키(crtfc_key)는 이름에 넣지 않는다."""
    p = request.url.params
    endpoint = request.url.path.rsplit("/", 1)[-1]
    if endpoint == "list.json":
        return "list_{}_{}_{}_{}_p{}_n{}.json".format(
            p["corp_code"], p["bgn_de"], p["end_de"], p.get("pblntf_ty", ""),
            p.get("page_no", "1"), p.get("page_count", "10"))
    if endpoint == "document.xml":
        return "document_{}.zip".format(p["rcept_no"])
    raise ValueError(f"녹화하지 않은 엔드포인트: {endpoint}")


class DartReplay:
    """녹화 응답을 돌려주는 httpx 전송층. 받은 요청을 기록해 둔다."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = DART_FIXTURES / fixture_name(request)
        if not path.exists():
            return httpx.Response(599, text=f"녹화 없음: {path.name}")
        return httpx.Response(200, content=path.read_bytes())

    def count(self, endpoint: str) -> int:
        return sum(1 for r in self.requests if r.url.path.endswith(endpoint))


@pytest.fixture
def dart_replay() -> DartReplay:
    return DartReplay()


@pytest.fixture
def dart_client(dart_replay):
    from xcheck.dart_api import DartClient

    http = httpx.Client(transport=httpx.MockTransport(dart_replay),
                        base_url="https://opendart.fss.or.kr/api/")
    return DartClient(FAKE_DART_KEY, http=http, delay=0, page_count=10)


def build_dart_db(path: Path, drop_rcept_nos: tuple[str, ...] = (), extra: tuple[str, ...] = ()) -> Path:
    """기본 조각(스키마 + 2023-02 ~ 07) 위에 extra 조각(INSERT 만 든 SQL 파일 이름)을 덧붙인다."""
    con = sqlite3.connect(path)
    for name in ("dart_samsung_bio.sql", *extra):
        con.executescript((FIXTURES / name).read_text(encoding="utf-8"))
    for rno in drop_rcept_nos:
        for table in ("documents", "exchange_fields", "corrections", "correction_items"):
            con.execute(f"delete from {table} where rcept_no=?", (rno,))
    con.commit()
    con.close()
    return path


@pytest.fixture
def dart_db(tmp_path, monkeypatch):
    """삼성바이오로직스 2023-02 ~ 07 공시 조각을 가리키도록 환경을 맞춘다."""
    db = build_dart_db(tmp_path / "dart.sqlite")
    monkeypatch.setenv("XCHECK_DART_DB", str(db))
    return db


@pytest.fixture
def dart_db_2023h2(tmp_path, monkeypatch):
    """삼성바이오로직스 2023-02 ~ 09 (BMS 계약과 그 사후 정정 포함)."""
    db = build_dart_db(tmp_path / "dart_h2.sqlite", extra=("dart_samsung_bio_2023h2.sql",))
    monkeypatch.setenv("XCHECK_DART_DB", str(db))
    return db


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """기본 경로(DATA_DIR/labels, DATA_DIR/metamorphic/<split>.jsonl …)가 레포의 실제 data/ 를 읽지 않게."""
    from xcheck import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")


@pytest.fixture(autouse=True)
def recorded_llm(tmp_path, monkeypatch):
    monkeypatch.setenv("XCHECK_LLM_CACHE", str(FIXTURES / "llm"))
    monkeypatch.setenv("XCHECK_LLM_LOG", str(tmp_path / "llm_calls.jsonl"))
    monkeypatch.setenv("XCHECK_LLM_OFFLINE", "0" if os.environ.get("XCHECK_RECORD") == "1" else "1")


# --- 사건 데이터셋(xcheck.dataset) 용: 공급계약 공시 조각 + 뉴스 조각 ---

def news_rows() -> list[dict]:
    with open(FIXTURES / "news_slice.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_news_xlsx(rows: list[dict], path: Path) -> Path:
    """원본 merged_sentiment.xlsx 와 같은 열 순서로 쓴다. 일자·matched_isin 은 원본처럼 정수."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(list(rows[0].keys()))
    for r in rows:
        ws.append([int(v) if k in ("일자", "matched_isin") and v.isdigit() else v
                   for k, v in r.items()])
    wb.save(path)
    return path


@pytest.fixture
def contract_db(tmp_path) -> Path:
    """dart.sqlite 에서 사건 구성이 읽는 표(companies, contract_events, corrections, contract_chain) 조각."""
    path = tmp_path / "contracts.sqlite"
    con = sqlite3.connect(path)
    con.executescript((FIXTURES / "dart_slice.sql").read_text(encoding="utf-8"))
    con.commit()
    con.close()
    return path


@pytest.fixture
def news_xlsx(tmp_path) -> Path:
    return write_news_xlsx(news_rows(), tmp_path / "news.xlsx")


def page_text() -> str:
    """화면을 이루는 파일(index.html, views.js, chat.js)을 이어 붙인 글."""
    import xcheck.web

    static = Path(xcheck.web.__file__).parent / "static"
    return "\n".join((static / n).read_text(encoding="utf-8") for n in ("index.html", "views.js", "chat.js"))

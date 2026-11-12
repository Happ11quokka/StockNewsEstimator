"""공용 테스트 도구. OpenDART 는 녹화 응답(tests/fixtures/dart)으로 재생한다 — 네트워크 없음."""
from __future__ import annotations

from pathlib import Path

import httpx
import pytest

DART_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "dart"
FAKE_KEY = "test-key-not-real"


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
    return DartClient(FAKE_KEY, http=http, delay=0, page_count=10)

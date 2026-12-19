"""웹 서버 실행에 함께 쓰는 조각: 외부 클라이언트 묶음(Clients). 데이터 폴더 경로(Paths)는 xcheck.paths 에 있다.
자동 갱신(xcheck.web.refresh)·기업 분석(xcheck.web.analyze)·챗봇·비용 장부가 같이 쓴다.
KST 시계는 xcheck.timeutil, 원자적 파일 쓰기는 xcheck.fsutil 에 있다(dart_api 도 쓰므로 web 밖의 중립 모듈).
무거운 의존성은 import 하지 않는다(클라이언트는 만들 때 import).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

from xcheck.fsutil import FILINGS_DB_LOCK  # noqa: F401  (기존 import 유지)
from xcheck.paths import Paths  # noqa: F401  (기존 import 유지)


@dataclass
class Clients:
    """외부 클라이언트 생성기. 테스트에서 대역으로 바꾼다. None 을 돌려주면 그 단계를 건너뛴다."""
    dart: Callable[[], object | None]
    naver: Callable[[], object | None]
    llm: Callable[[], object | None]

    @classmethod
    def from_env(cls) -> "Clients":
        def dart():
            if not os.environ.get("DART_API_KEY"):
                return None
            from xcheck.dart_api.client import DartClient
            return DartClient(os.environ["DART_API_KEY"])

        def naver():
            if not (os.environ.get("NAVER_HUB_CLIENT_ID") and os.environ.get("NAVER_HUB_CLIENT_SECRET")):
                return None
            from xcheck.news_api import NaverHubNewsClient
            return NaverHubNewsClient.from_env()

        def llm():
            if not os.environ.get("ANTHROPIC_API_KEY"):
                return None
            from xcheck.llm import LLM
            return LLM.from_env()

        return cls(dart, naver, llm)

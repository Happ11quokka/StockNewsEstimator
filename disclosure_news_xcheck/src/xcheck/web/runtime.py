"""웹 서버 실행에 함께 쓰는 조각: 데이터 폴더 경로(Paths), 외부 클라이언트 묶음(Clients), KST 시계, 원자적 파일 쓰기,
공시 DB 쓰기 잠금. 자동 갱신(xcheck.web.refresh)·기업 분석(xcheck.web.analyze)·챗봇·비용 장부가 같이 쓴다.
무거운 의존성은 import 하지 않는다(클라이언트는 만들 때 import).
"""
from __future__ import annotations

import os
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

KST = timezone(timedelta(hours=9))

# 공시 DB(dart_2026.sqlite)에 쓰는 쪽(자동 갱신 update_dart, 기업 분석 sync_filings)이 같은 프로세스 안에서 함께 잡는다.
FILINGS_DB_LOCK = threading.Lock()


def now_kst() -> datetime:
    return datetime.now(KST)


def atomic_write_text(path: Path, text: str) -> None:
    """같은 폴더의 고유한 임시 파일에 쓰고 바꿔 넣는다. 동시에 쓰는 두 쪽이 서로의 임시 파일을 덮지 않는다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


@dataclass
class Paths:
    data_dir: Path

    @property
    def dart_db(self) -> Path:
        return self.data_dir / "live" / "dart_2026.sqlite"

    @property
    def news_db(self) -> Path:
        return self.data_dir / "live" / "naver_news.sqlite"

    @property
    def labels(self) -> Path:
        return self.data_dir / "labels" / "live.run1.jsonl"

    @property
    def state(self) -> Path:
        return self.data_dir / "live" / "refresh_state.json"

    @property
    def work(self) -> Path:
        return self.data_dir / "live" / "refresh_work"

    @property
    def corp_list(self) -> Path:
        """상장사 목록(OpenDART 기업 고유번호 목록 중 종목코드 있는 것). xcheck.dart_api.corp_codes"""
        return self.data_dir / "live" / "corp_list.json"

    @property
    def company_fetch(self) -> Path:
        """기업별 실시간 분석이 공시를 마지막으로 받은 날(기업마다). xcheck.web.analyze"""
        return self.data_dir / "live" / "company_fetch.sqlite"

    @property
    def article_search_cache(self) -> Path:
        """기사 검색 결과 6시간 캐시. xcheck.web.article_search.ArticleSearchCache"""
        return self.data_dir / "live" / "article_search_cache.sqlite"

    @property
    def analyses(self) -> Path:
        """기업마다 마지막으로 끝난 분석 결과(Analysis JSON, <종목코드>.json). 챗봇이 읽는다. xcheck.web.analyze"""
        return self.data_dir / "live" / "analyses"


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

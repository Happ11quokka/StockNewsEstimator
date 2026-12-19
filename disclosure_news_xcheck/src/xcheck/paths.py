"""데이터 폴더(영구 볼륨) 안의 파일 위치. 웹, 명령줄, 종합 분석, 연구가 같이 쓴다."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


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
    def research_cache(self) -> Path:
        """종합 분석의 완전한 결과 6시간 저장. xcheck.web.research_jobs.ResultCache"""
        return self.data_dir / "live" / "research_cache.sqlite"

    @property
    def reports(self) -> Path:
        """보고서 에이전트의 보고서(지울 때까지 보관)와 사용자의 선택을 기다리는 작업. xcheck.valuation.store"""
        return self.data_dir / "live" / "reports.sqlite"

    @property
    def analyses(self) -> Path:
        """기업마다 마지막으로 끝난 분석 결과(Analysis JSON, <종목코드>.json). 챗봇이 읽는다. xcheck.web.analyze"""
        return self.data_dir / "live" / "analyses"

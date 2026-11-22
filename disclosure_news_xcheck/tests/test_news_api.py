"""NAVER API HUB / Google 뉴스 RSS 클라이언트와 공시 → 관련 기사 후보 찾기.

네트워크 없이 tests/fixtures/news 의 응답 파일을 httpx.MockTransport 로 돌려준다.
응답 파일은 공식 문서의 응답 형식을 따른 합성 녹화본이다(NAVER 검색 결과는 약관상 장기 저장 불가).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from xcheck.news_api import (
    ContractDisclosure,
    GoogleNewsRssClient,
    NaverHubError,
    NaverHubNewsClient,
    find_related_news,
)
from xcheck.cli import main

FIX = Path(__file__).parent / "fixtures" / "news"
KST = timezone(timedelta(hours=9))


def naver_replay(routes: dict[str, str], seen: list[httpx.Request] | None = None):
    """query 문자열 → 응답 파일. 모르는 query 는 빈 결과."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        q = request.url.params.get("query")
        if q in routes:
            name = routes[q]
            status = 400 if name.startswith("naver_error") else 200
            return httpx.Response(status, content=(FIX / name).read_bytes())
        empty = {"lastBuildDate": "", "total": 0, "start": 1, "display": 0, "items": []}
        return httpx.Response(200, json=empty)

    return httpx.MockTransport(handler)


def test_naver_search_sends_hub_request_and_parses_items():
    seen: list[httpx.Request] = []
    client = NaverHubNewsClient(
        "id-x", "secret-y",
        transport=naver_replay({"두산퓨얼셀 공급계약": "naver_doosanfc_contract.json"}, seen))

    items = client.search("두산퓨얼셀 공급계약")

    req = seen[0]
    assert req.url.host == "naverapihub.apigw.ntruss.com"
    assert req.url.path == "/search/v1/news"
    assert req.headers["X-NCP-APIGW-API-KEY-ID"] == "id-x"
    assert req.headers["X-NCP-APIGW-API-KEY"] == "secret-y"
    assert req.url.params["display"] == "100"
    assert req.url.params["sort"] == "sim"

    assert len(items) == 3
    first = items[0]
    assert first.title == '두산퓨얼셀, 한국종합기술과 304억 연료전지 공급계약 "체결"'
    assert first.url == "https://news.example.com/a/1001"
    assert first.description.startswith("두산퓨얼셀은 19일")
    assert first.published_at == datetime(2026, 3, 19, 16, 20, tzinfo=KST)
    assert first.source == "naver"
    # originallink 가 비면 네이버 link 를 쓴다
    assert items[2].url == "https://n.news.naver.example/article/1002"


def test_naver_search_error_raises_with_code():
    client = NaverHubNewsClient(
        "id", "secret", transport=naver_replay({"두산퓨얼셀": "naver_error_se03.json"}))
    with pytest.raises(NaverHubError) as e:
        client.search("두산퓨얼셀", start=1001)
    assert e.value.status == 400
    assert e.value.code == "SE03"


def test_naver_gateway_error_raises():
    def handler(request):
        return httpx.Response(401, json={"error": {
            "errorCode": "200", "message": "Authentication Failed", "details": "x"}})
    client = NaverHubNewsClient("id", "bad", transport=httpx.MockTransport(handler))
    with pytest.raises(NaverHubError) as e:
        client.search("아무거나")
    assert e.value.status == 401
    assert "Authentication Failed" in str(e.value)


DOOSAN_FC = ContractDisclosure(
    rcept_no="20260319801422", corp_name="두산퓨얼셀", rcept_dt=date(2026, 3, 19),
    counterparty="㈜한국종합기술", amount_krw=30_400_000_000)


def test_related_news_keeps_window_mentions_company_and_dedupes():
    seen: list[httpx.Request] = []
    client = NaverHubNewsClient("id", "secret", transport=naver_replay({
        "두산퓨얼셀 공급계약": "naver_doosanfc_contract.json",
        "두산퓨얼셀 한국종합기술": "naver_doosanfc_counterparty.json",
    }, seen))

    found = find_related_news(DOOSAN_FC, client)

    # 공시일 ±3일(3/16~3/22 KST), 기업명 언급, URL 중복 제거, 발행시각 순
    assert [n.url for n in found] == [
        "https://news.example.com/a/1001",
        "https://n.news.naver.example/article/1002",
    ]
    queries = {r.url.params["query"] for r in seen}
    assert "두산퓨얼셀 한국종합기술" in queries  # 상대방 표기에서 ㈜ 제거
    assert "두산퓨얼셀 304억" in queries  # 계약금액 억 단위


def test_related_news_searches_former_listed_name():
    """DB corp_name 이 바뀐 사명이어도 당시 기사에 쓰인 상장명(alias)으로 찾는다."""
    lig = ContractDisclosure(
        rcept_no="20260106800434", corp_name="LIG디펜스앤에어로스페이스",
        aliases=("LIG넥스원",), rcept_dt=date(2026, 1, 6),
        counterparty="주식회사 대한항공", amount_krw=108_500_000_000)
    client = NaverHubNewsClient("id", "secret", transport=naver_replay({
        "LIG넥스원 대한항공": "naver_lig_alias.json"}))

    found = find_related_news(lig, client)

    assert [n.url for n in found] == ["https://news.example.com/b/2001"]


def test_google_rss_search_uses_date_operators_and_parses_kst():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=(FIX / "google_doosanfc.xml").read_bytes())

    client = GoogleNewsRssClient(transport=httpx.MockTransport(handler))
    items = client.search_between("두산퓨얼셀 공급계약", date(2026, 3, 16), date(2026, 3, 22))

    req = seen[0]
    assert req.url.host == "news.google.com"
    assert req.url.path == "/rss/search"
    # Google 의 before: 는 그 날짜를 포함하지 않으므로 하루 뒤로
    assert req.url.params["q"] == "두산퓨얼셀 공급계약 after:2026-03-16 before:2026-03-23"
    assert req.url.params["ceid"] == "KR:ko"

    # 3/22 16:30 GMT = 3/23 01:30 KST → 창 밖이라 빠진다
    assert len(items) == 1
    first = items[0]
    assert first.title == "두산퓨얼셀, 한국종합기술과 304억 연료전지 공급계약"
    assert first.url == "https://news.google.example/rss/articles/AAA?oc=5"
    assert first.published_at == datetime(2026, 3, 19, 16, 20, tzinfo=KST)
    assert first.source == "google"


def _tiny_dart_db(path: Path) -> Path:
    """DART DB 의 필요한 열만 가진 픽스처(실제 DB 와 같은 테이블·열 이름)."""
    con = sqlite3.connect(path)
    con.executescript("""
        create table companies(corp_code text, stock_code text, corp_name text, listed_name text);
        create table documents(rcept_no text, corp_code text, corp_name text, doc_subtype text,
                               rcept_dt text, is_correction int);
        create table contract_events(rcept_no text, counterparty text, amount_krw real);
        insert into companies values('01234567','079550','LIG디펜스앤에어로스페이스','LIG넥스원');
        insert into documents values('20260106800434','01234567','LIG디펜스앤에어로스페이스',
                                     '단일판매공급계약체결','20260106',0);
        insert into contract_events values('20260106800434','주식회사 대한항공',108500000000);
    """)
    con.commit()
    con.close()
    return path


def test_cli_news_search_by_rcept_no_prints_json_lines(tmp_path, monkeypatch, capsys):
    db = _tiny_dart_db(tmp_path / "dart.sqlite")
    replay = NaverHubNewsClient("id", "secret", transport=naver_replay({
        "LIG넥스원 대한항공": "naver_lig_alias.json"}))
    monkeypatch.setattr(NaverHubNewsClient, "from_env", classmethod(lambda cls: replay))

    rc = main(["news-search", "--rcept-no", "20260106800434", "--db", str(db)])

    assert rc == 0
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert rows == [{
        "rcept_no": "20260106800434",
        "source": "naver",
        "published_at": "2026-01-06T17:05:00+09:00",
        "title": "LIG넥스원, UH·HH-60 성능개량 사업 생존장비 분야 수주",
        "url": "https://news.example.com/b/2001",
    }]

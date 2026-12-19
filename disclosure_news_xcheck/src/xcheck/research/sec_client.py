"""SEC 공식 무료 서비스: 기업 목록, 제출 목록(submissions), XBRL 수치(companyfacts), 전문 검색, 공시 원문(Archives).

SEC 는 자동 접속에 이용자를 밝히는 User-Agent(이름과 연락할 이메일)와 초당 10회 이하를 요구한다
(공식 문서: Accessing EDGAR Data). 연락처는 사람이 정해 XCHECK_SEC_CONTACT 에 넣는다. 없으면 만들 수 없다.
기준일은 여기서 거르지 않는다(sec_tools, sec_facts 가 거른다).
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Callable

import httpx

CONTACT_ENV = "XCHECK_SEC_CONTACT"
NO_CONTACT = (f"SEC 연락처({CONTACT_ENV})가 없어 멈춥니다. SEC 는 요청마다 이용자의 이름과 이메일을 요구합니다. "
              "쓸 연락처를 직접 정해 '이름 이메일' 꼴로 넣으세요(이메일을 임의로 채우지 않습니다)")
INTERVAL = 0.15  # 요청 사이의 초. 상한은 초당 10회
MAX_BYTES = 60_000_000
MAX_SECONDS = 90.0
RETRY = (429, 500, 502, 503, 504)

DATA, WWW, SEARCH = "https://data.sec.gov", "https://www.sec.gov", "https://efts.sec.gov"


class SecError(Exception):
    """SEC 조회 실패 사유. 연락처는 들어 있지 않다. status 는 마지막 HTTP 상태(응답을 못 받았으면 None)."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Filing:
    cik: int
    company: str
    accession: str  # 0000320193-24-000123
    form: str
    filed: str       # YYYY-MM-DD
    report_date: str = ""
    document: str = ""  # 대표 문서의 파일 이름
    description: str = ""
    items: str = ""     # 8-K 의 항목 번호

    @property
    def folder(self) -> str:
        return f"{WWW}/Archives/edgar/data/{self.cik}/{self.accession.replace('-', '')}"

    def url(self, document: str = "") -> str:
        name = document or self.document
        return f"{self.folder}/{name}" if name else f"{self.folder}/{self.accession}-index.htm"


def check_contact(contact: str | None) -> str:
    contact = (contact or "").strip()
    if not contact:
        raise ValueError(NO_CONTACT)
    if not (contact.isascii() and contact.isprintable() and re.search(r"\S\s+\S*[^\s@]@[^\s@]+\.[A-Za-z]{2,}", contact)):
        raise ValueError(f"{CONTACT_ENV} 는 영문으로 '이름 이메일' 꼴이어야 합니다")
    return contact


class SecClient:
    def __init__(self, contact: str | None, *, transport: httpx.BaseTransport | None = None, interval: float = INTERVAL,
                 sleep: Callable[[float], None] = time.sleep):
        self._http = httpx.Client(transport=transport, timeout=30.0, trust_env=False, follow_redirects=False,
                                  headers={"User-Agent": check_contact(contact), "Accept-Encoding": "gzip, deflate"})
        self._interval, self._sleep = interval, sleep
        self._lock, self._next = threading.Lock(), 0.0
        self._cache_lock, self._cache = threading.Lock(), {}

    def _wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + self._interval
        if start > now:
            self._sleep(start - now)

    def _get(self, url: str, params: dict | None = None) -> httpx.Response:
        for attempt in range(3):
            self._wait()
            try:
                with self._http.stream("GET", url, params=params) as r:
                    if r.status_code == 200:
                        return self._body(r)
                    status = r.status_code
            except httpx.HTTPError as e:
                raise SecError(f"SEC 조회 실패({type(e).__name__})") from None
            if status not in RETRY:
                break
            if attempt < 2:
                self._sleep(2.0 ** attempt)
        if status == 404:
            raise SecError("SEC 에 없는 자료입니다(HTTP 404)", 404)
        raise SecError(f"SEC 조회 실패(HTTP {status})" + (": 요청 제한이나 연락처 문제일 수 있습니다" if status in (403, 429) else ""), status)

    @staticmethod
    def _body(r: httpx.Response) -> httpx.Response:
        body, end = bytearray(), time.monotonic() + MAX_SECONDS
        for chunk in r.iter_bytes():
            body += chunk
            if len(body) > MAX_BYTES or time.monotonic() > end:
                raise SecError("SEC 자료가 너무 크거나 받는 데 너무 오래 걸립니다")
        kind = {"content-type": r.headers["content-type"]} if "content-type" in r.headers else {}
        return httpx.Response(200, content=bytes(body), headers=kind)

    def _json(self, url: str, params: dict | None = None, *, keep: bool = True):
        key = (url, tuple(sorted((params or {}).items())))
        with self._cache_lock:
            if key in self._cache:
                return self._cache[key]
        try:
            data = self._get(url, params).json()
        except ValueError:
            raise SecError("SEC 응답이 JSON 이 아닙니다") from None
        if keep:
            with self._cache_lock:
                self._cache[key] = data
        return data

    def companies(self) -> list[dict]:
        """지금 상장된 기업 [{cik, ticker, name}]. 상장폐지되거나 이름이 바뀐 기업의 옛 정보는 없다."""
        try:
            return [{"cik": int(x["cik_str"]), "ticker": str(x["ticker"]), "name": str(x["title"])}
                    for x in self._json(f"{WWW}/files/company_tickers.json").values()]
        except (AttributeError, KeyError, TypeError, ValueError):
            raise SecError("SEC 기업 목록의 형식이 예상과 다릅니다") from None

    def filings(self, cik: int, since: str = "") -> list[Filing]:
        """제출 목록(최신순). 최근 묶음에 없는 오래된 묶음은 since(YYYY-MM-DD) 와 겹칠 때만 더 받는다."""
        data = self._json(f"{DATA}/submissions/CIK{cik:010d}.json")
        try:
            name, blocks = str(data.get("name") or cik), [data["filings"]["recent"]]
            for f in data["filings"].get("files") or []:
                if f["filingTo"] >= since:
                    if not re.fullmatch(r"[\w.\-]+\.json", f["name"]):
                        raise ValueError
                    blocks.append(self._json(f"{DATA}/submissions/{f['name']}"))
            out = []
            for b in blocks:
                n = len(b["accessionNumber"])
                col = {k: b.get(k) or [""] * n for k in ("reportDate", "primaryDocument", "primaryDocDescription", "items")}
                out += [Filing(cik, name, b["accessionNumber"][i], b["form"][i], b["filingDate"][i], col["reportDate"][i],
                               col["primaryDocument"][i], col["primaryDocDescription"][i], col["items"][i]) for i in range(n)]
        except (AttributeError, KeyError, TypeError, ValueError, IndexError):
            raise SecError("SEC 제출 목록의 형식이 예상과 다릅니다") from None
        return sorted(out, key=lambda f: (f.filed, f.accession), reverse=True)

    def facts(self, cik: int) -> dict:
        """XBRL 수치 전체(companyfacts). 사용자 정의 항목과 부문별 값은 들어 있지 않다."""
        return self._json(f"{DATA}/api/xbrl/companyfacts/CIK{cik:010d}.json")

    def full_text(self, query: str, *, start: str, end: str, forms: str = "", cik: int | None = None) -> list[Filing]:
        """전문 검색(2001년부터). SEC 의 검색 화면이 쓰는 주소로, 응답 형식을 설명한 공식 문서는 없다."""
        params = {"q": query, "dateRange": "custom", "startdt": start, "enddt": end, **({"forms": forms} if forms else {}),
                  **({"ciks": f"{cik:010d}"} if cik is not None else {})}
        data = self._json(f"{SEARCH}/LATEST/search-index", params, keep=False)
        try:
            out = []
            for h in data["hits"]["hits"]:
                s, (accession, _, document) = h["_source"], h["_id"].partition(":")
                out.append(Filing(int(s["ciks"][0]), (s.get("display_names") or [str(s["ciks"][0])])[0], accession,
                                  s.get("form") or s.get("file_type") or "", s["file_date"], s.get("period_ending") or "",
                                  document, s.get("file_description") or s.get("file_type") or ""))
            return out
        except (AttributeError, KeyError, TypeError, ValueError, IndexError):
            raise SecError("SEC 전문 검색 응답의 형식이 예상과 다릅니다") from None

    def documents(self, filing: Filing) -> list[dict]:
        """공시에 든 파일 [{name, size}]."""
        try:
            return [{"name": x["name"], "size": x.get("size", "")}
                    for x in self._json(f"{filing.folder}/index.json")["directory"]["item"]]
        except (KeyError, TypeError):
            raise SecError("SEC 파일 목록의 형식이 예상과 다릅니다") from None

    def document(self, filing: Filing, name: str) -> str:
        r = self._get(filing.url(name))
        try:
            return r.content.decode("utf-8")
        except UnicodeDecodeError:
            return r.content.decode("cp1252", errors="replace")

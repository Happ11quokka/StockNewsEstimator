"""OpenDART HTTP 클라이언트 (list.json, document.xml, fnlttSinglAcntAll.json, stockTotqySttus.json, company.json).

가이드: https://opendart.fss.or.kr/guide/ — DS001 공시검색(list.json), 공시서류원본파일(document.xml),
DS003 단일회사 전체 재무제표(fnlttSinglAcntAll.json).
일일 한도(약 20,000회)가 있어 호출을 시작하는 간격을 delay 초 이상으로 둔다. 여러 스레드가 함께 써도 지켜진다.
"""
from __future__ import annotations

import io
import re
import threading
import time
import zipfile

import httpx

from .redact import redact, redact_log

BASE_URL = "https://opendart.fss.or.kr/api/"
NO_DATA = "013"


class DartApiError(RuntimeError):
    def __init__(self, status: str, message: str):
        super().__init__(f"OpenDART {status}: {message}")
        self.status = status


redact_log("httpx")


def _without_address(e: httpx.HTTPError, endpoint: str) -> httpx.HTTPError:
    """같은 종류의 예외를 인증키가 든 주소 없이 새로 만든다. 응답은 상태 코드만 남긴다."""
    request = httpx.Request("GET", BASE_URL + endpoint)
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        return httpx.HTTPStatusError(f"OpenDART {endpoint} HTTP {code}", request=request,
                                     response=httpx.Response(code, request=request))
    why = redact(re.sub(r"https?://\S+", "(주소 생략)", str(e)))
    return type(e)(f"OpenDART {endpoint} 요청 실패: {why}", request=request)


class _Http:
    """GET 하나. HTTP 오류면 요청 주소를 뺀 예외를 던진다."""

    def __init__(self, client: httpx.Client):
        self._client = client

    def get(self, endpoint: str, params: dict) -> httpx.Response:
        try:
            r = self._client.get(endpoint, params=params)
            r.raise_for_status()
            return r
        except httpx.HTTPError as e:
            error = _without_address(e, endpoint)
        raise error  # except 밖에서 던져야 원래 예외가 __context__ 로 따라가지 않는다


class DartClient:
    def __init__(self, api_key: str, *, http: httpx.Client | None = None,
                 delay: float = 0.3, page_count: int = 100):
        self._key = api_key
        self._http = _Http(http or httpx.Client(base_url=BASE_URL, timeout=30))
        self._delay = delay
        self._page_count = page_count
        self._lock = threading.Lock()  # 호출 순번(_next_at)과 호출 수(calls)
        self._next_at = 0.0
        self.calls = 0

    def get(self, endpoint: str, **params) -> httpx.Response:
        """엔드포인트 하나를 호출 간격을 지켜 부른 응답(HTTP 오류는 httpx 예외). 상태 코드 해석은 부르는 쪽이 한다."""
        with self._lock:  # 차례만 정하고 풀어, 기다리거나 응답을 받는 동안 다른 호출을 막지 않는다
            now = time.monotonic()
            start = max(now, self._next_at)
            self._next_at = start + self._delay
            self.calls += 1
        if start > now:
            time.sleep(start - now)
        r = self._http.get(endpoint, params={"crtfc_key": self._key, **params})
        r.raise_for_status()
        return r

    def list_filings(self, corp_code: str, bgn_de: str, end_de: str,
                     pblntf_ty: str | None = "I") -> list[dict]:
        """기업 하나의 공시 목록(모든 쪽). pblntf_ty I = 거래소공시, None = 모든 종류."""
        out: list[dict] = []
        page = 1
        kind = {"pblntf_ty": pblntf_ty} if pblntf_ty else {}
        while True:
            d = self.get("list.json", corp_code=corp_code, bgn_de=bgn_de, end_de=end_de,
                          **kind, page_no=page,
                          page_count=self._page_count).json()
            status = d.get("status")
            if status == NO_DATA:
                return out
            if status != "000":
                raise DartApiError(status, d.get("message", ""))
            out.extend(d.get("list", []))
            if page >= int(d.get("total_page", 1)):
                return out
            page += 1

    def financial_statements(self, corp_code: str, year: int, reprt_code: str, fs_div: str) -> list[dict]:
        """한 보고서의 전체 재무제표 계정(2015 사업연도부터). 없으면 []. fs_div CFS = 연결, OFS = 별도.

        같은 보고서가 정정되면 마지막 정정본의 값만 온다. 어느 보고서의 값인지는 행마다 있는 rcept_no 로 안다."""
        d = self.get("fnlttSinglAcntAll.json", corp_code=corp_code, bsns_year=str(year), reprt_code=reprt_code,
                      fs_div=fs_div).json()
        if d.get("status") == NO_DATA:
            return []
        if d.get("status") != "000":
            raise DartApiError(d.get("status", "?"), d.get("message", ""))
        return d.get("list", [])

    def _rows(self, endpoint: str, **params) -> list[dict]:
        d = self.get(endpoint, **params).json()
        if d.get("status") == NO_DATA:
            return []
        if d.get("status") != "000":
            raise DartApiError(d.get("status", "?"), d.get("message", ""))
        return d.get("list", [])

    def share_counts(self, corp_code: str, year: int, reprt_code: str) -> list[dict]:
        """한 보고서의 주식의 총수 현황(se 보통주 / 우선주 / 합계). 1·3분기 보고서는 값이 모두 '-' 인 회사가 많다."""
        return self._rows("stockTotqySttus.json", corp_code=corp_code, bsns_year=str(year), reprt_code=reprt_code)

    def company_info(self, corp_code: str) -> dict:
        """기업 개황(induty_code 업종, acc_mt 결산월 …)."""
        d = self.get("company.json", corp_code=corp_code).json()
        if d.get("status") != "000":
            raise DartApiError(d.get("status", "?"), d.get("message", ""))
        return d

    def document(self, rcept_no: str) -> bytes:
        """공시 원문(zip 안의 첫 파일) 바이트. 거래소공시는 확장자만 .xml 인 KRX HTML."""
        content = self.get("document.xml", rcept_no=rcept_no).content
        if not content.startswith(b"PK"):
            text = content.decode("utf-8", errors="replace")
            st = re.search(r"<status>(\w+)</status>", text)
            msg = re.search(r"<message>(.*?)</message>", text, re.S)
            raise DartApiError(st.group(1) if st else "?", msg.group(1) if msg else text[:200])
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            names = sorted(z.namelist(), key=lambda n: (n != f"{rcept_no}.xml", n))
            return z.read(names[0])

    def corp_code_xml(self) -> bytes:
        """기업 고유번호 목록(corpCode.xml: zip 안의 CORPCODE.xml) 바이트. 전 법인(비상장 포함)이 들어 있다."""
        content = self.get("corpCode.xml").content
        if not content.startswith(b"PK"):
            text = content.decode("utf-8", errors="replace")
            st = re.search(r"<status>(\w+)</status>", text)
            msg = re.search(r"<message>(.*?)</message>", text, re.S)
            raise DartApiError(st.group(1) if st else "?", msg.group(1) if msg else text[:200])
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            return z.read(z.namelist()[0])

"""웹 검색(Tavily)과 웹 문서 받기. 문서 주소는 모델이 고르므로 주소, 연결할 곳, 크기, 시간을 모두 제한한다.

    fetcher = PageFetcher()
    page = fetcher.fetch(url, check=lambda url, host, hop: ...)

- http/https, 기본 포트, 이름으로 된 주소만 받는다.
- 이름을 풀어 나온 IP 가 하나라도 공개 주소가 아니면 받지 않고, 검사한 바로 그 IP 에 연결한다. 검사와 연결 사이에 이름이
  다른 IP 로 바뀌어도(DNS rebinding) 따라가지 않는다. 다른 주소로 넘어갈 때마다 처음부터 다시 검사한다.
- 환경변수의 프록시, 인증서, .netrc 설정을 쓰지 않는다. 쿠키도 넘기지 않는다.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import threading
import time
from dataclasses import dataclass
from typing import Callable

import httpx

MAX_BYTES = 5_000_000
MAX_SECONDS = 30.0
MAX_REDIRECTS = 5
READABLE = ("text/html", "application/xhtml+xml", "text/plain")
USER_AGENT = "Mozilla/5.0 (compatible; xcheck-research/0.1)"
_TUNNELS = tuple(ipaddress.ip_network(n) for n in ("2002::/16", "2001::/32", "64:ff9b::/96", "64:ff9b:1::/48"))


class FetchError(Exception):
    """문서를 받지 못한 이유. 모델에게 그대로 보여 줘도 된다."""


class AddressRefused(FetchError):
    """받으면 안 되는 주소(내부망, 다른 포트 등)."""


@dataclass(frozen=True)
class Page:
    url: str  # 마지막으로 넘어간 주소
    content_type: str
    text: str
    last_modified: str = ""


def is_public(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:  # fe80::1%en0 처럼 범위가 붙은 주소
        return False
    if a.version == 6 and (a.ipv4_mapped or a.is_site_local or any(a in n for n in _TUNNELS)):
        return False
    return a.is_global and not (a.is_multicast or a.is_reserved or a.is_unspecified or a.is_loopback or a.is_link_local)


def resolve_host(host: str, port: int) -> list[str]:
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(x[4][0] for x in sorted(found, key=lambda x: x[0] != socket.AF_INET)))


def parse_url(url: str) -> httpx.URL:
    """주소의 모양만 본다. 어긋나면 AddressRefused."""
    try:
        u = httpx.URL(url.strip()).copy_with(fragment=None)
        host = u.raw_host.decode("ascii").rstrip(".")
    except (httpx.InvalidURL, UnicodeError, TypeError, ValueError):
        raise AddressRefused("주소의 형식이 잘못됐습니다.") from None
    if u.scheme not in ("http", "https"):
        raise AddressRefused("http 와 https 주소만 읽습니다.")
    if u.userinfo:
        raise AddressRefused("아이디나 비밀번호가 든 주소는 읽지 않습니다.")
    if u.port is not None:  # httpx 는 기본 포트면 None 으로 바꾼다
        raise AddressRefused("기본 포트가 아닌 주소는 읽지 않습니다.")
    if not re.fullmatch(r"[a-z]{2,}|xn--[a-z0-9-]+", host.rpartition(".")[2].lower()) or "." not in host:
        raise AddressRefused("IP 나 내부 이름으로 된 주소는 읽지 않습니다.")
    return u


class PageFetcher:
    def __init__(self, *, transport: httpx.BaseTransport | None = None,
                 resolve: Callable[[str, int], list[str]] = resolve_host,
                 max_bytes: int = MAX_BYTES, max_seconds: float = MAX_SECONDS):
        self._transport, self._resolve = transport, resolve
        self.max_bytes, self.max_seconds = max_bytes, max_seconds

    def fetch(self, url: str, check: Callable[[str, str, int], None]) -> Page:
        """문서 하나. check(주소, 호스트, 몇 번째 이동인지) 는 이름을 풀기 전에 부르고, 막으려면 예외를 던진다.

        따로 띄운 스레드에서 받는다: 이름 풀기와 한 글자씩 보내는 응답 머리글은 연결별 시간 제한으로 끊을 수 없다."""
        box: dict = {}

        def work():
            try:
                box["page"] = self._follow(url, check, time.monotonic() + self.max_seconds)
            except BaseException as e:  # 부른 스레드에서 다시 던진다
                box["error"] = e

        t = threading.Thread(target=work, daemon=True, name="page-fetch")
        t.start()
        t.join(self.max_seconds + 1)
        if "error" in box:
            raise box["error"]
        if "page" not in box:
            raise FetchError(f"{self.max_seconds:g}초 안에 다 받지 못했습니다.")
        return box["page"]

    def _follow(self, url: str, check, deadline: float) -> Page:
        u = parse_url(url)
        for hop in range(MAX_REDIRECTS + 1):
            host = u.raw_host.decode("ascii").rstrip(".").lower()
            check(str(u), host, hop)
            answer = self._get(u, host, deadline)
            if isinstance(answer, Page):
                return answer
            try:
                u = parse_url(str(u.join(answer)))
            except httpx.InvalidURL:
                raise AddressRefused("넘어갈 주소의 형식이 잘못됐습니다.") from None
        raise FetchError(f"다른 주소로 {MAX_REDIRECTS}번 넘게 넘어갑니다.")

    def _address(self, host: str, port: int) -> str:
        try:
            found = self._resolve(host, port)
        except (OSError, UnicodeError):
            found = []
        if not found:
            raise FetchError("주소의 서버를 찾지 못했습니다.")
        if not all(is_public(ip) for ip in found):
            raise AddressRefused("내부망 주소는 읽지 않습니다.")
        return found[0]

    def _get(self, u: httpx.URL, host: str, deadline: float) -> Page | str:
        """문서, 또는 넘어갈 주소."""
        ip = self._address(host, 443 if u.scheme == "https" else 80)
        left = deadline - time.monotonic()
        if left <= 0:
            raise FetchError(f"{self.max_seconds:g}초 안에 다 받지 못했습니다.")
        # 연결을 다시 쓰지 않게 매번 새로 만든다: 같은 IP 의 다른 사이트가 앞 사이트의 인증서로 통과하지 않는다
        client = httpx.Client(transport=self._transport or httpx.HTTPTransport(trust_env=False), trust_env=False,
                              follow_redirects=False, timeout=min(10.0, left))
        try:
            req = client.build_request("GET", u.copy_with(host=ip), extensions={"sni_hostname": host}, headers={
                "Host": host, "User-Agent": USER_AGENT, "Accept": ", ".join(READABLE), "Accept-Encoding": "gzip"})
            r = client.send(req, stream=True)
            try:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    return r.headers["location"]
                return self._read(r, str(u), deadline)
            finally:
                r.close()
        except httpx.HTTPError as e:
            raise FetchError(f"문서를 받지 못했습니다({type(e).__name__}).") from None
        finally:
            client.close()

    def _read(self, r: httpx.Response, url: str, deadline: float) -> Page:
        if r.status_code != 200:
            raise FetchError(f"문서를 받지 못했습니다(HTTP {r.status_code}).")
        kind = r.headers.get("content-type", "").partition(";")[0].strip().lower()
        if kind not in READABLE:
            raise FetchError(f"HTML 과 일반 글만 읽을 수 있습니다(이 문서: {kind[:60] or '형식 표시 없음'}).")
        if r.headers.get("content-encoding", "identity").strip().lower() not in ("identity", "gzip"):
            raise FetchError("읽을 수 없는 압축 형식입니다.")
        too_big = FetchError(f"문서가 너무 큽니다(최대 {self.max_bytes / 1e6:g}MB).")
        size = r.headers.get("content-length", "")
        if size.isdigit() and int(size) > self.max_bytes:
            raise too_big
        body = bytearray()
        for chunk in r.iter_bytes():  # 압축을 푼 크기로 센다
            body += chunk
            if len(body) > self.max_bytes:
                raise too_big
            if time.monotonic() > deadline:
                raise FetchError(f"{self.max_seconds:g}초 안에 다 받지 못했습니다.")
        return Page(url, kind, _decode(bytes(body), r.charset_encoding), r.headers.get("last-modified", ""))


def _decode(body: bytes, charset: str | None) -> str:
    if not charset and (m := re.search(rb"<meta[^>]{0,200}?charset=[\"']?([\w-]+)", body[:4096], re.I)):
        charset = m.group(1).decode("ascii")
    try:
        return body.decode(charset or "utf-8", errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


class TavilyError(Exception):
    """검색 실패 사유. 키는 들어 있지 않다."""


class TavilyClient:
    """POST https://api.tavily.com/search (공식 문서: docs.tavily.com 의 Search). basic 검색은 1 크레딧."""

    URL = "https://api.tavily.com/search"
    REASONS = {400: "잘못된 요청", 401: "키가 없거나 틀림", 422: "잘못된 요청", 429: "요청이 너무 잦음",
               432: "키 또는 요금제의 한도 초과", 433: "종량제 한도 초과", 500: "서버 오류"}

    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None, timeout: float = 30.0,
                 sleep: Callable[[float], None] = time.sleep):
        if not (api_key or "").strip():
            raise ValueError("TAVILY_API_KEY 가 없어 웹 검색을 할 수 없습니다")
        self._http = httpx.Client(transport=transport, timeout=timeout, trust_env=False,
                                  headers={"Authorization": f"Bearer {api_key.strip()}"})
        self._sleep, self._lock = sleep, threading.Lock()
        self.credits = 0  # 응답의 usage.credits 합계. 여러 실행이 함께 쓰면 모두 더해진다

    def search(self, query: str, *, end_date: str, start_date: str = "", topic: str = "general",
               max_results: int = 10) -> list[dict]:
        body = {"query": query, "search_depth": "basic", "topic": topic, "max_results": max_results, "end_date": end_date,
                "include_published_date": True, "include_usage": True, **({"start_date": start_date} if start_date else {})}
        for attempt in (0, 1):
            try:
                r = self._http.post(self.URL, json=body)
            except httpx.HTTPError as e:
                raise TavilyError(f"웹 검색 실패({type(e).__name__})") from None
            if r.status_code != 429 or attempt:
                break
            wait = r.headers.get("retry-after", "")
            self._sleep(min(30.0, float(wait)) if re.fullmatch(r"\d+(\.\d+)?", wait) else 2.0)
        if r.status_code != 200:
            raise TavilyError(f"웹 검색 실패(HTTP {r.status_code}: {self.REASONS.get(r.status_code, '알 수 없는 오류')})")
        try:
            data = r.json()
            rows = [x for x in data["results"] if isinstance(x.get("url"), str)]
            credits = (data.get("usage") or {}).get("credits") or 0
        except (ValueError, KeyError, TypeError, AttributeError):
            raise TavilyError("웹 검색 응답의 형식이 예상과 다릅니다") from None
        with self._lock:
            self.credits += credits
        return rows

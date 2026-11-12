"""검수용 로컬 서버(표준 라이브러리만): GET / → 검수 페이지, POST /save → review.json 저장.

127.0.0.1 에만 묶는다. 페이지를 열 때마다 저장된 결정을 다시 심어 주므로 새로 고침·재실행해도 이어서 한다.
"""
from __future__ import annotations

import json
import os
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .page import render_page, sample_id

MAX_BODY = 5_000_000


def read_review(path: Path) -> dict | None:
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def write_review(path: Path, review: dict) -> None:
    """임시 파일에 쓰고 바꿔 끼운다(쓰는 도중 끊겨도 이전 결과가 남는다)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".review-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(review, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def make_server(sample: dict, review_path: Path, *, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    sid = sample_id(sample)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.split("?")[0] not in ("/", "/index.html"):
                self._send(404, b"not found", "text/plain")
                return
            html = render_page(sample, read_review(review_path))
            self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/save":
                self._send(404, b"not found", "text/plain")
                return
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                self._send(413, b"too large", "text/plain")
                return
            try:
                review = json.loads(self.rfile.read(n).decode("utf-8"))
                if not isinstance(review, dict) or not isinstance(review.get("decisions"), dict):
                    raise ValueError
            except ValueError:
                self._send(400, b"bad review json", "text/plain")
                return
            if review.get("sample_id") != sid:
                self._send(409, b"review belongs to another sample", "text/plain")
                return
            write_review(review_path, review)
            self._send(200, b'{"ok": true}', "application/json")

        def log_message(self, *args) -> None:  # 결정마다 터미널을 채우지 않는다
            pass

    return ThreadingHTTPServer((host, port), Handler)

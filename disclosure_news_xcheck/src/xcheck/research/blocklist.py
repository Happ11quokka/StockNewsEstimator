"""연구에서 막는 자료: 벤치마크 문항·정답이 있는 저장소와 그 사본, 이 프로젝트의 공개 저장소. 막을 때마다 기록을 남긴다.

막는 방법은 셋이다.
- 주소 어디에든 막을 이름이 있으면 막는다. 중계 주소(CDN, 웹 보관소, 번역, 읽기 대행)는 원래 주소를 그대로 품고 있다.
- 코드·데이터셋 호스트는 중계 주소 안에 들어 있어도 통째로 막는다. 이름을 바꾼 사본(fork)이나 번호로 된 주소는 이름으로 걸러지지 않는다.
- 제목과 본문에 막을 이름이 있으면 막는다. 출처를 적고 문항을 옮긴 페이지가 여기서 걸린다.
출처를 지우고 옮긴 페이지는 못 거른다. 연구 실행기는 문항 글을 texts 로 넘겨 같은 글이 든 페이지까지 막을 수 있다.
"""
from __future__ import annotations

import json
import re
import threading
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import unquote

from xcheck.timeutil import now_kst

_NAMES = re.compile(
    r"(?<![a-z0-9])vals[\s._\-]?ai(?![a-z0-9])|(?<![a-z0-9])agent[_\-]scaling(?![a-z0-9])|ybkim95"
    r"|finance[\s_\-]?agent[\s_\-]?bench|towards a science of scaling agent systems|2512\.08296"
    r"|happ11quokka|stocknewsestimator|disclosure[_\-]news[_\-]xcheck")
CODE_HOSTS = ("github.com", "githubusercontent.com", "github.io", "githubassets.com", "github.dev", "githack.com", "jsdelivr.net",
              "statically.io", "gitcdn.link", "gitcdn.xyz", "gitlab.com", "gitlab.io", "bitbucket.org", "gitee.com",
              "codeberg.org", "sourcegraph.com", "deepwiki.com", "gitingest.com", "uithub.com", "unpkg.com", "pypi.org",
              "huggingface.co", "hf.co", "hf.space", "hf-mirror.com", "kaggle.com", "kaggleusercontent.com", "modelscope.cn",
              "zenodo.org", "paperswithcode.com", "colab.research.google.com", "nbviewer.org", "replit.com",
              "softwareheritage.org", "pastebin.com")
# 원래 주소를 알 수 없는 짧은 주소로 보관본을 보여 주는 곳
ARCHIVE_HOSTS = ("archive.ph", "archive.is", "archive.today", "archive.li", "archive.vn", "archive.fo", "archive.md",
                 "ghostarchive.org", "perma.cc")


_INNER_HOST = re.compile(r"(?<=://)[^/?#&\s]+|(?<=:/)[^/?#&\s]+|(?<![a-z0-9.\-])(?:[a-z0-9\-]+\.)+[a-z]{2,}(?=/)")
_TRANSLATED = ".translate.goog"  # 번역 주소: github-com.translate.goog = github.com, 원래 있던 '-' 는 '--'


def _under(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def _fold(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).lower()


class Blocklist:
    """막는 이유를 돌려준다. 막지 않으면 None."""

    def __init__(self, texts: tuple[str, ...] = ()):
        self._texts = tuple(t for t in (_fold(x).strip() for x in texts) if t)

    @staticmethod
    def _host(host: str) -> str | None:
        host = host.lower().rstrip(".")
        if host.endswith(_TRANSLATED):
            host = re.sub(r"--|-", lambda m: "-" if m[0] == "--" else ".", host.removesuffix(_TRANSLATED))
        if _under(host, CODE_HOSTS):
            return "코드·데이터셋 호스트"
        return "원래 주소를 숨기는 보관소" if _under(host, ARCHIVE_HOSTS) else None

    def url(self, url: str, host: str) -> str | None:
        if reason := self._host(host):
            return reason
        for _ in range(4):  # 여러 번 겹쳐 인코딩한 주소
            if _NAMES.search(_fold(url)):
                return "주소에 막은 이름"
            for inner in _INNER_HOST.findall(_fold(url)):  # 중계 주소 안에 든 원래 주소
                if reason := self._host(inner.rpartition("@")[2].partition(":")[0]):
                    return reason
            plain = unquote(url)
            if plain == url:
                break
            url = plain
        return None

    def text(self, text: str) -> str | None:
        folded = _fold(text)
        if _NAMES.search(folded):
            return "본문에 막은 이름"
        return "본문에 막은 글" if any(t in folded for t in self._texts) else None


class BlockLog:
    """차단 기록. rows 에 쌓고, path 를 주면 JSONL 로도 남긴다. 여러 에이전트가 함께 써도 된다."""

    def __init__(self, path: Path | None = None, clock: Callable[[], datetime] = now_kst):
        self.path, self._clock = path, clock
        self.rows: list[dict] = []
        self._lock = threading.Lock()

    def add(self, *, tool: str, where: str, url: str, reason: str, **extra) -> None:
        """where 는 검색 결과 / 요청 주소 / 이동한 주소 / 본문."""
        row = {"at": self._clock().isoformat(timespec="seconds"), "tool": tool, "where": where, "url": url[:2000],
               "reason": reason, **extra}
        with self._lock:
            self.rows.append(row)
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")

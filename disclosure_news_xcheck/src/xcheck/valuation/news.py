"""뉴스 글에서 상장사 찾기. LLM 없음: 상장사 목록의 이름이 글에 적힌 것만 후보로 삼는다."""
from __future__ import annotations

import re

from xcheck.dart_api.corp_codes import CorpEntry

MAX_TEXT = 20_000
MIN_TEXT = 40     # 이보다 짧으면 뉴스 본문이 아니라 기업명이나 제목으로 본다
MAX_FOUND = 8
_URL = re.compile(r"https?://\S+")
# 이름 뒤에 붙어도 되는 말. 그 밖의 글자가 이어지면 다른 낱말로 본다('대상' ← '대상자', '신세계' ← '신세계건설')
_AFTER = r"(?![A-Za-z0-9])(?=$|[^가-힣]|(?:이며|이고|은|는|이|가|을|를|의|에|와|과|도|로|으로|만|측|에서|에게|에도|까지|부터|보다|처럼|이나|나|이라|라|주가|그룹){1,2}(?:[^가-힣]|$))"


def only_link(text: str) -> bool:
    """링크만 보냈는지(본문을 읽어 오지 않으므로 붙여 달라고 해야 한다)."""
    return bool(_URL.search(text)) and len(_URL.sub("", text).strip()) < MIN_TEXT


def looks_like_news(text: str) -> bool:
    return len(_URL.sub("", text).strip()) >= MIN_TEXT


def companies_in(text: str, entries: list[CorpEntry], aliases: dict[str, tuple[str, ...]] | None = None) -> list[tuple[CorpEntry, bool]]:
    """(기업, 이름이 분명한지) 목록. 많이 나온 순, 같으면 먼저 나온 순.

    긴 이름부터 찾고 찾은 자리를 지워 '삼성전자우'나 '현대' 같은 짧은 이름이 겹쳐 잡히지 않게 한다. 두 글자 이름(대상, 전방 …)은
    보통 낱말일 수 있어 분명하지 않다고 본다."""
    names: list[tuple[str, CorpEntry]] = []
    for e in entries:
        for n in dict.fromkeys([e.corp_name, *(aliases or {}).get(e.stock_code, ())]):
            if len(n := n.strip()) >= 2 and n in text:
                names.append((n, e))
    found: dict[str, list] = {}
    left = text
    for name, e in sorted(names, key=lambda x: -len(x[0])):
        hits = list(re.finditer(r"(?<![가-힣A-Za-z0-9])" + re.escape(name) + _AFTER, left))
        if not hits:
            continue
        row = found.setdefault(e.stock_code, [e, 0, hits[0].start(), False])
        row[1] += len(hits)
        row[2] = min(row[2], hits[0].start())
        row[3] = row[3] or len(name) >= 3
        for m in hits:
            left = left[:m.start()] + "\0" * len(name) + left[m.end():]
    rows = sorted(found.values(), key=lambda r: (-r[1], r[2]))
    return [(r[0], r[3]) for r in rows[:MAX_FOUND]]

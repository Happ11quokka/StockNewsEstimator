"""한국·미국 자료 도구들이 함께 쓰는 작은 함수."""
from __future__ import annotations

import json
from datetime import date, timedelta

from .types import ToolError

DEFAULT_DAYS = 365


def dump(x) -> str:
    return json.dumps(x, ensure_ascii=False)


def day(text: str, default: date | None) -> date | None:
    if not text:
        return default
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ToolError(f"날짜는 YYYY-MM-DD 로 씁니다: {text}") from None


def period(date_from: str, date_to: str, as_of: date, first: date | None = None) -> tuple[date, date]:
    """조회할 [시작일, 끝일]. 끝일은 기준일을 넘지 않는다. 시작일을 비우면 first, 그것도 없으면 끝일의 1년 전."""
    until = min(day(date_to, as_of), as_of)
    since = day(date_from, first or until - timedelta(days=DEFAULT_DAYS))
    if since > until:
        raise ToolError(f"시작일이 끝일보다 늦습니다(기준일 {as_of.isoformat()} 뒤는 조회할 수 없음)")
    return since, until


def pick_part(parts: list[str], part: int, keyword: str) -> tuple[int, dict]:
    """읽을 부분의 번호와 덧붙일 정보. keyword 는 대소문자와 빈칸 수를 가리지 않는다."""
    if not 1 <= part <= len(parts):
        raise ToolError(f"part 는 1~{len(parts)} 입니다.")
    if not keyword.strip():
        return part, {}
    want = " ".join(keyword.lower().split())
    hits = [i for i, x in enumerate(parts, 1) if want in " ".join(x.lower().split())]
    after = [h for h in hits if h >= part]
    if not after:
        raise ToolError(f"'{keyword[:80]}' 가 {part}번째 부분부터 없습니다. 나온 부분: {hits[:20] or '없음'}")
    return after[0], {"keyword_parts": hits[:20]}

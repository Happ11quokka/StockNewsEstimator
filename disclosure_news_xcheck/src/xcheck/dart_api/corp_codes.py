"""OpenDART 기업 고유번호 목록(corpCode.xml)에서 상장사만 골라 보관한다. 기업 찾기(xcheck.company_search)가 읽는다.

    entries = parse_corp_codes(client.corp_code_xml())   # 종목코드가 있는 법인 = 상장사
    save_corp_list(path, entries, fetched_at=...)
    entries, fetched_at = load_corp_list(path) or ([], None)   # 없거나 읽을 수 없으면 None → 다시 받는다
    entries = load_or_fetch(path, client)                # 저장된 것, 없으면 받아서
    update_corp_list(client, path)                       # 받아서 저장까지(자동 갱신이 하루 한 번 부르게 될 것)
"""
from __future__ import annotations

import json
import threading
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from xcheck.fsutil import atomic_write_text
from xcheck.timeutil import KST

_SAVE_LOCK = threading.Lock()  # 같은 프로세스의 두 저장(자동 갱신·기업 분석)이 차례로 쓰게


@dataclass(frozen=True)
class CorpEntry:
    corp_code: str
    corp_name: str
    stock_code: str
    eng_name: str | None = None

    def to_json(self) -> dict:
        return asdict(self)


def parse_corp_codes(xml: bytes) -> list[CorpEntry]:
    """CORPCODE.xml → 상장사(종목코드가 비어 있지 않은 법인)만. 파일 순서 유지."""
    out = []
    for el in ET.fromstring(xml).iter("list"):
        stock = (el.findtext("stock_code") or "").strip()
        if not stock:
            continue
        eng = (el.findtext("corp_eng_name") or "").strip() or None
        out.append(CorpEntry((el.findtext("corp_code") or "").strip(), (el.findtext("corp_name") or "").strip(),
                             stock.zfill(6), eng))
    return out


def save_corp_list(path: Path, entries: list[CorpEntry], *, fetched_at: str) -> None:
    text = json.dumps({"fetched_at": fetched_at, "companies": [e.to_json() for e in entries]}, ensure_ascii=False)
    with _SAVE_LOCK:
        atomic_write_text(path, text)


def load_corp_list(path: Path) -> tuple[list[CorpEntry], str | None] | None:
    """(상장사, 받은 시각). 파일이 없거나 깨졌으면(읽을 수 없는 JSON, 모양이 다름) None — 부르는 쪽이 다시 받는다."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return [CorpEntry(**e) for e in d["companies"]], d.get("fetched_at")
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return None


class CorpListError(RuntimeError):
    """상장사 목록을 읽지도 받지도 못했다. 문구에 요청 주소가 섞일 수 있어 공개하지 않는다."""


def load_or_fetch(path: Path, client=None) -> list[CorpEntry]:
    """저장된 상장사 목록. 없거나 깨졌으면 client 로 받아 저장한다(client 가 없으면 CorpListError)."""
    if (listing := load_corp_list(path)) is None:
        if client is None:
            raise CorpListError("상장사 목록이 없고(또는 읽을 수 없고) DART 클라이언트도 없습니다")
        try:
            update_corp_list(client, path)
        except Exception as e:
            raise CorpListError(f"상장사 목록 받기 실패: {type(e).__name__}: {e}") from e
        if (listing := load_corp_list(path)) is None:
            raise CorpListError("받은 상장사 목록을 읽을 수 없습니다")
    return listing[0]


def update_corp_list(client, path: Path, *, now: datetime | None = None) -> dict:
    """OpenDART 에서 목록을 받아 상장사만 저장한다. 돌려주는 값: 상장사 수, 받은 시각."""
    entries = parse_corp_codes(client.corp_code_xml())
    fetched_at = (now or datetime.now(KST)).isoformat(timespec="seconds")
    save_corp_list(path, entries, fetched_at=fetched_at)
    return {"listed": len(entries), "fetched_at": fetched_at}

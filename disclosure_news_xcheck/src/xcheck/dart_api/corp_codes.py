"""OpenDART 기업 고유번호 목록(corpCode.xml)에서 상장사만 골라 보관한다. 기업 찾기(xcheck.web.company_search)가 읽는다.

    entries = parse_corp_codes(client.corp_code_xml())   # 종목코드가 있는 법인 = 상장사
    save_corp_list(path, entries, fetched_at=...)
    entries, fetched_at = load_corp_list(path)
    update_corp_list(client, path)                       # 받아서 저장까지(자동 갱신이 하루 한 번 부르게 될 것)
"""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))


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
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"fetched_at": fetched_at, "companies": [e.to_json() for e in entries]},
                              ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def load_corp_list(path: Path) -> tuple[list[CorpEntry], str | None]:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return [CorpEntry(**e) for e in d["companies"]], d.get("fetched_at")


def update_corp_list(client, path: Path, *, now: datetime | None = None) -> dict:
    """OpenDART 에서 목록을 받아 상장사만 저장한다. 돌려주는 값: 상장사 수, 받은 시각."""
    entries = parse_corp_codes(client.corp_code_xml())
    fetched_at = (now or datetime.now(KST)).isoformat(timespec="seconds")
    save_corp_list(path, entries, fetched_at=fetched_at)
    return {"listed": len(entries), "fetched_at": fetched_at}

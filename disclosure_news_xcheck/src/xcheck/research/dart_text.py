"""공시 원문을 다루는 도구들이 함께 쓰는 것: 나눠 읽기(split_parts, PART_CHARS 는 미국 자료 도구도 쓴다), 그리고 OpenDART 의
공시 주소, 원문 → 글, 정기보고서 목록."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import date

from xcheck.dart_api.client import DartClient

from .numbers import TABLE_END, is_unit_line

PART_CHARS = 6000  # 원문을 나눠 읽는 크기
_CELL = re.compile(r"(<T[DHUE]\b[^>]*>)(.*?)(</T[DHUE]\s*>)", re.I | re.S)
_TAG = re.compile(r"</?[A-Za-z!?][^>]*>")


def filing_url(rcept_no: str) -> str:
    return f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"


def document_text(raw: bytes) -> str:
    """공시 원문(DART XML, KRX HTML) → 읽을 글. 표는 한 행을 한 줄로, 칸은 ' | ' 로 나눈다."""
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError:
        s = raw.decode("cp949", errors="replace")
    s = re.sub(r"<(style|script)\b.*?</\1\s*>|<!--.*?-->", " ", s, flags=re.I | re.S)
    s = re.sub(r"\s+", " ", s)
    s = _CELL.sub(lambda m: _TAG.sub(" ", m.group(2)) + " | ", s)
    s = re.sub(r"</(tr|p|div|title|h\d|li)\s*>|<br\b[^>]*>", "\n", s, flags=re.I)
    s = html.unescape(_TAG.sub("", s))
    lines = (re.sub(r"[ \t\xa0\u3000]+", " ", x).strip(" |") for x in s.splitlines())
    return "\n".join(x for x in lines if x)


def split_parts(text: str, size: int) -> list[str]:
    """글을 줄 사이에서 size 이하로 나눈다(긴 줄은 빈칸에서). 수치가 두 동강 나지 않게 하기 위해서다.
    표 중간에서 나뉘면 앞에 나온 '단위' 줄을 다음 부분의 첫 줄에 다시 적는다."""
    lines: list[str] = []
    for line in text.splitlines():
        while len(line) > size:
            cut = line.rfind(" ", 1, size) if " " in line[1:size] else size
            lines.append(line[:cut])
            line = line[cut:].strip()
        lines.append(line)
    parts, cur, used, unit = [], [], 0, None
    for line in lines:
        if cur and used + len(line) + 1 > size:
            parts.append("\n".join(cur))
            cur, used = ([unit] if unit and "|" in line and line != unit else []), 0
        cur.append(line)
        used += len(line) + 1
        if is_unit_line(line):
            unit = line if len(line) <= 200 else None
        elif line == TABLE_END:
            unit = None
    if cur:
        parts.append("\n".join(cur))
    return parts


@dataclass(frozen=True)
class PeriodicReport:
    """정기보고서 하나. kind 는 사업보고서 / 반기보고서 / 분기보고서, (year, month) 는 결산 기간이 끝나는 달."""
    name: str
    kind: str
    year: int
    month: int
    rcept_no: str
    rcept_dt: str  # YYYYMMDD. 접수번호 앞 8자리와 다를 수 있다(실제 예: 20250312001124 는 3월 13일 접수)

    @property
    def date(self) -> str:
        return f"{self.rcept_dt[:4]}-{self.rcept_dt[4:6]}-{self.rcept_dt[6:8]}"


def periodic_reports(dart: DartClient, corp_code: str, since: int, as_of: date) -> list[PeriodicReport]:
    """since 년부터 기준일까지 접수된 정기보고서(정정본 포함). 최신 결산 기간, 최신 접수 순."""
    until = as_of.strftime("%Y%m%d")
    out = []
    for x in dart.list_filings(corp_code, f"{since}0101", until, "A"):
        m = re.search(r"(사업보고서|반기보고서|분기보고서)\s*\((\d{4})\.(\d{2})\)", x["report_nm"])
        if m and x["rcept_dt"] <= until:
            out.append(PeriodicReport(x["report_nm"].strip(), m.group(1), int(m.group(2)), int(m.group(3)),
                                      x["rcept_no"], x["rcept_dt"]))
    return sorted(out, key=lambda r: (r.year, r.month, r.rcept_dt, r.rcept_no), reverse=True)

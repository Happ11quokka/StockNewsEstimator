"""계약기간 표기 해석과 날짜 계산 비교.

- 날짜: "2029년까지"(종료일), "2023년 7월부터"(시작일), "2023년 7월부터 2029년 12월까지"(둘 다).
  쓴 자릿수까지만 맞추면 같다고 본다: '2029년' 은 그해 아무 날, '2029년 12월' 은 그달 아무 날.
- 길이: "향후 7년간", "5년 6개월", "18개월". 공시 시작일~종료일을 개월 수로 바꿔 비교하고,
  년 단위로만 쓰면 ±6개월, 개월까지 쓰면 ±0.5개월 안이면 같다고 본다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Optional

DATE = re.compile(r"(\d{4})\s*년(?:\s*(\d{1,2})\s*월)?(?:\s*(\d{1,2})\s*일)?")
LENGTH = re.compile(r"(?<!\d)(?:(\d{1,2})\s*년)?\s*(?:(\d{1,3})\s*개월)?\s*(?:간|동안)?")
DAYS_PER_MONTH = 365.2425 / 12


@dataclass(frozen=True)
class WrittenDate:
    year: int
    month: Optional[int] = None
    day: Optional[int] = None

    def matches(self, d: date) -> bool:
        return (d.year == self.year and (self.month is None or d.month == self.month)
                and (self.day is None or d.day == self.day))

    def __str__(self) -> str:
        return "-".join(f"{p:02d}" if i else str(p)
                        for i, p in enumerate((self.year, self.month, self.day)) if p is not None)


@dataclass(frozen=True)
class WrittenPeriod:
    start: Optional[WrittenDate] = None
    end: Optional[WrittenDate] = None
    months: Optional[float] = None  # 길이(개월)
    tolerance: float = 0.5  # 길이 허용 오차(개월)

    def matches(self, start: Optional[date], end: Optional[date]) -> bool:
        if self.start and not (start and self.start.matches(start)):
            return False
        if self.end and not (end and self.end.matches(end)):
            return False
        if self.months is not None:
            got = length_months(start, end)
            if got is None or abs(got - self.months) > self.tolerance:
                return False
        return True

    def describe(self) -> str:
        parts = []
        if self.start:
            parts.append(f"시작 {self.start}")
        if self.end:
            parts.append(f"종료 {self.end}")
        if self.months is not None:
            parts.append(f"길이 {self.months:g}±{self.tolerance:g}개월")
        return ", ".join(parts)


def length_months(start: Optional[date], end: Optional[date]) -> Optional[float]:
    if not (start and end) or end < start:
        return None
    return round(((end - start).days + 1) / DAYS_PER_MONTH, 1)


def parse_period(text: str) -> Optional[WrittenPeriod]:
    dates = [(m, WrittenDate(int(m[1]), int(m[2]) if m[2] else None, int(m[3]) if m[3] else None))
             for m in DATE.finditer(text)]
    if len(dates) == 2:
        return WrittenPeriod(start=dates[0][1], end=dates[1][1])
    if len(dates) == 1:
        m, d = dates[0]
        return WrittenPeriod(start=d) if text[m.end():].lstrip().startswith("부터") else WrittenPeriod(end=d)
    for m in LENGTH.finditer(text):
        years, months = m[1], m[2]
        if years or months:
            total = int(years or 0) * 12 + int(months or 0)
            return WrittenPeriod(months=total, tolerance=0.5 if months else 6.0)
    return None

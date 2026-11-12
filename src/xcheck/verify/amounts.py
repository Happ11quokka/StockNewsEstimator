"""금액 표기 해석과 표기 정밀도 기반 동치.

"1조2000억원", "1조 2천억", "9,227억", "1.2조", "12,345백만원", "922,746,708,000원" → (원 단위 값, 정밀도).
정밀도 = 값을 나누어떨어지게 하는 가장 큰 10의 거듭제곱(= 표기된 마지막 유효 자릿값).
기사 값 v, 정밀도 p 이면 공시 값 x 가 |x - v| ≤ p/2 일 때 같다고 본다(반올림 범위).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

BIG = {"조": Decimal(10) ** 12, "억": Decimal(10) ** 8, "만": Decimal(10) ** 4}
SMALL = {"천": 1000, "백": 100, "십": 10}
FOREIGN = re.compile(r"달러|USD|\$|유로|EUR|엔화|위안|JPY|CNY", re.I)
NUM = r"\d+(?:\.\d+)?"


@dataclass(frozen=True)
class Amount:
    krw: Decimal
    precision: Decimal
    text: str

    @property
    def low(self) -> Decimal:
        return self.krw - self.precision / 2

    @property
    def high(self) -> Decimal:
        return self.krw + self.precision / 2

    def matches(self, disclosed: float | Decimal) -> bool:
        return self.low <= Decimal(str(disclosed)) <= self.high


def _small_group(s: str) -> Decimal | None:
    """'2천', '1천5백', '2000', '1.2', '3천2백50' 같은 만 미만 묶음."""
    if not s:
        return Decimal(1)
    if re.fullmatch(NUM, s):
        return Decimal(s)
    total, rest = Decimal(0), s
    for unit, mult in SMALL.items():
        m = re.match(rf"({NUM})?{unit}", rest)
        if m:
            total += Decimal(m.group(1) or 1) * mult
            rest = rest[m.end():]
    if rest:
        if not re.fullmatch(r"\d+", rest):
            return None
        total += Decimal(rest)
    return total


def parse_amount(text: str) -> Amount | None:
    """원화 금액 표기를 해석한다. 외화나 해석 불가면 None."""
    if FOREIGN.search(text):
        return None
    s = re.sub(r"[\s,]|약|규모|가량|정도|원$", "", text.strip())
    s = s.removesuffix("원")
    mult = Decimal(1)
    for suffix, m in (("백만", 10 ** 6), ("천만", 10 ** 7)):
        if s.endswith(suffix) and not re.search(r"[조억]", s):
            s, mult = s[: -len(suffix)], Decimal(m)
    total, rest = Decimal(0), s
    for unit, big in BIG.items():
        if unit in rest:
            head, rest = rest.split(unit, 1)
            g = _small_group(head)
            if g is None:
                return None
            total += g * big
    if rest:
        g = _small_group(rest)
        if g is None:
            return None
        total += g
    total *= mult
    if total <= 0:
        return None
    return Amount(krw=total, precision=_precision(total), text=text)


def _precision(v: Decimal) -> Decimal:
    p = Decimal(1)
    while v % (p * 10) == 0:
        p *= 10
    return p


def fmt_krw(v: float | Decimal) -> str:
    """사람이 읽는 억·조 표기: 1177031742400 → '1조1,770억'."""
    eok = int(round(Decimal(str(v)) / BIG["억"]))
    jo, rem = divmod(eok, 10_000)
    if jo and rem:
        return f"{jo}조{rem:,}억"
    if jo:
        return f"{jo}조"
    return f"{rem:,}억"

"""라벨 가이드 v2 §3 금액 표기 규칙의 별도 구현(변형 사례 정답용). 엔진(xcheck.verify)의 파서를 쓰지 않는다.

- 표기 범위: 기사 숫자의 마지막 유효 자리 u 기준 반올림 범위 ∪ 절사 범위 = [v - u/2, v + u).
  끝자리 0은 유효 자리가 아니므로 u = v 를 나누는 가장 큰 10의 거듭제곱(원 단위).
- "…대"는 [v, v + u), "이상·넘는·돌파·초과"는 하한만 [v, ∞).
- 외화(달러·유로·엔·위안) 금액은 원화 금액으로 보지 않는다.

render(값, 표기 방식)은 같은 값을 다른 단위·표기로 다시 쓴다(1조2000억 ↔ 1.2조 ↔ 12,000억 ↔ 1조2천억).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

EOK = Decimal(10) ** 8
JO = Decimal(10) ** 12
BAEKMAN = Decimal(10) ** 6

_NUM = r"\d{1,3}(?:,\d{3})+|\d+"
_AMOUNT = re.compile(
    r"(?<![\d.,])(?:"
    rf"(?P<bm>{_NUM})\s*백만\s*원"
    rf"|(?P<jo>\d+(?:\.\d+)?)\s*조(?:\s*(?:(?P<jc>\d)\s*천\s*(?P<jcr>{_NUM})?|(?P<je>{_NUM}))\s*억)?"
    rf"|(?:(?P<ec>\d)\s*천\s*(?P<ecr>{_NUM})?|(?P<e>{_NUM}))\s*억"
    r")(?:(?<=억)\s*(?P<man>\d,\d{3}|\d{1,4})\s*만)?(?P<won>\s*원)?(?P<q>\s*(?:대|이상|넘|돌파|초과))?"
)
_FOREIGN = re.compile(r"\s*(?:달러|유로|엔|위안|불|弗|파운드)")
_LOWER_ONLY = ("이상", "넘", "돌파", "초과")


@dataclass(frozen=True)
class Mention:
    """기사 속 원화 금액 표기 하나. start/end 는 원문 위치, text 는 숫자·단위(+원) 부분만(한정어 제외)."""
    start: int
    end: int
    text: str
    value: Decimal  # 원
    style: str
    comma: bool
    qualifier: str  # "" / "대" / "이상" 류

    @property
    def unit(self) -> Decimal:
        return last_digit_unit(self.value)

    @property
    def low(self) -> float:
        return float(self.value if self.qualifier else self.value - self.unit / 2)

    @property
    def high(self) -> float:
        if self.qualifier in _LOWER_ONLY:
            return float("inf")
        return float(self.value + self.unit)

    def contains(self, amount: float) -> bool:
        return self.low <= amount < self.high


def _d(s: str) -> Decimal:
    return Decimal(s.replace(",", ""))


def last_digit_unit(value: Decimal) -> Decimal:
    """값을 나누는 가장 큰 10의 거듭제곱 = 마지막 유효 자리(끝자리 0은 유효 자리가 아님)."""
    sign, digits, exp = value.normalize().as_tuple()
    return Decimal(10) ** exp


def find_amounts(text: str) -> list[Mention]:
    out = []
    for m in _AMOUNT.finditer(text or ""):
        unit_end = m.start("won") if m.group("won") else (m.start("q") if m.group("q") else m.end())
        if _FOREIGN.match(text, unit_end):
            continue
        g = m.groupdict()
        if g["bm"]:
            value, style, comma = _d(g["bm"]) * BAEKMAN, "baekman", "," in g["bm"]
        elif g["jo"]:
            jo = _d(g["jo"]) * JO
            if g["jc"]:
                value = jo + Decimal(g["jc"]) * 1000 * EOK + (_d(g["jcr"]) * EOK if g["jcr"] else 0)
                style, comma = "jo_cheon", False
            elif g["je"]:
                value, style, comma = jo + _d(g["je"]) * EOK, "jo_eok", "," in g["je"]
            else:
                value, style, comma = jo, ("jo_dec" if "." in g["jo"] else "jo"), False
        elif g["ec"]:
            value = Decimal(g["ec"]) * 1000 * EOK + (_d(g["ecr"]) * EOK if g["ecr"] else 0)
            style, comma = "cheon", False
        else:
            value, style, comma = _d(g["e"]) * EOK, "eok", "," in g["e"]
        if g["man"]:  # 억 아래 만 단위 꼬리("991억3200만원")까지 한 표기
            value, style = value + _d(g["man"]) * 10**4, "eok_man"
        if value <= 0 or re.match(r"\d", text[m.end():m.end() + 1]):
            continue
        q = (g["q"] or "").strip()
        q = "이상" if q in _LOWER_ONLY else q
        end = m.end("won") if g["won"] else m.end() - len(g["q"] or "")
        out.append(Mention(m.start(), end, text[m.start():end], value, style, comma, q))
    return out


def guide_range(written: str) -> Optional[tuple[float, float]]:
    """금액 표기 하나의 가이드 범위 [하한, 상한). 원화 금액이 아니면 None."""
    ms = find_amounts(written)
    if not ms:
        return None
    m = ms[0]
    return (m.low, m.high)


def render(value: Decimal, style: str, *, comma: bool = False, won: bool = True) -> Optional[str]:
    """값을 주어진 표기 방식으로 쓴다. 그 방식으로 정확히 쓸 수 없으면 None."""
    value = Decimal(value)
    eok = value / EOK
    s: Optional[str] = None

    def num(n: int) -> str:
        return f"{n:,}" if comma else str(n)

    if style == "baekman":
        bm = value / BAEKMAN
        if bm == bm.to_integral_value() and bm > 0:
            return f"{num(int(bm))}백만원"
        return None
    if style == "eok_man":
        man = value / 10**4
        if man != man.to_integral_value() or value < EOK:
            return None
        e, rest = divmod(int(man), 10**4)
        return f"{num(e)}억" + (f"{rest}만" if rest else "") + ("원" if won else "")
    if eok != eok.to_integral_value() or eok <= 0:
        return None
    eok_i = int(eok)
    jo, rest = divmod(eok_i, 10000)
    if style == "eok":
        s = f"{num(eok_i)}억"
    elif style == "cheon" and 1000 <= eok_i < 10000:
        a, b = divmod(eok_i, 1000)
        s = f"{a}천{b}억" if b else f"{a}천억"
    elif style == "jo_eok" and jo >= 1:
        s = f"{jo}조{num(rest)}억" if rest else f"{jo}조"
    elif style == "jo_cheon" and jo >= 1 and rest % 1000 == 0:
        s = f"{jo}조{rest // 1000}천억" if rest else f"{jo}조"
    elif style == "jo_dec" and jo >= 1:
        x = (value / JO).normalize()
        if -x.as_tuple().exponent <= 2:
            s = f"{x:f}조"
    elif style == "jo" and jo >= 1 and rest == 0:
        s = f"{jo}조"
    if s is None:
        return None
    return s + ("원" if won else "")

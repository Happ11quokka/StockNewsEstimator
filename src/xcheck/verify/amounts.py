"""금액 표기 해석과 표기 정밀도 기반 동치(라벨 가이드 v2 §3).

"1조2000억원", "1조 2천억", "9,227억", "1.2조", "12,345백만원", "922,746,708,000원" → (원 단위 값, 정밀도).
정밀도 = 값을 나누어떨어지게 하는 가장 큰 10의 거듭제곱(= 마지막 유효 자릿값, 끝자리 0은 유효 자리가 아니다).
기사 값 v, 정밀도 p 이면 반올림 범위(v - p/2 ~ v + p/2)나 절사 범위(v 이상 v + p 미만) 안의 공시 값 x 를
같다고 본다. 둘을 합치면 v - p/2 ≤ x < v + p ("6.5조" → 6조4500억 이상 6조6000억 미만,
"3,040억" → 3,035억 이상 3,050억 미만). "약·규모·가량"도 같은 범위다.
표현이 붙으면 범위를 바꾼다(한 표기에 하나만, 위 범위에 겹쳐 더하지 않는다):
- "…대", "…여"(1조원대, 860억여 원): 그 값 이상 → v ≤ x < v + p
- "이상·넘는·돌파·초과": 하한만 → x ≥ v
- "…에 육박하는": 아래에서 다가가는 표현이라 절사(위쪽) 범위를 쓰지 않고 반올림 범위만 → |x - v| ≤ p/2
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

BIG = {"조": Decimal(10) ** 12, "억": Decimal(10) ** 8, "만": Decimal(10) ** 4}
SMALL = {"천": 1000, "백": 100, "십": 10}
FOREIGN = re.compile(r"달러|USD|\$|유로|EUR|엔화|위안|JPY|CNY", re.I)
NUM = r"\d+(?:\.\d+)?"


FLOOR = re.compile(r"(대|여)$")  # '1조원대', '860억여 원'(그 값을 조금 넘는다)
AT_LEAST = re.compile(r"(이상|넘는|넘게|넘어|돌파|초과)$")


@dataclass(frozen=True)
class Amount:
    krw: Decimal
    precision: Decimal
    text: str
    # written: 반올림 또는 절사 / floor: '…대·…여' / at_least: '…이상' / round: '…에 육박' 반올림만
    mode: str = "written"

    @property
    def low(self) -> Decimal:
        return self.krw - self.precision / 2 if self.mode in ("written", "round") else self.krw

    @property
    def high(self) -> Decimal | None:
        """위쪽 경계. round 는 포함, written·floor 는 미만, at_least 는 없음."""
        if self.mode == "at_least":
            return None
        return self.krw + (self.precision / 2 if self.mode == "round" else self.precision)

    def matches(self, disclosed: float | Decimal) -> bool:
        x = Decimal(str(disclosed))
        if x < self.low:
            return False
        if self.high is None:
            return True
        return x <= self.high if self.mode == "round" else x < self.high

    def describe(self) -> str:
        low, high = _fmt_bound(self.low), _fmt_bound(self.high) if self.high is not None else None
        if self.mode == "at_least":
            return f"{low} 이상"
        if self.mode == "floor":
            return f"버림 표기 {low} 이상 {high} 미만"
        if self.mode == "round":
            return f"반올림 범위 {low}~{high}"
        return f"표기 정밀도 기준 반올림·절사 범위 {low} 이상 {high} 미만"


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


WON_IN_FOREIGN = re.compile(r"약?\s*([\d.,]+\s*조?[\s\d.,천백십]*억?[\s\d.,천백십]*만?\s*원)")
NEAR = re.compile(r"(에)?\s*(육박|달하|이르)\S*$")  # '2조원에 육박하는', '…에 달하는' → 표현은 떼고 읽는다


def parse_amount(text: str) -> Amount | None:
    """원화 금액 표기를 해석한다. 외화만 있거나 해석 불가면 None.
    외화와 원화 환산이 같이 있으면('6억9000만달러(약 9227억원)') 원화 쪽만 읽는다."""
    if FOREIGN.search(text):
        won = [m.group(1) for m in WON_IN_FOREIGN.finditer(FOREIGN.split(text)[-1])
               if re.search(r"[조억]", m.group(1))]
        return parse_amount(won[-1]) if won else None
    near = NEAR.search(text.strip())
    s = NEAR.sub("", text.strip())
    s = re.sub(r"[\s,]|약|규모|가량|정도|원$", "", s)
    mode = "round" if near and near.group(2) == "육박" else "written"
    for pattern, m in ((AT_LEAST, "at_least"), (FLOOR, "floor")):
        if pattern.search(s):
            s, mode = pattern.sub("", s), m
            break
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
    return Amount(krw=total, precision=_precision(total), text=text, mode=mode)


def _precision(v: Decimal) -> Decimal:
    p = Decimal(1)
    while v % (p * 10) == 0:
        p *= 10
    return p


@dataclass(frozen=True)
class Written:
    """쓴 자릿수에서 반올림한 소수 표기: '30.7' → 30.65 ~ 30.75, '40' → 39.5 ~ 40.5."""
    value: Decimal
    precision: Decimal

    @property
    def low(self) -> Decimal:
        return self.value - self.precision / 2

    @property
    def high(self) -> Decimal:
        return self.value + self.precision / 2

    def matches(self, actual: float | Decimal) -> bool:
        return self.low <= Decimal(str(actual)) <= self.high


def parse_decimal(text: str, unit: str) -> Written | None:
    """text 안에서 unit 바로 앞의 숫자 하나를 읽는다. 없거나 여러 개면 None."""
    found = re.findall(rf"({NUM})\s*{re.escape(unit)}", text)
    if len(found) != 1:
        return None
    v = Decimal(found[0])
    return Written(value=v, precision=Decimal(1).scaleb(v.as_tuple().exponent))


def _fmt_bound(v: Decimal) -> str:
    """범위 경계 표기: 억 아래 끝수가 있으면('1,356.5억') 그대로, 아니면 fmt_krw."""
    eok = v / BIG["억"]
    if eok == eok.to_integral_value():
        return fmt_krw(v)
    jo, rem = divmod(eok, 10_000)
    rem_s = f"{rem.normalize():,f}억"
    return f"{int(jo)}조{rem_s}" if jo else rem_s


def fmt_krw(v: float | Decimal) -> str:
    """사람이 읽는 억·조 표기: 1177031742400 → '1조1,770억'."""
    eok = int(round(Decimal(str(v)) / BIG["억"]))
    jo, rem = divmod(eok, 10_000)
    if jo and rem:
        return f"{jo}조{rem:,}억"
    if jo:
        return f"{jo}조"
    return f"{rem:,}억"

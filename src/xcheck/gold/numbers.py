"""숫자 표현 → 값과 같은 값으로 보는 범위(라벨 가이드 v2 §3).

표기 정밀도: 기사 숫자의 마지막 유효 자리(끝자리 0 은 유효 자리 아님) 단위를 u 라 하면
반올림 범위 [v - u/2, v + u/2) 와 절사 범위 [v, v + u) 를 합친 [v - u/2, v + u) 를 같은 값으로 본다.
"대"·"여" 는 [v, v + u), "이상"·"돌파"·"넘는" 은 하한 v 만 본다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_MUL = {"천": 1000, "백": 100, "십": 10}
_UNIT = {"조": 10**12, "兆": 10**12, "억": 10**8, "億": 10**8, "만": 10**4, "萬": 10**4}
_SCALE = {"백만": 10**6, "천만": 10**7, "천": 10**3}

PART = rf"(?:{NUM})\s?[천백십]?\s?여?\s?[조억만兆億萬]"
_PART_RE = re.compile(rf"(?P<n>{NUM})\s?(?P<m>[천백십])?\s?(?P<y>여)?\s?(?P<u>[조억만兆億萬])")

# 원화 금액 본체. 앞 수식어(약·총), 조·억·만 묶음(+ 원 앞 끝수) 또는 "숫자 + (백만)원", 뒤 "여", "원", "대".
KRW_RE = re.compile(rf"""
    (?<![\d.,])
    (?P<pre>(?:약|대략|총|무려)\s?)?
    (?:
        (?P<parts>(?:{PART}\s?)*{PART})(?P<rest>\s?(?:{NUM})(?=\s?원))?
      | (?P<plain>{NUM})\s?(?P<scale>백만|천만|천)?(?=\s?원)
    )
    (?P<yeo>여)?
    (?:\s?(?P<won>원))?
    (?P<dae>대)?
""", re.VERBOSE)

_CUR_CODE = [
    ("호주달러", "AUD"), ("캐나다달러", "CAD"), ("싱가포르달러", "SGD"), ("홍콩달러", "HKD"),
    ("뉴질랜드달러", "NZD"), ("대만달러", "TWD"), ("미국달러", "USD"), ("미달러", "USD"), ("달러", "USD"),
    ("불", "USD"), ("유로", "EUR"), ("엔", "JPY"), ("위안", "CNY"), ("파운드", "GBP"),
    ("US$", "USD"), ("$", "USD"), ("€", "EUR"), ("£", "GBP"), ("¥", "JPY"), ("미화", "USD"),
]
_CODES = ("USD", "EUR", "AUD", "CAD", "JPY", "CNY", "GBP", "SGD", "HKD", "NZD", "TWD", "CHF")
_CUR_WORD = (r"(?P<cur>(?:호주|캐나다|싱가포르|홍콩|뉴질랜드|대만|미국|미)\s?달러|달러|유로|위안|파운드"
             r"|(?:엔|불)(?=[\s,.)(을를이가은는의에과와도]|$)|" + "|".join(_CODES) + r")")
# 외화 금액: 앞 기호(US$·$·USD·미화) 또는 뒤 통화 이름이 있어야 한다.
FX_RE = re.compile(rf"""
    (?<![\d.,A-Za-z])
    (?P<pre>(?:약|대략|총)\s?)?
    (?P<pfx>US\$|\$|€|£|¥|(?:{"|".join(_CODES)})\s?|미화\s?)?
    (?P<parts>(?:{PART}\s?)*{PART}|{NUM})
    (?P<yeo>\s?여)?
    \s?{_CUR_WORD}?
    (?P<dae>대)?
""", re.VERBOSE)


def currency_code(word: str) -> str:
    w = re.sub(r"\s", "", word or "")
    if w in _CODES:
        return w
    for k, code in _CUR_CODE:
        if w == k or w.endswith(k):
            return code
    return ""


def fx_value(parts: str) -> Decimal:
    if _PART_RE.search(parts):
        return sum((_num(p["n"]) * _MUL.get(p["m"] or "", 1) * _UNIT[p["u"]] for p in _PART_RE.finditer(parts)),
                   Decimal(0))
    return _num(parts)


# 공시 기타사항의 외화 금액("USD 241,986,600", "AUD 1,412,777,981.05", "241,986,600 달러")
FILING_FX_RE = re.compile(
    rf"(?<![A-Za-z/])(?P<c1>{'|'.join(_CODES)}|US\$|\$|€)\s?(?P<n1>\d[\d,]*(?:\.\d+)?)(?![\d/])"
    rf"|(?<![\d.,])(?P<n2>\d[\d,]*(?:\.\d+)?)\s?(?P<c2>{'|'.join(_CODES)}|달러|유로|엔|위안|파운드)(?![A-Za-z/])")


def filing_fx_amounts(text: str | None) -> list[tuple[str, float]]:
    out = []
    for m in FILING_FX_RE.finditer(text or ""):
        cur = currency_code(m["c1"] or m["c2"])
        n = _num(m["n1"] or m["n2"])
        if cur and n >= 1000:
            out.append((cur, float(n)))
    return out


# ---------- 비율 ----------

RATIO_RE = re.compile(r"(?<![\d.,])(?P<n>\d+(?:\.\d+)?)\s?(?:%|％|퍼센트)(?!\s?(?:[pP포]))")


@dataclass(frozen=True)
class Ratio:
    value: float
    low: float
    high: float

    def contains(self, x: float) -> bool:
        return self.low - 1e-9 <= x < self.high - 1e-9


def parse_ratio(text: str) -> Ratio:
    """퍼센트 표현 → 쓰인 자리수 기준 반올림·절사 범위. 비율은 쓴 소수 자리까지가 유효 자리다."""
    m = RATIO_RE.search(text)
    if not m:
        raise ValueError(f"비율 표현이 아니다: {text!r}")
    v = Decimal(m["n"])
    u = Decimal(1).scaleb(v.as_tuple().exponent) if v.as_tuple().exponent < 0 else Decimal(1)
    return Ratio(float(v), float(v - u / 2), float(v + u))


# ---------- 계약기간 ----------

_DATE = r"(?P<{p}y>20\d\d)\s?년\s?(?:(?P<{p}h>상반기|하반기|말)|(?P<{p}m>\d{{1,2}})\s?월\s?(?:(?P<{p}d>\d{{1,2}})\s?일)?(?:\s?말)?)?"
_DOT = r"(?P<{p}y>20\d\d)[.\-/](?P<{p}m>\d{{1,2}})(?:[.\-/](?P<{p}d>\d{{1,2}}))?\.?"
PERIOD_RE = re.compile(
    # 1) 날짜 범위 "2023년 6월부터 2031년 12월까지", "2023.06.29~2031.12.18"
    r"(?:" + _DATE.format(p="s") + r"\s?(?:부터|~|∼)\s?)?" + _DATE.format(p="e") + r"\s?까지"
    + r"|(?P<dot>" + _DOT.format(p="ds") + r"\s?[~∼]\s?" + _DOT.format(p="de") + r")"
    # 2) 길이 "44개월", "3년 6개월", "향후 7년간", "7년 동안"
    + r"|(?<!\d)(?:(?P<ly>\d{1,2})\s?년\s?)?(?P<lm>\d{1,3})\s?개월(?!\s?(?:만|전|후|이후|이내|째|마다|간격))"
    + r"|(?:향후\s?)?(?<!\d)(?P<ny>\d{1,2})\s?년\s?(?:간|동안)"
    + r"|향후\s?(?P<hy>\d{1,2})\s?년(?!\s?(?:만|전|후|이후|째))"
    # 3) 인도·준공 시점 "2027년 상반기 선주 측에 인도", "2026년 8월 준공" → 종료일 주장
    + r"|" + _DATE.format(p="f") + r"(?:\s?(?:중|에|께))?"
    + r"(?=(?:\s?[^\s.,]+){0,4}?\s?(?:인도|준공|완공|납품|마무리))"
)


@dataclass(frozen=True)
class Period:
    months: float | None = None  # 길이 표현(년은 12배)
    length_unit: str = ""  # 개월 / 년
    start: tuple[int, int | None, int | None, str | None] | None = None  # (년, 월, 일, 상반기/하반기)
    end: tuple[int, int | None, int | None, str | None] | None = None

    @property
    def end_year(self):
        return self.end[0] if self.end else None

    @property
    def end_month(self):
        return self.end[1] if self.end else None

    def describe(self) -> str:
        if self.months is not None:
            return f"{self.months / 12:g}년" if self.length_unit == "년" else f"{self.months:g}개월"

        def d(t):
            y, m, dd, h = t
            return f"{y}" + (f"-{m:02d}" if m else "") + (f"-{dd:02d}" if dd else "") + (f" {h}" if h else "")
        return (d(self.start) if self.start else "") + "~" + d(self.end)


def _ymd(m: re.Match, p: str):
    y = m.group(f"{p}y")
    if not y:
        return None
    mm, dd = m.groupdict().get(f"{p}m"), m.groupdict().get(f"{p}d")
    h = m.groupdict().get(f"{p}h")
    return (int(y), int(mm) if mm else None, int(dd) if dd else None, h)


def period_from_match(m: re.Match) -> Period | None:
    if m.group("lm"):
        months = int(m.group("lm")) + 12 * int(m.group("ly") or 0)
        return Period(months=months, length_unit="개월")
    if m.group("ny") or m.group("hy"):
        return Period(months=12 * int(m.group("ny") or m.group("hy")), length_unit="년")
    if m.group("fy"):
        return Period(end=_ymd(m, "f"))
    if m.group("dot"):
        return Period(start=_ymd(m, "ds"), end=_ymd(m, "de"))
    if m.group("ey"):
        return Period(start=_ymd(m, "s"), end=_ymd(m, "e"))
    return None


def parse_period(text: str) -> Period:
    m = PERIOD_RE.search(text)
    p = period_from_match(m) if m else None
    if p is None:
        raise ValueError(f"기간 표현이 아니다: {text!r}")
    return p

LOWER_RE = re.compile(r"\s?(?:[을를이가]\s?)?(?:이상|돌파|초과|넘는|넘게|넘어|넘었|넘긴|넘을|넘|웃도는|웃돌)")
UPPER_RE = re.compile(r"\s?(?:[을를이가]\s?)?(?:미만|이하|못\s?미치|밑도는|밑돌)")
APPROX_POST = ("규모", "가량", "정도", "안팎", "내외", "수준")


@dataclass(frozen=True)
class Amount:
    value: float
    low: float
    high: float | None  # None = 하한만(이상·돌파)
    unit_digit: float  # 마지막 유효 자리 단위 u
    qualifier: str = ""  # "" / 약 / 대 / 여 / 이상 / 이하
    currency: str = "KRW"
    high_inclusive: bool = False

    def contains(self, x: float) -> bool:
        if self.qualifier == "이하":
            return x <= self.value
        if x < self.low - 1e-6:
            return False
        return self.high is None or x < self.high - 1e-6


def unit_digit(value: Decimal) -> Decimal:
    """마지막 유효 자리 단위: 값(원 단위 정수)을 나누는 가장 큰 10의 거듭제곱. 끝자리 0 은 유효 자리가 아니다."""
    if value != value.to_integral_value() or value == 0:
        return Decimal(1)
    n, u = int(value), 1
    while n % 10 == 0:
        n //= 10
        u *= 10
    return Decimal(u)


def _num(s: str) -> Decimal:
    return Decimal(s.replace(",", ""))


def make_range(value: Decimal, qualifier: str, currency: str = "KRW") -> Amount:
    u = unit_digit(value)
    if qualifier == "이상":
        low, high = value, None
    elif qualifier == "이하":
        low, high = Decimal(0), value
    elif qualifier in ("대", "여"):
        low, high = value, value + u
    else:
        low, high = value - u / 2, value + u
    return Amount(float(value), float(low), None if high is None else float(high), float(u), qualifier, currency)


def krw_value(m: re.Match) -> tuple[Decimal, bool]:
    """KRW_RE 매치 → (원 단위 값, 묶음 안에 '여' 가 있었는지)."""
    if m.group("parts"):
        total, yeo = Decimal(0), False
        for p in _PART_RE.finditer(m.group("parts")):
            total += _num(p["n"]) * _MUL.get(p["m"] or "", 1) * _UNIT[p["u"]]
            yeo = yeo or bool(p["y"])
        if m.group("rest"):
            total += _num(m.group("rest").strip())
        return total, yeo
    return _num(m.group("plain")) * _SCALE.get(m.group("scale") or "", 1), False


def qualifier_of(m: re.Match, after: str, yeo_inside: bool = False) -> tuple[str, int]:
    """수식어와 span 을 늘릴 글자 수(뒤에 붙은 이상·넘는 등)."""
    if m.group("dae"):
        return "대", 0
    if m.group("yeo") or yeo_inside:
        return "여", 0
    lo = LOWER_RE.match(after)
    if lo:
        return "이상", lo.end()
    up = UPPER_RE.match(after)
    if up:
        return "이하", up.end()
    return ("약" if m.group("pre") and m.group("pre").strip() in ("약", "대략") else ""), 0


def parse_amount(text: str) -> Amount:
    """원화 금액 표현 하나 → Amount. 표현이 아니면 ValueError."""
    s = text.strip()
    m = KRW_RE.match(s)
    if not m or not (m.group("parts") or m.group("plain")):
        raise ValueError(f"금액 표현이 아니다: {text!r}")
    value, yeo = krw_value(m)
    q, _ = qualifier_of(m, s[m.end():], yeo)
    return make_range(value, q)

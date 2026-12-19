"""글에 적힌 수치 찾기와 단위 읽기. 계산 도구(인용한 수치)와 근거 검사(보고서의 수치)가 같은 규칙을 쓴다.

단위는 글에서 확인된 것만 쓴다: 수치 바로 뒤, 같은 줄 앞쪽의 '계약금액(원)' 꼴, 표라면 그 위의 '(단위 : 억원, %)'.
영문 표는 그 위의 '(in millions, except per share data)' 를 읽고, 표가 끝나면(TABLE_END 또는 긴 문장) 더 쓰지 않는다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

SCALES = {"조": 10**12, "천억": 10**11, "백억": 10**10, "십억": 10**9, "억": 10**8, "천만": 10**7, "백만": 10**6,
          "십만": 10**5, "만": 10**4, "천": 10**3, "백": 100, "trillion": 10**12, "billion": 10**9, "million": 10**6,
          "thousand": 10**3}
ALIASES = {"$": "달러", "US$": "달러", "U$": "달러", "USD": "달러", "불": "달러", "KRW": "원", "₩": "원", "WON": "원",
           "TON": "톤", "TONS": "톤", "퍼센트": "%", "PERCENT": "%", "%P": "%p", "%포인트": "%p", "퍼센트포인트": "%p", "포인트": "%p",
           "DOLLARS": "달러", "PERCENTAGEPOINT": "%p", "PERCENTAGEPOINTS": "%p", "SHARES": "주", "EUR": "유로", "JPY": "엔", "CNY": "위안"}
MONEY = {"원", "달러", "유로", "엔", "위안"}
DERIVED = {"%", "%p", "배", "회"}  # 계산으로 나오기 쉬운 단위. 이름이 적힌 근거가 있어야 같은 수치로 본다
COUNTERS = {"개", "대", "명", "주", "시간"}  # 세는 단위. 작은 정수는 '1주당', '4대 은행' 처럼 크기가 아닌 때가 많다(척과 톤은 넣지 않는다)
SMALL_COUNT = 10
_LETTERS = {"mm": 10**6, "t": 10**12, "b": 10**9, "m": 10**6, "k": 10**3,  # $1.2B 처럼 통화가 앞에 있을 때만 읽는다
            "bn": 10**9, "mn": 10**6, "tn": 10**12}

UNIT_LINE = re.compile(r"(?:(?<=[(\[])단위\s*[:：]?|단위\s*[:：])\s*(.+)")  # '생산단위당' 은 단위 표시가 아니다
TABLE_END = "[표 끝]"  # html_text 가 표 뒤에 넣는 줄
_EN_SCALE = re.compile(
    r"\([^()]*?\bin\s+(?:[A-Za-z.$€£¥]+\s+){0,2}?(?:of\s+)?(?P<a>thousands|millions|billions)\b(?P<a2>[^()]*)"
    r"|^\s*(?:(?:all|tabular|amounts|figures|dollars?|presented|expressed|stated|are|u\.s\.|us|usd|\$|€|euros?)\s*)*"
    r"\bin\s+(?:(?:u\.s\.\s+dollars|us\$|\$|€)\s+)?(?P<b>thousands|millions|billions)\b(?P<b2>[^|]*)", re.I)
_OTHER_DOLLAR = re.compile(r"\b(?:canadian|australian|hong kong|singapore|taiwan)\b|\b(?:C|CA|A|AU|HK|S|NT)\$|\bCAD\b", re.I)
_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)|\d+(?:\.\d+)?"
_SCALE = r"조(?!선|직|합|사|건|치|항|정|업|성|기|달)|천억|백억|십억|억|천만|백만|십만|만(?!기|료|큼|족|에)|천(?!안|연|장|막)"
_UNIT = (r"percentage\s?points?(?![a-z])|percent(?![a-z])|shares(?![a-z])|%\s?포인트|%\s?[pP]|퍼센트\s?포인트|퍼센트|%|원|달러|불(?![가-힣])|유로|엔(?![진지터])|위안|"
         r"bps?(?![a-z])|x(?![a-z0-9]|\s?(?:nm|나노))|회(?![사차])|배(?!당|터|송|출|선|분|치|정|수|기|관|열|포|럴)|척|대(?!비|규|형|상|금|표|한|출|응|해|기|\s?(?:그룹|기업|은행|재벌|건설사|증권사|주주))|주(?![요가식간])|명|톤|개(?!월|년|사|국|\s?분기)|시간|"
         r"(?:MWh|GWh|kWh|MW|GW|kW|CGT|TEU|DWT|TON|USD|KRW)(?![A-Za-z])")
_TOKEN = re.compile(
    rf"(?P<cur>US\$|U\$|\$|₩|(?<![A-Za-z])(?:USD|KRW)(?=\s?\d))?\s?(?P<first>{_NUM})(?P<s1>{_SCALE}|\s(?:{_SCALE})(?=\s?(?:원|달러)))?"
    rf"(?P<rest>(?(s1)(?:\s?(?:{_NUM})(?:{_SCALE}))*(?:(?<=[조억만천]){_NUM})?))"
    rf"(?:\s?(?P<en>trillion|billion|million|thousand|[btm]n)(?![a-z])|(?P<letter>(?(cur)(?:mm|[tbmk])(?![a-z])|(?!))))?(?:\s?(?P<unit>{_UNIT}))?", re.I)
_PIECE = re.compile(rf"({_NUM})\s?({_SCALE})?")
# 기간, 순번, 건수: 크기를 재는 수치가 아니다
_LABEL_AFTER = re.compile(r"\s?(?:[~\-–]\s?\d+\s?)?(?:년|월|일(?!본|반)|분기|반기|개월|개년|시(?!간|장|설)|차(?!입|이)|호(?!선|주)|회(?!사)|위(?!안|험)|건(?!설|조)|곳|가지|개사|개국|개\s?분기|대\s?(?:그룹|기업|은행|재벌|건설사|증권사|주주)|Q|H\d?\b)")
_DATE = re.compile(r"(?<!\d)(?:19|20)\d\d\s?[.\-/]\s?\d{1,2}(?:\s?[.\-/]\s?\d{1,2})?(?!\d)|(?<!\d)\d{1,2}:\d{2}(?!\d)")
_ORDINAL = re.compile(r"(?:(?<![가-힣])|(?<=[법령칙]))제\s?$")  # '제57기', '상법제398조'. '실제', '과제' 는 아니다
_KOREAN_TIMES = {"두": "2", "세": "3", "네": "4", "다섯": "5"}


@dataclass(frozen=True)
class Number:
    start: int
    end: int
    text: str            # 적힌 그대로(단위 포함)
    digits: str          # 단위를 뺀 글
    value: Decimal       # 배수를 푼 값(부호 포함). units 가 표에서 온 것이면 그 배수는 아직 곱하지 않았다
    step: Decimal        # 마지막으로 적힌 자리의 크기
    units: tuple[tuple[str, Decimal], ...]  # (단위, 곱할 배수) 후보. 비어 있으면 단위를 확인하지 못한 것
    label: bool = False  # 날짜, 기간, 순번, 모델명처럼 크기가 아닌 수
    unclear_sign: bool = False  # ▲ 는 증가로도 감소로도 쓰인다


def parse_unit(text: str) -> tuple[str, Decimal] | None:
    """'백만원' → (원, 1000000). 배수만 있거나 비어 있으면 None."""
    t = re.sub(r"\s+", "", text).strip("()[]")
    scale = Decimal(1)
    for name in sorted(SCALES, key=len, reverse=True):
        if t.lower().startswith(name) and len(t) > len(name):
            scale, t = Decimal(SCALES[name]), t[len(name):]
            break
    if t.upper() in ("BP", "BPS"):
        return "%p", Decimal("0.01")
    if not t or t in SCALES or re.fullmatch(r"[\d.,]+", t):
        return None
    return "/".join(ALIASES.get(x.upper(), x) for x in t.split("/")), scale


def _declared(text: str) -> tuple[tuple[str, Decimal], ...]:
    """'억원, %)' 처럼 '단위' 뒤에 적힌 글 → 단위 후보."""
    text = re.sub(r"(?<=[^\s(])\([^()]*\)", "", text.split("|")[0])
    text = re.split(r"[)\]]", text)[0]
    found = [parse_unit(x) for x in re.split(r"[,、;]", text)]
    return tuple(dict.fromkeys(u for u in found if u and len(u[0]) <= 12))


def is_unit_line(line: str) -> bool:
    """뒤따르는 표의 단위를 알리는 줄인지."""
    return UNIT_LINE.search(line) is not None or _english_scale(line) is not None


def _english_scale(line: str) -> re.Match | None:
    return _EN_SCALE.search(line) if len(line) <= 300 else None


@dataclass(frozen=True)
class _Scaled:
    """영문 표의 단위. currency 가 None 이면 $ 가 붙은 수치만 안다. mixed 는 '주당 값은 제외' 처럼 예외가 있는 표."""
    currency: str | None
    scale: Decimal
    mixed: bool
    shares: Decimal  # 주식 수에 곱할 배수

    def units(self, currency: str | None, after: str) -> tuple[tuple[str, Decimal], ...]:
        unit = currency or self.currency
        if re.match(r"\s*(?:per|/|a)\s*(?:[a-z]+\s+){0,2}share\b", after, re.I):
            return ((f"{unit}/주", Decimal(1)),) if unit else ()
        out = [(unit, self.scale)] if unit else []
        if self.mixed:  # 어느 쪽인지는 값만 보고 알 수 없어 후보를 모두 준다. 계산 도구는 unit 으로 고르게 한다
            out += [(f"{unit}/주", Decimal(1))] if unit else []
            out += [] if currency else [("주", self.shares)]
        return tuple(out)


def _read_scale(m: re.Match, line: str, following: list[str]) -> _Scaled:
    scale = Decimal(SCALES[(m["a"] or m["b"]).lower()[:-1]])
    rest = (m["a2"] or m["b2"] or "").lower()
    names = [u for u, p in (("유로", r"€|\beuros?\b"), ("엔", r"¥|\byen\b"), ("위안", r"\brmb\b|\byuan\b"), ("파운드", r"£|\bpounds?\b"))
             if re.search(p, m.group(0), re.I)]
    if names or _OTHER_DOLLAR.search(m.group(0)):
        currency = names[0] if names else None
    elif re.search(r"\$|\bdollars?\b|\busd\b", m.group(0), re.I):
        currency = "달러"
    else:  # 통화를 적지 않은 표: 표 안에 $ 가 있으면 달러로 본다
        rows, currency = "|" in line, None
        for x in following:
            if rows and _scope_ends(x) or _english_scale(x):
                break
            rows = rows or "|" in x
            if "$" in x and not _OTHER_DOLLAR.search(x):
                currency = "달러"
                break
    _, mixed, exception = rest.partition("except")
    plain = re.sub(r"\bper[\s-]+(?:[a-z]+[\s-]+){0,2}?shares?\b", "", exception)
    shares = scale
    if "share" in plain:
        said = re.search(r"shares?\b.*?\bin (thousands|millions)", plain)
        shares = Decimal(SCALES[said[1][:-1]]) if said else Decimal(1)
    return _Scaled(currency, scale, bool(mixed), shares)


def _scope_ends(line: str) -> bool:
    return line.strip() == TABLE_END or "|" not in line and len(line) >= 100


def find_numbers(text: str) -> list[Number]:
    """글에 적힌 수치를 나온 순서대로. 수치는 쪼개지 않는다: '1조 2,345억원' 은 하나다."""
    dates = [m.span() for m in _DATE.finditer(text)]
    out: list[Number] = []
    table_units: tuple = ()
    scaled: _Scaled | None = None
    rows_seen = False
    offset = 0
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        is_row = "|" in line
        decl = UNIT_LINE.search(line)
        if decl:
            table_units, scaled = _declared(decl.group(1)), None
        elif english := _english_scale(line):
            table_units, scaled, rows_seen = (), _read_scale(english, line, lines[i + 1:]), is_row
        elif scaled and rows_seen and _scope_ends(line):
            scaled = None
        rows_seen = rows_seen or is_row
        for m in _TOKEN.finditer(line):
            start = m.start("cur") if m.group("cur") else m.start("first")
            before, after = line[:start], line[m.end():]
            pieces = _PIECE.findall(m.group("first") + (m.group("s1") or "").strip() + m.group("rest"))
            value, step = Decimal(0), Decimal(1)
            for num, scale in pieces:
                k = Decimal(SCALES.get(scale, 1))
                value += Decimal(num.replace(",", "")) * k
                step = k * Decimal(1).scaleb(-len(num.partition(".")[2]))
            english = (m.group("en") or m.group("letter") or "").lower()
            if english:
                k = Decimal(SCALES.get(english) or _LETTERS[english])
                value, step = value * k, step * k
            digits = line[m.start("first"):m.end()]
            unit = m.group("unit") or m.group("cur")
            if m.group("unit"):
                digits = line[m.start("first"):m.start("unit")]
                unit = "배" if unit.lower() == "x" else unit
            turns = unit == "회" and value == value.to_integral_value() and "회전" not in before  # 횟수. 회전율만 크기로 본다
            unit = None if turns else unit
            # 통화 바로 뒤에 모르는 글자가 붙었다: 배수일 수 있어 단위를 확인하지 못한 것으로 둔다
            unknown = unit == m.group("cur") and unit is not None and not english and re.match(r"[A-Za-z]", after) is not None
            in_table = scaled.units(None, after) if scaled and is_row and not english else table_units if is_row else ()
            if unknown or turns:
                units = ()
            elif scaled and is_row and unit and not m.group("unit") and not english:
                units = scaled.units(parse_unit(unit)[0], after)
            elif unit:
                units = (parse_unit(unit),)
            elif row := re.findall(r"\(([^()\d]{1,12})\)", before):
                units = tuple(u for u in [parse_unit(row[-1])] if u and (u[0] in MONEY | DERIVED or u[1] != 1 or u[0] in (
                    "척", "대", "주", "명", "톤", "개"))) or in_table
            else:
                units = in_table
            s, e = offset + start, offset + m.end()
            prev = before[-1:]
            # 크기를 재는 단위나 배수가 붙어 있으면 앞뒤 글자가 무엇이든 수치다. 세는 단위는 'KF-21 대당' 처럼 우연히 올 수 있다
            sized = bool(m.group("cur") or m.group("s1") or english) or (
                bool(unit) and unit not in COUNTERS | {"척"} and not line[m.start("unit") - 1].isspace())
            first = (offset + m.start("first"), offset + m.end("first"))
            label = (any(a <= s < b and not (sized and (a, b) == first) for a, b in dates)  # '2012.5억원' 은 날짜가 아니다
                     or _ORDINAL.search(before) is not None or turns
                     or not sized and (prev in "'’" and prev != "" or re.search(r"[A-Za-z]-?$", before) is not None)
                     or not unit and (bool(_LABEL_AFTER.match(after)) or re.match(r"[A-Za-z]", after) is not None)
                     or not unit and re.fullmatch(r"(19|20)\d\d", m.group(0).strip()) is not None and not is_row)
            negative = (re.search(r"(?:^|[\s|(])[-−–]\s?$", before) is not None or re.search(r"△\s?$", before) is not None
                        or re.search(r"(?:^|\|)\s*\(\s?$", before) is not None
                        and re.match(r"\s?\)\s*(?:\||$)", after) is not None)
            out.append(Number(s, e, text[s:e].strip(), digits.strip(), -value if negative else value, step, units,
                              bool(label), prev == "▲"))
        offset += len(line)
    return out


ROUNDING_LIMIT = Decimal("0.1")


def _close(said: Number, value: Decimal, k: Decimal = Decimal(1)) -> bool:
    """보고서에 적은 수치가 근거의 값을 반올림하거나(세 자리 이상이면) 버린 것인지. 부호는 보지 않는다.
    k 는 보고서 수치의 단위에 붙은 배수다. 한 자리로 반올림하면 값이 배까지 달라지므로('1조원' ← 5,000억원) 10% 를 넘으면 다른 값이다."""
    a, b, step = abs(said.value * k), abs(value), said.step * k
    diff = abs(a - b)
    figures = re.sub(r"\D", "", said.digits).lstrip("0")
    if diff <= step / 2 and diff <= b * ROUNDING_LIMIT or len(figures) >= 3 and 0 <= b - a < step:
        return True
    return len(figures) >= 3 and figures.endswith("0") and diff <= b * Decimal("0.005")  # 6,722억 → 약 6,700억


def unsupported(sentence: str, sources: list[tuple[str, tuple]]) -> list[str]:
    """문장의 수치 중 근거에서 찾지 못한 것. sources 는 (원자료 글, 코드가 읽어 둔 Value 들).

    기간·순번·건수, 단위 없는 두 자리 이하 정수, 세는 단위가 붙은 작은 정수(SMALL_COUNT 까지)는 보지 않는다."""
    sentence = re.sub(r"(?<![가-힣])(두|세|네|다섯)\s?배(?!당|터|경|우|송)", lambda m: _KOREAN_TIMES[m.group(1)] + "배", sentence)
    said = [n for n in find_numbers(sentence) if not n.label and not _trivial(n)]
    if not said:
        return []
    written = [n for text, _ in sources for n in find_numbers(text) if not n.label]
    values = [v for _, vs in sources for v in vs]
    return [n.text for n in said if not _supported(n, written, values)]


def _trivial(n: Number) -> bool:
    if n.value != n.value.to_integral_value():
        return False
    unit = n.units[0][0] if n.units else None
    size = abs(n.value)
    return size < 100 if unit is None else unit in COUNTERS and size <= SMALL_COUNT or (unit, size) == ("시간", 24)


def _supported(n: Number, written: list[Number], values: list) -> bool:
    unit, scale = n.units[0] if n.units else (None, Decimal(1))

    def same_unit(other: str) -> bool:  # 회전율은 계산 도구가 '배' 로 낸다. 거꾸로는 횟수(회)가 배수의 근거가 되므로 안 된다
        return (unit is None or other == unit or unit in MONEY and other.startswith(unit + "/")
                or (unit, other) == ("회", "배"))

    if any(same_unit(v.unit) and _close(n, v.number, scale) for v in values):
        return True
    for w in written:
        if any(same_unit(u) and _close(n, w.value * k, scale) for u, k in w.units):
            return True
        if w.units or unit in DERIVED:
            continue
        if unit in MONEY:  # 근거의 단위를 읽지 못했다: 적힌 숫자가 같은지만 본다
            same = re.sub(r"[^\d.]", "", n.digits)
            if len(same) >= 3 and same == re.sub(r"[^\d.]", "", w.digits):
                return True
        elif _close(n, w.value, scale):
            return True
    return False

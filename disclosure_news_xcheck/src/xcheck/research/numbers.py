"""글에 적힌 수치 찾기와 단위 읽기. 계산 도구(인용한 수치)와 근거 검사(보고서의 수치)가 같은 것을 쓴다.
읽기(find_numbers)는 같지만 쓰임은 다르다. 계산 도구는 단위나 배수를 읽지 못하면 거절한다. 문장 검사(unsupported)는 맞는 문장을
빼지 않는 것이 먼저라, 어떤 반올림이나 표기로도 설명되지 않는 값만 거른다(사용자 결정, 2026-12-19).

단위는 글에서 확인된 것만 쓴다: 수치 바로 뒤, 같은 줄 앞쪽의 '계약금액(원)' 꼴, 표라면 그 위의 '(단위 : 억원, %)'.
영문 표는 그 위의 '(in millions, except per share data)' 를 읽고, 표가 끝나면(TABLE_END 또는 긴 문장) 더 쓰지 않는다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from decimal import Decimal

SCALES = {"조": 10**12, "천억": 10**11, "백억": 10**10, "십억": 10**9, "억": 10**8, "천만": 10**7, "백만": 10**6,
          "십만": 10**5, "만": 10**4, "천": 10**3, "백": 100, "trillion": 10**12, "billion": 10**9, "million": 10**6,
          "thousand": 10**3}
ALIASES = {"$": "달러", "US$": "달러", "U$": "달러", "USD": "달러", "불": "달러", "KRW": "원", "₩": "원", "WON": "원",
           "TON": "톤", "TONS": "톤", "퍼센트": "%", "PERCENT": "%", "%P": "%p", "%포인트": "%p", "퍼센트포인트": "%p", "포인트": "%p",
           "DOLLARS": "달러", "PERCENTAGEPOINT": "%p", "PERCENTAGEPOINTS": "%p", "SHARES": "주", "EUR": "유로", "EURO": "유로", "EUROS": "유로", "€": "유로",
           "£": "파운드", "TIMES": "배", "JPY": "엔", "CNY": "위안"}
MONEY = {"원", "달러", "유로", "엔", "위안", "파운드"}
RATES = {"%", "%p", "배", "회"}
# 세는 단위. 작은 정수(SMALL_COUNT 까지)는 '1주당', '4개 분기' 처럼 크기가 아닌 때가 많아 문장 검사에서 보지 않는다.
# 척과 톤은 작아도 크기라 넣지 않는다
COUNTERS = {"개", "대", "명", "주"}
SMALL_COUNT = 10
_LETTERS = {"mm": 10**6, "t": 10**12, "b": 10**9, "m": 10**6, "k": 10**3,  # $1.2B 처럼 통화가 앞에 있을 때만 읽는다
            "bn": 10**9, "mn": 10**6, "tn": 10**12, "bil": 10**9, "bln": 10**9, "mil": 10**6, "mln": 10**6}

UNIT_LINE = re.compile(r"(?:(?<=[(\[])단위\s*[:：]?|단위\s*[:：])\s*(.+)")  # '생산단위당' 은 단위 표시가 아니다
TABLE_END = "[표 끝]"  # html_text 가 표 뒤에 넣는 줄
_EN_SCALE = re.compile(
    r"\([^()]*?\bin\s+(?:[A-Za-z.$€£¥]+\s+){0,2}?(?:of\s+)?(?P<a>thousands|millions|billions)\b(?P<a2>[^()]*)"
    r"|^\s*(?:(?:all|tabular|amounts|figures|dollars?|presented|expressed|stated|are|u\.s\.|us|usd|\$|€|euros?)\s*)*"
    r"\bin\s+(?:(?:u\.s\.\s+dollars|us\$|\$|€)\s+)?(?P<b>thousands|millions|billions)\b(?P<b2>[^|]*)", re.I)
# 'in' 없이 적은 표 제목: '(Millions) | 2022 | 2021'. 뒤 칸이 모두 연도일 때만 제목으로 본다(_english_scale)
_BARE_SCALE = re.compile(r"\((?:(?:u\.s\. )?dollars\s+)?(?P<a>thousands|millions|billions)\b(?P<a2>[^()]*)\)(?P<b>(?!))?(?P<b2>(?!))?", re.I)
_PER_SHARE = re.compile(r"\bper[\s-]+(?:[a-z]+[\s-]+){0,2}?shares?\b|\bEPS\b", re.I)
_OTHER_DOLLAR = re.compile(r"\b(?:canadian|australian|hong kong|singapore|taiwan)\b|\b(?:C|CA|A|AU|HK|S|NT)\$|\bCAD\b", re.I)
_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)|\d+(?:\.\d+)?"
_SCALE = r"조(?!선|직|합|사|건|치|항|정|업|성|기|달)|천억|백억|십억|억|천만|백만|십만|만(?!기|료|큼|족|에)|천(?!안|연|장|막)"
_UNIT = (r"percentage\s?points?(?![a-z])|percent(?![a-z])|shares(?![a-z])|%\s?포인트|%\s?[pP]|퍼센트\s?포인트|퍼센트|%|원|달러|불(?![가-힣])|유로|엔(?![진지터])|위안|"
         r"bps?(?![a-z])|basis\s?points?(?![a-z])|베이시스\s?포인트|euros?(?![a-z])|"
         r"x(?![a-z0-9]|\s?(?:nm|나노|\d))|times(?![a-z]|\s+(?:an?|per|each|every)\b)|"  # '2 x 600MW', '3 times a year' 는 배가 아니다
         r"회(?![사차])|배(?!당|터|송|출|선|분|치|정|수|기|관|열|포|럴)|척|대(?!비|규|형|상|금|표|한|출|응|해|기)|주(?![요가식간차]|\s?연속)|명|톤|개(?!월|년|사|국|\s?(?:분기|국가|회사))|시간|"
         r"(?:MWh|GWh|kWh|MW|GW|kW|CGT|TEU|DWT|TON|USD|KRW)(?![A-Za-z])")
# '8만 8,047원': 배수 뒤에 띄어 쓴 나머지. 만보다 작고 바로 뒤에 같은 단위가 있을 때만 한 값으로 읽는다
_TAIL = r"(?<=[조억만])\s(?:\d,\d{3}|\d{1,4})(?![\d,.])(?=\s?(?:원|주(?![요가식간차])|명))"
_TOKEN = re.compile(
    rf"(?P<cur>US\$|U\$|\$|₩|€|£|(?<![A-Za-z])(?:USD|KRW)(?=\s?\d))?\s?(?P<first>{_NUM})(?P<s1>(?:\s?여\s?)?(?:{_SCALE})|\s(?:{_SCALE})(?=\s?(?:원|달러)))?"
    rf"(?P<rest>(?(s1)(?:\s?(?:{_NUM})(?:{_SCALE}))*(?:(?<=[조억만천]){_NUM}|{_TAIL})?))"
    rf"(?:[\s\-]?(?P<en>trillion|billion|million|thousand|[btm]n)(?![a-z])"
    rf"|(?P<letter>(?(cur)(?:(?:mm|[tbmk])(?![a-z])|\s(?:mm|[tbmk])(?![a-z&]|-[a-z])|\s?(?:bil|bln|mil|mln)(?![a-z])\.?)|(?!))))?"
    rf"(?:(?P<more>\s?여)?\s?(?P<unit>{_UNIT}))?", re.I)
_PIECE = re.compile(rf"({_NUM})\s?({_SCALE})?")
# 기간, 순번, 건수: 크기를 재는 수치가 아니다
_LABEL_AFTER = re.compile(r"(?:\s?여)?\s?(?:[~\-–]\s?\d+\s?)?(?:년|월|일(?!본|반)|분기|반기|개월|개년|시(?!간|장|설)|차(?!입|이)|호(?!선|주)|회(?!사)|위(?!안|험)|건(?!설|조)|곳|가지|개사|개국|개\s?(?:분기|국가|회사)|주(?:차|간|\s?연속)|Q|H\d?\b)")
_DATE = re.compile(r"(?<!\d)(?:19|20)\d\d\s?[.\-/]\s?\d{1,2}(?:\s?[.\-/]\s?\d{1,2})?(?!\d)|(?<!\d)\d{1,2}:\d{2}(?!\d)")
_ORDINAL = re.compile(r"(?<![가-힣])제\s?$")  # '제57기'. '실제', '과제' 는 아니다
_ARTICLE = re.compile(r"[법령칙관약]제\s?$")  # '상법제398조', '정관제10조'. 단위가 없을 때만 조문으로 본다
# 어림해서 쓴 수치
_ABOUT_BEFORE = re.compile(r"(?:약|대략|거의|얼추|about|around|nearly|almost|approximately|roughly|over|under|some|(?:more|less) than)\s*$", re.I)
_ABOUT_AFTER = re.compile(r"\s?(?:가량|정도|남짓|안팎|내외|수준|가까이|이상|이하|대(?![가-힣])|대[의로에를다]|대이|[이가을를]?\s?(?:넘|웃|밑|육박|상회|하회))")
# 기준을 넘거나 밑돈다는 말. 실제 값이 기준의 그쪽에 있으면 맞는 문장이다('부채비율이 100%를 넘는다' ← 148%)
_BOUND_AFTER = re.compile(r"\s?(?:선|대)?[이가을를에]?\s?(?:(?P<up>이상|넘|웃|상회|초과|돌파)|(?P<down>이하|미만|밑|하회|못\s?미))")
_BOUND_BEFORE = re.compile(r"(?:(?P<up>over|above|more than|at least|exceed(?:s|ed|ing)?|surpass(?:es|ed|ing)?|topped)|(?P<down>under|below|less than|at most))\s*$", re.I)
BOUND_LIMIT = 3  # 기준에서 이 배수보다 멀면 그 말을 뒷받침하는 값으로 보지 않는다
_RANGE = re.compile(r"\s*(?:[-–~,]|to|and|or|,\s*(?:and|or))\s*", re.I)  # '$1.2-$1.5 billion'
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
    more: bool = False  # '200여 명'. 정확한 값이 아니다
    per_share: bool = False  # 주당 값의 줄에 있다


def parse_unit(text: str) -> tuple[str, Decimal] | None:
    """'백만원' → (원, 1000000). 배수만 있거나 비어 있으면 None."""
    t = re.sub(r"\s+", "", text).strip("()[]")
    scale = Decimal(1)
    for name in sorted(SCALES, key=len, reverse=True):
        if t.lower().startswith(name) and len(t) > len(name):
            scale, t = Decimal(SCALES[name]), t[len(name):]
            break
    if t.upper() in ("BP", "BPS", "BASISPOINT", "BASISPOINTS", "베이시스포인트"):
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
    if len(line) > 300:
        return None
    if m := _EN_SCALE.search(line):
        return m
    m = _BARE_SCALE.search(line)
    cells = [c.strip() for c in line[m.end():].split("|")] if m else []
    return m if len(cells) > 1 and not cells[0] and all(re.fullmatch(r"(?:19|20)\d\d", c) for c in cells[1:]) else None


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
        elif scaled and not scaled.mixed and _PER_SHARE.search(line):
            scaled = replace(scaled, mixed=True)  # 제목에 예외를 적지 않았어도 여기부터는 주당 값일 수 있다
        rows_seen = rows_seen or is_row
        bare: list[tuple[int, int, int, bool]] = []  # (out 의 자리, 시작, 끝, 배수가 없는 통화 금액인지)
        for m in _TOKEN.finditer(line):
            start = m.start("cur") if m.group("cur") else m.start("first")
            before, after = line[:start], line[m.end():]
            s1 = m.group("s1") or ""
            pieces = _PIECE.findall(m.group("first") + s1.replace("여", "").strip() + m.group("rest"))
            value, step = Decimal(0), Decimal(1)
            for num, scale in pieces:
                k = Decimal(SCALES.get(scale, 1))
                value += Decimal(num.replace(",", "")) * k
                step = k * Decimal(1).scaleb(-len(num.partition(".")[2]))
            english = (m.group("en") or m.group("letter") or "").strip(" .").lower()
            if english:
                k = Decimal(SCALES.get(english) or _LETTERS[english])
                value, step = value * k, step * k
            digits = line[m.start("first"):m.end()]
            unit = m.group("unit") or m.group("cur")
            if m.group("unit"):
                digits = line[m.start("first"):m.start("unit")]
                unit = "배" if unit.lower() == "x" else unit
            turns = (unit == "회" and value == value.to_integral_value()  # 횟수. 회전율만 크기로 본다
                     and "회전" not in before and not re.match(r"\s?회전", after))
            unit = None if turns else unit
            # 통화 바로 뒤에 모르는 글자가 붙었다($1.2Z, $1.2 Z): 배수일 수 있어 단위를 확인하지 못한 것으로 둔다
            unknown = unit == m.group("cur") and unit is not None and not english and re.match(r"[A-Za-z]|\s[B-Z](?![A-Za-z&])", after) is not None
            in_table = scaled.units(None, after) if scaled and is_row and not english else table_units if is_row else ()
            if unknown or turns:
                units = ()
            elif scaled and is_row and unit and not m.group("unit") and not english:
                units = scaled.units(parse_unit(unit)[0], after)
            elif unit:
                units = (parse_unit(unit),)
            elif row := re.findall(r"\(([^()\d]{1,12})\)", before):
                units = tuple(u for u in [parse_unit(row[-1])] if u and (u[0] in MONEY | RATES or u[1] != 1 or u[0] in (
                    "척", "대", "주", "명", "톤", "개"))) or in_table
            else:
                units = in_table
            s, e = offset + start, offset + m.end()
            prev = before[-1:]
            # 크기를 재는 단위나 배수가 붙어 있으면 앞뒤 글자가 무엇이든 수치다. 세는 단위는 'KF-21 대당' 처럼 우연히 올 수 있다
            sized = bool(m.group("cur") or m.group("s1") or english) or (
                bool(unit) and unit not in COUNTERS | {"척", "시간"} and not line[m.start("unit") - 1].isspace())
            first = (offset + m.start("first"), offset + m.end("first"))
            label = (any(a <= s < b and not (sized and (a, b) == first) for a, b in dates)  # '2012.5억원' 은 날짜가 아니다
                     or _ORDINAL.search(before) is not None or not unit and _ARTICLE.search(before) is not None or turns
                     or not sized and (prev in "'’" and prev != "" or re.search(r"[A-Za-z]-?$", before) is not None)
                     or not unit and (bool(_LABEL_AFTER.match(after)) or re.match(r"[A-Za-z]", after) is not None)
                     or not unit and re.fullmatch(r"(19|20)\d\d", m.group(0).strip()) is not None and not is_row)
            negative = (re.search(r"(?:^|[\s|(])[-−–]\s?$", before) is not None or re.search(r"△\s?$", before) is not None
                        or re.search(r"(?:^|\|)\s*\(\s?$", before) is not None
                        and re.match(r"\s?\)\s*(?:\||$)", after) is not None)
            bare.append((len(out), m.start(), m.end(), bool(m.group("cur")) and not (english or s1 or m.group("unit") or in_table)))
            out.append(Number(s, e, text[s:e].strip(), digits.strip(), -value if negative else value, step, units,
                              bool(label), prev == "▲", "여" in s1 or m.group("more") is not None, is_row and _PER_SHARE.search(line) is not None))
        # 범위의 앞 금액에는 배수를 적지 않는다('$1.2-$1.5 billion'). 뒤에 배수가 있으면 앞의 단위는 확인하지 못한 것이다
        shared = False
        for (low, _, end, plain), (high, start, _, _) in reversed(list(zip(bare, bare[1:]))):
            joined = _RANGE.fullmatch(line[end:start]) is not None or end == start
            shared = joined and (shared or _has_scale(out[high]))
            if plain and shared:
                out[low] = replace(out[low], units=())
        offset += len(line)
    return out


def _has_scale(n: Number) -> bool:
    return re.search(r"(?:trillion|billion|million|thousand|\d\s?-?(?:tn|bn|mn|mm|bil|bln|mil|mln|[tbmk])\.?)$", n.text, re.I) is not None


ROUNDING_LIMIT = Decimal("0.25")


def _last_place(n: Number) -> Decimal:
    """0 이 아닌 마지막 자리의 크기: 1,200억 → 100억."""
    whole = re.findall(_NUM, n.digits)[-1].replace(",", "")
    return n.step if "." in whole else n.step * 10 ** (len(whole) - len(whole.rstrip("0")))


def _close(said: Number, value: Decimal, k: Decimal, about: bool, bound: str = "") -> bool:
    """보고서에 적은 수치가 근거의 값을 반올림하거나 버리거나 어림한 것인지. 부호는 보지 않는다. k 는 보고서 수치의 단위에 붙은 배수다.

    한 자리 정수는 바르게 반올림해도 값이 배까지 달라질 수 있어('1조원' ← 5,000억원) ROUNDING_LIMIT 를 넘으면 다른 값으로 본다.
    about(약, 가까이, 넘게, 여 …)이면 0 이 아닌 마지막 자리 안의 차이까지 받아들인다('약 7,000억원' ← 6,722억원).
    bound 가 up(넘는다)이나 down(미만)이면 기준의 그쪽에 있는 값도 받아들인다."""
    a, b, step = abs(said.value * k), abs(value), said.step * k
    if a and b and (bound == "up" and a <= b <= a * BOUND_LIMIT or bound == "down" and b <= a <= b * BOUND_LIMIT):
        return True
    diff = abs(a - b)
    figures = re.sub(r"\D", "", said.digits).lstrip("0")
    if diff <= step / 2 and ("." in said.digits or diff <= b * ROUNDING_LIMIT) or len(figures) >= 3 and 0 <= b - a < step:
        return True
    if about and diff < _last_place(said) * k and diff <= b * ROUNDING_LIMIT:
        return True
    return len(figures) >= 3 and figures.endswith("0") and diff <= b * Decimal("0.005")  # 6,722억 → 6,700억


def unsupported(sentence: str, sources: list[tuple[str, tuple]]) -> list[str]:
    """문장의 수치 중 근거에서 찾지 못한 것. sources 는 (원자료 글, 코드가 읽어 둔 Value 들).

    애매하면 찾은 것으로 본다. 기간·순번·건수와 _trivial 의 수는 아예 보지 않는다."""
    sentence = re.sub(r"(?<![가-힣])(두|세|네|다섯)\s?배(?!당|터|경|우|송)", lambda m: _KOREAN_TIMES[m.group(1)] + "배", sentence)
    said = [n for n in find_numbers(sentence) if not n.label and not _trivial(n)]
    if not said:
        return []
    written = [n for text, _ in sources for n in find_numbers(text)]
    values = [v for _, vs in sources for v in vs]

    def about(n: Number) -> bool:
        return (n.more or _ABOUT_BEFORE.search(sentence[:n.start]) is not None
                or _ABOUT_AFTER.match(sentence[n.end:]) is not None)

    def bound(n: Number) -> str:
        m = _BOUND_AFTER.match(sentence[n.end:]) or _BOUND_BEFORE.search(sentence[:n.start])
        return "" if m is None else "up" if m["up"] else "down"
    return [n.text for n in said if not _supported(n, written, values, about(n), bound(n))]


def _trivial(n: Number) -> bool:
    """크기가 아닐 때가 많은 정수: 단위 없는 세 자리 이하(S&P 500, ASC 606), 작은 개수, '100대 기업'·'30대 고객', 이틀 사흘의 시간."""
    if n.value != n.value.to_integral_value():
        return False
    unit, size = n.units[0][0] if n.units else None, abs(n.value)
    return (size < 1000 if unit is None else unit in COUNTERS and size <= SMALL_COUNT
            or unit == "대" and size <= 1000 and size % 10 == 0 or unit == "시간" and size <= 100)


def _supported(n: Number, written: list[Number], values: list, about: bool, bound: str = "") -> bool:
    unit, scale = n.units[0] if n.units else (None, Decimal(1))

    def same_unit(other: str) -> bool:  # 회전율은 계산 도구가 '배' 로 낸다. 거꾸로는 횟수(회)가 배수의 근거가 되므로 안 된다
        return (unit is None or other == unit or unit in MONEY and other.startswith(unit + "/")
                or (unit, other) == ("회", "배"))

    def figures(x: Number) -> Decimal:  # 배수와 단위를 뺀 숫자
        return Decimal("".join(re.findall(r"[\d.]", x.digits)).strip(".") or 0)

    def same(other: str, value: Decimal) -> bool:
        if same_unit(other) and _close(n, value, scale, about, bound):
            return True
        # '1.2배' ← 120%, '두 배로 늘었다' ← 증가율 98%
        return unit == "배" and other == "%" and any(_close(n, x, scale, about, bound) for x in (value / 100, 1 + value / 100))

    if any(same(v.unit, v.number) for v in values):
        return True
    for w in written:
        if w.label:  # 건수나 날짜. 개수를 달리 쓴 것만 견준다(12개 계열사 ← 12곳)
            if unit in COUNTERS and n.value == w.value:
                return True
        elif any(same(u, w.value * k) for u, k in w.units):
            return True
        elif not (w.units and unit) and (figures(n) == figures(w) or unit not in MONEY | RATES and _close(n, w.value, scale, about)):
            return True  # 한쪽의 단위를 읽지 못했다
        elif unit in ("%", "%p") and not w.per_share and "." in w.digits and w.text == w.digits and figures(n) == figures(w):
            return True  # 금액 표 안의 비율 칸('% of Total | 24.6'). 단위는 표 제목에서 온 것이라 믿을 수 없다
    return False

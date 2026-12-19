"""답안 글에서 '정답:' 줄을 읽어 기간·단위·값을 규칙으로 채점한다(LLM 없음).

문항 하나의 칸(slot)이 모두 맞아야 정답이다. 사유 코드
- ok         맞음
- no_answer  '정답:' 줄이 없거나 '확인 못 함'처럼 값이 없다
- format     줄은 있지만 값을 읽을 수 없다
- conflict   같은 기간에 다른 값을 둘 이상 적었다
- period     물은 기간의 답이 없다(누적·분기·연간·시점을 구분한다)
- unit       단위가 없거나 종류가 다르다(억원·백만원 같은 배수와 bp·%p 는 환산한다)
- value      허용 오차를 벗어난다
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from decimal import Decimal

REASONS = ("no_answer", "format", "conflict", "period", "unit", "value")

_SCALES = {"조": 10**12, "천억": 10**11, "백억": 10**10, "십억": 10**9, "억": 10**8, "천만": 10**7,
           "백만": 10**6, "십만": 10**5, "만": 10**4, "천": 10**3}
_NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_SCALE = "|".join(_SCALES)
_UNITS = {"원": "원", "주": "주", "%": "%", "퍼센트": "%", "%p": "%p", "퍼센트포인트": "%p", "bp": "bp", "bps": "bp",
          "회": "회", "배": "회", "달러": "외화", "usd": "외화", "엔": "외화", "유로": "외화", "위안": "외화"}
_UNIT = "|".join(sorted(map(re.escape, _UNITS), key=len, reverse=True))
_VALUE = re.compile(rf"(?:약\s*)?(?P<sign>[-+−–△])?\s*₩?\s*(?P<body>{_NUM}\s*(?:{_SCALE})?(?:\s*{_NUM}\s*(?:{_SCALE}))*"
                    rf"(?:\s+{_NUM}(?=\s*(?:{_UNIT})))?)\s*(?P<unit>{_UNIT})?", re.I)
_REFUSAL = re.compile(r"확인|없음|없다|불가|모름|알 수 없|n/a", re.I)
_SEGMENT = re.compile(rf"({_NUM})\s*({_SCALE})?")


@dataclass(frozen=True)
class Value:
    number: Decimal
    unit: str       # "" = 안 적음
    scaled: bool    # 억·만 같은 배수를 적었다


@dataclass(frozen=True)
class Grade:
    id: str
    correct: bool
    reason: str               # ok 또는 첫 번째로 틀린 칸의 사유
    slots: tuple[dict, ...]   # 칸마다 period, expected, answered, unit, reason


def parse_value(text: str) -> Value | None:
    """'1조 2,345억원', '-0.5%', '123,456백만원' 같은 값 하나. 값 말고 다른 말이 붙으면 None."""
    text = re.sub(r"\[[^\]]*\]", " ", text).strip()
    m = _VALUE.match(text)
    if not m:
        return None
    rest = text[m.end():]
    if re.search(rf"\([^)]*{_NUM}\s*(?:{_SCALE}|{_UNIT})", rest, re.I):
        return None   # 괄호 안에 다른 값을 또 적었다
    rest = re.sub(r"\([^)]*\)", " ", rest).strip()
    if rest and not re.match(r"(?:입니다|이다|임)?\s*(?:\.(?:\s|$)|$)", rest):
        return None
    total, last = Decimal(0), None
    for number, scale in _SEGMENT.findall(m["body"]):
        size = _SCALES.get(scale, 1)
        if last is not None and size >= last:
            return None
        total, last = total + Decimal(number.replace(",", "")) * size, size
    unit = _UNITS[m["unit"].lower()] if m["unit"] else ""
    if unit == "%p":
        total, unit = total * 100, "bp"
    if m["sign"] in ("-", "−", "–", "△"):
        total = -total
    return Value(total, unit, any(s for _, s in _SEGMENT.findall(m["body"])))


def _span(text: str) -> str | None:
    """'2025.01.01~2025.12.31' → '2025', '2026.07.01~2026.09.30' → '2026Q3'. 분기에 맞지 않으면 None."""
    day = r"(20\d\d)[.\-/년](\d{1,2})[.\-/월](\d{1,2})[.일]?"
    m = re.fullmatch(rf"{day}[~–-]{day}", text)
    if not m or m[1] != m[4] or int(m[3]) != 1 or int(m[6]) != {3: 31, 6: 30, 9: 30, 12: 31}.get(int(m[5])):
        return None
    start, end = (int(m[2]) + 2) // 3, int(m[5]) // 3
    if int(m[2]) not in (1, int(m[5]) - 2):
        return None
    return m[1] if (start, end) == (1, 4) else f"{m[1]}Q{end}" if start == end else f"{m[1]}Q{start}-Q{end}"


def parse_period(text: str) -> str | None:
    """기간 표기 → '2025', '2026Q3', '2026Q1-Q3'(누적), '2025-12-31', '2023-2025'. 하나로 정할 수 없으면 None.

    기간 뒤의 괄호가 회차(제57기)와 같은 기간의 날짜뿐이면 설명으로 보고 뺀다. 날짜가 기간과 어긋나면 None."""
    if m := re.fullmatch(r"(.*\S)\s*\(([^()]*)\)\s*", text):
        notes = [re.sub(r"\s", "", x) for x in re.split(r"[,，]", m[2])]
        spans = [x for x in notes if re.match(r"20\d\d\D\d{1,2}\D\d{1,2}.*[~–-]20\d\d", x)]
        if all(x in spans or re.fullmatch(r"제\d+기", x) for x in notes):
            period = parse_period(m[1])
            return period if all(_span(x) == period for x in spans) else None
    s = re.sub(r"\s", "", text)
    if m := re.search(r"(20\d\d)(?:년|년도)?(?:말)?(?:~|-|–|→|에서|대비)(20\d\d)(?!\d)", s):
        return f"{m[1]}-{m[2]}" if len(set(re.findall(r"20\d\d", s))) == 2 else None
    if m := re.search(r"(20)(\d\d)년?[~–-](\d\d)년", s):   # 2023~25년
        return f"{m[1]}{m[2]}-{m[1]}{m[3]}"
    if len(set(re.findall(r"20\d\d", s))) != 1:
        return None
    if m := re.search(r"(20\d\d)(?:년|[.\-/])(\d{1,2})(?:월|[.\-/])(\d{1,2})(?:일|\D|$)", s):
        if not re.match(r"[~\-]", s[m.end(2):]) or "월" not in s[m.end(2):]:
            return f"{m[1]}-{int(m[2]):02}-{int(m[3]):02}"
    year = re.search(r"20\d\d", s)[0]
    if re.search(r"20\d\d년?(?:도)?(?:12월|\.12\.?)?(?:연|기)?말", s):
        return f"{year}-12-31"
    quarter = re.search(r"(?<!\d)([1-4])(?:분기|Q(?!\d))|Q([1-4])", s, re.I)
    months = re.search(r"(?<!\d)(\d{1,2})월?[~\-–](\d{1,2})월", s)
    if months:
        a, b = int(months[1]), int(months[2])
        if (a, b) == (1, 12):
            return year
        if b % 3 or a not in (1, b - 2):
            return None
        if quarter and int(quarter[1] or quarter[2]) != b // 3:
            return None
        start, end = (a + 2) // 3, b // 3
    elif quarter:
        end = int(quarter[1] or quarter[2])
        start = 1 if "누적" in s else end
    elif "반기" in s:
        if "상반기" not in s and "누적" not in s:
            return None
        start, end = 1, 2
    else:
        return year if not re.search(r"\d", s.replace(year, "", 1)) else None
    if (start, end) == (1, 4):
        return year
    return f"{year}Q{end}" if start == end else f"{year}Q{start}-Q{end}"


def _items(text: str) -> list[str] | None:
    """모든 '정답:' 줄의 항목. 줄이 없으면 None."""
    lines = re.sub(r"[*`]", "", text).replace("＝", "=").splitlines()
    found, out = False, []
    for i, line in enumerate(lines):
        m = re.search(r"정답\s*[:：]\s*(.*)", line)
        if not m:
            continue
        found = True
        chunk = [m[1]]
        for more in lines[i + 1:]:   # 기간마다 줄을 바꿔 적은 경우
            if not re.match(r"[-•\s]*20\d\d[^=]*=", more):
                break
            chunk.append(re.sub(r"^[-•\s]+", "", more))
        for c in chunk:
            out += [p.strip() for p in re.split(r"[;；]|,(?:\s+(?=20\d\d)|(?=20\d\d[^=,;]*=))(?![^(]*\))", c) if p.strip()]
    return out if found else None


def _split(item: str) -> tuple[str | None, Value | None]:
    """항목 하나 → (기간, 값). '=' 가 없으면 ':' 이나 빈칸에서 나눠 본다."""
    cuts = [m.start() for m in re.finditer("=", item)] or [m.start() for m in re.finditer(r"[:：\s]", item)]
    for i in cuts:
        left, right = item[:i], item[i + 1:]
        value = parse_value(right)
        if value is not None and (period := parse_period(left)):
            return period, value
    if "=" in item:
        left, right = item.split("=", 1)
        return parse_period(left), parse_value(right)
    return None, parse_value(item)


def _judge(slot: dict, answers: list[Value]) -> tuple[str, Value]:
    value = answers[0]
    if any((v.number, v.unit) != (value.number, value.unit) for v in answers):
        return "conflict", value
    if value.unit != slot["unit"] and not (not value.unit and value.scaled and slot["unit"] in ("원", "주")):
        return "unit", value
    ok = abs(value.number - Decimal(slot["value"])) <= Decimal(slot["tolerance"])
    return ("ok" if ok else "value"), value


def grade(gold: dict, answer: str | None) -> Grade:
    """정답 한 건과 답안 글 하나. 실패한 실행은 answer 를 None 이나 빈 글로 넘기면 no_answer 가 된다."""
    items = _items(answer or "")
    parsed = [_split(i) for i in items or []]
    if not items or (all(v is None for _, v in parsed) and any(_REFUSAL.search(i) for i in items)):
        missing = "no_answer"
    elif any(v is None for _, v in parsed):
        missing = "format"
    else:
        missing = "period"
    rows = []
    for slot in gold["slots"]:
        answers = [v for period, v in parsed if period == slot["period"]]
        reason, value = _judge(slot, answers) if answers and None not in answers else (missing, None)
        rows.append({"period": slot["period"], "expected": slot["value"], "unit": slot["unit"],
                     "answered": str(value.number) + value.unit if value else None, "reason": reason})
    first = next((r["reason"] for r in rows if r["reason"] != "ok"), "ok")
    return Grade(gold["id"], first == "ok", first, tuple(rows))


def grade_all(golds: list[dict], answers: dict[str, str | None]) -> list[Grade]:
    """모든 문항. 답안에 없는 문항은 오답(no_answer)이고, 모르는 문항 ID 는 오류다."""
    unknown = sorted(set(answers) - {g["id"] for g in golds})
    if unknown:
        raise ValueError(f"문항에 없는 ID: {', '.join(unknown[:5])}")
    return [grade(g, answers.get(g["id"])) for g in golds]


def summarize(questions: list[dict], grades: list[Grade]) -> dict:
    types = {q["id"]: q["type"] for q in questions}
    by_type: dict[str, dict] = {}
    reasons = dict.fromkeys(("ok", *REASONS), 0)
    for g in grades:
        t = by_type.setdefault(types[g.id], {"total": 0, "correct": 0})
        t["total"] += 1
        t["correct"] += g.correct
        reasons[g.reason] += 1
    correct = sum(g.correct for g in grades)
    return {"total": len(grades), "correct": correct, "accuracy": correct / len(grades) if grades else None,
            "by_type": by_type, "reasons": reasons, "results": [asdict(g) for g in grades]}

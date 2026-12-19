"""계산 도구: 정해진 사칙연산, 평균, 증감률, 비율, 연평균 성장률만 한다. 식이나 코드는 받지 않는다.

입력은 이번 실행이 기록한 근거에서만 온다. 모델은 값을 적는 대신 '어느 근거의 어느 값'을 가리키고, 값과 단위는 코드가
근거에서 읽는다. 한국·미국 자료에 함께 쓰므로 자료 종류에 의존하지 않는다.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal, localcontext
from typing import Literal

from anthropic import beta_tool
from pydantic import BaseModel, ConfigDict, Field

from .numbers import MONEY, find_numbers, parse_unit
from .types import Evidence, ToolContext, ToolError, Value

CALCULATION = "계산"
MAX_INPUTS = 12
MAX_QUOTE = 300
MAX_YEARS = 50
GUIDE = ("- 계산(calculate): 증감률, 비율, 합계, 차이, 평균, 연평균 성장률은 직접 계산하지 말고 반드시 이 도구로 구합니다. "
         "결과의 evidence_id 를 메모에 붙입니다.")


class CalcInput(BaseModel):
    """계산에 넣을 값 하나. key 로 고르거나, quote 와 number 로 본문의 수치를 가리킨다."""
    model_config = ConfigDict(extra="forbid")
    evidence_id: str = Field(description="값이 있는 근거의 evidence_id")
    key: str = Field("", description="재무제표나 계산 결과의 값 이름(예: 당기, 전기, 당기누적, 값). 본문의 수치면 비웁니다")
    quote: str = Field("", description="본문에서 그대로 옮긴 글. 수치와 그 이름이 함께 들어가게 합니다(표라면 그 행)")
    number: str = Field("", description="quote 안에서 쓸 수치를 적힌 그대로(예: 280,305 또는 1조 2,345억원)")
    unit: str = Field("", description="표의 단위가 여럿일 때 그중 무엇인지(예: 억원). 하나뿐이면 비웁니다")


def _squash(text: str) -> str:
    return re.sub(r"[^\S\n]+", " ", text).strip()


def resolve(x: CalcInput, evidence: Evidence | None) -> Value:
    """입력이 가리키는 값을 근거에서 읽는다. 근거에 없으면 ToolError."""
    if evidence is None:
        raise ToolError(f"없는 근거입니다: {x.evidence_id}. 조회한 자료의 evidence_id 만 쓸 수 있습니다.")
    if x.key:
        if hit := next((v for v in evidence.values if v.key == x.key), None):
            return hit
        raise ToolError(f"{evidence.id} 에 '{x.key}' 값이 없습니다. 고를 수 있는 값: {', '.join(v.key for v in evidence.values) or '없음(quote 사용)'}")
    if not evidence.quotable:
        raise ToolError(f"{evidence.id} 의 글은 원자료가 아니라 인용할 수 없습니다. key 로 고르세요: {', '.join(v.key for v in evidence.values)}")
    quote, number = _squash(x.quote), _squash(x.number)
    if not quote or not number:
        raise ToolError("key 또는 quote 와 number 를 함께 주세요.")
    if len(quote) > MAX_QUOTE:
        raise ToolError(f"quote 는 {MAX_QUOTE}자까지입니다.")
    name = quote
    for n in reversed(find_numbers(quote)):
        name = name[:n.start] + name[n.end:]
    if len(re.findall(r"[가-힣A-Za-z]", name)) < 2:
        raise ToolError("quote 에 수치의 이름이 함께 들어가야 합니다(표라면 그 행을 옮기세요).")
    text = _squash(f"{evidence.title}\n{evidence.content}")
    spots = [m.start() for m in re.finditer(re.escape(quote), text)]
    if not spots:
        raise ToolError(f"{evidence.id} 의 본문에 없는 글입니다: {quote[:80]}")
    inside = [n for n in find_numbers(text) if not n.label and any(s <= n.start and n.end <= s + len(quote) for s in spots)]
    wanted = {re.sub(r"\s", "", number), re.sub(r"[\s()$]", "", number)}  # 표의 (10,069) 는 괄호째 적어도 받는다
    hits = [n for n in inside if wanted & {re.sub(r"\s", "", n.text), re.sub(r"\s", "", n.digits)}]
    if not hits:
        raise ToolError(f"quote 안에 '{number}' 라는 수치가 없습니다. 있는 수치: {', '.join(n.text for n in inside[:15]) or '없음'}")
    if any(n.unclear_sign for n in hits):
        raise ToolError("▲ 가 붙은 수치는 증가인지 감소인지 확인할 수 없어 쓰지 않습니다.")
    if any(n.more for n in hits):
        raise ToolError("'여' 를 붙여 어림한 수치라 계산에 쓰지 않습니다.")
    found = set()
    for n in hits:
        units = n.units
        if not units:
            raise ToolError(f"'{n.text}' 의 단위를 근거에서 확인할 수 없어 계산하지 않습니다.")
        if x.unit:
            units = _pick_unit(x.unit, units)
            if not units:
                raise ToolError(f"단위가 근거와 다릅니다: {x.unit}. 근거의 단위: {_units(n.units)}")
        if len(units) > 1:
            raise ToolError(f"단위가 여럿입니다. unit 으로 고르세요: {_units(units)}")
        found.add((n.value * units[0][1], units[0][0]))
    if len(found) > 1:
        raise ToolError("같은 글이 여러 곳에 있고 값이 다릅니다. quote 를 더 길게 옮기세요.")
    (amount, unit), = found
    return Value("", f"{amount:f}", unit, quote)


def _pick_unit(text: str, units: tuple) -> tuple:
    """고른 단위. 오류 문구가 보여 준 표기(1,000,000×달러)도 받고, 배수 없이 '달러' 라고만 해도 후보가 하나면 받는다."""
    shown, want = re.sub(r"\s", "", text), parse_unit(text)
    if hit := tuple(u for u in units if u == want or _units((u,)) == shown):
        return hit
    same = tuple(u for u in units if want and want[1] == 1 and u[0] == want[0])
    return same if len(same) == 1 else ()


def _units(units: tuple) -> str:
    return ", ".join(f"{k.normalize():,f}×{u}" if k != 1 else u for u, k in units)


def show(value: Decimal, unit: str) -> str:
    """읽기 좋은 값: 금액은 정수까지, 나머지는 소수 둘째 자리까지(1 보다 작으면 유효숫자 넷)."""
    if value == value.to_integral_value():
        text = f"{value:,.0f}"
    elif abs(value) >= 1:
        text = f"{value:,.0f}" if unit in MONEY and abs(value) >= 1000 else f"{value:,.2f}"
    else:
        text = f"{value.quantize(Decimal(1).scaleb(value.adjusted() - 3)):f}"
    return text + unit


def _same_unit(vs: list[Value]) -> str:
    if len({v.unit for v in vs}) > 1:
        raise ToolError(f"단위가 서로 다릅니다: {', '.join(v.unit for v in vs)}")
    return vs[0].unit


def _multiply(a: Value, b: Value) -> tuple[Decimal, str]:
    for x, y in ((a, b), (b, a)):
        if y.unit in ("%", "배"):
            return x.number * y.number / (100 if y.unit == "%" else 1), x.unit
        top, _, per = x.unit.partition("/")
        if per and per == y.unit:  # 원/주 × 주 → 원
            return x.number * y.number, top
    raise ToolError(f"이 단위끼리는 곱하지 않습니다: {a.unit} × {b.unit}")


def _divide(a: Value, b: Value) -> tuple[Decimal, str]:
    if b.number == 0:
        raise ToolError("0 으로 나눌 수 없습니다.")
    if a.unit == b.unit:
        return a.number / b.number, "배"
    if b.unit in ("%", "배"):
        return a.number / b.number * (100 if b.unit == "%" else 1), a.unit
    if b.unit in MONEY or a.unit in ("%", "%p", "배") or "/" in a.unit + b.unit or b.unit == "%p":
        raise ToolError(f"단위가 맞지 않아 나눌 수 없습니다: {a.unit} ÷ {b.unit}")
    return a.number / b.number, f"{a.unit}/{b.unit}"


def _index(v: Value) -> int | None:
    return v.year * 4 + v.quarter if v.year and v.quarter else None


def _before_after(vs: list[Value], name: str) -> None:
    """증감을 잴 수 있는 두 값인지: 단위, 기준값의 부호, 기간의 길이와 순서."""
    old, new = vs
    if _same_unit(vs) in ("%", "%p") and name == "증감률":
        raise ToolError("% 값의 변화는 빼기로 구해 %p 로 씁니다.")
    if old.number == 0:
        raise ToolError(f"기준값이 0 이라 {name}을 구할 수 없습니다.")
    if old.number < 0:
        raise ToolError(f"기준값이 음수라 {name}에 뜻이 없습니다. 두 값과 차이를 그대로 쓰세요.")
    if old.span and new.span and old.span != new.span:
        raise ToolError(f"기간의 길이가 다릅니다: {old.span}, {new.span}")
    if _index(old) and _index(new) and _index(old) >= _index(new):
        raise ToolError("inputs 는 [이전 값, 이후 값] 순서입니다. 기간이 거꾸로이거나 같습니다.")


def compute(operation: str, vs: list[Value], years: int = 0) -> tuple[Decimal, str, str, str]:
    """(결과, 단위, 식, 덧붙일 말). 계산할 수 없으면 ToolError."""
    if operation in ("더하기", "평균"):
        if not 2 <= len(vs) <= MAX_INPUTS:
            raise ToolError(f"{operation}은(는) 값 2~{MAX_INPUTS}개를 받습니다.")
    elif len(vs) != 2:
        raise ToolError(f"{operation}은(는) 값 2개를 받습니다.")
    if years and operation != "연평균성장률":
        raise ToolError("years 는 연평균성장률에만 씁니다.")
    if len({v.scope for v in vs if v.scope}) > 1:
        raise ToolError("연결과 별도 재무제표의 값은 함께 계산할 수 없습니다.")
    shown = [show(v.number, v.unit) for v in vs]
    a, b = vs[0], vs[1]
    if operation == "더하기":
        return sum((v.number for v in vs), Decimal(0)), _same_unit(vs), " + ".join(shown), ""
    if operation == "평균":
        return sum((v.number for v in vs), Decimal(0)) / len(vs), _same_unit(vs), f"({' + '.join(shown)}) ÷ {len(vs)}", ""
    if operation == "빼기":
        unit = _same_unit(vs)
        return a.number - b.number, "%p" if unit == "%" else unit, " - ".join(shown), ""
    if operation == "곱하기":
        return *_multiply(a, b), " × ".join(shown), ""
    if operation == "나누기":
        return *_divide(a, b), " ÷ ".join(shown), ""
    if operation == "비율":
        _same_unit(vs)
        if b.number <= 0:
            raise ToolError("분모가 0 이라 비율을 구할 수 없습니다." if b.number == 0 else "분모가 음수라 비율에 뜻이 없습니다.")
        flows = {v.span for v in vs if v.span and v.span != "시점"}
        if len(flows) > 1:
            raise ToolError(f"기간의 길이가 다릅니다: {', '.join(sorted(flows))}")
        return a.number / b.number * 100, "%", f"{shown[0]} ÷ {shown[1]} × 100", ""
    if operation == "증감률":
        _before_after(vs, "증감률")
        note = "이후 값이 음수입니다(적자 전환 등)." if b.number < 0 else ""
        return (b.number - a.number) / a.number * 100, "%", f"({shown[1]} - {shown[0]}) ÷ {shown[0]} × 100", note
    if operation == "연평균성장률":
        _before_after(vs, "연평균 성장률")
        if b.number <= 0:
            raise ToolError("이후 값이 0 이하라 연평균 성장률을 구할 수 없습니다.")
        note = ""
        if _index(a) and _index(b):
            gap = _index(b) - _index(a)
            if gap % 4 or years and years != gap // 4:
                raise ToolError(f"두 값의 간격은 {gap / 4:g}년입니다. 간격이 정수인 값을 고르고 years 는 비우세요.")
            years = gap // 4
        elif not 1 <= years <= MAX_YEARS:
            raise ToolError(f"두 값의 기간을 근거에서 알 수 없습니다. years 에 햇수(1~{MAX_YEARS})를 주세요.")
        else:
            note = f"햇수 {years}년은 근거에서 확인한 값이 아니라 조사 에이전트가 정한 값입니다."
        return ((b.number / a.number) ** (Decimal(1) / years) - 1) * 100, "%", \
            f"(({shown[1]} ÷ {shown[0]})^(1/{years}) - 1) × 100", note
    raise ToolError(f"없는 계산: {operation}")


def build(ctx: ToolContext) -> list:
    @beta_tool
    def calculate(operation: Literal["더하기", "빼기", "곱하기", "나누기", "평균", "증감률", "비율", "연평균성장률"],
                  inputs: list[CalcInput], years: int = 0) -> str:
        """근거에 있는 값으로 계산합니다. 값을 직접 적지 않고 어느 근거의 어느 값인지 가리킵니다.

        Args:
            operation: 계산 종류. 비율은 앞 값이 뒤 값의 몇 %인지이고, 평균은 값 2~12개의 단순평균입니다. 계산 결과도 다시 입력으로 쓸 수 있습니다.
            inputs: 쓸 값. 빼기는 [앞, 뒤], 나누기와 비율은 [분자, 분모], 증감률과 연평균성장률은 [이전 값, 이후 값] 순서입니다.
            years: 연평균성장률의 햇수. 재무제표 값이면 코드가 알아내므로 비웁니다.
        """
        if len(inputs) > MAX_INPUTS:
            raise ToolError(f"값은 {MAX_INPUTS}개까지입니다.")
        sources = [ctx.evidence.get(x.evidence_id) for x in inputs]
        vs = [resolve(x, e) for x, e in zip(inputs, sources)]
        with localcontext() as c:
            c.prec = 50
            amount, unit, formula, note = compute(operation, vs, years)
            text = show(amount, unit)
            stored = f"{amount.quantize(Decimal('1e-10')) if amount != amount.to_integral_value() else amount:f}"
        shared = {f: getattr(vs[0], f) if len({getattr(v, f) for v in vs}) == 1 else d
                  for f, d in (("year", None), ("quarter", None), ("span", ""), ("scope", ""))}
        if not (shared["year"] and shared["quarter"]):
            shared.update(year=None, quarter=None, span="")
        result = Value("값", stored, unit, f"{operation} 결과", **shared)
        used = tuple(Value(f"입력{i}", v.amount, v.unit, v.label, v.year, v.quarter, v.span, v.scope)
                     for i, v in enumerate(vs, 1))
        lines = [f"{formula} = {text}"] + [f"입력{i} [{e.id}] {v.label}: {show(v.number, v.unit)}"
                                           for i, (e, v) in enumerate(zip(sources, vs), 1)] + ([note] if note else [])
        ev = ctx.evidence.add(kind=CALCULATION, title=f"{operation} = {text}", date=max(e.date for e in sources), url="",
                              content="\n".join(lines), values=(result, *used),
                              inputs=tuple(dict.fromkeys(e.id for e in sources)), quotable=False)
        return json.dumps({"evidence_id": ev.id, "result": text, "formula": formula,
                           "inputs": [{"evidence_id": e.id, "label": v.label, "value": show(v.number, v.unit)}
                                      for e, v in zip(sources, vs)], **({"note": note} if note else {})}, ensure_ascii=False)

    return [calculate]

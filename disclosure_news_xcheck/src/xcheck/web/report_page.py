"""완성된 보고서 하나를 독립 HTML 문서로 그린다(스크립트와 외부 자원 없음). 가치평가, 뉴스 영향, 종합 분석이 같은 양식을 쓴다.

표지 → 목차 → 장과 절(여백 요지, 본문, 도표, 요약) → 부록(가정, 민감도, 출처, 용어). 사용자가 준 양식(report.css)을 따른다.
LLM 이 쓴 문장은 저장된 글에서만 오고, 표·그림·방법 설명은 모두 코드가 저장된 계산값으로 그린다. 새로 판단하지 않는다.
옛 보고서(문단 번호와 요지가 없는 글, drivers 가 없는 계산)도 그릴 수 있다.
"""
from __future__ import annotations

import html
import math
import re
from datetime import date
from pathlib import Path

from xcheck.research.types import INLINE_IDS, cited_ids
from xcheck.valuation.baseline import Baseline, Year
from xcheck.valuation.model import DEFAULTS, NAMES, YEARS, Assumptions, NoValue, drivers

CSS = (Path(__file__).parent / "static" / "report.css").read_text(encoding="utf-8")
CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"
CHOICE = {"pessimistic": "비관", "neutral": "중립", "optimistic": "낙관"}
KIND = {"valuation": "가치평가 보고서", "news": "뉴스 영향 보고서", "research": "종합 분석 보고서"}
PLAIN_PARAGRAPH = 3  # 문단 번호가 없는 옛 글은 세 문장씩 묶는다
CHECK_NOTE = "문장의 수치가 붙은 자료에 있는지는 코드로 맞춰 봤다. 문장의 뜻이 자료와 맞는지는 링크를 열어 확인해야 한다."
GLOSSARY = [("DCF", "미래 현금흐름을 할인해 기준일의 가치를 구하는 방법"),
            ("잉여현금흐름", "세후 영업이익에서 성장에 필요한 재투자를 뺀 현금. 빚과 자본을 댄 사람 모두의 몫이다"),
            ("계속가치", "예측 기간이 끝난 뒤에 생기는 현금흐름의 가치"),
            ("WACC", "자기자본비용과 세후 차입 이자율을 비중대로 평균한 할인율"),
            ("시장위험프리미엄", "주식 시장 전체에 투자할 때 무위험이자율보다 더 요구하는 수익률"),
            ("베타", "시장이 움직일 때 이 회사 주식이 얼마나 함께 움직이는지 나타내는 배수"),
            ("투하자본", "자본총계에 차입금·사채·리스부채를 더하고 영업 밖 자산을 뺀 금액"),
            ("영업 밖 자산", "현금, 금융자산, 관계기업 투자. 장부가로 더한다")]


def esc(x) -> str:
    return html.escape(str(x if x is not None else ""), quote=True)


def link(url: str | None, body: str) -> str:
    """body 는 이미 이스케이프한 HTML. http(s) 가 아니면 링크를 만들지 않는다."""
    ok = str(url or "").startswith(("https://", "http://"))
    return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{body}</a>' if ok else body


# ---------- 숫자 ----------

def n0(v: float) -> str:
    return f"{v:,.0f}".replace("-", "−") if round(v) else "0"


def pct(v: float | None, d: int = 1) -> str:
    return "—" if v is None else f"{v:.{d}f}%".replace("-", "−")


def plain(v: float) -> str:
    return f"{v:g}".replace("-", "−")


def per(v: float | None) -> str:
    return "계산 안 됨" if v is None else f"{n0(v)}원"


def won(v: float | None) -> str:
    """9조 6,710억원."""
    if v is None:
        return "—"
    sign, eok = "−" if v < 0 else "", round(abs(v) / 1e8)
    if not eok:
        return f"{sign}{abs(v) / 1e6:,.0f}백만원"
    jo, rest = divmod(eok, 10_000)
    return sign + " ".join(x for x in (f"{jo:,}조" if jo else "", f"{rest:,}억" if rest else "") if x) + "원"


class Unit:
    """표에 쓰는 금액 단위. 매출이 작은 회사는 백만원으로 적는다."""

    def __init__(self, revenue: float | None):
        self.size, self.name = (1e8, "억원") if (revenue or 0) >= 1e11 else (1e6, "백만원")

    def __call__(self, v: float | None) -> str:
        return "—" if v is None else n0(v / self.size)


# ---------- 조각 ----------

def table(head: list[str], rows: list[tuple], *, cls: str = "", left: tuple[int, ...] = (0,)) -> str:
    """rows 는 (줄의 종류 "" / "total" / "point", [칸의 HTML]). left 밖의 칸은 숫자로 보고 오른쪽에 맞춘다."""
    def num(i: int) -> str:
        return "" if i in left else ' class="num"'

    def cell(i: int, c: str) -> str:
        short = ' class="short"' if i in left and len(re.sub("<[^>]*>", "", c)) <= 7 else ""  # 짧은 말이 글자마다 끊기지 않게
        return f'<th scope="row"{short}>{c}</th>' if i == 0 else f"<td{num(i) or short}>{c}</td>"

    body = "".join(f'<tr{f" class={kind}" if kind else ""}>' + "".join(cell(i, c) for i, c in enumerate(cells)) + "</tr>" for kind, cells in rows)
    return (f'<div class="table-scroll" tabindex="0" role="region" aria-label="데이터 표"><table class="{cls}"><thead><tr>'
            + "".join(f'<th scope="col"{num(i)}>{h}</th>' for i, h in enumerate(head)) + f"</tr></thead><tbody>{body}</tbody></table></div>")


def figure(title: str, body: str, *, unit: str = "", notes: list[str] = ()) -> str:
    caption = f"<figcaption>{''.join(f'<p>{n}</p>' for n in notes)}</figcaption>" if notes else ""
    return (f'<figure class="figure"><div class="fig-head"><h4>{title}</h4>{f"<span class=unit>{unit}</span>" if unit else ""}</div>'
            f"{body}{caption}</figure>")


def callout(title: str, items: list[str], *, warn: bool = False) -> str:
    listed = f"<ul>{''.join(f'<li>{x}</li>' for x in items)}</ul>" if items else ""
    return f'<div class="callout{" warn" if warn else ""}"><h4>{title}</h4>{listed}</div>'


def essay(note: str, blocks: list[str]) -> str:
    """여백 요지 + 본문. blocks 는 <p> 나 <ul> 로 감싼 HTML."""
    return f'<div class="essay"><aside class="margin-note">{note}</aside><div class="copy">{"".join(blocks)}</div></div>' if blocks else ""


def p(*sentences: str) -> str:
    return f"<p>{' '.join(x for x in sentences if x)}</p>"


def ticks(low: float, high: float, count: int = 5) -> list[float]:
    """low 와 high 를 덮는 보기 좋은 눈금."""
    raw = ((high - low) or abs(high) or 1.0) / count
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw * 0.999)
    first, last = math.floor(low / step + 1e-9), math.ceil(high / step - 1e-9)
    return [i * step for i in range(first, max(last, first + 1) + 1)]


def bars(cells: list[dict], fmt, label: str, *, height: int = 190) -> str:
    """세로 막대. cell: label, base(시작 높이), top(끝 높이), cls, text(있으면 값을 적음), join(다음 막대로 잇는 높이)."""
    ends = [v for c in cells for v in (c["base"], c["top"])]
    bottom, peak = min(0.0, *ends), max(0.0, *ends)
    marks = ticks(bottom - (peak - bottom) * 0.13 if bottom < 0 else 0.0, peak * 1.08)  # 막대 끝에 값을 적을 자리를 둔다
    low, span = marks[0], marks[-1] - marks[0]

    def at(v: float) -> str:
        return f"{(v - low) / span * 100:.3f}%"

    out = []
    for c in cells:
        a, b = sorted((c["base"], c["top"]))
        neg = " neg" if c["base"] == 0 and c["top"] < 0 else ""
        value = f'<span class="value" style="--top:{at(b)}">{c["text"]}</span>' if c.get("text") else ""
        join = f'<span class="connector" style="--to:{at(c["join"])}"></span>' if c.get("join") is not None else ""
        out.append(f'<div class="barcell {c["cls"]}{neg}" style="--bottom:{at(a)};--height:{(b - a) / span * 100:.3f}%"><span class="bar"></span>{value}{join}</div>')
    grid = "".join(f'<span class="gridline{" zero" if abs(m) < 1e-9 else ""}" style="--y:{at(m)}"></span>' for m in marks)
    ys = "".join(f'<span style="--y:{at(m)}">{fmt(m)}</span>' for m in marks)
    xs = "".join("<span>" + c["label"] + "</span>" for c in cells)
    said = ", ".join(f"{re.sub('<[^>]*>', ' ', c['label'])} {c.get('text') or fmt(c['top'])}" for c in cells)
    return (f'<div class="chart-shell"><div class="chart-scroll"><div class="barplot" role="img" aria-label="{esc(label)}: {esc(said)}" style="--chart-height:{height}px;--cols:{len(cells)}">'
            f'<div class="plot-body"><div class="ylabels">{ys}</div><div class="plotframe">{grid}{"".join(out)}</div></div><div class="xlabels">{xs}</div></div></div></div>')


def span_chart(label: str, flags: list[tuple[str, float, str]], band: tuple[float, float], unit: str = "원") -> str:
    """가로 띠 위에 값을 놓는다. flags 는 (이름, 값, 색 이름) 두 개까지, band 는 범위의 양 끝."""
    values = [v for _, v, _ in flags] + list(band)
    marks = ticks(min(values), max(values), 6)
    low, span = marks[0], marks[-1] - marks[0]

    def at(v: float) -> float:
        return (v - low) / span * 100

    def shifts(xs: list[float], gap: float) -> list[int]:
        """글자가 겹치면 양옆으로, 끝에 붙으면 안쪽으로 민다(%)."""
        out = [12 if x < 7 else 88 if x > 93 else 50 for x in xs]
        if len(xs) == 2 and abs(xs[0] - xs[1]) < gap:
            first = 0 if xs[0] <= xs[1] else 1
            out[first], out[1 - first] = 95, 5
        return out

    spots = [at(v) for _, v, _ in flags]
    top = "".join(f'<span class="range-label flag {cls}" style="--x:{x:.3f}%;--shift:{s}%">{esc(name)}<strong>{n0(v)}{unit}</strong></span>'
                  for (name, v, cls), x, s in zip(flags, spots, shifts(spots, 22)))
    edge = [at(v) for v in band]
    ends = "".join(f'<span class="range-label end" style="--x:{x:.3f}%;--shift:{s}%"><strong>{n0(v)}{unit}</strong></span>' for v, x, s in zip(band, edge, shifts(edge, 16)))
    axis = "".join(f'<span class="range-tick" style="--x:{at(m):.3f}%">{n0(m)}</span>' for m in marks)
    said = ", ".join([f"{name} {n0(v)}{unit}" for name, v, _ in flags] + [f"범위 {n0(band[0])}에서 {n0(band[1])}{unit}"])
    return (f'<div class="chart-shell"><div class="range" role="img" aria-label="{esc(label)}: {esc(said)}" style="--low:{edge[0]:.3f}%;--high:{edge[1]:.3f}%">'
            f'<span class="range-axis"></span><span class="range-band"></span>{top}{ends}{axis}</div></div>')


def tornado(rows: list[dict], base: float) -> str:
    """가정 하나씩 움직였을 때의 변화(원). 0 을 가운데 두고 줄면 왼쪽, 늘면 오른쪽."""
    moves = [v - base for r in rows for v in (r["down"], r["up"]) if v is not None]
    marks = ticks(min(0.0, *moves), max(0.0, *moves), 5)
    low, span = marks[0], marks[-1] - marks[0]
    zero = -low / span * 100

    def bar(v: float | None) -> str:
        return "" if v is None else f'<i class="{"inc" if v >= base else "dec"}" style="--size:{abs(v - base) / span * 100:.3f}%"></i>'

    lines = "".join(f'<li class="sens-row"><span>{moved(r)}</span><span class="sens-track">{bar(r["down"])}{bar(r["up"])}</span>'
                    f"<span>{delta(r['down'], base)} / {delta(r['up'], base)}</span></li>" for r in rows)
    axis = "".join(f'<label style="--x:{(m - low) / span * 100:.3f}%">{signed(m)}</label>' for m in marks)
    return (f'<div class="chart-shell"><div class="chart-scroll"><div class="sens" style="--zero:{zero:.3f}%;--step:{100 / (len(marks) - 1):.4f}%"><ul class="sens-list">{lines}</ul>'
            f'<div class="sens-row sens-axis" aria-hidden="true"><span></span><span class="marks">{axis}</span><span></span></div></div></div></div>')


def moved(x: dict) -> str:
    """매출 성장률 해마다 ±2%p."""
    each = "해마다 " if x["step"].startswith("해마다 ") else ""
    return f"{esc(x['name'])} {each}±{esc(x['step'].removeprefix('해마다 '))}"


def signed(v: float) -> str:
    return ("+" if round(v) > 0 else "") + n0(v)


def delta(v: float | None, base: float) -> str:
    return "—" if v is None else signed(v - base)


# ---------- 출처와 글 ----------

class Book:
    """나온 차례대로 번호를 붙인 출처. 본문을 다 그린 뒤 table() 로 부록에 싣는다."""

    def __init__(self, evidence: list[dict] | None):
        self.by = {e["id"]: e for e in evidence or []}
        self.order: list[str] = []

    def number(self, id: str) -> int:
        if id not in self.order:
            self.order.append(id)
        return self.order.index(id) + 1

    def cites(self, ids: list[str]) -> str:
        refs = []
        for i in dict.fromkeys(ids):
            if e := self.by.get(i):
                n, url = self.number(i), str(e.get("url") or "")
                name = f'title="{esc(self.title(e))}" aria-label="출처 {n}: {esc(self.title(e))}"'
                refs.append(f'<a {name} href="{esc(url)}" target="_blank" rel="noopener noreferrer">{n}</a>' if url.startswith(("https://", "http://"))
                            else f'<a {name} href="#source-{n}">{n}</a>')
        return f"<sup>{','.join(refs)}</sup>" if refs else ""

    @staticmethod
    def title(e: dict) -> str:
        return re.sub(r"^\[날짜 확인 안 됨\]\s*", "", e.get("title") or "") or "(제목 없음)"

    def sentence(self, s: dict, *, tag: bool = True) -> str:
        """문장 하나. 글 속의 [E1] 은 빼고 번호로 모은다."""
        ids = [*s.get("evidence_ids", []), *(i for m in INLINE_IDS.finditer(s["text"]) for i in cited_ids(m.group(0)))]
        text = re.sub(r"\s+([.,])", r"\1", INLINE_IDS.sub("", s["text"]).replace("(DCF 계산 결과)", "")).strip()
        view = '<span class="view" title="자료에 그대로 적힌 사실이 아니라 추론이다">해석</span>' if tag and s.get("kind") == "해석" else ""
        return f"{esc(text)}{self.cites(ids)}{view}"

    def paragraphs(self, rows: list[dict] | None) -> list[str]:
        groups: dict[object, list[str]] = {}
        for i, s in enumerate(rows or []):
            groups.setdefault(s["p"] if "p" in s else f"옛{i // PLAIN_PARAGRAPH}", []).append(self.sentence(s))
        return [p(*g) for g in groups.values()]

    def items(self, rows: list[dict] | None) -> list[str]:
        return [f"<ul>{''.join(f'<li>{self.sentence(s, tag=False)}</li>' for s in rows)}</ul>"] if rows else []

    def table(self) -> str:
        rows, i = [], 0
        while i < len(self.order):  # 계산 근거의 입력이 뒤에 더해진다
            e = self.by[self.order[i]]
            i += 1
            used = [self.number(x) for x in e.get("inputs") or [] if x in self.by]
            extra = f"<br><span class=note>계산에 쓴 자료 {', '.join(map(str, used))}</span>" if used else ""
            rows.append(("", [f'<span id="source-{i}">{i}</span>', esc(e["kind"]), link(e.get("url"), esc(self.title(e))) + extra, esc(e.get("date") or "날짜 확인 안 됨")]))
        if not rows:
            return '<p class="note">본문에 붙은 출처가 없다.</p>'
        return figure("본문에서 쓴 자료", table(["번호", "구분", "자료", "공개일 또는 기준일"], rows, cls="links", left=(0, 1, 2, 3)), notes=[CHECK_NOTE])


class Report:
    """장과 절을 모아 번호를 붙인다."""

    def __init__(self):
        self.chapters: list[tuple[str, str, list[tuple[str, str, str]]]] = []

    def chapter(self, id: str, title: str) -> None:
        self.chapters.append((id, title, []))

    def section(self, id: str, title: str, *parts: str) -> None:
        """내용이 없는 절은 넣지 않는다."""
        if body := "".join(parts):
            self.chapters[-1][2].append((id, title, body))

    def body(self) -> str:
        kept = [c for c in self.chapters if c[2]]
        toc = "".join(f'<li><a href="#{id}"><span class="no">{n}</span>{t}</a></li>' for n, (id, t, _) in enumerate(kept, 1))
        bar = "".join(f'<li><a href="#{id}">{n}. {t}</a></li>' for n, (id, t, _) in enumerate(kept, 1))
        out = [f'<nav class="pad index" aria-label="목차"><h2>목차</h2><ol>{toc}</ol></nav><nav class="pad sticky" aria-label="장 이동"><ol>{bar}</ol></nav>']
        for n, (id, title, sections) in enumerate(kept, 1):
            links = "".join(f'<li><a href="#{sid}">{n}.{m} {t}</a></li>' for m, (sid, t, _) in enumerate(sections, 1))
            nav = f'<nav aria-label="{title} 안의 절"><ul class="section-links">{links}</ul></nav>' if len(sections) > 2 else ""
            subs = "".join(f'<section class="sub" id="{sid}" aria-labelledby="{sid}-head"><h3 id="{sid}-head"><span class="no">{n}.{m}</span>{t}</h3>{body}</section>'
                           for m, (sid, t, body) in enumerate(sections, 1))
            out.append(f'<section class="chapter" id="{id}" aria-labelledby="{id}-head"><header class="chapter-head"><h2 id="{id}-head"><span class="k">{n}</span>{title}</h2></header>{nav}{subs}</section>')
        return "".join(out)


def band(past: list[Year], planned: list[dict]) -> str:
    """표지 그림: 과거 매출과 예측 매출의 막대. 자료가 없으면 빗금만 둔다."""
    values = [(y.revenue, False) for y in past if y.revenue] + [(r["revenue"], True) for r in planned]
    w, h = 1700, 412
    lines = "".join(f'<path d="M{x} {h}L{x + 420} 0" stroke="#fff" stroke-opacity=".05" stroke-width="1.5"/>' for x in range(-400, w, 44))
    rects = ""
    if values:
        top, gap = max(v for v, _ in values), 1480 / len(values)
        for i, (v, plan) in enumerate(values):
            size = max(6, v / top * 300)
            rects += (f'<rect x="{110 + i * gap + gap * .14:.0f}" y="{h - size:.0f}" width="{gap * .72:.0f}" height="{size:.0f}" '
                      + ('fill="#7fb0cf" fill-opacity=".5" stroke="#b9d5e6" stroke-opacity=".7" stroke-width="2"/>' if plan else 'fill="#dfe9f1" fill-opacity=".82"/>'))
    return (f'<svg viewBox="0 0 {w} {h}" preserveAspectRatio="xMidYMax slice" aria-hidden="true"><defs><linearGradient id="sky" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0" stop-color="#12293f"/><stop offset="1" stop-color="#2c6288"/></linearGradient></defs><rect width="{w}" height="{h}" fill="url(#sky)"/>{lines}{rects}</svg>')


def document(doc: dict, *, title: str, subtitle: str, points: list[str], art: str, body: str) -> str:
    c, day = doc["company"], date.fromisoformat(doc["as_of"])
    name, spoken = esc(c["corp_name"]), f"{day.year}년 {day.month}월 {day.day}일"
    point = "".join(f'<p class="cover-point">{x}</p>' for x in points)
    foot = re.sub(r'["\\<>\n]', "", c["corp_name"])
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<title>{name} {title} · {doc["as_of"]}</title>
<style>{CSS}
@page {{ @bottom-left {{ content:"{foot}  ·  {doc["as_of"]}  ·  연구용 결과"; color:#536778; font-size:8pt; }} }}</style>
</head>
<body>
<a class="skip" href="#overview">본문으로 이동</a>
<main class="report">
<header class="cover">
<div class="pad masthead"><strong>{name} · {esc(c["stock_code"])}</strong><span>연구용 {title}</span></div>
{art}
<div class="pad cover-copy"><p class="eyebrow">{spoken} 기준</p><h1>{name}</h1><p class="subtitle">{subtitle}</p>{point}<p class="meta">AI 에이전트가 공개 자료로 작성 · 보고서 번호 {esc(doc["id"])}</p></div>
</header>
{body}
<footer><p>{name} {title} · 기준일 {doc["as_of"]} · 연구용 결과</p><p>투자 의견이나 목표주가가 아니다. 본문은 AI가 썼고 표와 그림은 코드가 저장된 값으로 그렸다.</p></footer>
</main>
</body>
</html>"""


# ---------- 공통 절 ----------

def past_parts(base: Baseline | None) -> list[str]:
    """과거 실적의 그래프와 표."""
    if not base or not base.years:
        return []
    years, unit = base.years, Unit(base.last.revenue)
    source = "자료 · " + " · ".join(link(s["url"], esc(s["name"])) for s in base.sources) if base.sources else ""
    grown = [None] + [(b.revenue / a.revenue - 1) * 100 if a.revenue and b.revenue and b.year == a.year + 1 else None for a, b in zip(years, years[1:])]
    out = []
    if shown := [y for y in years if y.operating_profit is not None]:
        cells = [{"label": str(y.year), "base": 0.0, "top": y.operating_profit / unit.size, "cls": "observed" if y.operating_profit >= 0 else "dec",
                  "text": unit(y.operating_profit)} for y in shown]
        out.append(figure("영업이익", bars(cells, n0, "영업이익", height=165), unit=unit.name, notes=["붉은 막대는 영업손실이다."] if any(y.operating_profit < 0 for y in shown) else []))
    rows = [("", ["매출", *(unit(y.revenue) for y in years)]), ("", ["매출 성장률", *(pct(g) for g in grown)]),
            ("", ["영업이익", *(unit(y.operating_profit) for y in years)]), ("", ["영업이익률", *(pct(y.margin) for y in years)]),
            ("", ["투하자본", *(unit(y.invested_capital) for y in years)]), ("", ["부채(차입금·사채·리스)", *(unit(y.debt) for y in years)])]
    out.append(figure(f"{esc(base.scope)} 재무제표 요약", table(["항목", *(str(y.year) for y in years)], rows, cls="forecast"), unit=f"{unit.name}, 별도 표기 제외", notes=[source] if source else []))
    return out


def glossary(words: str) -> str:
    rows = [("", [esc(k), esc(v)]) for k, v in GLOSSARY if k in words]
    return figure("용어", table(["용어", "뜻"], rows, left=(0, 1))) if rows else ""


def prose(book: Book, text: dict, key: str, note: str, rows: list[str] | None = None) -> tuple[str, str]:
    """(여백 요지와 본문, 절 끝의 요약). 글쓴이의 요지가 없으면 note 를 쓴다."""
    mine, end = (text.get("notes") or {}).get(key), (text.get("summaries") or {}).get(key)
    body = essay(book.sentence(mine, tag=False) if mine else note, book.paragraphs(text.get(key)) if rows is None else rows)
    return body, f'<aside class="summary" aria-label="요약"><h4>요약</h4><p>{book.sentence(end, tag=False)}</p></aside>' if end and body else ""


# ---------- 가치평가 ----------

def _basis(a: Assumptions, base: Baseline) -> list[tuple[str, str, str]]:
    """(가정, 값, 근거). 기본값과 다르면 고친 값이라고 적는다."""
    tax, debt = base.tax_rate(), base.cost_of_debt(DEFAULTS["rf"])
    known = {"rf": (DEFAULTS["rf"], "2026년 12월 국고채 10년물 보도 수준"),
             "mrp": (DEFAULTS["mrp"], "한국공인회계사회 2026년 전문가 설문(8.167%)에 맞춘 기본값"),
             "beta": (DEFAULTS["beta"], "회사별로 추정하지 않은 기본값"),
             "terminal_growth": (DEFAULTS["terminal_growth"], "회사별로 추정하지 않은 기본값. 무위험이자율을 넘지 못한다"),
             "tax": tax, "cost_of_debt": debt, "sales_to_capital": (base.sales_to_capital(), "과거 매출 ÷ 투하자본의 중앙값(무형자산·영업권 제외)")}
    out = []
    for key, (value, why) in known.items():
        v = getattr(a, key)
        same = value is not None and abs(v - value) < 1e-9
        unit = "배" if key in ("beta", "sales_to_capital") else "%"
        out.append((NAMES[key], f"{plain(v)}{unit}", why if same else f"고친 값(기본값 {plain(value)}{unit})" if value is not None else "고친 값"))
    return out


def valuation(doc: dict) -> str:
    book, text, calc = Book(doc.get("evidence")), doc.get("text") or {}, doc.get("calc") or {}
    base, v = Baseline.from_json(doc["baseline"]), calc.get("value")
    a = Assumptions.from_json(doc["assumptions"]) if doc.get("assumptions") else None
    stale, review, menu = doc.get("text_stale"), doc.get("review") or {}, doc.get("menu") if doc.get("choices") else None
    # 가정만 바꾼 판에서는 앞 판의 숫자가 든 글을 본문에 섞지 않고 부록으로 보낸다
    numeric = ("conclusion", "overview", "premises", "valuation")
    old = {k: ([text[k]] if k == "conclusion" else text[k]) for k in numeric if text.get(k)} if stale else {}
    live = {**{k: x for k, x in text.items() if k not in old},
            **{k: {n: s for n, s in (text.get(k) or {}).items() if n not in old} for k in ("notes", "summaries")}} if stale else text
    r, day = Report(), doc["as_of"]

    r.chapter("overview", "평가 개요")
    _summary(r, doc, book, live, calc, v, a, base, stale, review)
    _scope(r, doc, base)

    r.chapter("business", "회사 및 시장")
    r.section("company", "사업과 경쟁 환경", *prose(book, live, "business", "무엇으로 돈을 벌고 어디와 겨루는지 정리했다."))
    body, end = prose(book, live, "performance", "과거 숫자는 코드가 공시에서 읽어 정리했다.")
    r.section("history", "과거 실적", body, *past_parts(base), end)

    r.chapter("valuation", "가치평가")
    if v:
        _method(r, base, day)
    if menu:
        body, end = prose(book, live, "premises", "미래의 전제는 사용자가 골랐다.")
        rows = [("", [esc(t["title"]), CHOICE[c], esc(t[c]["label"]), f"{signed_pp(t[c]['growth_pp'])} / {signed_pp(t[c]['margin_pp'])}"]) for t, c in zip(menu["topics"], doc["choices"])]
        r.section("premises", "고른 전제", body, figure("쟁점마다 고른 시나리오", table(["쟁점", "선택", "내용", "성장률 / 이익률"], rows, left=(0, 1, 2)),
                  notes=[f"성장률은 해마다, 이익률은 {YEARS}년째까지 고르게 더하는 변화다. 중립은 기본 경로 그대로다."]), end)
    if v:
        _numbers(r, book, live, calc, v, a, base, day)
    else:
        r.section("novalue", "주당 가치를 내지 않은 이유", callout("주당 가치를 계산하지 않았다", [esc(calc.get("reason") or "이유가 적혀 있지 않다")], warn=True),
                  *prose(book, live, "valuation", "계산이 성립하지 않으면 값을 내지 않는다."))

    r.chapter("conclusion", "결론")
    if v:
        _scenarios(r, calc, v, a, menu, doc)
    body, end = prose(book, live, "risks", "전제가 틀리면 가치도 달라진다.")
    if stale and body:
        body += '<p class="note">이 글은 가정을 바꾸기 전 판에서 썼다.</p>'
    def note(x: str) -> str:
        return book.sentence({"text": x, "evidence_ids": []}, tag=False)

    opinions = [figure("검토 뒤 바뀐 값", table(["항목", "전", "후", "이유"], [("", [esc(x["name"]), plain(x["before"]), plain(x["after"]), note(x["reason"])]) for x in review["changed"]], left=(0, 3)))] if review.get("changed") else []
    if review.get("left"):
        opinions.append(callout("검토자가 남긴 문제", [note(x) for x in review["left"]], warn=True))
    r.section("risks", "위험과 재검토 항목", body, *opinions, end)
    limits = [esc(n) for n in base.notes] + ([f"영업 밖 자산과 부채는 {base.last.year}년 말 값이다. 그 뒤에 바뀐 현금과 차입금은 계산에 넣지 않았다."] if v else [])
    r.section("limits", "확인하지 못한 점과 한계", essay("모르는 것은 모른다고 적는다.", book.items(text.get("unknowns"))),
              callout("계산과 자료의 한계", [*limits, "검토자도 같은 회사의 AI 모델이라 독립된 평가가 아니다."]))

    r.chapter("appendix", "부록")
    if v:
        _assumptions(r, book, menu, a, base)
        _detail(r, calc, v, a, base, day)
    if old:
        r.section("before", "앞 판의 글", '<p class="note">가정을 바꾸기 전에 쓴 글이다. 숫자가 지금 판과 다르다.</p>', *(essay(
            {"conclusion": "결론", "overview": "평가 요약", "premises": "고른 전제", "valuation": "가치"}[k], book.paragraphs(rows)) for k, rows in old.items()))
    _accounts(r, base)
    r.section("sources", "근거 자료", book.table())
    r.section("glossary", "용어", glossary(" ".join(k for k, _ in GLOSSARY) if v else "투하자본"))

    points = []
    if v:
        points.append(f"<strong>고른 전제에서 주당 {per(v['per_share'])}</strong><span>모두 비관 {per(calc['low']['per_share'])} · 모두 낙관 {per(calc['high']['per_share'])}</span>")
    else:
        points.append("<strong>주당 가치를 계산하지 않았다</strong><span>이유는 3장에 적었다</span>")
    subtitle = "보통주 가치평가" + (" · 사용자가 고른 시나리오" if menu else "") + (" · 가정을 바꿔 다시 계산한 판" if stale else "")
    return document(doc, title=KIND["valuation"], subtitle=subtitle, points=points, art=band(base.years, v["rows"] if v else []), body=r.body())


def signed_pp(v: float) -> str:
    return f"{'+' if v > 0 else ''}{plain(v)}%p"


def _grid(calc: dict) -> list[float]:
    return [x for row in calc["sensitivity"]["per_share"] for x in row if x is not None]


def _summary(r, doc, book, text, calc, v, a, base, stale, review) -> None:
    conclusion, parts = text.get("conclusion"), []
    if conclusion:
        parts.append(f"<p><strong>{book.sentence(conclusion)}</strong></p>")
    parts += book.paragraphs(text.get("overview"))
    if v and not text.get("overview"):  # 글쓴이의 개요에 같은 내용이 있다
        share = f"영업가치의 {pct(v['terminal_share'])}는 예측 기간 뒤의 가치에서 나온다." if v["terminal_share"] is not None else ""
        parts.append(p(f"고른 전제에서 영업가치는 {won(v['operating_value'])}, 기준일의 주주가치는 {won(v['equity_value'])}이고 유통주식 {n0(base.shares)}주로 나누면 주당 {per(v['per_share'])}이다.", share))
    note = (text.get("notes") or {}).get("overview")
    out = []
    if stale:
        was = doc.get("previous_per_share")
        out.append(callout("가정만 바꿔 다시 계산한 판이다", ["표와 그림은 새로 계산했다. 앞 판의 숫자가 든 글은 <a href=\"#before\">부록</a>으로 옮겼고 새로 쓰지 않았다."]
                           + ([f"주당 가치는 {per(was)}에서 {per(v['per_share'])}으로 바뀌었다."] if was is not None and v else [])))
    counts = [f"바뀐 값 {len(review['changed'])}건" if review.get("changed") else "", f"남은 문제 {len(review['left'])}건" if review.get("left") else ""]
    if any(counts):
        out.append(callout(f"검토 의견: {', '.join(c for c in counts if c)}", ["다른 대화에서 부른 검토자가 찾았다. 내용은 <a href=\"#risks\">위험과 재검토 항목</a>에 있다."], warn=bool(review.get("left"))))
    if doc.get("missing"):
        out.append(callout("조사가 중간에 멈춘 영역이 있다", [esc(doc["missing"])], warn=True))
    figures = ""
    if v:
        low, high, cells = calc["low"]["per_share"], calc["high"]["per_share"], _grid(calc)
        whole = low is not None and high is not None
        figures = (f'<dl class="metrics"><div class="main"><dt>고른 시나리오</dt><dd>{per(v["per_share"])}</dd></div>'
                   + (f"<div><dt>입력한 현재 주가</dt><dd>{per(a.price)}</dd></div>" if a.price else f"<div><dt>모두 비관</dt><dd>{per(low)}</dd></div>")
                   + (f"<div><dt>모두 비관~모두 낙관</dt><dd>{n0(min(low, high))}~{per(max(low, high))}</dd></div>" if a.price and whole else f"<div><dt>모두 낙관</dt><dd>{per(high)}</dd></div>") + "</dl>")
        flags = [("고른 시나리오", v["per_share"], "model")] + ([("입력한 현재 주가", a.price, "market")] if a.price else [])
        span = (min(low, high), max(low, high)) if whole else (min(cells), max(cells))
        why = ("띠의 양 끝은 쟁점을 모두 비관으로, 모두 낙관으로 골랐을 때의 값이다." if whole
               else "모두 비관이나 모두 낙관의 값을 낼 수 없어, 띠는 WACC와 영구성장률을 움직인 민감도 표의 범위로 그렸다. ")
        lost = "".join(f" {name}은 계산하지 못했다({esc(calc[k].get('reason') or '')})." for k, name in (("low", "모두 비관"), ("high", "모두 낙관")) if calc[k]["per_share"] is None)
        figures += figure("주당 가치의 범위", span_chart("주당 가치의 범위", flags, span), unit="원/주", notes=[why + " 각 값이 일어날 확률은 정하지 않았다." + lost] + ([esc(calc["range_note"]) + "."] if calc.get("range_note") else []))
    else:
        out.append(callout("주당 가치를 계산하지 않았다", [esc(calc.get("reason") or "")], warn=True))
    _, end = prose(book, text, "overview", "", parts)
    r.section("summary", "평가 요약", "".join(out), essay(book.sentence(note, tag=False) if note else "고른 전제가 맞을 때의 조건부 가치다.", parts), figures, end)


def _scope(r, doc, base) -> None:
    day, c = doc["as_of"], doc["company"]
    files = " · ".join(link(s["url"], esc(s["name"])) for s in base.sources) or "확인한 재무제표가 없다"
    rows = [("", ["평가 대상", f"{esc(c['corp_name'])} 보통주 (종목코드 {esc(c['stock_code'])})"]), ("", ["가치 기준", "고른 전제가 맞을 때의 조건부 가치. 주가 전망이나 투자 의견이 아니다"]),
            ("", ["평가 기준일", day]), ("", ["기초 재무제표", f"{esc(base.scope)} · {files}" if base.scope else files]),
            ("", ["유통주식수", f"{n0(base.shares)}주 ({esc(base.shares_date)}, 보통주와 우선주 합계)" if base.shares else "확인하지 못했다"]), ("", ["표시 통화", "원. 주당 가치는 원/주"]),
            ("", ["작성 비용", f"${float(doc.get('cost_usd') or 0):.2f} (모델 {esc(doc.get('model') or '')})" if not doc.get("parent") else "$0. 앞 판의 가정만 바꿔 코드로 다시 계산했다"])]
    news = doc.get("news")
    if news:
        rows.append(("", ["함께 본 뉴스", link(news.get("url"), esc(news.get("title") or "제목 없음"))]))
    r.section("basis", "평가 범위와 기준", essay("공개 자료만 썼다.", [p("기준일까지 나온 공시와 뉴스만 썼다. 과거 실적은 코드가 OpenDART 재무제표에서 읽었고, 조사와 글은 AI 에이전트가 맡았다."),
              p("미래의 전제는 사용자가 쟁점마다 골랐고, 주당 가치는 그 전제로 코드가 계산했다. 어느 시나리오가 일어날 가능성이 큰지는 따로 추정하지 않았다.") if doc.get("choices") else p("주당 가치를 계산하지 않아 사업과 실적만 다룬다.")]),
              figure("평가 기준", table(["항목", "적용 기준"], rows, left=(0, 1))))


def _method(r, base, day) -> None:
    n = base.last.year
    r.section("method", "평가 방법", essay("회사 전체의 현금흐름을 할인했다.", [
        p(f"{n}년 말을 출발점으로 {n + 1}년부터 {n + YEARS}년까지 {YEARS}년을 예측했다. 해마다 매출에 영업이익률을 곱해 영업이익을 구하고, 세금과 성장에 필요한 재투자를 빼면 잉여현금흐름이 된다. 재투자는 늘어난 매출을 매출/투하자본 배수로 나눠 구했다."),
        p(f"{n + YEARS + 1}년부터는 영구성장률로 자란다고 보고 계속가치를 구했다. 할인은 연말 기준이다. 영업가치에 영업 밖 자산을 더하고 부채와 비지배지분을 빼면 {n}년 말의 주주가치가 되고, 이를 자기자본비용으로 기준일({day})까지 굴려 주식 수로 나눴다."),
        '<p class="formula">영업가치 = 5년 잉여현금흐름의 현재가치 + 계속가치의 현재가치</p>']))


def _numbers(r, book, text, calc, v, a, base, day) -> None:
    n, unit, rows = base.last.year, Unit(base.last.revenue), v["rows"]
    years = [y for y in base.years if y.revenue]
    cells = [{"label": str(y.year), "base": 0.0, "top": y.revenue / unit.size, "cls": "observed", "text": unit(y.revenue)} for y in years]
    cells += [{"label": str(n + i), "base": 0.0, "top": x["revenue"] / unit.size, "cls": "plan", "text": unit(x["revenue"])} for i, x in enumerate(rows, 1)]
    last, first = rows[-1], rows[0]
    lines = [("total" if i == len(rows) else "", [f"{n + i}년", pct(x["growth"]), unit(x["revenue"]), pct(x["margin"]), unit(x["operating_profit"]), unit(x["nopat"]), unit(x["reinvestment"]), unit(x["fcf"]),
              f"{1 / (1 + v['wacc'] / 100) ** i:.4f}", unit(x["present_value"])]) for i, x in enumerate(rows, 1)]
    r.section("forecast", "5년 영업 전망", essay(f"매출은 {n}년 {won(base.last.revenue)}에서 {n + YEARS}년 {won(last['revenue'])}으로 간다고 봤다.", [
        p(f"고른 전제를 숫자로 옮기면 매출 성장률은 {n + 1}년 {pct(first['growth'])}에서 {n + YEARS}년 {pct(last['growth'])}로, 영업이익률은 {pct(first['margin'])}에서 {pct(last['margin'])}로 간다.",
          f"마지막 실적인 {n}년의 영업이익률은 {pct(base.last.margin)}이다."),
        p(f"5년 동안의 잉여현금흐름을 현재가치로 바꾸면 모두 {won(v['explicit_value'])}이다.", "잉여현금흐름이 마이너스인 해는 벌어들인 것보다 재투자가 더 크다는 뜻이다." if any(x["fcf"] < 0 for x in rows) else "")]),
        figure(f"매출 · {years[0].year}~{n}년 실적과 {n + 1}~{n + YEARS}년 전망", bars(cells, n0, "매출"), unit=unit.name, notes=["회색 막대는 실적, 청색 막대는 고른 시나리오의 전망이다."]),
        figure("재무 전망과 할인 현금흐름", table(["연도", "매출 성장률", "매출", "영업이익률", "영업이익", "세후 영업이익", "재투자", "잉여현금흐름", "할인계수", "현재가치"], lines, cls="forecast"), unit=f"{unit.name}, 별도 표기 제외",
               notes=["반올림한 값끼리 더한 합계는 계산값과 조금 다를 수 있다."]))

    growth, rate = a.terminal_growth, v["wacc"]
    future = v["terminal_value"] * (1 + rate / 100) ** YEARS
    nopat = last["nopat"] * (1 + growth / 100)
    again = last["revenue"] * growth / 100 / a.sales_to_capital
    r.section("terminal", "계속가치", essay(f"계속가치가 영업가치의 {pct(v['terminal_share'])}를 차지한다." if v["terminal_share"] is not None else "예측 기간 뒤의 가치다.", [
        p(f"{n + YEARS + 1}년부터 매출과 이익이 해마다 {pct(growth)}씩 자란다고 봤다. 재투자 규칙은 예측 기간과 같다. 다음 해 잉여현금흐름을 WACC에서 영구성장률을 뺀 값으로 나누면 {n + YEARS}년 말의 계속가치가 된다."),
        p("계속가치의 비중이 클수록 결과는 먼 미래의 가정에 기댄다. 5년 예측이 맞더라도 할인율과 영구성장률이 조금 달라지면 값이 크게 바뀐다.")]),
        figure("계속가치에서 현재가치까지", table(["항목", "값", "계산"], [
            ("", [f"{n + YEARS + 1}년 세후 영업이익", unit(nopat), "마지막 해 × (1 + 영구성장률)"]), ("", [f"{n + YEARS + 1}년 재투자", unit(again), "늘어난 매출 ÷ 매출/투하자본"]),
            ("", [f"{n + YEARS + 1}년 잉여현금흐름", unit(nopat - again), "세후 영업이익 − 재투자"]), ("", ["할인율 − 영구성장률", f"{rate - growth:.2f}%p", f"{pct(rate, 2)} − {pct(growth, 2)}"]),
            ("", [f"{n + YEARS}년 말 계속가치", unit(future), "잉여현금흐름 ÷ (할인율 − 영구성장률)"]), ("total", ["계속가치의 현재가치", unit(v["terminal_value"]), f"{n}년 말로 할인"])], left=(0, 2)), unit=f"{unit.name}, 별도 표기 제외"))

    w = calc["debt_weight"]
    alt = calc.get("alt_mrp") or {}
    basis = {name: (value, why) for name, value, why in _basis(a, base)}
    line = lambda name: ("", [name, *map(esc, basis[name])])  # noqa: E731
    r.section("capital", "자본비용", essay(f"할인율(WACC)은 {pct(rate, 2)}다.", [
        p(f"자기자본비용은 무위험이자율에 베타와 시장위험프리미엄의 곱을 더한 {pct(v['cost_of_equity'])}다. 세금 효과를 뺀 차입 이자율은 {pct(a.cost_of_debt * (1 - a.tax / 100), 2)}이고, 부채 비중 {pct(w)}로 두 비용을 평균했다."),
        p(f"시장위험프리미엄은 조사한 곳마다 다르다. Damodaran의 2026년 1월 한국 값은 4.87%로 더 낮다. {pct(alt['mrp'], 0)}를 쓰면 주당 가치는 {per(alt['per_share'])}이 된다.") if alt.get("per_share") is not None else ""]),
        figure("WACC 계산에 쓴 값", table(["항목", "적용값", "근거"], [line("무위험이자율"), line("시장위험프리미엄"), line("베타"), ("total", ["자기자본비용", pct(v["cost_of_equity"], 2), "무위험이자율 + 베타 × 시장위험프리미엄"]),
               line("차입 이자율"), line("세율"), ("", ["부채 비중", pct(w, 1), "입력한 현재 주가의 시가총액 기준" if a.price else "장부 자본 기준"]), ("total", ["WACC", pct(rate, 2), "두 비용의 가중평균"])], cls="wacc", left=(0, 2))))

    b = base.last
    steps = [("5년 현금흐름<br>현재가치", v["explicit_value"], False), ("계속가치<br>현재가치", v["terminal_value"], False), ("영업가치", v["operating_value"], True), ("영업 밖<br>자산", b.non_operating, False),
             ("부채", -b.debt, False), ("비지배지분", -b.minority, False), (f"주주가치<br>{n}년 말", v["equity_at_year_end"], True)]
    cells, at = [], 0.0
    for name, x, total in steps:
        start, at = (0.0, x) if total else (at, at + x)
        cells.append({"label": name, "base": start / unit.size, "top": at / unit.size, "cls": "total" if total else "inc" if x >= 0 else "dec", "text": unit(x) if total else signed(x / unit.size), "join": at / unit.size})
    cells[-1]["join"] = None
    sums = [("", ["5년 현금흐름의 현재가치", unit(v["explicit_value"])]), ("", ["계속가치의 현재가치", unit(v["terminal_value"])]), ("total", ["영업가치", unit(v["operating_value"])]), ("", ["영업 밖 자산 (장부가)", "+" + unit(b.non_operating)]),
            ("", ["부채(차입금·사채·리스)", unit(-b.debt)]), ("", ["비지배지분 (장부가)", unit(-b.minority)]), ("total", [f"주주가치 ({n}년 말)", unit(v["equity_at_year_end"])]),
            ("total", [f"주주가치 ({day})", unit(v["equity_value"])]), ("", ["유통주식수 (주)", n0(base.shares)]), ("point", ["주당 가치 (원)", n0(v["per_share"])])]
    r.section("equity", "영업가치에서 주당 가치까지", essay(f"주주가치는 {won(v['equity_value'])}이다.", [
        p(f"영업가치 {won(v['operating_value'])}에 현금과 금융자산 같은 영업 밖 자산 {won(b.non_operating)}을 더하고 부채 {won(b.debt)}과 비지배지분을 뺐다. 세 값 모두 {n}년 말 재무상태표의 장부가다."),
        p(f"{n}년 말 주주가치를 자기자본비용 {pct(v['cost_of_equity'])}로 기준일까지 굴린 뒤 유통주식 {n0(base.shares)}주로 나눴다.")]),
        figure("영업가치에서 주주가치까지", bars(cells, n0, "영업가치에서 주주가치까지", height=210), unit=unit.name), figure("주당 가치 계산", table(["항목", "금액"], sums), unit=f"{unit.name}, 별도 표기 제외"))

    s = calc["sensitivity"]
    grid = [("", [pct(x), *("—" if y is None else f"<strong>{n0(y)}</strong>" if i == 1 and j == 1 else n0(y) for j, y in enumerate(s["per_share"][i]))]) for i, x in enumerate(s["wacc"])]
    moves = _drivers(calc, a, base, day)
    top = moves[0] if moves else None
    body, end = prose(book, text, "valuation", f"{top['name']} 변화가 주당 가치를 가장 크게 움직인다." if top else "가정이 바뀌면 값도 바뀐다.")
    implied = ""
    if a.price:
        g = (calc.get("implied") or {}).get("growth")
        implied = figure("현재 주가의 역산", table(["항목", "값"], [("", ["입력한 현재 주가", per(a.price)]), ("", ["그 주가에 맞는 5년 매출 성장률", pct(g) if g is not None else "−30~60% 안에 없음"])]),
                         notes=["나머지 가정을 그대로 두고 성장률만 해마다 같게 바꿔 찾았다. 시장이 실제로 그 성장률을 예상한다는 뜻은 아니다."])
    r.section("sensitivity", "민감도와 역산", body or essay("가정이 바뀌면 값도 바뀐다.", [p("아래 표와 그림은 다른 가정을 그대로 두고 하나 또는 둘만 바꿔 다시 계산한 값이다.")]),
              figure("가정 하나씩 움직였을 때의 변화", tornado(moves, v["per_share"]), unit="원/주, 낮출 때 / 높일 때", notes=["왼쪽은 주당 가치가 줄어든 폭, 오른쪽은 늘어난 폭이다. 계산할 수 없는 쪽은 비웠다."]) if moves else "",
              figure("WACC와 영구성장률", table(["WACC ＼ 영구성장률", *(pct(g) for g in s["terminal_growth"])], grid), unit="원/주", notes=["굵은 값이 고른 시나리오다."]), implied, end)


def _drivers(calc, a, base, day) -> list[dict]:
    """옛 보고서의 계산에는 없어서 같은 가정으로 지금 구한다."""
    if calc.get("drivers") is None:
        try:
            return drivers(base.anchor(date.fromisoformat(day)), a)
        except NoValue:
            return []
    return calc["drivers"]


def _scenarios(r, calc, v, a, menu, doc) -> None:
    def labels(choice: str | None) -> str:
        return " · ".join(esc(t[choice or c]["label"]) for t, c in zip(menu["topics"], doc["choices"])) if menu else "—"

    rows = [("", ["모두 비관", labels("pessimistic"), n0(calc["low"]["per_share"]) if calc["low"]["per_share"] is not None else "계산 안 됨"]), ("total", ["고른 시나리오", labels(None), n0(v["per_share"])]),
            ("", ["모두 낙관", labels("optimistic"), n0(calc["high"]["per_share"]) if calc["high"]["per_share"] is not None else "계산 안 됨"])]
    lost = [f"{name}: {esc(calc[k]['reason'])}" for k, name in (("low", "모두 비관"), ("high", "모두 낙관")) if calc[k].get("reason")]
    tail = p(f"사용자가 입력한 현재 주가는 {per(a.price)}이다. 이 보고서는 두 값의 차이를 투자 의견으로 바꾸지 않는다.") if a.price else p("현재 주가를 넣지 않아 시장가격과는 비교하지 않았다.")
    r.section("scenarios", "시나리오 비교", essay(f"고른 전제에서 주당 {per(v['per_share'])}이다.", [p("세 값은 같은 계산에 서로 다른 전제를 넣은 결과다. 세 값의 평균이나 확률은 구하지 않았다."), tail]),
              figure("전제에 따른 주당 가치", table(["시나리오", "전제", "주당 가치"], rows, left=(0, 1)), unit="원/주", notes=lost))


def _assumptions(r, book, menu, a, base) -> None:
    rows = []
    if menu:
        rows.append(("", ["기본 경로", "성장률 " + ", ".join(pct(x) for x in menu["base_growth"]) + "<br>이익률 " + ", ".join(pct(x) for x in menu["base_margin"]), book.sentence(menu["base_reason"])]))
    out = [figure("예측 경로의 근거", table(["항목", "값", "근거"], rows, left=(0, 1, 2)))] if rows else []
    for i, t in enumerate(menu["topics"] if menu else [], 1):
        out.append(figure(f"쟁점 {i}. {esc(t['title'])}", table(["시나리오", "내용", "근거"], [("", [CHOICE[k], esc(t[k]["label"]), book.sentence(t[k]["reason"])]) for k in CHOICE], left=(0, 1, 2)), notes=[esc(t["question"])]))
    out.append(figure("나머지 가정", table(["가정", "적용값", "근거"], [("", [esc(x) for x in row]) for row in _basis(a, base)], left=(0, 2))))
    r.section("assumptions", "주요 가정과 근거", *out)


def _detail(r, calc, v, a, base, day) -> None:
    def cell(x: float | None) -> str:
        return "—" if x is None else f'{n0(x)} <span class="{"up" if x >= v["per_share"] else "down"}">({signed(x - v["per_share"])})</span>'

    rows = [("", [moved(x), cell(x["down"]), cell(x["up"])]) for x in _drivers(calc, a, base, day)]
    if rows:
        r.section("detail", "민감도 상세", figure("가정 하나씩 바꾼 결과", table(["가정", "낮출 때", "높일 때"], rows, cls="sens-table"), unit="원/주, 괄호는 고른 시나리오와의 차이"))


def _accounts(r, base) -> None:
    if not base.years:
        return
    unit, last = Unit(base.last.revenue), base.last
    rows = [("", [name, esc(n), unit(x)]) for key, name in (("debt", "부채"), ("non_operating", "영업 밖 자산")) for n, x in last.items.get(key) or []]
    if rows:
        r.section("accounts", f"{last.year}년 말 부채와 영업 밖 자산", figure("계산에 넣은 계정", table(["구분", "재무상태표의 계정", "금액"], rows, left=(0, 1)), unit=unit.name))


# ---------- 뉴스 영향 ----------

def news(doc: dict) -> str:
    book, t, n = Book(doc.get("evidence")), doc["text"], doc["news"]
    base = Baseline.from_json(doc["baseline"]) if doc.get("baseline") else None
    r = Report()
    r.chapter("overview", "개요")
    warn = [callout("조사가 중간에 멈췄다", [esc(doc["missing"])], warn=True)] if doc.get("missing") else []
    effects = [(x["driver"], x["direction"]) for x in t["effects"]]
    boxes = "".join(f"<div{' class=main' if not i else ''}><dt>{esc(d)}</dt><dd>{esc(w)}</dd></div>" for i, (d, w) in enumerate(effects[:3]))
    cols = f' style="grid-template-columns:repeat({min(3, len(effects))},1fr)"' if effects else ""
    r.section("summary", "요약", *warn, essay("뉴스 하나가 이 회사에 무엇을 바꾸는지 정리했다.", [f"<p><strong>{book.sentence(t['conclusion'])}</strong></p>", *book.paragraphs(t["scale"][:1])]),
              f'<dl class="metrics"{cols}>{boxes}</dl><p class="note">가치평가의 가정이 어느 쪽으로 움직이는지다. 얼마나 움직이는지는 숫자로 짐작하지 않았다.</p>' if effects else "")
    read = "제목과 검색 요약만 읽었다. 기사 본문에 있는 내용은 빠졌을 수 있다" if n.get("summary") else "사용자가 보낸 본문 전체를 읽었다"
    rows = [("", ["기사", link(n.get("url"), esc(n.get("title") or "제목 없음"))]), ("", ["기사 날짜", esc(n.get("date") or "적혀 있지 않다")]), ("", ["읽은 범위", read]),
            ("", ["기준일", doc["as_of"]]), ("", ["작성 비용", f"${float(doc.get('cost_usd') or 0):.2f} (모델 {esc(doc.get('model') or '')})"])]
    r.section("basis", "대상 기사와 기준", figure("분석 기준", table(["항목", "내용"], rows, left=(0, 1))))
    r.chapter("check", "뉴스와 공시")
    r.section("facts", "뉴스가 전한 내용", essay("기사에 적힌 내용이다. 확인된 사실과 구분한다.", book.paragraphs(t["facts"])))
    r.section("checked", "공시와 맞춰 본 결과", essay("공시 원문과 하나씩 맞춰 봤다.", book.paragraphs(t["checked"])) or '<p class="note">공시와 맞춰 본 내용이 적혀 있지 않다.</p>')
    r.chapter("impact", "실적과 가치에 주는 영향")
    r.section("scale", "규모", essay("회사의 실적에 견줘 크기를 본다.", book.paragraphs(t["scale"])))
    if t["effects"]:
        r.section("effects", "바뀌는 가정", figure("가치평가의 가정과 방향", table(["가정", "방향", "이유"], [("", [esc(x["driver"]), esc(x["direction"]), book.sentence(x["reason"])]) for x in t["effects"]], left=(0, 1, 2))))
    r.section("history", "최근 실적", *past_parts(base))
    r.chapter("conclusion", "남은 점")
    r.section("limits", "확인하지 못한 점", essay("모르는 것은 모른다고 적는다.", book.items(t["unknowns"])) or '<p class="note">따로 적힌 것이 없다.</p>')
    r.chapter("appendix", "부록")
    r.section("sources", "근거 자료", book.table())
    r.section("article", "읽은 글", f'<p class="quote">{esc(n["text"])}</p>')
    return document(doc, title=KIND["news"], subtitle="뉴스 영향 보고서", points=[f"<strong>{esc(n.get('title') or '보낸 뉴스')}</strong>"], art=band(base.years if base else [], []), body=r.body())


# ---------- 종합 분석 ----------

def research(doc: dict) -> str:
    """doc: id, company, as_of, question, result(public_result 의 모양)."""
    res = doc["result"]
    book, t, r = Book(res["evidence"]), res["report"], Report()
    gaps = [f"{esc(m['area'])}: {esc(m['reason'])}" for m in res.get("missing") or []]
    r.chapter("overview", "분석 개요")
    r.section("summary", "결론", callout("부분 보고서다. 아래 영역은 빠졌거나 덜 조사했다", gaps, warn=True) if gaps else "",
              essay("질문에 대한 답을 먼저 적는다.", [f"<p><strong>{book.sentence(t['conclusion'])}</strong></p>"]))
    rows = [("", ["질문", esc(doc["question"])]), ("", ["기준일", doc["as_of"]]), ("", ["조사 방법", "메인 에이전트가 일을 나누고 세 전문 에이전트가 뉴스·규제, 공시·재무, 사업을 따로 조사했다"]),
            ("", ["읽은 범위", "공시는 원문, 뉴스는 제목과 요약만 읽었다"]), ("", ["걸린 시간과 비용", f"{float(res.get('seconds') or 0):.0f}초 · ${float(res.get('cost_usd') or 0):.2f} (모델 {esc(res.get('model') or '')})"])]
    r.section("basis", "질문과 기준", figure("분석 기준", table(["항목", "내용"], rows, left=(0, 1))))
    r.chapter("findings", "조사 결과")
    for key, name, note in (("news_regulation", "뉴스와 규제", "보도와 정책에서 확인한 내용이다."), ("filings_finance", "공시와 재무", "공시 원문에서 확인한 내용이다."), ("business_impact", "사업 영향", "사업에 무엇이 달라지는지 본다.")):
        r.section(key.replace("_", "-"), name, essay(note, book.paragraphs(t[key])) or '<p class="note">적힌 내용이 없다.</p>')
    r.chapter("conclusion", "남은 점")
    r.section("conflicts", "자료끼리 어긋나는 점", essay("두 자료가 다르면 둘 다 적는다.", book.items(t["conflicts"])) or '<p class="note">보고서가 짚은 어긋나는 점이 없다.</p>')
    r.section("limits", "확인하지 못한 점", essay("모르는 것은 모른다고 적는다.", book.items(t["unknowns"])) or '<p class="note">따로 적힌 것이 없다.</p>')
    r.chapter("appendix", "부록")
    r.section("sources", "근거 자료", book.table())
    used = [("", [esc(name), n0(u["calls"]), f"${float(u['cost_usd']):.3f}"]) for name, u in (res.get("usage_by_agent") or {}).items()]
    r.section("usage", "에이전트별 비용", figure("에이전트별 비용", table(["에이전트", "호출", "비용"], used)) if used else "")
    return document(doc, title=KIND["research"], subtitle="종합 분석 · " + esc(doc["question"]), points=[], art=band([], []), body=r.body())


def render(doc: dict) -> str:
    """완성된 문서(공개용 JSON) → HTML. 다 만들지 않은 문서는 ValueError."""
    if doc["kind"] == "research":
        if not (doc.get("result") or {}).get("report"):
            raise ValueError("보고서가 없는 종합 분석")
        return research(doc)
    if doc["status"] != "done":
        raise ValueError("아직 완성되지 않은 보고서")
    return {"valuation": valuation, "news": news}[doc["kind"]](doc)

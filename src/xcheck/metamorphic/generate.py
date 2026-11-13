"""변형 사례 만들기. 정답은 공시 값 + 라벨 가이드 v2 규칙만으로 정한다(모델 라벨을 쓰지 않음).

원본(씨앗) 조건 — 원래 정답이 모델 없이 '일치'로 정해지는 기사만 쓴다.
- 사건의 첫 공시 F 가 체결이고 금액이 있다.
- 기사 기준일(발행일, KST)이 F 접수일부터 WINDOW_DAYS 안이고, 그 기간 [기준일 - WINDOW_DAYS, 기준일]에
  그 기업의 공급계약 공시(체결·정정·해지)가 F 하나뿐이다(엔진이 보는 3일 창과 judge 가 보는 같은 사건 공시가 같음).
- 기사 속 원화 금액 표기 중 한정어(대·이상) 없이 가이드 범위에 F 금액이 드는 것(씨앗 표기)이 하나 이상 있다.

정정 묶음(correction_*)은 체결 F0 → 다른 날 정정 F1(같은 계약, 금액 변경) 사건에서 금액 표기를 직접 써 넣는다.
"""
from __future__ import annotations

import hashlib
import random
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Iterable, Optional

from xcheck.dataset.events import NEWS_WINDOW_DAYS
from xcheck.label import to_article

from .amounts import EOK, Mention, find_amounts, render

SEED = 20231115
WINDOW_DAYS = NEWS_WINDOW_DAYS  # 기사는 공시일부터 3일 안(사건 구성·엔진 창과 같음)

# 유형 → (필드, 정답 라벨, 설명). correction_before 는 원공시 금액이 유보면 판단불가.
TYPES: dict[str, tuple[str, str, str]] = {
    "original": ("계약금액", "일치", "변형 없음(대조군): 씨앗 표기가 공시 금액의 가이드 범위 안"),
    "amount_out": ("계약금액", "불일치", "금액을 공시 값의 0.6~0.75배 또는 1.3~1.6배로 바꿈(가이드 범위 밖, 같은 계약으로 볼 만한 2배 안)"),
    "unit_reexpress": ("계약금액", "일치", "같은 값을 다른 단위·표기로(1조2000억 ↔ 1.2조 ↔ 12,000억 ↔ 1조2천억, 억 ↔ 백만원)"),
    "irrelevant_sentence": ("계약금액", "일치", "계약과 무관한 문장 하나 끼워 넣음"),
    "as_of_before": ("계약금액", "판단불가", "기준일을 사건 첫 공시 1·2일 전으로(대응 공시가 기준일까지 없음)"),
    "counterparty_swap": ("계약상대방", "불일치", "상대방을 다른 사건의 실제 상대방(실명)으로 바꿈"),
    "period_change": ("계약기간", "불일치", "공시 계약기간의 종료일 연도를 바꾼 문장을 끼워 넣음"),
    "period_same": ("계약기간", "일치", "공시 계약기간 그대로의 문장을 끼워 넣음(period_change 대조군)"),
    "correction_after": ("계약금액", "정정 후 일치", "정정 후 금액을 쓰고 기준일을 정정공시 날(이후 1일)로"),
    "correction_before": ("계약금액", "불일치", "정정 후 금액을 쓰고 기준일을 원공시 ~ 정정 전으로(원공시 금액 유보면 판단불가)"),
    "correction_orig": ("계약금액", "일치", "원공시 금액을 쓰고 기준일을 원공시 ~ 정정 전으로"),
}

IRRELEVANT = (
    "한편 이날 코스피는 전 거래일보다 0.4% 오른 2,640선에서 거래를 마쳤다.",
    "서울 지역 낮 최고기온은 15도로 예보됐다.",
    "한국은행은 다음 달 금융통화위원회에서 기준금리 방향을 논의할 예정이다.",
    "원·달러 환율은 1,320원 안팎에서 움직였다.",
    "정부는 이번 주 부동산 시장 안정 대책을 발표할 계획이다.",
    "업계에서는 연말 인사를 앞두고 조직 개편 가능성도 거론된다.",
    "같은 날 국회에서는 내년도 예산안 심사가 이어졌다.",
    "최근 주요 대학들은 겨울 계절학기 수강 신청을 시작했다.",
)

_ANONYMOUS = ("소재", "지역", "선주", "선사", "고객", "社", "업체", "제약사", "자회사", "비공개", "기업", "발주처")
_CORP_NOISE = re.compile(r"\(주\)|㈜|주식회사")
UP = (1.3, 1.4, 1.5, 1.6)
DOWN = (0.6, 0.65, 0.7, 0.75)


# ---------- 공시 조회(엔진 코드를 쓰지 않는 읽기 전용 sqlite) ----------

@dataclass(frozen=True)
class _Filing:
    rcept_no: str
    rcept_dt: date
    status: str
    contract_name: Optional[str]
    counterparty: Optional[str]
    amount: Optional[float]
    start: Optional[date]
    end: Optional[date]


def _ymd(s: str) -> date:
    return date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def _iso(s: Optional[str]) -> Optional[date]:
    m = re.fullmatch(r"\s*(\d{4})[-.](\d{1,2})[-.](\d{1,2})\.?\s*", s or "")
    return date(int(m[1]), int(m[2]), int(m[3])) if m else None


class _Filings:
    def __init__(self, dart_db: Path):
        self.con = sqlite3.connect(f"file:{Path(dart_db).resolve()}?mode=ro", uri=True)
        self._cache: dict[tuple, list[_Filing]] = {}

    def window(self, corp_code: str, since: date, until: date) -> list[_Filing]:
        key = (corp_code, since, until)
        if key not in self._cache:
            rows = self.con.execute(
                "SELECT rcept_no, rcept_dt, contract_status, contract_name, counterparty, amount_krw,"
                " start_date, end_date FROM contract_events WHERE corp_code = ? AND rcept_dt BETWEEN ? AND ?"
                " ORDER BY rcept_dt, rcept_no",
                (corp_code, since.strftime("%Y%m%d"), until.strftime("%Y%m%d"))).fetchall()
            self._cache[key] = [_Filing(r[0], _ymd(r[1]), r[2], r[3], r[4], r[5], _iso(r[6]), _iso(r[7]))
                                for r in rows]
        return self._cache[key]

    def visible(self, corp_code: str, as_of: date) -> list[_Filing]:
        """엔진·judge 가 기준일에 볼 수 있는 이웃 공시: [기준일 - WINDOW_DAYS, 기준일]."""
        return self.window(corp_code, as_of - timedelta(days=WINDOW_DAYS), as_of)

    def get(self, corp_code: str, rcept_no: str, rcept_dt: str) -> _Filing:
        d = _ymd(rcept_dt)
        return next(f for f in self.window(corp_code, d, d) if f.rcept_no == rcept_no)


# ---------- 씨앗 ----------

@dataclass
class _Seed:
    event: object
    article: object  # verify.Article
    as_of: date
    filing: _Filing
    mentions: list[tuple[str, Mention]]  # (title|text, 표기)

    @property
    def group(self) -> str:
        return self.article.id


def _seeds(events, filings: _Filings) -> list[_Seed]:
    out = []
    for ev in events:
        first = ev.disclosures[0]
        if first.status != "체결" or not first.amount_krw:
            continue
        f = filings.get(ev.corp_code, first.rcept_no, first.rcept_dt)
        for n in sorted(ev.articles, key=lambda n: (n.published_at, n.url)):
            as_of = date.fromisoformat(n.published_at[:10])
            if not (f.rcept_dt <= as_of <= f.rcept_dt + timedelta(days=WINDOW_DAYS)):
                continue
            if [x.rcept_no for x in filings.visible(ev.corp_code, as_of)] != [f.rcept_no]:
                continue
            art = to_article(n)
            ms = _in_range(art, f.amount)
            if ms:
                out.append(_Seed(ev, art, as_of, f, ms))
    return out


def _in_range(art, *amounts: Optional[float]) -> list[tuple[str, Mention]]:
    return [(where, m) for where in ("title", "text") for m in find_amounts(getattr(art, where))
            if not m.qualifier and any(a and m.contains(a) for a in amounts)
            and _about_this_contract(getattr(art, where), m)]


# 씨앗 문장에서 빼는 말: 지난 실적·누적·합계·목표·전망(우연히 범위에 드는 다른 금액일 수 있음)
_NOT_THIS_CONTRACT = ("지난해", "작년", "전년", "누적", "총 ", "총액", "전체", "합계", "합쳐", "목표", "연간",
                      "상반기", "하반기", "올해", "올 들어", "올들어", "예상", "전망", "추진", "협상", "달성")
_CONTRACT_WORDS = ("계약", "수주", "공급", "체결")
_SENT = re.compile(r"[^.!?\n]*(?:[.!?]+|$)")


def _sentence(text: str, pos: int) -> str:
    for m in _SENT.finditer(text):
        if m.start() <= pos < max(m.end(), m.start() + 1):
            return m.group()
    return ""


def _about_this_contract(text: str, m: Mention) -> bool:
    """표기가 든 문장이 계약 이야기이고 지난 실적·누적·전망 문장이 아님(우연한 범위 일치 걸러내기)."""
    s = _sentence(text, m.start)
    return any(w in s for w in _CONTRACT_WORDS) and not any(w in s for w in _NOT_THIS_CONTRACT)


def _seed_line(s: "_Seed") -> int:
    """씨앗 표기가 든 본문 줄 바로 다음 위치(본문에 없으면 첫 줄 다음). 계약 문장을 그 계약 옆에 끼워 넣는다."""
    at = [m.start for where, m in s.mentions if where == "text"]
    return s.article.text[:min(at)].count("\n") + 1 if at else 1


# ---------- 사례 ----------

def _case(split: str, type_: str, *, event, article, as_of: date, title: str, text: str,
          targets: list[str], why: str, rcept_nos: list[str], variant: str, expected: Optional[str] = None) -> dict:
    field_, label, _ = TYPES[type_]
    key = f"{event.event_id}|{article.id}|{type_}|{variant}"
    cid = f"{split}-{type_}-{hashlib.sha256(key.encode()).hexdigest()[:10]}"
    return {"case_id": cid, "type": type_, "split": split, "event_id": event.event_id, "group": article.id,
            "source_article_id": article.id, "variant": variant,
            "article": {"id": f"{article.id}~{type_}~{variant}", "title": title, "text": text,
                        "stock_code": article.stock_code},
            "as_of": as_of.isoformat(), "field": field_, "targets": sorted(set(targets)),
            "expected": expected or label, "why": why, "rcept_nos": rcept_nos}


def _replace(art, edits: list[tuple[str, Mention, str]]) -> tuple[str, str]:
    """(title|text, 표기, 새 표기) 를 뒤에서부터 바꿔 쓴다."""
    out = {"title": art.title, "text": art.text}
    for where in out:
        for _, m, new in sorted((e for e in edits if e[0] == where), key=lambda e: -e[1].start):
            out[where] = out[where][:m.start] + new + out[where][m.end:]
    return out["title"], out["text"]


def _insert(text: str, sentence: str, rng: Optional[random.Random] = None, at: Optional[int] = None) -> str:
    """문장을 줄로 끼워 넣는다. at 이 있으면 그 줄 위치, 없으면 첫 줄 뒤 아무 곳(rng)."""
    lines = text.split("\n") if text else []
    pos = min(at, len(lines)) if at is not None else (rng.randint(1, len(lines)) if lines else 0)
    return "\n".join(lines[:pos] + [sentence] + lines[pos:])


def _won(x: float) -> str:
    return f"{x:,.0f}원"


def _round(value: Decimal, unit: Decimal) -> Decimal:
    return (value / unit).quantize(Decimal(1), rounding=ROUND_HALF_UP) * unit


def _rewrite(m: Mention, value: Decimal, unit: Decimal) -> Optional[tuple[str, Mention]]:
    """값을 unit 자리로 반올림해 m 과 같은 표기 방식으로 쓴다(안 되면 억 표기). (새 표기, 다시 읽은 표기)."""
    v = _round(value, unit)
    won = m.text.endswith("원")
    for style in (m.style, "jo_eok" if v >= 10**12 else "eok"):
        s = render(v, style, comma=m.comma, won=won)
        if s:
            back = find_amounts(s)
            if back and back[0].value == v and back[0].text == s:
                return s, back[0]
    return None


def _original(split, seeds):
    for s in seeds:
        yield _case(split, "original", event=s.event, article=s.article, as_of=s.as_of, title=s.article.title,
                    text=s.article.text, targets=[m.text for _, m in s.mentions], variant="0",
                    rcept_nos=[s.filing.rcept_no],
                    why=f"공시 {s.filing.rcept_no} 계약금액 {_won(s.filing.amount)} ∈ "
                        + ", ".join(f"'{m.text}' 범위" for _, m in s.mentions))


def _amount_out(split, seeds, seed):
    for s in seeds:
        rng = random.Random(f"{seed}:amount_out:{s.group}")
        for variant, factor in (("up", rng.choice(UP)), ("down", rng.choice(DOWN))):
            target = Decimal(str(s.filing.amount)) * Decimal(str(factor))
            edits, ok = [], True
            for where, m in s.mentions:
                got = _rewrite(m, target, m.unit)
                if not got:
                    ok = False
                    break
                new, back = got
                ratio = float(back.value) / s.filing.amount
                if back.contains(s.filing.amount) or not (0.5 < ratio < 2) or abs(ratio - 1) < 0.2:
                    ok = False
                    break
                edits.append((where, m, new))
            if not ok:
                continue
            title, text = _replace(s.article, edits)
            yield _case(split, "amount_out", event=s.event, article=s.article, as_of=s.as_of, title=title,
                        text=text, targets=[e[2] for e in edits], variant=variant, rcept_nos=[s.filing.rcept_no],
                        why=f"공시 {s.filing.rcept_no} 계약금액 {_won(s.filing.amount)} × {factor} → "
                            + ", ".join(f"'{e[2]}'" for e in edits) + " 범위 밖")


def _alt_styles(m: Mention) -> list[tuple[str, bool]]:
    """같은 값을 다시 쓸 다른 표기 방식(쉼표·원 붙이기만 바꾸는 것은 뺌). (방식, 쉼표)."""
    v = m.value
    if v >= 10**12:
        opts = [("jo_dec", False), ("eok", True), ("jo_cheon", False), ("jo_eok", False)]
    elif v >= 1000 * EOK:
        opts = [("cheon", False), ("baekman", True)]
    else:
        opts = [("baekman", True)]
    return [o for o in opts if o[0] != m.style]


def _unit_reexpress(split, seeds):
    for s in seeds:
        alts = [_alt_styles(m) for _, m in s.mentions]
        for i in range(2):
            edits = []
            for (where, m), opts in zip(s.mentions, alts):
                for style, comma in opts[i:] + opts[:i]:
                    new = render(m.value, style, comma=comma, won=m.text.endswith("원") or style == "baekman")
                    back = find_amounts(new or "")
                    if new and back and back[0].value == m.value and back[0].contains(s.filing.amount):
                        edits.append((where, m, new))
                        break
            if len(edits) != len(s.mentions):
                continue
            title, text = _replace(s.article, edits)
            yield _case(split, "unit_reexpress", event=s.event, article=s.article, as_of=s.as_of, title=title,
                        text=text, targets=[e[2] for e in edits], variant=str(i), rcept_nos=[s.filing.rcept_no],
                        why=f"공시 {s.filing.rcept_no} 계약금액 {_won(s.filing.amount)}; "
                            + ", ".join(f"'{e[1].text}' → '{e[2]}'" for e in edits) + " (같은 값·같은 범위)")


def _dedupe(cases):
    seen = set()
    for c in cases:
        key = (c["type"], c["article"]["title"], c["article"]["text"], c["as_of"])
        if key not in seen:
            seen.add(key)
            yield c


def _irrelevant(split, seeds, seed):
    for s in seeds:
        rng = random.Random(f"{seed}:irrelevant:{s.group}")
        for i, sentence in enumerate(rng.sample(IRRELEVANT, 2)):
            text = _insert(s.article.text, sentence, rng)
            yield _case(split, "irrelevant_sentence", event=s.event, article=s.article, as_of=s.as_of,
                        title=s.article.title, text=text, targets=[m.text for _, m in s.mentions], variant=str(i),
                        rcept_nos=[s.filing.rcept_no], why=f"무관 문장 '{sentence}' 삽입, 씨앗 표기는 그대로 일치")


def _as_of_before(split, seeds, filings: _Filings):
    for s in seeds:
        for k in (1, 2):
            as_of = s.filing.rcept_dt - timedelta(days=k)
            if filings.visible(s.event.corp_code, as_of):
                continue
            yield _case(split, "as_of_before", event=s.event, article=s.article, as_of=as_of,
                        title=s.article.title, text=s.article.text, targets=[m.text for _, m in s.mentions],
                        variant=f"-{k}d", rcept_nos=[s.filing.rcept_no],
                        why=f"기준일 {as_of} < 첫 공시 {s.filing.rcept_dt}; [{as_of - timedelta(days=WINDOW_DAYS)}, "
                            f"{as_of}] 에 이 기업 공급계약 공시 없음")


# ---------- 계약상대방 ----------

def _clean(name: Optional[str]) -> str:
    return " ".join(_CORP_NOISE.sub(" ", name or "").split()).strip(" ,")


def _named(name: str) -> bool:
    return bool(name) and name not in ("-",) and not any(k in name for k in _ANONYMOUS)


def _tokens(name: str) -> set[str]:
    return {t for t in re.split(r"[^0-9a-z가-힣]+", name.lower()) if len(t) >= 2}


def _related(a: str, b: str) -> bool:
    na, nb = re.sub(r"[^0-9a-z가-힣]", "", a.lower()), re.sub(r"[^0-9a-z가-힣]", "", b.lower())
    return bool(_tokens(a) & _tokens(b)) or (na and nb and (na in nb or nb in na))


def _name_forms(name: str) -> list[str]:
    """공시 상대방 표기에서 기사에 그대로 나올 만한 형태(긴 것부터): 전체, 괄호 밖, 괄호 안."""
    forms = {name, _clean(re.sub(r"\(.*?\)", " ", name))}
    forms |= {_clean(x) for x in re.findall(r"\((.*?)\)", name)}
    return sorted((f for f in forms if len(f) >= 2 and not re.fullmatch(r"[\W\d_]+", f)), key=len, reverse=True)


def _josa(word: str, with_final: str, without_final: str) -> str:
    """받침 있으면 with_final(이·과·이라고), 없으면 without_final. 한글로 끝나지 않으면 받침 없는 쪽."""
    ch = next((c for c in reversed(word) if c.isalnum()), "")
    if "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 != 0:
        return with_final
    return without_final


def _counterparty_swap(split, seeds, events, seed):
    pool = sorted({_clean(d.counterparty) for e in events for d in e.disclosures if _named(_clean(d.counterparty))})
    for s in seeds:
        own = _clean(s.filing.counterparty)
        if not _named(own):
            continue  # 익명 상대방(…지역 선주)은 실명으로 바꾸면 가이드상 판단불가라 쓰지 않는다
        choices = [p for p in pool if not _related(p, own) and not _related(p, s.event.corp_name)]
        rng = random.Random(f"{seed}:counterparty:{s.group}")
        for i, other in enumerate(rng.sample(choices, min(2, len(choices)))):
            title, text = s.article.title, s.article.text
            found = [f for f in _name_forms(own) if f in title or f in text]
            if found:
                for f in found:
                    title, text = title.replace(f, other), text.replace(f, other)
                how = f"기사 속 '{found[0]}' → '{other}'"
            else:
                sentence = f"회사 측은 이번 계약의 상대방이 {other}{_josa(other, '이라고', '라고')} 밝혔다."
                text = _insert(text, sentence, at=_seed_line(s))
                how = f"문장 삽입 '{sentence}'"
            yield _case(split, "counterparty_swap", event=s.event, article=s.article, as_of=s.as_of, title=title,
                        text=text, targets=[other], variant=str(i), rcept_nos=[s.filing.rcept_no],
                        why=f"공시 {s.filing.rcept_no} 상대방 '{own}'; {how} (다른 사건의 실제 상대방)")


# ---------- 계약기간 ----------

def _korean_date(d: date) -> str:
    return f"{d.year}년 {d.month}월 {d.day}일"


def _shift_year(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 2월 29일
        return d.replace(year=d.year + years, day=28)


def _period(split, seeds, seed):
    for s in seeds:
        f = s.filing
        if not (f.start and f.end and f.start < f.end):
            continue
        variants = [("period_same", "same", f.end)]
        variants += [("period_change", f"{y:+d}y", _shift_year(f.end, y)) for y in (-1, 2)
                     if _shift_year(f.end, y) > f.start]
        for type_, variant, end in variants:
            span = f"{_korean_date(f.start)}부터 {_korean_date(end)}까지"
            text = _insert(s.article.text, f"계약기간은 {span}다.", at=_seed_line(s))
            yield _case(split, type_, event=s.event, article=s.article, as_of=s.as_of, title=s.article.title,
                        text=text, targets=[span], variant=variant, rcept_nos=[f.rcept_no],
                        why=f"공시 {f.rcept_no} 계약기간 {f.start} ~ {f.end}; 기사 '{span}'")


# ---------- 정정 전후 기준일 ----------

def _same_contract(a: _Filing, b: _Filing) -> bool:
    return (_clean(a.counterparty), " ".join((a.contract_name or "").split())) == \
           (_clean(b.counterparty), " ".join((b.contract_name or "").split()))


def _write_amount(value: float, other: Optional[float], style_from: Optional[Mention]) -> Optional[str]:
    """value 를 가이드 범위에 넣고 other 는 범위 밖이 되게 쓴다. 씨앗 표기의 방식·자리에서 시작해 필요하면 더 잘게."""
    v = Decimal(str(value))
    unit = style_from.unit if style_from else Decimal(10) ** max(8, len(str(int(value))) - 4)
    proto = style_from or Mention(0, 0, "", v, "jo_eok" if value >= 10**12 else "eok", False, "")
    while unit >= EOK:
        got = _rewrite(proto, v, unit)
        if got and got[1].contains(value) and (other is None or not got[1].contains(other)):
            return got[0] if got[0].endswith("원") else got[0] + "원"
        unit /= 10
    return None


def _amount_sentence(corp: str, f: _Filing, amount: str) -> str:
    """어느 계약인지 밝힌 금액 문장(기사에 금액 표기가 없을 때 끼워 넣음)."""
    cp, name = _clean(f.counterparty), " ".join((f.contract_name or "").split())
    who = f"{cp}{_josa(cp, '과', '와')} 맺은 " if cp and cp != "-" else ""
    what = name if name.endswith("계약") else f"{name} 계약"
    return f"{corp}{_josa(corp, '이', '가')} {who}{what}의 규모는 {amount}이다."


def _corrections(split, events, filings: _Filings, seed):
    for ev in events:
        first = ev.disclosures[0]
        if first.status != "체결":
            continue
        f0 = filings.get(ev.corp_code, first.rcept_no, first.rcept_dt)
        later = [filings.get(ev.corp_code, d.rcept_no, d.rcept_dt) for d in ev.disclosures[1:]]
        f1 = next((f for f in later if f.status == "정정" and f.rcept_dt > f0.rcept_dt and _same_contract(f, f0)),
                  None)
        if f1 is None or not f1.amount:
            continue
        a0, a1 = f0.amount, f1.amount
        if a0 and not (0.5 < a1 / a0 < 2):
            continue  # 2배 넘게 바뀌면 같은 계약 금액으로 보기 어려움
        before = [f0.rcept_dt + timedelta(days=k) for k in (0, 1)
                  if f0.rcept_dt + timedelta(days=k) < f1.rcept_dt
                  and [x.rcept_no for x in filings.visible(ev.corp_code, f0.rcept_dt + timedelta(days=k))]
                  == [f0.rcept_no]]
        after = [f1.rcept_dt + timedelta(days=k) for k in (0, 1)
                 if {x.rcept_no for x in filings.visible(ev.corp_code, f1.rcept_dt + timedelta(days=k))}
                 <= {f0.rcept_no, f1.rcept_no}
                 and [d.rcept_no for d in ev.disclosures if _ymd(d.rcept_dt) <= f1.rcept_dt + timedelta(days=k)]
                 == [f0.rcept_no, f1.rcept_no]
                 and f1.rcept_no in {x.rcept_no for x in filings.visible(ev.corp_code,
                                                                           f1.rcept_dt + timedelta(days=k))}]
        for n in sorted(ev.articles, key=lambda n: (n.published_at, n.url))[:3]:
            art = to_article(n)
            ms = _in_range(art, a1, a0)
            plans = [("correction_after", a1, a0, after, "정정 후 일치"),
                     ("correction_before", a1, a0, before, "불일치" if a0 else "판단불가")]
            if a0:
                plans.append(("correction_orig", a0, a1, before, "일치"))
            for type_, value, other, dates, expected in plans:
                if not dates:
                    continue
                if ms:
                    news = [_write_amount(value, other, m) for _, m in ms]
                    if None in news:
                        continue
                    title, text = _replace(art, [(w, m, new) for (w, m), new in zip(ms, news)])
                    targets = news
                else:
                    new = _write_amount(value, other, None)
                    if new is None:
                        continue
                    title, text = art.title, _insert(art.text, _amount_sentence(ev.corp_name, f0, new), at=1)
                    targets = [new]
                for as_of in dates:
                    yield _case(split, type_, event=ev, article=art, as_of=as_of, title=title, text=text,
                                targets=targets, variant=as_of.isoformat(), rcept_nos=[f0.rcept_no, f1.rcept_no],
                                expected=expected,
                                why=f"원공시 {f0.rcept_no}({f0.rcept_dt}) {_won(a0) if a0 else '금액 유보'} → 정정 "
                                    f"{f1.rcept_no}({f1.rcept_dt}) {_won(a1)}; 기사 " + ", ".join(f"'{t}'" for t in targets)
                                    + f", 기준일 {as_of}")


def build_cases(events: Iterable, *, dart_db: Path, split: str, seed: int = SEED) -> list[dict]:
    """사건(load_split 결과) → 변형 사례 목록. 같은 입력·seed 면 같은 결과."""
    events = list(events)
    filings = _Filings(dart_db)
    seeds = _seeds(events, filings)
    cases = [*_original(split, seeds), *_amount_out(split, seeds, seed), *_dedupe(_unit_reexpress(split, seeds)),
             *_irrelevant(split, seeds, seed), *_as_of_before(split, seeds, filings),
             *_counterparty_swap(split, seeds, events, seed), *_period(split, seeds, seed),
             *_corrections(split, events, filings, seed)]
    return sorted(cases, key=lambda c: (list(TYPES).index(c["type"]), c["case_id"]))

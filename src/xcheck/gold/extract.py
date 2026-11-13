"""기사 제목·본문 → 숫자 주장(금액·매출액 대비 비율·계약기간). 정규식 + 주변 문맥 규칙.

필드와 kind 는 표현 앞(같은 절, 앞 숫자 표현 뒤부터)과 뒤(다음 쉼표·숫자 표현까지) 문맥의 낱말로 정한다.
- 앞쪽 가장 가까운 낱말이 실적·주가·투자 등이면(또는 앞에 낱말이 없고 뒤 첫 낱말이 그렇다면) 필드 "범위 밖".
- 앞뒤에 누적·합계 낱말이 있으면 kind "누적·합계", 전망 낱말이 있으면 "전망·추정". 둘 다 정답은 판단불가.
범위 밖 표현도 기록한다(라벨 판단불가, reason out_of_scope:<낱말>) — 정규식이 무엇을 거르는지 보이도록.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .numbers import (FX_RE, KRW_RE, LOWER_RE, PERIOD_RE, RATIO_RE, UPPER_RE, Amount, Period, Ratio,
                      currency_code, fx_value, krw_value, make_range, parse_ratio, period_from_match,
                      qualifier_of)

AMOUNT, RATIO, PERIOD, OUT = "계약금액", "매출액 대비 비율", "계약기간", "범위 밖"
FACT, FORECAST, AGGREGATE = "사실", "전망·추정", "누적·합계"

OUT_WORDS = ("수주잔고", "수주 잔고", "잔고", "매출", "영업이익", "영업익", "영업손실", "순이익", "순손실", "당기순",
             "이익", "손실", "시가총액", "시총", "주가", "목표가", "주당", "투자", "자본", "부채", "배당", "예산", "현금",
             "자산", "차입", "증자", "회사채", "보조금", "출자", "인수", "지분", "연봉", "기금", "펀드", "거래일",
             "거래되", "종가", "오른", "내린", "올라", "상승", "하락", "분양", "매매가", "전세", "시세", "집값")
AGG_WORDS = ("누적", "누계", "올해", "올 들어", "올들어", "연간", "상반기", "하반기", "분기", "지금까지", "그간",
             "전체", "총사업비", "총 사업비", "사업비", "합계", "합산", "합치면", "합친", "더하면", "컨소시엄",
             "공동수주", "공동 수주", "수주 실적", "수주실적", "에서만", "잇달아", "연이어")
FORECAST_WORDS = ("전망", "예상", "추정", "추산", "추진 중", "추진하", "추진한", "추진할", "추진해", "추진키로", "협상",
                  "우선협상", "유력", "기대", "목표", "검토",
                  "입찰", "관측", "가능성", "의향서", "양해각서", "MOU", "잠재", "노린", "도전", "할 경우", "될 경우",
                  "임박", "눈앞", "가시화")
CONTRACT_WORDS = ("계약", "수주", "공급", "납품", "수출", "따내", "따냈", "체결", "일감", "잭팟", "발주", "판매")
PERIOD_WORDS = ("계약", "공급", "납품", "인도", "공사", "기간", "완공", "준공", "수행", "건조")
# 앞선·다른 계약을 말하는 낱말: 값이 안 맞아도 불일치로 단정하지 않는다(판단불가 other_contract_hint).
PAST_RE = re.compile(r"지난\s?\d{1,2}월|지난해|작년|지난달|기존|앞서|당시|첫 계약|이전")
RATIO_BLOCK = ("비중", "점유율", "이익률", "증가", "감소", "성장", "늘", "줄", "상승", "하락", "급등", "급락", "올랐",
               "내렸", "지분")
RATIO_BASE_OTHER = ("예상", "전망", "추정", "올해", "내년", "금년")
# 단위 없이 조·억 뒤에 바로 붙으면 금액이 아니다("1억명", "3억개").
NOT_AMOUNT_AFTER = re.compile(r"(?:톤|명|주|배럴|개|건|척|가구|세대|회|평|곳|마리|켤레|장|병|봉|㎡|㎾|MW|GW|kW)")

_WORD_RE = {name: re.compile("|".join(re.escape(w) for w in sorted(ws, key=len, reverse=True)))
            for name, ws in (("out", OUT_WORDS), ("agg", AGG_WORDS), ("fc", FORECAST_WORDS),
                             ("ct", CONTRACT_WORDS))}
_CLAUSE = re.compile(r"[,，;·…]|\.\.+|(?:며|고|면서|는데|지만)\s")
_DIGEST = re.compile(r"^\s*◇\s?([^=]{1,30})=")
_SENT = re.compile(r"(?<=[.!?。])\s+|\n")


@dataclass
class Claim:
    source: str  # title / text
    start: int  # source 문자열 안 위치
    end: int
    span: str
    field: str  # 계약금액 / 매출액 대비 비율 / 계약기간 / 범위 밖
    kind: str = FACT
    reason: str = ""  # 범위 밖·판단불가 사유 코드
    amount: Amount | None = None
    ratio: Ratio | None = None
    period: Period | None = None
    hint: str = ""  # 앞선·다른 계약 낱말(지난 3월, 기존 …)

    @property
    def value(self):
        if self.amount:
            return self.amount.value
        if self.ratio:
            return self.ratio.value
        return self.period.describe() if self.period else None

    @property
    def unit(self) -> str | None:
        if self.amount:
            return "원" if self.amount.currency == "KRW" else self.amount.currency
        return "%" if self.ratio else None


def _sentences(s: str):
    pos = 0
    for m in _SENT.finditer(s):
        yield pos, s[pos:m.start()]
        pos = m.end()
    yield pos, s[pos:]


def _nearest(kind: str, seg: str):
    ms = list(_WORD_RE[kind].finditer(seg))
    return ms[-1] if ms else None


def _first(kind: str, seg: str):
    return _WORD_RE[kind].search(seg)


def _lead(sent: str, start: int, prev_end: int) -> str:
    """표현 앞 같은 절. 앞 숫자 표현 뒤부터 보되, 거기에 낱말이 없으면 절 처음부터 본다."""
    def clause(seg: str) -> str:
        cuts = list(_CLAUSE.finditer(seg))
        return seg[cuts[-1].end():] if cuts else seg

    near = clause(sent[prev_end:start])
    if _nearest("out", near) or _nearest("ct", near):
        return near
    return clause(sent[:start])


def _tail(sent: str, end: int, next_start: int) -> str:
    """표현 뒤 같은 절(괄호 안 덧말은 뺀다)."""
    seg = sent[end:min(next_start, end + 30)]
    seg = re.sub(r"\([^)]*\)?", "", seg)
    cut = _CLAUSE.search(seg)
    return seg[:cut.start()] if cut else seg


def _amount_context(lead: str, tail: str) -> tuple[str, str, str]:
    """(field, kind, reason)."""
    out_lead, ct_lead = _nearest("out", lead), _nearest("ct", lead)
    if out_lead and (not ct_lead or out_lead.end() > ct_lead.end()):
        return OUT, FACT, f"out_of_scope:{out_lead.group()}"
    if not out_lead and not ct_lead:
        out_tail = _first("out", tail)
        if out_tail and not _first("ct", tail):
            return OUT, FACT, f"out_of_scope:{out_tail.group()}"
    # 뒤 문맥: 누적 낱말은 첫 계약 낱말 앞까지("누적 수주"), 전망 낱말은 첫 계약 낱말 바로 뒤까지("수주 임박").
    # 제목처럼 구두점 없이 이어 붙인 다음 구("…수주 올해 수주목표 달성")는 보지 않는다.
    ct = _first("ct", tail)
    tails = {"agg": tail[:ct.start()] if ct else tail, "fc": tail[:ct.end() + 6] if ct else tail}
    for kind, name in (("agg", AGGREGATE), ("fc", FORECAST)):
        hit = _first(kind, lead) or _first(kind, tails[kind])
        if hit:
            return AMOUNT, name, f"kind:{hit.group()}"
    return AMOUNT, FACT, ""


def _overlaps(a: tuple[int, int], taken: list[tuple[int, int]]) -> bool:
    return any(a[0] < e and s < a[1] for s, e in taken)


def _raw_matches(sent: str):
    """문장 안 숫자 표현 (start, end, kind, payload). 외화를 먼저 잡고 겹치는 원화는 버린다."""
    found: list[tuple[int, int, str, object]] = []
    taken: list[tuple[int, int]] = []

    for m in FX_RE.finditer(sent):
        cur = currency_code(m["cur"] or m["pfx"] or "")
        if not cur or not (m["cur"] or (m["pfx"] or "").strip()):
            continue
        start = m.start("pfx") if m["pfx"] else m.start("parts")
        end = m.end()
        after = sent[end:]
        q = "대" if m["dae"] else ("여" if m["yeo"] or "여" in m["parts"] else "")
        if not q:
            lo = LOWER_RE.match(after)
            if lo:
                q, end = "이상", end + lo.end()
        amt = make_range(fx_value(m["parts"]), q or ("약" if m["pre"] else ""), cur)
        found.append((start, end, "fx", amt))
        taken.append((m.start(), m.end()))

    for m in KRW_RE.finditer(sent):
        if not (m["parts"] or m["plain"]):
            continue
        start = m.start("parts") if m["parts"] else m.start("plain")
        if _overlaps((start, m.end()), taken):
            continue
        units = set(re.findall(r"[조억만兆億萬]", m["parts"] or ""))
        if not m["won"] and not (units & set("조억兆億")):
            continue  # "208만톤", "2만대" 같은 것
        after = sent[m.end():]
        if not m["won"] and not m["dae"] and NOT_AMOUNT_AFTER.match(after):
            continue
        if re.match(r"\s?(?:" + "|".join(["달러", "유로", "엔", "위안", "파운드", "불"]) + ")", after):
            continue
        value, yeo = krw_value(m)
        q, ext = qualifier_of(m, after, yeo)
        found.append((start, m.end() + ext, "krw", make_range(value, q)))
        taken.append((start, m.end() + ext))

    for m in RATIO_RE.finditer(sent):
        if not _overlaps((m.start(), m.end()), taken):
            found.append((m.start(), m.end(), "ratio", parse_ratio(m.group())))
            taken.append((m.start(), m.end()))

    for m in PERIOD_RE.finditer(sent):
        p = period_from_match(m)
        if p and not _overlaps((m.start(), m.end()), taken):
            found.append((m.start(), m.end(), "period", p))
            taken.append((m.start(), m.end()))
    return sorted(found, key=lambda x: x[0])


def _fx_has_won_twin(sent: str, start: int, end: int) -> bool:
    """외화 금액 옆에 원화 환산이 붙어 있으면(괄호 안·밖, '한화 약 …원') 원화만 뽑는다."""
    after, before = sent[end:end + 25], sent[max(0, start - 25):start]
    if re.match(r"\s?\(\s?(?:한화|원화)?\s?(?:약\s?)?[\d,.]+\s?[조억만]?", after) and "원" in after.split(")")[0]:
        return True
    if re.match(r"\s?[,，]?\s?(?:한화|원화)(?:로)?\s?(?:약\s?)?\d", after):
        return True
    if re.match(r"\s?[,，]\s?(?:약\s?)?\d[\d,.]*\s?[조억][^)]{0,8}?원", after):  # "(60억달러, 약 8조원)"
        return True
    if before.rstrip().endswith("(") and re.search(r"원\s?\($", before.rstrip()):
        return True
    return False


def _sentence_claims(source: str, base: int, sent: str) -> list[Claim]:
    raw = _raw_matches(sent)
    out: list[Claim] = []
    for i, (start, end, kind, payload) in enumerate(raw):
        prev_end = raw[i - 1][1] if i else 0
        next_start = raw[i + 1][0] if i + 1 < len(raw) else len(sent)
        lead, tail = _lead(sent, start, prev_end), _tail(sent, end, next_start)
        span = sent[start:end]
        c = Claim(source, base + start, base + end, span, AMOUNT)
        if kind in ("krw", "fx"):
            if kind == "fx" and _fx_has_won_twin(sent, start, end):
                continue
            c.amount = payload
            c.field, c.kind, c.reason = _amount_context(lead, tail)
            if c.field == AMOUNT and payload.qualifier == "이하":
                c.reason = c.reason or "upper_bound"
        elif kind == "ratio":
            c.ratio = payload
            wide = sent[max(0, start - 30):start]
            sales = list(re.finditer(r"매출", wide))
            after_sales = wide[sales[-1].end():] if sales else ""
            if not sales or any(w in after_sales for w in RATIO_BLOCK) or any(
                    w in tail[:8] for w in RATIO_BLOCK):
                c.field, c.reason = OUT, "out_of_scope:percent"
            else:
                c.field = RATIO
                if any(w in wide for w in RATIO_BASE_OTHER):
                    c.reason = "ratio_base_differs"
        else:
            if not any(w in lead + tail for w in PERIOD_WORDS):
                continue  # 같은 절에 계약 문맥이 없는 날짜·기간은 뽑지 않는다
            c.period, c.field = payload, PERIOD
            fc = _first("fc", lead) or _first("fc", tail)
            if fc:
                c.kind, c.reason = FORECAST, f"kind:{fc.group()}"
            if "목표" in lead + tail:
                c.field, c.reason = OUT, "out_of_scope:target"
        if kind != "ratio":
            past = PAST_RE.search(lead) or PAST_RE.search(tail)
            c.hint = past.group() if past else ""
        out.append(c)
    return out


def _norm(s: str) -> str:
    return re.sub(r"[\s()㈜]|주식회사", "", s or "").lower()


# 사명이 바뀐 회사의 옛 이름(기사는 옛 이름을 쓴다). 키·값 모두 _norm 형태.
FORMER_NAMES = {"삼성e&a": ("삼성엔지니어링",), "한화오션": ("대우조선해양", "대우조선"),
                "lig디펜스앤에어로스페이스": ("lig넥스원",), "hd한국조선해양": ("한국조선해양",),
                "hd현대중공업": ("현대중공업",), "hd현대일렉트릭": ("현대일렉트릭",), "hd현대미포": ("현대미포조선",)}


def _names(company) -> set[str]:
    names = {_norm(company)} if isinstance(company, str) else {_norm(c) for c in company if c}
    for n in list(names):
        names.update(FORMER_NAMES.get(n, ()))
    return {n for n in names if n}


def _other_company(sent: str, company) -> bool:
    """「◇회사=…」 요약 줄의 회사가 사건 기업(현재·상장·옛 이름)이 아니면 True."""
    m = _DIGEST.match(sent)
    if not (m and company):
        return False
    name = _norm(m.group(1))
    return bool(name) and not any(name in n or n in name for n in _names(company))


def extract_claims(title: str, text: str, company: str | tuple[str, ...] | None = None) -> list[Claim]:
    """제목 → 본문 순서로 숫자 주장을 뽑는다. 같은 필드·같은 표현은 처음 한 번만.
    company(사건 기업명, 여러 표기면 튜플)를 주면 다른 회사의 「◇회사=…」 요약 줄 표현은 범위 밖(other_company)."""
    claims: list[Claim] = []
    seen: set[tuple[str, str]] = set()
    for source, s in (("title", title or ""), ("text", text or "")):
        for base, sent in _sentences(s):
            other = _other_company(sent, company)
            for c in _sentence_claims(source, base, sent):
                if other:
                    c.field, c.kind, c.reason = OUT, FACT, "out_of_scope:other_company"
                key = (c.field, c.span)
                if key in seen:
                    continue
                seen.add(key)
                claims.append(c)
    return claims

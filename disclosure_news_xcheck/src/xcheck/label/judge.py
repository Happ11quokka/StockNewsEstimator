"""judge 라벨러 본체: 사건 → (기사, 기준일) 묶음별 judge 요청 → 엔진과 같은 Claim/Verdict.

입력 규칙(스펙 › 라벨링)
- judge 는 기사와 기준일(기사 발행일, KST)까지 접수된 같은 사건 공시의 원문 필드만 본다.
- 엔진(verify) 출력은 어디에도 넣지 않는다. 이 모듈은 xcheck.verify 의 스키마와 금액 파서만 쓴다.
- 같은 사건·같은 기준일 기사는 한 번에 묻는다(최대 MAX_ARTICLES_PER_CALL 건).
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from xcheck.config import ROOT
from xcheck.verify.amounts import parse_amount
from xcheck.verify.schema import FIELDS, Article, Claim, Evidence, Verdict

GUIDE_PATH = ROOT / ".scratch/xcheck-v1/notes/05-label-guide.md"
LABELS = ("일치", "불일치", "정정 후 일치", "판단불가")
KINDS = ("사실", "전망·추정", "누적·합계")  # verify.schema.Kind 와 같은 값
MAX_ARTICLES_PER_CALL = 6
DETAIL_DAYS = 7  # 기준일 7일 안 공시는 원문 필드 전부, 그 전 공시는 핵심 필드만
MAX_VALUE_CHARS = 500
EFFORT = "medium"  # claude-opus-5-5 는 temperature 를 받지 않는다(400). effort 고정
MAX_TOKENS = 16000
PURPOSE = "judge_label"

SCHEMA = {
    "type": "object",
    "properties": {
        "articles": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "article_id": {"type": "string"},
                    "claims": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "field": {"type": "string", "enum": list(FIELDS)},
                                "span": {"type": "string"},
                                "value": {"type": "string"},
                                "kind": {"type": "string", "enum": list(KINDS)},
                                "label": {"type": "string", "enum": list(LABELS)},
                                "evidence": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "rcept_no": {"type": "string"},
                                            "field": {"type": "string"},
                                            "value": {"type": "string"},
                                        },
                                        "required": ["rcept_no", "field", "value"],
                                        "additionalProperties": False,
                                    },
                                },
                                "reason": {"type": "string"},
                            },
                            "required": ["field", "span", "kind", "value", "label", "evidence", "reason"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["article_id", "claims"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["articles"],
    "additionalProperties": False,
}


def guide_prompt(path: Path = GUIDE_PATH) -> str:
    """라벨 가이드 문서의 judge-prompt 구간 = judge 시스템 프롬프트."""
    text = Path(path).read_text(encoding="utf-8")
    m = re.search(r"<!-- judge-prompt:start -->\n(.*?)<!-- judge-prompt:end -->", text, re.S)
    if not m:
        raise ValueError(f"라벨 가이드에 judge-prompt 구간이 없다: {path}")
    return m.group(1).strip()


# ---------- 기사 ----------

_MK_ID = re.compile(r"mk\.co\.kr/(?:\S*?/)?(\d{5,})")
_SENT_END = re.compile(r"(?<=[.!?])\s+")


def article_id(url: str) -> str:
    m = _MK_ID.search(url or "")
    return f"mk-{m.group(1)}" if m else "a-" + hashlib.sha256((url or "").encode()).hexdigest()[:12]


def article_text(news) -> str:
    """뉴스 행(제목 + 기업 문장 + 앞뒤 문맥 블록) → 중복 없는 문장 목록(줄바꿈 구분).

    문맥 블록은 서로 겹치므로 문장 단위로 한 번씩만 남긴다. 기업 문장 중 문맥에 없는 것은 끝에 붙인다.
    """
    seen: list[str] = []

    def add(block: str | None) -> None:
        for part in (block or "").split(" || "):
            for s in _SENT_END.split(part.strip()):
                s = s.strip()
                if s and s not in seen:
                    seen.append(s)

    add(news.context)
    add(news.sentences)
    return "\n".join(seen)


def to_article(news) -> Article:
    """dataset.Article(뉴스 행) → verify.Article. run_eval 도 같은 변환을 써야 주장 span 이 맞는다."""
    return Article(id=article_id(news.url), title=news.title or "", text=article_text(news),
                   stock_code=news.stock_code)


# ---------- 공시 ----------

@dataclass
class Filing:
    rcept_no: str
    rcept_dt: str  # YYYY-MM-DD
    status: str
    report_nm: str
    fields: list[tuple[str, str]]
    corrections: list[tuple[str, str, str]]  # (항목, 정정 전, 정정 후)


def _iso(yyyymmdd: str) -> str:
    return f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:8]}"


def load_filings(dart_db: Path, rcept_nos: list[str]) -> dict[str, Filing]:
    con = sqlite3.connect(f"file:{Path(dart_db).resolve()}?mode=ro", uri=True)
    try:
        q = ",".join("?" * len(rcept_nos))
        heads = con.execute(f"select rcept_no, rcept_dt, contract_status, report_nm from contract_events"
                            f" where rcept_no in ({q})", rcept_nos).fetchall()
        fields: dict[str, list] = {}
        for rno, label, value in con.execute(
                f"select rcept_no, label, value from exchange_fields where rcept_no in ({q})"
                f" order by rcept_no, seq", rcept_nos):
            if label in ("정정항목", "정정전", "정정후") or value is None or not str(value).strip():
                continue
            fields.setdefault(rno, []).append((label.strip(), str(value).strip()))
        corr: dict[str, list] = {}
        for rno, item, before, after in con.execute(
                f"select rcept_no, item, before_val, after_val from correction_items where rcept_no in ({q})"
                f" order by rcept_no, seq", rcept_nos):
            corr.setdefault(rno, []).append((item or "", before or "", after or ""))
    finally:
        con.close()
    return {r[0]: Filing(r[0], _iso(r[1]), r[2], r[3] or "", fields.get(r[0], []), corr.get(r[0], []))
            for r in heads}


_CORE = ("체결계약명", "계약금액", "매출액대비", "계약상대", "시작일", "종료일", "유보사유")


def _clip(s: str) -> str:
    s = re.sub(r"\s+", " ", s)
    return s if len(s) <= MAX_VALUE_CHARS else s[:MAX_VALUE_CHARS] + "…"


def render_filing(f: Filing, detailed: bool) -> str:
    lines = [f"[공시 {f.rcept_no} | 접수일 {f.rcept_dt} | {f.status} | {f.report_nm}]"]
    for label, value in f.fields:
        if detailed or any(k in label for k in _CORE):
            lines.append(f"- {label}: {_clip(value)}")
    for item, before, after in f.corrections:
        lines.append(f"- 정정 항목 {item}: {_clip(before)} → {_clip(after)}")
    return "\n".join(lines)


# ---------- judge 요청 ----------

@dataclass
class LabeledArticle:
    event_id: str
    split: str | None
    url: str
    as_of: str  # YYYY-MM-DD (기사 발행일, KST)
    article: Article
    verdicts: list[Verdict]
    dropped: dict[str, int] = field(default_factory=dict)

    def to_json(self) -> dict:
        return {"event_id": self.event_id, "split": self.split, "url": self.url, "as_of": self.as_of,
                "article": self.article.model_dump(), "verdicts": [v.model_dump() for v in self.verdicts],
                "dropped": self.dropped}

    @classmethod
    def from_json(cls, d: dict) -> "LabeledArticle":
        return cls(event_id=d["event_id"], split=d["split"], url=d["url"], as_of=d["as_of"],
                   article=Article.model_validate(d["article"]),
                   verdicts=[Verdict.model_validate(v) for v in d["verdicts"]], dropped=d.get("dropped", {}))


@dataclass
class JudgeCall:
    """judge 호출 한 번의 입력: 같은 사건·같은 기준일 기사 묶음 + 그날까지의 공시."""
    event: Any
    as_of: str
    news: list
    articles: list[Article]
    filings: list[Filing]

    def user(self) -> str:
        ev = self.event
        cutoff = (date.fromisoformat(self.as_of) - timedelta(days=DETAIL_DAYS)).isoformat()
        parts = [f"기준일: {self.as_of} (이 날짜 이후 접수 공시는 입력에 없다)",
                 f"주어 기업: {ev.corp_name} (종목코드 {ev.stock_code})",
                 f"사건 ID: {ev.event_id}", "", f"## 공시 ({len(self.filings)}건, 접수일 순)"]
        parts += [render_filing(f, detailed=f.rcept_dt >= cutoff) for f in self.filings] or ["(없음)"]
        parts += ["", f"## 기사 ({len(self.articles)}건)"]
        for a in self.articles:
            parts += [f"article_id: {a.id}", f"제목: {a.title}", "본문:", a.text, ""]
        return "\n".join(parts).strip()


def plan_calls(events, *, dart_db: Path) -> list[JudgeCall]:
    """사건마다 기사를 기준일(발행일)별로 묶고, 그날까지 접수된 사건 공시를 붙인다."""
    calls: list[JudgeCall] = []
    for ev in events:
        rnos = [d.rcept_no for d in ev.disclosures]
        filings = load_filings(dart_db, rnos) if rnos else {}
        by_day: dict[str, list] = {}
        for n in ev.articles:
            by_day.setdefault(n.published_at[:10], []).append(n)
        for as_of, news in sorted(by_day.items()):
            shown = [filings[d.rcept_no] for d in ev.disclosures
                     if _iso(d.rcept_dt) <= as_of and d.rcept_no in filings]
            news = sorted(news, key=lambda n: (n.published_at, n.url))
            for i in range(0, len(news), MAX_ARTICLES_PER_CALL):
                chunk = news[i:i + MAX_ARTICLES_PER_CALL]
                calls.append(JudgeCall(ev, as_of, chunk, [to_article(n) for n in chunk], shown))
    return calls


def _value(field_: str, span: str, raw: str):
    if field_ == "계약금액":
        amt = parse_amount(span)
        return (float(amt.krw), "원") if amt is not None else (None, None)
    if field_ == "매출액 대비 비율":
        m = re.search(r"\d+(?:\.\d+)?", span) or re.search(r"\d+(?:\.\d+)?", raw)
        return (float(m.group(0)), "%") if m else (None, None)
    return (raw or None, None)


def parse_output(call: JudgeCall, out: dict) -> list[LabeledArticle]:
    by_id = {a.get("article_id"): a.get("claims", []) for a in out.get("articles", [])}
    shown = {f.rcept_no: f for f in call.filings}
    # 사후 정정: 같은 사건(= 같은 계약 묶음) 안에 기준일 이후 접수된 정정공시. judge 는 보지 못한다
    later = [d.rcept_no for d in call.event.disclosures if d.status == "정정" and _iso(d.rcept_dt) > call.as_of]
    result = []
    for news, art in zip(call.news, call.articles):
        dropped = {"span_not_in_article": 0, "evidence_not_shown": 0, "duplicate": 0}
        verdicts: list[Verdict] = []
        seen: set[tuple[str, str]] = set()
        text = art.full_text
        for c in by_id.get(art.id, []):
            span = (c.get("span") or "").strip()
            if not span or span not in text:
                dropped["span_not_in_article"] += 1
                continue
            if (c["field"], span) in seen:
                dropped["duplicate"] += 1
                continue
            seen.add((c["field"], span))
            evidence = []
            for e in c.get("evidence", []):
                f = shown.get(e.get("rcept_no", ""))
                if f is None:
                    dropped["evidence_not_shown"] += 1
                    continue
                evidence.append(Evidence(rcept_no=f.rcept_no, field=e.get("field", ""),
                                         value=e.get("value"), rcept_dt=f.rcept_dt))
            value, unit = _value(c["field"], span, c.get("value", ""))
            kind = c.get("kind", "사실")
            claim = Claim(id=f"{art.id}#c{len(verdicts) + 1}", article_id=art.id, field=c["field"],
                          value=value, unit=unit, span=span, kind=kind)
            # 엔진(04)과 같은 규칙: 사실이 아닌 주장(전망·추정, 누적·합계)은 판정하지 않는다
            label = c["label"] if kind == "사실" else "판단불가"
            verdicts.append(Verdict(claim=claim, label=label, evidence=evidence, reason=c.get("reason", ""),
                                    corrected_after=bool(later), later_corrections=later))
        result.append(LabeledArticle(event_id=call.event.event_id, split=call.event.split, url=news.url,
                                     as_of=call.as_of, article=art, verdicts=verdicts,
                                     dropped={k: v for k, v in dropped.items() if v}))
    return result


def judge_request(call: JudgeCall) -> dict:
    """judge 호출 인자(purpose 제외). 동기 호출과 Batch 제출이 같은 요청 본문 = 같은 캐시 키를 쓰게 한다."""
    return dict(role="judge", system=guide_prompt(), user=call.user(), schema=SCHEMA,
                max_tokens=MAX_TOKENS, effort=EFFORT, cache_system=True)


def ask(call: JudgeCall, llm) -> list[LabeledArticle]:
    out = llm.json(purpose=PURPOSE, **judge_request(call))
    return parse_output(call, out)


def label_events(events, *, dart_db: Path, llm) -> list[LabeledArticle]:
    """사건 목록 → 기사별 judge 라벨. llm 은 xcheck.llm.LLM(또는 같은 json() 을 가진 대역)."""
    return [la for call in plan_calls(events, dart_db=dart_db) for la in ask(call, llm)]

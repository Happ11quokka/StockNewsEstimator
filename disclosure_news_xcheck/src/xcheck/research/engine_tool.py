"""기존 대조 엔진(xcheck.verify)을 조사 도구로: 공급계약 기사의 주장을 DART 공시와 대조한 판정을 근거로 쓴다.

    toolset = EngineToolset(KoreaToolset(dart, naver), llm, dart, config.DATA_DIR)

- 저장된 판정(기사별 판정 캐시, 기업의 마지막 분석)이 있으면 읽기만 한다. 기준일이 이번 조사보다 늦은 저장본, 지금과
  엔진 버전이 다른 엔진 판정은 쓰지 않는다.
- 없으면 이번 조사에서 검색한 기사 1건을 엔진으로 판정한다. 기준일은 엔진의 원래 규칙대로 기사 날짜다. 판정 전에
  엔진이 볼 기간의 공급계약 공시를 받아 공시 DB 의 사본에 합친다(받지 못하면 '공시 없음'으로 잘못 판정되므로 판정하지
  않는다). 며칠치만 받으면 그 앞의 원공시와 이어지지 않은 정정이 생기고, 한번 들어간 공시는 다시 받지 않으므로 사이트와 함께
  쓰는 공시 DB 에는 쓰지 않는다.
- 엔진의 LLM 호출(기사마다 최대 2번)은 하나씩 이번 실행의 예산에서 최대 비용을 예약하고 부른다.
- 새 판정은 사이트의 판정 캐시에 쓰지 않는다. 같은 기사를 다시 판정하면 LLM 응답 캐시가 비용 없이 답한다.
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable

import httpx
from anthropic import beta_tool

from xcheck.dart_api.client import DartApiError, DartClient
from xcheck.dart_api.sync import CompanyRef, fetch_company_filings
from xcheck.fsutil import FILINGS_DB_LOCK
from xcheck.llm import LLM, max_cost, model_for, usage_of
from xcheck.timeutil import now_kst
from xcheck.verify import engine, saved
from xcheck.verify.disclosures import DartStore

from .agent import reserved_call, text_of
from .korea import NEWS
from .types import Evidence, RoleTools, StageError, ToolContext, ToolError, Toolset, Value

VERDICT = "기사 대조 판정"  # 근거 종류
AGENT, STAGE = "대조 엔진", "기사 대조"  # 호출 기록의 이름. 도구를 부른 에이전트와 따로 센다
TOOL_NAMES = ("read_saved_contract_checks", "check_contract_article")
MAX_SAVED = 20  # 저장된 분석에서 한 번에 돌려주는 기사 수
USABLE = ("judged", "cached", "prior")  # 판정이 실제로 있는 상태(생략·실패·미판정 제외)
UNITS = {"계약금액(원)": "원", "매출액 대비(%)": "%"}  # 공시에서 읽은 값의 단위

GUIDE = """- 대조 엔진: 공급계약 기사의 주장(계약금액, 기간, 상대방 등)을 DART 공급계약 공시와 대조한 판정입니다. 공급계약 기사를 근거로 쓸 때 씁니다.
  - 저장된 판정을 먼저 읽고, 없는 기사 가운데 질문에 중요한 것만 판정합니다. 새 판정에는 비용이 듭니다.
  - 판정은 일치, 불일치, 정정 후 일치, 판단불가입니다. 판단불가는 공시로 확인하지 못했다는 뜻이라 일치나 불일치로 바꿔 쓰지 않습니다.
  - 판정은 기사 날짜까지의 공시로 했습니다. 그 뒤의 정정은 표시가 없어도 있을 수 있습니다. 공시 목록을 볼 수 있으면 확인하고, 아니면 확인하지 못했다고 적습니다.
  - 판정 글의 수치는 근거로 인정되지 않습니다. 공시 금액과 비율은 filing_values 에 있는 것을 쓰고, 기사에 적힌 수치는 그 기사의 evidence_id 를 함께 붙입니다."""


class _BudgetedLLM:
    """엔진에 넘기는 LLM. 요청 본문과 응답 캐시는 LLM.json 과 같고, 새로 부를 때만 예산을 예약한다.
    SDK 재시도를 끄고 시도마다 예약하며, 거절과 fallback 의 비용도 정산에 들어간다(LLM.json 은 그렇지 않다)."""

    def __init__(self, llm: LLM, ctx: ToolContext, clock, sleep):
        self._llm, self._ctx, self._clock, self._sleep = llm, ctx, clock, sleep

    def json(self, *, purpose: str, **kw) -> dict:
        key, request = self._llm.prepare(**kw)
        if self._llm.cached(key) or self._llm.offline:
            return self._llm.json(purpose=purpose, **kw)
        msg = reserved_call(self._llm, self._ctx.budget, self._ctx.record, self._clock, self._sleep,
                            agent=AGENT, stage=STAGE, purpose=purpose, **request)
        output = json.loads(text_of(msg))
        self._llm.write_cache(key, purpose=purpose, request=request, served_by=msg.model, usage=usage_of(msg),
                              output=output)
        return output


@dataclass(frozen=True)
class EngineToolset:
    """base 의 도구에 대조 엔진 도구를 더한 묶음. data_dir 은 사이트의 데이터 폴더(공시 DB, 저장된 판정)."""
    base: Toolset
    llm: LLM
    dart: DartClient
    data_dir: Path
    clock: Callable[[], datetime] = now_kst
    sleep: Callable[[float], None] = time.sleep

    @property
    def guide(self) -> str:
        return f"{self.base.guide}\n{GUIDE}"

    @property
    def scope_note(self) -> str:
        return self.base.scope_note

    @property
    def roles(self) -> dict[str, RoleTools]:
        """대조 엔진은 뉴스·규제 담당만 쓴다(여러 담당이 같은 기사를 동시에 판정하면 비용이 두 번 든다)."""
        news = self.base.roles["news_regulation"]
        return {**self.base.roles,
                "news_regulation": RoleTools((*news.tools, *TOOL_NAMES), f"{news.guide}\n{GUIDE}")}

    @property
    def dart_db(self) -> Path:
        return Path(self.data_dir) / "live" / "dart_2026.sqlite"

    def build(self, ctx: ToolContext) -> list:
        @beta_tool
        def read_saved_contract_checks() -> str:
            """이 기업의 저장된 공급계약 분석에서 기사별 판정을 읽습니다. 비용이 들지 않습니다."""
            rec = self._analysis(ctx)
            found = [(a, j) for a in _articles(rec) for j in a.get("judgments") or [] if _usable(j, ctx.as_of)]
            if not found:
                return _dump({"total": 0, "checks": [], "note": "이 기준일에 쓸 수 있는 저장된 판정이 없습니다. "
                              "기사를 검색해 check_contract_article 로 판정할 수 있습니다."})
            found.sort(key=lambda x: x[1]["as_of"], reverse=True)
            rows = [self._add(ctx, j, title=a["title"], url=a["url"]) for a, j in found[:MAX_SAVED]]
            return _dump({"analysis_as_of": rec["as_of"], "total": len(found), "shown": len(rows), "checks": rows})

        @beta_tool
        def check_contract_article(evidence_id: str) -> str:
            """공급계약 기사 1건의 주장을 DART 공시와 대조한 판정을 돌려줍니다. 저장된 판정이 있으면 그것을 씁니다.

            Args:
                evidence_id: search_news 가 돌려준 기사의 evidence_id (예: E3).
            """
            article = next((e for e in ctx.evidence.all() if e.id == evidence_id and e.kind == NEWS), None)
            if article is None or article.date > ctx.as_of.isoformat():
                raise ToolError("이번 조사에서 검색한 기사가 아닙니다. search_news 로 먼저 찾으세요.")
            if not ctx.company.stock_code:
                raise ToolError("이 기업의 종목코드를 몰라 판정할 수 없습니다.")
            judgments = self._saved(ctx, article.url) or [self._judge(ctx, article)]
            return _dump({"checks": [self._add(ctx, j, title=article.title, url=article.url) for j in judgments]})

        return [*self.base.build(ctx), read_saved_contract_checks, check_contract_article]

    # ---------- 저장된 판정 ----------

    def _analysis(self, ctx: ToolContext) -> dict | None:
        """저장된 기업 분석. 기준일이 이번 조사보다 늦으면 없는 것으로 본다."""
        rec = saved.load_analysis(self.data_dir, ctx.company.stock_code) if ctx.company.stock_code else None
        return rec if rec and rec.get("as_of", "9999") <= ctx.as_of.isoformat() else None

    def _saved(self, ctx: ToolContext, url: str) -> list[dict]:
        """이 기사의 저장된 판정. 출처마다 하나(엔진은 판정 캐시가 먼저)."""
        found = []
        path = saved.cache_path(self.data_dir)
        hit = (saved.VerdictCache(path).get(url, ctx.company.stock_code, engine.ENGINE_VERSION)
               if path.exists() else None)
        if hit:
            found.append(_engine_judgment("cached", **hit))
        found += [j for a in _articles(self._analysis(ctx)) if a["url"] == url for j in a.get("judgments") or []]
        out: dict[str, dict] = {}
        for j in found:
            if _usable(j, ctx.as_of):
                out.setdefault(j["source"], j)
        return list(out.values())

    # ---------- 새 판정 ----------

    def _judge(self, ctx: ToolContext, article: Evidence) -> dict:
        try:
            max_cost(model_for("extract"), 0, 0)
        except ValueError as e:
            raise ToolError("판정 모델의 최대 비용을 알 수 없어 판정하지 않았습니다.") from e
        work = Path(self.data_dir) / "live" / "refresh_work" / "research"
        try:
            work.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=work) as folder:
                db = self._synced_copy(ctx, date.fromisoformat(article.date), Path(folder))
                verdicts = engine.verify(
                    {"id": saved.article_id(article.url), "title": article.title, "text": article.content,
                     "stock_code": ctx.company.stock_code},
                    article.date, store=DartStore(db), llm=_BudgetedLLM(self.llm, ctx, self.clock, self.sleep))
        except StageError as e:  # 예산 부족, 호출 실패, 거절
            raise ToolError(f"판정하지 못했습니다: {e.message}") from e
        except ValueError as e:  # 잘린 응답 등
            raise ToolError("판정하지 못했습니다: 엔진의 LLM 응답을 읽을 수 없습니다.") from e
        return _engine_judgment("judged", as_of=article.date, verdicts=[v.model_dump(mode="json") for v in verdicts])

    def _synced_copy(self, ctx: ToolContext, day: date, folder: Path) -> Path:
        """공시 DB 의 사본에 엔진이 볼 기간(기사 날짜와 그 앞 며칠)의 공급계약 공시를 받아 합친 것."""
        co = ctx.company
        if not self.dart_db.exists():
            raise ToolError("공시 DB 가 없어 새로 판정할 수 없습니다.")
        if not co.corp_code:
            raise ToolError("이 기업의 DART 고유번호를 몰라 판정할 수 없습니다.")
        db = folder / self.dart_db.name
        with closing(sqlite3.connect(f"{self.dart_db.resolve().as_uri()}?mode=ro", uri=True)) as a, closing(sqlite3.connect(db)) as b:
            a.backup(b)
        try:
            with FILINGS_DB_LOCK:  # 원문 캐시(dart_raw)는 사이트와 함께 쓴다
                fetch_company_filings(self.dart, db, CompanyRef(co.corp_code, co.stock_code, co.name),
                                      day - timedelta(days=engine.LOOKBACK_DAYS), day, work_dir=folder,
                                      raw_dir=Path(self.data_dir) / "dart_raw")
        except DartApiError as e:
            raise ToolError(f"공시를 받지 못해 판정하지 않았습니다: {e}") from e
        except httpx.HTTPError as e:  # 오류 문구의 주소에 API 키가 있다
            raise ToolError(f"공시를 받지 못해 판정하지 않았습니다: {type(e).__name__}") from e
        return db

    # ---------- 근거로 적기 ----------

    def _add(self, ctx: ToolContext, j: dict, *, title: str, url: str) -> dict:
        source = j["source_label"] + (f"({j['engine_version']})" if j.get("engine_version") else "")
        later = self._known_corrections(ctx, j)
        lines = [f"판정 출처: {source} · 판정 기준일: {j['as_of']}"]
        lines += [_line(v, later) for v in j["verdicts"]] or ["대조할 공급계약 주장이 기사에 없어 판정 없음"]
        rcepts = dict.fromkeys(e["rcept_no"] for v in j["verdicts"] for e in v.get("evidence") or [])
        ev = ctx.evidence.add(kind=VERDICT, title=f"{j['source_label']} 판정: {title}", date=j["as_of"], url=url,
                              content="\n".join(lines), source_id=",".join(rcepts),
                              values=_filing_values(j), quotable=False)  # 판정 사유는 모델이 쓴 글일 수 있다
        return {"evidence_id": ev.id, "article": title, "text": ev.content,
                "filing_values": [{"key": v.key, "label": v.label, "amount": v.amount, "unit": v.unit} for v in ev.values]}

    def _known_corrections(self, ctx: ToolContext, j: dict) -> dict[str, str]:
        """판정이 표시한 사후 정정 가운데 이번 기준일까지 접수된 것: 접수번호 → 접수일. 접수일을 확인할 수 없으면 뺀다."""
        flagged = {n for v in j["verdicts"] for n in v.get("later_corrections") or []}
        if not flagged or not ctx.company.corp_code:
            return {}
        try:
            filings = DartStore(self.dart_db).contract_filings(ctx.company.corp_code, date.fromisoformat(j["as_of"]),
                                                               ctx.as_of)
        except (FileNotFoundError, sqlite3.Error):
            return {}
        return {f.rcept_no: f.rcept_dt.isoformat() for f in filings if f.rcept_no in flagged}


def _dump(x) -> str:
    return json.dumps(x, ensure_ascii=False)


def _articles(analysis: dict | None) -> list[dict]:
    return [a for c in (analysis or {}).get("filings") or [] for a in c.get("articles") or []]


def _engine_judgment(status: str, *, as_of: str, verdicts: list[dict], **_) -> dict:
    return {"source": saved.SOURCE, "source_label": saved.SOURCE_LABEL, "engine_version": engine.ENGINE_VERSION,
            "status": status, "as_of": as_of, "verdicts": verdicts}


def _filing_values(j: dict) -> tuple[Value, ...]:
    """엔진 코드가 공시에서 읽은 금액과 비율. 기사 주장과 판정 사유의 수치, 이전 판정(Opus)의 값은 모델이 쓴 것이라 뺀다."""
    if j["source"] != saved.SOURCE:
        return ()
    out = {}
    for e in (e for v in j["verdicts"] for e in v.get("evidence") or []):
        unit, x = UNITS.get(e["field"]), e.get("value")
        if unit and isinstance(x, (int, float)) and not isinstance(x, bool):
            amount = format(Decimal(str(x)), "f")
            out.setdefault((e["rcept_no"], e["field"], amount), (unit, e["rcept_dt"]))
    return tuple(Value(key=f"공시값{i}", amount=amount, unit=unit, label=f"공시 {field.split('(')[0]}({rcept}, {day} 접수)")
                 for i, ((rcept, field, amount), (unit, day)) in enumerate(out.items(), 1))


def _usable(j: dict, as_of: date) -> bool:
    """이번 조사에 쓸 수 있는 저장본인지: 판정이 있고, 판정 기준일과 근거 공시가 모두 이번 기준일까지다."""
    if j.get("status") not in USABLE or (j["source"] == saved.SOURCE and j.get("engine_version") != engine.ENGINE_VERSION):
        return False
    dates = [j.get("as_of") or "9999", *(e.get("rcept_dt") or "9999" for v in j["verdicts"]
                                         for e in v.get("evidence") or [])]
    return max(dates) <= as_of.isoformat()


def _line(v: dict, later: dict[str, str]) -> str:
    """판정 한 줄. 라벨은 엔진이 낸 그대로 쓴다."""
    label = "판단불가(일치도 불일치도 아님)" if v["label"] == "판단불가" else v["label"]
    filings = ", ".join(dict.fromkeys(f"{e['rcept_no']}({e['rcept_dt']} 접수)" for e in v.get("evidence") or []))
    fixed = ", ".join(f"{n}({later[n]} 접수)" for n in v.get("later_corrections") or [] if n in later)
    return (f"- {v['claim']['field']} '{v['claim']['span']}': {label}. {v['reason'].rstrip('. ')}. 근거 공시: {filings or '없음'}"
            + (f". 판정 뒤 정정된 공시: {fixed}" if fixed else ""))

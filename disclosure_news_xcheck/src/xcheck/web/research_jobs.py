"""종합 분석(xcheck.research)을 웹에서 돌린다: 백그라운드 작업, 하루 장부 예약, 6시간 저장, 공개용 JSON.

    answer = ResearchJobs().start(company, question, fresh=False, paths=…, ledger=…, llm=…, dart=…, naver=…)

시작 순서(잠금 하나 안에서 하므로 같은 질문이 동시에 와도 작업과 예약은 하나다)
1. 같은 기업과 질문이 돌고 있으면 그 작업. 기준일은 보지 않는다: 어제 시작해 자정을 넘긴 작업에도 붙는다(응답의 as_of 로 안다).
2. 저장된 결과. 키는 (종목코드, 공백을 정리한 질문, 기준일, 버전)이고 기준일은 시작한 날이라, 자정이 지나면 새로 실행한다.
3. 동시 실행 상한(MAX_RUNNING), 하루 장부에 실행 하나의 상한($1.20) 예약. 안 되면 LLM 을 부르지 않고 이유를 돌려준다.

비용은 실행의 Budget 하나로 센다. 도구로 부른 대조 엔진의 비용도 그 안에 있으므로 장부에 따로 적지 않는다.
저장은 보고서가 있고 빠진 영역이 없을 때만 한다. 버전은 패키지 소스 전체의 해시와 모델 이름이라 손으로 올리지 않는다.
공개용 JSON 에는 모델의 생각, 예외 문구, 검사 전의 중간 글을 넣지 않는다. 자세한 오류는 서버 로그에 남긴다.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
import traceback
import unicodedata
import uuid
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterable

import xcheck
from xcheck.dart_api.corp_codes import CorpEntry
from xcheck.llm import models
from xcheck.paths import Paths
from xcheck.research import (DEFAULT_QUESTION, ROLES, Budget, Company, Deps, EngineToolset, Evidence, Findings,
                             KoreaToolset, ProgressEvent, ResearchResult, research)
from xcheck.research.agent import model
from xcheck.research.centralized import MAIN
from xcheck.research.types import cited_ids
from xcheck.timeutil import KST, now_kst
from xcheck.valuation.store import ReportStore
from xcheck.web.cost_ledger import CostLedger, Lease

MAX_QUESTION = 500          # 질문 글자 수
MAX_RUNNING = 2             # 동시에 도는 실행. 하루 장부만으로는 다섯까지 함께 돌 수 있다
KEEP_FINISHED = 50          # 메모리에 두는 끝난 작업
RESULT_TTL = timedelta(hours=6)
RENEW_EVERY_S = 60.0        # 장부 예약을 새로 하는 간격(cost_ledger.LEASE_TTL 보다 훨씬 짧게)
EXCERPT = 300               # 근거마다 내보내는 본문 글자 수
MAX_LISTED = 20             # 조사 메모 하나에 붙이는 근거 수

DAILY_CAP_MESSAGE = ("오늘 남은 비용이 종합 분석 한 번의 상한(${cap:.2f})보다 적어 시작하지 않았습니다. "
                     "도는 분석이 끝나거나 내일(KST 자정 이후)이 되면 할 수 있습니다.")
BUSY_MESSAGE = "다른 종합 분석이 이미 돌고 있습니다. 끝난 뒤 다시 시도하세요."
CRASH_MESSAGE = "분석 중 오류가 나서 멈췄습니다. 다시 시도하세요."

STAGE_ACTIVITY = {"계획": "질문을 세 과제로 나누는 중", "조사": "자료를 찾는 중", "점검": "조사 결과를 점검하는 중",
                  "종합": "보고서를 쓰는 중"}
TOOL_ACTIVITY = {
    "search_news": "뉴스 검색", "list_disclosures": "공시 목록 조회", "read_disclosure": "공시 원문 읽기",
    "get_financials": "재무제표 조회", "read_business_report": "사업보고서 읽기", "calculate": "계산",
    "read_saved_contract_checks": "저장된 기사 대조 판정 읽기", "check_contract_article": "기사와 공시 대조",
}

log = logging.getLogger(__name__)


# ---------- 버전과 저장 ----------

def source_hash(root: Path) -> str:
    """root 아래 모든 .py 의 해시. 프롬프트, 상한, 도구, 대조 엔진이 모두 코드에 있어 하나라도 바뀌면 달라진다."""
    h = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        body = path.read_bytes()
        h.update(f"{path.relative_to(root).as_posix()}\0{len(body)}\0".encode())
        h.update(body)
    return h.hexdigest()


@lru_cache(maxsize=1)
def _code_version() -> str:
    return source_hash(Path(xcheck.__file__).parent)


_code_version()  # 지금 메모리에 올라온 코드의 해시로 고정한다(서버가 도는 동안 파일이 바뀌어도)


def version() -> str:
    """엔진·프롬프트 버전. 모델은 환경 변수로 바뀌므로 부를 때 읽는다."""
    return hashlib.sha256(json.dumps([_code_version(), model(), models()], sort_keys=True).encode()).hexdigest()


def clean_question(question: str) -> str:
    """같은 질문이 같은 키가 되게 공백과 한글 조합을 정리한다. 비어 있으면 기본 질문."""
    return " ".join(unicodedata.normalize("NFC", question or "").split()) or DEFAULT_QUESTION


def result_key(stock_code: str, question: str, as_of: str) -> str:
    return hashlib.sha256(json.dumps([stock_code, question, as_of, version()]).encode()).hexdigest()


class ResultCache:
    """완전한 결과(공개용 JSON)를 RESULT_TTL 동안, 늦어도 기준일의 자정(KST)까지 둔다."""

    def __init__(self, path: Path, ttl: timedelta = RESULT_TTL):
        self.path, self.ttl = Path(path), ttl
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._con()) as con:
            con.execute("create table if not exists results(key TEXT PRIMARY KEY, saved_at REAL NOT NULL,"
                        " result TEXT NOT NULL)")
            con.commit()

    def _con(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=30)

    def _expires(self, saved_at: datetime, as_of: str) -> datetime:
        """다시 쓰는 마지막 시각. 키에 기준일이 들어 있어, 기준일의 자정(KST)이 지나면 아무도 이 결과를 찾지 않는다."""
        midnight = datetime.combine(date.fromisoformat(as_of) + timedelta(days=1), time.min, KST)
        return min(saved_at + self.ttl, midnight)

    def get(self, key: str, now: datetime) -> dict | None:
        """{company, question, as_of, saved_at, expires_at, result} 또는 None."""
        with closing(self._con()) as con:
            row = con.execute("select saved_at, result from results where key=?", (key,)).fetchone()
        if row is None:
            return None
        result, saved_at = json.loads(row[1]), datetime.fromtimestamp(row[0], KST)
        if now >= (expires := self._expires(saved_at, result["as_of"])):
            return None
        return {**{k: result[k] for k in ("company", "question", "as_of")},
                "saved_at": _iso(saved_at), "expires_at": _iso(expires), "result": result}

    def forget(self, job_id: str) -> None:
        with closing(self._con()) as con:
            keys = [k for k, r in con.execute("select key, result from results").fetchall() if json.loads(r).get("job_id") == job_id]
            con.executemany("delete from results where key=?", [(k,) for k in keys])
            con.commit()

    def put(self, key: str, result: dict, now: datetime) -> dict | None:
        """저장하고 {saved_at, expires_at} 를 돌려준다. 이미 자정을 넘겨 다시 쓸 수 없으면 저장하지 않고 None.
        저장할 때 지난 것을 지운다."""
        expires = self._expires(now, result["as_of"])
        if now >= expires:
            return None
        with closing(self._con()) as con:
            con.execute("delete from results where saved_at<=?", (now.timestamp() - self.ttl.total_seconds(),))
            con.execute("insert or replace into results values (?,?,?)",
                        (key, now.timestamp(), json.dumps(result, ensure_ascii=False)))
            con.commit()
        return {"saved_at": _iso(now), "expires_at": _iso(expires)}


def _iso(t: datetime) -> str:
    return t.astimezone(KST).isoformat(timespec="seconds")


# ---------- 공개용 JSON ----------

def public_reason(text: str) -> str:
    """사유에서 LLM 호출 실패의 예외 이름과 문구를 뺀다. 문구의 끝을 알 수 없으므로 그 뒤는 모두 버린다."""
    head, found, _ = text.partition("LLM 호출 실패(")
    return text if not found else f"{head}LLM 호출 실패" + (")" if head.count("(") > head.count(")") else "")


def _public_findings(findings: Iterable[Findings]) -> list[dict]:
    rows = []
    for f in findings:
        memo = "" if f.draft else f.text
        ids = dict.fromkeys([*(i for i in cited_ids(memo) if i in f.evidence_ids), *f.evidence_ids])
        rows.append({"agent": f.agent, "round": f.round, "ended": f.stop_reason, "memo": memo,
                     "evidence_ids": list(ids)[:MAX_LISTED], "evidence_total": len(f.evidence_ids)})
    return rows


def public_evidence(evidence: Iterable[Evidence], ids: Iterable[str]) -> list[dict]:
    """ids 의 근거와, 계산 근거라면 그 입력까지. 링크는 http(s) 만."""
    by_id, wanted, queue = {e.id: e for e in evidence}, set(), list(ids)
    while queue:
        e = by_id.get(queue.pop())
        if e is not None and e.id not in wanted:
            wanted.add(e.id)
            queue += e.inputs
    return [{"id": e.id, "kind": e.kind, "title": e.title, "date": e.date,
             "url": e.url if e.url.startswith(("https://", "http://")) else "", "excerpt": e.content[:EXCERPT],
             "truncated": len(e.content) > EXCERPT, "inputs": list(e.inputs)} for e in by_id.values() if e.id in wanted]


def public_partial(findings: list[Findings], evidence: list[Evidence]) -> dict:
    """도는 동안의 부분 결과. 최종 결과(public_result)에도 있는 칸만 쓴다."""
    rows = _public_findings(findings)
    return {"report": None, "findings": rows, "missing": [],
            "evidence": public_evidence(evidence, [i for r in rows for i in (*r["evidence_ids"], *cited_ids(r["memo"]))])}


def public_result(r: ResearchResult, model_name: str) -> dict:
    """조사 메모는 보고서가 없을 때만 넣는다(근거 검사를 거치지 않은 글이다)."""
    body = public_partial([] if r.report else r.findings, r.evidence)
    if r.report:
        body["report"] = r.report.model_dump()
        body["evidence"] = public_evidence(r.evidence, [i for s in r.report.sentences()
                                                         for i in (*s.evidence_ids, *cited_ids(s.text))])
    return {
        "company": public_company(r.company), "question": r.question, "as_of": r.as_of.isoformat(), "mode": r.mode,
        "model": model_name, "started_at": _iso(r.started_at), "seconds": r.seconds, "stop_reason": r.stop_reason,
        "partial": r.partial, **body,
        "missing": [{"area": m.area, "reason": public_reason(m.reason)} for m in r.missing],
        "cost_usd": r.cost_usd, "unconfirmed_usd": r.unconfirmed_usd, "usage_by_agent": r.usage_by_agent(),
    }


def public_company(c: Company) -> dict:
    return {"corp_name": c.name, "stock_code": c.stock_code, "corp_code": c.corp_code}


# ---------- 작업 ----------

def _waiting(name: str) -> dict:
    return {"name": name, "status": "waiting", "round": 1, "stage": None, "tool": None, "activity": None, "ended": None}


@dataclass
class ResearchJob:
    id: str
    company: Company
    question: str
    as_of: str
    started_at: str
    status: str = "running"  # running / done / error
    stage: str | None = None  # 계획 / 조사 / 점검 / 종합
    round: int = 1
    agents: dict[str, dict] = field(default_factory=lambda: {n: _waiting(n) for n in (MAIN, *ROLES.values())})
    result: dict | None = None  # 끝난 뒤의 결과
    error: dict | None = None  # {stage, message}
    saved: dict | None = None  # 저장했으면 {saved_at, expires_at}
    finished_at: str | None = None
    requests: int = 1
    findings: list[Findings] = field(default_factory=list)
    evidence: Callable[[], list[Evidence]] = list  # 지금까지 모은 근거
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def progress(self, e: ProgressEvent) -> None:
        with self._lock:
            self.stage, self.round = e.stage, max(self.round, e.round)
            if e.findings is not None:
                self.findings.append(e.findings)
            status = {"started": "running", "tool": "running", "finished": "done", "failed": "failed"}[e.status]
            if e.agent == MAIN and e.status == "finished" and e.stage != "종합":
                status = "waiting"  # 메인은 담당들의 조사를 기다린다
            activity = TOOL_ACTIVITY.get(e.tool, "자료 조회") if e.tool else STAGE_ACTIVITY[e.stage]
            self.agents[e.agent] = {"name": e.agent, "status": status, "round": e.round, "stage": e.stage, "tool": e.tool,
                                    "activity": activity if status == "running" else None,
                                    "ended": e.findings.stop_reason if e.findings else None}

    def finish(self, result: dict | None, error: dict | None, saved: dict | None, at: str) -> None:
        with self._lock:
            self.result = result if result else public_partial(self.findings, self.evidence())
            self.error, self.saved, self.finished_at = error, saved, at
            self.findings, self.evidence = [], list  # 끝난 작업이 근거 원문을 붙들고 있지 않게
            for name, a in self.agents.items():
                if a["status"] == "running":
                    self.agents[name] = {**a, "status": "failed", "tool": None, "activity": None}
            self.status = "error" if error else "done"

    def to_json(self) -> dict:
        with self._lock:
            return {
                "job_id": self.id, "status": self.status, "company": public_company(self.company),
                "question": self.question, "as_of": self.as_of, "stage": self.stage, "round": self.round,
                "agents": list(self.agents.values()),
                "result": public_partial(self.findings, self.evidence()) if self.status == "running" else self.result,
                "error": self.error, "saved": self.saved, "requests": self.requests,
                "started_at": self.started_at, "finished_at": self.finished_at}


@dataclass(frozen=True)
class _Watched:
    """도구 묶음을 그대로 쓰되, 이번 실행의 근거 저장소를 작업에 알려 준다(진행 중 부분 결과의 출처 링크)."""
    base: EngineToolset
    job: ResearchJob

    @property
    def guide(self) -> str:
        return self.base.guide

    @property
    def scope_note(self) -> str:
        return self.base.scope_note

    @property
    def roles(self):
        return self.base.roles

    def build(self, ctx) -> list:
        self.job.evidence = ctx.evidence.all
        return self.base.build(ctx)


class ResearchJobs:
    """프로세스 안의 종합 분석 작업들."""

    def __init__(self, *, clock: Callable[[], datetime] = now_kst, keep: int = KEEP_FINISHED,
                 max_running: int = MAX_RUNNING):
        self.clock, self._keep, self._max_running = clock, keep, max_running
        self._lock = threading.Lock()
        self._jobs: dict[str, ResearchJob] = {}

    def get(self, job_id: str) -> ResearchJob | None:
        return self._jobs.get(job_id)

    def forget(self, job_id: str, paths: Paths) -> None:
        """지운 결과를 메모리와 6시간 저장에서도 없앤다. 도는 작업은 그대로 둔다."""
        with self._lock:
            if (job := self._jobs.get(job_id)) and job.status != "running":
                del self._jobs[job_id]
            ResultCache(paths.research_cache).forget(job_id)

    def start(self, company: CorpEntry, question: str, *, fresh: bool, paths: Paths, ledger: CostLedger, llm, dart,
              naver, on_done: Callable[[], None] = lambda: None) -> dict:
        question, cache = clean_question(question), ResultCache(paths.research_cache)
        with self._lock:
            running = [j for j in self._jobs.values() if j.status == "running"]
            for j in running:
                if (j.company.stock_code, j.question) == (company.stock_code, question):
                    j.requests += 1
                    return {"kind": "job", "joined": True, **j.to_json()}
            now = self.clock().astimezone(KST)
            key = result_key(company.stock_code, question, now.date().isoformat())
            saved = cache.get(key, now)
            if saved and not fresh:
                return {"kind": "saved", **saved}
            budget = Budget()
            if len(running) >= self._max_running:
                return self._refused("busy", BUSY_MESSAGE, ledger, saved)
            lease = ledger.lease(budget.cap_usd, kind="research", note=company.stock_code)
            if lease is None:
                return self._refused("daily_cap", DAILY_CAP_MESSAGE.format(cap=budget.cap_usd), ledger, saved)
            try:
                job = ResearchJob(uuid.uuid4().hex[:12], Company(company.corp_name, company.stock_code, company.corp_code),
                                  question, now.date().isoformat(), _iso(now))
                llm.tag = f"research:{company.stock_code}:{job.id}"  # LLM 호출 로그에서 이 실행을 찾는 열쇠
                deps = Deps(llm, _Watched(EngineToolset(KoreaToolset(dart, naver), llm, dart, paths.data_dir,
                                                         clock=self.clock), job),
                            self.clock)
                answer = {"kind": "job", "joined": False, **job.to_json()}
                threading.Thread(target=self._work, args=(job, now.date(), deps, budget, lease, cache, key, on_done, ReportStore(paths.reports)),
                                 name=f"xcheck-research-{job.id}", daemon=True).start()
            except BaseException:
                lease.settle(0.0)
                raise
            self._jobs[job.id] = job
            finished = [i for i, j in self._jobs.items() if j.status != "running"]
            for old in finished[:max(0, len(finished) - self._keep)]:
                del self._jobs[old]
            return answer

    @staticmethod
    def _refused(reason: str, message: str, ledger: CostLedger, saved: dict | None) -> dict:
        return {"kind": "refused", "reason": reason, "message": message, "cost": ledger.status(), "saved": saved}

    def _work(self, job: ResearchJob, as_of, deps: Deps, budget: Budget, lease: Lease, cache: ResultCache, key: str,
              on_done: Callable[[], None], library: ReportStore) -> None:
        """조사 → 장부 정산 → 저장 → 상태 바꾸기. 상태가 바뀐 것을 본 쪽은 정산과 저장이 끝난 것을 본다."""
        result = error = saved = None
        stop = threading.Event()
        threading.Thread(target=keep_alive, args=(lease, budget, stop), name=f"xcheck-lease-{job.id}",
                         daemon=True).start()
        try:
            model_name = model()
            r = research(job.question, job.company, as_of, "centralized", job.progress, deps=deps, budget=budget)
            for why in [*(f.reason for f in r.findings if f.reason), *([r.error.message] if r.error else [])]:
                log.warning("종합 분석 %s: %s", job.id, why)
            result = public_result(r, model_name)
            if r.error:
                error = {"stage": r.error.stage, "message": public_reason(r.error.message)}
        except Exception as e:
            log_crash(job.id, e)
            result, error = None, {"stage": job.stage or "시작", "message": CRASH_MESSAGE}
        finally:
            stop.set()
            try:
                lease.settle(budget.committed_usd)
            except Exception as e:  # 정산하지 못한 예약은 LEASE_TTL 뒤에 풀린다
                log_crash(job.id, e)
        try:
            if result and result["report"]:
                result["job_id"] = job.id
                _keep_in_library(library, job, result, self.clock())
            if result and result["report"] and not result["partial"]:
                saved = cache.put(key, result, self.clock())
        except Exception as e:
            log_crash(job.id, e)
        job.finish(result, error, saved, _iso(self.clock()))
        try:
            on_done()
        except Exception as e:
            log_crash(job.id, e)


def _keep_in_library(library: ReportStore, job: ResearchJob, result: dict, now: datetime) -> None:
    """보고서가 있는 결과를 보관함에 둔다(지울 때까지). 6시간 재사용(ResultCache)과는 따로다."""
    library.put({"id": job.id, "kind": "research", "status": "done", "company": result["company"], "as_of": job.as_of,
                 "created_at": job.started_at, "question": job.question, "result": result}, now)


def stored_job(doc: dict) -> dict:
    """보관함의 종합 분석 → GET /api/research/{id} 의 모양."""
    return {"job_id": doc["id"], "status": "done", "company": doc["company"], "question": doc["question"], "as_of": doc["as_of"],
            "stage": None, "round": 1, "agents": [], "result": doc["result"], "error": None, "saved": None, "requests": 1,
            "started_at": doc["created_at"], "finished_at": doc["created_at"]}


def keep_alive(lease: Lease, budget: Budget, stop: threading.Event) -> None:
    """작업이 도는 동안 장부의 예약을 살려 두고, 확정된 비용을 옮겨 적는다."""
    while not stop.wait(RENEW_EVERY_S):
        try:
            lease.renew(budget.spent_usd + budget.unconfirmed_usd)
        except Exception as e:  # 장부가 잠깐 잠겨 있어도 다음 번에 다시 한다
            log_crash("장부", e)


def log_crash(what: str, e: BaseException) -> None:
    """예외 문구에는 API 키가 든 주소가 있을 수 있어 종류와 위치만 남긴다."""
    log.error("종합 분석 %s 오류 %s\n%s", what, type(e).__name__, "".join(traceback.format_tb(e.__traceback__)))

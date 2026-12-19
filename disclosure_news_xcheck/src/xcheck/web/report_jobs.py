"""보고서 에이전트를 웹에서 돌린다: 백그라운드 작업, 하루 장부 예약, 선택을 기다리는 동안의 저장, 공개용 JSON.

    가치평가: start_valuation → (running) → waiting → choose → (running) → done
    뉴스:     start_news → (running) → done
    재계산:   recalculate(LLM 없음) → 새 문서(done)

문서(dict)가 상태의 전부다. 단계가 바뀔 때마다 저장하므로 서버가 다시 떠도 기다리던 문서는 이어갈 수 있다.
비용: 시작할 때 실행 상한을 장부에 예약하고, 기다리는 동안 풀고, 이어갈 때 남은 상한만 다시 예약한다.
검토나 글쓰기가 실패하면 고른 값은 그대로 두고 waiting 으로 돌아가 다시 시도할 수 있다.
"""
from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from typing import Callable

import httpx

from xcheck.dart_api.client import DartApiError
from xcheck.dart_api.corp_codes import CorpEntry
from xcheck.paths import Paths
from xcheck.research import Budget, Company, EngineToolset, EvidenceStore, KoreaToolset, ProgressEvent
from xcheck.research.agent import Run, model
from xcheck.research.types import Evidence, Findings, StageError, Stop, Value, cited_ids
from xcheck.timeutil import KST, now_kst
from xcheck.valuation import baseline as bl
from xcheck.valuation import stages
from xcheck.valuation.model import DEFAULTS, Assumptions, check_limits, evaluate
from xcheck.valuation.store import WAIT_TTL, ReportStore, expired
from xcheck.web.cost_ledger import CostLedger
from xcheck.web.research_jobs import CRASH_MESSAGE, TOOL_ACTIVITY, keep_alive, log_crash, public_company, public_evidence, public_reason

MAX_RUNNING = 2
RESEARCH_LIMIT_S = 600.0
MIN_RESUME_USD = 0.42  # 검토(실제 $0.10 안팎)를 하고도 글쓰기의 최대 비용($0.22 + 입력)을 예약할 수 있는 금액
BUSY = "다른 보고서를 이미 만들고 있습니다. 끝난 뒤 다시 시도하세요."
NO_MONEY = "오늘 남은 비용이 이 보고서의 상한(${cap:.2f})보다 적어 시작하지 않았습니다. 내일(KST 자정 이후) 다시 할 수 있습니다."
FINANCIAL = "은행·보험·증권 같은 금융사는 다른 평가 방법이 필요해 아직 지원하지 않습니다."
SCENARIO = {"pessimistic": "비관", "neutral": "중립", "optimistic": "낙관"}
PRIVATE = ("findings", "evidence", "spent_usd", "edited")  # 화면에 내보내지 않는 칸

log = logging.getLogger(__name__)


class Refused(Exception):
    """시작하지 않은 이유. status 는 HTTP 코드다."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.message, self.status = message, status


@dataclass(frozen=True)
class Tools:
    """실행 하나가 쓰는 외부 클라이언트."""
    llm: object
    dart: object
    naver: object


def _iso(t: datetime) -> str:
    return t.astimezone(KST).isoformat(timespec="seconds")


def _evidence_json(store: EvidenceStore) -> list[dict]:
    return [asdict(e) for e in store.all()]


def _restore(rows: list[dict]) -> EvidenceStore:
    """저장한 근거를 같은 ID 로 되살린다(ID 는 넣는 순서로 붙는다)."""
    store = EvidenceStore()
    for r in rows:
        new = store.add(**{**{k: v for k, v in r.items() if k != "id"}, "values": tuple(Value(**v) for v in r["values"]),
                           "inputs": tuple(r["inputs"])})
        assert new.id == r["id"], "근거 ID 가 저장한 것과 다릅니다"
    return store


def _findings(rows: list[dict]) -> list[Findings]:
    return [Findings(**{**r, "stop_reason": Stop(r["stop_reason"]), "evidence_ids": tuple(r["evidence_ids"])}) for r in rows]


def _cited(node) -> list[str]:
    """문서 안의 문장들이 붙인 근거 ID."""
    if isinstance(node, dict):
        own = [*node.get("evidence_ids", []), *cited_ids(node["text"])] if {"text", "evidence_ids"} <= set(node) else []
        return own + [i for v in node.values() for i in _cited(v)]
    return [i for v in node for i in _cited(v)] if isinstance(node, list) else []


class ReportJobs:
    def __init__(self, *, clock: Callable[[], datetime] = now_kst, max_running: int = MAX_RUNNING):
        self.clock, self._max = clock, max_running
        self._lock = threading.RLock()
        self._live: dict[str, dict] = {}   # 이 프로세스에서 도는 문서

    # ---------- 조회 ----------

    def store(self, paths: Paths) -> ReportStore:
        with self._lock:
            store = ReportStore(paths.reports)
            store.recover(self.clock(), set(self._live))
            return store

    def _doc(self, id: str, paths: Paths) -> dict | None:
        with self._lock:
            return self._live.get(id) or self.store(paths).get(id)

    def get(self, id: str, paths: Paths) -> dict | None:
        with self._lock:
            doc = self._doc(id, paths)
            return self.public(doc) if doc and doc["kind"] != "research" else None

    def list(self, paths: Paths) -> list[dict]:
        """지난 보고서 목록(본문 없이)."""
        with self._lock:
            rows = []
            for doc in self.store(paths).all():
                doc = self._live.get(doc["id"], doc)
                calc = (doc.get("calc") or {}).get("value")
                rows.append({k: doc.get(k) for k in ("id", "kind", "company", "as_of", "created_at", "parent", "text_stale")}
                            | {"status": "expired" if expired(doc, self.clock()) else doc["status"],
                               "title": doc.get("question") or (doc.get("news") or {}).get("title"), "per_share": calc["per_share"] if calc else None})
            return rows

    def public(self, doc: dict) -> dict:
        out = {k: v for k, v in doc.items() if k not in PRIVATE}
        out["agents"] = [dict(a) for a in doc["agents"].values()]
        if expired(doc, self.clock()):
            out["status"] = "expired"
        store = [Evidence(**{**e, "values": (), "inputs": tuple(e["inputs"])}) for e in doc.get("evidence") or []]
        out["evidence"] = public_evidence(store, _cited([doc.get("menu"), doc.get("text")]) + cited_ids(str(doc.get("review") or "")))
        if doc["status"] == "waiting":
            out["expires_at"] = _iso(datetime.fromisoformat(doc["waiting_since"]) + WAIT_TTL)
        return out

    def delete(self, id: str, paths: Paths) -> bool:
        with self._lock:
            if id in self._live:
                raise Refused("만드는 중인 보고서는 지울 수 없습니다. 끝난 뒤 지우세요.")
            return self.store(paths).delete(id)

    # ---------- 시작 ----------

    def start(self, kind: str, company: CorpEntry, *, news: dict | None, fresh: bool, paths: Paths, ledger: CostLedger,
              tools: Tools) -> dict:
        """kind valuation / news. 같은 기업의 가치평가가 돌거나 선택을 기다리면 그것을, 오늘 만든 것이 있으면 그것을 돌려준다
        (fresh 면 돌고 있는 것만). 뉴스 보고서도 같은 기사로 도는 것이나 오늘 끝까지 조사한 것이 있으면 그것을 준다. news 가 있는 가치평가는 그 뉴스를 근거로 넣으므로 늘 새로 만든다."""
        now = self.clock().astimezone(KST)
        with self._lock:
            store = self.store(paths)
            if kind == "valuation":
                for doc in store.all(stock_code=company.stock_code):
                    if doc["kind"] != kind or doc.get("parent"):
                        continue
                    if doc["status"] == "running" and (not news or doc["news"] == news) or not news and not fresh and (
                            doc["status"] == "waiting" and not expired(doc, now) and doc["cap_usd"] - doc["spent_usd"] >= MIN_RESUME_USD
                            or doc["status"] == "done" and doc["as_of"] == now.date().isoformat()):
                        return {"kind": "existing", "report": self.get(doc["id"], paths)}
            elif not fresh:  # 같은 기사로 오늘 만든 것이 있으면 다시 돈을 쓰지 않는다
                for doc in store.all(stock_code=company.stock_code):
                    if doc["kind"] == kind and doc["news"] == news and (
                            doc["status"] == "running" or doc["status"] == "done" and not doc["missing"]
                            and doc["as_of"] == now.date().isoformat()):
                        return {"kind": "existing", "report": self.get(doc["id"], paths)}
            cap = stages.VALUATION_CAP if kind == "valuation" else stages.NEWS_CAP
            doc = {"id": uuid.uuid4().hex[:12], "kind": kind, "status": "running", "company": public_company(
                       Company(company.corp_name, company.stock_code, company.corp_code)),
                   "as_of": now.date().isoformat(), "created_at": _iso(now), "finished_at": None, "stage": "재무 정리", "agents": {},
                   "model": model(), "news": news, "baseline": None, "menu": None, "menu_notes": [], "choices": None, "assumptions": None, "edited": [],
                   "calc": None, "review": None, "text": None, "text_stale": False, "parent": None, "missing": None, "error": None,
                   "findings": [], "evidence": [], "spent_usd": 0.0, "cost_usd": 0.0, "cap_usd": cap, "waiting_since": None}
            self._launch(doc, store, ledger, tools, paths, self._first if kind == "valuation" else self._news, new=True)
            return {"kind": "job", "report": self.public(doc)}

    def _launch(self, doc: dict, store: ReportStore, ledger: CostLedger, tools: Tools, paths: Paths, work, *, new: bool) -> None:
        """예약을 잡고 스레드를 띄운다. 못 하면 Refused 이고 문서는 바뀌지 않는다."""
        if len(self._live) >= self._max:
            raise Refused(BUSY)
        cap = round(doc["cap_usd"] - doc["spent_usd"], 6)
        lease = ledger.lease(cap, kind="report", note=doc["company"]["stock_code"])
        if lease is None:
            raise Refused(NO_MONEY.format(cap=cap))
        try:
            if new:
                store.put(doc, self.clock())
            else:
                store.update(doc, self.clock())
            self._live[doc["id"]] = doc
            threading.Thread(target=self._work, args=(doc, store, lease, cap, tools, paths, work), name=f"xcheck-report-{doc['id']}",
                             daemon=True).start()
        except BaseException:
            self._live.pop(doc["id"], None)
            lease.settle(0.0)
            raise

    # ---------- 실행 ----------

    def _work(self, doc: dict, store: ReportStore, lease, cap: float, tools: Tools, paths: Paths, work) -> None:
        later = {"valuation": stages.VALUATION_LATER, "news": stages.NEWS_LATER}[doc["kind"]]
        budget = Budget(cap, min(later, cap))
        before, stop = doc["spent_usd"], threading.Event()
        threading.Thread(target=keep_alive, args=(lease, budget, stop), name=f"xcheck-lease-{doc['id']}", daemon=True).start()
        final, error, evidence = "error", None, None
        try:  # 준비하다 실패해도 예약을 풀고 상태를 바꿔야 한다
            evidence = _restore(doc["evidence"])
            started = self.clock()
            budget.expire_when(lambda: (self.clock() - started).total_seconds() >= RESEARCH_LIMIT_S)
            tools.llm.tag = f"report:{doc['company']['stock_code']}:{doc['id']}"
            run = Run(tools.llm, self.clock, lambda e: self._progress(doc, e), budget, evidence=evidence)
            c = doc["company"]
            company = Company(c["corp_name"], c["stock_code"], c["corp_code"])
            toolset = EngineToolset(KoreaToolset(tools.dart, tools.naver), tools.llm, tools.dart, paths.data_dir, clock=self.clock)
            final = work(doc, store, run, toolset, company, date.fromisoformat(doc["as_of"]), tools)
        except StageError as e:
            log.warning("보고서 %s: %s", doc["id"], e.message)
            error = {"stage": e.stage, "message": public_reason(e.message)}
        except (DartApiError, httpx.HTTPError) as e:
            log_crash(doc["id"], e)
            error = {"stage": doc["stage"], "message": "OpenDART 에서 자료를 받지 못했습니다. 잠시 뒤 다시 시도하세요."}
        except Exception as e:
            log_crash(doc["id"], e)
            error = {"stage": doc["stage"], "message": CRASH_MESSAGE}
        finally:
            stop.set()
            try:
                lease.settle(budget.committed_usd)
            except Exception as e:
                log_crash(doc["id"], e)
        with self._lock:
            doc["spent_usd"] = round(before + budget.committed_usd, 6)
            doc["cost_usd"] = doc["spent_usd"]
            doc["error"] = error
            if evidence is not None:
                doc["evidence"] = _evidence_json(evidence)
            if error and doc["menu"] and doc["choices"]:  # 고른 뒤의 실패는 다시 시도할 수 있다
                # 버린 계산이 다음 글의 근거로 남지 않게 뺀다. 계산은 늘 마지막에 적히므로 앞의 ID 는 그대로다
                doc["evidence"] = [e for e in doc["evidence"] if e["kind"] != stages.CALC_KIND]
                final, doc["calc"], doc["review"], doc["text"] = "waiting", None, None, None
            now = self.clock()
            doc["status"] = final
            if final == "waiting":
                doc["waiting_since"] = doc["waiting_since"] or _iso(now)
            else:
                doc["finished_at"] = _iso(now)
            for a in doc["agents"].values():
                if a["status"] == "running":
                    a |= {"status": "failed", "activity": None}
            try:
                store.update(doc, now)
            except Exception as e:
                log_crash(doc["id"], e)
            self._live.pop(doc["id"], None)

    def _progress(self, doc: dict, e: ProgressEvent) -> None:
        with self._lock:
            doc["stage"] = e.stage
            status = {"started": "running", "tool": "running", "finished": "done", "failed": "failed"}[e.status]
            activity = TOOL_ACTIVITY.get(e.tool, "자료 조회") if e.tool else f"{e.stage} 중"
            doc["agents"][e.agent] = {"name": e.agent, "status": status, "activity": activity if status == "running" else None}

    def _set(self, doc: dict, **values) -> None:
        with self._lock:
            doc.update(values)

    def _baseline(self, doc: dict, run: Run, company: Company, as_of: date, tools: Tools) -> bl.Baseline:
        base = bl.build(tools.dart, company, as_of, run.evidence)
        self._set(doc, baseline=base.to_json(), evidence=_evidence_json(run.evidence))
        return base

    def _news_evidence(self, doc: dict, run: Run) -> str | None:
        if not (news := doc["news"]):
            return None
        return run.evidence.add(kind=stages.NEWS_KIND, title=(news["title"] or "제목 없음") + (" (본문이 아니라 검색 요약)" if news.get("summary") else ""), date=news.get("date") or "",
                                url=news.get("url") or "", content=news["text"]).id

    def _first(self, doc, store, run, toolset, company, as_of, tools) -> str:
        """선택 전까지. 주당 가치를 낼 수 없는 회사는 쟁점 없이 글까지 쓰고 끝낸다."""
        self._news_evidence(doc, run)
        base = self._baseline(doc, run, company, as_of, tools)
        findings: list[Findings] = []
        missing = stages.gather(run, toolset, company, as_of, base, findings)
        self._set(doc, missing=missing, findings=[asdict(f) for f in findings], evidence=_evidence_json(run.evidence))
        if base.blocked:
            text = stages.write(run, company, as_of, findings, {"주당 가치를 계산하지 않은 이유": base.blocked}, fallback=stages.plain_conclusion({"value": None, "reason": base.blocked}))
            self._set(doc, text=text, calc={"value": None, "reason": base.blocked})
            return "done"
        menu = stages.design(run, company, as_of, base, findings)
        self._set(doc, menu=menu, assumptions=self._defaults(base, menu).to_json())
        return "waiting"

    @staticmethod
    def _defaults(base: bl.Baseline, menu: dict) -> Assumptions:
        return Assumptions(tuple(menu["base_growth"]), tuple(menu["base_margin"]), base.tax_rate()[0], base.sales_to_capital(),
                           base.cost_of_debt(DEFAULTS["rf"])[0])

    def _news(self, doc, store, run, toolset, company, as_of, tools) -> str:
        news_id = self._news_evidence(doc, run)
        try:
            base = self._baseline(doc, run, company, as_of, tools)
        except (DartApiError, httpx.HTTPError) as e:  # 재무가 없어도 뉴스와 공시는 맞춰 볼 수 있다
            log_crash(doc["id"], e)
            base = None
        findings: list[Findings] = []
        missing = stages.investigate_news(run, toolset, company, as_of, base if base and base.evidence_id else None, news_id, findings)
        self._set(doc, missing=missing, findings=[asdict(f) for f in findings])
        self._set(doc, text=stages.write_news(run, company, as_of, findings))
        return "done"

    # ---------- 선택과 재계산 ----------

    def _plan(self, doc: dict, choices: list[str], changes: dict) -> tuple[Assumptions, Assumptions, Assumptions, set[str]]:
        """(고른 가정, 전부 비관, 전부 낙관, 사용자가 바꾼 항목). 넣을 수 없는 값이면 Refused(422).

        직접 고친 성장률과 이익률은 고친 만큼을 비관·낙관 조합에도 더한다(범위가 고른 값과 같은 기준이 되게)."""
        menu = doc["menu"]
        if len(choices) != len(menu["topics"]) or not set(choices) <= set(stages.CHOICES):
            raise Refused("쟁점마다 시나리오를 하나씩 골라 주세요", 422)
        base = self._defaults(bl.Baseline.from_json(doc["baseline"]), menu)
        shared = {k: v for k, v in changes.items() if k not in ("growth", "margin") and (v is not None or k == "price")}
        base = replace(base, **shared)
        picked = stages.combine(menu, choices, base)
        path = {k: tuple(changes[k]) for k in ("growth", "margin") if changes.get(k) is not None}
        selected = replace(picked, **path)
        plain = stages.combine(menu, choices, self._defaults(bl.Baseline.from_json(doc["baseline"]), menu))
        edited = {k for k in (*shared, *path) if k != "price" and getattr(selected, k) != getattr(plain, k)}
        if bad := check_limits(selected):
            raise Refused("; ".join(bad), 422)
        low, high = stages.ends(menu, choices, selected)
        return selected, low, high, edited

    def _open(self, id: str, paths: Paths, *statuses: str) -> dict:
        doc = self._doc(id, paths)
        if doc is None or doc["kind"] == "research":
            raise Refused("보고서가 없습니다", 404)
        if expired(doc, self.clock()):
            raise Refused("시나리오를 고를 수 있는 7일이 지났습니다. 새로 시작하세요.")
        if doc["status"] not in statuses or not doc.get("menu"):
            raise Refused("지금은 이 작업을 할 수 없는 상태입니다")
        return doc

    def preview(self, id: str, choices: list[str], changes: dict, paths: Paths) -> dict:
        """고른 시나리오가 만드는 가정과 경고. 주당 가치는 보여 주지 않는다(결과를 보고 전제를 고르지 않게)."""
        doc = self._open(id, paths, "waiting", "done")
        a, _, _, _ = self._plan(doc, choices, changes)
        return {"assumptions": a.to_json(), "warnings": stages.warnings(a, bl.Baseline.from_json(doc["baseline"]))}

    def choose(self, id: str, choices: list[str], changes: dict, paths: Paths, ledger: CostLedger, tools: Tools) -> dict:
        with self._lock:
            doc = self._open(id, paths, "waiting")
            selected, _, _, edited = self._plan(doc, choices, changes)
            if doc["cap_usd"] - doc["spent_usd"] < MIN_RESUME_USD:
                raise Refused("이 보고서의 비용 상한에 닿아 이어갈 수 없습니다. 새로 시작하세요.")
            new = {**doc, "status": "running", "stage": "계산", "choices": choices, "assumptions": selected.to_json(),
                   "edited": sorted(edited), "error": None, "agents": {}, "changes": changes}
            self._launch(new, self.store(paths), ledger, tools, paths, self._second, new=False)
            return self.public(new)

    def _second(self, doc, store, run, toolset, company, as_of, tools) -> str:
        """계산 → 검토 → (한 번 고쳐 다시 계산) → 글."""
        base, findings = bl.Baseline.from_json(doc["baseline"]), _findings(doc["findings"])
        selected, low, high, edited = self._plan(doc, doc["choices"], doc["changes"])
        anchor = base.anchor(as_of)
        calc = evaluate(anchor, selected, low, high)
        picked = [{"쟁점": t["title"], "선택": SCENARIO[c], "고른 시나리오": t[c]["label"], "근거": t[c]["reason"]} for t, c in zip(doc["menu"]["topics"], doc["choices"])]
        premise = {"사용자가 고른 시나리오": picked, "사용자가 직접 고친 항목": sorted(edited), "예측 1년째": f"{base.last.year + 1}년", "가정": selected.to_json(),
                   "계산": calc, "자료의 한계": [*base.notes, f"순부채는 {base.last.year}년 말 값이고 그 뒤의 변화는 계산에 넣지 않았습니다"], "과거 범위를 벗어난 값": stages.warnings(selected, base)}
        out = stages.review(run, company, as_of, findings, premise)
        fixed, changed, left = stages.apply_corrections(selected, out.issues, edited)
        if changed:
            calc = evaluate(anchor, fixed, *stages.ends(doc["menu"], doc["choices"], fixed))
        stages.record_calculation(run.evidence, as_of, fixed, calc, base.last.year, [f"{x['쟁점']}: {x['선택']} ({x['고른 시나리오']})" for x in picked])
        self._set(doc, assumptions=fixed.to_json(), calc=calc, review={"changed": changed, "left": left})
        premise |= {"가정": fixed.to_json(), "계산": calc, "검토 뒤 바뀐 값": changed, "검토에서 남은 문제": left}
        self._set(doc, text=stages.write(run, company, as_of, findings, premise, fallback=stages.plain_conclusion(calc)))
        return "done"

    def recalculate(self, id: str, changes: dict, paths: Paths) -> dict:
        """가정만 바꿔 다시 계산한 새 문서. LLM 을 부르지 않고 글은 앞 판의 것을 그대로 두되 text_stale 로 표시한다."""
        with self._lock:
            old = self._open(id, paths, "done")
            base = bl.Baseline.from_json(old["baseline"])
            current = Assumptions.from_json(old["assumptions"])
            clean = {k: (tuple(v) if isinstance(v, (list, tuple)) else v) for k, v in changes.items() if v is not None or k == "price"}
            selected = replace(current, **clean)
            if bad := check_limits(selected):
                raise Refused("; ".join(bad), 422)
            low, high = stages.ends(old["menu"], old["choices"], selected)
            now = self.clock()
            doc = {**old, "id": uuid.uuid4().hex[:12], "parent": old["id"], "created_at": _iso(now), "finished_at": _iso(now),
                   "assumptions": selected.to_json(), "text_stale": True, "spent_usd": 0.0, "cost_usd": 0.0,
                   "calc": evaluate(base.anchor(date.fromisoformat(old["as_of"])), selected, low, high),
                   "previous_per_share": ((old["calc"] or {}).get("value") or {}).get("per_share")}
            self.store(paths).put(doc, now)
            return self.public(doc)

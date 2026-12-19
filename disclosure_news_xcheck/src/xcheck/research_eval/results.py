"""비용표(정답 여부를 보여 주지 않음)와 결과표. 저장한 결과 파일만 읽고 아무것도 부르지 않는다.

미국과 한국은 따로 계산하고 합치지 않는다. 시범 실행 뒤 설정이 바뀌었으면 시범 문항은 본 결과에서 빠지고 따로 나온다.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from statistics import mean, median
from typing import Iterable, Sequence

from xcheck.evaluate.layers import bootstrap_ci
from xcheck.research import CAP_USD, MODES

from . import grading
from .frozen import Experiment
from .schedule import Task
from .sets import CLAUDE_GRADED, SETS

RULES = ("primary", "strict")
RULE_NAMES = {"primary": "대표(보고서가 없을 때만 오답)", "strict": "참고(실패·상한 도달도 오답)"}
SET_NAMES = {"us": "미국(Finance Agent 공개 문항, Claude 채점)", "kr": "한국(공식 수치 문항, 규칙 채점)",
             "fb": "FinanceBench(공개 문항, Claude 채점)"}
# 이 연구에서 재기 전의 예상. 조사는 2026-12-19 한국 기업 실제 실행 5건의 평균(티켓 09, 17), 채점은 입력 4천·출력 2천 토큰 어림
EXPECTED_RUN_USD, EXPECTED_GRADE_USD = {"single": 0.10, "centralized": 0.48}, 0.06


@dataclass(frozen=True)
class Row:
    task: Task
    saved: dict         # result.json
    grade: dict | None  # 채점하지 못했으면 None

    @property
    def result(self) -> dict:
        return self.saved["result"]


def present(tasks: Iterable[Task]) -> list[str]:
    """이 연구에 들어 있는 세트."""
    have = {t.set for t in tasks}
    return [s for s in SETS if s in have]


def rows(exp: Experiment, tasks: Iterable[Task], run_id: str, grade_id: str) -> list[Row]:
    out = []
    for t in tasks:
        if saved := exp.result(run_id, t):
            out.append(Row(t, saved, exp.grade(run_id, grade_id, t)))
    return out


def _spread(values: Sequence[float]) -> dict:
    return {"median": round(median(values), 4), "total": round(sum(values), 4)} if values else {"median": None, "total": 0.0}


def spending(found: Sequence[Row]) -> dict:
    """한 세트·한 방식의 비용, 시간, 실패와 상한 도달. 정답 여부는 들어 있지 않다."""
    rs = [x.result for x in found]
    return {"runs": len(found), "cost_usd": _spread([r["cost_usd"] for r in rs]),
            "cost_range_usd": [min(r["cost_usd"] for r in rs), max(r["cost_usd"] for r in rs)] if rs else None,
            "unconfirmed_usd": round(sum(r["unconfirmed_usd"] for r in rs), 4), "seconds": _spread([r["seconds"] for r in rs]),
            "stop_reasons": dict(Counter(r["stop_reason"] for r in rs)), "no_report": sum(r["report"] is None for r in rs),
            "interrupted": sum(bool(grading.interruptions(r)) for r in rs),
            "answer_flagged": sum(grading.flagged(r) for r in rs),
            "ran_first": sum(x.task.first for x in found), "tavily_credits": sum(x.saved["tavily_credits"] for x in found),
            "blocked": sum(x.saved["blocked"] for x in found)}


def estimate(exp: Experiment, tasks: Sequence[Task], run_id: str | None, grade_id: str | None) -> dict:
    """남은 실행의 최대·예상 비용. 같은 세트와 방식을 잰 값이 있으면 그 평균을 쓴다."""
    worst = expected = 0.0
    low = high = 0.0
    todo = grade_only = 0
    measured: dict[tuple[str, str], list[float]] = {}
    graded: list[float] = []
    for saved, g in exp.finished(run_id, grade_id) if run_id else ():
        measured.setdefault((saved["set"], saved["mode"]), []).append(saved["result"]["cost_usd"])
        if g and g["cost_usd"]:
            graded.append(g["cost_usd"])
    for t in tasks:
        have = exp.result(run_id, t) if run_id else None
        if have and exp.grade(run_id, grade_id, t):
            continue
        if t.set in CLAUDE_GRADED and not (have and have["result"]["report"] is None):
            g = graded or [EXPECTED_GRADE_USD]
            worst, expected, low, high = worst + grading.CAP_USD, expected + mean(g), low + min(g), high + max(g)
        if have:
            grade_only += 1
            continue
        todo += 1
        m = measured.get((t.set, t.mode)) or [EXPECTED_RUN_USD[t.mode]]
        worst, expected, low, high = worst + CAP_USD, expected + mean(m), low + min(m), high + max(m)
    return {"runs": todo, "grade_only": grade_only, "worst_usd": round(worst, 2), "expected_usd": round(expected, 2),
            "observed_range_usd": [round(low, 2), round(high, 2)] if measured else None}


def _scored(x: Row, rule: str) -> bool:
    return grading.scores(x.result, x.grade)[rule]


def compare(found: Sequence[Row], expected: int) -> dict:
    """한 세트의 정답률과 문항별 차이(중앙형 − 단일). 두 방식이 모두 채점된 문항만 센다."""
    by: dict[str, dict[str, Row]] = {}
    for x in found:
        if x.grade:
            by.setdefault(x.task.id, {})[x.task.mode] = x
    pairs = {i: p for i, p in by.items() if len(p) == len(MODES)}
    out: dict = {"questions": len(pairs), "expected": expected, "rules": {}}
    for rule in RULES:
        marks = {i: {m: _scored(p[m], rule) for m in MODES} for i, p in pairs.items()}
        single, team = MODES
        diffs = {i: [float(v[team]) - float(v[single])] for i, v in marks.items()}
        out["rules"][rule] = {
            "correct": {m: sum(v[m] for v in marks.values()) for m in MODES},
            "accuracy": {m: round(100 * mean(v[m] for v in marks.values()), 1) for m in MODES} if marks else None,
            "only": {m: sorted(i for i, v in marks.items() if v[m] and sum(v.values()) == 1) for m in MODES},
            "diff_pp": round(100 * mean(d[0] for d in diffs.values()), 1) if diffs else None,
            "ci95_pp": [round(100 * x, 1) for x in bootstrap_ci(diffs, mean)] if diffs else None,
        }
    # 대표 점수에서 정답으로 센 것 가운데 결론이 근거 검사에 걸린 것
    out["flagged_correct"] = {m: sum(_scored(p[m], "primary") and grading.flagged(p[m].result) for p in pairs.values()) for m in MODES}
    if pairs and all("met_ratio" in x.grade for p in pairs.values() for x in p.values()):
        out["met_ratio"] = {m: round(100 * mean(p[m].grade["met_ratio"] for p in pairs.values()), 1) for m in MODES}
    out["reasons"] = {m: dict(Counter(p[m].grade["reason"] for p in pairs.values() if "reason" in p[m].grade)) for m in MODES}
    out["per_question"] = [{"id": i, **{m: {
        **grading.scores(p[m].result, p[m].grade), "stop_reason": p[m].result["stop_reason"],
        "cost_usd": p[m].result["cost_usd"], "seconds": p[m].result["seconds"]} for m in MODES}} for i, p in sorted(pairs.items())]
    return out


def tables(exp: Experiment, tasks: Sequence[Task], frozen: dict) -> dict:
    """본 결과와 (설정이 바뀌었으면) 따로 보고할 시범 결과."""
    ids = (frozen["run_id"], frozen["grade_id"])
    pilot = [t for t in tasks if t.stage == "pilot"]
    old = exp.other_configs(pilot, *ids)
    main = [t for t in tasks if t.stage != "pilot"] if old else list(tasks)

    def block(which: list[Task], run_id: str, grade_id: str) -> dict:
        found = rows(exp, which, run_id, grade_id)
        return {"run_id": run_id, "grade_id": grade_id, "sets": {s: {
            **compare([x for x in found if x.task.set == s], len({t.id for t in which if t.set == s})),
            "spending": {m: spending([x for x in found if (x.task.set, x.task.mode) == (s, m)]) for m in MODES}} for s in present(tasks)}}

    return {"main": {**block(main, *ids), "pilot_included": not old},
            "pilot_separate": [block(pilot, *c) for c in (*old, ids) if rows(exp, pilot, *c)] if old else [],
            "ledger": exp.ledger.by_kind()}


# ---------- 글로 쓰기 ----------

def _money(x: float | None) -> str:
    return "-" if x is None else f"${x:.2f}"


def spending_lines(by_mode: dict[str, dict]) -> list[str]:
    out = ["| 방식 | 실행 | 비용 중앙값 | 비용 합계 | 확인 못 한 비용 | 시간 중앙값 | 시간 합계 | 보고서 없음 | 실패·상한 도달 | 종료 이유 | 결론이 근거 검사에 걸림 | Tavily 크레딧 |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for m, s in by_mode.items():
        sec = s["seconds"]
        out.append(f"| {m} | {s['runs']} (먼저 {s['ran_first']}) | {_money(s['cost_usd']['median'])} | {_money(s['cost_usd']['total'])} | "
                   f"{_money(s['unconfirmed_usd'])} | {'-' if sec['median'] is None else round(sec['median'])}초 | {sec['total'] / 60:.0f}분 | "
                   f"{s['no_report']} | {s['interrupted']} | {', '.join(f'{k} {v}' for k, v in sorted(s['stop_reasons'].items())) or '-'} | "
                   f"{s['answer_flagged']} | {s['tavily_credits']:g} |")
    return out


def cost_text(exp: Experiment, tasks: Sequence[Task], frozen: dict) -> str:
    """방식별 비용과 남은 예상 비용. 채점 결과는 읽지 않는다."""
    found = rows(exp, tasks, frozen["run_id"], frozen["grade_id"])
    out = [f"설정 {frozen['run_id']}/{frozen['grade_id']}"]
    for s in present(tasks):
        by = {m: spending([x for x in found if (x.task.set, x.task.mode) == (s, m)]) for m in MODES}
        out += ["", f"## {SET_NAMES[s]}", "", *spending_lines(by)]
    out += ["", "## 장부(버린 시도와 앞선 설정까지 모두)", ""]
    out += [f"- {k}: ${v['spent_usd']:.4f}, 확인 못 한 비용 ${v['unconfirmed_usd']:.4f}" for k, v in exp.ledger.by_kind().items()]
    left = estimate(exp, tasks, frozen["run_id"], frozen["grade_id"])
    spread = f"(잰 값의 최소·최대로는 ${left['observed_range_usd'][0]:.2f}~{left['observed_range_usd'][1]:.2f})" if left["observed_range_usd"] else ""
    out += [f"- 합계(상한에 세는 금액): ${exp.ledger.used():.2f}", "", "## 남은 실행", "",
            f"- 조사 {left['runs']}회, 채점만 {left['grade_only']}회",
            f"- 예상 ${left['expected_usd']:.2f}{spread}, 최대 ${left['worst_usd']:.2f}"]
    return "\n".join(out)


def _block_lines(block: dict) -> list[str]:
    single, team = MODES
    out = []
    for s, x in block["sets"].items():
        out += ["", f"### {SET_NAMES[s]}", ""]
        if x["questions"] < x["expected"]:
            out += [f"**미완: {x['expected']}문항 가운데 {x['questions']}문항만 두 방식 모두 채점됐다.**", ""]
        if not x["questions"]:
            continue
        out += [f"| 오답 규칙 | {single} | {team} | 차이({team} − {single}) | 95% 신뢰구간 | 한쪽만 맞음 ({single} / {team}) |", "|---|---|---|---|---|---|"]
        for rule in RULES:
            r = x["rules"][rule]
            out.append(f"| {RULE_NAMES[rule]} | {r['accuracy'][single]}% ({r['correct'][single]}/{x['questions']}) | "
                       f"{r['accuracy'][team]}% ({r['correct'][team]}/{x['questions']}) | {r['diff_pp']:+.1f}%p | "
                       f"{r['ci95_pp'][0]:+.1f} ~ {r['ci95_pp'][1]:+.1f}%p | {len(r['only'][single])} / {len(r['only'][team])} |")
        out += ["", "대표 점수의 정답 가운데 결론이 근거 검사에 걸린 것: " + ", ".join(f"{m} {x['flagged_correct'][m]}개" for m in MODES)]
        if "met_ratio" in x:
            out += ["", f"기준별로 맞은 비율의 평균(참고): {single} {x['met_ratio'][single]}%, {team} {x['met_ratio'][team]}%"]
        if any(x["reasons"].values()):
            out += ["", "채점 사유: " + "; ".join(f"{m} " + ", ".join(f"{k} {v}" for k, v in sorted(c.items())) for m, c in x["reasons"].items())]
        out += ["", *spending_lines(x["spending"]), "", "문항별(대표 점수)", "", *_question_lines(x["per_question"])]
    return out


def _question_lines(rows: list[dict]) -> list[str]:
    """문항마다 방식별 정답 여부, 종료 이유, 비용. 공개해도 되게 정답과 채점 기준의 글은 넣지 않는다."""
    def mark(r: dict) -> str:
        return "오답" if not r["primary"] else "정답" if r["strict"] else "정답(중단됨)"

    return ["| 문항 | " + " | ".join(f"{m} 정답 여부 | {m} 종료 이유 | {m} 비용" for m in MODES) + " |", "|---|" + "---|---|---|" * len(MODES),
            *(f"| {q['id']} | " + " | ".join(f"{mark(q[m])} | {q[m]['stop_reason']} | ${q[m]['cost_usd']:.3f}" for m in MODES) + " |"
              for q in rows)]


def report_text(t: dict) -> str:
    main = t["main"]
    out = ["# 단일·중앙형 비교", "", f"설정 {main['run_id']}/{main['grade_id']}. "
           + ("시범 문항을 포함한다." if main["pilot_included"] else "시범 실행 뒤 설정이 바뀌어 시범 문항을 뺐다."),
           "신뢰구간은 문항 단위 짝 부트스트랩이다. 미국과 한국은 문항도 채점 방법도 달라 합치지 않는다.", "", "## 본 결과", *_block_lines(main)]
    for block in t["pilot_separate"]:
        out += ["", f"## 시범 문항만 (설정 {block['run_id']}/{block['grade_id']}, 본 결과에 넣지 않음)", *_block_lines(block)]
    out += ["", "## 장부", ""] + [f"- {k}: ${v['spent_usd']:.4f}, 확인 못 한 비용 ${v['unconfirmed_usd']:.4f}" for k, v in t["ledger"].items()]
    return "\n".join(out)

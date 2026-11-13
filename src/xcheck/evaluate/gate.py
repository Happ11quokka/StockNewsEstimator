"""통과 기준 자동 판정과 기준 숫자 설정. v1 = D11(judge 비교 지표), v2 = 독립 지표(ticket 19).

v2 재정의(ticket 19): judge 가 엔진과 같은 Claude 계열이라 v1 의 macro-F1·인용 정밀도는 독립 정답이 아니다.
첫 테스트 접근 전 1회, 이유와 함께 `xcheck gate --redefine v2 --reason ... [--set 이름=값]` 로 v2 로 바꾼다
(기준 숫자 1회 조정과 별개 — 재정의 뒤에도 조정 1회는 그대로 남는다). 제안 기본값은 PROPOSED_V2,
`xcheck gate --proposal` 은 아무것도 쓰지 않고 가장 최근 dev 실행을 v2 제안값으로 판정해 보여준다.
gate.json 에 version(없으면 1)과 redefinitions(최대 1개: ts, commit, reason, baseline_run_id, before, after)가 붙는다.

v2 판정(run_eval 보고서 metrics.layers 를 본다, 값 없으면 실패)
  gold_macro_f1                   숫자 정답 macro-F1(정답 판단불가 제외, 점추정) ≥ 기준
  gold_decided_precision          판정 정밀도(정답이 판정 라벨이고 엔진도 판정한 주장의 정답률) ≥ 기준
  gold_extraction_recall_decided  정답 판정 주장의 추출 재현율 ≥ 기준
  metamorphic_pass_rate           변형 전체 통과율 ≥ 기준
  metamorphic_type_floor          유형별 통과율의 최솟값 ≥ 기준(어느 유형도 바닥 아래 금지)
  citation_validity               인용 유효성(기계 검사) ≥ 기준
  as_of_violations                ≤ 0(하드 게이트, 조정·재정의 불가)
  gold_dev_drop_pp                테스트만: (같은 설정·커밋 dev 숫자 정답 macro-F1 − 테스트) × 100 ≤ 기준

v1(D11)

기준 숫자는 runs/gate.json(커밋 대상)에 둔다. 파일이 없으면 D11 기본값.
  {"thresholds": {"max_dev_drop_pp": 5.0, "min_macro_f1": 0.80, "min_citation_precision": 0.95,
                  "max_as_of_violations": 0},
   "adjustments": [ {ts, commit, reason, baseline_run_id, before, after} ]}   ← 최대 1개

판정(run_eval 보고서마다 report["gate"])
  dev_drop_pp         (같은 설정·같은 커밋의 최근 dev 실행 macro-F1 − 이번 macro-F1) × 100 ≤ 기준.
                      테스트 분할에서만 판정. 비교할 dev 실행이 없으면 실패.
                      같은 설정 = 실험 로그 config 의 models·manifest_sha256·few_shot 이 같고 commit.sha 가 같음.
  macro_f1            ≥ 기준
  citation_precision  ≥ 기준(인용이 하나도 없어 값이 없으면 실패)
  as_of_violations    ≤ 기준(0, 하드 게이트라 조정 불가)
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from xcheck import config

DEFAULT_THRESHOLDS = {"max_dev_drop_pp": 5.0, "min_macro_f1": 0.80, "min_citation_precision": 0.95,
                      "max_as_of_violations": 0}
SAME_CONFIG_KEYS = ("models", "manifest_sha256", "few_shot")


def default_thresholds_path() -> Path:
    return config.ROOT / "runs" / "gate.json"


# v2 제안 기본값(사용자 확인 전). 근거: ticket 19 dev 기준선(.scratch/xcheck-v1/issues/19-evaluation-integration.md)
PROPOSED_V2 = {
    "min_gold_macro_f1": 0.70,
    "min_gold_decided_precision": 0.95,
    "min_gold_extraction_recall_decided": 0.85,
    "min_metamorphic_pass_rate": 0.90,
    "min_metamorphic_type_pass_rate": 0.70,
    "min_citation_validity": 0.95,
    "max_as_of_violations": 0,
    "max_gold_dev_drop_pp": 10.0,
}


def load(path: Optional[Path] = None) -> dict:
    path = Path(path or default_thresholds_path())
    if not path.exists():
        return {"version": 1, "thresholds": dict(DEFAULT_THRESHOLDS), "adjustments": [], "redefinitions": []}
    cfg = json.loads(path.read_text(encoding="utf-8"))
    cfg.setdefault("version", 1)
    cfg.setdefault("adjustments", [])
    cfg.setdefault("redefinitions", [])
    return cfg


def _same_config(a: dict, b: dict) -> bool:
    return all(a["config"].get(k) == b["config"].get(k) for k in SAME_CONFIG_KEYS) and \
        a["commit"].get("sha") == b["commit"].get("sha")


def latest_dev_run(line: dict, log_path: Path, need_layers: bool = False) -> Optional[dict]:
    """실험 로그에서 line 과 같은 설정·같은 커밋인 가장 최근 dev 실행(need_layers 면 층 지표가 있는 실행만)."""
    log_path = Path(log_path)
    if not log_path.exists():
        return None
    found = None
    for raw in log_path.read_text(encoding="utf-8").splitlines():
        if raw.strip():
            row = json.loads(raw)
            if row["split"] == "dev" and row["run_id"] != line["run_id"] and _same_config(row, line) and \
                    (not need_layers or "layers" in row["metrics"]):
                found = row
    return found


def _criterion(name, label, value, op, threshold, note=""):
    if value is None:
        ok = False
    else:
        ok = value <= threshold if op == "<=" else value >= threshold
    return {"name": name, "label": label, "value": value, "op": op, "threshold": threshold, "passed": ok,
            "note": note}


def judge(line: dict, log_path: Path, thresholds_path: Optional[Path] = None) -> dict:
    """실험 로그 한 줄(line)을 통과 기준(gate.json 의 version)으로 판정한다."""
    cfg = load(thresholds_path)
    if cfg["version"] == 2:
        return judge_v2(line, log_path, cfg)
    t = cfg["thresholds"]
    m = line["metrics"]
    crit = []
    dev_run_id = None
    if line["split"] == "test":
        dev = latest_dev_run(line, log_path)
        if dev is None:
            crit.append(_criterion("dev_drop_pp", "dev 대비 하락(%p)", None, "<=", t["max_dev_drop_pp"],
                                   "같은 설정·커밋의 dev 실행이 실험 로그에 없음(먼저 dev 평가)"))
        else:
            dev_run_id = dev["run_id"]
            dev_f1, f1 = dev["metrics"].get("macro_f1"), m.get("macro_f1")
            drop = None if dev_f1 is None or f1 is None else (dev_f1 - f1) * 100
            crit.append(_criterion("dev_drop_pp", "dev 대비 하락(%p)", drop, "<=", t["max_dev_drop_pp"],
                                   f"dev {dev_run_id} macro-F1 {dev_f1}"))
    crit.append(_criterion("macro_f1", "macro-F1", m.get("macro_f1"), ">=", t["min_macro_f1"]))
    crit.append(_criterion("citation_precision", "인용 정밀도", m["citations"].get("precision"), ">=",
                           t["min_citation_precision"]))
    crit.append(_criterion("as_of_violations", "as-of 위반", m.get("as_of_violations"), "<=",
                           t["max_as_of_violations"]))
    return {"version": 1, "passed": all(c["passed"] for c in crit), "dev_run_id": dev_run_id,
            "adjusted": bool(cfg.get("adjustments")), "criteria": crit}


def _get(d, *keys):
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _ci_note(ci) -> str:
    return f"95% CI {ci[0]:.3f}–{ci[1]:.3f}" if ci else ""


def judge_v2(line: dict, log_path: Path, cfg: dict) -> dict:
    """v2(독립 지표) 판정. 값은 run_eval 보고서 metrics.layers 에서 읽는다(judge 참고치는 보지 않는다)."""
    t = cfg["thresholds"]
    lay = line["metrics"].get("layers") or {}
    g, mm, c = lay.get("gold_numeric"), lay.get("metamorphic") or {}, lay.get("citations")
    crit = []
    dev_run_id = None
    gold_f1 = _get(g, "decided", "macro_f1")
    if line["split"] == "test":
        dev = latest_dev_run(line, log_path, need_layers=True)
        if dev is None:
            crit.append(_criterion("gold_dev_drop_pp", "숫자 정답 dev 대비 하락(%p)", None, "<=",
                                   t["max_gold_dev_drop_pp"], "같은 설정·커밋의 dev 실행(층 지표)이 없음(먼저 dev 평가)"))
        else:
            dev_run_id = dev["run_id"]
            dev_f1 = _get(dev["metrics"], "layers", "gold_numeric", "decided", "macro_f1")
            drop = None if dev_f1 is None or gold_f1 is None else (dev_f1 - gold_f1) * 100
            crit.append(_criterion("gold_dev_drop_pp", "숫자 정답 dev 대비 하락(%p)", drop, "<=",
                                   t["max_gold_dev_drop_pp"], f"dev {dev_run_id} macro-F1 {dev_f1}"))
    crit.append(_criterion("gold_macro_f1", "숫자 정답 macro-F1", gold_f1, ">=", t["min_gold_macro_f1"],
                           _ci_note(_get(g, "decided", "ci95"))))
    crit.append(_criterion("gold_decided_precision", "숫자 정답 판정 정밀도", _get(g, "decided", "precision"), ">=",
                           t["min_gold_decided_precision"], _ci_note(_get(g, "decided", "precision_ci95"))))
    crit.append(_criterion("gold_extraction_recall_decided", "숫자 정답 추출 재현율(판정 주장)",
                           _get(g, "extraction", "recall_decided"), ">=", t["min_gold_extraction_recall_decided"],
                           _ci_note(_get(g, "extraction", "ci95_decided"))))
    overall = mm.get("overall") or {}
    crit.append(_criterion("metamorphic_pass_rate", "변형 통과율", overall.get("pass_rate"), ">=",
                           t["min_metamorphic_pass_rate"], _ci_note(overall.get("ci95")) or mm.get("skipped", "")))
    rates = {k: v["pass_rate"] for k, v in (mm.get("by_type") or {}).items() if v.get("pass_rate") is not None}
    low = sorted(k for k, v in rates.items() if v < t["min_metamorphic_type_pass_rate"])
    note = ("기준 아래: " + ", ".join(f"{k} {rates[k]:.3f}" for k in low)) if low else \
        (f"최저 {min(rates, key=rates.get)}" if rates else "")
    crit.append(_criterion("metamorphic_type_floor", "변형 유형별 최저 통과율", min(rates.values()) if rates else None,
                           ">=", t["min_metamorphic_type_pass_rate"], note))
    crit.append(_criterion("citation_validity", "인용 유효성(기계 검사)", _get(c, "validity"), ">=",
                           t["min_citation_validity"], _ci_note(_get(c, "ci95"))))
    crit.append(_criterion("as_of_violations", "as-of 위반", line["metrics"].get("as_of_violations"), "<=",
                           t["max_as_of_violations"]))
    return {"version": 2, "passed": all(x["passed"] for x in crit), "dev_run_id": dev_run_id,
            "adjusted": bool(cfg.get("adjustments")), "redefined": bool(cfg.get("redefinitions")), "criteria": crit}


class ThresholdAdjustRefused(RuntimeError):
    """기준 숫자 조정 거부(이유 없음, 기준선 전, 테스트 접근 뒤, 조정 불가 항목)."""


class ThresholdsLocked(ThresholdAdjustRefused):
    """기준 숫자는 이미 한 번 조정됐다."""


class GateRedefinitionLocked(ThresholdAdjustRefused):
    """통과 기준은 이미 한 번 재정의됐다."""


ADJUSTABLE = ("max_dev_drop_pp", "min_macro_f1", "min_citation_precision")
ADJUSTABLE_V2 = tuple(k for k in PROPOSED_V2 if k != "max_as_of_violations")


def _layered_devs(log_path: Path) -> list[dict]:
    path = Path(log_path)
    rows = [json.loads(l) for l in (path.read_text(encoding="utf-8").splitlines() if path.exists() else [])
            if l.strip()]
    return [r for r in rows if r["split"] == "dev" and "layers" in r["metrics"]]


def redefine(version: str, changes: dict[str, float], reason: str, *, thresholds_path: Optional[Path] = None,
             log_path: Optional[Path] = None, access_log: Optional[Path] = None) -> dict:
    """통과 기준을 v2(독립 지표)로 딱 한 번 다시 정한다(ticket 19). 조건:
    - 이유 필수, 대상은 v2 만, as-of 위반 0 은 그대로, v2 에 없는 기준 이름은 거부.
    - 기준선 = 층 지표(metrics.layers)가 있는 dev 실행이 실험 로그에 있어야 한다(가장 최근 것을 기록).
    - 테스트 분할 접근이 한 번이라도 있었으면 거부.
    - 이미 재정의 기록이 있으면 GateRedefinitionLocked. 1회 조정(adjust) 기록·기회와는 별개다.
    새 기준 숫자 = PROPOSED_V2 에 changes 를 덮은 값."""
    from . import log as explog
    from .access import TestAccess

    path = Path(thresholds_path or default_thresholds_path())
    cfg = load(path)
    if cfg["redefinitions"]:
        r = cfg["redefinitions"][0]
        raise GateRedefinitionLocked(f"통과 기준은 1회만 재정의할 수 있다(이미 {r['ts']} v{r['after']['version']}: "
                                     f"{r['reason']}).")
    if not (reason or "").strip():
        raise ThresholdAdjustRefused("통과 기준 재정의에는 이유(--reason)가 필요하다.")
    if str(version).lower().lstrip("v") != "2":
        raise ThresholdAdjustRefused(f"재정의할 수 있는 판은 v2 뿐이다(받은 값: {version}).")
    for k, v in changes.items():
        if k == "max_as_of_violations":
            if float(v) != 0:
                raise ThresholdAdjustRefused("as-of 위반 0 은 하드 게이트라 바꿀 수 없다.")
        elif k not in PROPOSED_V2:
            raise ThresholdAdjustRefused(f"v2 에 없는 기준: {k} (v2: {', '.join(PROPOSED_V2)})")
    log_path = Path(log_path or explog.default_log_path())
    devs = _layered_devs(log_path)
    if not devs:
        raise ThresholdAdjustRefused(f"새 지표 기준선(층 지표가 있는 dev 평가)을 먼저 측정해야 재정의할 수 있다"
                                     f"(실험 로그 {log_path}).")
    used = TestAccess(access_log).used()
    if used:
        raise ThresholdAdjustRefused(f"테스트 분할을 이미 {used}회 평가했다. 테스트 결과를 본 뒤에는 기준을 다시 정할 수 없다.")
    after = {**PROPOSED_V2, **{k: float(v) for k, v in changes.items()}, "max_as_of_violations": 0}
    cfg["redefinitions"] = [{"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "commit": explog.git_commit(), "reason": reason.strip(),
                             "baseline_run_id": devs[-1]["run_id"],
                             "before": {"version": cfg["version"], "thresholds": cfg["thresholds"]},
                             "after": {"version": 2, "thresholds": after}}]
    cfg["version"], cfg["thresholds"] = 2, dict(after)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return cfg


def proposal(log_path: Optional[Path] = None) -> tuple[dict, Optional[dict]]:
    """v2 제안값과, 가장 최근 층 지표 dev 실행을 그 제안값으로 판정한 결과. 아무것도 쓰지 않는다."""
    from . import log as explog

    log_path = Path(log_path or explog.default_log_path())
    devs = _layered_devs(log_path)
    cfg = {"version": 2, "thresholds": dict(PROPOSED_V2), "adjustments": [], "redefinitions": []}
    if not devs:
        return cfg, None
    return cfg, {**judge_v2(devs[-1], log_path, cfg), "dev_run_id": devs[-1]["run_id"]}


def adjust(changes: dict[str, float], reason: str, *, thresholds_path: Optional[Path] = None,
           log_path: Optional[Path] = None, access_log: Optional[Path] = None) -> dict:
    """기준 숫자를 딱 한 번 조정한다(스펙 37). 조건:
    - 이유(reason)가 있어야 한다.
    - 기준선 = 실험 로그에 dev 실행이 하나 이상 있어야 한다(가장 최근 dev 실행 ID 를 함께 기록).
    - 테스트 분할 접근이 한 번이라도 있었으면 거부(테스트 결과를 보고 기준을 옮기지 않게).
    - as-of 위반 0 은 하드 게이트라 조정할 수 없다.
    - 이미 조정 기록이 있으면 ThresholdsLocked.
    """
    from . import log as explog
    from .access import TestAccess

    path = Path(thresholds_path or default_thresholds_path())
    cfg = load(path)
    if cfg.get("adjustments"):
        a = cfg["adjustments"][0]
        raise ThresholdsLocked(f"통과 기준 숫자는 1회만 조정할 수 있다(이미 {a['ts']} 조정: {a['reason']}).")
    if not (reason or "").strip():
        raise ThresholdAdjustRefused("기준 숫자 조정에는 이유(--reason)가 필요하다.")
    if not changes:
        raise ThresholdAdjustRefused("바꿀 기준이 없다(--set 이름=값).")
    adjustable = ADJUSTABLE_V2 if cfg["version"] == 2 else ADJUSTABLE
    for k in changes:
        if k == "max_as_of_violations":
            raise ThresholdAdjustRefused("as-of 위반 0 은 하드 게이트라 조정할 수 없다.")
        if k not in adjustable:
            raise ThresholdAdjustRefused(f"알 수 없는 기준: {k} (조정 가능: {', '.join(adjustable)})")
    log_path = Path(log_path or explog.default_log_path())
    devs = [json.loads(l) for l in (log_path.read_text(encoding="utf-8").splitlines() if log_path.exists() else [])
            if l.strip()]
    devs = [r for r in devs if r["split"] == "dev"]
    if not devs:
        raise ThresholdAdjustRefused(f"기준선(dev 평가)을 먼저 측정해야 조정할 수 있다(실험 로그 {log_path} 에 dev 실행 없음).")
    used = TestAccess(access_log).used()
    if used:
        raise ThresholdAdjustRefused(f"테스트 분할을 이미 {used}회 평가했다. 테스트 결과를 본 뒤에는 기준을 조정할 수 없다.")
    t = cfg["thresholds"]
    before = {k: t[k] for k in changes}
    after = {k: float(v) for k, v in changes.items()}
    t.update(after)
    cfg["adjustments"] = [{"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                           "commit": explog.git_commit(), "reason": reason.strip(),
                           "baseline_run_id": devs[-1]["run_id"], "before": before, "after": after}]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return cfg


def format_lines(gate: dict) -> list[str]:
    out = []
    for c in gate["criteria"]:
        v = "-" if c["value"] is None else (f"{c['value']:.3f}" if isinstance(c["value"], float) else c["value"])
        mark = "통과" if c["passed"] else "실패"
        note = f" ({c['note']})" if c["note"] else ""
        out.append(f"  [{mark}] {c['label']} {v} {'≤' if c['op'] == '<=' else '≥'} {c['threshold']}{note}")
    head = "통과" if gate["passed"] else "실패"
    name = "v2 독립 지표" if gate.get("version") == 2 else "D11"
    return [f"[통과 기준 {name}] {head}" + (" (기준 숫자 조정됨)" if gate.get("adjusted") else "")] + out

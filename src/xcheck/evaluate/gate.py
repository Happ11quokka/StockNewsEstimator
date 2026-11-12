"""통과 기준(D11) 자동 판정과 기준 숫자 설정.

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


def load(path: Optional[Path] = None) -> dict:
    path = Path(path or default_thresholds_path())
    if not path.exists():
        return {"thresholds": dict(DEFAULT_THRESHOLDS), "adjustments": []}
    return json.loads(path.read_text(encoding="utf-8"))


def _same_config(a: dict, b: dict) -> bool:
    return all(a["config"].get(k) == b["config"].get(k) for k in SAME_CONFIG_KEYS) and \
        a["commit"].get("sha") == b["commit"].get("sha")


def latest_dev_run(line: dict, log_path: Path) -> Optional[dict]:
    """실험 로그에서 line 과 같은 설정·같은 커밋인 가장 최근 dev 실행."""
    log_path = Path(log_path)
    if not log_path.exists():
        return None
    found = None
    for raw in log_path.read_text(encoding="utf-8").splitlines():
        if raw.strip():
            row = json.loads(raw)
            if row["split"] == "dev" and row["run_id"] != line["run_id"] and _same_config(row, line):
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
    """실험 로그 한 줄(line)을 통과 기준으로 판정한다."""
    cfg = load(thresholds_path)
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
    return {"passed": all(c["passed"] for c in crit), "dev_run_id": dev_run_id,
            "adjusted": bool(cfg.get("adjustments")), "criteria": crit}


class ThresholdAdjustRefused(RuntimeError):
    """기준 숫자 조정 거부(이유 없음, 기준선 전, 테스트 접근 뒤, 조정 불가 항목)."""


class ThresholdsLocked(ThresholdAdjustRefused):
    """기준 숫자는 이미 한 번 조정됐다."""


ADJUSTABLE = ("max_dev_drop_pp", "min_macro_f1", "min_citation_precision")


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
    for k in changes:
        if k == "max_as_of_violations":
            raise ThresholdAdjustRefused("as-of 위반 0 은 하드 게이트라 조정할 수 없다.")
        if k not in ADJUSTABLE:
            raise ThresholdAdjustRefused(f"알 수 없는 기준: {k} (조정 가능: {', '.join(ADJUSTABLE)})")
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
    return [f"[통과 기준 D11] {head}" + (" (기준 숫자 조정됨)" if gate.get("adjusted") else "")] + out

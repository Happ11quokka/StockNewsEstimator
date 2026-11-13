"""FinDVer 결과표: 엔진 / 같은 모델 대조군 / Opus judge / 논문 기준선(마크다운).

논문 기준선(Table 3, RAG + CoT, test 평균 정확도)은 논문 숫자를 그대로 적는다. GPT-4o 와 Claude-3.5-Sonnet 은
저장소에 문항별 출력(processed_cot_outputs, gpt-4o-mini 로 뽑은 라벨)이 있어 공개 test 정답으로 다시 채점하고
같은 문항 대응 부트스트랩 차이도 낸다(다시 계산한 값이 논문 76.2·70.4 와 같다).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from .data import load_items
from .modes import Prediction
from .score import paired_difference, score

PAPER_TEST = [  # 논문 Table 3, RAG(text-embedding-3-large top-10) + CoT, test 평균
    ("인간 전문가", 93.3), ("인간 비전문가", 86.7), ("GPT-4o", 76.2), ("Mistral-Large", 75.8),
    ("Qwen2.5-72B", 74.9), ("Llama-3.1-70B", 74.5), ("Gemini-1.5-Pro", 73.2), ("Claude-3.5-Sonnet", 70.4),
]
RELEASED = {"GPT-4o": "gpt-4o", "Claude-3.5-Sonnet": "claude-3-5-sonnet-20241022"}
ROWS = [("engine", "엔진 영어 공시 모드 (claude-sonnet-5-5)"), ("control", "대조군: 같은 모델 + 논문 CoT 프롬프트"),
        ("judge", "Opus judge (claude-opus-5-5)")]


def load_preds(path: Path) -> list[Prediction]:
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        out.append(Prediction(d["example_id"], d["mode"], d["label"], d["engine_label"], d.get("reason", ""),
                              d.get("checks", []), d.get("cited", [])))
    return out


def released_preds(raw_dir: Path, name: str) -> Optional[list[Prediction]]:
    path = Path(raw_dir) / "outputs/test_outputs/rag/processed_cot_outputs" / f"{RELEASED[name]}.json"
    if not path.exists():
        return None
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [Prediction(r["example_id"], name, r["extracted_label"] if r["extracted_label"] in ("entailed", "refuted")
                       else None, "") for r in rows]


def _row(name: str, s: dict, spend: Optional[float] = None) -> str:
    sub = s["by_subset"]
    lo, hi = s["accuracy_ci95"]
    dec = "—" if s["accuracy_on_decided"] is None else f"{s['accuracy_on_decided']}"
    cost = "" if spend is None else f" ${spend:.2f}"
    return (f"| {name} | **{s['accuracy']}** ({lo}–{hi}) | {sub.get('ie', {}).get('accuracy', '—')} | "
            f"{sub.get('numeric', {}).get('accuracy', '—')} | {sub.get('knowledge', {}).get('accuracy', '—')} | "
            f"{s['undetermined_rate']}% | {dec} | {s['accuracy_official_none_random']} |{cost}")


def report_table(results_dir: Path, split: str, *, items_path: Path, raw_dir: Optional[Path] = None) -> str:
    results_dir = Path(results_dir)
    items = load_items(items_path)
    preds: dict[str, list[Prediction]] = {}
    lines = [f"FinDVer {split} ({len(items)}문항), 공식 top-10 검색 문단(text-embedding-3-large). 정확도 = 논문 "
             "get_result 식을 우리 라벨로 직접 계산(gpt-4o-mini 라벨 추출 단계 없음), 판단불가는 오답. "
             "괄호 = 문항 부트스트랩 95% CI.", "",
             "| 시스템 | 정확도 (95% CI) | IE | MATH | KNOW | 판단불가 | 판정한 것만 | 공식식(판단불가 무작위) | 실지출",
             "|---|---|---|---|---|---|---|---|---|"]
    for mode, name in ROWS:
        res_path, pred_path = results_dir / f"results_{split}_{mode}.json", results_dir / f"preds_{split}_{mode}.jsonl"
        if not (res_path.exists() and pred_path.exists()):
            continue
        res = json.loads(res_path.read_text(encoding="utf-8"))
        preds[mode] = load_preds(pred_path)
        lines.append(_row(name, score(items, preds[mode]), res.get("spend_usd")))
    if split == "test" and raw_dir is not None:
        for name in RELEASED:
            rp = released_preds(raw_dir, name)
            if rp is not None:
                preds[name] = rp
                lines.append(_row(f"{name} (논문 공개 출력 재채점)", score(items, rp)))
    lines += ["", "논문 기준선(Table 3, RAG + CoT, test 평균 정확도): "
              + ", ".join(f"{n} {v}" for n, v in PAPER_TEST) + ".", ""]
    diffs = []
    if "engine" in preds and "control" in preds:
        diffs.append(("엔진 − 대조군", "engine", "control"))
    for name in RELEASED:
        if "engine" in preds and name in preds:
            diffs.append((f"엔진 − {name}", "engine", name))
        if "control" in preds and name in preds:
            diffs.append((f"대조군 − {name}", "control", name))
    for label, a, b in diffs:
        d = paired_difference(items, preds[a], preds[b])
        lines.append(f"- {label}: {d['diff']:+}%p (대응 부트스트랩 95% CI {d['ci95'][0]}–{d['ci95'][1]})")
    return "\n".join(lines) + "\n"

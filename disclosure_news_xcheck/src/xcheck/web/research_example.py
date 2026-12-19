"""시연용 단일·멀티 비교: 실제로 실행한 결과 한 쌍을 화면에 필요한 칸만 골라 저장하고, 저장본을 그대로 읽어 준다.

화면을 열 때는 LLM 도 외부 자료도 부르지 않는다. 저장본은 공개 레포에 들어가므로 조사 메모와 기사 요약은 넣지 않는다(기사는 제목,
날짜, 링크만). 새로 만들 때:
  uv run xcheck research --company … --mode single|centralized --json --send > …   (비용 발생)
  uv run python -m xcheck.web.research_example <single.json> <centralized.json> --commit <커밋> --cap-usd <상한> [--note …]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from xcheck.research.check import cited_ids
from xcheck.research.types import Report
from xcheck.web.research_jobs import EXCERPT

PATH = Path(__file__).parent / "examples" / "research_compare.json"
MODES = ("single", "centralized")
SAME = ("question", "company", "as_of")


def public_run(d: dict) -> dict:
    """`xcheck research --json` 의 결과 → 화면에 내보낼 칸(research_jobs.public_result 와 같은 모양)."""
    by_id = {e["id"]: e for e in d["evidence"]}
    sentences = Report.model_validate(d["report"]).sentences()
    wanted, queue = set(), [i for s in sentences for i in (*s.evidence_ids, *cited_ids(s.text))]
    while queue:
        e = by_id.get(queue.pop())
        if e and e["id"] not in wanted:
            wanted.add(e["id"])
            queue += e["inputs"]

    def evidence(e: dict) -> dict:
        text = "" if e["kind"] == "뉴스" else e["content"]
        return {"id": e["id"], "kind": e["kind"], "title": e["title"], "date": e["date"],
                "url": e["url"] if (e["url"] or "").startswith(("https://", "http://")) else "",
                "excerpt": text[:EXCERPT], "truncated": len(text) > EXCERPT, "inputs": list(e["inputs"])}

    return {**{k: d[k] for k in ("mode", "started_at", "seconds", "stop_reason", "partial", "missing", "cost_usd",
                                 "unconfirmed_usd", "usage_by_agent", "report")},
            "models": sorted({c["model"] for c in d["calls"]}), "evidence": [evidence(e) for e in by_id.values() if e["id"] in wanted],
            "evidence_total": len(by_id), "moved_by_check": len(d["check_failures"])}


def build(single: dict, centralized: dict, *, commit: str, cap_usd: float, notes: list[str] = ()) -> dict:
    """조건이 같은 완전한 실행 두 개만 한 쌍으로 묶는다."""
    runs = dict(zip(MODES, (single, centralized)))
    for mode, d in runs.items():
        if d["mode"] != mode:
            raise ValueError(f"{mode} 자리에 {d['mode']} 결과가 있습니다")
        if d["report"] is None or d["partial"]:
            raise ValueError(f"{mode} 결과가 완전하지 않습니다")
    if any(single[k] != centralized[k] for k in SAME):
        raise ValueError("두 실행의 질문, 기업, 기준일이 다릅니다")
    return {**{k: single[k] for k in SAME}, "commit": commit, "cap_usd": cap_usd, "notes": list(notes),
            "runs": {m: public_run(d) for m, d in runs.items()}}


def load() -> dict:
    return json.loads(PATH.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="시연용 단일·멀티 비교 저장본을 만든다(LLM 을 부르지 않음)")
    ap.add_argument("single", type=Path)
    ap.add_argument("centralized", type=Path)
    ap.add_argument("--commit", required=True, help="두 실행을 돌린 코드의 커밋")
    ap.add_argument("--cap-usd", type=float, required=True, help="그때의 실행당 상한")
    ap.add_argument("--note", action="append", default=[], help="두 보고서를 읽고 적은 차이(여러 번)")
    a = ap.parse_args(argv)
    out = build(*(json.loads(p.read_text(encoding="utf-8")) for p in (a.single, a.centralized)),
                commit=a.commit, cap_usd=a.cap_usd, notes=a.note)
    PATH.parent.mkdir(exist_ok=True)
    PATH.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

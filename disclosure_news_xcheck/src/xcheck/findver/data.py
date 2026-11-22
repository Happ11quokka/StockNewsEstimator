"""FinDVer(EMNLP 2024) 문항 + 공식 top-10 검색 결과(text-embedding-3-large) → 판정 입력.

원본 저장소 배치(raw_dir 아래):
  data/{split}.json                                                문항(statement, entailment_label, …)
  outputs/{split}_outputs/retriever_output/top_10/{RETRIEVER}.json  문항별 검색 문단 번호
  financial_reports/{report}                                       공시 문단(context[i].context)

원본은 신뢰하지 않는 데이터다. JSON 으로만 읽고, 그 안의 코드는 실행하지 않는다.
보고서 원본은 크므로(약 680MB) 쓰는 문단만 뽑아 compact jsonl(items_{split}.jsonl)로 저장해 둔다.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

RETRIEVER = "text-embedding-3-large"
TOP_K = 10


@dataclass(frozen=True)
class Paragraph:
    id: int
    text: str


@dataclass(frozen=True)
class Item:
    example_id: str
    subset: str  # ie | numeric | knowledge
    split: str  # testmini | test
    statement: str
    gold: str  # entailed | refuted
    report: str
    relevant_context: list[int] = field(default_factory=list)  # 사람이 표시한 근거 문단(채점 보조용)
    paragraphs: list[Paragraph] = field(default_factory=list)  # 공식 검색 결과 순서 그대로

    def context(self) -> str:
        """논문 RAG 입력(utils/model_input_utils.get_context)과 같은 표기."""
        return "\n".join(f"[paragraph id = {p.id}] {p.text}" for p in self.paragraphs)

    def paragraph(self, pid: int) -> Paragraph | None:
        return next((p for p in self.paragraphs if p.id == pid), None)


def build_items(raw_dir: Path, split: str, *, retriever: str = RETRIEVER, top_k: int = TOP_K) -> list[Item]:
    raw_dir = Path(raw_dir)
    rows = json.loads((raw_dir / "data" / f"{split}.json").read_text(encoding="utf-8"))
    ret_path = raw_dir / "outputs" / f"{split}_outputs" / "retriever_output" / f"top_{top_k}" / f"{retriever}.json"
    retrieved = {r["example_id"]: r["retrieved_context"]
                 for r in json.loads(ret_path.read_text(encoding="utf-8"))}
    reports: dict[str, list[dict]] = {}
    items = []
    for r in rows:
        if r["report"] not in reports:
            doc = json.loads((raw_dir / "financial_reports" / r["report"]).read_text(encoding="utf-8"))
            reports[r["report"]] = doc["context"]
        ctx = reports[r["report"]]
        paragraphs = [Paragraph(int(i), ctx[int(i)]["context"]) for i in retrieved[r["example_id"]]]
        items.append(Item(example_id=r["example_id"], subset=r["subset"], split=r["split"],
                          statement=r["statement"], gold="entailed" if r["entailment_label"] else "refuted",
                          report=r["report"], relevant_context=[int(i) for i in r.get("relevant_context") or []],
                          paragraphs=paragraphs))
    return items


def save_items(items: list[Item], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(asdict(it), ensure_ascii=False) + "\n")
    return path


def load_items(path: Path) -> list[Item]:
    items = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        d["paragraphs"] = [Paragraph(**p) for p in d["paragraphs"]]
        items.append(Item(**d))
    return items

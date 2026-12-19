"""FinanceBench(Patronus AI, arXiv 2311.11944)의 공개 150문항. 문항, 정답, 공시 PDF 를 고정한 커밋에서 받는다.

라이선스가 비상업용(CC BY-NC 4.0)이라 문항과 공시는 레포에 넣지 않고 실험 폴더에만 둔다.

- 자료는 문항에 나온 32개 기업의 공시 전부(289개)다. 정답이 든 문서의 이름은 에이전트에게 주지 않는다.
- 공개 데이터에는 채점 기준표가 없다. 정답 하나를 기준으로 바꿔 미국 문항과 같은 채점기로 채점한다.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Callable

from xcheck.fsutil import atomic_write_text
from xcheck.research import Company
from xcheck.research.filing_corpus import clean_page, company_file

from .sets import Bench, Item, SetError, pick_pilot, sha256

COMMIT = "cc39aeb4afdf33909ee1412188bf89035950c2eb"
RAW = f"https://raw.githubusercontent.com/patronus-ai/financebench/{COMMIT}"
TREE = f"https://api.github.com/repos/patronus-ai/financebench/git/trees/{COMMIT}?recursive=1"
QUESTIONS, DOCUMENTS = "financebench_open_source.jsonl", "financebench_document_information.jsonl"
SHA256 = {QUESTIONS: "a5a2aa673e573e55675fc3c0f9aa38c1cf59d2abc91edb077534f71f10a71877",
          DOCUMENTS: "1c69127783879de8cdadb159d2181f39bc3123b8e0ebf74031c3969d69189575"}
COUNT = 150
AS_OF = date(2024, 12, 31)  # 모든 공시보다 뒤인 날. 모든 문항에 똑같이 쓴다
MANIFEST = "manifest.json"
_THIS = re.compile(r"\bthis (?:10-?[KQ]|8-?K|report|filing|document)\b", re.I)
FORMS = {"10k": "10-K", "10q": "10-Q", "8k": "8-K", "Earnings": "실적 발표", "10k_annualreport": "연차보고서(10-K)"}


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def questions(folder: Path) -> list[dict]:
    path = folder / QUESTIONS
    if not path.exists():
        raise SetError("FinanceBench 문항이 없습니다. `xcheck research-eval fetch-fb` 로 받으세요")
    if sha256(path.read_bytes()) != SHA256[QUESTIONS]:
        raise SetError("FinanceBench 문항 파일이 고정한 원본과 다릅니다")
    rows = _jsonl(path)
    if len(rows) != COUNT:
        raise SetError(f"FinanceBench 문항이 {COUNT}개가 아닙니다: {len(rows)}개")
    return rows


def item_id(row: dict) -> str:
    return "fb-" + row["financebench_id"].removeprefix("financebench_id_")


def question(row: dict) -> str:
    """문항의 글. 'this 10K report' 처럼 어느 문서인지 글로는 알 수 없는 문항에만 문서를 밝힌다(두 방식에 똑같이)."""
    text = row["question"].strip()
    return f"{text}\n(The report in question: {row['doc_name']})" if _THIS.search(text) else text


def rubric(row: dict) -> list[dict]:
    """정답 하나를 채점 기준 둘로. 어느 방식의 보고서든 같은 글이다."""
    return [{"operator": "correctness", "criteria": "The report answers the question with the same conclusion and the same key "
             f"figures as this reference answer (rounding differences, caveats and a different level of detail are fine as long as the "
             f"stated facts support that conclusion; not giving a figure the question asks for is not fine): {row['answer']}"},
            {"operator": "contradiction", "criteria": f"Reference answer: {row['answer']}"}]


def load(folder: Path) -> Bench:
    rows = questions(folder)
    items = [Item("fb", item_id(r), r["question_type"], question(r), Company(r["company"]), AS_OF) for r in rows]

    def gold(name: str) -> dict[str, dict]:
        return {item_id(r): {"id": item_id(r), "answer": str(r["answer"]), "rubric": rubric(r)} for r in rows}

    return Bench({"fb": items}, gold, {"fb": pick_pilot(items)}, {"fb": SHA256[QUESTIONS], "fb_corpus": corpus_hash(folder)})


def corpus_hash(folder: Path) -> str:
    """추출한 글의 해시. 파일이 목록과 다르면 SetError."""
    path = folder / "corpus" / MANIFEST
    if not path.exists():
        raise SetError("FinanceBench 공시가 없습니다. `xcheck research-eval fetch-fb` 로 받으세요")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    for name, want in manifest["files"].items():
        f = path.parent / name
        if not f.exists() or sha256(f.read_bytes()) != want:
            raise SetError(f"추출해 둔 공시가 바뀌었습니다: {name}. fetch-fb 로 다시 받으세요")
    return sha256(json.dumps(manifest, sort_keys=True))


def extract(pdf: bytes) -> list[str]:
    """PDF → 쪽마다의 글. poppler 의 pdftotext 를 쓴다."""
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(pdf)
        f.flush()
        out = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", f.name, "-"], capture_output=True, check=True, timeout=180).stdout
    return [clean_page(p) for p in out.decode("utf-8", errors="replace").removesuffix("\f").split("\f")]


def fetch(folder: Path, get: Callable[[str], bytes], log: Callable[[str], None] = print) -> dict:
    """문항과 공시를 받아 확인하고 글을 추출한다. 받은 PDF 는 남겨 두고, 다시 부르면 모자란 것만 받는다."""
    (folder / "pdfs").mkdir(parents=True, exist_ok=True)
    for name, want in SHA256.items():
        data = get(f"{RAW}/data/{name}")
        if sha256(data) != want:
            raise SetError(f"받은 {name} 이 고정한 원본과 다릅니다")
        (folder / name).write_bytes(data)
    blobs = {x["path"]: x["sha"] for x in json.loads(get(TREE))["tree"]}
    companies = {r["company"] for r in questions(folder)}
    docs = {d["doc_name"]: d for d in _jsonl(folder / DOCUMENTS) if d["company"] in companies}  # 같은 문서가 두 번 적힌 줄이 있다

    def one(name: str) -> list[str]:
        path, want = folder / "pdfs" / f"{name}.pdf", blobs[f"pdfs/{name}.pdf"]
        if not path.exists() or _git_sha(path.read_bytes()) != want:
            data = get(f"{RAW}/pdfs/{name}.pdf")
            if _git_sha(data) != want:
                raise SetError(f"받은 공시가 원본과 다릅니다: {name}")
            path.write_bytes(data)
        return extract(path.read_bytes())

    names = sorted(docs)
    with ThreadPoolExecutor(8) as pool:
        pages = dict(zip(names, pool.map(one, names)))
    files, out = {}, folder / "corpus"
    out.mkdir(exist_ok=True)
    for company in sorted(companies):
        rows = [{"name": n, "company": company, "form": FORMS.get(docs[n]["doc_type"], docs[n]["doc_type"]),
                 "period": _period(n, docs[n]), "url": docs[n]["doc_link"] or "", "pages": pages[n]}
                for n in names if docs[n]["company"] == company]
        text = json.dumps(rows, ensure_ascii=False)
        atomic_write_text(out / company_file(company), text)
        files[company_file(company)] = sha256(text)
    empty = {n: sum(not p for p in pages[n]) for n in names if not all(pages[n])}
    atomic_write_text(out / MANIFEST, json.dumps({"commit": COMMIT, "files": files}, indent=1))
    log(f"기업 {len(companies)}곳, 공시 {len(names)}개, {sum(map(len, pages.values())):,}쪽. 글이 없는 쪽 {sum(empty.values())}개")
    return {"documents": len(names), "empty": empty}


def _period(name: str, doc: dict) -> str:
    """문서 이름의 기간(예: 2022Q2, 2023 dated-2023-05-30). 회사의 회계연도 기준이다."""
    parts = name.split("_")
    found = [p for p in parts if p[:4].isdigit() and len(p) in (4, 6)] + [p for p in parts if p.startswith("dated-")]
    return " ".join(found) or str(doc["doc_period"])


def _git_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()

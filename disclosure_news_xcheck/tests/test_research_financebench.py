"""FinanceBench 연구(multi-agent-analysis 티켓 18): 내려받은 공시만 쓰는 도구와, 따로 고정하는 실험. 문항과 공시는 지어낸 것이다."""
import hashlib
import json
from datetime import date

import pytest

from test_research import tool
from test_research_eval import NOW, Client
from xcheck.research import Budget, Company, EvidenceStore, ToolContext
from xcheck.research.calculator import CalcInput, resolve
from xcheck.research.filing_corpus import CorpusToolset, Filing, clean_page, load_company
from xcheck.research.types import Evidence
from xcheck.research_eval import financebench as fb, results
from xcheck.research_eval.frozen import Experiment, compute
from xcheck.research_eval.kits import CorpusKit
from xcheck.research_eval.runner import run
from xcheck.research_eval.schedule import schedule
from xcheck.research_eval.sets import SetError

BALANCE = "Consolidated Balance Sheet\n(Millions) | 2018 | 2017\nTotal current assets | 13,709 | 14,277"
FILINGS = [Filing("ACME_2018_10K", "Acme", "10-K", "2018", "https://example.com/a.pdf", ("Cover page", "", BALANCE)),
           Filing("ACME_2017_10K", "Acme", "10-K", "2017", "https://example.com/b.pdf", ("Risk factors about assets",))]


def call(name, **kw):
    ctx = ToolContext(Company("Acme"), date(2024, 12, 31), EvidenceStore(), Budget(), lambda _: None)
    built = {t.name: t for t in CorpusToolset(FILINGS).build(ctx)}
    return json.loads(built[name].call(kw)), ctx.evidence.all()


def test_tables_keep_their_columns():
    page = "   (Millions)            2018        2017\n\n\n  Net income      $     5,363     $  (4,869 )\n Margin     12.5 %\n Growth     (14.1)%\n"
    assert clean_page(page) == "(Millions) | 2018 | 2017\n\nNet income | $5,363 | ($4,869)\nMargin | 12.5%\nGrowth | (14.1%)"


def test_losses_are_negative_and_a_percent_heading_stays_its_own_column():
    page = clean_page("(Millions)    2018    2017    % Change\nNet income    $ 5,363    $ (4,869)    12.5 %    3 % b")
    assert page == "(Millions) | 2018 | 2017 | % Change\nNet income | $5,363 | ($4,869) | 12.5% | 3 % b"
    assert clean_page("Sales    2018    %    2017    %") == "Sales | 2018 | % | 2017 | %"
    e = Evidence("E1", "공시 원문", "10-K", "", "", clean_page("(Millions)    2018    2017\nNet income    $ 5,363    $ (4,869)"))
    assert resolve(CalcInput(evidence_id="E1", quote="Net income | $5,363 | ($4,869)", number="(4,869)"), e).number == -4_869_000_000


def test_search_points_to_the_page_and_only_reading_makes_evidence():
    found, evidence = call("search_filings", query="total current assets")
    assert (found["hits"][0]["document"], found["hits"][0]["page"]) == ("ACME_2018_10K", 3) and evidence == []
    read, evidence = call("read_filing", document="ACME_2018_10K", page=2, pages=3)
    assert [p["page"] for p in read["pages"]] == [2, 3] and "evidence_id" not in read["pages"][0]
    assert [(e.content, e.url) for e in evidence] == [(BALANCE, "https://example.com/a.pdf")]


@pytest.mark.parametrize("name,kw", [("read_filing", dict(document="OTHER_2018_10K", page=1)), ("read_filing", dict(document="ACME_2018_10K", page=9)),
                                     ("search_filings", dict(query="한국어"))])
def test_wrong_input_is_explained(name, kw):
    from xcheck.research.types import ToolError
    with pytest.raises(ToolError):
        call(name, **kw)


# ---------- 받기와 연구 흐름 ----------

@pytest.fixture
def source(monkeypatch):
    """가짜 원본 저장소. get(url) 로 읽는다."""
    rows = [{"financebench_id": f"financebench_id_{n:02d}", "company": "Acme", "doc_name": "ACME_2018_10K", "question_type": f"t{n % 3}",
             "question": f"Question {n}?", "answer": f"GOLD-{n}", "evidence": []} for n in range(8)]
    docs = [{"doc_name": f.name, "company": c, "doc_type": "10k", "doc_period": 2018, "doc_link": f.url}
            for f, c in ((FILINGS[0], "Acme"), (FILINGS[0], "Acme"), (FILINGS[1], "Acme"))] + [
            {"doc_name": "ZED_2018_10K", "company": "Zed", "doc_type": "10k", "doc_period": 2018, "doc_link": ""}]
    files = {f"{fb.RAW}/data/{fb.QUESTIONS}": "\n".join(map(json.dumps, rows)).encode(),
             f"{fb.RAW}/data/{fb.DOCUMENTS}": "\n".join(map(json.dumps, docs)).encode()}
    pdfs = {f.name: "\f".join(f.pages).encode() for f in FILINGS}
    files |= {f"{fb.RAW}/pdfs/{n}.pdf": b for n, b in pdfs.items()}
    files[fb.TREE] = json.dumps({"tree": [{"path": f"pdfs/{n}.pdf", "sha": hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()}
                                          for n, b in pdfs.items()]}).encode()
    monkeypatch.setattr(fb, "SHA256", {n: hashlib.sha256(files[f"{fb.RAW}/data/{n}"]).hexdigest() for n in (fb.QUESTIONS, fb.DOCUMENTS)})
    monkeypatch.setattr(fb, "COUNT", len(rows))
    monkeypatch.setattr(fb, "extract", lambda pdf: pdf.decode().split("\f"))
    return files


def fetched(tmp_path, source):
    exp = Experiment(tmp_path / "fb")
    exp.folder.mkdir()
    fb.fetch(exp.folder, source.__getitem__, lambda _: None)
    return exp


def test_fetch_keeps_only_the_asked_companies_and_rejects_changed_files(tmp_path, source):
    exp = fetched(tmp_path, source)
    assert {f.name for f in load_company(exp.folder / "corpus", "Acme")} == {"ACME_2017_10K", "ACME_2018_10K"}
    assert len(fb.load(exp.folder).pilot["fb"]) == 5
    (exp.folder / "corpus" / "Acme.json").write_text("[]")
    with pytest.raises(SetError):
        fb.load(exp.folder)
    with pytest.raises(SetError):
        fb.fetch(tmp_path / "other", {**source, f"{fb.RAW}/pdfs/ACME_2017_10K.pdf": b"changed"}.__getitem__, lambda _: None)


def test_study_runs_without_outside_services_and_hides_the_gold(tmp_path, source, monkeypatch):
    for k in ("TAVILY_API_KEY", "XCHECK_SEC_CONTACT", "DART_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    exp = fetched(tmp_path, source)
    bench, kit = fb.load(exp.folder), CorpusKit(exp.folder / "corpus")
    assert kit.missing() == []
    exp.freeze(bench, source_db=tmp_path / "none.sqlite", at=NOW)  # 한국 문항이 없으면 공시 DB 가 필요 없다
    tasks = [t for t in schedule(bench.ids, bench.pilot) if t.stage == "pilot"]
    import test_research_eval as harness
    monkeypatch.setattr(harness, "tool", lambda name, *a, **kw: tool("read_filing", document="ACME_2018_10K", page=3))
    client = Client("Total current assets were $13,709 million")
    out = run(exp, bench, tasks, {"fb": kit}, cap_usd=50, client=client, clock=lambda: NOW, sleep=lambda _: None, log=lambda _: None)
    assert (out.ran, out.graded, out.stopped) == (10, 10, "")
    seen = json.dumps([r for _, r in client.requests], ensure_ascii=False, default=vars)
    assert "GOLD-" not in seen and "Question" in seen
    assert all("GOLD-" in json.dumps(g, ensure_ascii=False) for g in client.graded) and len(client.graded) == 10
    t = results.tables(exp, tasks, exp.frozen())
    assert set(t["main"]["sets"]) == {"fb"} and "FinanceBench" in results.report_text(t)


def test_cli_counts_only_the_first_questions_and_needs_a_cap(tmp_path, source, capsys, monkeypatch):
    from xcheck import cli as main
    exp = fetched(tmp_path, source)
    args = ["research-eval", "run", "--study", "fb", "--dir", str(exp.folder), "--stage", "all", "--questions", "6"]
    assert main.main(args) == 0
    out = capsys.readouterr().out
    assert "FinanceBench 6문항" in out and "남은 조사 12회" in out and "Tavily" not in out and "freeze" in out
    assert main.main([*args, "--send"]) == 2


def test_only_a_question_about_this_report_names_the_document():
    row = {"doc_name": "ACME_2021_10K", "question": "Which companies are mentioned in this 10K report?"}
    assert "ACME_2021_10K" in fb.question(row)
    assert fb.question({**row, "question": "Is this a capital-intensive business in FY2021?"}) == "Is this a capital-intensive business in FY2021?"


def test_changing_the_rubric_asks_for_grading_again_but_not_for_research(tmp_path, source, monkeypatch):
    exp = fetched(tmp_path, source)
    before = compute(fb.load(exp.folder), None)
    monkeypatch.setattr(fb, "rubric", lambda row: [{"operator": "correctness", "criteria": row["answer"]}])
    after = compute(fb.load(exp.folder), None)
    assert before["run_id"] == after["run_id"] and before["grade_id"] != after["grade_id"]


def test_commands_explain_problems_in_one_line(tmp_path, source, capsys, monkeypatch):
    from xcheck import cli as main
    exp = fetched(tmp_path, source)
    exp.freeze(fb.load(exp.folder), source_db=tmp_path / "none.sqlite", at=NOW)
    for command in ("cost", "report"):
        assert main.main(["research-eval", command, "--study", "fb", "--dir", str(exp.folder), "--questions", "0"]) == 2
    assert "--questions" in capsys.readouterr().err
    monkeypatch.setattr(fb.shutil, "which", lambda _: None)
    assert main.main(["research-eval", "fetch-fb", "--dir", str(tmp_path / "x")]) == 2
    assert "poppler" in capsys.readouterr().err

    def broken(pdf):
        raise fb.subprocess.TimeoutExpired("pdftotext", 180)
    monkeypatch.setattr(fb, "extract", broken)
    with pytest.raises(SetError, match="ACME_20"):
        fb.fetch(tmp_path / "y", source.__getitem__, lambda _: None)


def test_fetch_us_works_without_a_folder(tmp_path, capsys, monkeypatch):
    from xcheck import cli as main, config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    bad = tmp_path / "bad.csv"
    bad.write_text("x")
    assert main.main(["research-eval", "fetch-us", "--from", str(bad)]) == 2  # 파일이 원본과 다르다는 안내까지 간다

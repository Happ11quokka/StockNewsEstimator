"""테스트 분할 잠금(최대 2회, 접근 기록)과 통과 기준 자동 판정 (티켓 07).

공개 진입점 run_eval(guard=TestAccess(...)) 과 `xcheck eval` / `xcheck gate` CLI 만 부른다.
사건·기사·라벨은 모두 합성(실제 뉴스 원문 아님)이고, verify 는 정답을 아는 가짜라 아무것도 보내지 않는다.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from conftest import build_dart_db
from xcheck.dataset import build_dataset, freeze_manifest
from xcheck.evaluate import EvalRefused, TestAccess, TestAccessDenied, run_eval
from xcheck.label import LabeledArticle, to_article
from xcheck.verify import Claim, Evidence, Verdict

CORP = "00877059"  # 삼성바이오로직스(픽스처 DB 의 기업)
# 합성 공급계약: 2023-08-01..10 (학습 쪽 → train/dev) + 2024-08-05 (테스트)
DATES = [f"202308{d:02d}" for d in range(1, 11)] + ["20240805"]


def rcept_no(i):
    return f"{DATES[i]}8000{i:02d}"


def amount(i):
    return 10_000_000_000 * (i + 1)


def eok(i):
    """기사 금액 표기(규칙 기반 숫자 정답이 '일치'로 보는 공시 금액 그대로)."""
    return f"{amount(i) // 100_000_000}억원"


def _add_contract(con, i):
    con.execute("INSERT INTO documents(rcept_no, corp_code, corp_name, doc_group, doc_subtype, report_nm,"
                " report_nm_norm, rcept_dt, is_correction) VALUES(?,?,?,?,?,?,?,?,0)",
                (rcept_no(i), CORP, "삼성바이오로직스", "exchange", "단일판매공급계약체결", "단일판매ㆍ공급계약체결",
                 "단일판매ㆍ공급계약체결", DATES[i]))
    fields = [("- 체결계약명", "합성 위탁생산계약", None), ("계약금액(원)", f"{amount(i):,}", float(amount(i))),
              ("매출액대비(%)", "1.00", 1.0), ("3. 계약상대", f"Synthetic Pharma {i}", None),
              ("시작일", "2024-01-01", None), ("종료일", "2027-12-31", None)]
    for seq, (label, value, num) in enumerate(fields):
        con.execute("INSERT INTO exchange_fields VALUES(?,?,?,?,?,?,?,?)",
                    (rcept_no(i), str(seq), seq, label, value, num, "text", "alternate"))


@pytest.fixture
def fx(tmp_path):
    """dev 2사건·test 1사건에 합성 기사 하나씩. 분할을 동결하고 경로 묶음을 돌려준다."""
    dart_db = build_dart_db(tmp_path / "dart.sqlite")
    con = sqlite3.connect(dart_db)
    con.execute("CREATE TABLE IF NOT EXISTS contract_chain(termination_rcept_no TEXT, corp_code TEXT,"
                " signing_rcept_no TEXT)")
    for i in range(len(DATES)):
        _add_contract(con, i)
    con.commit(); con.close()
    news_db = tmp_path / "news.sqlite"
    con = sqlite3.connect(news_db)
    con.executescript("""CREATE TABLE news(url TEXT, stock_code TEXT, company TEXT, title TEXT,
        published_at TEXT, published_date TEXT, sentences TEXT, context TEXT);""")
    for i, d in enumerate(DATES):
        day = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        con.execute("INSERT INTO news VALUES(?,?,?,?,?,?,?,?)",
                    (f"http://www.mk.co.kr/article/9100{i:04d}", "207940", "삼성바이오로직스",
                     f"삼성바이오로직스 합성 계약 {i}", f"{day}T10:00:00+09:00", day,
                     f"삼성바이오로직스가 {eok(i)} 규모의 합성 계약 {i} 을 맺었다.", None))
    con.commit(); con.close()
    ds = build_dataset(dart_db=dart_db, news_db=news_db)
    events = {s: [e for e in ds.events if e.split == s and e.articles] for s in ("dev", "test")}
    assert len(events["dev"]) == 2 and len(events["test"]) == 1  # 픽스처 전제
    return dict(dart_db=dart_db, news_db=news_db, manifest_path=freeze_manifest(ds, tmp_path / "manifest.json"),
                events=events, labels_dir=tmp_path / "labels", log_path=tmp_path / "runs" / "experiments.jsonl",
                out_dir=tmp_path / "runs" / "eval", access_log=tmp_path / "runs" / "test_access.jsonl",
                thresholds=tmp_path / "runs" / "gate.json")


def _index(e):
    """합성 사건의 번호(DATES 인덱스)."""
    return [rcept_no(i) for i in range(len(DATES))].index(e.disclosures[0].rcept_no)


def gold_for(fx, split):
    """기사마다 계약금액 주장 하나: judge 라벨 '일치', 근거 = 그 사건 공시."""
    out = {}
    for e in fx["events"][split]:
        i = _index(e)
        [n] = e.articles
        art = to_article(n)
        c = Claim(id=f"{art.id}#c1", article_id=art.id, field="계약금액", span=f"합성 계약 {i}")
        ev = Evidence(rcept_no=rcept_no(i), field="계약금액(원)", value=float(amount(i)),
                      rcept_dt=f"{DATES[i][:4]}-{DATES[i][4:6]}-{DATES[i][6:]}")
        out[art.id] = (e, art, [Verdict(claim=c, label="일치", evidence=[ev], reason="r")])
    return out


def write_labels(fx, split):
    fx["labels_dir"].mkdir(parents=True, exist_ok=True)
    with (fx["labels_dir"] / f"{split}.run1.jsonl").open("w", encoding="utf-8") as f:
        for aid, (e, art, verdicts) in gold_for(fx, split).items():
            la = LabeledArticle(event_id=e.event_id, split=split, url="u", as_of=e.articles[0].published_at[:10],
                                article=art, verdicts=verdicts)
            f.write(json.dumps(la.to_json(), ensure_ascii=False) + "\n")


def amount_verdict(fx, split, aid):
    """기사 금액 표기 주장(judge 라벨에는 없음 → 숫자 정답 층에서만 채점). 공시 금액 그대로라 정답 '일치'."""
    e, art, _ = gold_for(fx, split)[aid]
    c = Claim(id=f"{aid}#c2", article_id=aid, field="계약금액", span=eok(_index(e)))
    return Verdict(claim=c, label="일치", reason="r")


class Engine:
    """verify 대역. wrong 에 든 기사 ID 는 라벨을 '불일치'로 뒤집는다. crash_after 번째 호출에서 죽는다."""

    def __init__(self, fx, split, wrong=(), crash_after=None):
        self.preds = {aid: v + [amount_verdict(fx, split, aid)] for aid, (_, _, v) in gold_for(fx, split).items()}
        self.wrong, self.crash_after, self.calls = set(wrong), crash_after, 0

    def __call__(self, article, as_of, **kw):
        self.calls += 1
        if self.crash_after is not None and self.calls > self.crash_after:
            raise RuntimeError("verify 도중 죽음")
        out = [v.model_copy(deep=True) for v in self.preds.get(article.id, [])]
        if article.id in self.wrong:
            out = [v.model_copy(update={"label": "불일치"}) for v in out]
        return out


def run(fx, split, engine=None, **kw):
    kw.setdefault("few_shot_events", ())
    if split == "test":
        kw.setdefault("guard", TestAccess(fx["access_log"]))
    return run_eval(split, dart_db=fx["dart_db"], news_db=fx["news_db"], manifest_path=fx["manifest_path"],
                    labels_dir=fx["labels_dir"], log_path=fx["log_path"], out_dir=fx["out_dir"],
                    thresholds_path=fx["thresholds"], verify=engine or Engine(fx, split), **kw)


def accesses(fx):
    if not fx["access_log"].exists():
        return []
    rows = [json.loads(l) for l in fx["access_log"].read_text(encoding="utf-8").splitlines() if l.strip()]
    return [r for r in rows if r["kind"] == "access"]


# ---------- 테스트 분할 잠금: 최대 2회 ----------

def test_first_and_second_test_runs_are_recorded_and_the_third_is_refused_before_verify(fx):
    write_labels(fx, "test")

    run(fx, "test", purpose="중간 점검")
    run(fx, "test", purpose="최종")
    engine = Engine(fx, "test")
    with pytest.raises(TestAccessDenied, match="2회"):
        run(fx, "test", engine, purpose="한 번 더")

    assert engine.calls == 0
    log = accesses(fx)
    assert [a["n"] for a in log] == [1, 2]
    assert [a["purpose"] for a in log] == ["중간 점검", "최종"]
    manifest_sha = json.loads(fx["manifest_path"].read_text(encoding="utf-8"))["manifest_sha256"]
    for a in log:
        assert a["ts"] and set(a["commit"]) == {"sha", "dirty"} and a["manifest_sha256"] == manifest_sha


def test_runs_refused_before_verify_do_not_use_up_an_access(fx):
    from xcheck.evaluate import LabelsMissing

    with pytest.raises(LabelsMissing):  # 라벨 파일 없음 → verify 전 거부
        run(fx, "test", purpose="중간 점검")
    with pytest.raises(TestAccessDenied, match="목적"):  # 목적 없이는 열리지 않음
        run(fx, "test", purpose="  ")
    assert accesses(fx) == []

    write_labels(fx, "test")
    run(fx, "test", purpose="중간 점검")
    run(fx, "test", purpose="최종")
    assert [a["n"] for a in accesses(fx)] == [1, 2]


def test_deleting_a_committed_access_line_refuses_the_next_test_run(fx, tmp_path):
    import subprocess

    from xcheck.evaluate import TestAccessTampered

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=tmp_path, check=True,
                       capture_output=True)

    write_labels(fx, "test")
    run(fx, "test", purpose="중간 점검")
    git("init", "-q")
    git("add", "runs/test_access.jsonl")
    git("commit", "-q", "-m", "접근 기록")
    fx["access_log"].write_text("", encoding="utf-8")  # 기록을 지워 횟수를 되돌리려는 시도

    engine = Engine(fx, "test")
    with pytest.raises(TestAccessTampered):
        run(fx, "test", engine, purpose="최종")
    assert engine.calls == 0


def test_a_run_that_crashes_after_verify_started_counts_as_an_access_without_a_result_line(fx):
    write_labels(fx, "test")

    with pytest.raises(RuntimeError, match="도중"):
        run(fx, "test", Engine(fx, "test", crash_after=0), purpose="중간 점검")

    rows = [json.loads(l) for l in fx["access_log"].read_text(encoding="utf-8").splitlines()]
    assert [(r["kind"], r["n"]) for r in rows] == [("access", 1)]  # 끝나지 않은 접근
    report = run(fx, "test", purpose="최종")
    rows = [json.loads(l) for l in fx["access_log"].read_text(encoding="utf-8").splitlines()]
    assert [(r["kind"], r["n"]) for r in rows] == [("access", 1), ("access", 2), ("result", 2)]
    assert rows[-1]["run_id"] == report["run_id"]
    with pytest.raises(TestAccessDenied):
        run(fx, "test", purpose="재시도")


def test_cli_dry_run_on_the_test_split_shows_remaining_accesses_and_uses_none(fx, capsys):
    from xcheck.cli import main

    write_labels(fx, "test")
    run(fx, "test", purpose="중간 점검")
    assert main(["eval", "--split", "test", *cli_paths(fx)]) == 0
    assert main(["eval", "--split", "test", "--send", "--dry-run", "--purpose", "최종", *cli_paths(fx)]) == 0

    out = capsys.readouterr().out
    assert "dry-run" in out and "1/2" in out
    assert len(accesses(fx)) == 1


# ---------- 변형 사례도 같은 접근 1회 안에서 (ticket 19) ----------

def mm_case(fx, split, type_="amount_out", expected="불일치", n=0):
    """사건 기사 금액을 범위 밖으로 바꾼 합성 변형 사례(xcheck.metamorphic 사례 모양)."""
    e = fx["events"][split][0]
    i = _index(e)
    art = to_article(e.articles[0])
    return {"case_id": f"{split}-{type_}-{n}", "type": type_, "split": split, "event_id": e.event_id,
            "group": art.id, "source_article_id": art.id, "variant": str(n),
            "article": {"id": f"{art.id}~{type_}~{n}", "title": art.title, "text": f"합성 계약 {i} 금액 999억원",
                        "stock_code": art.stock_code},
            "as_of": e.articles[0].published_at[:10], "field": "계약금액", "targets": [f"합성 계약 {i}"],
            "expected": expected, "why": "합성", "rcept_nos": [rcept_no(i)]}


class EngineWithCases(Engine):
    """기사는 Engine 과 같고, 변형 사례 기사(id 에 ~)는 대상 표기에 answer 라벨을 붙인다."""

    def __init__(self, fx, split, answer="불일치", **kw):
        super().__init__(fx, split, **kw)
        self.answer, self.case_calls = answer, 0

    def __call__(self, article, as_of, **kw):
        if "~" not in article.id:
            return super().__call__(article, as_of, **kw)
        self.calls += 1
        self.case_calls += 1
        span = article.text.split(" 금액")[0]
        return [Verdict(claim=Claim(id=f"{article.id}#c1", article_id=article.id, field="계약금액", span=span),
                        label=self.answer, reason="r")]


def test_one_test_access_runs_both_the_labelled_articles_and_the_metamorphic_cases(fx):
    write_labels(fx, "test")
    cases = [mm_case(fx, "test", n=0), mm_case(fx, "test", type_="original", expected="일치", n=1)]
    engine = EngineWithCases(fx, "test")

    report = run(fx, "test", engine, purpose="중간 점검", metamorphic_cases=cases)

    [access] = accesses(fx)  # 접근 1회
    assert access["metamorphic_cases"] == 2 and len(access["metamorphic_cases_sha256"]) == 64
    assert engine.case_calls == 2 and engine.calls == 1 + 2
    mm = report["metrics"]["layers"]["metamorphic"]
    assert mm["independent"] is True and "모델 라벨 없음" in mm["source"]
    assert mm["by_type"]["amount_out"]["pass_rate"] == 1.0 and mm["by_type"]["original"]["pass_rate"] == 0.0
    assert mm["overall"]["n"] == 2 and len(mm["overall"]["ci95"]) == 2
    assert report["metrics"]["headline"]["metamorphic_pass_rate"]["value"] == 0.5


def test_metamorphic_cases_from_another_split_are_refused_before_any_access(fx):
    from xcheck.evaluate import EvalRefused

    write_labels(fx, "test")
    engine = EngineWithCases(fx, "test")
    with pytest.raises(EvalRefused, match="변형"):
        run(fx, "test", engine, purpose="중간 점검", metamorphic_cases=[mm_case(fx, "dev")])
    assert engine.calls == 0 and accesses(fx) == []


def test_cli_eval_on_the_test_split_includes_the_saved_metamorphic_cases_and_standalone_send_is_refused(
        fx, capsys, monkeypatch):
    import xcheck.evaluate.run
    import xcheck.verify
    from xcheck.cli import main

    write_labels(fx, "test")
    cases_path = fx["labels_dir"].parent / "mm_test.jsonl"
    cases_path.write_text(json.dumps(mm_case(fx, "test"), ensure_ascii=False) + "\n", encoding="utf-8")
    monkeypatch.setattr(xcheck.evaluate.run, "engine_few_shot_events", lambda: {})
    engine = EngineWithCases(fx, "test")
    monkeypatch.setattr(xcheck.verify, "verify", engine)

    assert main(["metamorphic", "--split", "test", "--send", "--purpose", "최종", "--cases", str(cases_path),
                 "--access-log", str(fx["access_log"]), "--log", str(fx["log_path"].parent / "mm.jsonl"),
                 "--out", str(fx["out_dir"])]) == 2  # 따로 돌리면 접근이 두 번 → 거부
    assert "xcheck eval --split test" in capsys.readouterr().err and engine.calls == 0

    assert main(["eval", "--split", "test", "--send", "--purpose", "중간 점검", "--metamorphic-cases",
                 str(cases_path), *cli_paths(fx)]) == 0
    out = capsys.readouterr().out
    assert engine.case_calls == 1 and len(accesses(fx)) == 1
    assert "변형 통과율" in out and "숫자 정답 macro-F1" in out and "같은 계열 참고치" in out


def cli_paths(fx):
    return ["--dart-db", str(fx["dart_db"]), "--news-db", str(fx["news_db"]), "--manifest", str(fx["manifest_path"]),
            "--labels", str(fx["labels_dir"]), "--log", str(fx["log_path"]), "--out", str(fx["out_dir"]),
            "--access-log", str(fx["access_log"]), "--thresholds", str(fx["thresholds"])]


# ---------- 통과 기준 자동 판정 (D11) ----------

def criteria(report):
    return {c["name"]: c for c in report["gate"]["criteria"]}


def test_test_run_passes_the_gate_when_every_criterion_holds_and_reports_each_value(fx):
    write_labels(fx, "dev")
    write_labels(fx, "test")
    dev = run(fx, "dev")

    report = run(fx, "test", purpose="중간 점검")

    c = criteria(report)
    assert report["gate"]["passed"] is True
    assert report["gate"]["dev_run_id"] == dev["run_id"]
    assert (c["dev_drop_pp"]["value"], c["dev_drop_pp"]["threshold"], c["dev_drop_pp"]["passed"]) == (0.0, 5.0, True)
    assert (c["macro_f1"]["value"], c["macro_f1"]["threshold"], c["macro_f1"]["passed"]) == (1.0, 0.80, True)
    assert (c["citation_precision"]["value"], c["citation_precision"]["threshold"]) == (1.0, 0.95)
    assert (c["as_of_violations"]["value"], c["as_of_violations"]["threshold"]) == (0, 0)
    # 결과 줄이 접근 기록에도 남는다
    last = json.loads(fx["access_log"].read_text(encoding="utf-8").splitlines()[-1])
    assert last["kind"] == "result" and last["gate"]["passed"] is True


def test_gate_fails_per_criterion_and_compares_with_the_latest_dev_run_of_the_same_config(fx):
    write_labels(fx, "dev")
    write_labels(fx, "test")
    [d0, d1] = sorted(gold_for(fx, "dev"))
    run(fx, "dev")  # 1.0 — 더 오래된 같은 설정 실행
    latest = run(fx, "dev", Engine(fx, "dev", wrong=[d1]))  # 일치 F1 2/3, 불일치 F1 0 → macro 1/3
    train_event = next(e.event_id for e in build_dataset(dart_db=fx["dart_db"], news_db=fx["news_db"]).events
                       if e.split == "train")
    run(fx, "dev", few_shot_events=[train_event])  # 설정(few-shot)이 다른 실행은 비교 대상 아님
    [t] = gold_for(fx, "test")

    report = run(fx, "test", Engine(fx, "test", wrong=[t]), purpose="중간 점검")  # 일치 0, 불일치 0 → macro 0

    c = criteria(report)
    assert report["gate"]["passed"] is False and report["gate"]["dev_run_id"] == latest["run_id"]
    assert c["dev_drop_pp"]["value"] == pytest.approx(100 / 3) and c["dev_drop_pp"]["passed"] is False
    assert c["macro_f1"]["value"] == 0.0 and c["macro_f1"]["passed"] is False
    assert c["citation_precision"]["passed"] is True and c["as_of_violations"]["passed"] is True


def test_without_a_comparable_dev_run_the_drop_criterion_fails(fx):
    write_labels(fx, "test")

    report = run(fx, "test", purpose="중간 점검")

    c = criteria(report)
    assert c["dev_drop_pp"]["passed"] is False and c["dev_drop_pp"]["value"] is None
    assert "dev" in c["dev_drop_pp"]["note"] and report["gate"]["passed"] is False


def test_cli_test_run_needs_a_purpose_records_the_access_and_prints_each_criterion(fx, capsys, monkeypatch):
    import xcheck.verify
    from xcheck.cli import main

    write_labels(fx, "dev")
    write_labels(fx, "test")
    import xcheck.evaluate.run
    # 작은 manifest 에는 실제 judge 가이드 예시 사건이 없다 → few-shot 출처를 비운다(누수 검사는 test_evaluate)
    monkeypatch.setattr(xcheck.evaluate.run, "engine_few_shot_events", lambda: {})
    monkeypatch.setattr(xcheck.verify, "verify", Engine(fx, "dev"))  # 판정 엔진 경계만 가짜로
    assert main(["eval", "--split", "dev", "--send", *cli_paths(fx)]) == 0
    monkeypatch.setattr(xcheck.verify, "verify", Engine(fx, "test"))

    with pytest.raises(TestAccessDenied, match="목적"):
        main(["eval", "--split", "test", "--send", *cli_paths(fx)])
    capsys.readouterr()
    assert main(["eval", "--split", "test", "--send", "--purpose", "중간 점검", *cli_paths(fx)]) == 0

    out = capsys.readouterr().out
    assert "[통과 기준 D11] 통과" in out
    for line in ("[통과] dev 대비 하락(%p) 0.000 ≤ 5.0", "[통과] macro-F1 1.000 ≥ 0.8",
                 "[통과] 인용 정밀도 1.000 ≥ 0.95", "[통과] as-of 위반 0 ≤ 0"):
        assert line in out
    assert [a["purpose"] for a in accesses(fx)] == ["중간 점검"]


# ---------- 기준 숫자 조정: 기준선 뒤 1회만, 이유와 함께 ----------

def gate_cli(fx, *args):
    from xcheck.cli import main

    return main(["gate", "--thresholds", str(fx["thresholds"]), "--log", str(fx["log_path"]),
                 "--access-log", str(fx["access_log"]), *args])


def test_thresholds_can_be_adjusted_once_after_the_baseline_with_a_reason_and_the_gate_uses_them(fx, capsys):
    from xcheck.evaluate import ThresholdsLocked

    write_labels(fx, "dev")
    [d0, d1] = sorted(gold_for(fx, "dev"))
    baseline = run(fx, "dev", Engine(fx, "dev", wrong=[d1]))  # macro-F1 1/3
    assert criteria(baseline)["macro_f1"]["passed"] is False

    assert gate_cli(fx, "--set", "min_macro_f1=0.30", "--reason", "기준선 0.33, 4분류 중 2개만 등장") == 0

    saved = json.loads(fx["thresholds"].read_text(encoding="utf-8"))
    assert saved["thresholds"]["min_macro_f1"] == 0.30 and saved["thresholds"]["min_citation_precision"] == 0.95
    [adj] = saved["adjustments"]
    assert adj["reason"] == "기준선 0.33, 4분류 중 2개만 등장" and adj["baseline_run_id"] == baseline["run_id"]
    assert (adj["before"], adj["after"]) == ({"min_macro_f1": 0.80}, {"min_macro_f1": 0.30})
    assert adj["ts"] and set(adj["commit"]) == {"sha", "dirty"}
    again = run(fx, "dev", Engine(fx, "dev", wrong=[d1]))
    assert criteria(again)["macro_f1"]["threshold"] == 0.30 and criteria(again)["macro_f1"]["passed"] is True

    with pytest.raises(ThresholdsLocked, match="1회"):
        gate_cli(fx, "--set", "min_macro_f1=0.20", "--reason", "한 번 더")
    assert json.loads(fx["thresholds"].read_text(encoding="utf-8")) == saved

    capsys.readouterr()
    assert gate_cli(fx) == 0  # 조회만
    out = capsys.readouterr().out
    assert "min_macro_f1" in out and "0.3" in out and "기준선 0.33" in out and "0/2" in out


@pytest.mark.parametrize("args, match", [
    (["--set", "min_macro_f1=0.7"], "이유"),
    (["--set", "min_macro_f1=0.7", "--reason", " "], "이유"),
    (["--set", "max_as_of_violations=1", "--reason", "r"], "as-of"),
    (["--set", "recall=0.5", "--reason", "r"], "recall"),
])
def test_adjustment_without_reason_or_of_the_as_of_hard_gate_or_unknown_keys_is_refused(fx, args, match):
    from xcheck.evaluate import ThresholdAdjustRefused

    write_labels(fx, "dev")
    run(fx, "dev")

    with pytest.raises(ThresholdAdjustRefused, match=match):
        gate_cli(fx, *args)
    assert not fx["thresholds"].exists()


def test_adjustment_is_refused_before_a_dev_baseline_and_after_any_test_access(fx):
    from xcheck.evaluate import ThresholdAdjustRefused

    with pytest.raises(ThresholdAdjustRefused, match="기준선"):
        gate_cli(fx, "--set", "min_macro_f1=0.7", "--reason", "r")

    write_labels(fx, "dev")
    write_labels(fx, "test")
    run(fx, "dev")
    run(fx, "test", purpose="중간 점검")
    with pytest.raises(ThresholdAdjustRefused, match="테스트"):
        gate_cli(fx, "--set", "min_macro_f1=0.7", "--reason", "r")
    assert not fx["thresholds"].exists()


# ---------- 통과 기준 재정의 v2 (ticket 19): 독립 지표 기준, 첫 테스트 접근 전 1회 ----------

def mm_cases(fx, split, n=4):
    return [mm_case(fx, split, n=k) for k in range(n)]


def test_gate_is_redefined_once_to_v2_with_a_reason_after_a_new_dev_baseline_and_judges_independent_metrics(
        fx, capsys):
    from xcheck.evaluate import GateRedefinitionLocked
    from xcheck.evaluate.gate import PROPOSED_V2

    write_labels(fx, "dev")
    baseline = run(fx, "dev", EngineWithCases(fx, "dev"), metamorphic_cases=mm_cases(fx, "dev"))

    assert gate_cli(fx, "--redefine", "v2", "--set", "min_metamorphic_pass_rate=0.8",
                    "--reason", "judge 는 같은 계열 → 독립 지표로") == 0

    saved = json.loads(fx["thresholds"].read_text(encoding="utf-8"))
    assert saved["version"] == 2
    assert saved["thresholds"] == {**PROPOSED_V2, "min_metamorphic_pass_rate": 0.8}
    [r] = saved["redefinitions"]
    assert r["reason"] == "judge 는 같은 계열 → 독립 지표로" and r["baseline_run_id"] == baseline["run_id"]
    assert r["before"]["version"] == 1 and r["after"]["version"] == 2 and r["ts"] and r["commit"]
    assert saved["adjustments"] == []  # 1회 조정과 별개 — 재정의는 조정 기회를 쓰지 않는다

    again = run(fx, "dev", EngineWithCases(fx, "dev"), metamorphic_cases=mm_cases(fx, "dev"))
    c = criteria(again)
    assert again["gate"]["version"] == 2 and again["gate"]["passed"] is True
    assert set(c) == {"gold_macro_f1", "gold_decided_precision", "gold_extraction_recall_decided",
                      "metamorphic_pass_rate", "metamorphic_type_floor", "citation_validity", "as_of_violations"}
    assert c["gold_macro_f1"]["value"] == 1.0 and c["metamorphic_pass_rate"]["threshold"] == 0.8

    with pytest.raises(GateRedefinitionLocked, match="1회"):
        gate_cli(fx, "--redefine", "v2", "--reason", "한 번 더")
    # 기존 1회 조정은 그대로 남아 있다(v2 기준 이름으로)
    assert gate_cli(fx, "--set", "min_gold_macro_f1=0.6", "--reason", "기준선 보고 낮춤") == 0
    assert json.loads(fx["thresholds"].read_text(encoding="utf-8"))["thresholds"]["min_gold_macro_f1"] == 0.6
    capsys.readouterr()
    assert gate_cli(fx) == 0
    out = capsys.readouterr().out
    assert "v2" in out and "judge 는 같은 계열" in out


def test_v2_test_run_fails_on_a_metamorphic_type_below_the_floor_and_compares_gold_f1_with_the_same_commit_dev(
        fx):
    write_labels(fx, "dev")
    write_labels(fx, "test")
    run(fx, "dev", EngineWithCases(fx, "dev"), metamorphic_cases=mm_cases(fx, "dev"))
    gate_cli(fx, "--redefine", "v2", "--reason", "r")
    cases = mm_cases(fx, "test", n=3) + [mm_case(fx, "test", type_="counterparty_swap", n=9)]
    engine = EngineWithCases(fx, "test", answer="불일치")

    report = run(fx, "test", engine, purpose="중간 점검", metamorphic_cases=cases)

    c = criteria(report)
    assert report["gate"]["version"] == 2 and report["gate"]["passed"] is True  # 네 사례 모두 정답(불일치)
    assert c["gold_dev_drop_pp"]["value"] == 0.0 and c["gold_dev_drop_pp"]["passed"] is True

    bad = run(fx, "test", EngineWithCases(fx, "test", answer="판단불가", wrong=list(gold_for(fx, "test"))),
              purpose="최종", metamorphic_cases=cases)
    c = criteria(bad)
    assert bad["gate"]["passed"] is False
    assert c["metamorphic_type_floor"]["value"] == 0.0 and "amount_out" in c["metamorphic_type_floor"]["note"]
    assert c["gold_macro_f1"]["value"] == 0.0 and c["gold_dev_drop_pp"]["value"] == pytest.approx(100.0)


def test_v2_without_metamorphic_cases_fails_the_metamorphic_criteria(fx):
    write_labels(fx, "dev")
    run(fx, "dev", EngineWithCases(fx, "dev"), metamorphic_cases=mm_cases(fx, "dev"))
    gate_cli(fx, "--redefine", "v2", "--reason", "r")

    report = run(fx, "dev")

    c = criteria(report)
    assert c["metamorphic_pass_rate"]["value"] is None and c["metamorphic_pass_rate"]["passed"] is False
    assert report["gate"]["passed"] is False


@pytest.mark.parametrize("args, match", [
    (["--redefine", "v2"], "이유"),
    (["--redefine", "v2", "--reason", "r", "--set", "max_as_of_violations=1"], "as-of"),
    (["--redefine", "v2", "--reason", "r", "--set", "min_macro_f1=0.5"], "min_macro_f1"),
    (["--redefine", "v3", "--reason", "r"], "v3"),
])
def test_redefinition_needs_a_reason_known_v2_keys_and_keeps_as_of_zero(fx, args, match):
    from xcheck.evaluate import ThresholdAdjustRefused

    write_labels(fx, "dev")
    run(fx, "dev", EngineWithCases(fx, "dev"), metamorphic_cases=mm_cases(fx, "dev"))
    with pytest.raises(ThresholdAdjustRefused, match=match):
        gate_cli(fx, *args)
    assert not fx["thresholds"].exists()


def test_redefinition_is_refused_without_a_layered_dev_baseline_and_after_any_test_access(fx):
    from xcheck.evaluate import ThresholdAdjustRefused

    write_labels(fx, "dev")
    with pytest.raises(ThresholdAdjustRefused, match="기준선"):
        gate_cli(fx, "--redefine", "v2", "--reason", "r")

    write_labels(fx, "test")
    run(fx, "dev", EngineWithCases(fx, "dev"), metamorphic_cases=mm_cases(fx, "dev"))
    run(fx, "test", purpose="중간 점검")
    with pytest.raises(ThresholdAdjustRefused, match="테스트"):
        gate_cli(fx, "--redefine", "v2", "--reason", "r")
    assert not fx["thresholds"].exists()


def test_gate_proposal_shows_the_v2_defaults_judged_on_the_latest_dev_run_without_writing(fx, capsys):
    write_labels(fx, "dev")
    run(fx, "dev", EngineWithCases(fx, "dev"), metamorphic_cases=mm_cases(fx, "dev"))
    capsys.readouterr()

    assert gate_cli(fx, "--proposal") == 0

    out = capsys.readouterr().out
    assert "제안" in out and "min_gold_macro_f1" in out and "[통과] 숫자 정답 macro-F1" in out
    assert not fx["thresholds"].exists()

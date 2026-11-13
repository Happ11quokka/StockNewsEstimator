"""변형(메타모픽) 테스트 세트(티켓 18) 테스트. 공개 진입점만 부른다.

- guide_range(표기)            라벨 가이드 v2 의 금액 표기 범위(정답을 만드는 규칙)
- build_cases(사건, ...)        실제 공시 + (합성) 기사 → 정답이 구성상 정해진 변형 사례
- run_metamorphic(분할, ...)    사례마다 verify → 유형별 통과율 + 부트스트랩 95% CI, 실패 저장
- `xcheck metamorphic`         기본 dry-run

기사는 합성 문장(실제 뉴스 원문이 아님)이고, verify 는 가짜로 바꿔 네트워크를 쓰지 않는다.
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest

from conftest import build_dart_db
from xcheck.dataset import build_dataset
from xcheck.evaluate import TestSplitLocked
from xcheck.metamorphic import build_cases, guide_range, run_metamorphic
from xcheck.verify import Claim, Verdict

EOK = 10**8
JO = 10**12


@pytest.mark.parametrize("written, low, high", [
    # 라벨 가이드 v2 §3 예시 그대로
    ("1조2천억", 11500 * EOK, 13000 * EOK),
    ("6.5조", 64500 * EOK, 66000 * EOK),
    ("22조", 215000 * EOK, 230000 * EOK),
    ("1357억", 1356.5 * EOK, 1358 * EOK),
    ("3,040억", 3035 * EOK, 3050 * EOK),
    ("1조810억", 10805 * EOK, 10820 * EOK),
    ("8500억", 8450 * EOK, 8600 * EOK),
    ("3500억원대", 3500 * EOK, 3600 * EOK),
    # 같은 값의 다른 표기는 같은 범위
    ("1조2000억원", 11500 * EOK, 13000 * EOK),
    ("1.2조원", 11500 * EOK, 13000 * EOK),
    ("12,000억원", 11500 * EOK, 13000 * EOK),
    ("21,500백만원", 214.5 * EOK, 216 * EOK),
    ("2천410억원", 2405 * EOK, 2420 * EOK),
    # 억 아래 만 단위까지 쓴 표기는 통째로 하나(마지막 유효 자리 = 백만)
    ("991억3200만원", 99_131_500_000, 99_133_000_000),
])
def test_guide_range_follows_the_label_guide_rounding_or_truncation_rule(written, low, high):
    assert guide_range(written) == (low, high)


def test_guide_range_lower_bound_only_and_foreign_currency():
    assert guide_range("1조원 이상") == (1 * JO, float("inf"))
    assert guide_range("20억달러") is None
    assert guide_range("계약") is None


# ---------- 사례 만들기 ----------

NOVARTIS = "20230710800001"  # 2023-07-10 체결 511,058,082,720원, Novartis Pharma AG, 2023-01-01 ~ 2028-12-31
PFIZER_0302 = "20230302800001"  # 2023-03-02 체결 240,993,039,040원, Pfizer Ireland Pharmaceuticals
BMS_0918 = "20230918800025"  # 2023-09-18 체결 321,261,410,160원 → 2023-09-25 정정 359,295,822,560원
BMS_0925 = "20230925800301"

# 합성 기사(실제 뉴스 원문이 아님). 삼바 공시의 숫자만 빌렸다.
NEWS = [
    ("http://www.mk.co.kr/article/91000001", "2023-07-10T15:00:00+09:00",
     "삼성바이오로직스, 노바티스와 5111억원 규모 위탁생산 계약",
     "삼성바이오로직스가 Novartis Pharma AG와 5111억원 규모의 의약품 위탁생산 계약을 맺었다. || "
     "회사 측은 추가 수주도 기대한다고 밝혔다."),
    ("http://www.mk.co.kr/article/91000002", "2023-03-02T16:00:00+09:00",
     "삼성바이오로직스, 화이자와 2410억 규모 계약",
     "삼성바이오로직스가 화이자와 2,410억원 규모의 의약품 위탁생산 계약을 맺었다."),
    ("http://www.mk.co.kr/article/91000003", "2023-09-18T17:00:00+09:00",
     "삼성바이오로직스, BMS 자회사와 공급 계약",
     "삼성바이오로직스가 BMS 자회사와 3213억원 규모의 위탁생산 계약을 체결했다."),
    ("http://www.mk.co.kr/article/91000004", "2023-07-04T18:00:00+09:00",
     "삼성바이오로직스, 화이자와 1조2000억원 계약",
     "삼성바이오로직스가 화이자와 1조2000억원 규모의 계약을 맺었다."),
    # 금액이 우연히 노바티스 공시 범위에 들지만 지난해 누적 실적 이야기 → 씨앗이 아님
    ("http://www.mk.co.kr/article/91000005", "2023-07-11T09:00:00+09:00",
     "삼성바이오로직스 수주 행진",
     "삼성바이오로직스는 지난해 해외 공급 계약으로 누적 5111억원을 수주했다."),
    # 금액 표기가 없는 BMS 기사 → 정정 묶음은 계약을 밝힌 금액 문장을 끼워 넣는다
    ("http://www.mk.co.kr/article/91000006", "2023-09-19T09:00:00+09:00",
     "삼성바이오로직스, 위탁생산 공급 계약 체결",
     "삼성바이오로직스가 위탁생산 계약을 체결했다고 공시했다."),
]


@pytest.fixture
def events(tmp_path):
    dart_db = build_dart_db(tmp_path / "samsung.sqlite", extra=("dart_samsung_bio_2023h2.sql",))
    con = sqlite3.connect(dart_db)
    con.execute("CREATE TABLE IF NOT EXISTS contract_chain(termination_rcept_no TEXT, corp_code TEXT,"
                " signing_rcept_no TEXT)")
    con.commit(); con.close()
    news_db = tmp_path / "news.sqlite"
    con = sqlite3.connect(news_db)
    con.executescript("""CREATE TABLE news(url TEXT, stock_code TEXT, company TEXT, title TEXT,
        published_at TEXT, published_date TEXT, sentences TEXT, context TEXT);""")
    for url, ts, title, body in NEWS:
        con.execute("INSERT INTO news VALUES(?,?,?,?,?,?,?,?)",
                    (url, "207940", "삼성바이오로직스", title, ts, ts[:10], body, None))
    con.commit(); con.close()
    evs = [e for e in build_dataset(dart_db=dart_db, news_db=news_db).events if e.articles]
    return dict(events=evs, dart_db=dart_db)


def cases_of(fx, type_, **kw):
    return [c for c in build_cases(fx["events"], dart_db=fx["dart_db"], split="dev", **kw) if c["type"] == type_]


def eok(s: str) -> float:
    """'7,150억원' 같은 단순 억 표기 → 억 단위 숫자(테스트용 손 파서)."""
    return float(re.sub(r"[,원억\s]", "", s))


def full(c) -> str:
    return c["article"]["title"] + "\n" + c["article"]["text"]


def test_amount_moved_outside_the_guide_range_expects_mismatch(events):
    novartis = [c for c in cases_of(events, "amount_out") if c["rcept_nos"] == [NOVARTIS]]
    assert len(novartis) >= 2  # 위로 한 번, 아래로 한 번
    for c in novartis:
        assert c["expected"] == "불일치" and c["field"] == "계약금액" and c["as_of"] == "2023-07-10"
        assert "5111억" not in full(c)
        for t in c["targets"]:
            assert t in c["article"]["title"] and t in c["article"]["text"]
            ratio = eok(t) / 5110.58
            assert 0.5 < ratio < 2 and abs(ratio - 1) >= 0.2  # 같은 계약으로 볼 만하지만 분명히 범위 밖
    assert {eok(c["targets"][0]) > 5111 for c in novartis} == {True, False}


def test_a_mention_with_a_man_tail_is_rewritten_whole_never_leaving_the_tail(tmp_path, events):
    """'5111억580만원' 을 '5111억' 으로 읽고 앞만 바꾸면 '…백만원580만원' 같은 깨진 표기가 생긴다."""
    con = sqlite3.connect(tmp_path / "news.sqlite")
    con.execute("UPDATE news SET sentences = ? WHERE url LIKE '%91000001'",
                ("삼성바이오로직스가 Novartis Pharma AG와 5110억5800만원 규모의 의약품 위탁생산 계약을 맺었다.",))
    con.commit(); con.close()
    evs = [e for e in build_dataset(dart_db=events["dart_db"], news_db=tmp_path / "news.sqlite").events if e.articles]
    cases = [c for c in build_cases(evs, dart_db=events["dart_db"], split="dev") if c["rcept_nos"] == [NOVARTIS]
             and c["type"] in ("original", "unit_reexpress", "amount_out")]
    texts = [c["article"]["text"] for c in cases]
    assert any("5110억5800만원" in t for t in texts)  # original
    assert all("5800만원" not in t or "5110억5800만원" in t for t in texts)
    assert any("511,058백만원" in t for t in texts)  # 같은 값을 백만원으로
    novartis = [c for c in cases_of(events, "unit_reexpress") if c["rcept_nos"] == [NOVARTIS]]
    assert novartis and all(c["expected"] == "일치" for c in novartis)
    # 5111억 = 5천111억 = 511,100백만 (같은 값, 같은 유효 자리)
    assert {t for c in novartis for t in c["targets"]} <= {"5천111억원", "511,100백만원"}
    assert all("5111억" not in full(c) for c in novartis)


def test_irrelevant_sentence_keeps_the_original_mention_and_label(events):
    [orig] = [c for c in cases_of(events, "original") if c["rcept_nos"] == [NOVARTIS]]
    ins = [c for c in cases_of(events, "irrelevant_sentence") if c["rcept_nos"] == [NOVARTIS]]
    assert orig["expected"] == "일치" and orig["targets"] == ["5111억원"]
    assert ins and all(c["expected"] == "일치" and c["targets"] == ["5111억원"] for c in ins)
    for c in ins:
        lines = c["article"]["text"].split("\n")
        assert len(lines) == len(orig["article"]["text"].split("\n")) + 1
        assert c["article"]["title"] == orig["article"]["title"]


def test_as_of_before_the_first_filing_expects_cannot_judge(events):
    cs = [c for c in cases_of(events, "as_of_before") if c["rcept_nos"] == [NOVARTIS]]
    assert sorted(c["as_of"] for c in cs) == ["2023-07-08", "2023-07-09"]
    assert all(c["expected"] == "판단불가" and c["targets"] == ["5111억원"] for c in cs)


def test_counterparty_replaced_by_another_events_real_counterparty_expects_mismatch(events):
    cs = cases_of(events, "counterparty_swap")
    novartis = [c for c in cs if c["rcept_nos"] == [NOVARTIS]]
    assert novartis and all(c["expected"] == "불일치" and c["field"] == "계약상대방" for c in novartis)
    for c in novartis:
        assert "Novartis" not in full(c)  # 기사에 그대로 있던 상대방 표기를 바꿔 씀
        [t] = c["targets"]
        assert t in c["article"]["text"] and t in {"Pfizer Ireland Pharmaceuticals",
                                                   "SWORDS LABORATORIES UNLIMITED COMPANY, DUBLIN, BOUDRY BRANCH"}
    # 기사에 공시 상대방 표기가 없으면(화이자 ↔ Pfizer…) 다른 상대방을 밝히는 문장을 끼워 넣는다
    pfizer = [c for c in cs if c["rcept_nos"] == [PFIZER_0302]]
    assert pfizer and all("Pfizer" not in c["targets"][0] for c in pfizer)
    for c in pfizer:
        assert len(c["article"]["text"].split("\n")) == 2 and c["targets"][0] in c["article"]["text"]


def test_period_sentence_with_a_changed_end_year_expects_mismatch_and_the_same_period_matches(events):
    change = [c for c in cases_of(events, "period_change") if c["rcept_nos"] == [NOVARTIS]]
    same = [c for c in cases_of(events, "period_same") if c["rcept_nos"] == [NOVARTIS]]
    assert [c["targets"] for c in same] == [["2023년 1월 1일부터 2028년 12월 31일까지"]]
    assert same[0]["expected"] == "일치" and same[0]["field"] == "계약기간"
    assert len(change) == 2 and all(c["expected"] == "불일치" for c in change)
    assert sorted(c["targets"][0] for c in change) == ["2023년 1월 1일부터 2027년 12월 31일까지",
                                                       "2023년 1월 1일부터 2030년 12월 31일까지"]
    assert all(c["targets"][0] in c["article"]["text"] for c in change + same)


def test_as_of_around_a_later_correction_decides_between_match_correction_match_and_mismatch(events):
    """BMS: 09-18 체결 3212.6억 → 09-25 정정 3592.96억. 정정 후 금액을 쓴 같은 기사가 기준일에 따라 라벨이 바뀐다."""
    def of(t, src="mk-91000003"):
        return [c for c in cases_of(events, t) if c["event_id"] == "EV" + BMS_0918 and c["source_article_id"] == src]

    after, before, orig = of("correction_after"), of("correction_before"), of("correction_orig")
    assert sorted(c["as_of"] for c in after) == ["2023-09-25", "2023-09-26"]
    assert sorted(c["as_of"] for c in before) == ["2023-09-18", "2023-09-19"]
    assert sorted(c["as_of"] for c in orig) == ["2023-09-18", "2023-09-19"]
    assert {c["expected"] for c in after} == {"정정 후 일치"}
    assert {c["expected"] for c in before} == {"불일치"}
    assert {c["expected"] for c in orig} == {"일치"}
    assert {t for c in after + before for t in c["targets"]} == {"3593억원"}
    assert {t for c in orig for t in c["targets"]} == {"3213억원"}
    assert {c["rcept_nos"] == [BMS_0918, BMS_0925] for c in after + before + orig} == {True}
    # 같은 기사 본문, 기준일만 다름
    assert {c["article"]["text"] for c in after} == {c["article"]["text"] for c in before}
    # 금액 표기가 없는 기사에는 어느 계약인지 밝힌 금액 문장을 끼워 넣는다
    inserted = of("correction_after", "mk-91000006")
    assert inserted and all("SWORDS LABORATORIES" in c["article"]["text"] and "3593억원" in c["article"]["text"]
                            and "의약품 위탁생산계약" in c["article"]["text"] for c in inserted)


def test_mentions_in_past_or_cumulative_sentences_are_not_seeds_even_when_in_range(events):
    cases = build_cases(events["events"], dart_db=events["dart_db"], split="dev")
    assert not [c for c in cases if c["source_article_id"] == "mk-91000005"]


def test_inserted_period_sentence_sits_right_after_the_seed_sentence(events):
    [same] = [c for c in cases_of(events, "period_same") if c["rcept_nos"] == [NOVARTIS]]
    lines = same["article"]["text"].split("\n")
    assert "5111억원" in lines[0] and lines[1].startswith("계약기간은 2023년 1월 1일부터")


def test_same_seed_gives_the_same_cases_and_case_ids_are_unique(events):
    a = build_cases(events["events"], dart_db=events["dart_db"], split="dev")
    b = build_cases(events["events"], dart_db=events["dart_db"], split="dev")
    assert a == b
    assert len({c["case_id"] for c in a}) == len(a)
    assert {c["split"] for c in a} == {"dev"}


def test_articles_with_another_filing_in_the_window_are_not_used_as_seeds(events):
    """2023-07-04 화이자 기사: 같은 날 체결 + 정정이 함께 보여 원래 정답을 규칙만으로 하나로 못 정한다."""
    cases = build_cases(events["events"], dart_db=events["dart_db"], split="dev")
    assert not [c for c in cases if c["source_article_id"] == "mk-91000004"]


# ---------- CLI ----------

def test_cli_is_a_dry_run_that_persists_seeded_cases_unless_send_is_given(events, tmp_path, capsys, monkeypatch):
    from xcheck.cli import main
    from xcheck.dataset import freeze_manifest

    news_db = tmp_path / "news.sqlite"
    ds = build_dataset(dart_db=events["dart_db"], news_db=news_db)
    manifest = freeze_manifest(ds, tmp_path / "manifest.json")
    split = next(e.split for e in ds.events if e.articles and e.event_id == "EV" + NOVARTIS)

    def boom(*a, **k):
        raise AssertionError("dry-run 은 verify 를 부르지 않는다")

    monkeypatch.setattr("xcheck.verify.verify", boom)
    cases_path = tmp_path / "mm" / f"{split}.jsonl"
    argv = ["metamorphic", "--split", split, "--dart-db", str(events["dart_db"]), "--news-db", str(news_db),
            "--manifest", str(manifest), "--cases", str(cases_path)]
    assert main(argv) == 0
    out = capsys.readouterr().out
    assert "[dry-run]" in out and "amount_out" in out and "어림 비용 $" in out
    first = cases_path.read_text(encoding="utf-8")
    assert first and all(json.loads(l)["split"] == split for l in first.splitlines())

    assert main(argv) == 0  # 이미 있으면 다시 만들지 않고 그대로 읽는다
    assert cases_path.read_text(encoding="utf-8") == first


# ---------- 실행 ----------

class FakeEngine:
    """verify 대역. answer(case) 가 돌려준 (라벨 | None) 로 대상 표기에 대한 판정 하나를 만든다(None = 주장 안 뽑음)."""

    def __init__(self, cases, answer):
        self.by_id = {c["article"]["id"] + "@" + c["as_of"]: c for c in cases}
        self.answer = answer
        self.calls = []

    def __call__(self, article, as_of, **kw):
        self.calls.append((article.id, str(as_of)))
        c = self.by_id[article.id + "@" + str(as_of)]
        label = self.answer(c)
        if label is None:
            return []
        span = c["targets"][0]
        claim = Claim(id=f"{article.id}#c0", article_id=article.id, field=c["field"], span=span)
        other = Claim(id=f"{article.id}#c1", article_id=article.id, field="계약 내용", span="위탁생산")
        return [Verdict(claim=claim, label=label, reason="fake"), Verdict(claim=other, label="판단불가", reason="x")]


def run(fx, engine, tmp_path, **kw):
    cases = kw.pop("cases", None) or build_cases(fx["events"], dart_db=fx["dart_db"], split=kw.get("split", "dev"))
    kw.setdefault("split", "dev")
    return run_metamorphic(cases=cases, verify=engine, llm=object(), dart_db=fx["dart_db"], few_shot_events=(),
                           log_path=tmp_path / "runs" / "metamorphic.jsonl", out_dir=tmp_path / "runs" / "mm",
                           failures_dir=tmp_path / "failures", **kw), cases


def test_an_engine_that_meets_every_expectation_passes_every_type_with_a_degenerate_ci(events, tmp_path):
    engine = FakeEngine(build_cases(events["events"], dart_db=events["dart_db"], split="dev"),
                        lambda c: c["expected"])
    report, cases = run(events, engine, tmp_path)
    by = report["metrics"]["by_type"]
    assert set(by) == {c["type"] for c in cases} and len(engine.calls) == len(cases)
    for t, m in by.items():
        assert m["passed"] == m["n"] == sum(c["type"] == t for c in cases)
        assert m["pass_rate"] == 1.0 and m["ci95"] == [1.0, 1.0] and m["missing"] == 0
    assert report["metrics"]["overall"]["pass_rate"] == 1.0
    [line] = (tmp_path / "runs" / "metamorphic.jsonl").read_text(encoding="utf-8").splitlines()
    assert "5111억" not in line and "노바티스" not in line  # 요약 로그에는 기사 원문을 넣지 않는다
    assert report["failures_path"] is None and not (tmp_path / "failures").exists()


def test_failures_and_missing_claims_are_counted_per_type_and_saved(events, tmp_path):
    def answer(c):
        if c["type"] == "amount_out":
            return "일치"  # 금액이 바뀌어도 판정을 안 바꾸는 엔진
        if c["type"] == "period_change":
            return None  # 기간 주장을 못 뽑는 엔진
        return c["expected"]

    report, cases = run(events, FakeEngine(build_cases(events["events"], dart_db=events["dart_db"], split="dev"),
                                           answer), tmp_path)
    by = report["metrics"]["by_type"]
    n_out = sum(c["type"] == "amount_out" for c in cases)
    assert by["amount_out"]["passed"] == 0 and by["amount_out"]["pred"] == {"일치": n_out}
    assert by["period_change"]["missing"] == by["period_change"]["n"] and by["period_change"]["pass_rate"] == 0.0
    assert by["original"]["pass_rate"] == 1.0
    lo, hi = report["metrics"]["overall"]["ci95"]
    assert lo <= report["metrics"]["overall"]["pass_rate"] <= hi < 1.0
    failures = [json.loads(l) for l in Path(report["failures_path"]).read_text(encoding="utf-8").splitlines()]
    assert sorted(f["case_id"] for f in failures) == sorted(
        c["case_id"] for c in cases if c["type"] in ("amount_out", "period_change"))
    f = next(f for f in failures if f["type"] == "amount_out")
    assert f["outcome"] == "wrong" and f["matched"][0]["label"] == "일치" and f["article"]["text"]
    miss = next(f for f in failures if f["type"] == "period_change")
    assert miss["outcome"] == "missing" and miss["claims"] == []  # 엔진이 뽑은 주장 전부(진단용)
    assert {c["field"] for c in f["claims"]} == {"계약금액", "계약 내용"}


def test_test_split_cases_run_only_through_the_test_access_guard(events, tmp_path):
    test_cases = build_cases(events["events"], dart_db=events["dart_db"], split="test")
    engine = FakeEngine(test_cases, lambda c: c["expected"])
    with pytest.raises(TestSplitLocked):
        run(events, engine, tmp_path, split="test", cases=test_cases)
    assert engine.calls == []

    order = []

    class Ticket:
        def start(self):
            order.append(("start", len(engine.calls)))

        def done(self, report):
            order.append(("done", report["split"]))

    seen = []

    def guard(split, info):
        seen.append((split, info))
        return Ticket()

    report, _ = run(events, engine, tmp_path, split="test", cases=test_cases, guard=guard, purpose="변형 최종")
    [(split, info)] = seen
    assert split == "test" and info["purpose"] == "변형 최종" and info["kind"] == "metamorphic"
    assert order == [("start", 0), ("done", "test")]

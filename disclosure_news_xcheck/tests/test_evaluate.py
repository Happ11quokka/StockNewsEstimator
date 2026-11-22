"""실험 실행 run_eval(분할) 테스트 (테스트 경계 2). 공개 진입점 run_eval 과 `xcheck eval` CLI 만 부른다.

판정 엔진(verify)은 정답을 아는 가짜로, judge 라벨은 합성 라벨 파일로 바꾼다. 기사는 합성 문장이고
실제 뉴스 원문이 아니며, 아무것도 네트워크로 보내지 않는다.
"""
from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from conftest import build_dart_db
from xcheck.dataset import build_dataset, freeze_manifest
from xcheck.evaluate import (EvalRefused, FewShotLeak, LabelsMissing, TestSplitLocked, engine_few_shot_events,
                             run_eval)
from xcheck.label import LabeledArticle, to_article
from xcheck.verify import Claim, Evidence, Verdict

ORIGINAL_0704 = "20230704800004"  # 화이자 체결 922,746,708,000원, 매출 대비 30.74%
CORRECTION_0704 = "20230704800001"  # 같은 날 [기재정정] 계약금액 → 495,278,073,440원
ORIGINAL_0302 = "20230302800001"  # 2023-03-02 화이자 원계약 240,993,039,040원

# 합성 기사(실제 뉴스 원문이 아님). 삼바 사례의 숫자만 빌렸다.
ART_A = ("http://www.mk.co.kr/article/90000107", "삼성바이오로직스, 화이자와 1조2천억 규모 위탁생산 계약",
         "삼성바이오로직스가 화이자와 1조2000억원 규모의 의약품 위탁생산 계약을 맺었다.\n"
         "계약 기간은 2029년 12월까지다.\n매출액 대비 30.7% 수준이다.")
ART_B = ("http://www.mk.co.kr/article/90000108", "삼성바이오로직스 추가 수주",
         "삼성바이오로직스가 화이자와 추가 계약을 맺었다.\n계약 규모는 1조5000억원이다.\n"
         "올해 누적 수주 3조원 돌파가 기대된다.")


@pytest.fixture
def frozen(tmp_path):
    """삼바 조각 DB + 합성 뉴스 2건으로 분할을 만들고 동결한다."""
    dart_db = build_dart_db(tmp_path / "samsung.sqlite")
    con = sqlite3.connect(dart_db)
    con.execute("CREATE TABLE IF NOT EXISTS contract_chain(termination_rcept_no TEXT, corp_code TEXT,"
                " signing_rcept_no TEXT)")
    con.commit(); con.close()
    news_db = tmp_path / "news.sqlite"
    con = sqlite3.connect(news_db)
    con.executescript("""CREATE TABLE news(url TEXT, stock_code TEXT, company TEXT, title TEXT,
        published_at TEXT, published_date TEXT, sentences TEXT, context TEXT);""")
    for i, (url, title, body) in enumerate((ART_A, ART_B)):
        con.execute("INSERT INTO news VALUES(?,?,?,?,?,?,?,?)",
                    (url, "207940", "삼성바이오로직스", title, f"2023-07-04T1{i}:00:00+09:00", "2023-07-04",
                     " || ".join(body.split("\n")), None))
    con.commit(); con.close()
    ds = build_dataset(dart_db=dart_db, news_db=news_db)
    [ev] = [e for e in ds.events if e.articles]
    manifest = freeze_manifest(ds, tmp_path / "manifest.json")
    return dict(split=ev.split, event=ev, dart_db=dart_db, news_db=news_db, manifest_path=manifest,
                articles={to_article(n).id: to_article(n) for n in ev.articles},
                labels_dir=tmp_path / "labels", log_path=tmp_path / "runs" / "experiments.jsonl",
                out_dir=tmp_path / "runs" / "eval")


def claim(article_id, field, span, n, value=None):
    return Claim(id=f"{article_id}#c{n}", article_id=article_id, field=field, span=span, value=value)


def verdict(c, label, evidence=()):
    return Verdict(claim=c, label=label, evidence=list(evidence), reason="r")


def ev(rcept_no, field, value, rcept_dt="2023-07-04"):
    return Evidence(rcept_no=rcept_no, field=field, value=value, rcept_dt=rcept_dt)


def write_labels(fx, gold: dict[str, list[Verdict]], run: int = 1):
    """judge 라벨 파일(티켓 05 형식): DATA_DIR/labels/<split>.run<n>.jsonl, 기사 1줄."""
    fx["labels_dir"].mkdir(parents=True, exist_ok=True)
    with (fx["labels_dir"] / f"{fx['split']}.run{run}.jsonl").open("w", encoding="utf-8") as f:
        for aid, art in fx["articles"].items():
            la = LabeledArticle(event_id=fx["event"].event_id, split=fx["split"], url="u", as_of="2023-07-04",
                                article=art, verdicts=gold.get(aid, []))
            f.write(json.dumps(la.to_json(), ensure_ascii=False) + "\n")


class FakeEngine:
    """verify 대역: 기사 ID 마다 정해 둔 판정을 돌려주고 받은 호출을 기록한다."""

    def __init__(self, preds: dict[str, list[Verdict]]):
        self.preds = preds
        self.calls: list[tuple[str, str]] = []

    def __call__(self, article, as_of, **kw):
        self.calls.append((article.id, str(as_of)))
        return [v.model_copy(deep=True) for v in self.preds.get(article.id, [])]


def run(fx, engine, **kw):
    # 테스트 manifest 는 사건 하나뿐이라 실제 프롬프트 예시 사건은 그 안에 없다 → 기본은 few-shot 없음
    kw.setdefault("few_shot_events", ())
    return run_eval(fx["split"], dart_db=fx["dart_db"], news_db=fx["news_db"], manifest_path=fx["manifest_path"],
                    labels_dir=fx["labels_dir"], log_path=fx["log_path"], out_dir=fx["out_dir"],
                    verify=engine, **kw)


A, B = "mk-90000107", "mk-90000108"


# ---------- 지표 ----------

def test_engine_that_agrees_with_judge_scores_one_and_leaves_one_log_line(frozen):
    gold = {A: [verdict(claim(A, "계약금액", "1조2000억원", 1), "정정 후 일치")]}
    write_labels(frozen, gold)
    engine = FakeEngine(gold)

    report = run(frozen, engine)

    assert sorted(engine.calls) == [(A, "2023-07-04"), (B, "2023-07-04")]
    assert report["metrics"]["macro_f1"] == 1.0
    [line] = [json.loads(l) for l in frozen["log_path"].read_text(encoding="utf-8").splitlines()]
    assert line["split"] == frozen["split"] and line["run_id"] == report["run_id"]
    assert line["metrics"]["macro_f1"] == 1.0
    assert {"commit", "config"} <= line.keys()


def test_metrics_equal_hand_computed_values_for_known_fake_predictions(frozen):
    """정답을 아는 가짜 예측. 손 계산(아래 주석)과 같아야 한다."""
    g = {A: [verdict(claim(A, "계약금액", "1조2000억원", 1), "정정 후 일치"),
             verdict(claim(A, "계약기간", "2029년 12월까지", 2), "일치"),
             verdict(claim(A, "매출액 대비 비율", "30.7%", 3), "일치"),
             verdict(claim(A, "계약상대방", "화이자", 4), "일치")],
         B: [verdict(claim(B, "계약금액", "1조5000억원", 1), "불일치"),
             verdict(claim(B, "계약금액", "3조원", 2), "판단불가"),
             verdict(claim(B, "계약상대방", "화이자", 3), "일치")]}
    p = {A: [verdict(claim(A, "계약금액", "1조2000억원 규모", 1), "정정 후 일치"),  # span 겹침 → 짝
             verdict(claim(A, "계약기간", "2029년 12월까지", 2), "불일치"),
             verdict(claim(A, "매출액 대비 비율", "30.7%", 3), "일치"),
             # 상대방 '화이자' 누락 → 예측 판단불가
             verdict(claim(A, "계약 내용", "의약품 위탁생산 계약", 4), "일치")],  # judge 에 없음 → 지표 밖
         B: [verdict(claim(B, "계약금액", "1조5000억원", 1), "일치"),
             verdict(claim(B, "계약금액", "3조원", 2), "판단불가"),
             verdict(claim(B, "계약상대방", "화이자", 3), "일치")]}
    write_labels(frozen, g)

    m = run(frozen, FakeEngine(p))["metrics"]

    # 행 = judge, 열 = 엔진
    assert m["confusion"]["일치"] == {"일치": 2, "불일치": 1, "정정 후 일치": 0, "판단불가": 1}
    assert m["confusion"]["불일치"] == {"일치": 1, "불일치": 0, "정정 후 일치": 0, "판단불가": 0}
    assert m["confusion"]["정정 후 일치"] == {"일치": 0, "불일치": 0, "정정 후 일치": 1, "판단불가": 0}
    assert m["confusion"]["판단불가"] == {"일치": 0, "불일치": 0, "정정 후 일치": 0, "판단불가": 1}
    # 일치 P=2/3 R=2/4 → F1=4/7, 불일치 0, 정정 후 일치 1, 판단불가 P=1/2 R=1 → 2/3
    f1 = {k: v["f1"] for k, v in m["per_label"].items()}
    assert f1 == pytest.approx({"일치": 4 / 7, "불일치": 0.0, "정정 후 일치": 1.0, "판단불가": 2 / 3})
    assert m["macro_f1"] == pytest.approx(47 / 84)
    assert m["accuracy"] == pytest.approx(4 / 7)
    assert m["claims"] == 7
    x = m["extraction"]
    assert (x["gold_claims"], x["engine_claims"], x["matched"], x["missed"], x["extra"]) == (7, 7, 6, 1, 1)
    assert x["extra_labels"] == {"일치": 1}


def test_claims_pair_by_field_then_same_span_overlap_or_same_numeric_value_one_to_one(frozen):
    g = {A: [verdict(claim(A, "계약금액", "1조2천억", 1, value=1.2e12), "정정 후 일치"),  # 제목 표기
             verdict(claim(A, "계약상대방", "화이자", 2), "일치")],
         B: [verdict(claim(B, "계약금액", "1조5000억원", 1, value=1.5e12), "불일치")]}
    p = {A: [verdict(claim(A, "계약금액", "1조2000억원", 1, value=1.2e12), "정정 후 일치"),  # 값이 같음 → 짝
             verdict(claim(A, "계약 내용", "화이자", 2), "일치")],  # span 이 같아도 필드가 다르면 짝 아님
         B: [verdict(claim(B, "계약금액", "1조5000억원", 1, value=1.5e12), "불일치"),
             verdict(claim(B, "계약금액", "1조5000억원", 2, value=1.5e12), "불일치")]}  # 1:1, 남는 것은 extra
    write_labels(frozen, g)

    m = run(frozen, FakeEngine(p))["metrics"]

    x = m["extraction"]
    assert x["match_rules"] == {"same_value": 1, "same_span": 1}
    assert (x["matched"], x["missed"], x["extra"]) == (2, 1, 2)
    assert m["confusion"]["일치"]["판단불가"] == 1  # 상대방 누락


# ---------- 인용 정밀도 · as-of 위반 ----------

AMOUNT, RATIO, PERIOD, CP, NAME = "계약금액(원)", "매출액 대비(%)", "계약기간", "계약상대방", "계약명"
NOVARTIS_0710 = "20230710800001"  # 기준일(07-04) 이후 접수 공시 511,058,082,720원


def test_citation_precision_checks_values_against_db_and_narrative_citations_against_judge(frozen):
    g = {A: [verdict(claim(A, "계약금액", "1조2000억원", 1), "정정 후 일치",
                     [ev(ORIGINAL_0704, "계약금액", "9227억"), ev(CORRECTION_0704, "계약금액", "4952억")]),
             verdict(claim(A, "계약상대방", "화이자", 2), "일치", [ev(ORIGINAL_0704, "계약상대", "Pfizer")]),
             verdict(claim(A, "계약 내용", "의약품 위탁생산 계약", 3), "일치")]}  # judge 근거 없음
    p = {A: [verdict(claim(A, "계약금액", "1조2000억원", 1), "정정 후 일치",
                     [ev(ORIGINAL_0704, AMOUNT, 922_746_708_000.0),  # 맞음
                      ev(CORRECTION_0704, AMOUNT, 495_278_073_440.0)]),  # 맞음(정정 후 값)
             verdict(claim(A, "매출액 대비 비율", "30.7%", 2), "일치",
                     [ev(ORIGINAL_0704, RATIO, 30.74)]),  # 맞음(judge 에 없는 주장이어도 결정론 대조)
             verdict(claim(A, "계약기간", "2029년 12월까지", 3), "일치",
                     [ev(ORIGINAL_0704, PERIOD, "2023-06-30 ~ 2029-12-31(약 78개월)")]),  # 맞음
             verdict(claim(A, "계약상대방", "화이자", 4), "일치",
                     [ev(ORIGINAL_0704, CP, "Pfizer Ireland Pharmaceuticals"),  # 맞음 + judge 도 인용
                      ev(ORIGINAL_0302, CP, "Pfizer Ireland Pharmaceuticals", "2023-03-02")]),  # judge 는 인용 안 함
             verdict(claim(A, "계약 내용", "의약품 위탁생산 계약", 5), "일치",
                     [ev(ORIGINAL_0704, NAME, "의약품 위탁생산계약")]),  # judge 근거 없음 → 확인 불가
             verdict(claim(A, "계약금액", "1조2천억", 6), "불일치",
                     [ev(ORIGINAL_0302, AMOUNT, 999.0, "2023-03-02"),  # 값 틀림
                      ev("20230704899999", AMOUNT, 1.0),  # 없는 공시
                      ev(NOVARTIS_0710, AMOUNT, 511_058_082_720.0, "2023-07-10")])]}  # 기준일 이후
    write_labels(frozen, g)

    m = run(frozen, FakeEngine(p))["metrics"]

    c = m["citations"]
    assert (c["total"], c["checked"], c["correct"], c["unconfirmed"]) == (10, 9, 5, 1)
    assert c["precision"] == pytest.approx(5 / 9)
    assert c["precision_strict"] == pytest.approx(5 / 10)
    assert c["errors"] == {"judge_disagrees": 1, "value_mismatch": 1, "not_found": 1, "after_as_of": 1}
    assert m["as_of_violations"] == 1 and m["as_of_violation_claims"] == 1


# ---------- 실행 전 검사: few-shot · manifest · 테스트 분할 ----------

def test_few_shot_example_outside_the_train_split_refuses_the_run_before_any_verify_call(frozen):
    write_labels(frozen, {})
    engine = FakeEngine({})
    outside = "EV20990101800001" if frozen["split"] == "train" else frozen["event"].event_id

    with pytest.raises(FewShotLeak, match=outside):
        run(frozen, engine, few_shot_events=[outside])

    assert engine.calls == [] and not frozen["log_path"].exists()


def test_default_few_shot_sources_engine_prompts_and_judge_guide_are_checked_against_the_manifest(frozen):
    """기본값은 엔진 프롬프트·judge 가이드에 인용된 사건 ID. 실제 가이드 예시는 이 작은 manifest 의 train 밖이다."""
    write_labels(frozen, {})
    engine = FakeEngine({})
    cited = engine_few_shot_events()
    assert set(cited) == {"engine", "judge_guide"} and cited["judge_guide"]

    with pytest.raises(FewShotLeak):
        run_eval(frozen["split"], dart_db=frozen["dart_db"], news_db=frozen["news_db"],
                 manifest_path=frozen["manifest_path"], labels_dir=frozen["labels_dir"],
                 log_path=frozen["log_path"], verify=engine)
    assert engine.calls == []


def test_edited_manifest_refuses_the_run_before_any_verify_call(frozen):
    from xcheck.dataset import ManifestError

    write_labels(frozen, {})
    m = json.loads(frozen["manifest_path"].read_text(encoding="utf-8"))
    m["splits"]["dev"]["n_articles"] += 1
    frozen["manifest_path"].write_text(json.dumps(m), encoding="utf-8")
    engine = FakeEngine({})

    with pytest.raises(ManifestError):
        run(frozen, engine)
    assert engine.calls == []


def test_test_split_is_locked_without_an_access_guard_and_the_guard_runs_before_verify(frozen):
    """잠금 자체(2회 제한·기록)는 티켓 07. 여기서는 관문 없이는 열리지 않고, 관문이 먼저 불린다는 것만."""
    frozen["labels_dir"].mkdir(parents=True)
    (frozen["labels_dir"] / "test.run1.jsonl").write_text("", encoding="utf-8")
    kw = dict(dart_db=frozen["dart_db"], news_db=frozen["news_db"], manifest_path=frozen["manifest_path"],
              labels_dir=frozen["labels_dir"], log_path=frozen["log_path"], out_dir=frozen["out_dir"],
              few_shot_events=())

    with pytest.raises(TestSplitLocked):
        run_eval("test", verify=FakeEngine({}), **kw)
    assert not frozen["log_path"].exists()

    seen = []

    def refuse(split, info):
        seen.append((split, info))
        raise EvalRefused("3번째 접근")

    with pytest.raises(EvalRefused, match="3번째"):
        run_eval("test", verify=FakeEngine({}), guard=refuse, purpose="중간", **kw)
    [(split, info)] = seen
    assert split == "test" and info["purpose"] == "중간" and {"commit", "manifest_sha256"} <= info.keys()

    report = run_eval("test", verify=FakeEngine({}), guard=lambda s, i: None, **kw)
    assert report["split"] == "test"


def test_missing_judge_label_file_refuses_the_run(frozen):
    engine = FakeEngine({})
    with pytest.raises(LabelsMissing, match=f"{frozen['split']}.run1.jsonl"):
        run(frozen, engine)
    assert engine.calls == []


def test_articles_without_judge_labels_are_counted_and_not_sent_to_verify(frozen):
    frozen["labels_dir"].mkdir(parents=True)
    la = LabeledArticle(event_id=frozen["event"].event_id, split=frozen["split"], url="u", as_of="2023-07-04",
                        article=frozen["articles"][A], verdicts=[])
    (frozen["labels_dir"] / f"{frozen['split']}.run1.jsonl").write_text(
        json.dumps(la.to_json(), ensure_ascii=False) + "\n", encoding="utf-8")
    engine = FakeEngine({})

    m = run(frozen, engine)["metrics"]

    assert engine.calls == [(A, "2023-07-04")]
    assert (m["articles"], m["articles_unlabeled"], m["verify_calls"]) == (1, 1, 1)


# ---------- 비용 · 지연 ----------

class FakeAnthropic:
    """Anthropic SDK 대역: 호출마다 입력 1000·출력 100 토큰을 쓴 것으로 답한다(네트워크 없음)."""

    def __init__(self):
        self.sent = 0
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.sent += 1
        return SimpleNamespace(
            stop_reason="end_turn", model=kw["model"], content=[SimpleNamespace(type="text", text="{}")],
            usage=SimpleNamespace(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0,
                                  cache_creation_input_tokens=0))


class CallingEngine(FakeEngine):
    """기사마다 LLM 어댑터로 추출 호출을 한 번 하는 가짜 엔진."""

    def __call__(self, article, as_of, *, llm, **kw):
        llm.json(role="extract", system="s", user=article.id, schema={}, purpose="extract_claims")
        return super().__call__(article, as_of)


def test_cost_per_article_comes_from_the_llm_log_and_reruns_from_cache_spend_nothing(frozen, tmp_path):
    from xcheck.llm import LLM

    write_labels(frozen, {})
    client = FakeAnthropic()
    llm = LLM(cache_dir=tmp_path / "cache", log_path=tmp_path / "llm.jsonl", _client=client)

    first = run(frozen, CallingEngine({}), llm=llm)["metrics"]
    again = run(frozen, CallingEngine({}), llm=llm)["metrics"]

    # sonnet 단가 입력 $2/1M, 출력 $10/1M → 1000·2 + 100·10 = 0.003 달러/기사
    assert client.sent == 2
    assert first["cost"]["llm_calls"] == 2 and first["cost"]["per_article_usd_spent"] == pytest.approx(0.003)
    assert first["cost"]["per_article_usd_nominal"] == pytest.approx(0.003)
    assert again["cost"]["per_article_usd_spent"] == 0.0 and again["cost"]["cached"] == 2
    assert again["cost"]["per_article_usd_nominal"] == pytest.approx(0.003)
    assert first["latency_s"]["mean"] >= 0 and first["latency_s"]["p95"] >= first["latency_s"]["p50"]


class NoisyNeighbourEngine(CallingEngine):
    """기사마다 자기 추출 호출 1번 + 같은 LLM 로그에 쓰는 다른 프로세스(예: 동시에 돈 judge 라벨링)의 opus 호출 3번."""

    def __init__(self, preds, neighbour):
        super().__init__(preds)
        self.neighbour = neighbour

    def __call__(self, article, as_of, *, llm, **kw):
        for i in range(3):
            self.neighbour.json(role="judge", system="j", user=f"{article.id}-{i}", schema={}, purpose="judge")
        return super().__call__(article, as_of, llm=llm, **kw)


def test_cost_counts_only_this_runs_calls_when_another_process_writes_the_same_llm_log(frozen, tmp_path):
    from xcheck.llm import LLM

    write_labels(frozen, {})
    log = tmp_path / "llm.jsonl"
    llm = LLM(cache_dir=tmp_path / "cache", log_path=log, _client=FakeAnthropic())
    judge = LLM(cache_dir=tmp_path / "judge_cache", log_path=log, _client=FakeAnthropic())

    m = run(frozen, NoisyNeighbourEngine({}, judge), llm=llm)["metrics"]

    # 이 실행의 호출은 기사 2건 × sonnet 추출 1번뿐 → 0.003 달러/기사. 이웃의 opus 6번은 빠져야 한다.
    assert len(log.read_text(encoding="utf-8").splitlines()) == 8
    assert m["cost"]["llm_calls"] == 2
    assert m["cost"]["per_article_usd_spent"] == pytest.approx(0.003)
    assert m["cost"]["per_article_usd_nominal"] == pytest.approx(0.003)
    assert (m["cost"]["input_tokens"], m["cost"]["output_tokens"]) == (2000, 200)


class SlowFirstEngine(FakeEngine):
    """첫 기사를 늦게 끝내는 가짜 엔진: 동시에 돌리면 끝나는 순서가 기사 순서와 달라진다."""

    def __call__(self, article, as_of, **kw):
        import time
        if article.id == A:
            time.sleep(0.05)
        return super().__call__(article, as_of, **kw)


def test_parallel_workers_give_the_same_metrics_and_pair_order_as_a_sequential_run(frozen, tmp_path):
    from xcheck.llm import LLM

    gold = {A: [verdict(claim(A, "계약금액", "1조2000억원", 1), "정정 후 일치")],
            B: [verdict(claim(B, "계약금액", "1조5000억원", 1), "불일치")]}
    write_labels(frozen, gold)
    pred = {A: gold[A], B: [verdict(claim(B, "계약금액", "1조5000억원", 1), "일치")]}
    llm = LLM(cache_dir=tmp_path / "cache", log_path=tmp_path / "llm.jsonl", _client=FakeAnthropic())

    seq = run(frozen, SlowFirstEngine(pred), llm=llm)
    engine = SlowFirstEngine(pred)
    par = run(frozen, engine, llm=llm, workers=2)

    assert sorted(engine.calls) == [(A, "2023-07-04"), (B, "2023-07-04")]
    drop = ("cost", "latency_s")
    assert {k: v for k, v in par["metrics"].items() if k not in drop} == \
           {k: v for k, v in seq["metrics"].items() if k not in drop}
    pairs = [json.loads(open(r["detail_path"], encoding="utf-8").read())["pairs"] for r in (seq, par)]
    assert pairs[0] == pairs[1]
    assert [p["gold"]["claim"]["article_id"] for p in pairs[1]] == [A, B]


# ---------- 실험 로그 형식 ----------

def test_log_line_records_config_metrics_and_commit_without_article_text(frozen):
    gold = {A: [verdict(claim(A, "계약금액", "1조2000억원", 1), "정정 후 일치")]}
    write_labels(frozen, gold)

    report = run(frozen, FakeEngine(gold), note="기준선")

    raw = frozen["log_path"].read_text(encoding="utf-8")
    line = json.loads(raw)
    assert list(line) == ["ts", "run_id", "split", "commit", "config", "metrics"]
    assert set(line["commit"]) == {"sha", "dirty"}
    cfg = line["config"]
    assert cfg["note"] == "기준선" and cfg["few_shot"] == {"given": []}
    assert cfg["manifest_sha256"] == json.loads(frozen["manifest_path"].read_text())["manifest_sha256"]
    assert cfg["label_file"]["run"] == 1 and len(cfg["label_file"]["sha256"]) == 64
    assert set(cfg["models"]) == {"extract", "bulk", "judge"}
    assert "1조2000억원" not in raw and "화이자" not in raw  # 기사 원문 조각은 로그에 넣지 않는다
    detail = json.loads(open(report["detail_path"], encoding="utf-8").read())
    assert detail["run_id"] == line["run_id"] and detail["pairs"][0]["gold"]["claim"]["span"] == "1조2000억원"


# ---------- dry-run · CLI ----------

def test_estimate_counts_verify_calls_and_cost_without_calling_anything(frozen):
    from xcheck.evaluate import estimate

    write_labels(frozen, {})
    est = estimate(frozen["split"], dart_db=frozen["dart_db"], news_db=frozen["news_db"],
                   manifest_path=frozen["manifest_path"], labels_dir=frozen["labels_dir"], few_shot_events=())

    assert (est["articles"], est["labeled_articles"], est["verify_calls"]) == (2, 2, 2)
    assert est["llm_calls_est"] == 4 and est["cost_usd_est"] > 0
    assert est["sends_nothing"] is True and est["few_shot_leak"] is None


def test_estimate_without_label_file_counts_every_article_in_the_split(frozen):
    from xcheck.evaluate import estimate

    est = estimate(frozen["split"], dart_db=frozen["dart_db"], news_db=frozen["news_db"],
                   manifest_path=frozen["manifest_path"], labels_dir=frozen["labels_dir"], few_shot_events=())
    assert est["labeled_articles"] is None and est["verify_calls"] == 2


def test_cli_eval_is_a_dry_run_unless_send_is_given(frozen, capsys, monkeypatch):
    from xcheck.cli import main

    monkeypatch.setenv("XCHECK_LLM_OFFLINE", "1")  # 실수로 보내려 하면 LLMCacheMiss 로 실패
    write_labels(frozen, {})
    args = ["eval", "--split", frozen["split"], "--dart-db", str(frozen["dart_db"]),
            "--news-db", str(frozen["news_db"]), "--manifest", str(frozen["manifest_path"]),
            "--labels", str(frozen["labels_dir"]), "--log", str(frozen["log_path"])]

    assert main(args) == 0
    out = capsys.readouterr().out
    assert "dry-run" in out and "verify 2" in out and "$" in out
    # 작은 manifest 라 실제 가이드 예시가 train 밖 → 보내지는 않으니 거부 대신 경고로 알린다
    assert "few-shot" in out and "거부" in out
    assert not frozen["log_path"].exists()

    assert main(args + ["--dry-run", "--send"]) == 0  # --dry-run 이 이긴다
    assert not frozen["log_path"].exists()

# 테스트 분할 CLI(접근 관문·통과 기준)는 tests/test_test_lock.py


# ---------- 독립 정답 층(ticket 19): 규칙 기반 숫자 정답 · 인용 기계 검사 · judge 참고치 ----------
# 규칙 정답(xcheck.gold)이 합성 기사에서 뽑는 숫자 주장(손으로 확인):
#   A 제목 '1조2천억' 정정 후 일치 · 본문 '1조2000억원' 정정 후 일치 · '2029년 12월까지' 일치 · '30.7%' 일치
#   B 본문 '1조5000억원' 불일치 · '3조원 돌파' 판단불가(올해 누적)

def _gold_layer_engine():
    return FakeEngine({
        A: [verdict(claim(A, "계약금액", "1조2천억", 1), "정정 후 일치",  # 맞음
                    [ev(ORIGINAL_0704, "계약금액(원)", 922_746_708_000.0)]),
            verdict(claim(A, "계약금액", "1조2000억원 규모", 2), "일치"),  # 틀림(정답 정정 후 일치)
            verdict(claim(A, "계약기간", "2029년 12월까지", 3), "불일치"),  # 틀림(정답 일치)
            # 비율 '30.7%' 은 뽑지 않음 → 판단불가로 친다
            verdict(claim(A, "계약상대방", "화이자", 4), "일치")],  # 숫자 정답 범위 밖 → 이 층에서 빠짐
        B: [verdict(claim(B, "계약금액", "1조5000억원", 1), "불일치"),  # 맞음
            verdict(claim(B, "계약금액", "3조원", 2), "판단불가")],  # 맞음(정답 판단불가)
    })


def test_engine_is_scored_against_the_rule_based_numeric_gold_by_span_overlap(frozen):
    write_labels(frozen, {})

    g = run(frozen, _gold_layer_engine())["metrics"]["layers"]["gold_numeric"]

    # 정답이 판단불가가 아닌 5주장: 정정 후 일치 2(맞음 1, 일치 1) · 일치 2(불일치 1, 누락 1) · 불일치 1(맞음)
    d = g["decided"]
    assert d["claims"] == 5 and d["labels"] == ["일치", "불일치", "정정 후 일치"]
    f1 = {k: v["f1"] for k, v in d["per_label"].items()}
    # 일치 P 0/1 R 0/2 → 0 · 정정 후 일치 P 1/1 R 1/2 → 2/3 · 불일치 P 1/2 R 1/1 → 2/3
    assert f1 == pytest.approx({"일치": 0.0, "불일치": 2 / 3, "정정 후 일치": 2 / 3})
    assert d["macro_f1"] == pytest.approx(4 / 9)
    # 판단불가 정답까지 넣은 4분류: 판단불가 P 1/2(누락 1 + 맞음 1) R 1/1 → 2/3
    a = g["all"]
    assert a["claims"] == 6 and a["macro_f1"] == pytest.approx((0 + 2 / 3 + 2 / 3 + 2 / 3) / 4)
    assert g["extraction"]["recall"] == pytest.approx(5 / 6)
    assert g["extraction"]["recall_decided"] == pytest.approx(4 / 5)
    assert g["articles"] == 2


def test_every_headline_metric_has_an_article_bootstrap_ci_and_each_layer_names_its_gold_source(frozen):
    write_labels(frozen, {A: [verdict(claim(A, "계약금액", "1조2천억", 1), "정정 후 일치")]})

    report = run(frozen, _gold_layer_engine())
    layers = report["metrics"]["layers"]

    g = layers["gold_numeric"]
    assert g["independent"] is True and "LLM" in g["source"]
    for value, ci in ((g["decided"]["macro_f1"], g["decided"]["ci95"]), (g["all"]["macro_f1"], g["all"]["ci95"]),
                      (g["extraction"]["recall"], g["extraction"]["ci95"])):
        assert len(ci) == 2 and ci[0] <= value <= ci[1]
    j = layers["judge_reference"]
    assert j["independent"] is False and j["label"] == "같은 계열 참고치(독립 아님)"
    assert j["label_guide"] == "v2" and j["current_guide"] == "v2.1"
    assert j["macro_f1"] == report["metrics"]["macro_f1"] and len(j["ci95"]) == 2
    c = layers["citations"]
    assert c["independent"] is True and len(c["ci95"]) == 2
    assert report["metrics"]["headline"]["gold_macro_f1"] == {"value": g["decided"]["macro_f1"],
                                                               "ci95": g["decided"]["ci95"]}
    raw = frozen["log_path"].read_text(encoding="utf-8")
    assert "1조2천억" not in raw and "30.7%" not in raw  # 층 지표에도 기사 원문 조각은 없다


def test_citation_validity_is_a_mechanical_db_check_that_needs_no_judge(frozen):
    """인용 유효성 = 기준일에 보이는 공시이고 그 필드 값이 공시에 실제로 있음(LLM·judge 없음).
    서술 필드도 값이 DB 와 같으면 유효(judge 가 다른 공시를 들었는지와 무관)."""
    write_labels(frozen, {})  # judge 주장 없음 → judge 확인 방식이면 상대방 인용은 '확인 불가'
    engine = FakeEngine({A: [
        verdict(claim(A, "계약상대방", "화이자", 1), "일치",
                [ev(ORIGINAL_0704, "계약상대방", "Pfizer Ireland Pharmaceuticals")]),  # 유효
        verdict(claim(A, "계약금액", "1조2천억", 2), "정정 후 일치",
                [ev(ORIGINAL_0704, "계약금액(원)", 922_746_708_000.0),  # 유효
                 ev(CORRECTION_0704, "계약금액(원)", 1.0)]),  # 값이 공시에 없음
        verdict(claim(A, "계약금액", "1조2000억원", 3), "일치",
                [ev("20231201800001", "계약금액(원)", 1.0, "2023-12-01")])]})  # DB 에 없는 접수번호

    c = run(frozen, engine)["metrics"]["layers"]["citations"]

    assert (c["total"], c["valid"]) == (4, 2) and c["validity"] == pytest.approx(0.5)
    assert c["invalid"] == {"value_mismatch": 1, "not_found": 1}

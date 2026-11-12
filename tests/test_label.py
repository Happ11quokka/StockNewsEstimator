"""judge 라벨러(xcheck.label) 테스트. 공개 진입점만 부르고, LLM 은 가짜 어댑터로 바꾼다.

공개 진입점
- label_events(events, dart_db=, llm=)       사건 → 기사별 judge 라벨(엔진과 같은 Claim/Verdict 모양)
- consistency(run_a, run_b)                  같은 입력 2회 실행 일관성
- label_split(split, ...)                    분할 전체 라벨 파일 + 요약(라벨 분포, 비용)
- `xcheck label` CLI                         기본은 dry-run(아무것도 보내지 않음)
"""
from __future__ import annotations

import json
import re
import sqlite3

import pytest

from conftest import build_dart_db
from test_verify import SAMSUNG_BIO
from xcheck.dataset import Article as NewsArticle, Disclosure, Event
from xcheck.label import consistency, guide_prompt, label_events, label_split
from xcheck.verify import Article, Verdict, verify

ORIGINAL_0302 = "20230302800001"  # 화이자 원계약(2023-03-02)
ORIGINAL_0704 = "20230704800004"  # 같은 화이자, 2023-07-04 체결 9,227억
CORRECTION_0704 = "20230704800001"  # 같은 날 [기재정정] 계약금액 +2,543억

# 합성 기사(실제 뉴스 원문이 아님). 삼바 사례의 숫자만 빌렸다.
HEADLINE = "삼성바이오로직스, 화이자와 1조2000억원 규모 위탁생산 계약"
BODY = ("삼성바이오로직스가 화이자와 1조2000억원 규모의 의약품 위탁생산 계약을 맺었다.\n"
        "계약 기간은 2029년 12월까지다.\n"
        "회사는 올해 누적 수주 3조원 돌파를 기대하고 있다.")


def _news(url: str, published_at: str, title: str = HEADLINE, body: str = BODY) -> NewsArticle:
    return NewsArticle(url=url, stock_code="207940", title=title, published_at=published_at,
                       sentences=" || ".join(body.split("\n")), context=None)


def _disc(rcept_no, rcept_dt, status, amount):
    return Disclosure(rcept_no, rcept_dt, status, "단일판매ㆍ공급계약체결", "의약품 위탁생산계약",
                      "Pfizer Ireland Pharmaceuticals", amount)


def _event(articles, extra=()):
    discs = [_disc(ORIGINAL_0302, "20230302", "체결", 240_993_039_040.0),
             _disc(CORRECTION_0704, "20230704", "정정", 495_278_073_440.0),
             _disc(ORIGINAL_0704, "20230704", "체결", 922_746_708_000.0), *extra]
    return Event("EV" + ORIGINAL_0302, "00877059", "207940", "삼성바이오로직스", "바이오·제약",
                 discs, list(articles), split="train")


class FakeJudge:
    """LLM 어댑터 대역: 받은 요청을 기록하고, 기사마다 정해 둔 주장을 돌려준다."""

    def __init__(self, claims_for=None):
        self.calls: list[dict] = []
        self.claims_for = claims_for or (lambda article_id: [])

    def json(self, **kw):
        self.calls.append(kw)
        ids = re.findall(r"article_id: (\S+)", kw["user"])
        return {"articles": [{"article_id": i, "claims": self.claims_for(i)} for i in ids]}

    @property
    def prompt(self) -> str:
        return "\n".join(c["system"] + "\n" + c["user"] for c in self.calls)


def amount_claim(label="정정 후 일치", evidence=(ORIGINAL_0704, CORRECTION_0704), span="1조2000억원", kind="사실"):
    return {"field": "계약금액", "span": span, "value": span, "label": label, "kind": kind,
            "evidence": [{"rcept_no": r, "field": "계약금액", "value": "x"} for r in evidence],
            "reason": "원공시 9,227억 + 같은 날 정정 증액 2,543억 ≈ 1.18조, 1조2000억 반올림 범위"}


@pytest.fixture
def samsung_db(tmp_path):
    return build_dart_db(tmp_path / "samsung.sqlite")


# ---------- 입력: 기사 + 기준일까지의 사건 공시 ----------

def test_judge_sees_article_and_same_day_filings_fields(samsung_db):
    judge = FakeJudge()
    label_events([_event([_news("http://www.mk.co.kr/article/1", "2023-07-04T11:25:00+09:00")])],
                 dart_db=samsung_db, llm=judge)

    [call] = judge.calls
    assert call["role"] == "judge"
    assert "1조2000억원" in call["user"] and "2023-07-04" in call["user"]
    for rno in (ORIGINAL_0302, ORIGINAL_0704, CORRECTION_0704):
        assert rno in call["user"]
    assert "922,746,708,000" in call["user"]  # 원공시 계약금액(원문 필드)
    assert "240,993,039,040" in call["user"] and "495,278,073,440" in call["user"]  # 정정 전후


def test_judge_never_sees_filings_after_the_as_of_date(samsung_db):
    judge = FakeJudge()
    label_events([_event([_news("http://www.mk.co.kr/article/2", "2023-03-03T09:00:00+09:00")])],
                 dart_db=samsung_db, llm=judge)

    assert ORIGINAL_0302 in judge.prompt
    assert ORIGINAL_0704 not in judge.prompt and CORRECTION_0704 not in judge.prompt


def test_judge_input_has_no_engine_output(samsung_db, dart_db):
    """엔진(verify) 판정을 먼저 돌려 둬도 judge 입력에는 그 결과가 한 글자도 들어가지 않는다."""
    news = _news("http://www.mk.co.kr/article/10775880", "2023-07-04T11:25:00+09:00")
    alone = FakeJudge()
    label_events([_event([news])], dart_db=samsung_db, llm=alone)

    engine = verify(SAMSUNG_BIO, "2023-07-04")  # 녹화된 추출 응답 재생
    assert engine
    after = FakeJudge()
    label_events([_event([news])], dart_db=samsung_db, llm=after)

    assert after.calls == alone.calls  # 엔진을 돌렸든 아니든 같은 요청
    for v in engine:
        assert v.reason not in after.prompt
        assert v.claim.id not in after.prompt


# ---------- 출력: 엔진과 같은 Claim/Verdict ----------

def test_output_uses_engine_claim_and_verdict_shapes(samsung_db):
    judge = FakeJudge(lambda aid: [amount_claim()])
    [labeled] = label_events([_event([_news("http://www.mk.co.kr/article/3", "2023-07-04T11:25:00+09:00")])],
                             dart_db=samsung_db, llm=judge)

    [v] = labeled.verdicts
    assert isinstance(v, Verdict) and isinstance(labeled.article, Article)
    assert v.label == "정정 후 일치"
    assert v.claim.field == "계약금액" and v.claim.value == 1_200_000_000_000 and v.claim.unit == "원"
    assert v.claim.span in labeled.article.full_text
    assert v.claim.article_id == labeled.article.id and v.claim.id.startswith(labeled.article.id)
    assert {(e.rcept_no, e.rcept_dt) for e in v.evidence} == {
        (ORIGINAL_0704, "2023-07-04"), (CORRECTION_0704, "2023-07-04")}
    assert labeled.as_of == "2023-07-04" and labeled.event_id == "EV" + ORIGINAL_0302


def test_claims_with_spans_not_in_the_article_are_dropped(samsung_db):
    judge = FakeJudge(lambda aid: [amount_claim(span="1조1800억원")])
    [labeled] = label_events([_event([_news("http://www.mk.co.kr/article/4", "2023-07-04T11:25:00+09:00")])],
                             dart_db=samsung_db, llm=judge)
    assert labeled.verdicts == [] and labeled.dropped["span_not_in_article"] == 1


def test_evidence_outside_the_shown_filings_is_dropped(samsung_db):
    judge = FakeJudge(lambda aid: [amount_claim(evidence=(ORIGINAL_0704, "20991231000000"))])
    [labeled] = label_events([_event([_news("http://www.mk.co.kr/article/5", "2023-07-04T11:25:00+09:00")])],
                             dart_db=samsung_db, llm=judge)
    assert [e.rcept_no for e in labeled.verdicts[0].evidence] == [ORIGINAL_0704]
    assert labeled.dropped["evidence_not_shown"] == 1


def test_later_correction_in_the_event_sets_the_post_correction_flag(samsung_db):
    later = _disc("20230925999999", "20230925", "정정", 1.3e12)  # 기준일 이후 정정
    judge = FakeJudge(lambda aid: [amount_claim()])
    [labeled] = label_events([_event([_news("http://www.mk.co.kr/article/6", "2023-07-04T11:25:00+09:00")],
                                     extra=[later])], dart_db=samsung_db, llm=judge)
    assert labeled.verdicts[0].corrected_after is True
    assert labeled.verdicts[0].later_corrections == ["20230925999999"]
    assert "20230925999999" not in judge.prompt


def test_articles_of_one_event_and_day_share_one_judge_call(samsung_db):
    judge = FakeJudge()
    ev = _event([_news(f"http://www.mk.co.kr/article/{i}", "2023-07-04T1%d:00:00+09:00" % i) for i in range(3)]
                + [_news("http://www.mk.co.kr/article/9", "2023-07-05T09:00:00+09:00")])
    out = label_events([ev], dart_db=samsung_db, llm=judge)
    assert len(judge.calls) == 2 and len(out) == 4
    assert sorted({o.as_of for o in out}) == ["2023-07-04", "2023-07-05"]


def test_cumulative_or_forecast_claims_are_kept_but_always_unknown(samsung_db):
    """엔진(04)과 같은 범위: 누적·합계, 전망·추정 주장도 뽑되 라벨은 판단불가."""
    judge = FakeJudge(lambda aid: [amount_claim(span="3조원", kind="누적·합계", label="일치")])
    [labeled] = label_events([_event([_news("http://www.mk.co.kr/article/8", "2023-07-04T11:25:00+09:00")])],
                             dart_db=samsung_db, llm=judge)
    [v] = labeled.verdicts
    assert v.claim.kind == "누적·합계" and v.label == "판단불가"


# ---------- 라벨 가이드: 예시는 train 분할에서만 ----------

def test_guide_examples_come_from_the_train_split_only():
    manifest = json.loads(open("splits/manifest.json", encoding="utf-8").read())
    train = set(manifest["splits"]["train"]["events"])
    others = set(manifest["splits"]["dev"]["events"]) | set(manifest["splits"]["test"]["events"])
    cited = set(re.findall(r"EV\d{14}", guide_prompt()))
    assert len(cited) >= 8
    assert cited <= train and not cited & others


# ---------- 2회 일관성 ----------

def _run(*labels_by_span):
    """(span, label) 목록 → label_events 와 같은 모양의 결과 한 건."""
    from xcheck.label import LabeledArticle
    art = Article(id="mk-1", title=HEADLINE, text=BODY)
    from xcheck.verify import Claim
    vs = [Verdict(claim=Claim(id=f"mk-1#c{i}", article_id="mk-1", field=f, span=s), label=l, reason="r")
          for i, (f, s, l) in enumerate(labels_by_span, 1)]
    return [LabeledArticle(event_id="EV1", split="dev", url="u", as_of="2023-07-04", article=art,
                           verdicts=vs, dropped={})]


def test_consistency_counts_claims_found_by_only_one_run_as_disagreement():
    a = _run(("계약금액", "1조2000억원", "정정 후 일치"), ("계약기간", "2029년 12월까지", "일치"),
             ("계약상대방", "화이자", "일치"))
    b = _run(("계약금액", "1조2000억원", "정정 후 일치"), ("계약기간", "2029년 12월까지", "판단불가"))
    c = consistency(a, b)
    assert c["claims_union"] == 3 and c["matched"] == 2 and c["same_label"] == 1
    assert c["agreement"] == pytest.approx(1 / 3)
    assert c["label_agreement_on_matched"] == pytest.approx(1 / 2)


# ---------- 분할 실행: 라벨 파일 + 요약 ----------

@pytest.fixture
def frozen(tmp_path, samsung_db):
    """삼바 조각 DB + 합성 뉴스 DB 로 분할을 만들고 동결한다."""
    from xcheck.dataset import build_dataset, freeze_manifest
    con = sqlite3.connect(samsung_db)
    con.execute("CREATE TABLE IF NOT EXISTS contract_chain(termination_rcept_no TEXT, corp_code TEXT,"
                " signing_rcept_no TEXT)")
    con.commit(); con.close()
    news_db = tmp_path / "news.sqlite"
    con = sqlite3.connect(news_db)
    con.executescript("""CREATE TABLE news(url TEXT, stock_code TEXT, company TEXT, title TEXT,
        published_at TEXT, published_date TEXT, sentences TEXT, context TEXT);""")
    con.execute("INSERT INTO news VALUES(?,?,?,?,?,?,?,?)",
                ("http://www.mk.co.kr/article/7", "207940", "삼성바이오로직스", HEADLINE,
                 "2023-07-04T11:25:00+09:00", "2023-07-04", " || ".join(BODY.split("\n")), None))
    con.commit(); con.close()
    ds = build_dataset(dart_db=samsung_db, news_db=news_db)
    [ev] = [e for e in ds.events if e.articles]
    manifest = freeze_manifest(ds, tmp_path / "manifest.json")
    return dict(split=ev.split, dart_db=samsung_db, news_db=news_db, manifest_path=manifest)


def test_label_split_writes_label_files_and_summary(tmp_path, frozen):
    judge = FakeJudge(lambda aid: [amount_claim()])
    out = tmp_path / "labels"
    summary = label_split(frozen["split"], dart_db=frozen["dart_db"], news_db=frozen["news_db"],
                          manifest_path=frozen["manifest_path"], out_dir=out,
                          llms=[judge, FakeJudge(lambda aid: [amount_claim(label="일치")])])

    rows = [json.loads(l) for l in (out / f"{frozen['split']}.run1.jsonl").read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["verdicts"][0]["label"] == "정정 후 일치"
    assert (out / f"{frozen['split']}.run2.jsonl").exists()
    assert summary["articles"] == 1 and summary["claims"] == 1
    assert summary["labels"] == {"일치": 0, "불일치": 0, "정정 후 일치": 1, "판단불가": 0}
    assert summary["consistency"]["agreement"] == 0.0
    assert "cost_usd" in summary
    assert json.loads((out / f"{frozen['split']}.summary.json").read_text())["claims"] == 1


def test_cli_label_is_a_dry_run_by_default_and_sends_nothing(tmp_path, frozen, capsys, monkeypatch):
    from xcheck.cli import main

    monkeypatch.setenv("XCHECK_LLM_OFFLINE", "1")  # 실수로 보내려 하면 LLMCacheMiss 로 실패
    rc = main(["label", "--split", frozen["split"], "--dart-db", str(frozen["dart_db"]),
               "--news-db", str(frozen["news_db"]), "--manifest", str(frozen["manifest_path"]),
               "--out", str(tmp_path / "labels")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "dry-run" in out and "judge 호출 1" in out
    assert not (tmp_path / "labels").exists()

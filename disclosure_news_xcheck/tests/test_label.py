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
from types import SimpleNamespace as NS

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


# ---------- Message Batches 경로(--batch) ----------

class FakeAnthropic:
    """Anthropic SDK 대역: messages.batches.create/retrieve/results + 동기 beta.messages.create.

    answer(params, nth) → judge 출력 dict. nth 는 같은 요청 본문을 몇 번째로 받았는지(0부터) —
    같은 입력을 두 번 물으면 서로 다른 답을 줄 수 있게 한다.
    outcome(custom_id, params) → "succeeded" | "errored" | "expired" | "refusal" (기본 succeeded).
    polls_before_end: 배치마다 retrieve 가 in_progress 를 돌려주는 횟수.
    """

    USAGE = dict(input_tokens=1000, output_tokens=500, cache_read_input_tokens=0, cache_creation_input_tokens=0)

    def __init__(self, answer, outcome=lambda cid, params: "succeeded", polls_before_end=0):
        self.answer, self.outcome, self.polls_before_end = answer, outcome, polls_before_end
        self.batches: dict[str, list[dict]] = {}
        self.polls: dict[str, int] = {}
        self.sync: list[dict] = []
        self._seen: dict[str, int] = {}
        self.messages = NS(batches=NS(create=self._create, retrieve=self._retrieve, results=self._results))
        self.beta = NS(messages=NS(create=self._sync_create))

    def _nth(self, params) -> int:
        k = json.dumps(params, sort_keys=True, ensure_ascii=False)
        self._seen[k] = self._seen.get(k, 0) + 1
        return self._seen[k] - 1

    def _message(self, params, nth, stop_reason="end_turn"):
        text = json.dumps(self.answer(params, nth), ensure_ascii=False)
        return NS(model=params["model"], stop_reason=stop_reason, stop_details=None, usage=NS(**self.USAGE),
                  content=[NS(type="thinking", thinking=""), NS(type="text", text=text)])

    def _create(self, requests):
        bid = f"msgbatch_{len(self.batches) + 1:03d}"
        reqs = [dict(r) for r in requests]
        assert all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", r["custom_id"]) for r in reqs)
        assert len({r["custom_id"] for r in reqs}) == len(reqs)
        assert all("fallbacks" not in r["params"] and "betas" not in r["params"] for r in reqs)
        for r in reqs:
            r["nth"] = self._nth(r["params"])
        self.batches[bid] = reqs
        self.polls[bid] = 0
        return NS(id=bid, processing_status="in_progress")

    def _retrieve(self, bid):
        self.polls[bid] += 1
        done = self.polls[bid] > self.polls_before_end
        return NS(id=bid, processing_status="ended" if done else "in_progress",
                  request_counts=NS(processing=0 if done else len(self.batches[bid])))

    def _results(self, bid):
        for r in reversed(self.batches[bid]):  # 결과 순서는 요청 순서와 다를 수 있다
            kind = self.outcome(r["custom_id"], r["params"])
            if kind in ("succeeded", "refusal"):
                msg = self._message(r["params"], r["nth"], "refusal" if kind == "refusal" else "end_turn")
                res = NS(type="succeeded", message=msg)
            elif kind == "errored":
                res = NS(type="errored", error=NS(type="api_error"))
            else:
                res = NS(type=kind)
            yield NS(custom_id=r["custom_id"], result=res)

    def _sync_create(self, *, betas=None, fallbacks=None, **params):
        self.sync.append(params)
        return self._message(params, self._nth(params))

    @property
    def created(self) -> int:
        return len(self.batches)


def judge_answer(labels=("정정 후 일치", "일치")):
    """같은 입력의 n 번째 답은 labels[n] 라벨(기사마다 금액 주장 하나)."""
    def answer(params, nth):
        ids = re.findall(r"article_id: (\S+)", params["messages"][0]["content"])
        claim = amount_claim(label=labels[min(nth, len(labels) - 1)])
        return {"articles": [{"article_id": i, "claims": [claim]} for i in ids]}
    return answer


def _llms(tmp_path, client, runs=2, offline=False):
    from xcheck.llm import LLM
    base = tmp_path / "llm_cache"
    return [LLM(cache_dir=base if n == 1 else base / f"judge_run{n}", log_path=tmp_path / "llm_calls.jsonl",
                offline=offline, _client=client) for n in range(1, runs + 1)]


def _split_kw(frozen, out):
    return dict(dart_db=frozen["dart_db"], news_db=frozen["news_db"], manifest_path=frozen["manifest_path"],
                out_dir=out)


NO_WAIT = {"poll_s": 0, "sleep": lambda s: None}


def _files(out, split):
    return {n: (out / f"{split}.run{n}.jsonl").read_text() for n in (1, 2)}


def test_batch_labels_are_cached_so_a_sync_rerun_replays_identical_files(tmp_path, frozen):
    client = FakeAnthropic(judge_answer())
    out = tmp_path / "labels"
    label_split(frozen["split"], llms=_llms(tmp_path, client), batch=True, batch_opts=NO_WAIT,
                **_split_kw(frozen, out))
    assert client.created == 1 and client.sync == []

    # 같은 캐시로 --batch 없이 다시: 네트워크 없이(오프라인) 재생만으로 같은 라벨 파일
    again = tmp_path / "labels_again"
    label_split(frozen["split"], llms=_llms(tmp_path, FakeAnthropic(judge_answer()), offline=True),
                **_split_kw(frozen, again))
    assert _files(again, frozen["split"]) == _files(out, frozen["split"])


def test_batch_cost_in_the_summary_is_half_the_sync_price(tmp_path, frozen):
    # 요청마다 입력 1,000 · 출력 500 토큰: opus 5.5 정가 $0.004 + $0.010 = $0.014 → Batch $0.007, 2회면 $0.014
    summary = label_split(frozen["split"], llms=_llms(tmp_path, FakeAnthropic(judge_answer())), batch=True,
                          batch_opts=NO_WAIT, **_split_kw(frozen, tmp_path / "labels"))
    assert summary["cost_usd"] == pytest.approx(0.014)
    assert [c["cost_usd"] for c in summary["cost_by_run"]] == pytest.approx([0.007, 0.007])
    assert [c["batch"] for c in summary["cost_by_run"]] == [1, 1]
    assert summary["batch"]["batch_ids"] == ["msgbatch_001"] and summary["batch"]["failed"] == 0


def test_two_batch_runs_ask_the_same_input_twice_and_keep_both_answers(tmp_path, frozen):
    client = FakeAnthropic(judge_answer(("정정 후 일치", "일치")))
    out = tmp_path / "labels"
    summary = label_split(frozen["split"], llms=_llms(tmp_path, client), batch=True, batch_opts=NO_WAIT,
                          **_split_kw(frozen, out))

    [reqs] = client.batches.values()
    assert len(reqs) == 2 and reqs[0]["params"] == reqs[1]["params"]  # 같은 본문을 두 번 묻는다
    labels = {n: json.loads(t)["verdicts"][0]["label"] for n, t in _files(out, frozen["split"]).items()}
    assert set(labels.values()) == {"정정 후 일치", "일치"}
    assert summary["consistency"]["agreement"] == 0.0


@pytest.mark.parametrize("failures", [("errored", "expired"), ("refusal", "canceled")])
def test_failed_batch_requests_are_retried_synchronously_at_full_price(tmp_path, frozen, failures):
    kinds = iter(failures)
    client = FakeAnthropic(judge_answer(("일치",)), outcome=lambda cid, params: next(kinds))
    out = tmp_path / "labels"
    summary = label_split(frozen["split"], llms=_llms(tmp_path, client), batch=True, batch_opts=NO_WAIT,
                          **_split_kw(frozen, out))

    assert client.created == 1 and len(client.sync) == 2  # 실패 2건은 동기(정가)로 다시 묻는다
    assert summary["batch"]["failed"] == 2 and summary["batch"]["succeeded"] == 0
    assert all(json.loads(t)["verdicts"][0]["label"] == "일치" for t in _files(out, frozen["split"]).values())
    assert summary["cost_usd"] == pytest.approx(0.028)  # 정가 $0.014 × 2


def test_an_interrupted_batch_run_resumes_polling_instead_of_resubmitting(tmp_path, frozen):
    client = FakeAnthropic(judge_answer(), polls_before_end=1)
    out = tmp_path / "labels"

    def interrupt(seconds):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        label_split(frozen["split"], llms=_llms(tmp_path, client), batch=True,
                    batch_opts={"poll_s": 0, "sleep": interrupt}, **_split_kw(frozen, out))
    state = json.loads((out / f"{frozen['split']}.batch.json").read_text())
    assert [b["id"] for b in state["batches"]] == ["msgbatch_001"]

    summary = label_split(frozen["split"], llms=_llms(tmp_path, client), batch=True, batch_opts=NO_WAIT,
                          **_split_kw(frozen, out))
    assert client.created == 1 and client.sync == []
    assert summary["batch"]["batch_ids"] == ["msgbatch_001"] and summary["cost_usd"] == pytest.approx(0.014)

    # 다 받은 뒤 다시 돌리면 아무것도 보내지 않는다
    label_split(frozen["split"], llms=_llms(tmp_path, client), batch=True, batch_opts=NO_WAIT,
                **_split_kw(frozen, out))
    assert client.created == 1 and client.sync == []


def test_requests_over_the_batch_limit_go_out_as_several_batches(tmp_path, frozen):
    client = FakeAnthropic(judge_answer())
    summary = label_split(frozen["split"], llms=_llms(tmp_path, client), batch=True,
                          batch_opts={**NO_WAIT, "max_requests": 1}, **_split_kw(frozen, tmp_path / "labels"))
    assert client.created == 2 and [len(r) for r in client.batches.values()] == [1, 1]
    assert summary["batch"]["batch_ids"] == ["msgbatch_001", "msgbatch_002"]
    assert summary["cost_usd"] == pytest.approx(0.014)


def test_batch_mode_refuses_to_send_when_the_llm_is_offline(tmp_path, frozen):
    from xcheck.llm import LLMCacheMiss
    client = FakeAnthropic(judge_answer())
    with pytest.raises(LLMCacheMiss):
        label_split(frozen["split"], llms=_llms(tmp_path, client, offline=True), batch=True, batch_opts=NO_WAIT,
                    **_split_kw(frozen, tmp_path / "labels"))
    assert client.created == 0


def test_submit_batch_only_submits_and_a_later_label_run_collects(tmp_path, frozen):
    """여러 분할을 한 명령으로 돌릴 때: 먼저 분할마다 제출만 하고, 그다음 차례로 회수한다(대기 1번)."""
    from xcheck.label import submit_batch

    client = FakeAnthropic(judge_answer(), polls_before_end=5)
    out = tmp_path / "labels"
    ids = submit_batch(frozen["split"], llms=_llms(tmp_path, client), **_split_kw(frozen, out))
    assert ids == ["msgbatch_001"] and client.polls["msgbatch_001"] == 0
    assert not (out / f"{frozen['split']}.run1.jsonl").exists()

    label_split(frozen["split"], llms=_llms(tmp_path, client), batch=True, batch_opts=NO_WAIT,
                **_split_kw(frozen, out))
    assert client.created == 1 and client.sync == []
    assert (out / f"{frozen['split']}.run1.jsonl").exists()


def test_dry_run_estimate_shows_the_batch_price_too(tmp_path, frozen, capsys):
    from xcheck.cli import main
    from xcheck.label import estimate

    est = estimate(frozen["split"], dart_db=frozen["dart_db"], news_db=frozen["news_db"],
                   manifest_path=frozen["manifest_path"], runs=2)
    assert est["cost_usd_est_total_batch"] == pytest.approx(est["cost_usd_est_total"] / 2, abs=0.01)
    # Batch 안 프롬프트 캐시 적중은 보장되지 않는다 → 캐시 없이 센 상한도 낸다
    assert est["cost_usd_est_total_batch_nocache"] >= est["cost_usd_est_total_batch"]

    assert main(["label", "--split", frozen["split"], "--batch", "--dart-db", str(frozen["dart_db"]),
                 "--news-db", str(frozen["news_db"]), "--manifest", str(frozen["manifest_path"]),
                 "--out", str(tmp_path / "labels")]) == 0
    out = capsys.readouterr().out
    assert "dry-run" in out and "Batch" in out
    assert not (tmp_path / "labels").exists()


def test_cli_send_batch_submits_one_batch_and_writes_labels(tmp_path, frozen, capsys, monkeypatch):
    import anthropic
    from xcheck.cli import main

    client = FakeAnthropic(judge_answer())
    monkeypatch.setattr(anthropic, "Anthropic", lambda *a, **k: client)
    monkeypatch.setenv("XCHECK_LLM_CACHE", str(tmp_path / "llm_cache"))
    monkeypatch.setenv("XCHECK_LLM_OFFLINE", "0")
    monkeypatch.setattr("xcheck.llm_batch.POLL_S", 0)
    out = tmp_path / "labels"
    rc = main(["label", "--split", frozen["split"], "--send", "--batch", "--dart-db", str(frozen["dart_db"]),
               "--news-db", str(frozen["news_db"]), "--manifest", str(frozen["manifest_path"]),
               "--out", str(out)])
    assert rc == 0 and client.created == 1 and client.sync == []
    summary = json.loads((out / f"{frozen['split']}.summary.json").read_text())
    assert summary["batch"]["batch_ids"] == ["msgbatch_001"] and summary["cost_usd"] == pytest.approx(0.014)
    assert (tmp_path / "llm_cache" / "judge_run2").is_dir()  # 2회째는 별도 캐시(같은 입력을 실제로 다시 묻는다)

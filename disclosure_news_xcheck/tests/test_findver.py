"""16: FinDVer 외부 벤치마크. 픽스처는 FinDVer 저장소와 같은 배치의 합성 데이터(tests/fixtures/findver/raw)."""
from __future__ import annotations

from pathlib import Path

import pytest

RAW = Path(__file__).parent / "fixtures" / "findver" / "raw"


# ---------- 데이터: 공식 top-10 검색 결과로 근거 문단 묶기 ----------

def test_items_carry_the_official_top10_paragraphs_in_retrieval_order():
    from xcheck.findver import build_items

    items = build_items(RAW, "testmini")
    assert [i.example_id for i in items] == ["ie-val-0", "numeric-val-0", "knowledge-val-0"]
    first = items[0]
    assert first.subset == "ie" and first.gold == "entailed"
    assert items[1].gold == "refuted"
    assert [p.id for p in first.paragraphs] == [3, 1, 0]
    assert first.relevant_context == [1]
    # 논문 RAG 입력과 같은 표기: "[paragraph id = i] 본문" 을 줄바꿈으로 잇는다
    assert first.context().splitlines()[0] == "[paragraph id = 3] The Company had 250   employees as of December 31, 2023."
    assert first.context().count("[paragraph id = ") == 3


def test_items_roundtrip_through_the_compact_jsonl(tmp_path):
    from xcheck.findver import build_items, load_items, save_items

    items = build_items(RAW, "testmini")
    path = save_items(items, tmp_path / "items_testmini.jsonl")
    assert load_items(path) == items


# ---------- 엔진 영어 공시 모드: 주장 조각별 판정 + 근거 span 검사 → 코드가 합친다 ----------

def _item(i=0):
    from xcheck.findver import build_items
    return build_items(RAW, "testmini")[i]


def check(part, label, pids, span, reason="r"):
    return {"claim_part": part, "label": label, "paragraph_ids": pids, "evidence_span": span, "reason": reason}


def test_engine_mode_entails_when_every_claim_part_is_supported_by_a_quoted_span():
    from xcheck.findver.modes import parse_engine

    out = {"checks": [check("fiscal 2023 revenue of $120.5 million", "supported", [1],
                            "Revenue for fiscal 2023 was $ 120.5 million")]}
    v = parse_engine(_item(0), out)
    assert v.engine_label == "일치" and v.label == "entailed"


def test_engine_mode_refutes_when_any_part_is_contradicted_by_a_quoted_span():
    from xcheck.findver.modes import parse_engine

    out = {"checks": [check("revenue", "supported", [1], "Revenue for fiscal 2023"),
                      check("grew by 30%", "contradicted", [1], "$ 120.5 million, compared to $ 100.0 million")]}
    v = parse_engine(_item(1), out)
    assert v.engine_label == "불일치" and v.label == "refuted"


def test_engine_mode_drops_a_judgment_whose_span_is_not_in_the_cited_paragraph():
    """엔진 서술 판정과 같은 규칙: 근거 span 이 인용 문단에 없으면 그 판정은 판단불가."""
    from xcheck.findver.modes import parse_engine

    out = {"checks": [check("grew by 30%", "contradicted", [4], "$ 120.5 million")]}  # 문단 4 에는 없다
    v = parse_engine(_item(1), out)
    assert v.engine_label == "판단불가" and v.label is None
    assert "근거 span" in v.checks[0]["note"]


def test_engine_span_check_ignores_whitespace_and_table_pipes():
    from xcheck.findver.modes import parse_engine

    out = {"checks": [check("$5.0 million of cash", "supported", [2], "Cash 5,000")]}
    assert parse_engine(_item(2), out).label == "entailed"


def test_engine_mode_is_undetermined_when_a_part_cannot_be_checked_and_none_is_contradicted():
    from xcheck.findver.modes import parse_engine

    out = {"checks": [check("revenue", "supported", [1], "Revenue for fiscal 2023"),
                      check("employees", "not_determinable", [], "")]}
    assert parse_engine(_item(0), out).engine_label == "판단불가"
    assert parse_engine(_item(0), {"checks": []}).engine_label == "판단불가"


def test_engine_skips_unverifiable_interpretation_parts_like_the_engine_skips_forecasts():
    """엔진은 전망·추정 주장을 판정하지 않는다. 같은 규칙: 해석·전망 조각은 근거가 없으면 합칠 때 빼고 사실 조각으로 정한다."""
    from xcheck.findver.modes import parse_engine

    out = {"checks": [check("revenue of $120.5 million", "supported", [1], "Revenue for fiscal 2023 was $ 120.5"),
                      {**check("which could strengthen its position", "not_determinable", [], ""),
                       "kind": "interpretation"}]}
    assert parse_engine(_item(0), out).engine_label == "일치"
    # 해석 조각이라도 문단이 분명히 반박하면(span 확인) 불일치로 센다
    out["checks"][1] = {**check("driven by price increases", "contradicted", [1], "compared to $ 100.0 million"),
                        "kind": "interpretation"}
    assert parse_engine(_item(0), out).engine_label == "불일치"
    # 사실 조각 없이 해석 조각만 있으면 판단불가
    only = {"checks": [{**check("could strengthen", "not_determinable", [], ""), "kind": "interpretation"}]}
    assert parse_engine(_item(0), only).engine_label == "판단불가"


def test_engine_request_uses_the_engine_model_and_the_official_paragraph_rendering():
    from xcheck.findver.modes import request

    r = request(_item(0), "engine")
    assert r["role"] == "extract"  # 엔진 판정과 같은 역할 → claude-sonnet-5-5
    assert _item(0).context() in r["user"] and _item(0).statement in r["user"]


def test_control_uses_the_same_model_with_the_papers_cot_prompt_and_no_engine_rules():
    from xcheck.findver.modes import parse, request

    r = request(_item(0), "control")
    assert r["role"] == "extract" and r["effort"] == request(_item(0), "engine")["effort"]
    assert r["system"].strip().startswith("As a financial expert")
    assert "evidence_span" not in r["system"]
    assert parse(_item(0), "control", {"reasoning": "...", "entailment_label": "refuted"}).label == "refuted"


def test_judge_uses_the_labelers_model_and_maps_its_labels():
    from xcheck.findver.modes import parse, request

    assert request(_item(0), "judge")["role"] == "judge"
    out = {"evidence": [{"paragraph_id": 1, "value": "$ 120.5 million"}], "reason": "r", "label": "일치"}
    p = parse(_item(0), "judge", out)
    assert p.label == "entailed" and p.cited == [1]
    assert parse(_item(0), "judge", {**out, "label": "판단불가"}).label is None


# ---------- 채점: 논문 정확도 식을 우리 라벨로 직접 계산 + 부트스트랩 95% CI ----------

def _preds(labels, mode="engine"):
    from xcheck.findver.modes import Prediction
    return [Prediction(f"x{i}", mode, lb, {"entailed": "일치", "refuted": "불일치"}.get(lb, "판단불가"))
            for i, lb in enumerate(labels)]


def _gold(golds, subsets=None):
    from xcheck.findver import Item
    subsets = subsets or ["ie"] * len(golds)
    return [Item(example_id=f"x{i}", subset=s, split="testmini", statement="s", gold=g, report="r")
            for i, (g, s) in enumerate(zip(golds, subsets))]


def test_score_counts_undetermined_as_wrong_and_reports_its_rate_separately():
    from xcheck.findver.score import score

    items = _gold(["entailed", "refuted", "entailed", "refuted"], ["ie", "ie", "numeric", "knowledge"])
    s = score(items, _preds(["entailed", "entailed", None, "refuted"]), n_boot=200)
    assert s["n"] == 4
    assert s["accuracy"] == 50.0  # 2/4, 판단불가는 오답
    assert s["undetermined_rate"] == 25.0
    assert s["accuracy_on_decided"] == pytest.approx(66.7, abs=0.05)
    # 공식 evaluation.py 처럼 판단불가('none')를 무작위로 고르면 기대 정확도 (2 + 0.5)/4
    assert s["accuracy_official_none_random"] == 62.5
    assert s["by_subset"]["ie"]["accuracy"] == 50.0 and s["by_subset"]["numeric"]["accuracy"] == 0.0
    lo, hi = s["accuracy_ci95"]
    assert 0.0 <= lo <= 50.0 <= hi <= 100.0


def test_bootstrap_ci_collapses_when_every_prediction_is_right():
    from xcheck.findver.score import score

    items = _gold(["entailed", "refuted"] * 5)
    s = score(items, _preds(["entailed", "refuted"] * 5), n_boot=200)
    assert s["accuracy"] == 100.0 and s["accuracy_ci95"] == [100.0, 100.0]


def test_paired_difference_ci_is_zero_for_identical_predictions():
    from xcheck.findver.score import paired_difference

    items = _gold(["entailed", "refuted", "entailed", "refuted"])
    a = _preds(["entailed", "entailed", None, "refuted"])
    d = paired_difference(items, a, a, n_boot=200)
    assert d["diff"] == 0.0 and d["ci95"] == [0.0, 0.0]


def test_score_fails_loudly_when_a_prediction_is_missing():
    from xcheck.findver.score import score

    with pytest.raises(ValueError, match="x1"):
        score(_gold(["entailed", "refuted"]), _preds(["entailed"]), n_boot=10)


# ---------- 실행: dry-run 견적 → Batch 로 보내기 → 예측·결과 파일 ----------

class FakeAnthropic:
    """Message Batches + 동기 호출 대역. answer(params) → 구조화 출력 dict."""

    USAGE = dict(input_tokens=3000, output_tokens=600, cache_read_input_tokens=0, cache_creation_input_tokens=0)

    def __init__(self, answer):
        from types import SimpleNamespace as NS
        self.NS, self.answer = NS, answer
        self.batches: dict[str, list[dict]] = {}
        self.sync: list[dict] = []
        self.messages = NS(batches=NS(create=self._create, retrieve=self._retrieve, results=self._results))
        self.beta = NS(messages=NS(create=self._sync))

    def _msg(self, params):
        import json
        NS = self.NS
        return NS(model=params["model"], stop_reason="end_turn", stop_details=None, usage=NS(**self.USAGE),
                  content=[NS(type="text", text=json.dumps(self.answer(params), ensure_ascii=False))])

    def _create(self, requests):
        bid = f"msgbatch_{len(self.batches) + 1}"
        self.batches[bid] = list(requests)
        return self.NS(id=bid, processing_status="in_progress")

    def _retrieve(self, bid):
        return self.NS(id=bid, processing_status="ended", request_counts=self.NS(processing=0))

    def _results(self, bid):
        for r in self.batches[bid]:
            yield self.NS(custom_id=r["custom_id"], result=self.NS(type="succeeded", message=self._msg(r["params"])))

    def _sync(self, *, betas=None, fallbacks=None, **params):
        self.sync.append(params)
        return self._msg(params)


def control_says(label):
    return lambda params: {"reasoning": "because", "entailment_label": label}


def _llm(tmp_path, client, offline=False):
    from xcheck.llm import LLM
    return LLM(cache_dir=tmp_path / "cache", log_path=tmp_path / "calls.jsonl", offline=offline, _client=client)


def _items_file(tmp_path):
    from xcheck.findver import build_items, save_items
    return save_items(build_items(RAW, "testmini"), tmp_path / "items_testmini.jsonl")


def test_dry_run_estimates_cost_without_calling_the_api(tmp_path):
    from xcheck.findver.run import run

    client = FakeAnthropic(control_says("entailed"))
    rep = run("testmini", "control", items_path=_items_file(tmp_path), out_dir=tmp_path / "out",
              llm=_llm(tmp_path, client), send=False)
    assert rep["dry_run"] and rep["requests"] == 3 and rep["already_cached"] == 0
    assert rep["cost_usd_est_batch"] > 0
    assert client.batches == {} and client.sync == []
    assert not (tmp_path / "out").exists()


def test_send_runs_through_batches_and_writes_predictions_and_scores(tmp_path):
    import json
    from xcheck.findver.run import run

    client = FakeAnthropic(control_says("entailed"))
    rep = run("testmini", "control", items_path=_items_file(tmp_path), out_dir=tmp_path / "out",
              llm=_llm(tmp_path, client), send=True, poll_s=0)
    assert len(client.batches) == 1 and client.sync == []  # 전부 Batch 로, 동기 호출 없음
    res = json.loads((tmp_path / "out" / "results_testmini_control.json").read_text())
    assert res["score"]["accuracy"] == pytest.approx(66.7, abs=0.05)  # 정답 entailed 2건 / 3건
    assert res["model"] == "claude-sonnet-5-5" and res["spend_usd"] > 0
    preds = (tmp_path / "out" / "preds_testmini_control.jsonl").read_text().splitlines()
    assert len(preds) == 3 and rep["score"]["n"] == 3

    # 다시 돌리면 캐시에서 재생: 돈이 들지 않는다
    again = run("testmini", "control", items_path=_items_file(tmp_path), out_dir=tmp_path / "out2",
                llm=_llm(tmp_path, client, offline=True), send=True, poll_s=0)
    assert again["score"]["accuracy"] == res["score"]["accuracy"] and len(client.batches) == 1


def test_the_test_split_runs_once_per_mode(tmp_path):
    from xcheck.findver import build_items, save_items
    from xcheck.findver.run import TestSplitUsed, run

    items = [i.__class__(**{**i.__dict__, "split": "test"}) for i in build_items(RAW, "testmini")]
    path = save_items(items, tmp_path / "items_test.jsonl")
    client = FakeAnthropic(control_says("refuted"))
    run("test", "control", items_path=path, out_dir=tmp_path / "out", llm=_llm(tmp_path, client), send=True, poll_s=0)
    with pytest.raises(TestSplitUsed):
        run("test", "control", items_path=path, out_dir=tmp_path / "out", llm=_llm(tmp_path, client), send=True,
            poll_s=0)
    # dry-run 은 막지 않는다
    assert run("test", "control", items_path=path, out_dir=tmp_path / "out", llm=_llm(tmp_path, client),
               send=False)["dry_run"]


def test_dev_sample_spreads_evenly_over_the_split_and_is_written_separately(tmp_path):
    from xcheck.findver.run import even_sample, run

    assert even_sample(list(range(10)), 3) == [0, 3, 6] and even_sample([1, 2], 5) == [1, 2]
    client = FakeAnthropic(control_says("entailed"))
    rep = run("testmini", "control", items_path=_items_file(tmp_path), out_dir=tmp_path / "out",
              llm=_llm(tmp_path, client), send=True, sample=2, poll_s=0)
    assert rep["score"]["n"] == 2
    assert (tmp_path / "out" / "results_testmini_control_sample2.json").exists()
    assert not (tmp_path / "out" / "results_testmini_control.json").exists()


def test_report_puts_engine_control_and_published_baselines_in_one_table(tmp_path):
    from xcheck.findver.report import report_table
    from xcheck.findver.run import run

    items, out = _items_file(tmp_path), tmp_path / "out"
    run("testmini", "control", items_path=items, out_dir=out, llm=_llm(tmp_path, FakeAnthropic(control_says("entailed"))),
        send=True, poll_s=0)
    engine_out = {"checks": [check("x", "contradicted", [1], "Revenue for fiscal 2023")]}
    run("testmini", "engine", items_path=items, out_dir=out, llm=_llm(tmp_path, FakeAnthropic(lambda p: engine_out)),
        send=True, poll_s=0)
    md = report_table(out, "testmini", items_path=items)
    assert "| 엔진" in md and "| 대조군" in md
    assert "GPT-4o" in md and "76.2" in md and "Claude-3.5-Sonnet" in md and "70.4" in md and "93.3" in md
    assert "엔진 − 대조군" in md  # 대응 부트스트랩 차이
    assert "판단불가" in md


def test_cli_dry_run_prints_the_estimate(tmp_path, capsys):
    from xcheck.cli import main

    rc = main(["findver", "--split", "testmini", "--mode", "engine", "--items", str(_items_file(tmp_path)),
               "--out", str(tmp_path / "out")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "dry-run" in out and "요청 3" in out

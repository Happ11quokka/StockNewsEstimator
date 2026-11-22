"""judge 50건 검수(xcheck.audit) 테스트. 라벨 파일은 전부 합성(실제 뉴스·실제 judge 출력 아님).

공개 진입점
- build_sample(labels, n=, seed=, events=, dart_db=)  라벨별 층화 표본 + 검수에 필요한 공시 필드
- render_page(sample)                                 자체 완결 검수 HTML(외부 네트워크 없음)
- serve(sample, review_path, port=)                   로컬 서버: 페이지 + 결정 저장(POST)
- report(sample, review)                              judge 정확도(전체·라벨별) + 오류 메모
- `xcheck audit sample|page|serve|report` CLI
"""
from __future__ import annotations

from collections import Counter

from xcheck.audit import build_sample
from xcheck.label import LabeledArticle
from xcheck.verify import Article, Claim, Evidence, Verdict

LABELS = ("일치", "불일치", "정정 후 일치", "판단불가")


def synthetic_labels(counts: dict[str, int], per_article: int = 3) -> list[LabeledArticle]:
    """라벨별 주장 수를 정해 합성 라벨 파일 내용을 만든다. 기사 하나에 주장 per_article 개."""
    verdicts = [(label, i) for label, k in counts.items() for i in range(k)]
    out, i = [], 0
    while i < len(verdicts):
        chunk = verdicts[i:i + per_article]
        aid = f"mk-{900000 + i}"
        spans = [f"{label}-{j}억원" for label, j in chunk]
        art = Article(id=aid, title=f"합성 기사 {i}", text="\n".join(f"문장 {s}." for s in spans),
                      stock_code="207940")
        vs = [Verdict(claim=Claim(id=f"{aid}#c{k + 1}", article_id=aid, field="계약금액", span=s,
                                  value=1.0, unit="원"),
                      label=label, reason=f"합성 사유 {s}",
                      evidence=[Evidence(rcept_no="20230704800004", field="계약금액(원)",
                                         value="922,746,708,000", rcept_dt="2023-07-04")])
              for k, ((label, _), s) in enumerate(zip(chunk, spans))]
        out.append(LabeledArticle(event_id="EV20230302800001", split="test", url=f"http://www.mk.co.kr/article/{i}",
                                  as_of="2023-07-04", article=art, verdicts=vs))
        i += per_article
    return out


# ---------- 층화 표본 ----------

def test_sample_is_50_claims_stratified_by_judge_label():
    labels = synthetic_labels({"일치": 120, "불일치": 40, "정정 후 일치": 6, "판단불가": 80})
    sample = build_sample(labels, n=50, seed=7)

    items = sample["items"]
    assert len(items) == 50 and len({it["id"] for it in items}) == 50
    by_label = Counter(it["judge"]["label"] for it in items)
    # 작은 층(정정 후 일치 6건)은 전부, 나머지 44건은 세 층에 고르게(나머지 몫은 큰 층부터)
    assert by_label == {"정정 후 일치": 6, "일치": 15, "판단불가": 15, "불일치": 14}
    assert sample["population"] == {"일치": 120, "불일치": 40, "정정 후 일치": 6, "판단불가": 80}


def test_sample_is_reproducible_with_the_fixed_seed():
    labels = synthetic_labels({"일치": 120, "불일치": 40, "정정 후 일치": 6, "판단불가": 80})
    ids = lambda s: [it["id"] for it in s["items"]]  # noqa: E731

    assert ids(build_sample(labels)) == ids(build_sample(list(reversed(labels))))  # 파일 순서와 무관
    assert ids(build_sample(labels, seed=1)) != ids(build_sample(labels, seed=2))
    assert build_sample(labels)["seed"] == 20240701


def test_claims_forced_to_unknown_by_code_are_left_out_of_the_population():
    """전망·추정, 누적·합계 주장은 judge 라벨과 무관하게 코드가 판단불가로 고정 → 검수할 게 없다(Q18)."""
    labels = synthetic_labels({"일치": 30, "불일치": 10, "정정 후 일치": 4, "판단불가": 20})
    forced = {"전망·추정": 0, "누적·합계": 0}
    for la in labels:
        for v in la.verdicts:
            if v.label == "판단불가" and int(v.claim.span.split("-")[1].rstrip("억원")) < 12:
                v.claim.kind = "전망·추정" if len(v.claim.span) % 2 else "누적·합계"
                forced[v.claim.kind] += 1
    assert sum(forced.values()) == 12

    sample = build_sample(labels, n=50)
    assert all(it["claim"]["kind"] == "사실" for it in sample["items"])
    assert sample["population"] == {"일치": 30, "불일치": 10, "정정 후 일치": 4, "판단불가": 8}
    assert sample["excluded"] == {"forced_unknown": 12, "by_kind": forced}


def test_small_label_sets_are_taken_whole():
    labels = synthetic_labels({"일치": 10, "불일치": 3, "정정 후 일치": 0, "판단불가": 5})
    assert build_sample(labels, n=50)["n"] == 18


# ---------- 검수 화면에 필요한 공시 필드 ----------

def test_items_carry_the_filings_the_judge_saw(tmp_path):
    from conftest import build_dart_db
    from test_label import CORRECTION_0704, ORIGINAL_0302, ORIGINAL_0704, _event

    dart_db = build_dart_db(tmp_path / "samsung.sqlite")
    labels = synthetic_labels({"정정 후 일치": 1})
    before = synthetic_labels({"일치": 1})[0]
    before.as_of = "2023-03-03"  # 7월 공시는 아직 없다
    before.article.id = before.verdicts[0].claim.article_id = "mk-1"
    before.verdicts[0].claim.id = "mk-1#c1"

    sample = build_sample(labels + [before], events=[_event([])], dart_db=dart_db)
    by_id = {it["id"]: it for it in sample["items"]}

    july = by_id[labels[0].verdicts[0].claim.id]["filings"]
    assert [f["rcept_no"] for f in july] == [ORIGINAL_0302, CORRECTION_0704, ORIGINAL_0704]
    orig = next(f for f in july if f["rcept_no"] == ORIGINAL_0704)
    assert orig["rcept_dt"] == "2023-07-04"
    amount = next(f for f in orig["fields"] if f["label"].startswith("계약금액"))
    assert amount["value"] == "922,746,708,000" and amount["relevant"] is True  # 주장 필드(계약금액)와 맞는 칸
    corr = next(f for f in july if f["rcept_no"] == CORRECTION_0704)
    assert any(c["before"] == "240,993,039,040" and c["after"] == "495,278,073,440" for c in corr["corrections"])

    march = by_id["mk-1#c1"]["filings"]
    assert [f["rcept_no"] for f in march] == [ORIGINAL_0302]


# ---------- 정확도 보고 ----------

def _tiny_sample():
    """judge 라벨 일치·일치·불일치·판단불가 4건, 모집단은 일치 200 / 불일치 50 / 판단불가 50."""
    items = [{"id": f"a#c{i}", "judge": {"label": lb}, "claim": {"field": "계약금액", "span": f"s{i}"}}
             for i, lb in enumerate(["일치", "일치", "불일치", "판단불가"], 1)]
    return {"seed": 1, "n": 4, "population": {"일치": 200, "불일치": 50, "정정 후 일치": 0, "판단불가": 50},
            "items": items}


def test_report_computes_accuracy_overall_and_per_label():
    from xcheck.audit import report

    review = {"decisions": {
        "a#c1": {"agree": True},
        "a#c2": {"agree": False, "label": "불일치", "tag": "반올림 범위", "note": "1.5조 vs 1.18조"},
        "a#c3": {"agree": True},
        "a#c4": {"agree": True},
    }}
    r = report(_tiny_sample(), review)

    assert r["reviewed"] == 4 and r["complete"] is True
    assert r["accuracy"] == 0.75  # 3/4
    assert r["by_label"]["일치"] == {"n": 2, "correct": 1, "accuracy": 0.5}
    assert r["by_label"]["불일치"] == {"n": 1, "correct": 1, "accuracy": 1.0}
    assert r["by_label"]["정정 후 일치"]["n"] == 0 and r["by_label"]["정정 후 일치"]["accuracy"] is None
    # 모집단 비중으로 되돌린 추정: 2/3*0.5 + 1/6*1 + 1/6*1
    assert abs(r["accuracy_weighted"] - 2 / 3) < 1e-9
    assert r["confusion"]["일치"] == {"일치": 1, "불일치": 1}
    [err] = r["errors"]
    assert err == {"id": "a#c2", "judge": "일치", "reviewer": "불일치", "tag": "반올림 범위",
                   "note": "1.5조 vs 1.18조", "field": "계약금액", "span": "s2"}
    assert r["error_tags"] == {"반올림 범위": 1}
    assert r["passed"] is False and "05" in r["next_step"]  # 85% 미만 → 가이드 수정 후 05 재실행 제시


def test_report_on_a_partial_review_counts_only_reviewed_items():
    from xcheck.audit import report

    r = report(_tiny_sample(), {"decisions": {"a#c1": {"agree": True},
                                              "a#c3": {"agree": False, "label": "불일치"}}})
    assert r["reviewed"] == 2 and r["complete"] is False and r["missing"] == ["a#c2", "a#c4"]
    assert r["accuracy"] == 1.0  # 수정 라벨이 judge 라벨과 같으면 동의로 센다
    assert r["passed"] is None  # 다 보기 전에는 통과 여부를 정하지 않는다


# ---------- 검수 페이지 ----------

def _page_sample(tmp_path):
    from conftest import build_dart_db
    from test_label import _event

    labels = synthetic_labels({"정정 후 일치": 2, "일치": 2})
    labels[0].article.title = "삼바 </script><script>alert(1)</script> 합성"
    return build_sample(labels, events=[_event([])], dart_db=build_dart_db(tmp_path / "s.sqlite"))


def test_page_is_self_contained_and_shows_what_the_reviewer_needs(tmp_path):
    import re

    from xcheck.audit import render_page

    sample = _page_sample(tmp_path)
    html = render_page(sample)

    # 외부에서 아무것도 불러오지 않는다(스크립트·스타일·글꼴·이미지)
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", html)
    assert "@import" not in html and not re.search(r"url\(\s*['\"]?(https?:)?//", html)
    assert "<link" not in html
    # 항목마다: 기사 제목, 주장 span, 공시 필드 값 + 접수번호, judge 라벨과 사유
    it = sample["items"][0]
    for needle in (it["claim"]["span"], it["judge"]["reason"], "922,746,708,000", "20230704800004", "정정 후 일치"):
        assert needle in html
    # 데이터 속 </script> 가 페이지를 깨지 않는다
    assert html.count("</script>") == html.count("<script")
    assert "동의" in html and "수정" in html


def test_local_server_saves_each_decision_to_the_review_file(tmp_path):
    import json
    import threading

    import httpx

    from xcheck.audit import make_server, sample_id

    sample = _page_sample(tmp_path)
    review_path = tmp_path / "audit" / "review.json"
    server = make_server(sample, review_path, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        first = sample["items"][0]["id"]
        assert sample["items"][0]["claim"]["span"] in httpx.get(base + "/").text

        body = {"sample_id": sample_id(sample), "decisions": {first: {"agree": True}}}
        assert httpx.post(base + "/save", json=body).status_code == 200
        assert json.loads(review_path.read_text(encoding="utf-8"))["decisions"] == {first: {"agree": True}}
        # 새로 고쳐도 이어서 한다: 페이지에 저장된 결정이 들어 있다
        assert '"decisions": {"%s": {"agree": true}}' % first in httpx.get(base + "/").text

        # 다른 표본의 결과로 덮어쓰지 않는다
        assert httpx.post(base + "/save", json={"sample_id": "other", "decisions": {}}).status_code == 409
        assert httpx.post(base + "/save", content=b"not json").status_code == 400
        assert json.loads(review_path.read_text(encoding="utf-8"))["decisions"] == {first: {"agree": True}}
    finally:
        server.shutdown()
        server.server_close()


# ---------- CLI ----------

def test_cli_samples_test_labels_then_reports_accuracy(tmp_path, monkeypatch, capsys):
    import json

    from conftest import build_dart_db
    from xcheck import config
    from xcheck.audit import sample_id
    from xcheck.cli import main

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    labels_dir = tmp_path / "data" / "labels"
    labels_dir.mkdir(parents=True)
    with (labels_dir / "test.run1.jsonl").open("w", encoding="utf-8") as f:
        for la in synthetic_labels({"일치": 30, "불일치": 20, "정정 후 일치": 4, "판단불가": 20}):
            f.write(json.dumps(la.to_json(), ensure_ascii=False) + "\n")
    dart_db = build_dart_db(tmp_path / "s.sqlite")

    assert main(["audit", "sample", "--dart-db", str(dart_db)]) == 0
    out = tmp_path / "data" / "audit"
    sample = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    assert sample["n"] == 50 and sample["source"].endswith("test.run1.jsonl")
    assert sample["items"][0]["filings"][0]["rcept_no"] == "20230704800004"  # 사건 정보 없으면 근거 공시만
    assert (out / "audit.html").read_text(encoding="utf-8").startswith("<!doctype html>")
    # 검수를 시작한 뒤 표본을 실수로 다시 뽑지 않는다
    assert main(["audit", "sample", "--dart-db", str(dart_db)]) != 0

    # 48건 동의 + 2건 수정 → 96%
    decisions = {it["id"]: {"agree": True} for it in sample["items"]}
    wrong = [it for it in sample["items"] if it["judge"]["label"] == "일치"][:2]
    for it in wrong:
        decisions[it["id"]] = {"agree": False, "label": "불일치", "tag": "반올림·단위", "note": ""}
    (out / "review.json").write_text(json.dumps({"sample_id": sample_id(sample), "decisions": decisions},
                                                ensure_ascii=False), encoding="utf-8")
    capsys.readouterr()
    assert main(["audit", "report"]) == 0
    printed = capsys.readouterr().out
    assert "96.0%" in printed and "반올림·단위 2" in printed
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert rep["accuracy"] == 0.96 and rep["passed"] is True
    assert rep["by_label"]["일치"]["correct"] == rep["by_label"]["일치"]["n"] - 2

    assert main(["audit", "page"]) == 0  # 저장된 결정을 심은 페이지를 다시 쓴다
    assert wrong[0]["id"] in (out / "audit.html").read_text(encoding="utf-8")

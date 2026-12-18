"""기업별 실시간 분석 06: 예전 자동 갱신이 Opus judge 로 만든 기사 판정(labels/live.run1.jsonl)을
분석 결과 카드에 "이전 판정(Opus)" 출처로 합친다. analyze_company 경계만 부른다(대역은 test_analyze_verdicts 와 같다).
- 같은 기사(URL)에 엔진 판정과 Opus 판정이 있으면 둘 다 judgments 에 나란히, 어느 쪽도 바뀌지 않는다.
- 오늘 NAVER 검색에 안 나온 Opus 판정 기사도 그 카드에 그대로 나온다(LLM·예산을 쓰지 않는다).
- 라벨 파일은 읽기만 한다."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from test_analyze import AS_OF, paths  # noqa: F401 (픽스처)
from test_analyze_verdicts import JUDGED, LNG, VLGC, _no_delay, ask, card, engine_judgment, world  # noqa: F401
from xcheck.verify.schema import Claim, Evidence, Verdict
from xcheck.web import analyze as az

OPUS_ONLY = "http://news/opus-only"


def opus_verdict(article_id: str, span: str, label: str, rcept_no: str, rcept_dt: str) -> dict:
    """자동 갱신 judge 가 쓴 모양 그대로(LabeledArticle.to_json 의 verdicts 항목)."""
    claim = Claim(id=f"{article_id}-c1", article_id=article_id, field="계약금액", value=6.722e11, unit="원", span=span)
    return Verdict(claim=claim, label=label, reason="공시 계약금액과 같다",
                   evidence=[Evidence(rcept_no=rcept_no, field="계약금액", value=6.722e11, rcept_dt=rcept_dt)],
                   ).model_dump(mode="json")


def record(url: str, event: str, as_of: str, stock: str, verdicts: list, title: str = "옛 기사") -> dict:
    return {"event_id": f"EV{event}", "split": "live", "url": url, "as_of": as_of,
            "article": {"id": f"a-{url[-6:]}", "title": title, "text": f"{title} 본문", "stock_code": stock},
            "verdicts": verdicts, "dropped": {}}


@pytest.fixture
def labels(world):
    """볼륨의 예전 Opus 라벨: 오늘 검색에도 나오는 LNG 기사 하나, 검색에 안 나오는 VLGC 기사 하나,
    그리고 보여선 안 되는 것(다른 회사, 기준일 뒤, 분석 기간 밖 공시)."""
    p = world["paths"]
    rows = [
        record("http://news/lng-0", LNG, "2026-10-02", "010140",
               [opus_verdict("a-lng-0", "6722억원", "일치", LNG, "2026-10-02")]),
        record(OPUS_ONLY, VLGC, "2026-09-30", "010140",
               [opus_verdict("a-only", "3000억원", "불일치", VLGC, "2026-09-30")], title="삼성중공업 VLGC 3000억 수주"),
        record("http://news/sec", "20261020800001", "2026-10-20", "005930", []),     # 다른 회사
        record("http://news/after", LNG, "2026-11-20", "010140", []),                 # 기준일(11-13) 뒤 기사
        record("http://news/old", "20250105000001", "2025-01-05", "010140", []),     # 분석 기간 밖 공시
    ]
    p.labels.parent.mkdir(parents=True, exist_ok=True)
    p.labels.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    with sqlite3.connect(p.news_db) as con:  # 예전 자동 갱신이 남긴 기사 메타(발행 시각·원문 링크·요약)
        con.execute("create table live_articles(event_id TEXT, url TEXT, stock_code TEXT, link TEXT, originallink TEXT,"
                    " title TEXT, description TEXT, published_at TEXT, query TEXT, PRIMARY KEY (event_id, url))")
        con.execute("insert into live_articles values (?,?,?,?,?,?,?,?,?)",
                    (f"EV{VLGC}", OPUS_ONLY, "010140", "http://n.news/opus-only", OPUS_ONLY, "삼성중공업 VLGC 3000억 수주",
                     "요약문", "2026-09-30T17:00:00+09:00", "q"))
    return p.labels


def opus_judgment(article):
    return next(j for j in article["judgments"] if j["source"] == "opus")


def test_an_article_with_both_judgments_shows_engine_and_opus_side_by_side_unchanged(world, labels):
    res = ask(world)

    a = next(x for x in card(res, LNG)["articles"] if x["url"] == "http://news/lng-0")
    assert [j["source"] for j in a["judgments"]] == ["engine", "opus"]
    eng, opus = a["judgments"]
    assert eng["source_label"] == "엔진" and eng["status"] == "judged"
    assert [v["label"] for v in eng["verdicts"]] == ["일치"]
    assert opus["source_label"] == "이전 판정(Opus)" and opus["status"] == "prior" and opus["cost_usd"] == 0
    stored = json.loads(labels.read_text(encoding="utf-8").splitlines()[0])["verdicts"]
    assert [{**v, "evidence": [{k: e[k] for k in e if k != "url"} for e in v["evidence"]]}
            for v in opus["verdicts"]] == stored  # 라벨 그대로(근거에 DART 링크만 더함)
    assert opus["verdicts"][0]["evidence"][0]["url"].endswith(f"rcpNo={LNG}")
    assert opus["as_of"] == "2026-10-02" and opus["event_id"] == f"EV{LNG}"


def test_opus_only_articles_appear_on_their_card_without_spending_llm_or_budget(world, labels):
    asked = []

    analysis = ask(world, allow=lambda item: asked.append(item.url) or True)
    res = analysis.to_json()

    arts = card(analysis, VLGC)["articles"]
    assert [a["url"] for a in arts] == ["http://news/vlgc", OPUS_ONLY]
    only = arts[1]
    assert [j["source"] for j in only["judgments"]] == ["opus"]
    assert [v["label"] for v in opus_judgment(only)["verdicts"]] == ["불일치"]
    assert only["title"] == "삼성중공업 VLGC 3000억 수주" and only["description"] == "요약문"
    assert only["published_at"] == "2026-09-30T17:00:00+09:00" and only["link"] == OPUS_ONLY
    assert only["as_of"] == "2026-09-30"
    assert OPUS_ONLY not in asked and len(world["llm"].calls) == JUDGED  # 판정·예산 대상이 아니다
    assert res["articles"]["found"] == JUDGED and res["cost_usd"] == pytest.approx(JUDGED * 0.004)
    assert res["prior_labels"] == {"articles": 2, "only": 1}


def test_labels_for_other_companies_later_articles_or_filings_outside_the_window_are_not_shown(world, labels):
    res = ask(world).to_json()

    urls = {a["url"] for c in res["filings"] for a in c["articles"]}
    assert not urls & {"http://news/sec", "http://news/after", "http://news/old"}


def test_the_labels_file_is_only_read(world, labels):
    before = labels.read_bytes()
    mtime = labels.stat().st_mtime_ns

    ask(world)
    ask(world)

    assert labels.read_bytes() == before and labels.stat().st_mtime_ns == mtime


def test_prior_labels_show_even_without_naver_or_llm_keys(world, labels):
    res = ask(world, naver=None, llm=None)

    lng = [a["url"] for a in card(res, LNG)["articles"]]
    assert lng == ["http://news/lng-0"]
    assert [j["source"] for j in card(res, LNG)["articles"][0]["judgments"]] == ["opus"]
    assert [a["url"] for a in card(res, VLGC)["articles"]] == [OPUS_ONLY]


def test_without_a_labels_file_nothing_changes(world):
    res = ask(world).to_json()

    assert res["prior_labels"] == {"articles": 0, "only": 0}
    assert all([j["source"] for j in a["judgments"]] == ["engine"] for c in res["filings"] for a in c["articles"])


def test_engine_judgments_stay_engine_only_in_the_cache(world, labels):
    ask(world)
    again = ask(world, llm=None)  # 캐시에서 꺼낸 엔진 판정에도 Opus 판정이 나란히 붙는다

    a = next(x for x in card(again, LNG)["articles"] if x["url"] == "http://news/lng-0")
    assert [(j["source"], j["status"]) for j in a["judgments"]] == [("engine", "cached"), ("opus", "prior")]
    assert engine_judgment(a)["verdicts"][0]["claim"]["span"] == "6722억원"


def test_page_marks_the_opus_source():
    html = (Path(az.__file__).parent / "static" / "index.html").read_text(encoding="utf-8")
    assert "prior" in html and "judgments" in html

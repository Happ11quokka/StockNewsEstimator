"""사건 데이터셋(뉴스 적재 → 사건 묶기 → 분할 → manifest → 감사표) 테스트.

공개 진입점(load_news, build_dataset, freeze_manifest, load_split)만 부른다.
"""
from __future__ import annotations

import pytest

from xcheck.dataset import build_dataset, load_news


@pytest.fixture
def news_db(tmp_path, news_xlsx):
    path = tmp_path / "news.sqlite"
    load_news(news_xlsx, path)
    return path


@pytest.fixture
def ds(contract_db, news_db):
    return build_dataset(dart_db=contract_db, news_db=news_db)


def event_with(ds, rcept_no):
    [ev] = [e for e in ds.events if rcept_no in {d.rcept_no for d in e.disclosures}]
    return ev


def test_samsung_bio_20230704_is_one_train_side_event_with_correction_and_articles(ds):
    ev = event_with(ds, "20230704800004")
    rcepts = {d.rcept_no for d in ev.disclosures}
    assert {"20230704800004", "20230704800001"} <= rcepts
    urls = {a.url for a in ev.articles}
    assert {"http://www.mk.co.kr/article/10775880",
            "http://www.mk.co.kr/article/10776362"} <= urls
    assert ev.split in ("train", "dev")


def test_article_time_is_kst_raw_value_not_shifted_column(ds):
    ev = event_with(ds, "20230704800004")
    by_url = {a.url: a for a in ev.articles}
    # raw 2023-07-04 07:00 KST (밀린 열은 07-03) → 공시 당일 기사로 연결
    early = by_url["http://www.mk.co.kr/article/90000001"]
    assert early.published_at.startswith("2023-07-04T07:00:00")
    # raw 2023-07-08 KST 는 +4일이라 연결 안 됨 (밀린 열 07-07 을 쓰면 잘못 연결됨)
    assert "http://www.mk.co.kr/article/90000003" not in by_url


def test_article_without_contract_keyword_is_not_linked(ds):
    linked = {a.url for e in ds.events for a in e.articles}
    assert "http://www.mk.co.kr/article/90000002" not in linked


def test_stock_code_without_leading_zeros_still_links(ds):
    ev = event_with(ds, "20240628900001")
    assert ev.stock_code == "001234"
    assert [a.url for a in ev.articles] == ["http://www.mk.co.kr/article/90000011"]
    assert all(a.stock_code == "001234" for a in ev.articles)


def test_news_rows_with_unparseable_kst_time_are_skipped_not_guessed(tmp_path):
    from conftest import news_rows, write_news_xlsx

    rows = news_rows()
    bad = dict(rows[0], URL="http://www.mk.co.kr/article/broken", published_datetime_raw="404")
    xlsx = write_news_xlsx(rows + [bad], tmp_path / "n.xlsx")
    assert load_news(xlsx, tmp_path / "n.sqlite") == len(rows)


def test_correction_without_orig_number_links_by_orig_submit_date_and_termination_by_chain(ds):
    ev = event_with(ds, "20240701900001")
    assert {d.rcept_no for d in ev.disclosures} == {
        "20240701900001", "20240715900001", "20241001900001"}
    assert ds.links["orig_submit_date"] >= 1
    assert ds.links["termination_chain"] >= 1


def test_corrections_of_out_of_db_original_start_at_first_db_disclosure_and_chain_by_similar_name(ds):
    ev = event_with(ds, "20240801900001")
    assert [d.rcept_no for d in ev.disclosures] == ["20240801900001", "20240902900001"]
    assert ev.start_date == "20240801"
    assert ds.links["similar_contract"] >= 1


def test_time_split_uses_event_first_disclosure_date(ds):
    assert event_with(ds, "20240628900001").split in ("train", "dev")
    assert event_with(ds, "20240701900001").split == "test"
    # 2023-03 원공시에서 시작한 삼바 사건은 학습 쪽
    assert event_with(ds, "20230704800004").start_date == "20230302"


def _synthetic_sources(tmp_path, strata):
    """strata: [(연도, 업종, 사건 수)] → 사건마다 체결 1건 + 기사 1건인 DART/뉴스 파일."""
    import sqlite3

    from conftest import FIXTURES, news_rows, write_news_xlsx

    dart = tmp_path / "syn.sqlite"
    con = sqlite3.connect(dart)
    con.executescript((FIXTURES / "dart_slice.sql").read_text(encoding="utf-8"))
    con.execute("DELETE FROM companies")
    con.execute("DELETE FROM contract_events")
    template = news_rows()[0]
    rows = []
    for ci, (year, sector, n) in enumerate(strata):
        corp, code = f"8800000{ci}", f"88000{ci}"
        con.execute("INSERT INTO companies VALUES (?,?,?,?,?)", (corp, code, f"회사{ci}", "KOSPI", sector))
        for k in range(n):
            dt = f"{year}{1 + k % 6:02d}{1 + 2 * (k // 6) * 2:02d}"
            no = f"{dt}7{ci}{k:05d}"
            con.execute("INSERT INTO contract_events VALUES (?,?,?,?,?,?,?,?)",
                        (no, corp, "단일판매ㆍ공급계약체결", dt, "체결", f"계약{k}", f"상대{k}", 1e9))
            iso = f"{dt[:4]}-{dt[4:6]}-{dt[6:]}"
            rows.append(dict(template, URL=f"http://x/{no}", matched_isin=code,
                             published_datetime_raw=f"{iso}T12:00:00+09:00",
                             제목=f"회사{ci} 공급계약", company_exact_sentences="공급 계약"))
    con.commit()
    con.close()
    news = tmp_path / "syn_news.sqlite"
    load_news(write_news_xlsx(rows, tmp_path / "syn.xlsx"), news)
    return dart, news


def test_dev_is_20_percent_of_train_half_stratified_by_year_and_sector_and_reproducible(tmp_path):
    dart, news = _synthetic_sources(tmp_path, [(2023, "건설", 10), (2024, "바이오·제약", 5),
                                               (2025, "조선", 4)])
    ds1 = build_dataset(dart_db=dart, news_db=news)
    ds2 = build_dataset(dart_db=dart, news_db=news)
    dev = ds1.split("dev")
    assert len(ds1.split("train")) + len(dev) == 15
    assert sorted((e.year, e.sector) for e in dev) == [
        (2023, "건설"), (2023, "건설"), (2024, "바이오·제약")]
    assert [e.event_id for e in dev] == [e.event_id for e in ds2.split("dev")]
    assert len(ds1.split("test")) == 4


def test_frozen_manifest_lets_run_load_each_split(ds, contract_db, news_db, tmp_path):
    from xcheck.dataset import freeze_manifest, load_split

    manifest = freeze_manifest(ds, tmp_path / "manifest.json")
    for name in ("train", "dev", "test"):
        got = load_split(name, dart_db=contract_db, news_db=news_db, manifest_path=manifest)
        assert [e.event_id for e in got] == [e.event_id for e in ds.split(name)]
    test_ids = [e.event_id for e in load_split("test", dart_db=contract_db, news_db=news_db,
                                               manifest_path=manifest)]
    assert test_ids == ["EV20240701900001", "EV20240801900001"]


def test_edited_manifest_is_refused(ds, contract_db, news_db, tmp_path):
    import json

    from xcheck.dataset import ManifestError, freeze_manifest, load_split

    manifest = freeze_manifest(ds, tmp_path / "manifest.json")
    m = json.loads(manifest.read_text(encoding="utf-8"))
    moved = m["splits"]["test"]["events"].pop()
    m["splits"]["train"]["events"].append(moved)
    manifest.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ManifestError):
        load_split("train", dart_db=contract_db, news_db=news_db, manifest_path=manifest)


def test_run_is_refused_when_rebuilt_split_differs_from_frozen_manifest(ds, contract_db, news_db, tmp_path):
    import sqlite3

    from xcheck.dataset import ManifestError, freeze_manifest, load_split

    manifest = freeze_manifest(ds, tmp_path / "manifest.json")
    con = sqlite3.connect(news_db)
    con.execute("DELETE FROM news WHERE url='http://www.mk.co.kr/article/90000012'")
    con.commit()
    con.close()
    with pytest.raises(ManifestError):
        load_split("test", dart_db=contract_db, news_db=news_db, manifest_path=manifest)


def test_frozen_manifest_is_not_overwritten_with_a_different_split(ds, contract_db, tmp_path):
    from xcheck.dataset import ManifestError, freeze_manifest

    manifest = freeze_manifest(ds, tmp_path / "manifest.json")
    assert freeze_manifest(ds, manifest) == manifest  # 같은 내용이면 그대로
    ds.events[0].split = "test" if ds.events[0].split != "test" else "train"
    with pytest.raises(ManifestError):
        freeze_manifest(ds, manifest)


def test_audit_reports_counts_gaps_rule_links_and_sector_mix(ds):
    a = ds.audit()
    # 연도·업종별 사건 수 (분할에 들어간 = 뉴스가 붙은 사건)
    assert a.events_by_year_sector == {(2023, "바이오·제약"): 3, (2024, "건설"): 3, (2024, "조선"): 1}
    # 뉴스가 하나도 안 붙은 기업
    assert a.companies_without_news == ["무소식바이오"]
    # 묶기 규칙별 연결 건수
    assert {k: a.links[k] for k in ("orig_rcept_no", "orig_submit_date", "similar_contract",
                                    "termination_chain", "same_day")} == {
        "orig_rcept_no": 1, "orig_submit_date": 1, "similar_contract": 1,
        "termination_chain": 1, "same_day": 1}
    # 학습 절반(train+dev) vs 테스트 업종 구성
    assert a.sector_mix == {"train+dev": {"바이오·제약": 3, "건설": 1, "조선": 1}, "test": {"건설": 2}}
    # 사건당 공시·기사 수: 테스트 쪽 사건 = (공시 3, 기사 1), (공시 2, 기사 1)
    assert a.per_event["test"] == {"events": 2, "disclosures": 5, "articles": 2}
    md = a.markdown()
    assert "무소식바이오" in md and "same_day" in md


def test_cli_loads_news_builds_freezes_and_checks(contract_db, news_xlsx, tmp_path, capsys):
    import json

    from xcheck.cli import main

    news, manifest, audit = tmp_path / "cli_news.sqlite", tmp_path / "m.json", tmp_path / "audit.md"
    paths = ["--dart-db", str(contract_db), "--news-db", str(news), "--manifest", str(manifest)]
    assert main(["dataset", "load-news", "--xlsx", str(news_xlsx), "--news-db", str(news)]) == 0
    assert main(["dataset", "build", *paths, "--freeze", "--audit-out", str(audit)]) == 0
    assert "무소식바이오" in audit.read_text(encoding="utf-8")
    assert json.loads(manifest.read_text(encoding="utf-8"))["splits"]["test"]["n_events"] == 2
    assert main(["dataset", "check", *paths]) == 0

    m = json.loads(manifest.read_text(encoding="utf-8"))
    m["splits"]["dev"]["events"].append("EV00000000000000")
    manifest.write_text(json.dumps(m), encoding="utf-8")
    assert main(["dataset", "check", *paths]) != 0


def test_article_matched_to_two_companies_joins_only_the_event_with_the_nearest_disclosure(ds):
    holders = [e.event_id for e in ds.events
               if "http://www.mk.co.kr/article/90000011" in {a.url for a in e.articles}]
    # 06-28 테스트건설 공시가 06-27 둘째조선 공시보다 가깝다 → 한 사건에만 (분할 간 기사 중복 방지)
    assert holders == ["EV20240628900001"]
    assert [a.url for a in event_with(ds, "20240627900001").articles] == [
        "http://www.mk.co.kr/article/90000021"]


def test_event_without_news_is_kept_but_left_out_of_splits(ds):
    ev = event_with(ds, "20230901900001")
    assert ev.articles == []
    assert ev.split is None

"""기업 단위 공시 수집(xcheck.dart_api.sync)과 엔진의 기업 범위(공시 DB에 있는 기업 전체).
OpenDART 는 녹화 응답, LLM 은 녹화 응답(또는 가짜)으로만 돈다."""
from __future__ import annotations

import sqlite3
from datetime import date

from conftest import build_dart_db
from test_verify import CORRECTION, ORIGINAL, SAMSUNG_BIO, headline_amount
from xcheck.dart_api import CompanyRef, fetch_company_filings, register_company
from xcheck.verify import verify
from xcheck.verify.disclosures import DartStore
from xcheck.web import refresh as rf
from xcheck.web.runtime import Paths

SHI = CompanyRef("00126478", "010140", "삼성중공업")
SAMSUNG_BIO_CO = CompanyRef("00877059", "207940", "삼성바이오로직스")
JUL_TO_NOV = (date(2026, 6, 20), date(2026, 11, 13))
SHI_FILINGS = ["20260702800158", "20260708800164", "20260728800579", "20260803800398", "20260831800071",
               "20260831800178", "20260911800485", "20260914800075", "20260930800054", "20261002800245"]


def empty_companies(db):
    """기존 70개사 기업 표를 비운다: 그 뒤 넣는 기업은 모두 '70개사 밖'이다."""
    with sqlite3.connect(db) as con:
        con.execute("delete from companies")
    return db


# ---------- 엔진: 기업 범위 ----------

def test_company_added_to_the_db_outside_the_original_list_is_judged(tmp_path, monkeypatch):
    db = empty_companies(build_dart_db(tmp_path / "dart.sqlite"))
    assert register_company(db, SAMSUNG_BIO_CO) is True
    assert register_company(db, SAMSUNG_BIO_CO) is False  # 이미 있으면 그대로
    monkeypatch.setenv("XCHECK_DART_DB", str(db))

    v = headline_amount(verify(SAMSUNG_BIO, "2023-07-04"))

    assert v.label == "정정 후 일치"
    assert sorted(e.rcept_no for e in v.evidence) == sorted([ORIGINAL, CORRECTION])


class OneClaimLLM:
    def json(self, *, purpose, **kw):
        assert purpose == "extract_claims"
        return {"company": "삼성바이오로직스", "claims": [{"field": "계약금액", "span": "1조2000억원", "kind": "사실"}]}


def test_company_not_in_the_db_cannot_be_judged_and_says_why(tmp_path):
    db = empty_companies(build_dart_db(tmp_path / "dart.sqlite"))

    verdicts = verify(SAMSUNG_BIO, "2023-07-04", store=DartStore(db), llm=OneClaimLLM())

    assert [v.label for v in verdicts] == ["판단불가"]
    assert verdicts[0].reason.startswith("기업을 식별할 수 없음(207940)")
    assert "공시 DB에 없는 기업" in verdicts[0].reason and "70개사" not in verdicts[0].reason


# ---------- 기업 단위 수집 ----------

def test_fetch_registers_a_new_company_and_merges_its_filings_and_corrections(dart_client, tmp_path):
    db = empty_companies(build_dart_db(tmp_path / "dart.sqlite"))

    res = fetch_company_filings(dart_client, db, SHI, *JUL_TO_NOV, work_dir=tmp_path / "work")

    assert res.registered and res.listed == 10 and res.downloaded == 10
    assert res.new_filings == SHI_FILINGS
    store = DartStore(db)
    co = store.company(stock_code="010140")
    assert co is not None and co.corp_name == "삼성중공업" and store.company(name="삼성중공업") == co
    filings = {f.rcept_no: f for f in store.contract_filings(SHI.corp_code, *JUL_TO_NOV)}
    assert set(filings) == set(SHI_FILINGS)
    corr = filings["20260728800579"]
    assert corr.status == "정정" and corr.amount_krw == 607_786_300_000 and corr.amount_before == 499_950_000_000
    assert not list((tmp_path / "work").glob("*.sqlite"))  # 임시 수집본은 지운다


def test_refetch_does_not_duplicate_and_downloads_only_missing_filings(dart_client, dart_replay, tmp_path):
    db = empty_companies(build_dart_db(tmp_path / "dart.sqlite"))
    fetch_company_filings(dart_client, db, SHI, *JUL_TO_NOV, work_dir=tmp_path / "work")
    with sqlite3.connect(db) as con:  # 늦게 올라온 정정처럼 DB에 없는 공시 하나
        for t in ("documents", "exchange_fields", "corrections", "correction_items"):
            con.execute(f"delete from {t} where rcept_no=?", ("20260831800178",))
    docs = dart_replay.count("document.xml")

    again = fetch_company_filings(dart_client, db, SHI.corp_code, *JUL_TO_NOV, work_dir=tmp_path / "work")

    assert again.new_filings == ["20260831800178"] and again.listed == 10 and not again.registered
    assert dart_replay.count("document.xml") == docs + 1  # 이미 있는 공시 원문은 다시 받지 않는다
    with sqlite3.connect(db) as con:
        n = con.execute("select count(*) from documents where corp_code=?", (SHI.corp_code,)).fetchone()[0]
    assert n == 10
    assert fetch_company_filings(dart_client, db, SHI, *JUL_TO_NOV, work_dir=tmp_path / "work").new_filings == []


def test_refresh_update_dart_uses_the_company_fetch_for_every_company_in_the_table(dart_client, tmp_path, monkeypatch):
    data = tmp_path / "vol"
    paths = Paths(data)
    paths.dart_db.parent.mkdir(parents=True)
    db = empty_companies(build_dart_db(paths.dart_db))
    register_company(db, SHI)
    paths.work.mkdir()
    monkeypatch.setattr(rf, "last_filing_date", lambda _db: "20260623")  # 겹치는 3일 → 06-20 부터

    res = rf.update_dart(paths, date(2026, 11, 13), dart_client)

    assert res["window"] == ["2026-06-20", "2026-11-13"] and res["companies"] == 1
    assert res["fetched"] == 10 and res["new_filings"] == SHI_FILINGS
    assert rf.dart_fetched_through(paths) == date(2026, 11, 13)  # 다음 갱신은 11-10 부터
    paths.state.unlink()  # 같은 창을 다시 받아도 중복이 없다(녹화 응답이 06-20 창만 있다)
    assert rf.update_dart(paths, date(2026, 11, 13), dart_client)["new_filings"] == []

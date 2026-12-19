"""기업별 실시간 분석(xcheck.web.analyze): 기업 찾기 → 공급계약 공시 카드 / 최근 공시 목록. LLM 없음.
OpenDART 는 녹화 응답(삼성중공업 2026-06-20 ~ 11-13)을 기간만 잘라 돌려주는 가짜로, 상장사 목록은 작은 XML 로."""
from __future__ import annotations

import io
import sqlite3
import time
import zipfile
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import page_text
from conftest import FAKE_DART_KEY, build_dart_db
from test_verify import CORRECTION, ORIGINAL
from xcheck import config
from xcheck.dart_api import DartClient
from xcheck.dart_api.corp_codes import load_corp_list, parse_corp_codes, save_corp_list
from xcheck.verify.disclosures import DartStore
from xcheck.web import analyze as az
from xcheck.web import app as web_app
from xcheck.web.runtime import Clients, Paths

SHI_CORP = "00126478"
SEC_CORP = "00126380"
AS_OF = date(2026, 11, 13)  # 최근 90일 = 2026-08-15 ~ 11-13
SHI_IN_WINDOW = ["20260831800071", "20260831800178", "20260911800485", "20260914800075", "20260930800054",
                 "20261002800245"]

CORP_XML = """<?xml version="1.0" encoding="UTF-8"?>
<result>
<list><corp_code>00126478</corp_code><corp_name>삼성중공업</corp_name><corp_eng_name>SAMSUNG HEAVY INDUSTRIES CO.,LTD</corp_eng_name><stock_code>010140</stock_code><modify_date>20260101</modify_date></list>
<list><corp_code>00877059</corp_code><corp_name>삼성바이오로직스</corp_name><corp_eng_name>SAMSUNG BIOLOGICS CO.,LTD.</corp_eng_name><stock_code>207940</stock_code><modify_date>20260101</modify_date></list>
<list><corp_code>00126380</corp_code><corp_name>삼성전자</corp_name><corp_eng_name>SAMSUNG ELECTRONICS CO,.LTD</corp_eng_name><stock_code>005930</stock_code><modify_date>20260101</modify_date></list>
<list><corp_code>00126362</corp_code><corp_name>삼성SDI</corp_name><corp_eng_name>SAMSUNG SDI CO.,LTD.</corp_eng_name><stock_code>006400</stock_code><modify_date>20260101</modify_date></list>
<list><corp_code>00164779</corp_code><corp_name>현대중공업지주</corp_name><corp_eng_name>HD HYUNDAI</corp_eng_name><stock_code>267250</stock_code><modify_date>20260101</modify_date></list>
<list><corp_code>00995555</corp_code><corp_name>삼성바이오에피스</corp_name><corp_eng_name>SAMSUNG BIOEPIS</corp_eng_name><stock_code> </stock_code><modify_date>20260101</modify_date></list>
<list><corp_code>00999999</corp_code><corp_name>삼성중공업서비스</corp_name><corp_eng_name></corp_eng_name><stock_code></stock_code><modify_date>20260101</modify_date></list>
</result>""".encode()

SEC_RECENT = [  # 삼성전자: 기간 안에 공급계약 공시가 없다
    {"corp_code": SEC_CORP, "corp_name": "삼성전자", "stock_code": "005930", "report_nm": "기업설명회(IR)개최(안내공시)",
     "rcept_no": "20261020800001", "rcept_dt": "20261020"},
    {"corp_code": SEC_CORP, "corp_name": "삼성전자", "stock_code": "005930", "report_nm": "분기보고서 (2026.09)  ",
     "rcept_no": "20261114000001", "rcept_dt": "20261114"},  # 기준일 다음 날: 빠진다
    {"corp_code": SEC_CORP, "corp_name": "삼성전자", "stock_code": "005930", "report_nm": "현금ㆍ현물배당결정",
     "rcept_no": "20261030800002", "rcept_dt": "20261030"},
]


def corp_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("CORPCODE.xml", CORP_XML)
    return buf.getvalue()


class FakeDart:
    """삼성중공업은 녹화 응답(06-20 ~ 11-13)을 받아 요청 기간으로 자르고, 삼성전자는 SEC_RECENT, 나머지는 빈 목록."""

    def __init__(self, inner: DartClient):
        self.inner = inner
        self.lists: list[tuple] = []
        self.docs: list[str] = []
        self.corp_downloads = 0

    def list_filings(self, corp_code, bgn_de, end_de, pblntf_ty="I"):
        self.lists.append((corp_code, bgn_de, end_de, pblntf_ty))
        if corp_code == SHI_CORP:
            rows = self.inner.list_filings(corp_code, "20260620", "20261113")
        elif corp_code == SEC_CORP:
            rows = SEC_RECENT
        else:
            rows = []
        return [r for r in rows if bgn_de <= r["rcept_dt"] <= end_de]

    def document(self, rcept_no):
        self.docs.append(rcept_no)
        return self.inner.document(rcept_no)

    def corp_code_xml(self):
        self.corp_downloads += 1
        return CORP_XML


@pytest.fixture
def paths(tmp_path) -> Paths:
    """데이터 폴더(볼륨): 공시 DB 는 기업 표가 빈 조각(= 모든 기업이 '70개사 밖'), 상장사 목록은 CORP_XML."""
    p = Paths(config.DATA_DIR)
    p.dart_db.parent.mkdir(parents=True)
    build_dart_db(p.dart_db)
    with sqlite3.connect(p.dart_db) as con:
        con.execute("delete from companies")
    save_corp_list(p.corp_list, parse_corp_codes(CORP_XML), fetched_at="2026-11-13T07:00:00+09:00")
    return p


@pytest.fixture
def fake_dart(dart_client) -> FakeDart:
    return FakeDart(dart_client)


def clients_with(dart) -> Clients:
    return Clients(dart=lambda: dart, naver=lambda: None, llm=lambda: None)


def run(query, fake_dart, paths, **kw):
    return az.analyze_company(query, AS_OF, data_dir=paths.data_dir, clients=clients_with(fake_dart), **kw)


# ---------- 상장사 목록 ----------

def test_corp_list_keeps_only_listed_companies_and_downloads_from_opendart(tmp_path):
    seen = []

    def handler(req: httpx.Request):
        seen.append(req.url.path)
        return httpx.Response(200, content=corp_zip())

    client = DartClient(FAKE_DART_KEY, http=httpx.Client(transport=httpx.MockTransport(handler),
                                                         base_url="https://opendart.fss.or.kr/api/"), delay=0)
    entries = parse_corp_codes(client.corp_code_xml())

    assert seen == ["/api/corpCode.xml"]
    assert [e.corp_name for e in entries] == ["삼성중공업", "삼성바이오로직스", "삼성전자", "삼성SDI", "현대중공업지주"]
    assert entries[0].stock_code == "010140" and entries[0].eng_name == "SAMSUNG HEAVY INDUSTRIES CO.,LTD"
    save_corp_list(tmp_path / "corp.json", entries, fetched_at="2026-11-13T07:00:00+09:00")
    assert load_corp_list(tmp_path / "corp.json") == (entries, "2026-11-13T07:00:00+09:00")


def test_concurrent_corp_list_writers_leave_a_readable_list(tmp_path):
    import threading

    entries = parse_corp_codes(CORP_XML)
    path, errors = tmp_path / "corp.json", []
    start = threading.Barrier(8)

    def save(i):
        start.wait()
        try:
            for _ in range(20):
                save_corp_list(path, entries, fetched_at=f"2026-11-13T07:00:0{i}+09:00")
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=save, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert load_corp_list(path)[0] == entries
    assert [f.name for f in tmp_path.iterdir()] == ["corp.json"]  # 임시 파일이 남지 않는다


def test_unreadable_corp_list_is_downloaded_again(fake_dart, paths):
    paths.corp_list.write_text('{"fetched_at": "2026-11-13T07:00:00+09:00", "compa', encoding="utf-8")  # 쓰다 끊김
    assert load_corp_list(paths.corp_list) is None

    found = az.find_company("삼성중공업", data_dir=paths.data_dir, dart=fake_dart)

    assert isinstance(found, az.Found) and fake_dart.corp_downloads == 1
    assert load_corp_list(paths.corp_list)[0] == parse_corp_codes(CORP_XML)


# ---------- 기업 찾기 ----------

@pytest.mark.parametrize("query", ["삼성중공업", "  삼성 중공업 ", "(주)삼성중공업", "010140", "10140",
                                   "Samsung Heavy Industries", "삼성重"])
def test_finds_a_listed_company_by_name_code_english_name_or_alias(query, fake_dart, paths):
    res = run(query, fake_dart, paths)

    assert res.kind == "analysis" and res.company.corp_code == SHI_CORP and res.company.stock_code == "010140"


def test_short_alias_from_the_engine_alias_table(fake_dart, paths):
    assert run("삼바", fake_dart, paths).company.corp_name == "삼성바이오로직스"


def test_ambiguous_query_returns_listed_candidates_only_and_calls_no_dart(fake_dart, paths):
    res = run("삼성", fake_dart, paths)

    assert res.kind == "candidates"
    names = [c.corp_name for c in res.candidates]
    assert set(names) == {"삼성중공업", "삼성바이오로직스", "삼성전자", "삼성SDI"}  # 비상장 삼성바이오에피스 없음
    assert fake_dart.lists == [] and fake_dart.docs == []
    assert res.to_json()["candidates"][0].keys() >= {"corp_code", "stock_code", "corp_name"}


def test_unknown_company_is_not_found_with_similar_names(fake_dart, paths):
    res = run("삼송중공업", fake_dart, paths)

    assert res.kind == "not_found"
    assert "삼성중공업" in [c.corp_name for c in res.similar]
    assert "삼성중공업서비스" not in [c.corp_name for c in res.similar]  # 비상장
    assert run("없는회사이름xyz", fake_dart, paths).kind == "not_found"
    assert fake_dart.lists == []


def test_unlisted_company_name_is_not_found(fake_dart, paths):
    res = run("삼성바이오에피스", fake_dart, paths)
    assert res.kind != "analysis" or res.company.corp_name != "삼성바이오에피스"


def test_missing_corp_list_is_downloaded_once_and_stored(fake_dart, paths):
    paths.corp_list.unlink()

    assert run("삼성전자", fake_dart, paths).kind == "analysis"
    assert run("삼성전자", fake_dart, paths).kind == "analysis"

    assert fake_dart.corp_downloads == 1 and paths.corp_list.exists()


# ---------- 공시 ----------

def test_company_outside_the_db_gets_its_90_day_contract_filings_fetched_and_stored(fake_dart, paths):
    res = run("삼성중공업", fake_dart, paths)

    assert res.since == date(2026, 8, 15) and res.as_of == AS_OF
    assert (SHI_CORP, "20260815", "20261113", "I") in fake_dart.lists
    assert sorted(fake_dart.docs) == SHI_IN_WINDOW
    got = sorted(f["rcept_no"] for card in res.filings for f in card.filings)
    assert got == SHI_IN_WINDOW
    assert res.recent_filings == []  # 공급계약 공시가 있으면 최근 공시 목록은 없다
    assert DartStore(paths.dart_db).company(stock_code="010140").corp_name == "삼성중공업"  # 공시 DB 에 등록

    card = res.to_json()["filings"][0]  # 최신 카드가 먼저
    assert card["filings"][0]["url"].startswith("https://dart.fss.or.kr/dsaf001/main.do?rcpNo=")
    assert {"contract_name", "counterparty", "amount_krw", "status", "rcept_dt"} <= card.keys()
    assert res.to_json()["filings"][0]["rcept_dt"] >= res.to_json()["filings"][-1]["rcept_dt"]


def test_correction_is_grouped_with_its_original_on_one_card(paths):
    # 녹화된 삼성중공업 정정은 원공시가 기간 밖이라, 삼성바이오로직스 2023 조각으로 본다.
    # 07-04 정정(CORRECTION)의 원공시는 03-02 Pfizer 계약, 같은 날 체결(ORIGINAL)은 다른 계약이다.
    cards = az.filing_cards(paths.dart_db, "00877059", date(2023, 2, 1), date(2023, 7, 4))

    pfizer = next(c for c in cards if CORRECTION in [f["rcept_no"] for f in c.filings])
    assert [(f["rcept_no"], f["status"]) for f in pfizer.filings] == [("20230302800001", "체결"), (CORRECTION, "정정")]
    assert pfizer.rcept_no == "20230302800001" and pfizer.status == "정정" and pfizer.rcept_dt == "2023-07-04"
    assert ORIGINAL not in [f["rcept_no"] for f in pfizer.filings]
    gsk = [c for c in cards if c.counterparty.startswith("GlaxoSmithKline")]
    assert [len(c.filings) for c in gsk] == [2, 2]  # 정정끼리도 (상대방, 계약명, 시작일)로 묶인다
    assert sum(len(c.filings) for c in cards) == 9
    assert az.filing_cards(paths.dart_db, "00877059", date(2023, 2, 1), date(2023, 7, 3)) != cards  # 기준일 이후 제외


def test_correction_in_window_gets_its_older_original_from_the_filings_db(paths):
    # 정정은 07-04(기간 안), 원공시 03-02 Pfizer 는 기간(03-03 ~) 밖이지만 공시 DB 에 있다
    cards = az.filing_cards(paths.dart_db, "00877059", date(2023, 3, 3), date(2023, 7, 4))

    pfizer = next(c for c in cards if CORRECTION in [f["rcept_no"] for f in c.filings])
    assert [(f["rcept_no"], f["before_window"]) for f in pfizer.filings] == [
        ("20230302800001", True), (CORRECTION, False)]
    assert pfizer.rcept_no == "20230302800001" and pfizer.original_note is None
    assert [f.rcept_no for f in pfizer.source_filings] == [CORRECTION]  # 기사 검색은 기간 안 공시로만


def test_correction_without_its_original_in_the_db_is_marked(tmp_path):
    db = build_dart_db(tmp_path / "no_original.sqlite", drop_rcept_nos=("20230302800001",))
    cards = az.filing_cards(db, "00877059", date(2023, 3, 3), date(2023, 7, 4))

    pfizer = next(c for c in cards if CORRECTION in [f["rcept_no"] for f in c.filings])
    assert [f["rcept_no"] for f in pfizer.filings] == [CORRECTION]
    assert pfizer.original_note == az.ORIGINAL_BEFORE_WINDOW == "원공시 90일 이전"
    assert pfizer.to_json()["original_note"] == az.ORIGINAL_BEFORE_WINDOW
    plain = next(c for c in cards if c.rcept_no == ORIGINAL)  # 원공시가 기간 안인 계약은 표시 없음
    assert plain.original_note is None


def test_original_note_follows_the_analysis_window():
    assert az.ORIGINAL_BEFORE_WINDOW == f"원공시 {az.ANALYSIS_DAYS}일 이전"


# ---------- 기간 앞 원공시: 합성 공시 DB ----------
X_CORP = "00000001"


def synth_db(path, filings):
    """filings: (rcept_no, status, contract_name, counterparty, start_date | None, orig_rcept_no | None,
    orig_submit_date | None). 접수일은 rcept_no 앞 8자리."""
    from xcheck.dart_api.contracts import open_store

    con = open_store(path)
    for rno, status, name, cp, start, orig, odate in filings:
        con.execute("insert into documents(rcept_no, corp_code, corp_name, doc_group, doc_subtype, report_nm,"
                    " report_nm_norm, rcept_dt, is_correction) values (?,?,?,?,?,?,?,?,?)",
                    (rno, X_CORP, "합성", "exchange", "단일판매공급계약체결", "단일판매ㆍ공급계약체결",
                     "단일판매공급계약체결", rno[:8], 1 if status == "정정" else 0))
        fields = [("- 체결계약명", name, None), ("3. 계약상대", cp, None), ("계약금액(원)", "100", 100.0)]
        if start:
            fields.append(("시작일", start, None))
        for i, (label, value, num) in enumerate(fields):
            con.execute("insert into exchange_fields values (?,?,?,?,?,?,?,?)",
                        (rno, str(i), i, label, value, num, "numeric" if num else "text", "kv"))
        if status == "정정":
            con.execute("insert into corrections values (?,?,?,?,?,?,?,?)",
                        (rno, "exchange", X_CORP, odate, None, orig, "사유", None))
    con.commit()
    con.close()
    return path


def card_of(cards, rcept_no):
    return next(c for c in cards if rcept_no in [f["rcept_no"] for f in c.filings])


def test_before_window_unrelated_single_contract_that_day_is_not_attached(tmp_path):
    # 원공시 날짜만 알고, 그날 회사가 낸 체결이 다른 계약 하나뿐이면 원공시로 붙이지 않는다
    db = synth_db(tmp_path / "x.sqlite", [
        ("20250110800001", "체결", "다른 계약", "을", None, None, None),
        ("20250701800001", "정정", "연간 공급", "갑", None, None, "20250110"),
    ])
    card = card_of(az.filing_cards(db, X_CORP, date(2025, 6, 1), date(2025, 8, 1)), "20250701800001")

    assert [f["rcept_no"] for f in card.filings] == ["20250701800001"]
    assert card.original_note is not None


def test_before_window_original_is_the_newest_match_not_last_years_same_name_contract(tmp_path):
    # 해마다 같은 이름·상대방(시작일 없음)으로 맺는 계약: 정정은 2025-01-10 원공시의 정정이다
    db = synth_db(tmp_path / "x.sqlite", [
        ("20240110800001", "체결", "연간 공급", "갑", None, None, None),
        ("20250110800001", "체결", "연간 공급", "갑", None, None, None),
        ("20250701800001", "정정", "연간 공급", "갑", None, None, "20250110"),
    ])
    card = card_of(az.filing_cards(db, X_CORP, date(2025, 6, 1), date(2025, 8, 1)), "20250701800001")

    assert [f["rcept_no"] for f in card.filings] == ["20250110800001", "20250701800001"]
    assert card.original_note is None


def test_before_window_scan_stops_at_the_original_and_does_not_widen_keys(tmp_path):
    # 원공시(2025-01-10)의 열쇠로 더 거슬러 가면 2024 년의 다른 계약(시작일이 같은 이름)이 붙을 수 있었다
    db = synth_db(tmp_path / "x.sqlite", [
        ("20240301800001", "체결", "설비 공급", "을", "2025-01-01", None, None),
        ("20250110800001", "체결", "설비 공급", "을", "2025-01-01", None, None),
        ("20250301800001", "정정", "설비 공급", "을", "2025-01-01", "20250110800001", "20250110"),
        ("20250701800001", "정정", "설비 공급", "을", "2025-01-01", "20250110800001", "20250110"),
    ])
    card = card_of(az.filing_cards(db, X_CORP, date(2025, 6, 1), date(2025, 8, 1)), "20250701800001")

    assert [f["rcept_no"] for f in card.filings] == ["20250110800001", "20250301800001", "20250701800001"]


def test_before_window_lookback_is_limited(tmp_path):
    db = synth_db(tmp_path / "x.sqlite", [
        ("20200110800001", "체결", "장기 공급", "병", "2020-01-01", None, None),  # 기간 앞 3년보다 오래됨
        ("20250701800001", "정정", "장기 공급", "병", "2020-01-01", None, None),
    ])
    card = card_of(az.filing_cards(db, X_CORP, date(2025, 6, 1), date(2025, 8, 1)), "20250701800001")

    assert [f["rcept_no"] for f in card.filings] == ["20250701800001"]
    assert card.original_note == az.ORIGINAL_BEFORE_WINDOW


def test_one_old_filing_is_never_attached_to_two_cards(tmp_path):
    # 두 정정이 기간 안에서는 다른 계약(열쇠가 겹치지 않음)이지만 같은 옛 원공시와 맞는다:
    # 원공시 번호를 가진 정정이 가져가고, 다른 카드에는 붙지 않는다
    db = synth_db(tmp_path / "x.sqlite", [
        ("20250110800001", "체결", "부품 공급", "정", "2025-01-01", None, None),
        ("20250701800001", "정정", "부품 공급", "정", "2025-01-01", None, None),
        ("20250801800001", "정정", "부품 공급(변경)", "정", "2025-01-01", "20250110800001", "20250110"),
    ])
    cards = az.filing_cards(db, X_CORP, date(2025, 6, 1), date(2025, 9, 1))

    owners = [c for c in cards if "20250110800001" in [f["rcept_no"] for f in c.filings]]
    assert len(owners) == 1 and "20250801800001" in [f["rcept_no"] for f in owners[0].filings]
    assert card_of(cards, "20250701800001").original_note == az.ORIGINAL_BEFORE_WINDOW


def test_missing_original_is_fetched_once_from_opendart_by_its_date(tmp_path):
    # 정정이 원공시 번호(20230302800001)를 갖고 있지만 공시 DB 에 없다 → 그날 하루만 받아 합친다
    from xcheck.dart_api.sync import merge_new_filings

    db = build_dart_db(tmp_path / "no_original.sqlite", drop_rcept_nos=("20230302800001",))
    full = build_dart_db(tmp_path / "full.sqlite")
    asked = []

    def fetch_day(day):
        asked.append(day)
        merge_new_filings(db, full)  # OpenDART 대역: 빠진 원공시만 들어간다

    cards = az.filing_cards(db, "00877059", date(2023, 3, 3), date(2023, 7, 4), fetch_day=fetch_day)

    pfizer = card_of(cards, CORRECTION)
    assert asked.count(date(2023, 3, 2)) == 1  # (다른 옛 정정들의 원공시 날도 묻는다 — 대역에는 없다)
    assert [(f["rcept_no"], f["before_window"]) for f in pfizer.filings] == [
        ("20230302800001", True), (CORRECTION, False)]
    assert pfizer.original_note is None


def test_original_not_found_even_after_fetch_keeps_the_note(tmp_path):
    db = build_dart_db(tmp_path / "no_original.sqlite", drop_rcept_nos=("20230302800001",))
    asked = []
    cards = az.filing_cards(db, "00877059", date(2023, 3, 3), date(2023, 7, 4), fetch_day=asked.append)

    assert date(2023, 3, 2) in asked
    assert card_of(cards, CORRECTION).original_note == az.ORIGINAL_BEFORE_WINDOW


def test_company_analysis_fetches_the_missing_originals_day_once(fake_dart, paths):
    # 녹화된 삼성중공업 정정 둘은 원공시 번호가 없고(목록 기간 밖) 원공시 제출일만 있다: 2026-03-16, 2025-10-24
    res = run("삼성중공업", fake_dart, paths)

    assert (SHI_CORP, "20260316", "20260316", "I") in fake_dart.lists
    assert (SHI_CORP, "20251024", "20251024", "I") in fake_dart.lists
    assert card_of(res.filings, "20260911800485").original_note == az.ORIGINAL_BEFORE_WINDOW  # 대역에 없음
    fake_dart.lists.clear()
    run("삼성중공업", fake_dart, paths)
    assert not [x for x in fake_dart.lists if x[1] == x[2]]  # 한 번 찾아본 날은 다시 받지 않는다


def test_failing_original_fetch_keeps_the_analysis_and_the_note(fake_dart, paths):
    real = fake_dart.list_filings

    def flaky(corp_code, bgn_de, end_de, pblntf_ty="I"):
        if bgn_de == end_de:
            raise httpx.ConnectError("down")
        return real(corp_code, bgn_de, end_de, pblntf_ty)

    fake_dart.list_filings = flaky
    res = run("삼성중공업", fake_dart, paths)

    assert card_of(res.filings, "20260911800485").original_note == az.ORIGINAL_BEFORE_WINDOW
    assert any(s.startswith("원공시 ") for s in res.skipped)


def test_asking_again_does_not_refetch_except_the_overlap_for_late_corrections(fake_dart, paths):
    run("삼성중공업", fake_dart, paths)
    fake_dart.lists.clear()
    fake_dart.docs.clear()

    again = az.analyze_company("삼성중공업", date(2026, 11, 14), data_dir=paths.data_dir,
                               clients=clients_with(fake_dart))

    assert fake_dart.docs == []
    assert fake_dart.lists == [(SHI_CORP, "20261110", "20261114", "I")]  # 지난 수집일 - 3일부터만
    assert sorted(f["rcept_no"] for c in again.filings for f in c.filings) == SHI_IN_WINDOW


def test_no_contract_filings_returns_recent_filings_with_links(fake_dart, paths):
    res = run("삼성전자", fake_dart, paths)

    assert res.kind == "analysis" and res.filings == [] and res.no_contract_filings
    j = res.to_json()
    assert j["no_contract_filings"] is True
    assert [(r["date"], r["title"]) for r in j["recent_filings"]] == [
        ("2026-10-30", "현금ㆍ현물배당결정"), ("2026-10-20", "기업설명회(IR)개최(안내공시)")]
    assert j["recent_filings"][0]["url"].endswith("rcpNo=20261030800002")
    assert (SEC_CORP, "20260815", "20261113", None) in fake_dart.lists  # 최근 공시는 종류 제한 없이


def test_progress_reports_company_then_filings(fake_dart, paths):
    seen = []

    run("삼성중공업", fake_dart, paths, progress=lambda stage, info: seen.append((stage, info)))

    assert [s for s, _ in seen] == ["company", "filings"]
    assert seen[0][1]["corp_code"] == SHI_CORP and seen[1][1]["filings"] == len(SHI_IN_WINDOW)


def test_dart_failure_raises_with_the_failed_stage(paths):
    class Broken:
        def list_filings(self, *a, **k):
            raise RuntimeError("DART down")

        def corp_code_xml(self):
            return CORP_XML

    with pytest.raises(az.AnalysisError) as e:
        az.analyze_company("삼성중공업", AS_OF, data_dir=paths.data_dir, clients=clients_with(Broken()))
    assert e.value.stage == "filings" and "DART down" in str(e.value)


# ---------- HTTP ----------

@pytest.fixture
def http(paths, fake_dart, monkeypatch):
    monkeypatch.setattr(web_app, "analysis_clients", lambda: clients_with(fake_dart))
    monkeypatch.setattr(web_app, "today_kst", lambda: AS_OF)
    monkeypatch.setattr(web_app, "jobs", az.Jobs())
    return TestClient(web_app.app)


def poll(http, job_id, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        j = http.get(f"/api/analyze/{job_id}").json()
        if j["status"] != "running":
            return j
        time.sleep(0.02)
    raise AssertionError("작업이 끝나지 않음")


def test_http_start_returns_candidates_or_a_job_and_poll_returns_the_result(http):
    r = http.post("/api/analyze", json={"query": "삼성"})
    assert r.status_code == 200 and r.json()["kind"] == "candidates"
    assert http.post("/api/analyze", json={"query": "없는회사이름xyz"}).json()["kind"] == "not_found"

    r = http.post("/api/analyze", json={"query": "010140"}).json()
    assert r["kind"] == "job" and r["company"]["corp_name"] == "삼성중공업"
    done = poll(http, r["job_id"])
    assert done["status"] == "done" and done["result"]["kind"] == "analysis"
    assert sorted(f["rcept_no"] for c in done["result"]["filings"] for f in c["filings"]) == SHI_IN_WINDOW
    assert http.get("/api/analyze/nope").status_code == 404


def test_http_job_failure_reports_the_stage(paths, monkeypatch):
    class Broken:
        def list_filings(self, *a, **k):
            raise RuntimeError("DART down")

    monkeypatch.setattr(web_app, "analysis_clients", lambda: clients_with(Broken()))
    monkeypatch.setattr(web_app, "jobs", az.Jobs())
    http = TestClient(web_app.app)
    r = http.post("/api/analyze", json={"query": "삼성중공업"}).json()
    done = poll(http, r["job_id"])
    assert done["status"] == "error" and done["error"]["stage"] == "filings"


def test_http_analyze_is_off_without_dart_key_and_behind_the_password(http, monkeypatch):
    monkeypatch.setenv("XCHECK_WEB_PASSWORD", "s3cret")
    assert http.post("/api/analyze", json={"query": "삼성"}).status_code == 401
    assert http.post("/api/analyze", json={"query": "삼성"}, auth=("u", "s3cret")).status_code == 200
    assert http.get("/api/analyze/x").status_code == 401

    monkeypatch.setattr(web_app, "analysis_clients", lambda: clients_with(None))
    assert http.post("/api/analyze", json={"query": "삼성"}, auth=("u", "s3cret")).status_code == 503


def test_http_analyze_with_env_clients_is_503_without_dart_key(paths, monkeypatch):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    assert TestClient(web_app.app).post("/api/analyze", json={"query": "삼성"}).status_code == 503


def test_page_has_the_company_search(http):
    assert "/static/chat.js" in http.get("/").text
    assert 'name="company"' in page_text() and "/api/analyze" in page_text()

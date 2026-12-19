"""재무제표, 사업보고서, 계산 도구와 계산값 근거 검사 (multi-agent-analysis 티켓 03).

research() 경계에서 돌린다. DART 응답은 삼성중공업의 실제 응답을 줄여 녹화한 것이다(fixtures/dart_periodic/record.py).
"""
from __future__ import annotations

import json
import threading
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from test_research import REPORT, Script, World, run, say, sentence, tool, use  # noqa: F401 (run 은 픽스처)
from xcheck.dart_api import DartClient
from xcheck.research.calculator import CalcInput, compute, resolve
from xcheck.research.numbers import find_numbers, unsupported
from xcheck.research.types import Evidence, ToolError, Value

FIX = Path(__file__).parent / "fixtures" / "dart_periodic"
NO_DATA = {"status": "013", "message": "조회된 데이타가 없습니다."}
FY2025 = "20260312001037"
FY2024_FIRST, FY2024_LAST = "20250312001048", "20250319000397"


class Periodic(World):
    """녹화한 정기보고서 응답. 목록은 기간 조건을 무시하고 모두 돌려준다: 코드가 걸러야 한다."""

    def dart(self, req):
        p, name = req.url.params, req.url.path.rsplit("/", 1)[-1]
        if name == "fnlttSinglAcntAll.json":
            path = FIX / f"fnlttSinglAcntAll_{p['bsns_year']}_{p['reprt_code']}_{p['fs_div']}.json"
            return httpx.Response(200, content=path.read_bytes()) if path.exists() else httpx.Response(200, json=NO_DATA)
        if name == "list.json":
            return httpx.Response(200, content=(FIX / "list_A.json").read_bytes())
        return httpx.Response(200, content=(FIX / f"document_{p['rcept_no']}.zip").read_bytes())


@pytest.fixture
def tools(run):  # noqa: F811
    """도구를 차례로 부르고 (오류 여부, 결과) 목록과 조사 결과를 돌려준다."""
    def _tools(*calls, as_of=date(2026, 12, 1), report=None, world=None):
        script = Script(*[use(tool(name, f"t{i}", **args)) for i, (name, args) in enumerate(calls)], say("메모"), report=report)
        r = run(script, world or Periodic(), as_of=as_of)
        return [(err, c if err else json.loads(c)) for err, c in script.tool_results()], r
    return _tools


def fin(year=2025, **kw):
    return "get_financials", {"year": year, **kw}


def calc(operation, *inputs, **kw):
    return "calculate", {"operation": operation, "inputs": list(inputs), **kw}


def ref(eid, key):
    return {"evidence_id": eid, "key": key}


def cite(eid, quote, number, **kw):
    return {"evidence_id": eid, "quote": quote, "number": number, **kw}


# --- 재무제표 ---

def test_financials_carry_account_amount_unit_period_scope_and_receipt(tools):
    [(_, out)], r = tools(fin(accounts="매출액, 보통주기본주당순이익"))

    sales, eps = r.evidence
    assert sales.source_id == FY2025 and sales.url.endswith(FY2025) and sales.date == "2026-03-12"
    assert sales.title == "연결 손익계산서 매출액 · 사업보고서 (2025.12)"
    assert [(v.key, v.amount, v.unit, v.year, v.span, v.scope) for v in sales.values] == [
        ("당기", "10650010702818", "원", 2025, "12개월", "연결"), ("전기", "9903077919464", "원", 2024, "12개월", "연결"),
        ("전전기", "8009429912108", "원", 2023, "12개월", "연결")]
    assert "매출액 2024 사업연도 (연결): 9,903,077,919,464원" in sales.content
    assert eps.values[0].unit == "원/주"
    assert out["scope"] == "연결" and out["source"][0]["rcept_no"] == FY2025
    assert out["accounts"][0]["evidence_id"] == "E1" and out["accounts"][0]["values"][0]["amount"] == "10650010702818"


def test_quarterly_income_separates_three_months_from_cumulative(tools):
    _, r = tools(fin(2026, report="3분기", accounts="매출액,영업활동현금흐름,자산총계"))
    sales, cash, assets = r.evidence
    assert [(v.key, v.amount, v.span) for v in sales.values] == [
        ("당기3개월", "3150415921028", "3개월"), ("당기누적", "9283378533985", "9개월"),
        ("전기3개월", "2634818809913", "3개월"), ("전기누적", "7812082070263", "9개월")]
    assert [(v.key, v.span) for v in cash.values] == [("당기누적", "9개월"), ("전기누적", "9개월")]
    assert [(v.key, v.year, v.quarter, v.span) for v in assets.values] == [("당기", 2026, 3, "시점"), ("전기", 2025, 4, "시점")]


def test_main_accounts_by_default_and_separate_statements_on_request(tools):
    [(_, main), (_, alone), (err, names)], r = tools(fin(), fin(scope="별도", accounts="매출"), fin(accounts="없는계정"))
    assert {"매출액", "영업이익", "자산총계", "영업활동현금흐름"} <= {a["account"] for a in main["accounts"]}
    assert len([a for a in main["accounts"] if "순이익" in a["account"]]) == 1
    assert alone["scope"] == "별도" and alone["accounts"][0]["values"][0]["amount"] != "10650010702818"
    assert err and "재고자산" in names


def test_values_amended_after_as_of_are_refused_with_the_reason(tools):
    """2024 사업보고서: 3/12 최초, 3/13·3/19 정정. API 는 3/19 값만 준다."""
    [(err, why)], r = tools(fin(2024), as_of=date(2025, 3, 18))
    assert err and "확인할 수 없음" in why and FY2024_FIRST in why and FY2024_LAST not in why
    assert r.evidence == []

    [(err, _)], r = tools(fin(2024), as_of=date(2025, 3, 19))
    assert not err and {e.source_id for e in r.evidence} == {FY2024_LAST}


def test_report_not_yet_filed_is_refused(tools):
    [(err, why), (err2, _)], r = tools(fin(2025), fin(2023), as_of=date(2026, 3, 11))
    assert err and "찾지 못했습니다" in why and FY2025 not in why
    assert err2 and r.evidence == []


# --- 사업보고서 ---

def test_business_report_returns_only_the_wanted_item(tools):
    [(_, orders), (_, capacity), (_, segments)], r = tools(
        *[("read_business_report", {"topic": t}) for t in ("수주", "생산능력", "사업부문")])
    assert orders["text"].startswith("다. 수주상황") and "280,305" in orders["text"] and "매출실적" not in orders["text"]
    assert capacity["text"].startswith("다. 생산능력") and "3,911" in capacity["text"]
    assert "조선해양부문" in segments["text"]
    assert all(len(x["text"]) <= 4300 for x in (orders, capacity, segments)) and segments["total_parts"] >= 1
    assert (r.evidence[0].kind, r.evidence[0].source_id) == ("사업보고서", FY2025)


def test_business_report_uses_the_version_received_by_as_of(tools):
    """접수번호 20250312001124 는 3월 13일에 접수됐다. 3월 12일 기준이면 최초 보고서를 읽는다."""
    [(err, out)], _ = tools(("read_business_report", {"topic": "요약재무"}), as_of=date(2025, 3, 12))
    assert not err and out["rcept_no"] == FY2024_FIRST and "9,903,078" in out["text"]


# --- 계산 ---

def test_growth_is_computed_from_recorded_values(tools):
    got, _ = tools(fin(accounts="매출액"), calc("증감률", ref("E1", "전기"), ref("E1", "당기")))
    assert got[1][1]["result"] == "7.54%" and got[1][1]["evidence_id"] == "E2"


def test_calculation_results_chain_and_keep_their_inputs(tools):
    got, r = tools(fin(accounts="매출액,영업이익"), calc("비율", ref("E2", "당기"), ref("E1", "당기")),
                   calc("비율", ref("E2", "전기"), ref("E1", "전기")), calc("빼기", ref("E3", "값"), ref("E4", "값")),
                   calc("연평균성장률", ref("E1", "전전기"), ref("E1", "당기")))
    assert [x["result"] for _, x in got[1:]] == ["8.10%", "5.08%", "3.02%p", "15.31%"]
    margin, diff = r.evidence[2], r.evidence[4]
    assert (margin.kind, margin.inputs, margin.date) == ("계산", ("E2", "E1"), "2026-03-12")
    assert diff.inputs == ("E3", "E4") and "8.10%" in diff.content
    assert "note" not in got[4][1]  # 햇수를 코드가 알아냈다
    assert json.dumps(r.to_json(), ensure_ascii=False)


def test_numbers_in_documents_are_read_with_the_unit_written_there(tools):
    row = "합 계 | 536,735 | 256,430 | 280,305"
    got, r = tools(("read_business_report", {"topic": "수주"}), fin(accounts="매출액"),
                   calc("나누기", cite("E1", row, "280,305"), ref("E2", "당기")))
    assert got[2][1]["result"] == "2.63배"
    assert got[2][1]["inputs"][0]["value"] == "28,030,500,000,000원"


@pytest.mark.parametrize("bad, why", [
    (ref("E99", "당기"), "없는 근거"),
    (ref("E1", "내년"), "값이 없습니다"),
    (cite("E2", "수주잔고 999,999억원", "999,999억원"), "본문에 없는"),
    (cite("E2", "합 계 | 536,735 | 256,430 | 280,305", "999"), "수치가 없습니다"),
    (cite("E2", "합 계 | 536,735 | 256,430 | 280,30", "280,30"), "수치가 없습니다"),  # 수치를 잘라 인용
    (cite("E2", "합 계 | 536,735 | 256,430 | 280,305", "280,305", unit="백만원"), "단위가 근거와 다릅니다"),
    (cite("E2", "280,305", "280,305"), "이름"),
    (cite("E3", "증감률 = 7.54%", "7.54%"), "인용할 수 없습니다"),
    ({"evidence_id": "E1", "value": "123"}, "잘못됐습니다"),
])
def test_invented_inputs_are_rejected(tools, bad, why):
    got, r = tools(fin(accounts="매출액"), ("read_business_report", {"topic": "수주"}),
                   calc("증감률", ref("E1", "전기"), ref("E1", "당기")), calc("더하기", bad, ref("E1", "당기")))
    assert got[3][0] and why in got[3][1], got[3][1]
    assert len(r.evidence) == 3


@pytest.mark.parametrize("call, why", [
    (calc("증감률", ref("E1", "전전기"), ref("E1", "당기")), "음수"),       # 당기순이익 -1,555억 → 538억
    (calc("연평균성장률", ref("E1", "전전기"), ref("E1", "당기")), "음수"),
    (calc("비율", ref("E2", "당기"), ref("E1", "전전기")), "음수"),
    (calc("더하기", ref("E2", "당기"), ref("E3", "값")), "단위"),
    (calc("곱하기", ref("E2", "당기"), ref("E2", "전기")), "곱하지"),
    (calc("나누기", ref("E2", "당기"), ref("E4", "값")), "0 으로"),
    (calc("비율", ref("E2", "당기"), ref("E4", "값")), "0 이라"),
    (calc("증감률", ref("E4", "값"), ref("E2", "당기")), "0 이라"),
    (calc("증감률", ref("E2", "당기"), ref("E2", "전기")), "순서"),
    (calc("연평균성장률", ref("E2", "전전기"), ref("E2", "당기"), years=5), "2년"),
    (calc("증감률", ref("E2", "전기")), "2개"),
    (calc("__import__('os')", ref("E2", "전기"), ref("E2", "당기")), "잘못됐습니다"),
])
def test_meaningless_calculations_are_errors(tools, call, why):
    got, _ = tools(fin(2024, accounts="당기순이익,매출액"), calc("비율", ref("E2", "당기"), ref("E2", "전기")),
                   calc("빼기", ref("E2", "당기"), ref("E2", "당기")), call)
    assert got[3][0] and why in got[3][1], got[3][1]


def test_periods_of_different_length_are_not_compared(tools):
    got, _ = tools(fin(2026, report="3분기", accounts="매출액"), calc("증감률", ref("E1", "전기3개월"), ref("E1", "당기누적")),
                   calc("증감률", ref("E1", "전기누적"), ref("E1", "당기누적")))
    assert got[1][0] and "길이" in got[1][1] and got[2][1]["result"] == "18.83%"


def test_years_given_by_the_model_are_marked_as_such(tools):
    orders = "합 계 | 536,735 | 256,430 | 280,305"
    got, r = tools(("read_business_report", {"topic": "수주"}),
                   calc("연평균성장률", cite("E1", orders, "256,430"), cite("E1", orders, "280,305")),
                   calc("연평균성장률", cite("E1", orders, "256,430"), cite("E1", orders, "280,305"), years=2))
    assert got[1][0] and "years" in got[1][1]
    assert "정한 값" in got[2][1]["note"] and "정한 값" in r.evidence[1].content


# --- 계산값 근거 검사 ---

def test_calculated_numbers_need_the_calculator_result(tools):
    rows = [sentence("매출액은 10조 6,500억원으로 7.5% 늘었다", ids=("E1", "E2")),
            sentence("매출액은 10.65조원이다", ids=("E1",)),
            sentence("매출액이 7.5% 늘었다", ids=("E1",)),              # 계산 결과를 붙이지 않음
            sentence("2년 동안 33.0% 늘었다", "해석", ids=("E1",)),     # 직접 계산
            sentence("매출액이 두 배로 늘었다", ids=("E1",)),
            sentence("매출액은 11조원이다", ids=("E1",))]
    _, r = tools(fin(accounts="매출액"), calc("증감률", ref("E1", "전기"), ref("E1", "당기")),
                 report={**REPORT, "filings_finance": rows})
    assert [s.text for s in r.report.filings_finance] == [rows[0]["text"], rows[1]["text"], rows[5]["text"]]
    assert [f.reason.split(": ")[1] for f in r.check_failures] == ["7.5%", "33.0%", "2배"]


def test_numbers_already_in_the_material_need_no_calculation(tools):
    rows = [sentence("2025년 수주잔고는 28조 305억원이다", ids=("E1",)), sentence("조선해양 수주잔고는 272,884억원이다", ids=("E1",)),
            sentence("수주잔고는 30조원이다", ids=("E1",))]
    _, r = tools(("read_business_report", {"topic": "수주"}), report={**REPORT, "business_impact": rows})
    assert [s.text for s in r.report.business_impact] == [s["text"] for s in rows[:2]]


@pytest.mark.parametrize("said, source, ok", [
    ("계약금액은 6,722억원", "계약금액(원) | 672,200,000,000", True),
    ("약 6,700억원 규모", "6,722억원", True),
    ("약 7,000억원 규모", "6,722억원", True),
    ("7,000억원 규모", "6,722억원", False),
    ("매출액 대비 7.5%", "매출액대비(%) | 7.5", True),
    ("비중 96.03%", "(단위 : 억원,%)\n조선 | 102,268(96.03)", True),
    ("3배 늘었다", "3. 원재료 | 3", True),                       # 근거의 단위를 읽지 못하면 숫자만 견준다
    ("12% 줄었다", "(단위 : %)\n증감 | △12", True),             # 방향은 보지 않는다
    ("2026년 3분기 LNG-2 174K급 공시 3건, 업계 1위", "", True),   # 기간·모델명·건수·순위
    ("선박 12척", "선박 10척", False),
    ("$1.2 billion", "revenue of $1,200 million", True),
])
def test_number_matching_rules(said, source, ok):
    assert (unsupported(said, [(source, ())]) == []) is ok


def test_generated_text_backs_nothing_but_its_values():
    assert unsupported("7.5%", [("", (Value("값", "7.5424", "%"),))]) == []
    assert unsupported("7.6%", [("", (Value("값", "7.5424", "%"),))]) == ["7.6%"]


def test_minus_signs_and_compound_amounts():
    def values(text):
        return [str(n.value) for n in find_numbers(text) if not n.label]
    assert values("(단위 : 억원)\n조정 | (2,315) | △ 12 | -5") == ["-2315", "-12", "-5"]
    assert values("1조 2,345억원과 3만5000원") == ["1234500000000", "35000"]


# --- 동시에 쓰는 DART 클라이언트 ---

def test_concurrent_dart_calls_are_counted_and_spaced():
    import time
    started, lock = [], threading.Lock()

    def handler(req):
        with lock:
            started.append(time.monotonic())
        time.sleep(0.05)  # 응답이 늦어도 다른 호출을 막지 않는다
        return httpx.Response(200, json=NO_DATA)

    dart = DartClient("k", delay=0.02, http=httpx.Client(transport=httpx.MockTransport(handler), base_url="https://x/"))
    t0 = time.monotonic()
    threads = [threading.Thread(target=lambda: [dart.list_filings("1", "a", "b") for _ in range(4)]) for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert dart.calls == len(started) == 12
    assert started[-1] - t0 >= 0.02 * 11 * 0.95
    assert time.monotonic() - t0 < 12 * (0.05 + 0.02)


# --- 연결과 별도 ---

@pytest.mark.parametrize("operation", ["더하기", "빼기", "곱하기", "나누기", "비율", "증감률", "연평균성장률"])
def test_consolidated_and_separate_values_are_never_mixed(operation):
    def values(*scopes):
        return [Value(str(i), "100", "배" if operation == "곱하기" else "원", scope=s) for i, s in enumerate(scopes)]
    years = {"years": 2} if operation == "연평균성장률" else {}
    with pytest.raises(ToolError, match="연결과 별도"):
        compute(operation, values("별도", "연결"), **years)
    compute(operation, values("연결", "연결"), **years)
    compute(operation, values("연결", ""), **years)  # 범위를 모르는 값은 막지 않는다


# --- '확인 못 한 점' 의 문장 ---

def check_unknowns(*rows):
    from xcheck.research.check import check_report
    from xcheck.research.types import Evidence, Report
    report = Report.model_validate({**REPORT, "news_regulation": [], "filings_finance": [], "business_impact": [],
                                    "conclusion": sentence("결론", "해석", ()), "unknowns": list(rows)})
    out, failures = check_report(report, [Evidence("E1", "뉴스", "기사", "2026-01-01", "http://x", "영업이익 1,000억원")])
    return [(s.text, s.kind, s.evidence_ids) for s in out.unknowns], failures


@pytest.mark.parametrize("text, ids, kept", [
    ("원가율은 확인하지 못했다", (), ("원가율은 확인하지 못했다", "해석", [])),
    ("원가율은 확인하지 못했다 [E9]", ("E1", "E9"), ("원가율은 확인하지 못했다", "사실", ["E1"])),      # 없는 ID 만 뺀다
    ("원가율은 기사[E1, E9]에 없다", ("E1",), ("원가율은 기사[E1]에 없다", "사실", ["E1"])),
    ("매출이 9,999억원이라는 말은 확인되지 않았다", ("E1",), ("매출이 9,999억원이라는 말은 확인되지 않았다", "해석", [])),
])
def test_sentences_written_as_unknown_stay_as_they_are(text, ids, kept):
    assert check_unknowns(sentence(text, "사실", ids)) == ([kept], [])  # 근거를 갖추지 못했으면 사실로 두지 않는다


def test_unsupported_figure_under_unknowns_only_loses_its_sources():
    """말투로 가르지 않는다. 글은 그대로 두고, 근거가 받쳐 주는 것처럼 보이지 않게 근거 ID 만 모두 뺀다."""
    for text in ("매출은 9,999억원이다 [E1]", "매출이 9,999억원인지 확인하지 못했다(E1)"):
        [(shown, kind, left)], failures = check_unknowns(sentence(text, "사실", ("E1",)))
        assert (shown, kind, left, failures) == (text.replace(" [E1]", "").replace("(E1)", ""), "해석", [], [])


TABLE = Evidence("E1", "공시 원문", "10-K", "", "", "(In Millions, Except Par Value)\nMay 31, 2020 | May 26, 2019\n"
                 "Cash and cash equivalents | $1,677.8 | $450.0\nTotal current assets | 5,121.3 | 4,186.5\n"
                 "Cost of sales | (10,069) | (8,430)")


@pytest.mark.parametrize("unit", ["1,000,000×달러", "백만 달러"])
def test_a_unit_can_be_chosen_the_way_the_error_shows_it(unit):
    asked = {"evidence_id": "E1", "quote": "Total current assets | 5,121.3 | 4,186.5", "number": "5,121.3"}
    with pytest.raises(ToolError, match="1,000,000×달러"):
        resolve(CalcInput(**asked), TABLE)
    assert resolve(CalcInput(**asked, unit=unit), TABLE).number == 5_121_300_000


def test_a_wrong_scale_is_still_rejected_and_parentheses_are_read():
    row = {"evidence_id": "E1", "quote": "Cost of sales | (10,069) | (8,430)", "number": "(10,069)"}
    assert resolve(CalcInput(**row, unit="백만달러"), TABLE).number == -10_069_000_000
    for wrong in ("1,000×달러", "달러"):  # 배수 없는 '달러' 는 주당 값을 잘못 고른 것일 수 있다
        with pytest.raises(ToolError, match="단위가 근거와 다릅니다"):
            resolve(CalcInput(**row, unit=wrong), TABLE)


def test_a_per_share_heading_ends_the_certainty_of_the_table_scale():
    page = Evidence("E1", "공시 원문", "10-K", "", "", "(Millions) | 2018 | 2017\nNet sales | $32,765 | $31,657\nPer share data\n"
                    "Dividends declared | 5.44 | 4.70")
    row = {"evidence_id": "E1", "quote": "Dividends declared | 5.44 | 4.70", "number": "5.44"}
    with pytest.raises(ToolError, match="단위가 여럿"):
        resolve(CalcInput(**row), page)
    assert resolve(CalcInput(**row, unit="달러/주"), page).number == Decimal("5.44")
    sales = {"evidence_id": "E1", "quote": "Net sales | $32,765 | $31,657", "number": "$32,765"}
    assert resolve(CalcInput(**sales), page).number == 32_765_000_000

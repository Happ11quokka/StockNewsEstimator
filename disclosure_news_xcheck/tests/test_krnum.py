"""한국판 수치 문항(티켓 12): 고정한 스냅샷에서 정답이 다시 나오는지, 규칙 채점이 맞는지. 네트워크·LLM 없음."""
import copy
import json
import re
import subprocess
import sys
from decimal import Decimal

import httpx
import pytest

from xcheck.cli import main
from xcheck.dart_api.client import DartClient
from xcheck.krnum import DATA_DIR, grade, grade_all, load_gold, load_questions, summarize
from xcheck.krnum.data import load_snapshot
from xcheck.krnum.fetch import Api, dump_snapshot, rank_by_revenue
from xcheck.krnum.gold import build
from xcheck.krnum.grade import parse_period, parse_value


@pytest.fixture(scope="module")
def snapshot():
    return load_snapshot()


def slot(period="2025", value="1234500000000", unit="원", tolerance="6172500000"):
    return {"period": period, "value": value, "unit": unit, "tolerance": tolerance}


def reason(answer, *slots):
    return grade({"id": "q", "slots": list(slots or [slot()])}, answer).reason


# --- 문항과 정답 ---

def test_committed_set_rebuilds_from_snapshot(snapshot):
    questions, golds, selection = build(snapshot)
    assert (questions, golds) == (load_questions(), load_gold())
    assert selection == json.loads((DATA_DIR / "selection.json").read_text(encoding="utf-8"))


def test_every_question_has_required_fields(snapshot):
    questions, golds = load_questions(), load_gold()
    assert [q["id"] for q in questions] == [g["id"] for g in golds]
    assert len({q["id"] for q in questions}) == len(questions) == 50
    filed = {f["rcept_no"]: f["rcept_dt"] for f in snapshot["filings"]}
    for q, g in zip(questions, golds):
        assert q["type"] and q["as_of"] == "2026-11-30" and q["stock_name"] in q["question"]
        assert not {"slots", "sources", "value"} & set(q)
        assert g["slots"] and g["sources"]
        for s in g["slots"]:
            assert s["unit"] in ("원", "%", "bp", "회", "주") and Decimal(s["tolerance"]) > 0
            assert parse_period(s["period"]) or re.fullmatch(r"20\d\dQ\d", s["period"])
        for s in g["sources"]:
            assert filed[s["rcept_no"]] == s["rcept_dt"] <= "20261130"


def test_snapshot_has_no_key_or_request_url():
    text = (DATA_DIR / "snapshot.json").read_text(encoding="utf-8")
    assert "crtfc" not in text and "/api/" not in text
    assert not re.search(r"[0-9a-f]{40}", text)


def _fact(snapshot, corp, **match):
    return next(f for f in snapshot["facts"] if f["corp_code"] == corp and all(f.get(k) == v for k, v in match.items()))


def _dropped(snapshot, template):
    record = next(t for t in build(snapshot)[2]["templates"] if t["template"] == template)
    return {d["stock_name"]: d["reason"] for d in record["dropped"]}


SAMSUNG, HYNIX = "00126380", "00164779"
REVENUE = "ifrs-full_Revenue"


@pytest.mark.parametrize("template, stock, change, expected", [
    ("annual_op", "삼성전자",
     lambda s: s["filings"].append({"corp_code": SAMSUNG, "report_nm": "[기재정정]사업보고서 (2025.12)",
                                    "rcept_no": "20260401000001", "rcept_dt": "20260401"}), "기재정정"),
    ("annual_op", "삼성전자",
     lambda s: _fact(s, SAMSUNG, account_id="dart_OperatingIncomeLoss").update(currency="USD"), "통화"),
    ("annual_op", "삼성전자",
     lambda s: s["facts"].append(dict(_fact(s, SAMSUNG, account_id="dart_OperatingIncomeLoss"))), "2줄"),
    ("annual_op", "삼성전자",
     lambda s: _fact(s, SAMSUNG, account_id="dart_OperatingIncomeLoss").update(rcept_no="20261215000001"), "접수번호"),
    ("quarter_revenue", "SK하이닉스",
     lambda s: _fact(s, HYNIX, account_id=REVENUE, report="11014").update(
         thstrm_amount=_fact(s, HYNIX, account_id=REVENUE, report="11014")["thstrm_add_amount"]), "누적 차이"),
    ("effective_tax", "삼성전자",
     lambda s: _fact(s, SAMSUNG, account_id="ifrs-full_ProfitLossBeforeTax", year="2024").update(
         thstrm_amount="1"), "재작성"),
])
def test_ambiguous_figures_drop_the_question(snapshot, template, stock, change, expected):
    changed = copy.deepcopy(snapshot)
    assert stock not in _dropped(changed, template)
    change(changed)
    assert expected in _dropped(changed, template)[stock]


def test_gold_and_grader_do_not_import_agent_llm_or_network_code():
    code = ("import sys, xcheck.krnum, xcheck.krnum.gold, xcheck.krnum.grade;"
            "bad = sorted(m for m in sys.modules if m.startswith('xcheck.') and not m.startswith('xcheck.krnum')"
            " and m not in ('xcheck.config', 'xcheck.fsutil') or m in ('anthropic', 'httpx'));"
            "print(bad); sys.exit(1 if bad else 0)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


# --- 채점 ---

@pytest.mark.parametrize("text, number, unit", [
    ("1조 2,345억원", "1234500000000", "원"),
    ("1조2345억 6,789만 원", "1234567890000", "원"),
    ("1,234,500백만원", "1234500000000", "원"),
    ("약 1.2345조원 [E3]", "1234500000000", "원"),
    ("5천억원", "500000000000", "원"),
    ("-678억원", "-67800000000", "원"),
    ("△678억원", "-67800000000", "원"),
    ("7,728만 4,139주", "77284139", "주"),
    ("12.34%입니다.", "12.34", "%"),
    ("-2.1%p", "-210.0", "bp"),
    ("-210bps", "-210", "bp"),
    ("3.87배", "3.87", "회"),
    ("12억 달러", "1200000000", "외화"),
])
def test_parse_value(text, number, unit):
    v = parse_value(text)
    assert (v.number, v.unit) == (Decimal(number), unit)


@pytest.mark.parametrize("text", ["확인 못 함", "1~2조원", "1조원 또는 2조원", "12% 감소", "1억 2조원", "▲678억원",
                                  "1조원(별도 8,000억원)"])
def test_unreadable_value(text):
    assert parse_value(text) is None


@pytest.mark.parametrize("text, period", [
    ("2025년", "2025"), ("FY2025", "2025"), ("2025년 연결 영업이익", "2025"), ("2025년 1~12월", "2025"),
    ("2026년 3분기", "2026Q3"), ("2026년 3분기(7~9월)", "2026Q3"), ("2026년 7~9월", "2026Q3"), ("2026Q3", "2026Q3"),
    ("2026년 3분기 누적", "2026Q1-Q3"), ("2026년 1~9월", "2026Q1-Q3"), ("2026년 상반기", "2026Q1-Q2"),
    ("2025년 12월 31일", "2025-12-31"), ("2025.12.31", "2025-12-31"), ("2025년 말", "2025-12-31"),
    ("2023~2025년", "2023-2025"), ("2024년→2025년 변화", "2024-2025"), ("2023~25년", "2023-2025"),
    ("2025년(제57기)", "2025"), ("2025년 (2025.01.01~2025.12.31)", "2025"), ("2025년 (제57기, 2025.1.1 ~ 2025.12.31)", "2025"),
    ("2026년 3분기(제58기)", "2026Q3"), ("2026년 3분기(2026.07.01~2026.09.30)", "2026Q3"),
    ("2026년 3분기 (누적)", "2026Q1-Q3"), ("2026년 3분기(2026.01.01~2026.09.30)", None),  # 설명이 기간과 어긋난다
    ("2025년 (2025.01.01~2025.09.30)", None), ("2025년(2024.01.01~2024.12.31)", None), ("2025년(57기 추정)", None),
    ("당기", None), ("2025년 12월", None),
])
def test_parse_period(text, period):
    assert parse_period(text) == period


@pytest.mark.parametrize("answer, expected", [
    ("정답: 2025년=1조 2,345억원", "ok"),
    ("**정답: 2025년 = 1,234,500백만원** [E1]\n\n근거는 사업보고서다.", "ok"),
    ("정답: 2025년 1조 2,345억원", "ok"),
    ("정답: 2025년=1조 2,400억원", "ok"),           # 허용 오차 안의 반올림
    ("정답: 2025년=1.2조원", "value"),              # 너무 거친 반올림
    ("정답: 2025년=1,234억원", "value"),            # 단위를 열 배 틀림
    ("정답: 2025년=-1조 2,345억원", "value"),       # 부호
    ("정답: 2025년(제57기)=1조 2,345억원", "ok"),
    ("정답: 2025년 연간=1조 2,345억원(1,234,500백만원)", "format"),  # 값 뒤의 두 번째 값은 받지 않는다(티켓 12)
    ("정답: 2024년=1조 2,345억원", "period"),
    ("정답: 2025년 4분기=1조 2,345억원", "period"),
    ("정답: 1조 2,345억원", "period"),
    ("정답: 2025년=1234500000000", "unit"),
    ("정답: 2025년=12억 달러", "unit"),
    ("정답: 2025년=12.3%", "unit"),
    ("정답: 2025년=1조 2,345억원; 2025년=2조원", "conflict"),
    ("정답: 2025년=1조 2,345억원; 2025년=1조원 또는 2조원", "format"),
    ("정답: 2025년=1조원 안팎으로 추정", "format"),
    ("정답: 확인 못 함", "no_answer"),
    ("정답: 2025년=확인 불가", "no_answer"),
    ("영업이익은 1조 2,345억원이다.", "no_answer"),
    ("", "no_answer"),
    (None, "no_answer"),
])
def test_grade_reasons(answer, expected):
    assert reason(answer) == expected


def test_quarter_is_not_cumulative():
    q3 = slot(period="2026Q3")
    assert reason("정답: 2026년 3분기=1조 2,345억원", q3) == "ok"
    assert reason("정답: 2026년 3분기 누적=1조 2,345억원", q3) == "period"


def test_tolerance_boundary_is_inclusive():
    pct = slot(value="12.3400", unit="%", tolerance="0.1")
    assert reason("정답: 2025년=12.44%", pct) == "ok"
    assert reason("정답: 2025년=12.45%", pct) == "value"


def test_all_slots_must_match():
    slots = [slot("2024", "8.2", "%", "0.1"), slot("2025", "8.6", "%", "0.1"), slot("2024-2025", "43.6", "bp", "10")]
    assert reason("정답: 2024년=8.2%; 2025년=8.6%; 2024~2025년=44bp", *slots) == "ok"
    assert reason("정답:\n- 2024년=8.2%\n- 2025년=8.6%\n- 2024~2025년=0.44%p", *slots) == "ok"
    assert reason("정답: 2024년=8.2%,2025년=8.6%,2024~2025년=44bp", *slots) == "ok"
    assert reason("정답: 2024년(제56기, 2024.01.01~2024.12.31)=8.2%,2025년(제57기)=8.6%, 2024~2025년=44bp", *slots) == "ok"
    assert reason("정답: 2024년=8.2%, 2025년=8.6%", *slots) == "period"
    assert reason("정답: 2024년=8.2%; 2025년=9.6%; 2024~2025년=44bp", *slots) == "value"


def _perfect(gold):
    """정답 칸을 안내한 형식대로 적은 답안."""
    out = []
    for s in gold["slots"]:
        p, v = s["period"], Decimal(s["value"])
        label = (f"{p[:4]}년 3분기" if "Q" in p else f"{p[:4]}~{p[5:]}년" if re.fullmatch(r"\d{4}-\d{4}", p)
                 else "2025년 12월 31일" if len(p) == 10 else f"{p}년")
        text = {"원": f"{v / 10**8:,.0f}억원", "주": f"{v:,}주", "bp": f"{v:.0f}bp"}.get(s["unit"], f"{v:.2f}{s['unit']}")
        out.append(f"{label}={text}")
    return "정답: " + "; ".join(out)


def test_rounded_correct_answers_pass_and_missing_count_as_wrong():
    golds = load_gold()
    answers = {g["id"]: _perfect(g) for g in golds}
    assert [g.id for g in grade_all(golds, answers) if not g.correct] == []
    first = golds[0]["id"]
    del answers[first]
    s = summarize(load_questions(), grade_all(golds, answers))
    assert (s["total"], s["correct"], s["reasons"]["no_answer"]) == (50, 49, 1)
    with pytest.raises(ValueError, match="문항에 없는 ID"):
        grade_all(golds, {"kr-nope": "정답: 2025년=1억원"})


def test_grade_cli(tmp_path, capsys):
    golds = load_gold()
    path = tmp_path / "answers.jsonl"
    path.write_text("".join(json.dumps({"id": g["id"], "answer": _perfect(g)}) + "\n" for g in golds[:3]), "utf-8")
    assert main(["krnum", "grade", "--answers", str(path), "--out", str(tmp_path / "out.json")]) == 0
    assert json.loads(capsys.readouterr().out)["correct"] == 3
    assert len(json.loads((tmp_path / "out.json").read_text("utf-8"))["results"]) == 50
    path.write_text('{"id": "a", "answer": ""}\n' * 2, "utf-8")
    with pytest.raises(ValueError, match="두 번"):
        main(["krnum", "grade", "--answers", str(path)])


# --- 수집(가짜 전송층) ---

def _api(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://opendart.fss.or.kr/api/")
    return Api(DartClient("secret-key", http=http, delay=0))


def test_ranking_splits_batches_that_fail():
    def handler(request):
        codes = request.url.params["corp_code"].split(",")
        if "B" in codes:
            return httpx.Response(302, headers={"location": "https://opendart.fss.or.kr/error1.html"})
        return httpx.Response(200, json={"status": "000", "list": [
            {"corp_code": c, "fs_div": "CFS", "account_nm": "매출액", "currency": "KRW", "rcept_no": "1",
             "thstrm_amount": {"A": "10", "C": "1,000"}[c]} for c in codes]})

    failed = []
    ranked = rank_by_revenue(_api(handler), ["A", "B", "C"], failed)
    assert [(r["rank"], r["corp_code"], r["revenue_2025"]) for r in ranked] == [(1, "C", 1000), (2, "A", 10)]
    assert failed == ["B"]


def test_request_errors_do_not_carry_the_key(monkeypatch):
    monkeypatch.setattr("xcheck.krnum.fetch.time.sleep", lambda s: None)
    with pytest.raises(RuntimeError) as e:
        _api(lambda request: httpx.Response(500)).rows("company.json", corp_code="1")
    assert "secret-key" not in str(e.value) and e.value.__cause__ is None


def test_snapshot_dump_is_json():
    snap = {"as_of": "2026-11-30", "facts": [{"값": 1}, {"값": 2}], "ranking_failed": []}
    assert json.loads(dump_snapshot(snap)) == snap

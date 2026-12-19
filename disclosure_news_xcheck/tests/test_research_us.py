"""미국 기업 자료 도구 (multi-agent-analysis 티켓 13). research() 경계에서 돌린다.

응답은 공식 문서의 형식을 보고 지어낸 기업으로 만든 것이다. 실제 응답을 녹화한 것이 아니다(연락처와 키가 아직 없다).
"""
from __future__ import annotations

import gzip
import json
import threading
import time
from datetime import date

import httpx
import pytest

from test_research import REPORT, Clock, Script, say, sentence, tool, use
from test_research_team import Team, realistic_tokens
from xcheck.llm import LLM
from xcheck.research import ROLES, Company, Deps, USToolset, research
from xcheck.research import cli, us
from xcheck.research.blocklist import BlockLog, Blocklist
from xcheck.research.html_text import parse_day, parse_html
from xcheck.research.numbers import find_numbers
from xcheck.research.sec_client import SecClient
from xcheck.research.web_client import PageFetcher, TavilyClient, is_public

ACME = Company("Acme Corp", "ACME")
AS_OF = date(2025, 4, 7)
CONTACT, KEY = "Test Research admin@example.test", "tvly-secret"
K24, K23, Q1, LATE = "0000012345-25-000010", "0000012345-24-000010", "0000012345-24-000020", "0000012345-25-000030"

TEN_K = """<html><head><title>acme-20241228</title></head><body>
<ix:header><ix:hidden><ix:nonNumeric>숨은 정보 999</ix:nonNumeric></ix:hidden></ix:header>
<p>CONSOLIDATED STATEMENTS OF OPERATIONS</p><p>(In millions, except per share data)</p>
<table><tr><td></td><td></td><td>2024</td><td>2023</td></tr>
<tr><td>Net sales</td><td></td><td>$</td><td>1,250.0</td><td></td><td>$</td><td>1,000.0</td></tr>
<tr><td>Other loss</td><td></td><td>$</td><td>(12.5</td><td>)</td></tr>
<tr><td>Gross margin</td><td>41.5</td><td>%</td></tr>
<tr><td>Diluted earnings per share</td><td>$</td><td>2.50</td></tr></table>
<p>We repurchased shares for $75 million.</p></body></html>"""


def fact(end, val, accn, filed, start=None, form="10-K"):
    return {"end": end, "val": val, "accn": accn, "fy": 2024, "fp": "FY", "form": form, "filed": filed,
            **({"start": start} if start else {})}


def submissions(*rows):
    cols = {"accessionNumber": 0, "form": 1, "filingDate": 2, "reportDate": 3, "primaryDocument": 4, "items": 5}
    return {k: [r[i] for r in rows] for k, i in cols.items()}


class US:
    """가짜 Tavily·SEC·웹 서버. 기준일 조건을 일부러 무시한다: 코드가 걸러야 한다."""

    def __init__(self, log=None):
        self.requests, self.results, self.pages = [], [], {}
        self.dns = {}
        self.log = log or BlockLog()
        self.blocklist = Blocklist()
        self.fetcher = {}
        sales = [fact("2023-12-30", 1000, K23, "2024-02-20", "2023-01-01"), fact("2023-12-30", 990, K24, "2025-02-20", "2023-01-01"),
                 fact("2024-12-28", 1250, K24, "2025-02-20", "2023-12-31"),
                 fact("2024-03-30", 300, Q1, "2024-05-01", "2023-12-31", "10-Q"),
                 fact("2024-12-28", 7777, LATE, "2025-04-20", "2023-12-31", "10-K/A")]
        self.json = {
            "/files/company_tickers.json": {"0": {"cik_str": 12345, "ticker": "ACME", "title": "Acme Corp"},
                                            "1": {"cik_str": 777, "ticker": "BB-A", "title": "Bolt Brothers Inc"},
                                            "2": {"cik_str": 777, "ticker": "BB-B", "title": "Bolt Brothers Inc"}},
            "/submissions/CIK0000012345.json": {"cik": "12345", "name": "Acme Corp", "filings": {
                "recent": submissions((LATE, "10-K/A", "2025-04-20", "2024-12-28", "late.htm", ""),
                                      (K24, "10-K", "2025-02-20", "2024-12-28", "acme-20241228.htm", "")),
                "files": [{"name": "CIK0000012345-submissions-001.json", "filingCount": 2, "filingFrom": "2010-01-01",
                           "filingTo": "2024-05-01"}]}},
            "/submissions/CIK0000012345-submissions-001.json": submissions(
                (Q1, "10-Q", "2024-05-01", "2024-03-30", "q1.htm", ""), (K23, "10-K", "2024-02-20", "2023-12-30", "k23.htm", "")),
            "/api/xbrl/companyfacts/CIK0000012345.json": {"cik": 12345, "entityName": "Acme Corp", "facts": {"us-gaap": {
                "Revenues": {"label": "Revenues", "units": {"USD": sales}},
                "InventoryNet": {"label": "Inventory, Net", "units": {"USD": [
                    fact("2024-12-28", 80, K24, "2025-02-20"), fact("2024-03-30", 70, Q1, "2024-05-01", form="10-Q")]}},
                "EarningsPerShareDiluted": {"label": "EPS", "units": {"USD/shares": [
                    fact("2024-12-28", 2.5, K24, "2025-02-20", "2023-12-31")]}}}}},
            "/LATEST/search-index": {"hits": {"hits": [
                {"_id": f"{a}:{d}", "_source": {"ciks": ["0000012345"], "display_names": ["Acme Corp  (ACME)"],
                                                "file_date": f, "form": "8-K", "file_type": "EX-99.1"}}
                for a, d, f in (("0000012345-25-000011", "ex991.htm", "2025-03-01"), (LATE, "late.htm", "2025-04-20"))]}},
            f"/Archives/edgar/data/12345/{K24.replace('-', '')}/index.json": {"directory": {"item": [
                {"name": n, "size": "10"} for n in ("acme-20241228.htm", "ex21.htm", "R1.htm", "logo.jpg")]}},
        }

    def sec(self, req):
        self.requests.append(req)
        if (hit := self.json.get(req.url.path)) is not None:
            return httpx.Response(200, json=hit)
        if req.url.path.endswith("acme-20241228.htm"):
            return httpx.Response(200, text=TEN_K)
        return httpx.Response(404)

    def tavily(self, req):
        self.requests.append(req)
        return httpx.Response(200, json={"query": "q", "results": self.results, "usage": {"credits": 1}})

    def web(self, req):
        self.requests.append(req)
        hit = self.pages.get(f"{req.url.scheme}://{req.headers['host']}{req.url.path}")
        return hit(req) if callable(hit) else hit or httpx.Response(404)

    def toolset(self):
        return USToolset(SecClient(CONTACT, transport=httpx.MockTransport(self.sec), interval=0, sleep=lambda _: None),
                         TavilyClient(KEY, transport=httpx.MockTransport(self.tavily), sleep=lambda _: None),
                         PageFetcher(transport=httpx.MockTransport(self.web),
                                     resolve=lambda host, port: self.dns.get(host, ["93.184.216.34"]), **self.fetcher),
                         self.blocklist, self.log)


def html(body="<p>Acme opened a plant.</p>", head="", **kw):
    return httpx.Response(200, html=f"<html><head><title>News</title>{head}</head><body>{body}</body></html>", **kw)


def dated(day, kind="article:published_time"):
    return f'<meta property="{kind}" content="{day}T10:00:00Z">'


@pytest.fixture
def ask(tmp_path):
    """도구를 차례로 부르고 (오류 여부, 결과) 목록과 조사 결과를 돌려준다."""
    def _ask(world, *calls, report=None, as_of=AS_OF):
        script = Script(*[use(tool(name, f"t{i}", **args)) for i, (name, args) in enumerate(calls)], say("메모"), report=report)
        deps = Deps(llm=LLM(tmp_path / "cache", tmp_path / "calls.jsonl", _client=script), toolset=world.toolset(),
                    clock=Clock(), sleep=lambda _: None)
        r = research("How did sales change?", ACME, as_of, deps=deps)
        return [(err, c if err else json.loads(c)) for err, c in script.tool_results()], r
    return _ask


def page(url, **kw):
    return "read_web_page", {"url": url, **kw}


def calc(operation, *inputs):
    return "calculate", {"operation": operation, "inputs": list(inputs)}


# --- 전체 흐름과 기준일 ---

def test_one_question_is_answered_with_sec_numbers_and_shared_calculator(ask):
    report = {**REPORT, "conclusion": sentence("매출이 26.26% 늘었다", ids=("E2",)), "news_regulation": [], "business_impact": [],
              "filings_finance": [sentence("매출은 1,250달러", ids=("E1",)), sentence("매출은 1,300달러", ids=("E1",))]}
    out, r = ask(US(), ("get_sec_financials", {"concepts": "매출액"}),
                 calc("증감률", {"evidence_id": "E1", "key": "2023-12-30 12개월"}, {"evidence_id": "E1", "key": "2024-12-28 12개월"}),
                 report=report)
    assert r.report.conclusion.text == "매출이 26.26% 늘었다"
    assert [s.text for s in r.report.filings_finance] == ["매출은 1,250달러"]
    assert out[1][1]["result"] == "26.26%"
    assert r.evidence[0].url.startswith("https://www.sec.gov/Archives/edgar/data/12345/000001234525000010/")


def test_as_of_cannot_pass_the_research_cutoff(ask):
    with pytest.raises(ValueError, match="2025-04-07"):
        ask(US(), as_of=date(2025, 4, 8))


def test_search_drops_late_results_and_marks_undated_ones(ask):
    w = US()
    w.results = [{"title": "Old", "url": "https://n.example.com/a", "content": "x", "published_date": "Mon, 07 Apr 2025 17:00:00 GMT"},
                 {"title": "Late", "url": "https://n.example.com/b", "content": "x", "published_date": "Tue, 08 Apr 2025 01:00:00 GMT"},
                 {"title": "Late url", "url": "https://n.example.com/2025/05/01/c", "content": "x"},
                 {"title": "Unknown", "url": "https://n.example.com/d", "content": "x"}]
    [(_, out)], r = ask(w, ("web_search", {"query": "acme", "date_to": "2026-01-01"}))
    assert [x["title"] for x in out["results"]] == ["Old", "Unknown"] and out["results"][1]["date"] == "확인 안 됨"
    assert [(e.date, e.title) for e in r.evidence] == [("2025-04-07", "Old"), ("", "[날짜 확인 안 됨] Unknown")]
    sent = json.loads(w.requests[0].content)
    assert sent["end_date"] == "2025-04-07" and w.requests[0].headers["authorization"] == f"Bearer {KEY}"
    assert [x["url"][-1] for x in w.log.rows] == ["b", "c"]
    assert "날짜 확인 안 됨" in cli.render(r)


@pytest.mark.parametrize("head, headers, shown", [
    (dated("2025-04-01"), {}, "2025-04-01"),
    (dated("2025-04-08"), {}, None),
    (dated("2025-04-01") + dated("2025-06-01", "article:modified_time"), {}, None),
    ('<script type="application/ld+json">{"@graph":[{"datePublished":"2025-05-02"}]}</script>', {}, None),
    ("", {}, "확인 안 됨"),
    ("", {"last-modified": "Tue, 01 Apr 2025 00:00:00 GMT"}, "2025-04-01"),
    ("", {"last-modified": "Fri, 19 Dec 2026 00:00:00 GMT"}, "확인 안 됨"),
])
def test_page_dates(ask, head, headers, shown):
    w = US()
    w.pages["https://n.example.com/a"] = html(head=head, headers=headers)
    [(err, out)], r = ask(w, page("https://n.example.com/a"))
    assert err is (shown is None)
    if err:
        assert "기준일" in out and r.evidence == [] and w.log.rows[0]["where"] == "본문"
    else:
        assert out["date"] == shown and "Acme opened a plant." in out["text"]
        assert r.evidence[0].title.startswith("[날짜 확인 안 됨]") is (shown == "확인 안 됨")


# --- 벤치마크와 정답 차단 ---

BLOCKED = ["https://github.com/vals-ai/finance-agent", "https://raw.githubusercontent.com/vals-ai/finance-agent/main/data/public.csv",
           "https://cdn.jsdelivr.net/gh/vals-ai/finance-agent@main/data/public.csv", "https://github.com/someone/renamed-copy",
           "https://huggingface.co/datasets/vals-ai/x", "https://www.vals.ai/benchmarks/finance_agent", "https://vals.ai./x",
           "https://github.com/ybkim95/agent-scaling", "https://mirror.example.com/Happ11quokka/StockNewsEstimator",
           "https://web.archive.org/web/2025/https://www.vals.ai/", "https://proxy.example.com/?u=https%253A%252F%252Fvals%252Eai%252Fx",
           "https://archive.ph/AbCdE"]


@pytest.mark.parametrize("url", BLOCKED)
def test_benchmark_sources_are_blocked_everywhere_and_logged(ask, url):
    w = US()
    w.results = [{"title": "T", "url": url, "content": "c", "published_date": "2025-01-01"}]
    w.pages["https://short.example.com/x"] = httpx.Response(302, headers={"location": url})
    out, r = ask(w, ("web_search", {"query": "q"}), page(url), page("https://short.example.com/x"))
    assert out[0][1]["results"] == [] and out[1][0] and out[2][0] and r.evidence == []
    assert [x["where"] for x in w.log.rows] == ["검색 결과", "요청 주소", "이동한 주소"]
    assert "vals" not in out[1][1].lower()  # 모델에게 무엇을 막는지 알리지 않는다
    assert {q.headers["host"] for q in w.requests} <= {"api.tavily.com", "short.example.com"}


def test_copied_answers_are_blocked_by_content(ask, tmp_path):
    w = US(BlockLog(tmp_path / "research" / "blocked.jsonl"))
    w.blocklist = Blocklist(("What was Acme's  secret question?",))
    w.pages["https://a.example.com/"] = html("<p>From the Finance Agent Benchmark</p>")
    w.pages["https://b.example.com/"] = html("<p>Q: what was <b>acme's</b> secret question?</p>")
    w.results = [{"title": "Vals AI leaderboard", "url": "https://c.example.com/", "content": "c"}]
    out, r = ask(w, page("https://a.example.com/"), page("https://b.example.com/"), ("web_search", {"query": "q"}))
    assert out[0][0] and out[1][0] and out[2][1]["shown"] == 0 and r.evidence == []
    rows = [json.loads(x) for x in (tmp_path / "research" / "blocked.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 3 and rows[0]["as_of"] == "2025-04-07" and rows[0]["tool"] == "read_web_page"


# --- 주소 검사, 크기, 시간 ---

@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://a.example.com/", "http://127.0.0.1/", "http://2130706433/", "http://[::1]/",
                                 "http://localhost/", "http://a.example.com:8080/", "https://a.example.com:80/",
                                 "http://u:p@a.example.com/", "http://0x7f.1/", "http://", "not a url"])
def test_unsafe_urls_are_refused_before_any_request(ask, url):
    w = US()
    w.pages["https://ok.example.com/"] = httpx.Response(302, headers={"location": url})
    out, _ = ask(w, page(url))
    assert out[0][0] and w.requests == []
    if "://" in url and url != "http://":
        out, _ = ask(w, page("https://ok.example.com/"))
        assert out[0][0] and len(w.requests) == 1  # 이동한 주소도 검사한다


@pytest.mark.parametrize("ip", ["10.0.0.5", "169.254.169.254", "127.0.0.1", "100.64.0.1", "0.0.0.0", "224.0.0.1", "::1", "fe80::1",
                                "fe80::1%en0", "fd00::1", "::ffff:10.0.0.5", "64:ff9b::a00:5", "2002:a00:5::1"])
def test_private_addresses_are_refused_on_every_hop(ask, ip):
    assert not is_public(ip)
    w = US()
    w.dns = {"in.example.com": ["93.184.216.34", ip]}  # 하나라도 내부망이면
    w.pages["https://out.example.com/"] = httpx.Response(301, headers={"location": "http://in.example.com/admin"})
    out, _ = ask(w, page("http://in.example.com/admin"), page("https://out.example.com/"))
    assert out[0][0] and out[1][0] and [q.headers["host"] for q in w.requests] == ["out.example.com"]
    assert len(w.log.rows) == 2


def test_connects_to_the_checked_address_without_env_proxy(ask, monkeypatch):
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "https_proxy"):
        monkeypatch.setenv(k, "http://127.0.0.1:9")
    w = US()
    w.pages["https://n.example.com/a"] = html()
    [(err, _)], _ = ask(w, page("https://n.example.com/a"))
    req, = w.requests
    assert not err and req.url.host == "93.184.216.34"
    assert req.headers["host"] == "n.example.com" and req.extensions["sni_hostname"] == "n.example.com"
    assert "cookie" not in req.headers and "authorization" not in req.headers and CONTACT not in req.headers["user-agent"]


def test_size_time_type_and_redirect_limits(ask):
    def drip(_):
        def body():
            for _ in range(50):
                time.sleep(0.05)
                yield b"<p>x</p>"
        return httpx.Response(200, headers={"content-type": "text/html"}, content=body())

    def chunks(_):  # 길이를 알리지 않고 보낸다
        return httpx.Response(200, headers={"content-type": "text/html"}, content=(b"x" * 1000 for _ in range(50)))

    w = US()
    w.fetcher = {"max_bytes": 20_000, "max_seconds": 0.5}
    w.pages = {"https://a.example.com/declared": html("x" * 30_000), "https://a.example.com/stream": chunks,
               "https://a.example.com/bomb": lambda _: httpx.Response(200, content=gzip.compress(b"x" * 1_000_000),
                                                                       headers={"content-type": "text/html", "content-encoding": "gzip"}),
               "https://a.example.com/slow": drip,
               "https://a.example.com/pdf": lambda _: httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF"),
               "https://a.example.com/loop": lambda _: httpx.Response(302, headers={"location": "/loop"})}
    began = time.monotonic()
    out, r = ask(w, *[page(u) for u in w.pages])
    assert all(err for err, _ in out) and r.evidence == []
    assert [("너무 큽니다" in m, "0.5초" in m) for _, m in out[:4]] == [(True, False)] * 3 + [(False, True)]
    assert "application/pdf" in out[4][1] and "5번 넘게" in out[5][1]
    assert time.monotonic() - began < 3


def test_stalled_name_lookup_is_cut_off():
    fetcher = PageFetcher(resolve=lambda h, p: time.sleep(5), max_seconds=0.1)
    began = time.monotonic()
    with pytest.raises(Exception, match="0.1초"):
        fetcher.fetch("https://a.example.com/", lambda *_: None)
    assert time.monotonic() - began < 3


def test_sec_pages_are_sent_to_the_sec_tools(ask):
    w = US()
    out, _ = ask(w, page("https://www.sec.gov/Archives/edgar/data/12345/000001234525000010/acme-20241228.htm"))
    assert out[0][0] and f'accession_no="{K24}"' in out[0][1] and w.requests == []


# --- SEC 공시 ---

def test_filings_after_as_of_are_neither_listed_nor_read(ask):
    w = US()
    out, r = ask(w, ("list_sec_filings", {"forms": "10-K, 10-Q", "date_to": "2025-12-31"}), ("search_sec_filings", {"query": "plant"}),
                 ("read_sec_filing", {"accession_no": LATE, "company": "ACME"}), ("read_sec_filing", {"accession_no": LATE}))
    assert [f["accession_no"] for f in out[0][1]["filings"]] == [K24, Q1, K23]  # 오래된 묶음까지
    assert [f["document"] for f in out[1][1]["filings"]] == ["ex991.htm"]
    assert out[2][0] and out[3][0] and LATE not in json.dumps([e.url + e.source_id for e in r.evidence])
    search = next(q for q in w.requests if q.url.path == "/LATEST/search-index")
    assert search.url.params["enddt"] == "2025-04-07"
    assert all(q.headers["user-agent"] == CONTACT for q in w.requests)


def test_filing_tables_keep_their_scale_for_calculation_and_checks(ask):
    cite = {"evidence_id": "E2", "quote": "Net sales | $1,250.0 | $1,000.0"}
    report = {**REPORT, "conclusion": sentence("매출 12억 5,000만 달러", ids=("E2",)), "news_regulation": [], "business_impact": [],
              "filings_finance": [sentence("매출 1,250달러, 증가액은 125만 달러", ids=("E2",))]}
    out, r = ask(US(), ("read_sec_filing", {"accession_no": K24, "keyword": "NET  sales"}),
                 calc("빼기", {**cite, "number": "$1,250.0", "unit": "백만달러"}, {**cite, "number": "$1,000.0", "unit": "백만달러"}),
                 calc("빼기", {**cite, "number": "$1,250.0"}, {**cite, "number": "$1,000.0"}),
                 ("list_sec_documents", {"accession_no": K24}), ("read_sec_filing", {"accession_no": K24, "document": "../x.htm"}),
                 report=report)
    text = out[0][1]["text"]
    assert "Other loss | ($12.5)" in text and "Gross margin | 41.5%" in text and "999" not in text
    assert out[1][1]["result"] == "250,000,000달러"
    assert out[2][0] and "단위가 여럿" in out[2][1]
    assert [d["name"] for d in out[3][1]["documents"]] == ["acme-20241228.htm", "ex21.htm"]
    assert out[4][0]
    assert r.report.conclusion.text.startswith("매출 12억") and r.report.filings_finance == []


def test_company_lookup(ask):
    out, _ = ask(US(), ("find_sec_company", {"query": "bolt brothers"}), ("list_sec_filings", {"company": "ZZZZ"}),
                 ("find_sec_company", {"query": "bb.a"}))
    assert [c["cik"] for c in out[0][1]["companies"]] == [777, 777] and out[1][0] and out[2][1]["total"] == 1


# --- SEC 수치 ---

def test_facts_use_the_latest_value_filed_by_as_of(ask):
    out, r = ask(US(), ("get_sec_financials", {"concepts": "revenue, InventoryNet, EPS"}),
                 ("get_sec_financials", {"concepts": "revenue, InventoryNet", "period": "분기"}),
                 ("get_sec_financials", {"concepts": "invent"}))
    sales, stock, eps = out[0][1]["concepts"]
    (new, old), = [f["values"] for f in sales["filings"]]
    assert (new["amount"], old["amount"]) == ("1250", "990") and "앞서 2024-02-20 10-K 에는 1,000달러" in old["text"]
    assert [v["key"] for f in stock["filings"] for v in f["values"]] == ["2024-12-28 시점"]
    assert eps["filings"][0]["values"][0]["unit"] == "달러/주"
    v = r.evidence[0].values[0]
    assert (v.unit, v.year, v.quarter, v.span) == ("달러", 2024, 4, "12개월") and r.evidence[0].date == "2025-02-20"
    assert [v["key"] for c in out[1][1]["concepts"] for f in c["filings"] for v in f["values"]] == [
        "2024-03-30 3개월", "2024-12-28 시점", "2024-03-30 시점"]
    assert out[2][0] and "InventoryNet" in out[2][1]
    assert "7777" not in json.dumps(out)


# --- 설정이 없을 때 ---

@pytest.mark.parametrize("contact", [None, "", "  ", "only-a-name", "admin@example.test", "이름 admin@example.test", "A b@c.test\nX: y"])
def test_sec_client_never_runs_without_a_contact(contact):
    with pytest.raises(ValueError, match="XCHECK_SEC_CONTACT"):
        SecClient(contact)


def test_cli_stops_and_says_what_is_missing(monkeypatch, capsys):
    from xcheck.cli import main
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.delenv("XCHECK_SEC_CONTACT", raising=False)
    args = ["research", "--sources", "us", "--company", "ACME"]
    assert main(args) == 0
    shown = capsys.readouterr().out
    assert "2025-04-07" in shown and "TAVILY_API_KEY" in shown and "XCHECK_SEC_CONTACT" in shown
    with pytest.raises(SystemExit, match="TAVILY_API_KEY"):
        main([*args, "--send"])
    monkeypatch.setenv("TAVILY_API_KEY", KEY)
    with pytest.raises(SystemExit, match="임의로 채우지 않습니다"):
        main([*args, "--send"])
    assert main([*args, "--as-of", "2025-04-08"]) == 2


def test_cli_answers_one_us_question(monkeypatch, capsys, tmp_path):
    from xcheck.cli import main
    script = Script(use(tool("get_sec_financials", concepts="매출액")), say("메모"))
    monkeypatch.setattr(us, "make_deps", lambda: Deps(
        llm=LLM(tmp_path / "c", tmp_path / "l.jsonl", _client=script), toolset=US().toolset(), clock=Clock()))
    assert main(["research", "--sources", "us", "--company", "acme", "--question", "Sales?", "--send"]) == 0
    shown = capsys.readouterr().out
    assert "Acme Corp 종합 분석" in shown and "기준일: 2025-04-07" in shown and "SEC 재무 수치" in shown


def test_tavily_failure_is_reported_without_the_key(ask):
    w = US()
    w.tavily = lambda req: httpx.Response(432, json={"detail": {"error": KEY}})
    [(err, msg)], _ = ask(w, ("web_search", {"query": "q"}))
    assert err and "한도 초과" in msg and KEY not in msg


# --- 영문 표의 단위 ---

@pytest.mark.parametrize("text, number, units", [
    ("(in thousands)\nSales | $5,000 | 4,000", "4,000", [("달러", 1000)]),
    ("(in thousands)\nSales | 5,000 | 4,000", "4,000", []),  # 통화를 모른다
    ("Dollars in billions\nSales | 5.5", "5.5", [("달러", 10**9)]),
    ("(In millions, except per share and share amounts)\nShares | $9 | 4,000", "4,000", [("달러", 10**6), ("달러/주", 1), ("주", 1)]),
    ("(in millions, except per share data)\nA | $9 | 4,000", "4,000", [("달러", 10**6), ("달러/주", 1), ("주", 10**6)]),
    ("(in millions)\nSales | $5\n[표 끝]\nPrice | $7", "$7", [("달러", 1)]),
    ("(in millions)\nDividend | $0.25 per share", "$0.25", [("달러/주", 1)]),
    ("(in millions of euros)\nSales | 5,000", "5,000", [("유로", 10**6)]),
    ("Margin rose 2.5 percentage points", "2.5 percentage points", [("%p", 1)]),
    ("We sold 1.5 million shares", "1.5 million shares", [("주", 1)]),
])
def test_english_units(text, number, units):
    hit = next(n for n in find_numbers(text) if n.text == number)
    assert [(u, int(k)) for u, k in hit.units] == units


def test_unclosed_and_nested_html_still_reads():
    doc = parse_html("<table><tr><td><table><tr><td>A<td>1<tr><td>B<td>2</table><p>tail <td>x" + "<div>" * 2000)
    assert "A | 1\nB | 2" in doc.text


def test_declarations_comments_and_broken_tags_do_not_break_or_stall_reading():
    doc = parse_html("<!DOCTYPE html><![if !IE]><p>Sales <!-- x > y -->rose 5 < 6</p><![endif]><?xml x?><p>End</p>")
    assert doc.text == "Sales rose 5 < 6\nEnd"
    began = time.monotonic()
    for bad in ("<a ", "<a b='", "<!--", "<![", "</a ", "<a b='>", "<table><tr><td>", "<!-- --"):
        parse_html(bad * 50_000)
    assert time.monotonic() - began < 20


# --- 세 역할(티켓 05)과 함께 ---

class USTeam(Team):
    """담당을 도구가 아니라 과제 글로 가린다(미국판은 역할끼리 도구가 겹친다)."""

    @staticmethod
    def who(kw):
        if "tools" not in kw:
            return Team.who(kw)
        return next(r for r in ROLES.values() if f"'{r}' 담당입니다" in kw["messages"][0]["content"])

    def usage(self, who, kw):  # 계획에 비용이 크게 든 경우(거절된 시도 + fallback)
        return {**super().usage(who, kw), "input_tokens": realistic_tokens(kw),
                "output_tokens": 2 * kw["max_tokens"] if who == "계획" else 100}


def test_us_tools_work_with_three_overlapping_specialists(tmp_path):
    gate = threading.Barrier(3, timeout=10)  # 셋의 첫 호출이 함께 떠 있지 않으면 깨진다

    def first(name):
        def turn():
            gate.wait()
            return say(f"{name} 메모")
        return turn

    news, filings, business = ROLES.values()
    script = USTeam(news=[first(news)], filings=[first(filings)], business=[first(business)])
    toolset = US().toolset()
    r = research("How did sales change?", ACME, AS_OF, "centralized",
                 deps=Deps(LLM(tmp_path / "cache", tmp_path / "calls.jsonl", _client=script), toolset, Clock(), lambda _: None))

    assert r.error is None and [(f.agent, f.text) for f in r.findings] == [(x, f"{x} 메모") for x in ROLES.values()]
    assert not gate.broken and all(not t for t in script.turns.values())  # 대본을 모두 썼다
    names = {role: {t["name"] for t in script.of(role)[0]["tools"]} for role in ROLES.values()}
    assert "get_sec_financials" in names["공시·재무"] and "web_search" not in names["공시·재무"]
    assert all({"search_sec_filings", "read_sec_filing", "calculate"} <= n for n in names.values())
    assert {"web_search", "read_web_page"} <= names["뉴스·규제"] & names["사업 영향"]


# --- 리뷰에서 나온 날짜, 중계 주소, 스크립트, 첨부 (티켓 13 코멘트) ---

@pytest.mark.parametrize("text, day", [
    ("April 9, 2025", "2025-04-09"), ("Apr. 9th 2025", "2025-04-09"), ("9 April 2025", "2025-04-09"), ("09-Apr-2025", "2025-04-09"),
    ("Wed, 09 Apr 2025 10:00:00 GMT", "2025-04-09"), ("Wed Apr 09 2025 10:00:00 GMT+0000 (UTC)", "2025-04-09"),
    ("2025-4-9", "2025-04-09"), ("2025.4.9.", "2025-04-09"), ("2025년 4월 9일", "2025-04-09"), ("20250409", "2025-04-09"),
    ("20250409101500", "2025-04-09"), ("2025-04-09T01:00Z", "2025-04-09"), ("2025-04-09 10:00", "2025-04-09"),
    ("1744156800", "2025-04-09"), ("1712102400", "2024-04-03"), ("1744156800000", "2025-04-09"), (1744156800, "2025-04-09"),
    ("04/09/2025", "2025-09-04"), ("04/03/2025", "2025-04-03"), ("25/12/2024", "2024-12-25"),  # 순서가 애매하면 늦은 쪽
    ("04/09/25", "2025-09-04"), ("12/25/24", "2024-12-25"), ("25/04/09", "2025-04-09"),
    ("9-Apr-25", "2025-04-09"), ("2025 Apr 9", "2025-04-09"), ("2025-Apr-09", "2025-04-09"), ("April 09,2025", "2025-04-09"),
    ("Wed Apr 09 10:00:00 EDT 2025", "2025-04-09"), ("Wed Apr  9 10:00:00 2025", "2025-04-09"), ("Apr 9 2025 10:30AM", "2025-04-09"),
    ("2025-04", "2025-04-30"), ("April 2025", "2025-04-30"), ("2024-02", "2024-02-29"),  # 그달 마지막 날로 본다
    ("yesterday", None), ("2025", None), ("2025-13-45", None), ("12345", None), ("", None), (None, None),
    ("0001-01-01T00:00:00Z", None), ("1970-01-01", None),
])
def test_dates_are_read_in_common_forms(text, day):
    found = parse_day(text)
    assert (found and found.isoformat()) == day


@pytest.mark.parametrize("head, shown", [
    ('<meta name="date" content="April 1, 2025">', "2025-04-01"),
    ('<meta name="date" content="April 9, 2025">', None),
    ('<meta name="date" content="1744156800">', None),
    ('<meta name="date" content="03/04/2025">', "2025-04-03"),
    ('<meta name="date" content="04/09/2025">', None),            # 4월 9일이거나 9월 4일
    ('<meta name="date" content="05/04/2025">', None),            # 4월 5일이면 되지만 5월 4일일 수도 있다
    ('<meta name="date" content="2 days ago">', None),            # 날짜가 적혀 있는데 읽지 못함
    ('<meta name="date" content="2025-04">', None), ('<meta name="date" content="March 2025">', "2025-03-31"),
    *[(f'<meta name="date" content="{x}">', "확인 안 됨") for x in ("", "null", "N/A", "{{date}}", "0", "John Smith", "2025", "1970-01-01")],
    (dated("2025-04-01") + '<meta name="revised" content="John Smith"><meta name="lastmod" content="2025">', "2025-04-01"),
    (dated("2025-04-01") + '<meta name="lastmod" content="April 9, 2025">', None),
])
def test_unreadable_or_ambiguous_dates_do_not_pass(ask, head, shown):
    w = US()
    w.pages["https://n.example.com/a"] = html(head=head)
    [(err, out)], r = ask(w, page("https://n.example.com/a"))
    assert err is (shown is None)
    if err:
        assert r.evidence == [] and w.log.rows[0]["where"] == "본문"
    else:
        assert out["date"] == shown


def test_search_result_with_an_unreadable_date_is_dropped(ask):
    w = US()
    w.results = [{"title": t, "url": f"https://n.example.com/{t}", "content": "x", "published_date": d}
                 for t, d in (("A", "3 hours ago"), ("B", "null"), ("C", None))]
    [(_, out)], _ = ask(w, ("web_search", {"query": "acme"}))
    assert [x["title"] for x in out["results"]] == ["B", "C"] and "날짜" in w.log.rows[0]["reason"]


@pytest.mark.parametrize("url, blocked", [
    ("https://web.archive.org/web/2025/https://github.com/foo/copy/blob/main/public.csv", True),
    ("https://web.archive.org/web/2025/https:/github.com/foo/copy", True),
    ("https://r.jina.ai/https://huggingface.co/datasets/foo/bar", True),
    ("https://r.jina.ai/raw.githubusercontent.com/foo/bar/main/x.csv", True),
    ("https://proxy.example.com/?u=https%253A%252F%252Fgithub.com%252Ffoo", True),
    ("https://github-com.translate.goog/foo/bar", True),
    ("https://raw-githubusercontent-com.translate.goog/foo/bar", True),
    ("https://web.archive.org/web/2025/https://archive.ph/AbCdE", True),
    ("https://web.archive.org/web/2025/https://www.reuters.com/x", False),
    ("https://www-reuters-com.translate.goog/x", False),
    ("https://n.example.com/2025/01/02/microsoft-github.com-deal", False),
    ("https://n.example.com/a?utm_source=github.com", False),
    ("https://n.example.com/notgithub.com/x", False),
])
def test_code_hosts_inside_relay_addresses_are_blocked(url, blocked):
    assert bool(Blocklist().url(url, url.split("/")[2])) is blocked


def test_comment_marks_inside_scripts_do_not_swallow_the_article():
    ld = '<script type="application/ld+json">{"note": "<!-- x", "datePublished": "2025-03-01"}</script>'
    doc = parse_html(f'<script>s="<!--";</script><style>/* <!-- */</style>{ld}<p>article text</p><!-- <script> --><p>tail</p>')
    assert doc.text == "article text\ntail" and [d.isoformat() for d in doc.published] == ["2025-03-01"]
    assert parse_html('<script src="a.js"/><p>body</p>').text == "body"
    began = time.monotonic()
    for bad in ("<script ", "<script>", "<script>x</script>", "<style><!--"):
        parse_html(bad * 50_000)
    assert time.monotonic() - began < 10


@pytest.mark.parametrize("call", ["read_sec_filing", "list_sec_documents"])
def test_attachment_found_by_search_is_not_taken_for_the_main_document(ask, call):
    """전문 검색에서만 본 공시도 본문은 공시 목록에서 찾는다."""
    w = US()
    w.json["/LATEST/search-index"]["hits"]["hits"] = [{"_id": f"{K24}:ex21.htm", "_source": {
        "ciks": ["0000012345"], "display_names": ["Acme Corp"], "file_date": "2025-02-20", "form": "10-K", "file_type": "EX-21"}}]
    out, _ = ask(w, ("search_sec_filings", {"query": "plant"}), (call, {"accession_no": K24}),
                 ("read_sec_filing", {"accession_no": K24, "document": "ex21.htm"}))
    assert out[0][1]["filings"][0]["document"] == "ex21.htm"
    assert out[1][1]["document" if call == "read_sec_filing" else "main_document"] == "acme-20241228.htm"
    assert out[2][0] and any(q.url.path.endswith("/ex21.htm") for q in w.requests)  # 이름을 주면 그 첨부를 연다


def test_main_document_is_unknown_when_the_filing_is_not_in_the_list(ask):
    w, other = US(), "0000012345-25-000011"
    out, _ = ask(w, ("search_sec_filings", {"query": "plant"}), ("read_sec_filing", {"accession_no": other}))
    assert out[1][0] and "list_sec_documents" in out[1][1]

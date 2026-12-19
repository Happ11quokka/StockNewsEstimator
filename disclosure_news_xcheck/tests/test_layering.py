"""계층: OpenDART 수집(xcheck.dart_api)과 종합 분석(xcheck.research)은 웹(xcheck.web)을 import 하지 않는다."""
import subprocess
import sys

import pytest


DART_API = "xcheck.dart_api, xcheck.dart_api.corp_codes, xcheck.dart_api.sync, xcheck.dart_api.client"
RESEARCH = ", ".join(f"xcheck.research{m}" for m in ("", ".agent", ".blocklist", ".budget", ".business_report", ".calculator", ".centralized", ".check", ".cli", ".core", ".dart_text",
                                                     ".engine_tool", ".financials", ".html_text", ".korea", ".numbers", ".sec_client", ".sec_facts", ".sec_tools",
                                                     ".synthesis", ".tool_common", ".types", ".us", ".web_client", ".web_tools"))
VALUATION = ", ".join(f"xcheck.valuation.{m}" for m in ("baseline", "model", "news", "stages", "store"))
RESEARCH_EVAL = ", ".join(f"xcheck.research_eval.{m}" for m in ("cli", "runner", "results"))


@pytest.mark.parametrize("modules", [DART_API, RESEARCH + ", xcheck.company_search, xcheck.paths", VALUATION, RESEARCH_EVAL])
def test_does_not_import_web(modules):
    code = (f"import sys, {modules};"
            "bad = sorted(m for m in sys.modules if m.startswith('xcheck.web'));"
            "print(bad); sys.exit(1 if bad else 0)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

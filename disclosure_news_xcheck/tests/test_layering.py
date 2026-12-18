"""계층: OpenDART 수집(xcheck.dart_api)은 웹(xcheck.web)을 import 하지 않는다."""
import subprocess
import sys


def test_dart_api_does_not_import_web():
    code = ("import sys, xcheck.dart_api, xcheck.dart_api.corp_codes, xcheck.dart_api.sync, xcheck.dart_api.client;"
            "bad = sorted(m for m in sys.modules if m.startswith('xcheck.web'));"
            "print(bad); sys.exit(1 if bad else 0)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

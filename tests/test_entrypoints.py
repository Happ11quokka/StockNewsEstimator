"""진입점(CLI, HTTP API)은 verify 와 같은 결과를 낸다."""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from test_verify import CORRECTION, ORIGINAL, SAMSUNG_BIO
from xcheck.api import app
from xcheck.cli import main


def test_cli_and_api_return_the_same_verdicts(dart_db, tmp_path, capsys):
    article_file = tmp_path / "article.txt"
    article_file.write_text(SAMSUNG_BIO.text, encoding="utf-8")

    assert main(["verify", "--as-of", "2023-07-04", "--id", SAMSUNG_BIO.id,
                 "--stock-code", "207940", "--title", SAMSUNG_BIO.title, "--file", str(article_file)]) == 0
    cli_out = json.loads(capsys.readouterr().out)

    resp = TestClient(app).post("/verify", json={"article": SAMSUNG_BIO.model_dump(), "as_of": "2023-07-04"})
    assert resp.status_code == 200
    assert resp.json() == cli_out

    headline = next(v for v in cli_out["verdicts"] if "1조2000억" in v["claim"]["span"])
    assert headline["label"] == "정정 후 일치"
    assert sorted(e["rcept_no"] for e in headline["evidence"]) == sorted([ORIGINAL, CORRECTION])


def test_health_reports_model_ids_and_data_snapshot_date(dart_db):
    body = TestClient(app).get("/health").json()

    assert body["status"] == "ok"
    assert body["models"]["extract"] == "claude-sonnet-5-5"
    assert body["data_snapshot"] == "2023-07-31"

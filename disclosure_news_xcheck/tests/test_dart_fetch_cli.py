"""`xcheck dart-fetch` — 녹화 응답으로 명령 전체를 돌린다."""
from __future__ import annotations

import sqlite3

import pytest

from conftest import DART_FIXTURES
from xcheck import cli
from xcheck.dart_api import command


@pytest.fixture
def reference_db(tmp_path):
    path = tmp_path / "reference.sqlite"
    con = sqlite3.connect(path)
    con.executescript((DART_FIXTURES / "reference_db.sql").read_text(encoding="utf-8"))
    con.close()
    return path


@pytest.fixture(autouse=True)
def replay_client(monkeypatch, dart_client):
    monkeypatch.setattr(command, "make_client", lambda: dart_client)


def test_dart_fetch_prints_counts_by_month_and_type(tmp_path, capsys):
    rc = cli.main(["dart-fetch", "--start", "2026-06-20", "--end", "2026-11-13",
                   "--corp", "00126478", "--data-dir", str(tmp_path)])

    out = capsys.readouterr().out
    assert rc == 0
    assert "2026-07  2  1  0  3" in out
    assert "2026-10  1  0  0  1" in out
    assert "합계     7  3  0  10" in out
    assert (tmp_path / "dart_live.sqlite").exists()


def test_dart_fetch_compare_reports_match(tmp_path, capsys, reference_db):
    rc = cli.main(["dart-fetch", "--compare", "20260102800222", "20260108800480",
                   "20260316801038", "--db", str(reference_db), "--data-dir", str(tmp_path)])

    out = capsys.readouterr().out
    assert rc == 0
    assert "대조 3건: 불일치 0" in out

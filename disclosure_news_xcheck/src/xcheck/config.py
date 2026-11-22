"""경로·환경 설정. 대용량 원본 데이터는 git 밖에 있고 환경변수로 덮어쓸 수 있다.

ROOT = 이 서브프로젝트(disclosure_news_xcheck/). 뉴스 xlsx 는 같은 레포의 후속 감사 산출물(git LFS)을,
DART DB(3.2GB, 해커톤 DART Agent 산출물)는 레포 밖 경로를 `.env` 의 XCHECK_DART_DB 로 가리킨다.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

DART_DB = Path(os.environ.get(
    "XCHECK_DART_DB", ROOT / "data/dart.sqlite"))
NEWS_XLSX = Path(os.environ.get(
    "XCHECK_NEWS_XLSX",
    ROOT.parent / "followup_2025_lookahead_audit/output/merged_sentiment.xlsx"))
DATA_DIR = Path(os.environ.get("XCHECK_DATA_DIR", ROOT / "data"))

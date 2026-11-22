"""경로·환경 설정. 대용량 원본 데이터는 레포 밖에 있고 환경변수로 덮어쓸 수 있다."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

DART_DB = Path(os.environ.get(
    "XCHECK_DART_DB", ROOT / "mirae_ai_hackathon/pipeline/out/dart.sqlite"))
NEWS_XLSX = Path(os.environ.get(
    "XCHECK_NEWS_XLSX",
    ROOT / "StockNewsEstimator/followup_2025_lookahead_audit/output/merged_sentiment.xlsx"))
DATA_DIR = Path(os.environ.get("XCHECK_DATA_DIR", ROOT / "data"))

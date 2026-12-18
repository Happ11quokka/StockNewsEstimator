"""한국 시간(KST) 시계. 웹(xcheck.web)과 OpenDART 수집(xcheck.dart_api)이 같이 쓴다. 프로젝트 모듈은 import 하지 않는다.

dataset/ 과 news_api.py 에는 같은 KST 정의가 따로 있다 — 평가 경로라 그대로 둔다.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    return datetime.now(KST)

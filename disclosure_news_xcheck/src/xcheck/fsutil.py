"""파일 쓰기 조각. 웹(xcheck.web), OpenDART 수집(xcheck.dart_api), 종합 분석(xcheck.research)이 같이 쓴다."""
from __future__ import annotations

import threading
import uuid
from pathlib import Path

# 공시 DB(dart_2026.sqlite)에 쓰는 쪽(자동 갱신 update_dart, 기업 분석 sync_filings)이 같은 프로세스 안에서 함께 잡는다.
# 종합 분석의 대조 도구는 공시 DB 의 사본에 쓰지만, 받은 원문을 두는 폴더(dart_raw)를 함께 쓰므로 같이 잡는다.
FILINGS_DB_LOCK = threading.Lock()


def atomic_write_text(path: Path, text: str) -> None:
    """같은 폴더의 고유한 임시 파일에 쓰고 바꿔 넣는다. 동시에 쓰는 두 쪽이 서로의 임시 파일을 덮지 않는다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)

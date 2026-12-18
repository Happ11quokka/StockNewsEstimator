"""파일 쓰기 조각. 웹(xcheck.web)과 OpenDART 수집(xcheck.dart_api)이 같이 쓴다."""
from __future__ import annotations

import uuid
from pathlib import Path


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

"""검수 페이지: 표본 + (있으면) 지금까지의 결정을 담은 자체 완결 HTML 한 장.

외부 요청이 하나도 없다(스크립트·스타일·글꼴 전부 인라인). 로컬 서버(`xcheck audit serve`)로 열면
결정할 때마다 POST /save 로 DATA_DIR/audit/review.json 에 자동 저장한다. 파일로 직접 열면 브라우저
저장소에 두고 「결과 내보내기」 로 review.json 을 내려받는다.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .sample import LABELS

TAGS = ("반올림·단위", "정정 합산", "상대방 표기", "기간 계산", "전망·누적 구분", "근거 공시", "주장 추출", "기타")
_TEMPLATE = Path(__file__).with_name("page.html")


def sample_id(sample: dict) -> str:
    return hashlib.sha256("\n".join(it["id"] for it in sample["items"]).encode()).hexdigest()[:12]


def _json(obj) -> str:
    # <script> 안에 넣으므로 '<' 를 전부 이스케이프(</script>, <!-- 로 페이지가 깨지지 않게)
    return json.dumps(obj, ensure_ascii=False).replace("<", "\\u003c")


def render_page(sample: dict, review: dict | None = None) -> str:
    data = {"sample_id": sample_id(sample), "labels": list(LABELS), "tags": list(TAGS),
            "items": sample["items"], "review": review or {"decisions": {}}}
    return _TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/", _json(data))

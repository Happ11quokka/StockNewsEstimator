"""오류 문구, 저장한 상태, 로그에서 인증값을 가린다. OpenDART 는 인증키를 주소(crtfc_key)로 받으므로 주소가 든 글이면 가려야 한다."""
from __future__ import annotations

import logging
import os
import re

SECRET_ENV = ("DART_API_KEY", "NAVER_HUB_CLIENT_ID", "NAVER_HUB_CLIENT_SECRET", "ANTHROPIC_API_KEY", "TAVILY_API_KEY")
MIN_SECRET = 8  # 이보다 짧은 값은 보통 글자와 구별되지 않는다(테스트의 가짜 값)
# 뒤의 것은 앞이 잘린 주소. 따옴표와 역슬래시에서 멈춰 JSON 글에 그대로 써도 된다
_IN_URL = re.compile(r"""(crtfc_key(?:=|%3D))[^&\s'"\\]*|(\w*key=)[0-9a-f]{20,}""", re.I)


def redact(text: str) -> str:
    """주소의 인증키와, 환경 변수에 있는 인증값이 그대로 나온 곳을 *** 로 바꾼다. 글을 자르기 전에 부른다."""
    text = _IN_URL.sub(lambda m: (m[1] or m[2]) + "***", text)
    for name in SECRET_ENV:
        value = os.environ.get(name, "").strip()
        if len(value) >= MIN_SECRET:
            text = text.replace(value, "***")
    return text


class _Redacted(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = redact(record.getMessage()), ()
        return True


def redact_log(name: str) -> None:
    """이 이름의 로거가 남기는 글을 가린다(httpx 는 INFO 로 요청 주소를 남긴다). 여러 번 불러도 한 번만 건다."""
    logger = logging.getLogger(name)
    if not any(isinstance(f, _Redacted) for f in logger.filters):
        logger.addFilter(_Redacted())

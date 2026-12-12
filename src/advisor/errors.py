"""도메인 예외와 사용자용 오류 메시지 정제."""

from __future__ import annotations

import re
from typing import Any

_SCRUB_PATTERNS = (
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),  # 이메일 (EDGAR User-Agent)
    re.compile(r"(?i)(crtfc_key|api[_-]?key|token|secret)=[^\s&]+"),  # 쿼리 문자열 키
    re.compile(r"(/[\w.-]+){2,}"),  # 파일 경로
)
GENERIC_MESSAGE = "내부 오류가 발생했습니다. ADVISOR_DEBUG=1로 로컬 로그를 확인하세요."


class AdvisorError(Exception):
    code = "ADVISOR_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.user_message = message


class DataUnavailableError(AdvisorError):
    code = "DATA_UNAVAILABLE"


class InvalidInputError(AdvisorError):
    code = "INVALID_INPUT"


class ConfigError(AdvisorError):
    code = "CONFIG_ERROR"


def scrub(message: str) -> str:
    """메시지에서 이메일, 키, 경로를 제거한다."""
    cleaned = message
    for pattern in _SCRUB_PATTERNS:
        cleaned = pattern.sub("[redacted]", cleaned)
    return cleaned[:500]


def sanitize_error(error: BaseException) -> dict[str, Any]:
    """외부로 내보낼 오류 JSON. 예상하지 못한 예외는 내용을 숨긴다."""
    if isinstance(error, AdvisorError):
        return {"error": {"code": error.code, "message": scrub(error.user_message)}}
    return {"error": {"code": "INTERNAL_ERROR", "message": GENERIC_MESSAGE}}

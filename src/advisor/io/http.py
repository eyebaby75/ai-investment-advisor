"""외부 HTTP 호출: 재시도·속도 제한·오류 정제."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from advisor.errors import DataUnavailableError

RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = 1.0
TIMEOUT = httpx.Timeout(20.0)
Sleep = Callable[[float], None]


def get_response(
    client: httpx.Client,
    url: str,
    params: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    sleep: Sleep = time.sleep,
) -> httpx.Response:
    """429·5xx는 지수 백오프로 재시도한다. 오류 메시지에는 URL·쿼리를 넣지 않는다."""
    for attempt in range(MAX_ATTEMPTS):
        try:
            response = client.get(url, params=params, headers=headers, timeout=TIMEOUT)
        except httpx.HTTPError as exc:
            if attempt == MAX_ATTEMPTS - 1:
                raise DataUnavailableError("외부 데이터 서버에 연결하지 못했습니다") from exc
            sleep(BACKOFF_SECONDS * 2**attempt)
            continue
        if response.status_code not in RETRY_STATUS or attempt == MAX_ATTEMPTS - 1:
            break
        sleep(BACKOFF_SECONDS * 2**attempt)
    if response.status_code != 200:
        raise DataUnavailableError(f"외부 데이터 요청 실패 (HTTP {response.status_code})")
    return response


def get_json(
    client: httpx.Client,
    url: str,
    params: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    sleep: Sleep = time.sleep,
) -> Any:
    response = get_response(client, url, params, headers, sleep)
    try:
        return response.json()
    except ValueError as exc:
        raise DataUnavailableError("외부 데이터 응답 형식이 올바르지 않습니다") from exc


class RateLimiter:
    """요청 간 최소 간격을 지킨다 (SEC EDGAR: 초당 10회 이하)."""

    def __init__(
        self,
        min_interval: float,
        sleep: Sleep = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._interval, self._sleep, self._clock = min_interval, sleep, clock
        self._last = -min_interval

    def wait(self) -> None:
        gap = self._clock() - self._last
        if gap < self._interval:
            self._sleep(self._interval - gap)
        self._last = self._clock()

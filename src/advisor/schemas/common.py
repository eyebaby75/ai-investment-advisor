"""모든 스키마가 공유하는 기본 타입."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, StringConstraints

US_TICKER = r"[A-Z][A-Z0-9.\-]{0,9}"
KR_TICKER = r"\d{6}\.(?:KS|KQ)"
TICKER_PATTERN = rf"^(?:{KR_TICKER}|{US_TICKER})$"
_KR_RE = re.compile(rf"^{KR_TICKER}$")


def _normalise_ticker(value: object) -> object:
    return value.strip().upper() if isinstance(value, str) else value


Ticker = Annotated[
    str,
    BeforeValidator(_normalise_ticker),
    StringConstraints(pattern=TICKER_PATTERN),
]
Market = Literal["US", "KR"]
Status = Literal["pass", "warn", "fail", "unknown"]
Trend = Literal["up", "flat", "down", "unknown"]
Scenario = Literal["bull", "base", "bear"]
SCENARIOS: tuple[Scenario, ...] = ("bull", "base", "bear")
Criterion = Literal["outlook", "price", "risk", "chart", "account"]
CRITERIA: tuple[Criterion, ...] = ("outlook", "price", "risk", "chart", "account")
Decision = Literal["buy", "hold", "wait", "sell"]


class FrozenModel(BaseModel):
    """변경 불가, 알 수 없는 필드 거부."""

    model_config = ConfigDict(frozen=True, extra="forbid")


def market_of(ticker: str) -> Market:
    """티커 형식으로 상장 시장을 판별한다 (######.KS/KQ → KR)."""
    return "KR" if _KR_RE.match(ticker.upper()) else "US"

"""피어 멀티플 평균과 거시 지표 변화율 (순수 함수)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import fmean

from advisor.schemas.common import FrozenModel

BARS_3M = 63
BARS_1Y = 252


class MacroIndicator(FrozenModel):
    symbol: str
    label: str
    last: float
    change_3m_pct: float | None
    change_1y_pct: float | None


def average_multiple(values: Sequence[float | None]) -> tuple[float, int]:
    """양수이고 유한한 멀티플만 평균한다 (적자 기업의 음수 PER 제외)."""
    usable = [v for v in values if v is not None and math.isfinite(v) and v > 0]
    if not usable:
        raise ValueError("no usable peer multiples")
    return fmean(usable), len(usable)


def series_change(closes: Sequence[float], lookback: int) -> float | None:
    if len(closes) <= lookback or closes[-1 - lookback] <= 0:
        return None
    return (closes[-1] / closes[-1 - lookback] - 1) * 100


def macro_indicator(symbol: str, label: str, closes: Sequence[float]) -> MacroIndicator:
    if not closes:
        raise ValueError(f"no price history for {symbol}")
    return MacroIndicator(
        symbol=symbol,
        label=label,
        last=closes[-1],
        change_3m_pct=series_change(closes, BARS_3M),
        change_1y_pct=series_change(closes, BARS_1Y),
    )

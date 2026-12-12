"""가격 이력과 컨센서스 추정치."""

from __future__ import annotations

import itertools
from datetime import date
from typing import Annotated, Literal

from pydantic import Field, model_validator

from advisor.schemas.common import FrozenModel

NonNegative = Annotated[float, Field(ge=0)]


class PriceBar(FrozenModel):
    day: date
    open: NonNegative
    high: NonNegative
    low: NonNegative
    close: NonNegative
    volume: NonNegative

    @model_validator(mode="after")
    def _check_range(self) -> PriceBar:
        if self.high < self.low:
            raise ValueError("high must be >= low")
        return self


class PriceHistory(FrozenModel):
    bars: tuple[PriceBar, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_order(self) -> PriceHistory:
        days = [b.day for b in self.bars]
        if any(a >= b for a, b in itertools.pairwise(days)):
            raise ValueError("bars must be in ascending date order")
        return self

    @property
    def closes(self) -> tuple[float, ...]:
        return tuple(b.close for b in self.bars)

    @property
    def last_close(self) -> float:
        return self.bars[-1].close


class EstimateSet(FrozenModel):
    """컨센서스·가이던스. 값이 없으면 None (해당 점검 항목은 unknown)."""

    eps_trend: tuple[float, ...] = ()  # 다음 회계연도 EPS 추정치, 오래된 순
    last_surprise_pct: float | None = None  # 직전 분기 EPS 서프라이즈 (0.05 = +5%)
    guidance_vs_consensus_pct: float | None = None  # 다음 분기 가이던스 vs 컨센서스
    margin_outlook: Literal["up", "flat", "down"] | None = None
    next_fy_revenue: float | None = None
    next_fy_eps: float | None = None

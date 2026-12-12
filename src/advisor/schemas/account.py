"""사용자 계좌 입력 (원화 기준)."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, model_validator

from advisor.schemas.common import FrozenModel, Ticker

HoldingCategory = Literal[
    "blue_chip", "index_etf", "growth_profitable", "growth_unprofitable", "high_volatility", "other"
]
KRW = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]
PositiveKRW = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=2)]
MAX_HOLDINGS = 20
TOTAL_TOLERANCE = Decimal("0.01")


class Holding(FrozenModel):
    ticker: Ticker
    market_value: PositiveKRW
    category: HoldingCategory


class AccountProfile(FrozenModel):
    currency: Literal["KRW"] = "KRW"
    total_assets: PositiveKRW
    cash: KRW
    holdings: tuple[Holding, ...] = ()
    max_tolerable_loss_pct: Annotated[float, Field(gt=0, le=0.5)]

    @model_validator(mode="after")
    def _check_consistency(self) -> AccountProfile:
        tickers = [h.ticker for h in self.holdings]
        if len(tickers) != len(set(tickers)):
            raise ValueError("duplicate tickers in holdings")
        if len(tickers) > MAX_HOLDINGS:
            raise ValueError(f"holdings exceed {MAX_HOLDINGS}")
        invested = sum((h.market_value for h in self.holdings), Decimal("0"))
        gap = abs(self.cash + invested - self.total_assets)
        if gap > self.total_assets * TOTAL_TOLERANCE:
            raise ValueError("total_assets must equal cash + holdings (±1%)")
        return self

    @property
    def cash_ratio(self) -> float:
        return float(self.cash / self.total_assets)

    def holding(self, ticker: str) -> Holding | None:
        return next((h for h in self.holdings if h.ticker == ticker.upper()), None)

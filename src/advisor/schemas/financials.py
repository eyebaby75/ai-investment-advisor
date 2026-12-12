"""재무제표 스냅샷. 재무 수치는 보고 통화 단위의 float."""

from __future__ import annotations

import itertools
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from advisor.schemas.common import FrozenModel, Ticker
from advisor.schemas.filings import FilingEvent, OfferingEvent
from advisor.schemas.market import EstimateSet, PriceHistory

PositiveShares = Annotated[float, Field(gt=0)]


class PeriodFinancials(FrozenModel):
    period_end: date
    period_type: Literal["annual", "quarterly"]
    revenue: float
    gross_profit: float
    operating_income: float
    sga: float
    rnd: float
    net_income: float
    cash_and_equivalents: float
    current_assets: float
    current_liabilities: float
    inventory: float | None
    ppe_net: float | None
    long_term_debt: float
    total_debt: float
    retained_earnings: float
    total_equity: float
    ebitda: float | None
    cfo: float
    capex: float
    shares_basic: PositiveShares
    shares_diluted: PositiveShares
    sbc: float | None
    buyback: float = 0.0

    @field_validator("capex", "buyback")
    @classmethod
    def _positive_outflow(cls, value: float) -> float:
        """현금 유출 항목은 부호와 관계없이 양수로 정규화한다."""
        return abs(value)


def _check_sorted(periods: tuple[PeriodFinancials, ...]) -> None:
    ends = [p.period_end for p in periods]
    if any(a >= b for a, b in itertools.pairwise(ends)):
        raise ValueError("periods must be sorted oldest first")


class ShareCount(FrozenModel):
    """OpenDART 주식총수 현황: 보통주·우선주 유통주식수 (한국 종목)."""

    year: int
    report_code: str  # 11011 사업, 11012 반기, 11013 1분기, 11014 3분기
    common_issued: Annotated[float, Field(ge=0)]
    common_treasury: Annotated[float, Field(ge=0)]
    common_outstanding: Annotated[float, Field(gt=0)]
    preferred_outstanding: Annotated[float, Field(ge=0)] = 0.0

    @property
    def total_outstanding(self) -> float:
        return self.common_outstanding + self.preferred_outstanding


class FinancialSnapshot(FrozenModel):
    snapshot_id: Annotated[str, Field(pattern=r"^[a-f0-9]{16,64}$")]
    ticker: Ticker
    fetched_at: datetime
    source: tuple[str, ...]
    currency: Annotated[str, Field(min_length=3, max_length=3)]
    sector: str | None = None
    industry: str | None = None
    annual: tuple[PeriodFinancials, ...]
    quarterly: tuple[PeriodFinancials, ...] = ()
    price: PriceHistory
    estimates: EstimateSet | None = None
    filings: tuple[FilingEvent, ...] = ()
    offerings: tuple[OfferingEvent, ...] = ()
    usd_krw: Annotated[float, Field(gt=0)] | None = None
    share_count: ShareCount | None = None
    data_gaps: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check_periods(self) -> FinancialSnapshot:
        _check_sorted(self.annual)
        _check_sorted(self.quarterly)
        return self

    @property
    def latest_annual(self) -> PeriodFinancials | None:
        return self.annual[-1] if self.annual else None

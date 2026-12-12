"""공시 이벤트 (SEC EDGAR, OpenDART 공통)."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import Field, model_validator

from advisor.schemas.common import FrozenModel

UseOfProceeds = Literal["growth", "debt_repayment", "working_capital", "general", "unknown"]


class FilingEvent(FrozenModel):
    form: Annotated[str, Field(min_length=1, max_length=40)]
    filed: date
    title: Annotated[str, Field(max_length=300)] = ""
    url: Annotated[str, Field(max_length=500)] = ""


class OfferingEvent(FrozenModel):
    filed: date
    new_shares: Annotated[float, Field(gt=0)]
    shares_after: Annotated[float, Field(gt=0)]
    use_of_proceeds: UseOfProceeds = "unknown"
    kind: Literal["follow_on", "atm", "convertible", "rights", "other"] = "other"

    @model_validator(mode="after")
    def _check_shares(self) -> OfferingEvent:
        if self.new_shares > self.shares_after:
            raise ValueError("new_shares cannot exceed shares_after")
        return self

"""DCF 내재가치와 안전마진 (순수 함수)."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, model_validator

from advisor.schemas.common import FrozenModel
from advisor.schemas.metrics import DcfResult

BUFFETT_MARGIN = 0.20
EPSILON = 1e-9  # 부동소수점 경계 오차 허용


class DcfInputs(FrozenModel):
    base_fcf: Annotated[float, Field(gt=0)]  # 적자 기업에는 DCF를 적용하지 않는다
    growth_rates: Annotated[tuple[float, ...], Field(min_length=1, max_length=10)]
    wacc: Annotated[float, Field(gt=0, lt=1)]
    terminal_growth: Annotated[float, Field(ge=-0.05, lt=0.1)]
    net_cash: float = 0.0
    shares: Annotated[float, Field(gt=0)]

    @model_validator(mode="after")
    def _check_rates(self) -> DcfInputs:
        if self.terminal_growth >= self.wacc:
            raise ValueError("terminal_growth must be below wacc")
        return self


def margin_of_safety(intrinsic: float, price: float) -> float:
    """(내재가치 − 현재가) ÷ 내재가치."""
    if intrinsic <= 0:
        raise ValueError("intrinsic value must be positive")
    return (intrinsic - price) / intrinsic


def dcf_value(inputs: DcfInputs, price: float) -> DcfResult:
    fcf, present_value = inputs.base_fcf, 0.0
    for year, growth in enumerate(inputs.growth_rates, start=1):
        fcf *= 1 + growth
        present_value += fcf / (1 + inputs.wacc) ** year
    horizon = len(inputs.growth_rates)
    terminal = fcf * (1 + inputs.terminal_growth) / (inputs.wacc - inputs.terminal_growth)
    terminal_pv = terminal / (1 + inputs.wacc) ** horizon
    enterprise = present_value + terminal_pv
    per_share = (enterprise + inputs.net_cash) / inputs.shares
    mos = margin_of_safety(per_share, price)
    return DcfResult(
        intrinsic_value_per_share=per_share,
        enterprise_value=enterprise,
        terminal_value_share_pct=terminal_pv / enterprise * 100,
        margin_of_safety=mos,
        meets_buffett_margin=mos >= BUFFETT_MARGIN - EPSILON,
    )

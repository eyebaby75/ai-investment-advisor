"""충돌 규칙 입력을 엔진 지표에서 객관적으로 판정한다 (CIO 주관 제거)."""

from __future__ import annotations

from typing import Any

import pytest

from advisor.config import EngineConfig
from advisor.engine.cashflow import compute_cashflow
from advisor.engine.estimates import estimate_earnings
from advisor.engine.fundamentals import compute_fundamentals
from advisor.engine.peakout import peakout_checklist
from advisor.engine.signals import SignalInputs, derive_signals
from advisor.engine.technicals import compute_technicals
from advisor.engine.valuation import MultipleBenchmark, value_company
from advisor.schemas.financials import FinancialSnapshot


@pytest.fixture
def parts(growth_company: FinancialSnapshot) -> SignalInputs:
    config = EngineConfig()
    estimate = estimate_earnings(growth_company, config)
    return SignalInputs(
        fund=compute_fundamentals(growth_company, config),
        cash=compute_cashflow(growth_company),
        peak=peakout_checklist(growth_company),
        tech=compute_technicals(growth_company.price, config),
        val=value_company(growth_company, estimate, MultipleBenchmark(user=25.0, basis="forward")),
    )


def tweak(parts: SignalInputs, part: str, **update: Any) -> SignalInputs:
    return parts.model_copy(update={part: getattr(parts, part).model_copy(update=update)})


class TestQuality:
    def test_rising_margin_and_positive_fcf_is_quality(self, parts: SignalInputs) -> None:
        # Act
        result = derive_signals(parts)

        # Assert
        assert result.values["quality_good"] is True
        assert "fundamentals.gross_margin_trend" in result.basis["quality_good"]

    def test_falling_margin_is_not_quality(self, parts: SignalInputs) -> None:
        # Arrange
        changed = tweak(parts, "fund", gross_margin_trend="down")

        # Act
        result = derive_signals(changed)

        # Assert
        assert result.values["quality_good"] is False


class TestPricePosition:
    @pytest.mark.parametrize(
        ("position", "flags"),
        [
            ("above_band", (True, False, False)),
            ("below_band", (False, True, False)),
            ("in_band", (False, False, True)),
        ],
    )
    def test_band_position_maps_to_flags(
        self, parts: SignalInputs, position: str, flags: tuple[bool, bool, bool]
    ) -> None:
        result = derive_signals(tweak(parts, "val", price_position=position))
        values = result.values
        assert (values["expensive"], values["cheap"], values["fair_price"]) == flags

    def test_without_valuation_price_flags_are_unknown(self, parts: SignalInputs) -> None:
        result = derive_signals(parts.model_copy(update={"val": None}))
        assert result.values["expensive"] is None
        assert "expensive" not in result.basis


class TestTrend:
    def test_daily_and_weekly_down_is_downtrend(self, parts: SignalInputs) -> None:
        result = derive_signals(tweak(parts, "tech", daily_trend="down", weekly_trend="down"))
        assert (result.values["downtrend"], result.values["price_falling"]) == (True, True)

    def test_flat_daily_is_not_downtrend(self, parts: SignalInputs) -> None:
        result = derive_signals(tweak(parts, "tech", daily_trend="flat", weekly_trend="down"))
        assert (result.values["downtrend"], result.values["price_falling"]) == (False, False)


class TestEarnings:
    def test_peakout_verdict_is_deteriorating(self, parts: SignalInputs) -> None:
        result = derive_signals(tweak(parts, "peak", verdict="peakout"))
        assert result.values["deteriorating"] is True

    def test_positive_revenue_and_eps_growth_is_strong(self, parts: SignalInputs) -> None:
        changed = tweak(parts, "peak", revenue_yoy=(0.1, 0.2), eps_yoy=(0.05, 0.3))
        assert derive_signals(changed).values["strong_earnings"] is True

    def test_missing_yoy_is_unknown(self, parts: SignalInputs) -> None:
        changed = tweak(parts, "peak", revenue_yoy=(), eps_yoy=())
        assert derive_signals(changed).values["strong_earnings"] is None

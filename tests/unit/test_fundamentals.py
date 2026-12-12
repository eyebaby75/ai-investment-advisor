from __future__ import annotations

import pytest

from advisor.config import EngineConfig
from advisor.engine.fundamentals import (
    compute_fundamentals,
    current_ratio,
    growth_rate,
    inventory_buildup,
    net_cash,
    operating_leverage,
    safe_div,
    trend_of,
)
from advisor.schemas.financials import FinancialSnapshot
from tests.conftest import make_period


class TestPrimitives:
    @pytest.mark.parametrize(("a", "b", "expected"), [(10, 4, 2.5), (1, 0, None), (0, 5, 0.0)])
    def test_safe_div(self, a: float, b: float, expected: float | None) -> None:
        assert safe_div(a, b) == expected

    @pytest.mark.parametrize(
        ("prev", "curr", "expected"),
        [(100, 120, 0.2), (100, 80, -0.2), (0, 50, None), (-10, 5, None)],
    )
    def test_growth_rate(self, prev: float, curr: float, expected: float | None) -> None:
        result = growth_rate(prev, curr)
        assert result == (pytest.approx(expected) if expected is not None else None)

    @pytest.mark.parametrize(
        ("values", "expected"),
        [
            ((0.50, 0.52, 0.55), "up"),
            ((0.55, 0.52, 0.50), "down"),
            ((0.50, 0.51, 0.505), "flat"),
            ((0.50, 0.52), "unknown"),
            ((0.50, None, 0.60), "unknown"),
        ],
    )
    def test_trend_of(self, values: tuple[float | None, ...], expected: str) -> None:
        assert trend_of(values, tolerance=0.01) == expected

    def test_relative_trend(self) -> None:
        assert trend_of((4.0, 4.1, 4.5), tolerance=0.05, relative=True) == "up"


class TestBalanceSheetChecks:
    def test_current_ratio(self) -> None:
        period = make_period(2024, current_assets=900.0, current_liabilities=450.0)
        assert current_ratio(period) == pytest.approx(2.0)

    def test_current_ratio_without_liabilities_is_none(self) -> None:
        assert current_ratio(make_period(2024, current_liabilities=0.0)) is None

    def test_net_cash(self) -> None:
        period = make_period(2024, cash_and_equivalents=500.0, total_debt=250.0)
        assert net_cash(period) == pytest.approx(250.0)

    def test_inventory_buildup_detected_when_inventory_outgrows_sales_twice(self) -> None:
        periods = (
            make_period(2021, revenue=100.0, inventory=10.0),
            make_period(2022, revenue=105.0, inventory=13.0),
            make_period(2023, revenue=110.0, inventory=17.0),
        )
        assert inventory_buildup(periods) is True

    def test_inventory_buildup_false_when_sales_keep_up(self) -> None:
        periods = (
            make_period(2021, revenue=100.0, inventory=10.0),
            make_period(2022, revenue=130.0, inventory=11.0),
            make_period(2023, revenue=160.0, inventory=12.0),
        )
        assert inventory_buildup(periods) is False

    def test_inventory_buildup_unknown_without_inventory(self) -> None:
        periods = tuple(make_period(y, inventory=None) for y in (2021, 2022, 2023))
        assert inventory_buildup(periods) is None

    def test_operating_leverage(self) -> None:
        prev = make_period(2023, revenue=1000.0, operating_income=100.0)
        curr = make_period(2024, revenue=1200.0, operating_income=150.0)
        assert operating_leverage(prev, curr) == pytest.approx(2.5)

    def test_operating_leverage_none_when_revenue_shrinks(self) -> None:
        prev = make_period(2023, revenue=1000.0, operating_income=100.0)
        curr = make_period(2024, revenue=900.0, operating_income=150.0)
        assert operating_leverage(prev, curr) is None


class TestComputeFundamentals:
    def test_growth_company(self, growth_company: FinancialSnapshot) -> None:
        # Act
        metrics = compute_fundamentals(growth_company, EngineConfig())
        # Assert
        assert metrics.revenue_growth[0] is None
        assert metrics.revenue_growth[1:] == pytest.approx((0.2, 0.2, 0.2))
        assert metrics.gross_margin_trend == "up"
        assert metrics.pricing_power is True
        assert metrics.operating_leverage == pytest.approx((360 / 270 - 1) / 0.2)
        assert metrics.cost_efficiency is True
        assert metrics.current_ratio == pytest.approx(2.0)
        assert metrics.inventory_buildup is False
        assert metrics.net_cash == pytest.approx(250.0)
        assert metrics.retained_earnings_rising is True
        assert metrics.revenue_to_ppe[-1] == pytest.approx(1728 / 400)
        assert metrics.ppe_efficiency_trend == "up"

    def test_does_not_mutate_input(self, growth_company: FinancialSnapshot) -> None:
        before = growth_company.model_dump()
        compute_fundamentals(growth_company, EngineConfig())
        assert growth_company.model_dump() == before

    def test_empty_annual_returns_unknowns(self, growth_company: FinancialSnapshot) -> None:
        snapshot = growth_company.model_copy(update={"annual": ()})
        metrics = compute_fundamentals(snapshot, EngineConfig())
        assert metrics.gross_margin_trend == "unknown"
        assert metrics.current_ratio is None
        assert metrics.pricing_power is None

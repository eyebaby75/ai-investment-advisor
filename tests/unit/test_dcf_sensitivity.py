from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from advisor.engine.dcf import DcfInputs, dcf_value, margin_of_safety
from advisor.engine.sensitivity import valuation_band


def inputs(**overrides: object) -> DcfInputs:
    data: dict[str, object] = {
        "base_fcf": 100.0,
        "growth_rates": (0.0, 0.0, 0.0, 0.0, 0.0),
        "wacc": 0.10,
        "terminal_growth": 0.0,
        "net_cash": 0.0,
        "shares": 10.0,
    }
    data.update(overrides)
    return DcfInputs(**data)  # type: ignore[arg-type]


class TestDcf:
    def test_zero_growth_equals_perpetuity(self) -> None:
        # 성장 0, 할인율 10% → 영구연금 가치 100 / 0.10 = 1000, 주당 100
        result = dcf_value(inputs(), price=80.0)
        assert result.enterprise_value == pytest.approx(1000.0)
        assert result.intrinsic_value_per_share == pytest.approx(100.0)
        assert result.margin_of_safety == pytest.approx(0.2)
        assert result.meets_buffett_margin is True

    def test_net_cash_is_added(self) -> None:
        result = dcf_value(inputs(net_cash=200.0), price=100.0)
        assert result.intrinsic_value_per_share == pytest.approx(120.0)

    def test_rejects_terminal_growth_at_or_above_wacc(self) -> None:
        with pytest.raises(ValueError, match="terminal_growth"):
            inputs(terminal_growth=0.10)

    def test_rejects_negative_fcf(self) -> None:
        with pytest.raises(ValueError):
            inputs(base_fcf=-5.0)

    def test_margin_of_safety(self) -> None:
        assert margin_of_safety(100.0, 70.0) == pytest.approx(0.3)
        assert margin_of_safety(100.0, 120.0) == pytest.approx(-0.2)

    @given(st.floats(min_value=0.0, max_value=0.3))
    def test_higher_growth_never_lowers_value(self, growth: float) -> None:
        low = dcf_value(inputs(), price=1.0).intrinsic_value_per_share
        high = dcf_value(inputs(growth_rates=(growth,) * 5), price=1.0).intrinsic_value_per_share
        assert high >= low - 1e-9


class TestSensitivity:
    def test_grid_has_nine_cells(self) -> None:
        grid = valuation_band(
            {"bull": 6.0, "base": 5.0, "bear": 4.0}, base_per=20.0, per_change_per_100bp=-0.10
        )
        assert len(grid.cells) == 9
        base = next(c for c in grid.cells if c.eps_scenario == "base" and c.rate_shock_bp == 0)
        assert base.fair_value == pytest.approx(100.0)
        hike = next(c for c in grid.cells if c.eps_scenario == "base" and c.rate_shock_bp == 100)
        assert hike.applied_per == pytest.approx(18.0)
        assert grid.min_value == pytest.approx(4.0 * 18.0)
        assert grid.max_value == pytest.approx(6.0 * 22.0)

    def test_rejects_non_positive_per(self) -> None:
        with pytest.raises(ValueError):
            valuation_band({"bull": 1.0, "base": 1.0, "bear": 1.0}, 0.0, -0.1)

    @given(st.floats(min_value=0.1, max_value=50), st.floats(min_value=1, max_value=60))
    def test_value_monotonic_in_eps(self, eps: float, per: float) -> None:
        grid = valuation_band({"bull": eps * 1.1, "base": eps, "bear": eps * 0.9}, per, -0.1)
        at = {(c.eps_scenario, c.rate_shock_bp): c.fair_value for c in grid.cells}
        assert at[("bull", 0)] >= at[("base", 0)] >= at[("bear", 0)]

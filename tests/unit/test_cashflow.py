from __future__ import annotations

from datetime import date

import pytest

from advisor.engine.cashflow import (
    cash_runway_months,
    compute_cashflow,
    first_positive_after_negative,
    free_cash_flow,
    monthly_burn_rate,
)
from advisor.schemas.financials import FinancialSnapshot
from tests.conftest import make_period


class TestPrimitives:
    def test_free_cash_flow_is_cfo_minus_capex(self) -> None:
        period = make_period(2024, cfo=120.0, capex=45.0)
        assert free_cash_flow(period) == pytest.approx(75.0)

    def test_negative_capex_input_is_normalised(self) -> None:
        period = make_period(2024, cfo=120.0, capex=-45.0)
        assert free_cash_flow(period) == pytest.approx(75.0)

    @pytest.mark.parametrize(
        ("fcfs", "months", "expected"),
        [
            ((-30.0, -30.0, -30.0, -30.0), 12, 10.0),
            ((10.0, -5.0, 0.0, 1.0), 12, 0.0),
            ((-60.0,), 3, 20.0),
        ],
    )
    def test_monthly_burn_rate(self, fcfs: tuple[float, ...], months: int, expected: float) -> None:
        assert monthly_burn_rate(fcfs, months_covered=months) == pytest.approx(expected)

    def test_burn_rate_annual_basis(self) -> None:
        assert monthly_burn_rate((-120.0,), months_covered=12) == pytest.approx(10.0)

    def test_burn_rate_rejects_zero_months(self) -> None:
        with pytest.raises(ValueError):
            monthly_burn_rate((-1.0,), months_covered=0)

    @pytest.mark.parametrize(("cash", "burn", "expected"), [(600, 25, 24.0), (100, 0, None)])
    def test_cash_runway(self, cash: float, burn: float, expected: float | None) -> None:
        assert cash_runway_months(cash, burn) == expected

    def test_first_positive_after_negative(self) -> None:
        ends = (date(2021, 12, 31), date(2022, 12, 31), date(2023, 12, 31))
        assert first_positive_after_negative((-5.0, -1.0, 3.0), ends) == date(2023, 12, 31)
        assert first_positive_after_negative((1.0, 2.0, 3.0), ends) is None


class TestComputeCashflow:
    def test_profitable_company_has_no_burn(self, growth_company: FinancialSnapshot) -> None:
        metrics = compute_cashflow(growth_company)
        assert metrics.fcf == pytest.approx((130.0, 170.0, 230.0, 310.0))
        assert metrics.fcf_trend == "up"
        assert metrics.is_cash_burning is False
        assert metrics.monthly_burn_rate == 0.0
        assert metrics.cash_runway_months is None

    def test_burning_biotech_runway_from_last_four_quarters(
        self, burning_biotech: FinancialSnapshot
    ) -> None:
        metrics = compute_cashflow(burning_biotech)
        assert metrics.is_cash_burning is True
        assert metrics.monthly_burn_rate == pytest.approx(10.0)
        assert metrics.cash_runway_months == pytest.approx(27.0)
        assert metrics.burn_basis == "quarterly_ttm"

    def test_annual_fallback_when_quarters_missing(
        self, burning_biotech: FinancialSnapshot
    ) -> None:
        snapshot = burning_biotech.model_copy(update={"quarterly": ()})
        metrics = compute_cashflow(snapshot)
        assert metrics.burn_basis == "annual"
        assert metrics.monthly_burn_rate == pytest.approx(120.0 / 12)

    def test_cfo_leads_fcf_turnaround(self, growth_company: FinancialSnapshot) -> None:
        annual = (
            make_period(2021, cfo=-10.0, capex=20.0),
            make_period(2022, cfo=15.0, capex=20.0),
            make_period(2023, cfo=40.0, capex=20.0),
        )
        metrics = compute_cashflow(growth_company.model_copy(update={"annual": annual}))
        assert metrics.cfo_turnaround == date(2022, 12, 31)
        assert metrics.fcf_turnaround == date(2023, 12, 31)
        assert metrics.cfo_leads_fcf is True

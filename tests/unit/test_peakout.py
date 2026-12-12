from __future__ import annotations

from datetime import date

import pytest

from advisor.engine.peakout import (
    consecutive_declines,
    peakout_checklist,
    turnaround_stage,
    yoy_series,
)
from advisor.schemas.financials import FinancialSnapshot
from advisor.schemas.market import EstimateSet
from tests.conftest import make_period, make_quarter

QUARTER_ENDS = [date(y, m, 28) for y in (2023, 2024) for m in (3, 6, 9, 12)]


def quarters(revenues: list[float], net_incomes: list[float]) -> tuple:  # type: ignore[type-arg]
    return tuple(
        make_quarter(d, revenue=r, net_income=n, shares_diluted=100.0)
        for d, r, n in zip(QUARTER_ENDS, revenues, net_incomes, strict=True)
    )


class TestPrimitives:
    def test_yoy_series_uses_four_quarter_lag(self) -> None:
        values = [100, 100, 100, 100, 130, 125, 120, 110]
        result = yoy_series(values)
        assert result[:4] == (None, None, None, None)
        assert result[4:] == pytest.approx((0.30, 0.25, 0.20, 0.10))

    @pytest.mark.parametrize(
        ("series", "expected"),
        [((0.3, 0.25, 0.2, 0.1), 3), ((0.1, 0.2, 0.15), 1), ((0.1, 0.2, 0.3), 0), ((None, 0.2), 0)],
    )
    def test_consecutive_declines(self, series: tuple[float | None, ...], expected: int) -> None:
        assert consecutive_declines(series) == expected


class TestPeakOutChecklist:
    def test_decelerating_company_flags_peakout(self, growth_company: FinancialSnapshot) -> None:
        # Arrange: 매출·EPS YoY 30% → 10%로 3분기 연속 둔화, 가이던스·리비전 하향
        snapshot = growth_company.model_copy(
            update={
                "quarterly": quarters(
                    [100, 100, 100, 100, 130, 125, 120, 110], [10, 10, 10, 10, 13, 12.5, 12, 11]
                ),
                "estimates": EstimateSet(
                    eps_trend=(5.0, 4.8, 4.5),
                    last_surprise_pct=-0.02,
                    guidance_vs_consensus_pct=-0.05,
                    margin_outlook="down",
                ),
            }
        )
        # Act
        check = peakout_checklist(snapshot)
        # Assert
        statuses = {item.name: item.status for item in check.items}
        assert statuses == {
            "earnings_surprise": "fail",
            "next_quarter_guidance": "fail",
            "growth_deceleration": "fail",
            "margin_outlook": "fail",
            "eps_revision_trend": "fail",
        }
        assert check.verdict == "peakout"

    def test_healthy_company(self, growth_company: FinancialSnapshot) -> None:
        snapshot = growth_company.model_copy(
            update={
                "quarterly": quarters(
                    [100, 100, 100, 100, 110, 115, 120, 125], [10, 10, 10, 10, 11, 12, 13, 14]
                ),
                "estimates": EstimateSet(
                    eps_trend=(5.0, 5.2),
                    last_surprise_pct=0.04,
                    guidance_vs_consensus_pct=0.01,
                    margin_outlook="up",
                ),
            }
        )
        assert peakout_checklist(snapshot).verdict == "healthy"

    def test_missing_estimates_is_insufficient(self, growth_company: FinancialSnapshot) -> None:
        check = peakout_checklist(growth_company)
        assert check.verdict == "insufficient_data"
        assert all(i.status == "unknown" for i in check.items)


class TestTurnaround:
    def test_full_six_stage_turnaround(self) -> None:
        prev = make_period(
            2023,
            revenue=100.0,
            gross_profit=40.0,
            operating_income=-20.0,
            cfo=-5.0,
            capex=10.0,
            net_income=-25.0,
        )
        curr = make_period(
            2024,
            revenue=120.0,
            gross_profit=54.0,
            operating_income=-5.0,
            cfo=8.0,
            capex=10.0,
            net_income=2.0,
        )
        result = turnaround_stage((prev, curr))
        assert result.stage == 6

    def test_stops_at_first_unmet_step(self) -> None:
        prev = make_period(2023, revenue=100.0, gross_profit=40.0, operating_income=-20.0)
        curr = make_period(2024, revenue=120.0, gross_profit=42.0, operating_income=-5.0)
        result = turnaround_stage((prev, curr))
        assert result.stage == 1
        assert result.steps[1].status == "fail"

    def test_needs_two_periods(self) -> None:
        assert turnaround_stage((make_period(2024),)).stage == 0


class TestTurnaroundApplicability:
    def test_consistently_profitable_company_is_not_applicable(self) -> None:
        # Arrange
        periods = tuple(
            make_period(year, revenue=100.0 + year % 10, operating_income=20.0, net_income=15.0)
            for year in (2022, 2023, 2024)
        )

        # Act
        result = turnaround_stage(periods)

        # Assert
        assert result.applicable is False
        assert (result.stage, result.steps) == (0, ())

    def test_recent_loss_makes_it_applicable(self) -> None:
        # Arrange
        prev = make_period(2023, revenue=100.0, operating_income=-10.0, net_income=-12.0)
        curr = make_period(2024, revenue=110.0, operating_income=5.0, net_income=3.0)

        # Act
        result = turnaround_stage((prev, curr))

        # Assert
        assert result.applicable is True
        assert len(result.steps) == 6

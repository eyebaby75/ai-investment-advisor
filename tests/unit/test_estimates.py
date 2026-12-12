from __future__ import annotations

from datetime import date

import pytest

from advisor.config import EngineConfig
from advisor.engine.estimates import (
    EstimateInputs,
    build_default_inputs,
    estimate_earnings,
    forward_eps,
    project,
    project_net_income,
    project_operating_income,
)
from advisor.schemas.financials import FinancialSnapshot, ShareCount
from advisor.schemas.market import EstimateSet
from tests.conftest import make_quarter


class TestFormulas:
    def test_operating_income_formula(self) -> None:
        # 예상 영업이익 = 예상 매출 × 예상 GP 마진 − 예상 판관비 및 R&D
        assert project_operating_income(2000.0, 0.6, 700.0) == pytest.approx(500.0)

    def test_net_income_applies_tax_only_to_profit(self) -> None:
        assert project_net_income(500.0, 0.0, 0.2) == pytest.approx(400.0)
        assert project_net_income(-100.0, 0.0, 0.2) == pytest.approx(-100.0)

    def test_forward_eps(self) -> None:
        assert forward_eps(400.0, 100.0) == pytest.approx(4.0)

    def test_forward_eps_rejects_non_positive_shares(self) -> None:
        with pytest.raises(ValueError):
            forward_eps(400.0, 0.0)

    def test_project_full_chain(self) -> None:
        inputs = EstimateInputs(
            revenue=2000.0, gross_margin=0.6, opex=700.0, tax_rate=0.2, diluted_shares=100.0
        )
        result = project(inputs)
        assert result.operating_income == pytest.approx(500.0)
        assert result.net_income == pytest.approx(400.0)
        assert result.forward_eps == pytest.approx(4.0)


class TestDefaultScenarios:
    def test_base_uses_average_recent_growth(self, growth_company: FinancialSnapshot) -> None:
        config = EngineConfig()
        inputs = build_default_inputs(growth_company, config)
        assert inputs["base"].revenue == pytest.approx(1728 * 1.2)
        assert inputs["bull"].revenue == pytest.approx(1728 * 1.25)
        assert inputs["bear"].revenue == pytest.approx(1728 * 1.15)
        assert inputs["base"].gross_margin == pytest.approx(1054 / 1728)
        assert inputs["base"].diluted_shares == pytest.approx(104.0)

    def test_eps_ordering_bull_base_bear(self, growth_company: FinancialSnapshot) -> None:
        estimate = estimate_earnings(growth_company, EngineConfig())
        eps = {k: v.forward_eps for k, v in estimate.scenarios.items()}
        assert eps["bull"] > eps["base"] > eps["bear"]

    def test_consensus_is_reported_alongside(self, growth_company: FinancialSnapshot) -> None:
        snapshot = growth_company.model_copy(
            update={"estimates": EstimateSet(next_fy_eps=3.5, next_fy_revenue=2100.0)}
        )
        estimate = estimate_earnings(snapshot, EngineConfig())
        assert estimate.consensus_eps == pytest.approx(3.5)

    def test_no_annual_data_raises(self, growth_company: FinancialSnapshot) -> None:
        with pytest.raises(ValueError, match="annual"):
            build_default_inputs(growth_company.model_copy(update={"annual": ()}), EngineConfig())


def with_quarters(
    snapshot: FinancialSnapshot, ends: list[date], revenue: float
) -> FinancialSnapshot:
    quarters = tuple(
        make_quarter(
            end,
            revenue=revenue,
            gross_profit=revenue * 0.6,
            sga=revenue * 0.15,
            rnd=revenue * 0.05,
            shares_diluted=100.0 + i,
        )
        for i, end in enumerate(ends)
    )
    return snapshot.model_copy(update={"quarterly": quarters})


RECENT = [date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30), date(2025, 12, 31)]


class TestTrailingBase:
    """최근 4개 분기가 마지막 연간 실적보다 새로우면 TTM을 기준으로 삼는다 (삼성전자 사례)."""

    def test_uses_ttm_when_quarters_are_newer(self, growth_company: FinancialSnapshot) -> None:
        # Arrange: FY2024 매출 1728, 이후 4개 분기 매출 각 1000 → TTM 4000
        snapshot = with_quarters(growth_company, RECENT, 1000.0)

        # Act
        inputs = build_default_inputs(snapshot, EngineConfig())
        estimate = estimate_earnings(snapshot, EngineConfig())

        # Assert
        assert inputs["base"].revenue == pytest.approx(4000 * 1.2)
        assert inputs["base"].gross_margin == pytest.approx(0.6)
        assert inputs["base"].diluted_shares == pytest.approx(103.0)  # 최신 분기 주식수
        assert (estimate.base_period, estimate.base_period_end) == ("ttm", date(2025, 12, 31))

    def test_falls_back_to_annual_when_quarters_have_gap(
        self, growth_company: FinancialSnapshot
    ) -> None:
        # Arrange: 2025-06 분기가 빠져 4개 분기가 1년을 넘는다
        ends = [date(2024, 12, 31), date(2025, 3, 31), date(2025, 9, 30), date(2025, 12, 31)]
        snapshot = with_quarters(growth_company, ends, 1000.0)

        # Act
        estimate = estimate_earnings(snapshot, EngineConfig())

        # Assert
        assert estimate.base_period == "annual"
        assert estimate.scenarios["base"].revenue == pytest.approx(1728 * 1.2)

    def test_annual_when_quarters_not_newer(self, growth_company: FinancialSnapshot) -> None:
        ends = [date(2024, 3, 31), date(2024, 6, 30), date(2024, 9, 30), date(2024, 12, 31)]
        snapshot = with_quarters(growth_company, ends, 1000.0)
        assert estimate_earnings(snapshot, EngineConfig()).base_period == "annual"


class TestConsensusGap:
    def test_large_gap_raises_warning(self, growth_company: FinancialSnapshot) -> None:
        # Arrange: 엔진 EPS(약 2.6)보다 컨센서스가 10배 크다
        snapshot = growth_company.model_copy(update={"estimates": EstimateSet(next_fy_eps=26.0)})

        # Act
        estimate = estimate_earnings(snapshot, EngineConfig())

        # Assert
        assert estimate.consensus_gap_pct is not None
        assert estimate.consensus_gap_pct < -0.5
        assert any("컨센서스" in w for w in estimate.warnings)

    def test_small_gap_no_warning(self, growth_company: FinancialSnapshot) -> None:
        base_eps = estimate_earnings(growth_company, EngineConfig()).scenarios["base"].forward_eps
        snapshot = growth_company.model_copy(
            update={"estimates": EstimateSet(next_fy_eps=base_eps * 1.1)}
        )
        estimate = estimate_earnings(snapshot, EngineConfig())
        assert estimate.consensus_gap_pct == pytest.approx(-1 / 11, rel=1e-6)
        assert estimate.warnings == ()

    def test_no_consensus_no_gap(self, growth_company: FinancialSnapshot) -> None:
        estimate = estimate_earnings(growth_company, EngineConfig())
        assert (estimate.consensus_gap_pct, estimate.warnings) == (None, ())


class TestMarketTaxRate:
    def test_korean_ticker_uses_korean_rate(self, growth_company: FinancialSnapshot) -> None:
        # Arrange: 2026년 한국 법인세 최고세율 25% + 지방소득세 10% = 27.5%
        korean = growth_company.model_copy(update={"ticker": "005930.KS"})

        # Act
        inputs = build_default_inputs(korean, EngineConfig())

        # Assert
        assert inputs["base"].tax_rate == pytest.approx(0.275)

    def test_us_ticker_uses_us_rate(self, growth_company: FinancialSnapshot) -> None:
        assert build_default_inputs(growth_company, EngineConfig())["base"].tax_rate == 0.21


class TestNormalizedScenario:
    """경기순환 업종: 최근 마진 대신 과거 평균 마진으로 본 EPS를 함께 낸다."""

    def test_normalized_uses_average_margin(self, growth_company: FinancialSnapshot) -> None:
        # Arrange: 연간 GP 마진 0.58, 0.59, 0.60, 0.61 → 평균 약 0.595
        annual = growth_company.annual
        expected_margin = sum(p.gross_profit / p.revenue for p in annual) / len(annual)

        # Act
        estimate = estimate_earnings(growth_company, EngineConfig())

        # Assert
        assert estimate.normalized is not None
        assert estimate.normalized.gross_margin == pytest.approx(expected_margin)
        assert estimate.normalized.revenue == pytest.approx(estimate.scenarios["base"].revenue)

    def test_peak_margin_gives_lower_normalized_eps(
        self, growth_company: FinancialSnapshot
    ) -> None:
        # Arrange: 마지막 해만 마진이 급등(호황)
        last = growth_company.annual[-1].model_copy(update={"gross_profit": 1728 * 0.85})
        boom = growth_company.model_copy(update={"annual": (*growth_company.annual[:-1], last)})

        # Act
        estimate = estimate_earnings(boom, EngineConfig())

        # Assert
        assert estimate.normalized is not None
        assert estimate.normalized.forward_eps < estimate.scenarios["base"].forward_eps

    def test_needs_three_years(self, growth_company: FinancialSnapshot) -> None:
        short = growth_company.model_copy(update={"annual": growth_company.annual[-2:]})
        assert estimate_earnings(short, EngineConfig()).normalized is None


class TestDartShareBasis:
    def test_dart_share_count_overrides_financial_shares(
        self, growth_company: FinancialSnapshot
    ) -> None:
        # Arrange: DART 보통주 90 + 우선주 10 = 100주
        count = ShareCount(
            year=2025,
            report_code="11014",
            common_issued=95.0,
            common_treasury=5.0,
            common_outstanding=90.0,
            preferred_outstanding=10.0,
        )
        snapshot = growth_company.model_copy(update={"share_count": count})

        # Act
        estimate = estimate_earnings(snapshot, EngineConfig())

        # Assert
        assert estimate.scenarios["base"].diluted_shares == pytest.approx(100.0)
        assert estimate.share_basis == "dart"

    def test_without_dart_uses_financials(self, growth_company: FinancialSnapshot) -> None:
        estimate = estimate_earnings(growth_company, EngineConfig())
        assert estimate.share_basis == "financials"

from __future__ import annotations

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
from advisor.schemas.financials import FinancialSnapshot
from advisor.schemas.market import EstimateSet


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

from __future__ import annotations

import pytest
from pydantic import ValidationError

from advisor.config import EngineConfig
from advisor.engine.estimates import estimate_earnings
from advisor.engine.valuation import (
    MultipleBenchmark,
    classify_company,
    ev_ebitda_value,
    pbr_value,
    peg,
    per_value,
    psr_value,
    select_conservative_multiple,
    value_company,
)
from advisor.schemas.financials import FinancialSnapshot


class TestFormulas:
    def test_per_value(self) -> None:
        assert per_value(5.0, 20.0) == pytest.approx(100.0)

    def test_psr_value(self) -> None:
        # (예상 매출 × 적정 PSR) ÷ 발행 주식수
        assert psr_value(1000.0, 4.0, 50.0) == pytest.approx(80.0)

    def test_pbr_value(self) -> None:
        assert pbr_value(book_value=2000.0, pbr=1.2, shares=100.0) == pytest.approx(24.0)

    def test_ev_ebitda_value_subtracts_net_debt(self) -> None:
        assert ev_ebitda_value(100.0, 10.0, net_debt=200.0, shares=40.0) == pytest.approx(20.0)

    @pytest.mark.parametrize(("per", "growth", "expected"), [(30.0, 0.15, 2.0), (30.0, 0.0, None)])
    def test_peg(self, per: float, growth: float, expected: float | None) -> None:
        assert peg(per, growth) == (pytest.approx(expected) if expected else None)

    def test_formulas_reject_non_positive_shares(self) -> None:
        with pytest.raises(ValueError):
            psr_value(1000.0, 4.0, 0.0)


class TestConservativeMultiple:
    def test_picks_lower_of_peer_and_history(self) -> None:
        bench = MultipleBenchmark(peer_avg=25.0, history_5y_avg=22.0, basis="forward")
        assert select_conservative_multiple(bench) == (22.0, "history")

    def test_user_override_wins(self) -> None:
        bench = MultipleBenchmark(peer_avg=25.0, history_5y_avg=22.0, basis="forward", user=18.0)
        assert select_conservative_multiple(bench) == (18.0, "user")

    def test_requires_at_least_one_source(self) -> None:
        with pytest.raises(ValidationError):
            MultipleBenchmark(basis="forward")

    def test_trailing_basis_rejected_for_forward_multiples(self) -> None:
        bench = MultipleBenchmark(peer_avg=25.0, basis="trailing")
        with pytest.raises(ValueError, match="Forward"):
            bench.require_basis("forward")


class TestClassify:
    @pytest.mark.parametrize(
        ("sector", "net_income", "expected"),
        [
            ("Financial Services", 100.0, "financial"),
            ("Industrials", 100.0, "industrial"),
            ("Technology", -5.0, "unprofitable_growth"),
            ("Technology", 50.0, "profitable_growth"),
            (None, 50.0, "profitable_growth"),
        ],
    )
    def test_classify(self, sector: str | None, net_income: float, expected: str) -> None:
        company_type, reason = classify_company(sector, net_income)
        assert company_type == expected
        assert reason


class TestValueCompany:
    def test_profitable_growth_band_uses_forward_per(
        self, growth_company: FinancialSnapshot
    ) -> None:
        # Arrange
        config = EngineConfig()
        estimate = estimate_earnings(growth_company, config)
        bench = MultipleBenchmark(peer_avg=30.0, history_5y_avg=25.0, basis="forward")
        # Act
        result = value_company(growth_company, estimate, bench)
        # Assert
        assert result.company_type == "profitable_growth"
        assert result.primary_multiple == "forward_per"
        assert result.applied_multiple == 25.0
        assert result.fair_value_mid == pytest.approx(estimate.scenarios["base"].forward_eps * 25)
        assert result.fair_value_low < result.fair_value_mid < result.fair_value_high
        assert result.supplementary["peg"] is not None

    def test_unprofitable_uses_psr(self, burning_biotech: FinancialSnapshot) -> None:
        estimate = estimate_earnings(burning_biotech, EngineConfig())
        bench = MultipleBenchmark(peer_avg=8.0, basis="forward")
        result = value_company(burning_biotech, estimate, bench)
        assert result.primary_multiple == "forward_psr"
        expected = estimate.scenarios["base"].revenue * 8.0 / 104.0
        assert result.fair_value_mid == pytest.approx(expected)

    def test_financial_uses_pbr(self, growth_company: FinancialSnapshot) -> None:
        bank = growth_company.model_copy(update={"sector": "Financial Services"})
        estimate = estimate_earnings(bank, EngineConfig())
        result = value_company(bank, estimate, MultipleBenchmark(peer_avg=1.0, basis="trailing"))
        assert result.primary_multiple == "pbr"
        assert result.fair_value_mid == pytest.approx(1500.0 / 104.0)

    def test_industrial_uses_ev_ebitda(self, growth_company: FinancialSnapshot) -> None:
        firm = growth_company.model_copy(update={"sector": "Industrials"})
        estimate = estimate_earnings(firm, EngineConfig())
        result = value_company(firm, estimate, MultipleBenchmark(peer_avg=10.0, basis="trailing"))
        assert result.primary_multiple == "ev_ebitda"
        assert result.fair_value_mid == pytest.approx((260 * 10 - (250 - 500)) / 104)

    def test_price_position(self, growth_company: FinancialSnapshot) -> None:
        estimate = estimate_earnings(growth_company, EngineConfig())
        bench = MultipleBenchmark(peer_avg=1.0, basis="forward")
        result = value_company(growth_company, estimate, bench)
        assert result.price_position == "above_band"
        assert result.upside_mid_pct < 0

    def test_forward_multiple_with_trailing_benchmark_is_rejected(
        self, growth_company: FinancialSnapshot
    ) -> None:
        estimate = estimate_earnings(growth_company, EngineConfig())
        with pytest.raises(ValueError, match="Forward"):
            value_company(
                growth_company, estimate, MultipleBenchmark(peer_avg=20, basis="trailing")
            )

    def test_type_override(self, growth_company: FinancialSnapshot) -> None:
        estimate = estimate_earnings(growth_company, EngineConfig())
        bench = MultipleBenchmark(peer_avg=5.0, basis="forward")
        result = value_company(growth_company, estimate, bench, force_type="unprofitable_growth")
        assert result.primary_multiple == "forward_psr"
        assert "override" in result.classification_reason


class TestValuationWarnings:
    """적정가가 현재가의 2배를 넘으면 경기 정점 실적을 연장했을 위험을 경고한다 (삼성전자 사례)."""

    def test_extreme_upside_warns(self, growth_company: FinancialSnapshot) -> None:
        # Arrange: 현재가 100, 적용 PER 50배 → 적정가 중간값이 200을 훌쩍 넘는다
        estimate = estimate_earnings(growth_company, EngineConfig())
        bench = MultipleBenchmark(user=50.0, basis="forward")

        # Act
        result = value_company(growth_company, estimate, bench)

        # Assert
        assert result.upside_mid_pct > 100
        assert any("2배" in w for w in result.warnings)

    def test_normal_upside_no_warning(self, growth_company: FinancialSnapshot) -> None:
        estimate = estimate_earnings(growth_company, EngineConfig())
        bench = MultipleBenchmark(user=10.0, basis="forward")
        result = value_company(growth_company, estimate, bench)
        assert result.upside_mid_pct < 100
        assert result.warnings == ()


class TestNormalizedValue:
    def test_per_company_reports_normalized_fair_value(
        self, growth_company: FinancialSnapshot
    ) -> None:
        # Arrange
        estimate = estimate_earnings(growth_company, EngineConfig())
        bench = MultipleBenchmark(user=20.0, basis="forward")

        # Act
        result = value_company(growth_company, estimate, bench)

        # Assert
        assert estimate.normalized is not None
        assert result.normalized_fair_value == pytest.approx(estimate.normalized.forward_eps * 20)

    def test_psr_company_has_no_normalized_value(self, burning_biotech: FinancialSnapshot) -> None:
        estimate = estimate_earnings(burning_biotech, EngineConfig())
        result = value_company(
            burning_biotech, estimate, MultipleBenchmark(peer_avg=8.0, basis="forward")
        )
        assert result.normalized_fair_value is None

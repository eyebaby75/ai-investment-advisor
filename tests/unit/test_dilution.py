from __future__ import annotations

from datetime import date

import pytest

from advisor.engine.dilution import (
    buyback_effectiveness,
    classify_offerings,
    compute_dilution,
    dilution_rate,
    fully_diluted_shares,
)
from advisor.schemas.filings import OfferingEvent
from advisor.schemas.financials import FinancialSnapshot
from tests.conftest import make_period

AS_OF = date(2025, 1, 15)


def offering(
    filed: date, new: float = 10.0, after: float = 110.0, use: str = "general"
) -> OfferingEvent:
    return OfferingEvent(filed=filed, new_shares=new, shares_after=after, use_of_proceeds=use)  # type: ignore[arg-type]


class TestFormulas:
    def test_dilution_rate_percent(self) -> None:
        # 희석률(%) = 신규 발행 ÷ 발행 후 총 주식수 × 100
        assert dilution_rate(10.0, 110.0) == pytest.approx(9.0909, rel=1e-4)

    def test_dilution_rate_rejects_invalid(self) -> None:
        with pytest.raises(ValueError):
            dilution_rate(10.0, 0.0)

    def test_fully_diluted_includes_sbc_and_cb(self) -> None:
        assert fully_diluted_shares(100.0, options_rsus=5.0, convertible_shares=8.0) == 113.0

    @pytest.mark.parametrize(
        ("amount", "prev", "curr", "expected"),
        [
            (50.0, 100.0, 97.0, "effective"),
            (50.0, 100.0, 101.0, "offset_by_sbc"),
            (0.0, 100.0, 97.0, "none"),
        ],
    )
    def test_buyback_effectiveness(
        self, amount: float, prev: float, curr: float, expected: str
    ) -> None:
        assert buyback_effectiveness(amount, prev, curr) == expected


class TestOfferingProfile:
    def test_repeated_offerings_with_short_runway_are_survival(self) -> None:
        events = (offering(date(2024, 3, 1)), offering(date(2024, 9, 1)))
        profile, count = classify_offerings(events, AS_OF, runway_months=9.0)
        assert (profile, count) == ("survival", 2)

    def test_growth_use_of_proceeds(self) -> None:
        events = (offering(date(2024, 6, 1), use="growth"),)
        assert classify_offerings(events, AS_OF, runway_months=None) == ("growth", 1)

    def test_old_offerings_are_ignored(self) -> None:
        events = (offering(date(2022, 1, 1)),)
        assert classify_offerings(events, AS_OF, runway_months=5.0) == ("none", 0)

    def test_repeated_but_funded_is_neutral(self) -> None:
        events = (offering(date(2024, 3, 1)), offering(date(2024, 9, 1)))
        assert classify_offerings(events, AS_OF, runway_months=30.0) == ("neutral", 2)


class TestComputeDilution:
    def test_biotech_with_atm(self, burning_biotech: FinancialSnapshot) -> None:
        snapshot = burning_biotech.model_copy(
            update={
                "offerings": (offering(date(2024, 5, 1)), offering(date(2024, 11, 1), 11.0, 121.0)),
                "fetched_at": "2025-01-15T00:00:00Z",
            }
        )
        metrics = compute_dilution(snapshot, runway_months=8.0)
        assert metrics.offerings_last_12m == 2
        assert metrics.trailing_12m_dilution_pct == pytest.approx(10 / 110 * 100 + 11 / 121 * 100)
        assert metrics.offering_profile == "survival"

    def test_buyback_offset_by_sbc(self, growth_company: FinancialSnapshot) -> None:
        annual = (
            make_period(2023, shares_diluted=100.0),
            make_period(2024, shares_diluted=101.0, buyback=-80.0, sbc=30.0),
        )
        metrics = compute_dilution(growth_company.model_copy(update={"annual": annual}), None)
        assert metrics.buyback_effectiveness == "offset_by_sbc"
        assert metrics.share_count_change_pct == pytest.approx(1.0)
        assert metrics.fully_diluted_shares == pytest.approx(101.0)

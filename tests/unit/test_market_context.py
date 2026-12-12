from __future__ import annotations

import pytest

from advisor.engine.market_context import average_multiple, macro_indicator, series_change


class TestAverageMultiple:
    def test_ignores_missing_and_non_positive(self) -> None:
        # Arrange: 적자 피어의 음수 PER, 결측은 평균에서 제외
        values = [20.0, None, -15.0, 30.0, float("nan")]
        # Act / Assert
        assert average_multiple(values) == (pytest.approx(25.0), 2)

    def test_requires_at_least_one_value(self) -> None:
        with pytest.raises(ValueError, match="peer"):
            average_multiple([None, -1.0])


class TestSeriesChange:
    def test_percent_change_over_lookback(self) -> None:
        closes = [100.0, 105.0, 110.0, 121.0]
        assert series_change(closes, 3) == pytest.approx(21.0)

    def test_insufficient_history(self) -> None:
        assert series_change([1.0, 2.0], 5) is None

    def test_macro_indicator(self) -> None:
        closes = [float(x) for x in range(100, 400)]
        indicator = macro_indicator("^TNX", "미국 10년물 금리", closes)
        assert indicator.last == 399.0
        assert indicator.change_3m_pct == pytest.approx((399 / 336 - 1) * 100)
        assert indicator.change_1y_pct == pytest.approx((399 / 147 - 1) * 100)

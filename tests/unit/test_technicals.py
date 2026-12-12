from __future__ import annotations

from datetime import date, timedelta

import pytest

from advisor.config import EngineConfig
from advisor.engine.technicals import (
    breakout_status,
    compute_technicals,
    divergence,
    fibonacci_retracement,
    higher_low,
    ma_support,
    resample,
    sma,
    stochastic,
    support_resistance_zones,
    trend_from_closes,
)
from advisor.schemas.market import PriceBar, PriceHistory
from tests.conftest import make_bars


def bars_from(closes: list[float], volumes: list[float] | None = None) -> tuple[PriceBar, ...]:
    return make_bars(closes, volumes).bars


class TestMovingAverages:
    def test_sma(self) -> None:
        assert sma([1, 2, 3, 4], 2) == (None, 1.5, 2.5, 3.5)

    def test_sma_rejects_bad_window(self) -> None:
        with pytest.raises(ValueError):
            sma([1, 2], 0)

    @pytest.mark.parametrize(
        ("closes", "expected"),
        [
            (list(range(1, 80)), "up"),
            (list(range(80, 1, -1)), "down"),
            ([10.0] * 80, "flat"),
            ([1.0, 2.0], "unknown"),
        ],
    )
    def test_trend(self, closes: list[float], expected: str) -> None:
        assert trend_from_closes(closes, 20) == expected


class TestResample:
    def test_weekly_aggregation(self) -> None:
        start = date(2024, 1, 1)  # 월요일
        bars = make_bars([1, 2, 3, 4, 5, 6, 7, 8], start=start).bars
        weekly = resample(bars, "weekly")
        assert len(weekly) == 2
        assert weekly[0].open == 1 and weekly[0].close == 7
        assert weekly[0].volume == 7_000_000
        assert weekly[1].close == 8

    def test_monthly_aggregation(self) -> None:
        bars = make_bars([1.0] * 40, start=date(2024, 1, 1)).bars
        assert len(resample(bars, "monthly")) == 2


class TestFibonacci:
    @pytest.mark.parametrize(
        ("price", "zone"), [(90.0, "shallow"), (60.0, "ideal"), (55.0, "deep"), (30.0, "broken")]
    )
    def test_zones(self, price: float, zone: str) -> None:
        ratio, result = fibonacci_retracement(0.0 + 20.0, 100.0, price)
        assert result == zone
        assert ratio == pytest.approx((100 - price) / 80)

    def test_invalid_swing(self) -> None:
        assert fibonacci_retracement(100.0, 100.0, 50.0) == (None, "unknown")

    def test_price_below_swing_low_is_broken_without_ratio(self) -> None:
        # 현재가가 스윙 저점 아래면 되돌림 비율(>100%)은 의미가 없다 (삼성전자 7.03 사례)
        assert fibonacci_retracement(99.0, 100.0, 92.0) == (None, "broken")


class TestStochastic:
    def test_overbought_at_top_of_range(self) -> None:
        k, d, state = stochastic(bars_from(list(range(1, 30))))
        assert k is not None and k > 80
        assert d is not None
        assert state == "overbought"

    def test_insufficient_data(self) -> None:
        assert stochastic(bars_from([1.0, 2.0])) == (None, None, "unknown")


class TestPatterns:
    def test_higher_low(self) -> None:
        closes = [10, 8, 6, 8, 10, 12, 10, 8, 10, 12, 14, 12, 10, 12, 14]
        assert higher_low([c * 0.99 for c in closes]) is True

    def test_lower_low(self) -> None:
        lows = [10, 8, 6, 8, 10, 8, 5, 8, 10]
        assert higher_low(lows) is False

    def test_bearish_divergence(self) -> None:
        closes = [1.0, 2, 3, 4, 5, 4, 3, 4, 5, 6]
        osc = [10.0, 20, 30, 40, 90, 50, 40, 50, 60, 70]
        assert divergence(closes, osc, lookback=10) == "bearish"

    def test_no_divergence(self) -> None:
        values = [1.0, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        assert divergence(values, values, lookback=10) == "none"

    def test_ma_support(self) -> None:
        bars = bars_from([100.0] * 25)
        assert ma_support(bars, 20) is True

    def test_support_and_resistance(self) -> None:
        closes = [100, 95, 90, 95, 100, 110, 120, 110, 100, 95, 91, 95, 100, 110, 119, 110, 105]
        support, resistance = support_resistance_zones(
            bars_from([float(c) for c in closes]), window=2
        )
        assert support and resistance
        assert all(s < 105 for s in support)
        assert all(r > 105 for r in resistance)


class TestBreakout:
    def _series(self, after: list[float]) -> tuple[PriceBar, ...]:
        closes = [95.0] * 25 + after
        volumes = [1_000_000.0] * 25 + [3_000_000.0] + [1_000_000.0] * (len(after) - 1)
        return bars_from(closes, volumes)

    def test_confirmed_after_five_days(self) -> None:
        status, days = breakout_status(self._series([101, 102, 103, 102, 104, 105]), 100.0, 1.5, 5)
        assert (status, days) == ("confirmed", 6)

    def test_failed_when_closing_below_within_five_days(self) -> None:
        status, _ = breakout_status(self._series([101, 102, 99, 103]), 100.0, 1.5, 5)
        assert status == "failed"

    def test_pending(self) -> None:
        assert breakout_status(self._series([101, 102]), 100.0, 1.5, 5) == ("pending", 2)

    def test_no_breakout_without_volume(self) -> None:
        closes = [95.0] * 25 + [101.0, 102.0]
        assert breakout_status(bars_from(closes), 100.0, 1.5, 5) == ("none", 0)


class TestCompute:
    def test_uptrend_snapshot(self) -> None:
        start = date(2020, 1, 1)
        bars = tuple(
            PriceBar(
                day=start + timedelta(days=i),
                open=50 + i * 0.1,
                high=50 + i * 0.1 + 1,
                low=50 + i * 0.1 - 1,
                close=50 + i * 0.1,
                volume=1e6,
            )
            for i in range(800)
        )
        signals = compute_technicals(PriceHistory(bars=bars), EngineConfig())
        assert signals.daily_trend == "up"
        assert signals.weekly_trend == "up"
        assert signals.monthly_trend == "up"
        assert signals.sma200 is not None
        assert signals.breakout_status == "none"

    def test_short_history_is_unknown(self) -> None:
        signals = compute_technicals(make_bars([10.0] * 10), EngineConfig())
        assert signals.monthly_trend == "unknown"
        assert signals.sma200 is None

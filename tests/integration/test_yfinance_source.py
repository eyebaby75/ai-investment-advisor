from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd
import pytest

from advisor.errors import DataUnavailableError
from advisor.io.yfinance_source import (
    build_snapshot,
    estimates_from,
    frames_to_periods,
    history_to_prices,
)

COLS = [pd.Timestamp("2024-12-31"), pd.Timestamp("2023-12-31")]  # yfinance: 최신 열이 먼저


def frame(rows: dict[str, list[float | None]]) -> pd.DataFrame:
    return pd.DataFrame(rows, index=COLS).T


INCOME = frame(
    {
        "Total Revenue": [1200.0, 1000.0],
        "Gross Profit": [720.0, 580.0],
        "Operating Income": [250.0, 180.0],
        "Selling General And Administration": [350.0, 300.0],
        "Research And Development": [120.0, 100.0],
        "Net Income": [190.0, 140.0],
        "EBITDA": [300.0, 230.0],
        "Basic Average Shares": [100.0, 100.0],
        "Diluted Average Shares": [104.0, 103.0],
    }
)
BALANCE = frame(
    {
        "Cash And Cash Equivalents": [500.0, 400.0],
        "Current Assets": [900.0, 800.0],
        "Current Liabilities": [450.0, 420.0],
        "Inventory": [100.0, 90.0],
        "Net PPE": [400.0, 380.0],
        "Long Term Debt": [200.0, 210.0],
        "Total Debt": [250.0, 260.0],
        "Retained Earnings": [1100.0, 950.0],
        "Stockholders Equity": [1500.0, 1350.0],
    }
)
CASHFLOW = frame(
    {
        "Operating Cash Flow": [260.0, 200.0],
        "Capital Expenditure": [-70.0, -60.0],
        "Stock Based Compensation": [25.0, 20.0],
        "Repurchase Of Capital Stock": [-40.0, None],
    }
)


class FakeProvider:
    def __init__(self, info: dict[str, Any] | None = None, empty: bool = False) -> None:
        self._info = info or {
            "sector": "Technology",
            "industry": "Software",
            "financialCurrency": "USD",
        }
        self._empty = empty

    def statement(self, kind: str, quarterly: bool) -> pd.DataFrame:
        if self._empty or quarterly:
            return pd.DataFrame()
        return {"income": INCOME, "balance": BALANCE, "cashflow": CASHFLOW}[kind]

    def history(self) -> pd.DataFrame:
        idx = pd.date_range("2024-01-01", periods=5, freq="D")
        return pd.DataFrame(
            {
                "Open": [1, 2, 3, 4, 5],
                "High": [2, 3, 4, 5, 6],
                "Low": [0.5, 1, 2, 3, 4],
                "Close": [1.5, 2.5, 3.5, 4.5, 5.5],
                "Volume": [10, 20, 30, 40, 50],
            },
            index=idx,
        )

    def info(self) -> dict[str, Any]:
        return self._info

    def eps_trend(self) -> pd.DataFrame | None:
        return pd.DataFrame(
            {
                "current": [5.0],
                "7daysAgo": [4.9],
                "30daysAgo": [4.8],
                "60daysAgo": [4.7],
                "90daysAgo": [4.6],
            },
            index=["+1y"],
        )

    def earnings_history(self) -> pd.DataFrame | None:
        return pd.DataFrame({"surprisePercent": [0.02, -0.01]})


class TestMapping:
    def test_periods_are_oldest_first_and_normalised(self) -> None:
        periods, gaps = frames_to_periods(INCOME, BALANCE, CASHFLOW, "annual")
        assert [p.period_end.year for p in periods] == [2023, 2024]
        latest = periods[-1]
        assert latest.revenue == 1200.0
        assert latest.capex == 70.0
        assert latest.buyback == 40.0
        assert latest.shares_diluted == 104.0
        assert gaps == ()

    def test_missing_optional_fields_are_reported(self) -> None:
        income = INCOME.drop(index=["Research And Development"])
        periods, gaps = frames_to_periods(income, BALANCE, CASHFLOW, "annual")
        assert periods[-1].rnd == 0.0
        assert any("rnd" in g for g in gaps)

    def test_period_without_revenue_is_dropped(self) -> None:
        income = INCOME.copy()
        income.loc["Total Revenue", COLS[1]] = float("nan")
        periods, gaps = frames_to_periods(income, BALANCE, CASHFLOW, "annual")
        assert len(periods) == 1
        assert any("2023-12-31" in g for g in gaps)

    def test_history_to_prices(self) -> None:
        prices = history_to_prices(FakeProvider().history())
        assert len(prices.bars) == 5
        assert prices.last_close == 5.5

    def test_empty_history_raises(self) -> None:
        with pytest.raises(DataUnavailableError):
            history_to_prices(pd.DataFrame())

    def test_estimates(self) -> None:
        provider = FakeProvider()
        est = estimates_from(provider.eps_trend(), provider.earnings_history())
        assert est is not None
        assert est.eps_trend == (4.6, 4.7, 4.8, 4.9, 5.0)
        assert est.next_fy_eps == 5.0
        assert est.last_surprise_pct == -0.01

    def test_estimates_missing(self) -> None:
        assert estimates_from(None, None) is None


class TestBuildSnapshot:
    def test_builds_validated_snapshot(self) -> None:
        now = datetime(2025, 1, 15, tzinfo=UTC)
        snapshot = build_snapshot("aapl", FakeProvider(), now=now)
        assert snapshot.ticker == "AAPL"
        assert snapshot.sector == "Technology"
        assert len(snapshot.annual) == 2
        assert len(snapshot.snapshot_id) == 16
        assert snapshot.estimates is not None

    def test_snapshot_id_is_deterministic(self) -> None:
        now = datetime(2025, 1, 15, tzinfo=UTC)
        a = build_snapshot("AAPL", FakeProvider(), now=now)
        b = build_snapshot("AAPL", FakeProvider(), now=now)
        assert a.snapshot_id == b.snapshot_id

    def test_no_financials_raises(self) -> None:
        with pytest.raises(DataUnavailableError, match="재무제표"):
            build_snapshot("AAPL", FakeProvider(empty=True), now=datetime(2025, 1, 1, tzinfo=UTC))

    def test_korean_ticker_currency(self) -> None:
        provider = FakeProvider(info={"sector": "Technology", "financialCurrency": "KRW"})
        snapshot = build_snapshot("005930.KS", provider, now=datetime(2025, 1, 1, tzinfo=UTC))
        assert snapshot.currency == "KRW"


class TestKoreanShareClasses:
    """삼성전자: 평균 주식수가 없고, 대차대조표 보통주 수가 우선주를 넣었다 뺐다 한다."""

    def _frames(self, ordinary: list[float], preferred: float) -> tuple[pd.DataFrame, ...]:
        income = INCOME.drop(index=["Basic Average Shares", "Diluted Average Shares"])
        balance = BALANCE.copy()
        balance.loc["Ordinary Shares Number"] = ordinary
        balance.loc["Preferred Shares Number"] = [preferred, preferred]
        return income, balance, CASHFLOW

    def test_missing_preferred_shares_are_added(self) -> None:
        # Arrange: 2024는 우선주 823 포함(6630), 2023은 보통주만(5970).
        # 한국 EPS는 보통주+우선주 기준이므로 빠진 기간에 우선주를 더해 맞춘다.
        income, balance, cashflow = self._frames([6630.0, 5970.0], 823.0)

        # Act
        periods, gaps = frames_to_periods(income, balance, cashflow, "annual")

        # Assert
        assert [p.shares_diluted for p in periods] == [6793.0, 6630.0]
        assert gaps == ("2023-12-31(annual): 주식수에 우선주 누락 - 보통주+우선주 기준으로 보정",)

    def test_consistent_series_is_untouched(self) -> None:
        income, balance, cashflow = self._frames([5940.0, 5970.0], 823.0)
        periods, gaps = frames_to_periods(income, balance, cashflow, "annual")
        assert [p.shares_diluted for p in periods] == [5970.0, 5940.0]
        assert gaps == ()

    def test_no_preferred_row_is_untouched(self) -> None:
        income = INCOME.drop(index=["Basic Average Shares", "Diluted Average Shares"])
        balance = BALANCE.copy()
        balance.loc["Ordinary Shares Number"] = [6630.0, 5970.0]
        periods, _ = frames_to_periods(income, balance, CASHFLOW, "annual")
        assert [p.shares_diluted for p in periods] == [5970.0, 6630.0]

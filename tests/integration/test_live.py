"""실제 API 호출 확인용. 기본 실행에서 제외: pytest -m live"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from advisor.io.yfinance_source import YFinanceProvider, build_snapshot


@pytest.mark.live
@pytest.mark.parametrize("ticker", ["AAPL", "005930.KS"])
def test_yfinance_snapshot(ticker: str) -> None:
    snapshot = build_snapshot(ticker, YFinanceProvider(ticker), now=datetime.now(UTC))
    assert snapshot.annual
    assert snapshot.price.last_close > 0

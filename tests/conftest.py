"""공통 픽스처: 가상 기업 데이터 (실제 기업 아님) 와 네트워크 차단."""

from __future__ import annotations

import socket
from collections.abc import Iterator
from datetime import date, timedelta
from typing import Any

import pytest

from advisor.schemas.financials import FinancialSnapshot, PeriodFinancials
from advisor.schemas.market import PriceBar, PriceHistory


@pytest.fixture(autouse=True)
def _block_network(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """live 마커가 없는 테스트에서는 외부 소켓 연결을 차단한다."""
    if request.node.get_closest_marker("live"):
        yield
        return

    def _guard(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("network access is blocked in tests")

    monkeypatch.setattr(socket.socket, "connect", _guard)
    yield


def make_period(year: int, **overrides: float | None) -> PeriodFinancials:
    base: dict[str, Any] = {
        "period_end": date(year, 12, 31),
        "period_type": "annual",
        "revenue": 1000.0,
        "gross_profit": 600.0,
        "operating_income": 200.0,
        "sga": 300.0,
        "rnd": 100.0,
        "net_income": 150.0,
        "cash_and_equivalents": 500.0,
        "current_assets": 900.0,
        "current_liabilities": 450.0,
        "inventory": 100.0,
        "ppe_net": 400.0,
        "long_term_debt": 200.0,
        "total_debt": 250.0,
        "retained_earnings": 1000.0,
        "total_equity": 1500.0,
        "ebitda": 260.0,
        "cfo": 220.0,
        "capex": 60.0,
        "shares_basic": 100.0,
        "shares_diluted": 104.0,
        "sbc": 20.0,
    }
    base.update(overrides)
    return PeriodFinancials(**base)


def make_quarter(end: date, **overrides: float | None) -> PeriodFinancials:
    period = make_period(end.year, **overrides)
    return period.model_copy(update={"period_end": end, "period_type": "quarterly"})


def make_bars(
    closes: list[float], volumes: list[float] | None = None, start: date = date(2024, 1, 1)
) -> PriceHistory:
    vols = volumes or [1_000_000.0] * len(closes)
    bars = tuple(
        PriceBar(
            day=start + timedelta(days=i),
            open=c,
            high=c * 1.01,
            low=c * 0.99,
            close=c,
            volume=v,
        )
        for i, (c, v) in enumerate(zip(closes, vols, strict=True))
    )
    return PriceHistory(bars=bars)


@pytest.fixture
def growth_company() -> FinancialSnapshot:
    """흑자 성장주: 매출 20%씩 성장, GP 마진 상승."""
    annual = (
        make_period(
            2021,
            revenue=1000.0,
            gross_profit=580.0,
            operating_income=150.0,
            net_income=110.0,
            retained_earnings=800.0,
            cfo=180.0,
            capex=50.0,
        ),
        make_period(
            2022,
            revenue=1200.0,
            gross_profit=708.0,
            operating_income=200.0,
            net_income=150.0,
            retained_earnings=950.0,
            cfo=230.0,
            capex=60.0,
        ),
        make_period(
            2023,
            revenue=1440.0,
            gross_profit=864.0,
            operating_income=270.0,
            net_income=205.0,
            retained_earnings=1155.0,
            cfo=300.0,
            capex=70.0,
        ),
        make_period(
            2024,
            revenue=1728.0,
            gross_profit=1054.0,
            operating_income=360.0,
            net_income=275.0,
            retained_earnings=1430.0,
            cfo=390.0,
            capex=80.0,
        ),
    )
    return FinancialSnapshot(
        snapshot_id="a" * 16,
        ticker="GROW",
        fetched_at="2025-01-15T00:00:00Z",
        source=("fixture",),
        currency="USD",
        sector="Technology",
        industry="Software",
        annual=annual,
        quarterly=(),
        price=make_bars([100.0] * 30),
        estimates=None,
        filings=(),
    )


@pytest.fixture
def burning_biotech() -> FinancialSnapshot:
    """적자 바이오: 분기 FCF -30, 현금 270 → 런웨이 27개월."""
    quarters = tuple(
        make_quarter(
            d,
            revenue=10.0,
            gross_profit=5.0,
            operating_income=-35.0,
            net_income=-35.0,
            cfo=-25.0,
            capex=5.0,
            cash_and_equivalents=270.0,
            inventory=None,
        )
        for d in (date(2024, 3, 31), date(2024, 6, 30), date(2024, 9, 30), date(2024, 12, 31))
    )
    annual = (
        make_period(
            2023,
            revenue=30.0,
            gross_profit=15.0,
            operating_income=-150.0,
            net_income=-150.0,
            cfo=-110.0,
            capex=20.0,
            cash_and_equivalents=400.0,
        ),
        make_period(
            2024,
            revenue=40.0,
            gross_profit=20.0,
            operating_income=-140.0,
            net_income=-140.0,
            cfo=-100.0,
            capex=20.0,
            cash_and_equivalents=270.0,
        ),
    )
    return FinancialSnapshot(
        snapshot_id="b" * 16,
        ticker="BURN",
        fetched_at="2025-01-15T00:00:00Z",
        source=("fixture",),
        currency="USD",
        sector="Healthcare",
        industry="Biotechnology",
        annual=annual,
        quarterly=quarters,
        price=make_bars([10.0] * 30),
        estimates=None,
        filings=(),
    )

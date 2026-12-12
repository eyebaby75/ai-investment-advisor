"""희석률, 완전 희석 주식수, 자사주 실효성, 증자 성격 분류 (순수 함수)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Literal

from advisor.engine.fundamentals import growth_rate
from advisor.schemas.filings import OfferingEvent
from advisor.schemas.financials import FinancialSnapshot
from advisor.schemas.metrics import DilutionMetrics

LOOKBACK = timedelta(days=365)
SURVIVAL_RUNWAY_MONTHS = 12.0
SURVIVAL_MIN_OFFERINGS = 2
BuybackEffect = Literal["effective", "offset_by_sbc", "none"]
OfferingProfile = Literal["none", "growth", "neutral", "survival"]


def dilution_rate(new_shares: float, shares_after: float) -> float:
    """희석률(%) = 신규 발행 주식수 ÷ 발행 후 총 주식수 × 100."""
    if shares_after <= 0 or new_shares < 0 or new_shares > shares_after:
        raise ValueError("invalid share counts for dilution")
    return new_shares / shares_after * 100


def fully_diluted_shares(
    basic: float, options_rsus: float = 0.0, convertible_shares: float = 0.0
) -> float:
    """기본 주식수 + 옵션·RSU(SBC) + CB 전환 가능 주식."""
    return basic + options_rsus + convertible_shares


def buyback_effectiveness(amount: float, shares_prev: float, shares_curr: float) -> BuybackEffect:
    """매입했는데 희석 주식수가 줄지 않았다면 SBC 상쇄용으로 본다."""
    if amount <= 0:
        return "none"
    return "effective" if shares_curr < shares_prev else "offset_by_sbc"


def recent_offerings(events: Sequence[OfferingEvent], as_of: date) -> tuple[OfferingEvent, ...]:
    return tuple(e for e in events if as_of - LOOKBACK <= e.filed <= as_of)


def classify_offerings(
    events: Sequence[OfferingEvent], as_of: date, runway_months: float | None
) -> tuple[OfferingProfile, int]:
    """12개월 내 2회 이상 + 런웨이 12개월 미만이면 생존형 증자."""
    recent = recent_offerings(events, as_of)
    if not recent:
        return "none", 0
    short_runway = runway_months is not None and runway_months < SURVIVAL_RUNWAY_MONTHS
    if len(recent) >= SURVIVAL_MIN_OFFERINGS and short_runway:
        return "survival", len(recent)
    if all(e.use_of_proceeds == "growth" for e in recent):
        return "growth", len(recent)
    return "neutral", len(recent)


def compute_dilution(
    snapshot: FinancialSnapshot,
    runway_months: float | None,
    options_rsus: float = 0.0,
    convertible_shares: float = 0.0,
) -> DilutionMetrics:
    as_of = snapshot.fetched_at.date()
    recent = recent_offerings(snapshot.offerings, as_of)
    pcts = tuple(dilution_rate(e.new_shares, e.shares_after) for e in snapshot.offerings)
    profile, count = classify_offerings(snapshot.offerings, as_of, runway_months)
    annual = snapshot.annual
    latest = annual[-1] if annual else None
    change = (
        growth_rate(annual[-2].shares_diluted, annual[-1].shares_diluted)
        if len(annual) >= 2
        else None
    )
    effect: BuybackEffect = (
        buyback_effectiveness(latest.buyback, annual[-2].shares_diluted, latest.shares_diluted)
        if latest is not None and len(annual) >= 2
        else "none"
    )
    return DilutionMetrics(
        offering_dilution_pct=pcts,
        trailing_12m_dilution_pct=sum(dilution_rate(e.new_shares, e.shares_after) for e in recent),
        fully_diluted_shares=fully_diluted_shares(
            latest.shares_diluted if latest else 0.0, options_rsus, convertible_shares
        ),
        share_count_change_pct=None if change is None else change * 100,
        buyback_effectiveness=effect,
        offering_profile=profile,
        offerings_last_12m=count,
    )

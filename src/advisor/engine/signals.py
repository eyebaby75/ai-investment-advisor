"""충돌 규칙 입력 중 엔진 지표로 객관적으로 정할 수 있는 값을 판정한다 (순수 함수)."""

from __future__ import annotations

from advisor.schemas.common import FrozenModel
from advisor.schemas.metrics import (
    CashFlowMetrics,
    FundamentalMetrics,
    PeakOutCheck,
    TechnicalSignals,
    ValuationResult,
)

QUALITY_FCF_YEARS = 3


class SignalInputs(FrozenModel):
    fund: FundamentalMetrics
    cash: CashFlowMetrics
    peak: PeakOutCheck
    tech: TechnicalSignals
    val: ValuationResult | None = None


class DerivedSignals(FrozenModel):
    """values: ConflictInputs 필드 이름 → 판정(None = 확인 불가). basis: 판정에 쓴 근거 경로."""

    values: dict[str, bool | None]
    basis: dict[str, tuple[str, ...]]


def _quality(fund: FundamentalMetrics, cash: CashFlowMetrics) -> bool | None:
    """GP 마진이 하락 추세가 아니고 최근 3년 FCF가 모두 양수."""
    if fund.gross_margin_trend == "unknown" or len(cash.fcf) < QUALITY_FCF_YEARS:
        return None
    recent = cash.fcf[-QUALITY_FCF_YEARS:]
    return fund.gross_margin_trend != "down" and all(f > 0 for f in recent)


def _last(series: tuple[float | None, ...]) -> float | None:
    return series[-1] if series else None


def _strong_earnings(peak: PeakOutCheck) -> bool | None:
    revenue, eps = _last(peak.revenue_yoy), _last(peak.eps_yoy)
    if revenue is None or eps is None:
        return None
    return revenue > 0 and eps > 0


def _deteriorating(inputs: SignalInputs) -> bool:
    both_down = inputs.fund.gross_margin_trend == "down" and inputs.cash.fcf_trend == "down"
    return inputs.peak.verdict == "peakout" or both_down


def _price_flags(val: ValuationResult | None) -> dict[str, bool | None]:
    if val is None:
        return {"expensive": None, "cheap": None, "fair_price": None}
    return {
        "expensive": val.price_position == "above_band",
        "cheap": val.price_position == "below_band",
        "fair_price": val.price_position == "in_band",
    }


BASIS: dict[str, tuple[str, ...]] = {
    "quality_good": ("fundamentals.gross_margin_trend", "cashflow.fcf"),
    "strong_earnings": ("peakout.revenue_yoy", "peakout.eps_yoy"),
    "deteriorating": ("peakout.verdict", "fundamentals.gross_margin_trend", "cashflow.fcf_trend"),
    "downtrend": ("technicals.daily_trend", "technicals.weekly_trend"),
    "price_falling": ("technicals.daily_trend",),
}
PRICE_BASIS = ("valuation.price_position",)


def derive_signals(inputs: SignalInputs) -> DerivedSignals:
    tech = inputs.tech
    values: dict[str, bool | None] = {
        "quality_good": _quality(inputs.fund, inputs.cash),
        "strong_earnings": _strong_earnings(inputs.peak),
        "deteriorating": _deteriorating(inputs),
        "downtrend": tech.daily_trend == "down" and tech.weekly_trend == "down",
        "price_falling": tech.daily_trend == "down",
        **_price_flags(inputs.val),
    }
    basis = dict(BASIS)
    if inputs.val is not None:
        basis.update({k: PRICE_BASIS for k in ("expensive", "cheap", "fair_price")})
    return DerivedSignals(values=values, basis=basis)

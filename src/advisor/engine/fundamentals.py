"""손익·재무상태표 체력 지표 (순수 함수)."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise

from advisor.config import EngineConfig
from advisor.schemas.common import Trend
from advisor.schemas.financials import FinancialSnapshot, PeriodFinancials
from advisor.schemas.metrics import FundamentalMetrics

MIN_TREND_POINTS = 3


def safe_div(numerator: float, denominator: float) -> float | None:
    return None if denominator == 0 else numerator / denominator


def growth_rate(prev: float, curr: float) -> float | None:
    """기준값이 0 이하이면 성장률을 정의하지 않는다."""
    return None if prev <= 0 else (curr - prev) / prev


def growth_series(values: Sequence[float]) -> tuple[float | None, ...]:
    if not values:
        return ()
    return (None, *(growth_rate(a, b) for a, b in pairwise(values)))


def trend_of(values: Sequence[float | None], tolerance: float, *, relative: bool = False) -> Trend:
    """첫 값 대비 마지막 값의 변화로 추세를 판정한다 (결측이 있으면 unknown)."""
    if len(values) < MIN_TREND_POINTS or any(v is None for v in values):
        return "unknown"
    first, last = float(values[0]), float(values[-1])  # type: ignore[arg-type]
    change = (last - first) / abs(first) if relative and first != 0 else last - first
    if change > tolerance:
        return "up"
    if change < -tolerance:
        return "down"
    return "flat"


def gross_margin(period: PeriodFinancials) -> float | None:
    return safe_div(period.gross_profit, period.revenue) if period.revenue > 0 else None


def current_ratio(period: PeriodFinancials) -> float | None:
    return safe_div(period.current_assets, period.current_liabilities)


def net_cash(period: PeriodFinancials) -> float:
    return period.cash_and_equivalents - period.total_debt


def operating_leverage(prev: PeriodFinancials, curr: PeriodFinancials) -> float | None:
    revenue_growth = growth_rate(prev.revenue, curr.revenue)
    income_growth = growth_rate(prev.operating_income, curr.operating_income)
    if revenue_growth is None or income_growth is None or revenue_growth <= 0:
        return None
    return income_growth / revenue_growth


def inventory_buildup(periods: Sequence[PeriodFinancials], streak: int = 2) -> bool | None:
    """재고 증가율이 매출 증가율을 streak 기간 연속 앞서면 누적으로 본다."""
    if len(periods) < streak + 1 or any(p.inventory is None for p in periods):
        return None
    recent = periods[-(streak + 1) :]
    for prev, curr in pairwise(recent):
        inv_growth = growth_rate(prev.inventory or 0.0, curr.inventory or 0.0)
        rev_growth = growth_rate(prev.revenue, curr.revenue)
        if inv_growth is None or rev_growth is None or inv_growth <= rev_growth:
            return False
    return True


def revenue_to_ppe(period: PeriodFinancials) -> float | None:
    if period.ppe_net is None or period.ppe_net <= 0:
        return None
    return period.revenue / period.ppe_net


def retained_earnings_rising(periods: Sequence[PeriodFinancials]) -> bool | None:
    if len(periods) < 2:
        return None
    values = [p.retained_earnings for p in periods]
    return all(b > a for a, b in pairwise(values))


def _pricing_power(growth: Sequence[float | None], margin_trend: Trend) -> bool | None:
    latest = growth[-1] if growth else None
    if latest is None or margin_trend == "unknown":
        return None
    return latest > 0 and margin_trend in ("up", "flat")


def compute_fundamentals(snapshot: FinancialSnapshot, config: EngineConfig) -> FundamentalMetrics:
    periods = snapshot.annual
    latest = periods[-1] if periods else None
    growth = growth_series([p.revenue for p in periods])
    margins = tuple(gross_margin(p) for p in periods)
    margin_trend = trend_of(margins, config.trend_flat_tolerance)
    ppe_ratios = tuple(revenue_to_ppe(p) for p in periods)
    leverage = operating_leverage(periods[-2], periods[-1]) if len(periods) >= 2 else None
    return FundamentalMetrics(
        periods=tuple(p.period_end for p in periods),
        revenue_growth=growth,
        gross_margins=margins,
        gross_margin_trend=margin_trend,
        pricing_power=_pricing_power(growth, margin_trend),
        operating_leverage=leverage,
        cost_efficiency=None if leverage is None else leverage > 1,
        current_ratio=current_ratio(latest) if latest else None,
        cash_and_equivalents=latest.cash_and_equivalents if latest else None,
        inventory_buildup=inventory_buildup(periods),
        revenue_to_ppe=ppe_ratios,
        ppe_efficiency_trend=trend_of(ppe_ratios, 0.05, relative=True),
        long_term_debt=latest.long_term_debt if latest else None,
        net_cash=net_cash(latest) if latest else None,
        retained_earnings_rising=retained_earnings_rising(periods),
    )

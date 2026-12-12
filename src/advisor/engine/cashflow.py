"""현금흐름: FCF, Burn Rate, 캐시 런웨이 (순수 함수)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from itertools import pairwise
from typing import Literal

from advisor.engine.fundamentals import trend_of
from advisor.schemas.financials import FinancialSnapshot, PeriodFinancials
from advisor.schemas.metrics import CashFlowMetrics

QUARTERS_TTM = 4
BurnBasis = Literal["quarterly_ttm", "annual", "none"]


def free_cash_flow(period: PeriodFinancials) -> float:
    """FCF = CFO − CapEx (CapEx는 스키마에서 양수로 정규화됨)."""
    return period.cfo - period.capex


def monthly_burn_rate(fcfs: Sequence[float], months_covered: int) -> float:
    """기간 FCF 합이 음수일 때 월평균 소진액, 아니면 0."""
    if months_covered <= 0:
        raise ValueError("months_covered must be positive")
    total = sum(fcfs)
    return -total / months_covered if total < 0 else 0.0


def cash_runway_months(cash: float, burn_rate: float) -> float | None:
    """소진이 없으면 None (런웨이 제약 없음)."""
    return None if burn_rate <= 0 else cash / burn_rate


def first_positive_after_negative(values: Sequence[float], ends: Sequence[date]) -> date | None:
    for (prev, curr), end in zip(pairwise(values), ends[1:], strict=True):
        if prev <= 0 < curr:
            return end
    return None


def _burn(snapshot: FinancialSnapshot) -> tuple[BurnBasis, float, float | None]:
    quarters = snapshot.quarterly[-QUARTERS_TTM:]
    if len(quarters) == QUARTERS_TTM:
        basis: BurnBasis = "quarterly_ttm"
        fcfs, latest = [free_cash_flow(q) for q in quarters], quarters[-1]
    elif snapshot.annual:
        basis, latest = "annual", snapshot.annual[-1]
        fcfs = [free_cash_flow(latest)]
    else:
        return "none", 0.0, None
    burn = monthly_burn_rate(fcfs, months_covered=12)
    return basis, burn, cash_runway_months(latest.cash_and_equivalents, burn)


def _leads(cfo_turn: date | None, fcf_turn: date | None) -> bool | None:
    """CFO가 FCF보다 먼저(또는 동시에) 흑자 전환했는가. 전환 이력이 없으면 None."""
    if cfo_turn is None:
        return None
    return fcf_turn is None or cfo_turn <= fcf_turn


def compute_cashflow(snapshot: FinancialSnapshot) -> CashFlowMetrics:
    periods = snapshot.annual
    ends = tuple(p.period_end for p in periods)
    fcfs = tuple(free_cash_flow(p) for p in periods)
    cfos = tuple(p.cfo for p in periods)
    cfo_turn = first_positive_after_negative(cfos, ends) if periods else None
    fcf_turn = first_positive_after_negative(fcfs, ends) if periods else None
    basis, burn, runway = _burn(snapshot)
    return CashFlowMetrics(
        periods=ends,
        fcf=fcfs,
        fcf_trend=trend_of(fcfs, 0.05, relative=True),
        cfo_turnaround=cfo_turn,
        fcf_turnaround=fcf_turn,
        cfo_leads_fcf=_leads(cfo_turn, fcf_turn),
        is_cash_burning=burn > 0,
        burn_basis=basis,
        monthly_burn_rate=burn,
        cash_runway_months=runway,
    )

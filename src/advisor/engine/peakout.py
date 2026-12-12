"""피크아웃 5단계 체크와 턴어라운드 6단계 (순수 함수)."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise
from typing import Literal

from advisor.engine.cashflow import free_cash_flow
from advisor.engine.fundamentals import gross_margin
from advisor.schemas.common import Status
from advisor.schemas.financials import FinancialSnapshot, PeriodFinancials
from advisor.schemas.market import EstimateSet
from advisor.schemas.metrics import CheckItem, PeakOutCheck, TurnaroundStage

YOY_LAG = 4
MIN_YOY_POINTS = 3
Verdict = Literal["healthy", "watch", "peakout", "insufficient_data"]


def yoy_series(values: Sequence[float], lag: int = YOY_LAG) -> tuple[float | None, ...]:
    out: list[float | None] = []
    for i, value in enumerate(values):
        base = values[i - lag] if i >= lag else None
        out.append(None if base is None or base <= 0 else value / base - 1)
    return tuple(out)


def consecutive_declines(series: Sequence[float | None]) -> int:
    """마지막 값부터 거슬러 올라가며 연속 하락 횟수를 센다."""
    known = [v for v in series if v is not None]
    count = 0
    for prev, curr in reversed(list(pairwise(known))):
        if curr >= prev:
            break
        count += 1
    return count


def _sign_status(value: float | None) -> Status:
    if value is None:
        return "unknown"
    return "pass" if value >= 0 else "fail"


def _deceleration(rev_yoy: Sequence[float | None], eps_yoy: Sequence[float | None]) -> CheckItem:
    known = [v for v in rev_yoy if v is not None]
    if len(known) < MIN_YOY_POINTS:
        return CheckItem(name="growth_deceleration", status="unknown")
    streak = max(consecutive_declines(rev_yoy), consecutive_declines(eps_yoy))
    status: Status = "fail" if streak >= 3 else "warn" if streak == 2 else "pass"
    return CheckItem(name="growth_deceleration", status=status, value=float(streak))


def _estimate_items(est: EstimateSet | None) -> list[CheckItem]:
    if est is None:
        est = EstimateSet()
    margin: Status = (
        "unknown"
        if est.margin_outlook is None
        else ("fail" if est.margin_outlook == "down" else "pass")
    )
    trend = est.eps_trend
    revision = trend[-1] - trend[0] if len(trend) >= 2 else None
    return [
        CheckItem(
            name="earnings_surprise",
            status=_sign_status(est.last_surprise_pct),
            value=est.last_surprise_pct,
        ),
        CheckItem(
            name="next_quarter_guidance",
            status=_sign_status(est.guidance_vs_consensus_pct),
            value=est.guidance_vs_consensus_pct,
        ),
        CheckItem(name="margin_outlook", status=margin, value=est.margin_outlook),
        CheckItem(name="eps_revision_trend", status=_sign_status(revision), value=revision),
    ]


def _verdict(items: Sequence[CheckItem]) -> Verdict:
    counts = {s: sum(1 for i in items if i.status == s) for s in ("fail", "warn", "unknown")}
    if counts["unknown"] >= 3:
        return "insufficient_data"
    if counts["fail"] >= 3:
        return "peakout"
    if counts["fail"] >= 1 or counts["warn"] >= 2:
        return "watch"
    return "healthy"


def peakout_checklist(snapshot: FinancialSnapshot) -> PeakOutCheck:
    quarters = snapshot.quarterly
    rev_yoy = yoy_series([q.revenue for q in quarters])
    eps_yoy = yoy_series([q.net_income / q.shares_diluted for q in quarters])
    est_items = _estimate_items(snapshot.estimates)
    items = (est_items[0], est_items[1], _deceleration(rev_yoy, eps_yoy), *est_items[2:])
    return PeakOutCheck(
        items=items,
        verdict=_verdict(items),
        revenue_yoy=rev_yoy,
        eps_yoy=eps_yoy,
    )


def _turnaround_checks(prev: PeriodFinancials, curr: PeriodFinancials) -> list[tuple[str, bool]]:
    prev_gm, curr_gm = gross_margin(prev), gross_margin(curr)
    return [
        ("revenue_recovery", curr.revenue > prev.revenue),
        (
            "gross_margin_improving",
            prev_gm is not None and curr_gm is not None and curr_gm > prev_gm,
        ),
        ("operating_loss_narrowing", curr.operating_income > prev.operating_income),
        ("cfo_improving", curr.cfo > prev.cfo),
        ("fcf_improving", free_cash_flow(curr) > free_cash_flow(prev)),
        ("net_profit", curr.net_income > 0),
    ]


def turnaround_stage(periods: Sequence[PeriodFinancials]) -> TurnaroundStage:
    """매출 회복 → GP 마진 → 영업적자 축소 → CFO → FCF → 흑자 전환 중 연속 충족 단계."""
    if len(periods) < 2:
        return TurnaroundStage(stage=0, steps=())
    if not any(p.operating_income < 0 or p.net_income < 0 for p in periods[-3:]):
        return TurnaroundStage(stage=0, steps=(), applicable=False)
    checks = _turnaround_checks(periods[-2], periods[-1])
    stage = 0
    for _, ok in checks:
        if not ok:
            break
        stage += 1
    steps = tuple(CheckItem(name=n, status="pass" if ok else "fail") for n, ok in checks)
    return TurnaroundStage(stage=stage, steps=steps)

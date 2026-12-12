"""향후 영업이익·Forward EPS 추정 (순수 함수)."""

from __future__ import annotations

from statistics import fmean
from typing import Annotated, Literal

from pydantic import Field

from advisor.config import EngineConfig
from advisor.engine.fundamentals import growth_series
from advisor.schemas.common import SCENARIOS, FrozenModel, Scenario, market_of
from advisor.schemas.financials import FinancialSnapshot, PeriodFinancials
from advisor.schemas.metrics import EarningsEstimate, ScenarioEstimate

GROWTH_LOOKBACK = 3
TTM_QUARTERS = 4
TTM_MAX_SPAN_DAYS = 300  # 연속 4개 분기의 첫·마지막 분기말 간격 (정상 약 273일)
FLOW_FIELDS = ("revenue", "gross_profit", "operating_income", "sga", "rnd", "net_income")
BasePeriod = Literal["annual", "ttm"]
NORMALIZE_YEARS = 5  # 정규화 마진에 쓰는 최근 연도 수 (경기 한 사이클)
NORMALIZE_MIN_YEARS = 3


class EstimateInputs(FrozenModel):
    revenue: float
    gross_margin: Annotated[float, Field(ge=-1, le=1)]
    opex: float  # 판관비 + R&D
    non_operating: float = 0.0
    tax_rate: Annotated[float, Field(ge=0, lt=1)]
    diluted_shares: Annotated[float, Field(gt=0)]  # 완전 희석 예상 주식수


def project_operating_income(revenue: float, gross_margin: float, opex: float) -> float:
    """예상 영업이익 = 예상 매출 × 예상 GP 마진 − 예상 판관비 및 R&D."""
    return revenue * gross_margin - opex


def project_net_income(operating_income: float, non_operating: float, tax_rate: float) -> float:
    pretax = operating_income + non_operating
    return pretax * (1 - tax_rate) if pretax > 0 else pretax


def forward_eps(net_income: float, diluted_shares: float) -> float:
    """Forward EPS = 예상 당기순이익 ÷ 완전 희석 예상 주식수."""
    if diluted_shares <= 0:
        raise ValueError("diluted_shares must be positive")
    return net_income / diluted_shares


def project(inputs: EstimateInputs) -> ScenarioEstimate:
    operating = project_operating_income(inputs.revenue, inputs.gross_margin, inputs.opex)
    net = project_net_income(operating, inputs.non_operating, inputs.tax_rate)
    return ScenarioEstimate(
        revenue=inputs.revenue,
        gross_margin=inputs.gross_margin,
        opex=inputs.opex,
        operating_income=operating,
        net_income=net,
        diluted_shares=inputs.diluted_shares,
        forward_eps=forward_eps(net, inputs.diluted_shares),
    )


def base_growth(snapshot: FinancialSnapshot) -> float:
    rates = [g for g in growth_series([p.revenue for p in snapshot.annual]) if g is not None]
    return fmean(rates[-GROWTH_LOOKBACK:]) if rates else 0.0


def trailing_twelve_months(snapshot: FinancialSnapshot) -> PeriodFinancials | None:
    """최근 연속 4개 분기가 마지막 연간보다 새로우면 손익 항목을 합친 TTM 기간을 만든다."""
    quarters = snapshot.quarterly[-TTM_QUARTERS:]
    last = snapshot.latest_annual
    if len(quarters) < TTM_QUARTERS or last is None:
        return None
    if quarters[-1].period_end <= last.period_end:
        return None
    if (quarters[-1].period_end - quarters[0].period_end).days > TTM_MAX_SPAN_DAYS:
        return None
    sums = {f: sum(getattr(q, f) for q in quarters) for f in FLOW_FIELDS}
    return quarters[-1].model_copy(update=sums)


def base_period(snapshot: FinancialSnapshot) -> tuple[PeriodFinancials, BasePeriod]:
    if not snapshot.annual:
        raise ValueError("annual financials are required for estimates")
    ttm = trailing_twelve_months(snapshot)
    return (ttm, "ttm") if ttm is not None else (snapshot.annual[-1], "annual")


def build_default_inputs(
    snapshot: FinancialSnapshot, config: EngineConfig
) -> dict[Scenario, EstimateInputs]:
    """최근 성장률·마진·비용률을 다음 12개월로 연장한 3개 시나리오 (TTM이 있으면 TTM 기준)."""
    last, _ = base_period(snapshot)
    growth = base_growth(snapshot)
    opex_ratio = (last.sga + last.rnd) / last.revenue if last.revenue > 0 else 0.0
    margin = last.gross_profit / last.revenue if last.revenue > 0 else 0.0
    deltas = {
        "bull": config.scenario_growth_delta,
        "base": 0.0,
        "bear": -config.scenario_growth_delta,
    }
    shares = snapshot.share_count.total_outstanding if snapshot.share_count else last.shares_diluted
    result: dict[Scenario, EstimateInputs] = {}
    for name in SCENARIOS:
        revenue = last.revenue * (1 + growth + deltas[name])
        result[name] = EstimateInputs(
            revenue=revenue,
            gross_margin=margin,
            opex=revenue * opex_ratio,
            tax_rate=config.tax_rate_for(market_of(snapshot.ticker)),
            diluted_shares=shares,
        )
    return result


def normalized_inputs(snapshot: FinancialSnapshot, base: EstimateInputs) -> EstimateInputs | None:
    """기본 시나리오 매출에 최근 5년 평균 GP 마진·비용률을 적용한다 (호황 마진 연장 방지)."""
    years = [p for p in snapshot.annual[-NORMALIZE_YEARS:] if p.revenue > 0]
    if len(years) < NORMALIZE_MIN_YEARS:
        return None
    margin = fmean(p.gross_profit / p.revenue for p in years)
    opex_ratio = fmean((p.sga + p.rnd) / p.revenue for p in years)
    return base.model_copy(update={"gross_margin": margin, "opex": base.revenue * opex_ratio})


def consensus_gap(engine_eps: float, consensus: float | None) -> float | None:
    if consensus is None or consensus <= 0:
        return None
    return engine_eps / consensus - 1


def _gap_warnings(gap: float | None, config: EngineConfig) -> tuple[str, ...]:
    if gap is None or abs(gap) <= config.consensus_gap_warning:
        return ()
    return (f"엔진 EPS가 컨센서스와 {gap * 100:+.0f}% 차이: 추정 입력(기준 기간·주식수) 확인 필요",)


def estimate_earnings(
    snapshot: FinancialSnapshot,
    config: EngineConfig,
    overrides: dict[Scenario, EstimateInputs] | None = None,
) -> EarningsEstimate:
    inputs = {**build_default_inputs(snapshot, config), **(overrides or {})}
    scenarios = {name: project(inputs[name]) for name in SCENARIOS}
    estimates = snapshot.estimates
    consensus = estimates.next_fy_eps if estimates else None
    gap = consensus_gap(scenarios["base"].forward_eps, consensus)
    period, kind = base_period(snapshot)
    normal = normalized_inputs(snapshot, inputs["base"])
    return EarningsEstimate(
        scenarios=scenarios,
        base_growth=base_growth(snapshot),
        consensus_eps=consensus,
        consensus_revenue=estimates.next_fy_revenue if estimates else None,
        base_period=kind,
        base_period_end=period.period_end,
        consensus_gap_pct=gap,
        warnings=_gap_warnings(gap, config),
        share_basis="dart" if snapshot.share_count else "financials",
        normalized=project(normal) if normal is not None else None,
    )

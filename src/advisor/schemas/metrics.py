"""엔진 출력 모델. 에이전트는 이 값만 인용한다."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from advisor.schemas.common import Decision, FrozenModel, Scenario, Status, Trend

MaybeFloat = float | None


class FundamentalMetrics(FrozenModel):
    periods: tuple[date, ...]
    revenue_growth: tuple[MaybeFloat, ...]
    gross_margins: tuple[MaybeFloat, ...]
    gross_margin_trend: Trend
    pricing_power: bool | None  # 매출 성장 + GP 마진 유지/상승
    operating_leverage: MaybeFloat  # 영업이익 증가율 ÷ 매출 증가율 (최근)
    cost_efficiency: bool | None  # 영업이익이 매출보다 빠르게 증가
    current_ratio: MaybeFloat
    cash_and_equivalents: MaybeFloat
    inventory_buildup: bool | None
    revenue_to_ppe: tuple[MaybeFloat, ...]
    ppe_efficiency_trend: Trend
    long_term_debt: MaybeFloat
    net_cash: MaybeFloat
    retained_earnings_rising: bool | None


class CashFlowMetrics(FrozenModel):
    periods: tuple[date, ...]
    fcf: tuple[float, ...]
    fcf_trend: Trend
    cfo_turnaround: date | None
    fcf_turnaround: date | None
    cfo_leads_fcf: bool | None
    is_cash_burning: bool
    burn_basis: Literal["quarterly_ttm", "annual", "none"]
    monthly_burn_rate: float
    cash_runway_months: MaybeFloat  # None = 현금 소진 없음


class ScenarioEstimate(FrozenModel):
    revenue: float
    gross_margin: float
    opex: float
    operating_income: float
    net_income: float
    diluted_shares: float
    forward_eps: float


class EarningsEstimate(FrozenModel):
    scenarios: dict[Scenario, ScenarioEstimate]
    base_growth: float
    consensus_eps: MaybeFloat
    consensus_revenue: MaybeFloat
    base_period: Literal["annual", "ttm"] = "annual"  # 추정 출발점: 마지막 연간 또는 최근 4개 분기
    base_period_end: date | None = None
    consensus_gap_pct: MaybeFloat = None  # 기본 시나리오 EPS ÷ 컨센서스 − 1
    warnings: tuple[str, ...] = ()
    share_basis: Literal["financials", "dart"] = "financials"  # 주식수 출처
    normalized: ScenarioEstimate | None = None  # 기본 매출 × 최근 5년 평균 마진 (경기순환 점검)


class DilutionMetrics(FrozenModel):
    offering_dilution_pct: tuple[float, ...]
    trailing_12m_dilution_pct: float
    fully_diluted_shares: float
    share_count_change_pct: MaybeFloat  # 최근 연도 희석 주식수 변화
    buyback_effectiveness: Literal["effective", "offset_by_sbc", "none"]
    offering_profile: Literal["none", "growth", "neutral", "survival"]
    offerings_last_12m: int


class CheckItem(FrozenModel):
    name: str
    status: Status
    value: float | str | None = None


class PeakOutCheck(FrozenModel):
    items: tuple[CheckItem, ...]
    verdict: Literal["healthy", "watch", "peakout", "insufficient_data"]
    revenue_yoy: tuple[MaybeFloat, ...]
    eps_yoy: tuple[MaybeFloat, ...]


class TurnaroundStage(FrozenModel):
    stage: int  # 0~6, 연속 충족한 단계 수
    steps: tuple[CheckItem, ...]
    applicable: bool = True  # 최근 3기간에 영업·순손실이 없으면 턴어라운드 대상이 아니다


CompanyType = Literal["profitable_growth", "unprofitable_growth", "financial", "industrial"]


class ValuationResult(FrozenModel):
    company_type: CompanyType
    classification_reason: str
    primary_multiple: str
    applied_multiple: float
    multiple_source: Literal["peer", "history", "user"]
    fair_value_low: float
    fair_value_mid: float
    fair_value_high: float
    current_price: float
    upside_mid_pct: float
    price_position: Literal["below_band", "in_band", "above_band"]
    supplementary: dict[str, MaybeFloat]
    warnings: tuple[str, ...] = ()
    normalized_fair_value: MaybeFloat = None  # PER 기업만: 정규화 EPS × 적용 멀티플


class DcfResult(FrozenModel):
    intrinsic_value_per_share: float
    enterprise_value: float
    terminal_value_share_pct: float
    margin_of_safety: float
    meets_buffett_margin: bool  # 안전마진 ≥ 20%


class SensitivityCell(FrozenModel):
    eps_scenario: Scenario
    rate_shock_bp: int
    applied_per: float
    fair_value: float


class SensitivityGrid(FrozenModel):
    base_per: float
    cells: tuple[SensitivityCell, ...]
    min_value: float
    max_value: float


class PositionLimit(FrozenModel):
    category: str
    max_loss_amount: Decimal
    investment_cap_by_loss: Decimal
    weight_cap_pct: float
    hard_cap_pct: float
    current_value: Decimal
    room_by_weight: Decimal
    room_by_cash: Decimal
    room_by_loss: Decimal
    allowed_buy_amount: Decimal
    binding_constraint: Literal["weight", "cash_floor", "loss_limit"]
    cash_ratio_after: float
    holdings_count_after: int
    warnings: tuple[str, ...]


class TechnicalSignals(FrozenModel):
    monthly_trend: Trend
    weekly_trend: Trend
    daily_trend: Trend
    last_close: float
    sma20: MaybeFloat
    sma50: MaybeFloat
    sma200: MaybeFloat
    support_zones: tuple[float, ...]
    resistance_zones: tuple[float, ...]
    fib_retracement: MaybeFloat
    fib_zone: Literal["shallow", "ideal", "deep", "broken", "unknown"]
    ma_support: dict[str, bool]
    higher_low: bool | None
    pullback_volume_declining: bool | None
    stochastic_k: MaybeFloat
    stochastic_d: MaybeFloat
    stochastic_state: Literal["overbought", "oversold", "neutral", "unknown"]
    divergence: Literal["bearish", "bullish", "none", "unknown"]
    breakout_status: Literal["confirmed", "pending", "failed", "none"]
    breakout_days_held: int


class ConflictAssessment(FrozenModel):
    weighted_score: float
    fundamental_score: float
    chart_score: float
    applied_rule: str | None
    rule_reason: str
    decision: Decision
    position_capped: bool
    derived_inputs: tuple[str, ...] = ()  # signals 파일에서 엔진이 정한 충돌 입력

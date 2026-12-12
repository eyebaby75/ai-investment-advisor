"""기업 유형별 멀티플 선정과 적정 주가 밴드 (순수 함수)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from advisor.engine.cashflow import free_cash_flow
from advisor.schemas.common import FrozenModel
from advisor.schemas.financials import FinancialSnapshot, PeriodFinancials
from advisor.schemas.metrics import CompanyType, EarningsEstimate, ValuationResult

Basis = Literal["forward", "trailing"]
MultipleSource = Literal["peer", "history", "user"]
Band = tuple[float, float, float]
PositiveMultiple = Annotated[float, Field(gt=0)]
FINANCIAL_SECTORS = frozenset({"financial services", "financials", "banks", "금융"})
INDUSTRIAL_SECTORS = frozenset({"industrials", "utilities", "energy", "basic materials", "산업재"})
BAND_WIDTH = 0.15  # 시나리오가 없는 멀티플(PBR, EV/EBITDA)의 밴드 폭 ±15%
PRIMARY: dict[CompanyType, tuple[str, Basis]] = {
    "profitable_growth": ("forward_per", "forward"),
    "unprofitable_growth": ("forward_psr", "forward"),
    "financial": ("pbr", "trailing"),
    "industrial": ("ev_ebitda", "trailing"),
}


class MultipleBenchmark(FrozenModel):
    """같은 섹터 피어 평균과 과거 5년 평균. 기준(Forward/Trailing)은 하나로 통일."""

    peer_avg: PositiveMultiple | None = None
    history_5y_avg: PositiveMultiple | None = None
    user: PositiveMultiple | None = None
    basis: Basis

    @model_validator(mode="after")
    def _needs_source(self) -> MultipleBenchmark:
        if self.peer_avg is None and self.history_5y_avg is None and self.user is None:
            raise ValueError("at least one multiple source is required")
        return self

    def require_basis(self, expected: Basis) -> None:
        if self.basis != expected:
            label = "Forward" if expected == "forward" else "Trailing"
            raise ValueError(
                f"이 멀티플에는 {label} 기준 벤치마크만 사용할 수 있습니다 (혼용 금지)"
            )


def _require_positive(**values: float) -> None:
    for name, value in values.items():
        if value <= 0:
            raise ValueError(f"{name} must be positive")


def per_value(eps: float, per: float) -> float:
    """적정 주가 = 예상 EPS × 적정 PER."""
    return eps * per


def psr_value(revenue: float, psr: float, shares: float) -> float:
    """적정 주가 = (예상 매출 × 적정 PSR) ÷ 발행 주식수."""
    _require_positive(shares=shares)
    return revenue * psr / shares


def pbr_value(book_value: float, pbr: float, shares: float) -> float:
    _require_positive(shares=shares)
    return book_value * pbr / shares


def ev_ebitda_value(ebitda: float, multiple: float, net_debt: float, shares: float) -> float:
    """(EBITDA × 적정 배수 − 순부채) ÷ 주식수."""
    _require_positive(shares=shares)
    return (ebitda * multiple - net_debt) / shares


def peg(per: float, growth: float) -> float | None:
    """PEG = PER ÷ (성장률 × 100). 성장률이 0 이하이면 정의하지 않는다."""
    return None if growth <= 0 else per / (growth * 100)


def select_conservative_multiple(bench: MultipleBenchmark) -> tuple[float, MultipleSource]:
    if bench.user is not None:
        return bench.user, "user"
    candidates: list[tuple[float, MultipleSource]] = []
    if bench.peer_avg is not None:
        candidates.append((bench.peer_avg, "peer"))
    if bench.history_5y_avg is not None:
        candidates.append((bench.history_5y_avg, "history"))
    return min(candidates)


def classify_company(
    sector: str | None, net_income: float, force_type: CompanyType | None = None
) -> tuple[CompanyType, str]:
    if force_type is not None:
        return force_type, f"user override: {force_type}"
    key = (sector or "").strip().lower()
    if key in FINANCIAL_SECTORS:
        return "financial", f"sector={sector}"
    if key in INDUSTRIAL_SECTORS:
        return "industrial", f"sector={sector}"
    if net_income <= 0:
        return "unprofitable_growth", f"net_income={net_income:.2f} <= 0"
    return "profitable_growth", f"net_income={net_income:.2f} > 0"


def _scenario_band(values: dict[str, float]) -> Band:
    return values["bear"], values["base"], values["bull"]


def _band_scenarios(
    kind: CompanyType, estimate: EarningsEstimate, last: PeriodFinancials, multiple: float
) -> Band:
    s = estimate.scenarios
    if kind == "profitable_growth":
        return _scenario_band({k: per_value(v.forward_eps, multiple) for k, v in s.items()})
    if kind == "unprofitable_growth":
        shares = last.shares_diluted
        return _scenario_band({k: psr_value(v.revenue, multiple, shares) for k, v in s.items()})
    if kind == "financial":
        mid = pbr_value(last.total_equity, multiple, last.shares_diluted)
    else:
        if last.ebitda is None:
            raise ValueError("EBITDA is required for EV/EBITDA valuation")
        net_debt = last.total_debt - last.cash_and_equivalents
        mid = ev_ebitda_value(last.ebitda, multiple, net_debt, last.shares_diluted)
    return mid * (1 - BAND_WIDTH), mid, mid * (1 + BAND_WIDTH)


def _supplementary(
    kind: CompanyType,
    estimate: EarningsEstimate,
    last: PeriodFinancials,
    multiple: float,
    price: float,
) -> dict[str, float | None]:
    market_cap = price * last.shares_diluted
    fcf_yield = free_cash_flow(last) / market_cap if market_cap > 0 else None
    gm = last.gross_profit / last.revenue if last.revenue > 0 else None
    roe = last.net_income / last.total_equity if last.total_equity > 0 else None
    table: dict[CompanyType, dict[str, float | None]] = {
        "profitable_growth": {"peg": peg(multiple, estimate.base_growth), "fcf_yield": fcf_yield},
        "unprofitable_growth": {"revenue_growth": estimate.base_growth, "gross_margin": gm},
        "financial": {"roe": roe},
        "industrial": {
            "capex": last.capex,
            "net_debt": last.total_debt - last.cash_and_equivalents,
        },
    }
    return table[kind]


def _position(
    price: float, low: float, high: float
) -> Literal["below_band", "in_band", "above_band"]:
    if price < low:
        return "below_band"
    return "above_band" if price > high else "in_band"


def _normalized_value(
    kind: CompanyType, estimate: EarningsEstimate, multiple: float
) -> float | None:
    if kind != "profitable_growth" or estimate.normalized is None:
        return None
    return per_value(estimate.normalized.forward_eps, multiple)


UPSIDE_WARNING_PCT = 100.0  # 적정가 중간값이 현재가의 2배를 넘으면 경고


def _valuation_warnings(upside_mid_pct: float) -> tuple[str, ...]:
    if upside_mid_pct <= UPSIDE_WARNING_PCT:
        return ()
    return ("적정가 중간값이 현재가의 2배 초과: 경기 정점 실적·일시적 마진을 연장했는지 확인 필요",)


def value_company(
    snapshot: FinancialSnapshot,
    estimate: EarningsEstimate,
    bench: MultipleBenchmark,
    force_type: CompanyType | None = None,
) -> ValuationResult:
    last = snapshot.latest_annual
    if last is None:
        raise ValueError("annual financials are required for valuation")
    kind, reason = classify_company(snapshot.sector, last.net_income, force_type)
    name, basis = PRIMARY[kind]
    bench.require_basis(basis)
    multiple, source = select_conservative_multiple(bench)
    low, mid, high = _band_scenarios(kind, estimate, last, multiple)
    price = snapshot.price.last_close
    upside = (mid / price - 1) * 100 if price > 0 else 0.0
    return ValuationResult(
        company_type=kind,
        classification_reason=reason,
        primary_multiple=name,
        applied_multiple=multiple,
        multiple_source=source,
        fair_value_low=low,
        fair_value_mid=mid,
        fair_value_high=high,
        current_price=price,
        upside_mid_pct=upside,
        price_position=_position(price, low, high),
        supplementary=_supplementary(kind, estimate, last, multiple, price),
        warnings=_valuation_warnings(upside),
        normalized_fair_value=_normalized_value(kind, estimate, multiple),
    )

"""투자 금액 상한과 비중 한도 검증 (순수 함수, 원화 Decimal)."""

from __future__ import annotations

from decimal import ROUND_DOWN, Decimal

from advisor.config import EngineConfig
from advisor.schemas.account import MAX_HOLDINGS, AccountProfile, HoldingCategory
from advisor.schemas.metrics import PositionLimit

WON = Decimal("1")
ZERO = Decimal("0")
# (기본 비중 한도, 넘을 수 없는 상한)
CATEGORY_CAPS: dict[HoldingCategory, tuple[float, float]] = {
    "blue_chip": (0.20, 0.30),
    "index_etf": (0.20, 0.30),
    "growth_profitable": (0.10, 0.20),
    "other": (0.10, 0.20),
    "growth_unprofitable": (0.05, 0.10),
    "high_volatility": (0.05, 0.10),
}


def _won(value: Decimal) -> Decimal:
    return value.quantize(WON, rounding=ROUND_DOWN)


def max_investment_amount(total_assets: Decimal, loss_pct: float, drawdown: float) -> Decimal:
    """투자 금액 상한 = 감당 손실액 ÷ 가정 하락률 (감당 손실액 = 총자산 × 감당 손실률)."""
    if drawdown <= 0 or loss_pct <= 0:
        raise ValueError("loss_pct and drawdown must be positive")
    return _won(total_assets * Decimal(str(loss_pct)) / Decimal(str(drawdown)))


def category_caps(category: HoldingCategory) -> tuple[float, float]:
    return CATEGORY_CAPS[category]


def _weight_cap(category: HoldingCategory, override: float | None) -> tuple[float, float]:
    default, hard = category_caps(category)
    if override is None:
        return default, hard
    if not 0 < override < hard:
        raise ValueError(f"weight_override must be below the hard cap {hard:.0%}")
    return override, hard


def _warnings(
    account: AccountProfile, current: Decimal, hard: float, count_after: int
) -> tuple[str, ...]:
    notes: list[str] = []
    if current > account.total_assets * Decimal(str(hard)):
        notes.append(f"비중 과다: 상한 {hard:.0%} 초과, 일부 분할 매도(5~15%) 검토")
    if account.cash_ratio < 0.20:
        notes.append("현금 비중 20% 미만: 신규 매수 전 현금 확보 필요")
    if count_after > MAX_HOLDINGS:
        notes.append(f"보유 종목 {MAX_HOLDINGS}개 초과: 관리 가능한 범위를 넘음")
    return tuple(notes)


def allowed_buy_amount(
    account: AccountProfile,
    ticker: str,
    category: HoldingCategory,
    config: EngineConfig,
    weight_override: float | None = None,
) -> PositionLimit:
    """비중 한도, 현금 하한, 손실 상한 중 가장 작은 여유분이 허용 매수 금액."""
    cap, hard = _weight_cap(category, weight_override)
    total = account.total_assets
    holding = account.holding(ticker)
    current = holding.market_value if holding else ZERO
    loss_cap = max_investment_amount(total, account.max_tolerable_loss_pct, config.assumed_drawdown)
    rooms = {
        "weight": _won(total * Decimal(str(cap)) - current),
        "cash_floor": _won(account.cash - total * Decimal(str(config.cash_floor))),
        "loss_limit": loss_cap - current,
    }
    binding = min(rooms, key=lambda k: rooms[k])
    allowed = max(ZERO, rooms[binding])
    count_after = len(account.holdings) + (0 if holding else 1)
    return PositionLimit(
        category=category,
        max_loss_amount=_won(total * Decimal(str(account.max_tolerable_loss_pct))),
        investment_cap_by_loss=loss_cap,
        weight_cap_pct=cap,
        hard_cap_pct=hard,
        current_value=current,
        room_by_weight=rooms["weight"],
        room_by_cash=rooms["cash_floor"],
        room_by_loss=rooms["loss_limit"],
        allowed_buy_amount=allowed,
        binding_constraint=binding,
        cash_ratio_after=float((account.cash - allowed) / total),
        holdings_count_after=count_after,
        warnings=_warnings(account, current, hard, count_after),
    )

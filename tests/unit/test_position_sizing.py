from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from advisor.config import EngineConfig
from advisor.engine.position_sizing import (
    allowed_buy_amount,
    category_caps,
    max_investment_amount,
)
from advisor.schemas.account import AccountProfile, Holding

M = Decimal("1000000")


def account(
    cash: int = 30, holdings: tuple[Holding, ...] | None = None, loss: float = 0.1
) -> AccountProfile:
    default = (Holding(ticker="AAPL", market_value=70 * M, category="blue_chip"),)
    items = default if holdings is None else holdings
    total = cash * M + sum((h.market_value for h in items), Decimal("0"))
    return AccountProfile(
        total_assets=total, cash=cash * M, holdings=items, max_tolerable_loss_pct=loss
    )


class TestFormulas:
    def test_investment_cap_formula(self) -> None:
        # 투자 금액 상한 = 감당 손실액 ÷ 가정 하락률 = (1억 × 10%) ÷ 30%
        cap = max_investment_amount(Decimal("100000000"), 0.10, 0.30)
        assert cap == Decimal("33333333")

    def test_rejects_zero_drawdown(self) -> None:
        with pytest.raises(ValueError):
            max_investment_amount(Decimal("1"), 0.1, 0.0)

    @pytest.mark.parametrize(
        ("category", "expected"),
        [
            ("blue_chip", (0.20, 0.30)),
            ("index_etf", (0.20, 0.30)),
            ("growth_unprofitable", (0.05, 0.10)),
            ("high_volatility", (0.05, 0.10)),
            ("growth_profitable", (0.10, 0.20)),
        ],
    )
    def test_category_caps(self, category: str, expected: tuple[float, float]) -> None:
        assert category_caps(category) == expected  # type: ignore[arg-type]


class TestAllowedBuy:
    def test_new_unprofitable_growth_limited_to_five_percent(self) -> None:
        limit = allowed_buy_amount(account(), "TSLA", "growth_unprofitable", EngineConfig())
        assert limit.allowed_buy_amount == 5 * M
        assert limit.binding_constraint == "weight"
        assert limit.room_by_cash == 10 * M
        assert limit.holdings_count_after == 2

    def test_cash_floor_binds(self) -> None:
        acct = account(
            cash=22, holdings=(Holding(ticker="AAPL", market_value=78 * M, category="blue_chip"),)
        )
        limit = allowed_buy_amount(acct, "MSFT", "blue_chip", EngineConfig())
        assert limit.allowed_buy_amount == 2 * M
        assert limit.binding_constraint == "cash_floor"
        assert limit.cash_ratio_after == pytest.approx(0.20)

    def test_overweight_holding_cannot_buy_and_warns(self) -> None:
        limit = allowed_buy_amount(account(), "AAPL", "blue_chip", EngineConfig())
        assert limit.allowed_buy_amount == 0
        assert any("비중 과다" in w for w in limit.warnings)

    def test_weight_override_above_hard_cap_rejected(self) -> None:
        with pytest.raises(ValueError, match="hard cap"):
            allowed_buy_amount(
                account(), "TSLA", "growth_unprofitable", EngineConfig(), weight_override=0.10
            )

    def test_weight_override_within_hard_cap(self) -> None:
        limit = allowed_buy_amount(
            account(), "TSLA", "growth_unprofitable", EngineConfig(), weight_override=0.08
        )
        assert limit.allowed_buy_amount == 8 * M

    def test_does_not_mutate_account(self) -> None:
        acct = account()
        before = acct.model_dump()
        allowed_buy_amount(acct, "TSLA", "blue_chip", EngineConfig())
        assert acct.model_dump() == before

    @given(st.integers(min_value=0, max_value=100), st.floats(min_value=0.01, max_value=0.5))
    def test_never_breaks_cash_floor(self, cash: int, loss: float) -> None:
        acct = account(
            cash=cash,
            holdings=(Holding(ticker="AAPL", market_value=50 * M, category="blue_chip"),),
            loss=loss,
        )
        limit = allowed_buy_amount(acct, "MSFT", "blue_chip", EngineConfig())
        assert limit.allowed_buy_amount >= 0
        if limit.allowed_buy_amount > 0:
            assert acct.cash - limit.allowed_buy_amount >= acct.total_assets * Decimal("0.2") - 1

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from advisor.schemas.account import AccountProfile, Holding
from advisor.schemas.common import market_of
from advisor.schemas.financials import FinancialSnapshot
from advisor.schemas.market import PriceBar, PriceHistory
from advisor.schemas.reports import (
    AnalystReport,
    ChangeCondition,
    CommitteeReport,
    CommitteeVote,
    DecisionRow,
    FinalDecision,
    Finding,
)
from tests.conftest import make_period

INVESTORS = ("buffett", "soros", "dalio", "wood", "ackman", "burry")
CRITERIA = ("outlook", "price", "risk", "chart", "account")


class TestTicker:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("aapl", "AAPL"),
            (" msft ", "MSFT"),
            ("BRK.B", "BRK.B"),
            ("005930.KS", "005930.KS"),
            ("035720.kq", "035720.KQ"),
        ],
    )
    def test_accepts_us_and_kr_tickers(self, raw: str, expected: str) -> None:
        # Arrange / Act
        holding = Holding(ticker=raw, market_value=Decimal("1000"), category="blue_chip")
        # Assert
        assert holding.ticker == expected

    @pytest.mark.parametrize("raw", ["", "AAPL;rm -rf", "../etc", "12345.KS", "TOOLONGTICKER1"])
    def test_rejects_invalid_tickers(self, raw: str) -> None:
        with pytest.raises(ValidationError):
            Holding(ticker=raw, market_value=Decimal("1000"), category="blue_chip")

    @pytest.mark.parametrize(
        ("ticker", "market"),
        [
            ("AAPL", "US"),
            ("005930.KS", "KR"),
            ("035720.KQ", "KR"),
        ],
    )
    def test_market_of(self, ticker: str, market: str) -> None:
        assert market_of(ticker) == market


class TestAccountProfile:
    def _account(self, **overrides: object) -> AccountProfile:
        data: dict[str, object] = {
            "total_assets": Decimal("100000000"),
            "cash": Decimal("30000000"),
            "holdings": (
                Holding(ticker="AAPL", market_value=Decimal("70000000"), category="blue_chip"),
            ),
            "max_tolerable_loss_pct": 0.1,
        }
        data.update(overrides)
        return AccountProfile(**data)  # type: ignore[arg-type]

    def test_valid_account_in_krw(self) -> None:
        account = self._account()
        assert account.currency == "KRW"
        assert account.cash_ratio == pytest.approx(0.30)

    def test_rejects_mismatched_totals(self) -> None:
        with pytest.raises(ValidationError, match="total_assets"):
            self._account(cash=Decimal("10000000"))

    def test_rejects_loss_pct_out_of_range(self) -> None:
        with pytest.raises(ValidationError):
            self._account(max_tolerable_loss_pct=0.6)

    def test_rejects_duplicate_holdings(self) -> None:
        holding = Holding(ticker="AAPL", market_value=Decimal("35000000"), category="blue_chip")
        with pytest.raises(ValidationError, match="duplicate"):
            self._account(holdings=(holding, holding))

    def test_is_immutable(self) -> None:
        account = self._account()
        with pytest.raises(ValidationError):
            account.cash = Decimal("1")  # type: ignore[misc]


class TestFinancials:
    def test_annual_periods_must_be_sorted(self, growth_company: FinancialSnapshot) -> None:
        reversed_annual = tuple(reversed(growth_company.annual))
        with pytest.raises(ValidationError, match="oldest first"):
            growth_company.model_validate(
                {**growth_company.model_dump(), "annual": [p.model_dump() for p in reversed_annual]}
            )

    def test_capex_is_normalised_to_positive(self) -> None:
        period = make_period(2024, capex=-60.0)
        assert period.capex == 60.0

    def test_rejects_non_positive_share_count(self) -> None:
        with pytest.raises(ValidationError):
            make_period(2024, shares_diluted=0.0)

    def test_roundtrip_json(self, growth_company: FinancialSnapshot) -> None:
        restored = FinancialSnapshot.model_validate_json(growth_company.model_dump_json())
        assert restored == growth_company

    def test_rejects_unknown_fields(self) -> None:
        with pytest.raises(ValidationError):
            make_period(2024, mystery=1.0)


class TestPriceHistory:
    def test_requires_ascending_dates(self) -> None:
        a = PriceBar(day=date(2024, 1, 2), open=1, high=1, low=1, close=1, volume=1)
        b = PriceBar(day=date(2024, 1, 1), open=1, high=1, low=1, close=1, volume=1)
        with pytest.raises(ValidationError, match="ascending"):
            PriceHistory(bars=(a, b))

    def test_rejects_high_below_low(self) -> None:
        with pytest.raises(ValidationError):
            PriceBar(day=date(2024, 1, 1), open=1, high=0.5, low=1, close=1, volume=1)


def _report(**overrides: object) -> AnalystReport:
    data: dict[str, object] = {
        "schema_version": "1.0",
        "snapshot_id": "a" * 16,
        "agent": "fundamental",
        "criterion": "outlook",
        "score": 1,
        "findings": (
            Finding(claim="FCF 증가", evidence_refs=("cashflow.fcf",), stance="positive"),
        ),
        "red_flags": (),
        "metrics": {"cashflow": {"fcf": [1, 2]}},
    }
    data.update(overrides)
    return AnalystReport(**data)  # type: ignore[arg-type]


class TestReports:
    def test_finding_requires_evidence(self) -> None:
        with pytest.raises(ValidationError):
            Finding(claim="근거 없는 주장", evidence_refs=(), stance="neutral")

    def test_score_bounds(self) -> None:
        with pytest.raises(ValidationError):
            _report(score=3)

    def test_committee_requires_all_six_unique_investors(self) -> None:
        votes = tuple(
            CommitteeVote(
                investor=i,
                vote="hold",
                rationale="r",
                key_condition="c",
                evidence_refs=("cashflow.fcf",),
            )
            for i in INVESTORS[:5]
        )
        with pytest.raises(ValidationError, match="six"):
            CommitteeReport(
                ticker="AAPL", snapshot_id="a" * 16, votes=votes, devils_advocate=("반론",)
            )

    def test_committee_accepts_six(self) -> None:
        votes = tuple(
            CommitteeVote(
                investor=i,
                vote="hold",
                rationale="r",
                key_condition="c",
                evidence_refs=("cashflow.fcf",),
            )
            for i in INVESTORS
        )
        report = CommitteeReport(
            ticker="AAPL", snapshot_id="a" * 16, votes=votes, devils_advocate=("반론",)
        )
        assert report.tally() == {"buy": 0, "hold": 6, "avoid": 0}

    def test_committee_vote_needs_evidence_refs(self) -> None:
        with pytest.raises(ValidationError):
            CommitteeVote(investor="buffett", vote="buy", rationale="r", key_condition="c")

    def _decision(self, rows: tuple[DecisionRow, ...]) -> FinalDecision:
        return FinalDecision(
            ticker="AAPL",
            snapshot_id="a" * 16,
            rows=rows,
            decision="hold",
            allowed_amount=Decimal("0"),
            change_conditions=(
                ChangeCondition(
                    metric="technicals.daily_trend",
                    operator="==",
                    threshold="up",
                    then_decision="buy",
                ),
            ),
            applied_rules=("rule_1",),
        )

    def test_final_decision_requires_five_distinct_rows(self) -> None:
        rows = tuple(DecisionRow(criterion=c, summary="s", evidence_refs=("x",)) for c in CRITERIA)
        decision = self._decision(rows)
        assert len(decision.rows) == 5
        assert "투자 권유가 아닙니다" in decision.disclaimer
        with pytest.raises(ValidationError, match="five"):
            self._decision(rows[:4])

    def test_change_condition_rejects_vague_operator(self) -> None:
        with pytest.raises(ValidationError):
            ChangeCondition(metric="mood", operator="improves", threshold="x", then_decision="buy")

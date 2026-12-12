from __future__ import annotations

from decimal import Decimal

import pytest

from advisor.engine.decision_rules import (
    ConflictInputs,
    apply_conflict_rules,
    decide,
    weighted_score,
)

NEUTRAL = {"outlook": 0, "price": 0, "risk": 0, "chart": 0}


class TestWeightedScore:
    def test_eighty_twenty(self) -> None:
        total, fundamental, chart = weighted_score(
            {"outlook": 2, "price": 1, "risk": 0, "chart": -2}
        )
        assert fundamental == pytest.approx(1.0)
        assert chart == -2
        assert total == pytest.approx(0.8 * 1.0 + 0.2 * -2)

    def test_missing_criterion_raises(self) -> None:
        with pytest.raises(ValueError, match="chart"):
            weighted_score({"outlook": 1, "price": 1, "risk": 1})


class TestConflictRules:
    def test_rule1_good_but_expensive_waits_for_new_buyer(self) -> None:
        rule, decision, _ = apply_conflict_rules(ConflictInputs(quality_good=True, expensive=True))
        assert (rule, decision) == ("rule_1_quality_expensive", "wait")

    def test_rule1_holder_keeps(self) -> None:
        inputs = ConflictInputs(quality_good=True, expensive=True, is_holder=True)
        assert apply_conflict_rules(inputs)[1] == "hold"

    def test_rule1_skipped_with_growth_catalyst(self) -> None:
        inputs = ConflictInputs(quality_good=True, expensive=True, growth_catalyst=True)
        assert apply_conflict_rules(inputs)[0] is None

    def test_rule2_structural_damage_excluded(self) -> None:
        inputs = ConflictInputs(
            cheap=True, deteriorating=True, structural_damage=True, is_holder=True
        )
        assert apply_conflict_rules(inputs)[:2] == ("rule_2_cheap_deteriorating", "sell")

    def test_rule2_unclear_damage_waits(self) -> None:
        inputs = ConflictInputs(cheap=True, deteriorating=True)
        assert apply_conflict_rules(inputs)[1] == "wait"

    def test_rule2_temporary_issue_falls_through(self) -> None:
        inputs = ConflictInputs(cheap=True, deteriorating=True, structural_damage=False)
        assert apply_conflict_rules(inputs)[0] is None

    @pytest.mark.parametrize(
        ("cut", "recovered", "expected"),
        [(True, True, "wait"), (False, True, "buy"), (False, False, "wait"), (None, True, "wait")],
    )
    def test_rule3(self, cut: bool | None, recovered: bool, expected: str) -> None:
        inputs = ConflictInputs(
            strong_earnings=True, price_falling=True, guidance_cut=cut, recovery_confirmed=recovered
        )
        assert apply_conflict_rules(inputs)[:2] == (
            "rule_3_strong_earnings_falling_price",
            expected,
        )

    @pytest.mark.parametrize(("reclaimed", "expected"), [(True, "buy"), (False, "wait")])
    def test_rule4(self, reclaimed: bool, expected: str) -> None:
        inputs = ConflictInputs(fair_price=True, downtrend=True, support_reclaimed=reclaimed)
        assert apply_conflict_rules(inputs)[:2] == ("rule_4_fair_price_downtrend", expected)

    def test_rule_priority_order(self) -> None:
        inputs = ConflictInputs(
            quality_good=True,
            expensive=True,
            fair_price=True,
            downtrend=True,
            support_reclaimed=True,
        )
        assert apply_conflict_rules(inputs)[0] == "rule_1_quality_expensive"


class TestDecide:
    @pytest.mark.parametrize(
        ("scores", "holder", "expected"),
        [
            ({"outlook": 2, "price": 1, "risk": 1, "chart": 1}, False, "buy"),
            ({"outlook": 1, "price": 0, "risk": 0, "chart": 0}, False, "wait"),
            ({"outlook": 1, "price": 0, "risk": 0, "chart": 0}, True, "hold"),
            ({"outlook": -2, "price": -1, "risk": -2, "chart": -1}, True, "sell"),
            ({"outlook": -2, "price": -1, "risk": -2, "chart": -1}, False, "wait"),
        ],
    )
    def test_score_based(self, scores: dict[str, int], holder: bool, expected: str) -> None:
        result = decide(scores, ConflictInputs(is_holder=holder), Decimal("1000000"))
        assert result.decision == expected
        assert result.applied_rule is None

    def test_rule_overrides_score(self) -> None:
        scores = {"outlook": 2, "price": 2, "risk": 2, "chart": 2}
        result = decide(
            scores, ConflictInputs(quality_good=True, expensive=True), Decimal("1000000")
        )
        assert result.decision == "wait"
        assert result.applied_rule == "rule_1_quality_expensive"

    def test_buy_capped_by_zero_allowance(self) -> None:
        scores = {"outlook": 2, "price": 2, "risk": 2, "chart": 2}
        result = decide(scores, ConflictInputs(), Decimal("0"))
        assert result.decision == "wait"
        assert result.position_capped is True

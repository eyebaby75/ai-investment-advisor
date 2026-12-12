"""80:20 가중 점수와 4대 신호 충돌 규칙 (순수 함수)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from decimal import Decimal
from statistics import fmean

from advisor.schemas.common import Decision, FrozenModel
from advisor.schemas.metrics import ConflictAssessment

FUNDAMENTAL_WEIGHT = 0.8
CHART_WEIGHT = 0.2
FUNDAMENTAL_CRITERIA = ("outlook", "price", "risk")
BUY_THRESHOLD = 1.0
SELL_THRESHOLD = -1.0
RuleResult = tuple[str | None, Decision | None, str]


class ConflictInputs(FrozenModel):
    """에이전트 보고서에서 추출한 판정 입력. None = 확인 불가."""

    is_holder: bool = False
    weight_ok: bool = True
    quality_good: bool = False
    expensive: bool = False
    growth_catalyst: bool = False
    cheap: bool = False
    deteriorating: bool = False
    structural_damage: bool | None = None
    strong_earnings: bool = False
    price_falling: bool = False
    guidance_cut: bool | None = None
    recovery_confirmed: bool = False
    fair_price: bool = False
    downtrend: bool = False
    support_reclaimed: bool = False


def weighted_score(scores: Mapping[str, int]) -> tuple[float, float, int]:
    """가중 점수 = 펀더멘탈(전망·가격·위험 평균) × 0.8 + 차트 × 0.2."""
    missing = [c for c in (*FUNDAMENTAL_CRITERIA, "chart") if c not in scores]
    if missing:
        raise ValueError(f"missing scores: {', '.join(missing)}")
    fundamental = fmean(scores[c] for c in FUNDAMENTAL_CRITERIA)
    chart = scores["chart"]
    return FUNDAMENTAL_WEIGHT * fundamental + CHART_WEIGHT * chart, fundamental, chart


def _waiting(i: ConflictInputs) -> Decision:
    return "hold" if i.is_holder else "wait"


def _rule1(i: ConflictInputs) -> RuleResult:
    if not (i.quality_good and i.expensive) or i.growth_catalyst:
        return None, None, ""
    note = "" if i.weight_ok else " (비중 과다: 일부 분할 매도 검토)"
    return (
        "rule_1_quality_expensive",
        _waiting(i),
        "좋은 기업이나 비싸고 추가 성장 근거 없음" + note,
    )


def _rule2(i: ConflictInputs) -> RuleResult:
    if not (i.cheap and i.deteriorating) or i.structural_damage is False:
        return None, None, ""
    name = "rule_2_cheap_deteriorating"
    if i.structural_damage is None:
        return name, _waiting(i), "실적 악화가 일시적인지 구조적인지 확인 필요"
    return name, "sell" if i.is_holder else "wait", "구조적 훼손: 투자 제외"


def _rule3(i: ConflictInputs) -> RuleResult:
    if not (i.strong_earnings and i.price_falling):
        return None, None, ""
    name = "rule_3_strong_earnings_falling_price"
    if i.guidance_cut is False and i.recovery_confirmed:
        return name, "buy", "가이던스·EPS 하향 없음 + 회복 확인"
    reason = "가이던스·EPS 하향" if i.guidance_cut else "가이던스 확인 또는 회복 확인 전"
    return name, _waiting(i), reason


def _rule4(i: ConflictInputs) -> RuleResult:
    if not (i.fair_price and i.downtrend):
        return None, None, ""
    name = "rule_4_fair_price_downtrend"
    if i.support_reclaimed:
        return name, "buy", "지지선 회복·바닥 패턴 확인"
    return name, _waiting(i), "지지선 회복·바닥 패턴 확인 전까지 대기"


RULES: tuple[Callable[[ConflictInputs], RuleResult], ...] = (_rule1, _rule2, _rule3, _rule4)


def apply_conflict_rules(inputs: ConflictInputs) -> RuleResult:
    """우선순위 1→4 순서로 처음 해당하는 규칙의 결정을 돌려준다."""
    for rule in RULES:
        result = rule(inputs)
        if result[0] is not None:
            return result
    return None, None, "충돌 규칙 해당 없음"


def _score_decision(score: float, is_holder: bool) -> Decision:
    if score >= BUY_THRESHOLD:
        return "buy"
    if score <= SELL_THRESHOLD:
        return "sell" if is_holder else "wait"
    return "hold" if is_holder else "wait"


def merge_derived(
    manual: Mapping[str, object], derived: Mapping[str, bool | None]
) -> tuple[dict[str, object], tuple[str, ...]]:
    """엔진이 판정한 값(None 제외)이 수동 입력보다 우선한다."""
    known = {k: v for k, v in derived.items() if v is not None and k in ConflictInputs.model_fields}
    return {**manual, **known}, tuple(sorted(known))


def decide(
    scores: Mapping[str, int],
    inputs: ConflictInputs,
    allowed_amount: Decimal,
    derived_inputs: tuple[str, ...] = (),
) -> ConflictAssessment:
    total, fundamental, chart = weighted_score(scores)
    rule, ruled, reason = apply_conflict_rules(inputs)
    decision = ruled or _score_decision(total, inputs.is_holder)
    capped = decision == "buy" and allowed_amount <= 0
    if capped:
        decision = _waiting(inputs)
        reason = f"{reason}; 계좌 한도상 추가 매수 여력 없음"
    return ConflictAssessment(
        weighted_score=total,
        fundamental_score=fundamental,
        chart_score=float(chart),
        applied_rule=rule,
        rule_reason=reason,
        decision=decision,
        position_capped=capped,
        derived_inputs=derived_inputs,
    )

"""EPS 시나리오 × 금리 충격에 따른 적정 주가 행렬 (순수 함수)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from advisor.schemas.common import SCENARIOS, Scenario
from advisor.schemas.metrics import SensitivityCell, SensitivityGrid

DEFAULT_SHOCKS_BP = (-100, 0, 100)


def valuation_band(
    eps_by_scenario: Mapping[Scenario, float],
    base_per: float,
    per_change_per_100bp: float,
    shocks_bp: Sequence[int] = DEFAULT_SHOCKS_BP,
) -> SensitivityGrid:
    """적정 PER = 기준 PER × (1 + 계수 × 금리변화/100bp)."""
    if base_per <= 0:
        raise ValueError("base_per must be positive")
    cells = tuple(
        SensitivityCell(
            eps_scenario=scenario,
            rate_shock_bp=bp,
            applied_per=base_per * (1 + per_change_per_100bp * bp / 100),
            fair_value=eps_by_scenario[scenario] * base_per * (1 + per_change_per_100bp * bp / 100),
        )
        for scenario in SCENARIOS
        for bp in shocks_bp
    )
    values = [c.fair_value for c in cells]
    return SensitivityGrid(
        base_per=base_per, cells=cells, min_value=min(values), max_value=max(values)
    )

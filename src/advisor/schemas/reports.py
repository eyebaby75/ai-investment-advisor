"""에이전트 보고서, 투자위원회, 최종 판단표 계약."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from advisor.schemas.common import Criterion, Decision, FrozenModel, Ticker

DISCLAIMER = "이 판단표는 개인 의사결정 보조 자료이며 투자 권유가 아닙니다."
Investor = Literal["buffett", "soros", "dalio", "wood", "ackman", "burry"]
EvidenceRefs = Annotated[tuple[str, ...], Field(min_length=1)]
SnapshotId = Annotated[str, Field(pattern=r"^[a-f0-9]{16,64}$")]


class Finding(FrozenModel):
    claim: Annotated[str, Field(min_length=1, max_length=1000)]
    evidence_refs: EvidenceRefs
    stance: Literal["positive", "neutral", "negative"]


class AnalystReport(FrozenModel):
    schema_version: Literal["1.0"] = "1.0"
    snapshot_id: SnapshotId
    agent: Literal["fundamental", "risk", "valuation", "macro_portfolio", "technical"]
    criterion: Criterion
    score: Annotated[int, Field(ge=-2, le=2)]
    findings: tuple[Finding, ...]
    red_flags: tuple[str, ...] = ()
    metrics: dict[str, Any]


class CommitteeVote(FrozenModel):
    investor: Investor
    vote: Literal["buy", "hold", "avoid"]
    rationale: Annotated[str, Field(min_length=1, max_length=2000)]
    key_condition: Annotated[str, Field(min_length=1, max_length=500)]


class CommitteeReport(FrozenModel):
    schema_version: Literal["1.0"] = "1.0"
    votes: tuple[CommitteeVote, ...]
    devils_advocate: Annotated[tuple[str, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _check_votes(self) -> CommitteeReport:
        investors = {v.investor for v in self.votes}
        if len(self.votes) != 6 or len(investors) != 6:
            raise ValueError("committee needs exactly six distinct investor votes")
        return self

    def tally(self) -> dict[str, int]:
        counts = Counter(v.vote for v in self.votes)
        return {k: counts.get(k, 0) for k in ("buy", "hold", "avoid")}


class DecisionRow(FrozenModel):
    criterion: Criterion
    summary: Annotated[str, Field(min_length=1, max_length=2000)]
    evidence_refs: EvidenceRefs


class ChangeCondition(FrozenModel):
    """판단을 바꿀 객관적 조건: 지표 경로, 비교 연산자, 임계값."""

    metric: Annotated[str, Field(min_length=1, max_length=200)]
    operator: Literal[">", ">=", "<", "<=", "==", "crosses_above", "crosses_below"]
    threshold: bool | float | str
    then_decision: Decision


class FinalDecision(FrozenModel):
    schema_version: Literal["1.0"] = "1.0"
    ticker: Ticker
    snapshot_id: SnapshotId
    rows: tuple[DecisionRow, ...]
    decision: Decision
    allowed_amount: Annotated[Decimal, Field(ge=0)]
    change_conditions: Annotated[tuple[ChangeCondition, ...], Field(min_length=1)]
    applied_rules: tuple[str, ...] = ()
    disclaimer: str = DISCLAIMER

    @model_validator(mode="after")
    def _check_rows(self) -> FinalDecision:
        if len(self.rows) != 5 or len({r.criterion for r in self.rows}) != 5:
            raise ValueError("decision table needs five rows, one per criterion")
        return self

    def all_evidence_refs(self) -> tuple[str, ...]:
        return tuple(ref for row in self.rows for ref in row.evidence_refs)

"""보고서 근거 경로와 판단 변경 조건을 엔진 출력에 대조한다."""

from __future__ import annotations

import typing
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel

from advisor.schemas import metrics as metric_schemas
from advisor.schemas.reports import ChangeCondition, Clause

_MISSING = object()


def lookup(bundle: Any, ref: str) -> Any:
    """'cashflow.fcf.3' 같은 경로의 값을 돌려준다. 없으면 _MISSING."""
    node = bundle
    for part in ref.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return _MISSING
    return node


def resolve_ref(bundle: Any, ref: str) -> bool:
    return lookup(bundle, ref) is not _MISSING


def deep_merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    """같은 키의 dict는 합치고, 그 밖의 값은 뒤 것을 쓴다 (입력은 바꾸지 않는다)."""
    merged = dict(base)
    for key, value in extra.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = deep_merge(current, value)
        else:
            merged[key] = value
    return merged


def _models() -> Iterator[type[BaseModel]]:
    for value in vars(metric_schemas).values():
        if isinstance(value, type) and issubclass(value, BaseModel):
            yield value


def literal_choices(field_name: str) -> tuple[str, ...]:
    """엔진 출력 스키마에서 이 이름의 Literal 필드가 가질 수 있는 값."""
    choices: set[str] = set()
    for model in _models():
        field = model.model_fields.get(field_name)
        if field is None:
            continue
        for arg in typing.get_args(field.annotation) or (field.annotation,):
            if typing.get_origin(arg) is typing.Literal:
                choices.update(str(v) for v in typing.get_args(arg))
        if typing.get_origin(field.annotation) is typing.Literal:
            choices.update(str(v) for v in typing.get_args(field.annotation))
    return tuple(sorted(choices))


def _bool_problem(value: Any, cond: Clause) -> str | None:
    if isinstance(value, bool) and cond.operator == "==":
        return None
    return "참·거짓 임계값은 참·거짓 지표에 == 로만 씁니다"


def _text_problem(value: Any, cond: Clause) -> str | None:
    if not isinstance(value, str) or cond.operator != "==":
        return "문자 임계값은 문자 지표에 == 로만 씁니다"
    allowed = literal_choices(cond.metric.rsplit(".", 1)[-1])
    return "허용되지 않는 값" if allowed and cond.threshold not in allowed else None


def _is_number(value: Any) -> bool:
    """금액(Decimal)은 JSON에 "10000000" 같은 문자열로 저장되므로 숫자 문자열도 숫자로 본다."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int | float):
        return True
    try:
        return isinstance(value, str) and Decimal(value).is_finite()
    except InvalidOperation:
        return False


def _number_problem(value: Any, cond: Clause) -> str | None:
    return None if _is_number(value) else "숫자 임계값은 숫자 지표에만 씁니다"


def _condition_problem(bundle: Any, cond: Clause) -> dict[str, Any] | None:
    value = lookup(bundle, cond.metric)
    if value is _MISSING:
        return {"metric": cond.metric, "reason": "지표 경로가 엔진 출력에 없습니다"}
    if isinstance(cond.threshold, bool):
        reason = _bool_problem(value, cond)
    elif isinstance(cond.threshold, str):
        reason = _text_problem(value, cond)
    else:
        reason = _number_problem(value, cond)
    if reason is None:
        return None
    problem: dict[str, Any] = {"metric": cond.metric, "reason": reason}
    if reason == "허용되지 않는 값":
        problem["allowed"] = list(literal_choices(cond.metric.rsplit(".", 1)[-1]))
    return problem


def condition_problems(
    bundle: Any, conditions: tuple[ChangeCondition, ...]
) -> list[dict[str, Any]]:
    problems = (_condition_problem(bundle, c) for cond in conditions for c in cond.clauses())
    return [p for p in problems if p is not None]

"""분석 결과 저장: reports/<TICKER>/<날짜>/<이름>.json."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from pydantic import BaseModel, TypeAdapter, ValidationError

from advisor.errors import InvalidInputError
from advisor.schemas.common import Ticker

REPORT_NAME = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
_TICKER = TypeAdapter(Ticker)


def save_report(
    ticker: str, name: str, payload: BaseModel, base_dir: Path, day: date | None = None
) -> Path:
    try:
        symbol = _TICKER.validate_python(ticker)
    except ValidationError as exc:
        raise InvalidInputError("티커 형식이 올바르지 않습니다") from exc
    if not REPORT_NAME.match(name):
        raise InvalidInputError("보고서 이름 형식이 올바르지 않습니다")
    folder = Path(base_dir) / symbol / (day or date.today()).isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.json"
    path.write_text(payload.model_dump_json(indent=2), encoding="utf-8")
    return path

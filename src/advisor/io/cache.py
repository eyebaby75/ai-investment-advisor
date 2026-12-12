"""스냅샷 캐시 저장·로드. 경로 조작을 막기 위해 id 형식을 검증한다."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import ValidationError

from advisor.errors import InvalidInputError
from advisor.schemas.financials import FinancialSnapshot

SNAPSHOT_ID = re.compile(r"^[a-f0-9]{16,64}$")


def _path(snapshot_id: str, base_dir: Path) -> Path:
    if not SNAPSHOT_ID.match(snapshot_id):
        raise InvalidInputError("snapshot_id 형식이 올바르지 않습니다")
    return Path(base_dir) / f"{snapshot_id}.json"


def save_snapshot(snapshot: FinancialSnapshot, base_dir: Path) -> Path:
    path = _path(snapshot.snapshot_id, base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(snapshot.model_dump_json(indent=2), encoding="utf-8")
    return path


def load_snapshot(snapshot_id: str, base_dir: Path) -> FinancialSnapshot:
    path = _path(snapshot_id, base_dir)
    if not path.is_file():
        raise InvalidInputError("해당 snapshot_id의 스냅샷이 없습니다. 먼저 fetch를 실행하세요")
    try:
        return FinancialSnapshot.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as exc:
        raise InvalidInputError("스냅샷 파일이 손상되었습니다. 다시 fetch 하세요") from exc

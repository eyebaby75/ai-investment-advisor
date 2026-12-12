"""에이전트 문서가 안내하는 근거 경로가 실제 엔진 출력에 존재하는지 확인한다."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from advisor.cli import main as cli
from advisor.io.cache import save_snapshot
from advisor.schemas.financials import FinancialSnapshot

ROOT = Path(__file__).resolve().parents[2]
PREFIXES = (
    "fundamentals",
    "cashflow",
    "estimates",
    "dilution",
    "peakout",
    "turnaround",
    "technicals",
    "valuation",
    "dcf",
    "sensitivity",
    "position_size",
    "macro",
    "decision",
)
REF = re.compile(rf"`((?:{'|'.join(PREFIXES)})\.[a-z_0-9.]+)`")
SID = "a" * 16


def documented_refs() -> set[str]:
    docs = [*(ROOT / ".claude" / "agents").glob("*.md"), ROOT / "CLAUDE.md"]
    found = {m for path in docs for m in REF.findall(path.read_text(encoding="utf-8"))}
    return {r for r in found if not r.endswith(".json")}  # 파일 이름 제외


@pytest.fixture
def bundle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    growth_company: FinancialSnapshot,
    capsys: pytest.CaptureFixture[str],
) -> dict[str, Any]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(cli, "history_closes", lambda s: [float(x) for x in range(1, 300)])
    save_snapshot(growth_company, tmp_path / "cache")
    (tmp_path / "bench.json").write_text(json.dumps({"peer_avg": 20, "basis": "forward"}))
    (tmp_path / "dcf.json").write_text(
        json.dumps({"growth_rates": [0.05] * 5, "wacc": 0.09, "terminal_growth": 0.02})
    )
    (tmp_path / "account.json").write_text((ROOT / "examples" / "account.example.json").read_text())
    (tmp_path / "decide.json").write_text(
        json.dumps(
            {"scores": {"outlook": 1, "price": 0, "risk": 0, "chart": 0}, "allowed_amount": "1"}
        )
    )
    commands = {
        "metrics": ["metrics", "--snapshot", SID],
        "valuation": ["valuation", "--snapshot", SID, "--benchmark", "bench.json"],
        "dcf": ["dcf", "--snapshot", SID, "--params", "dcf.json"],
        "sensitivity": ["sensitivity", "--snapshot", SID, "--per", "20"],
        "position_size": [
            "position-size",
            "--account",
            "account.json",
            "--ticker",
            "AAPL",
            "--category",
            "blue_chip",
        ],
        "macro": ["macro"],
        "decision": ["decide", "--input", "decide.json"],
    }
    merged: dict[str, Any] = {}
    for name, args in commands.items():
        assert cli.main(args) == 0
        out = json.loads(capsys.readouterr().out)
        if name == "metrics":
            merged.update(out)
        else:
            merged[name] = out
    return merged


def test_documented_refs_resolve(bundle: dict[str, Any]) -> None:
    refs = documented_refs()
    assert len(refs) > 30
    missing = sorted(r for r in refs if not cli.resolve_ref(bundle, r))
    assert missing == []

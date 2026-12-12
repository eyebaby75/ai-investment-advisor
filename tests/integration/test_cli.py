from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from advisor.cli import main as cli
from advisor.io.cache import save_snapshot
from advisor.schemas.financials import FinancialSnapshot
from tests.integration.test_yfinance_source import FakeProvider


@pytest.fixture
def workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, growth_company: FinancialSnapshot
) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("REPORTS_DIR", str(tmp_path / "reports"))
    save_snapshot(growth_company, tmp_path / "cache")
    return tmp_path


def run(args: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, Any]]:
    code = cli.main(args)
    return code, json.loads(capsys.readouterr().out)


def write(path: Path, payload: object) -> str:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path.name


SID = "a" * 16


class TestSnapshotCommands:
    @pytest.mark.parametrize(
        ("command", "key"),
        [
            ("fundamentals", "gross_margin_trend"),
            ("cashflow", "fcf"),
            ("estimates", "scenarios"),
            ("dilution", "offering_profile"),
            ("peakout", "verdict"),
            ("turnaround", "stage"),
            ("technicals", "daily_trend"),
        ],
    )
    def test_metric_commands(
        self, workspace: Path, capsys: pytest.CaptureFixture[str], command: str, key: str
    ) -> None:
        code, out = run([command, "--snapshot", SID], capsys)
        assert code == 0
        assert key in out

    def test_metrics_bundle(self, workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
        code, out = run(["metrics", "--snapshot", SID], capsys)
        assert code == 0
        assert {"fundamentals", "cashflow", "estimates", "technicals"} <= out.keys()

    def test_valuation(self, workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
        bench = write(
            workspace / "bench.json", {"peer_avg": 25, "history_5y_avg": 22, "basis": "forward"}
        )
        code, out = run(["valuation", "--snapshot", SID, "--benchmark", bench], capsys)
        assert code == 0
        assert out["applied_multiple"] == 22

    def test_dcf(self, workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
        params = write(
            workspace / "dcf.json",
            {"growth_rates": [0.1] * 5, "wacc": 0.09, "terminal_growth": 0.02},
        )
        code, out = run(["dcf", "--snapshot", SID, "--params", params], capsys)
        assert code == 0
        assert out["intrinsic_value_per_share"] > 0

    def test_sensitivity(self, workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
        code, out = run(["sensitivity", "--snapshot", SID, "--per", "20"], capsys)
        assert code == 0
        assert len(out["cells"]) == 9

    def test_unknown_snapshot_is_sanitised(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, out = run(["fundamentals", "--snapshot", "f" * 16], capsys)
        assert code == 2
        assert out["error"]["code"] == "INVALID_INPUT"
        assert str(workspace) not in json.dumps(out)


class TestAccountAndDecision:
    def test_position_size(self, workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
        account = write(
            workspace / "account.json",
            {
                "total_assets": "100000000",
                "cash": "30000000",
                "max_tolerable_loss_pct": 0.1,
                "holdings": [
                    {"ticker": "AAPL", "market_value": "70000000", "category": "blue_chip"}
                ],
            },
        )
        code, out = run(
            [
                "position-size",
                "--account",
                account,
                "--ticker",
                "005930.KS",
                "--category",
                "blue_chip",
            ],
            capsys,
        )
        assert code == 0
        assert out["allowed_buy_amount"] == "10000000"

    def test_decide(self, workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
        payload = write(
            workspace / "decide.json",
            {
                "scores": {"outlook": 2, "price": 1, "risk": 1, "chart": 1},
                "conflict": {"is_holder": False},
                "allowed_amount": "1000000",
            },
        )
        code, out = run(["decide", "--input", payload], capsys)
        assert code == 0
        assert out["decision"] == "buy"

    def test_invalid_input_lists_fields_not_values(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        account = write(
            workspace / "bad.json",
            {"total_assets": "-5", "cash": "secret-value", "max_tolerable_loss_pct": 0.1},
        )
        code, out = run(
            ["position-size", "--account", account, "--ticker", "AAPL", "--category", "blue_chip"],
            capsys,
        )
        assert code == 2
        assert out["error"]["code"] == "INVALID_INPUT"
        assert "secret-value" not in json.dumps(out)

    def test_rejects_paths_outside_workspace(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, out = run(["decide", "--input", "/etc/passwd"], capsys)
        assert code == 2
        assert out["error"]["code"] == "INVALID_INPUT"


class TestValidateReport:
    def _bundle(self, workspace: Path, capsys: pytest.CaptureFixture[str]) -> str:
        _, out = run(["metrics", "--snapshot", SID], capsys)
        return write(workspace / "metrics.json", out)

    def test_valid_analyst_report(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        metrics = self._bundle(workspace, capsys)
        report = write(
            workspace / "r.json",
            {
                "snapshot_id": SID,
                "agent": "fundamental",
                "criterion": "outlook",
                "score": 1,
                "findings": [
                    {"claim": "FCF 증가", "evidence_refs": ["cashflow.fcf.3"], "stance": "positive"}
                ],
                "metrics": {},
            },
        )
        code, out = run(
            ["validate-report", "--kind", "analyst", "--file", report, "--metrics", metrics], capsys
        )
        assert code == 0
        assert out == {"valid": True, "missing_refs": []}

    def test_unknown_evidence_ref_fails(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        metrics = self._bundle(workspace, capsys)
        report = write(
            workspace / "r.json",
            {
                "snapshot_id": SID,
                "agent": "fundamental",
                "criterion": "outlook",
                "score": 1,
                "findings": [
                    {
                        "claim": "지어낸 수치",
                        "evidence_refs": ["cashflow.made_up"],
                        "stance": "positive",
                    }
                ],
                "metrics": {},
            },
        )
        code, out = run(
            ["validate-report", "--kind", "analyst", "--file", report, "--metrics", metrics], capsys
        )
        assert code == 1
        assert out == {"valid": False, "missing_refs": ["cashflow.made_up"]}


class TestFetch:
    def test_fetch_saves_snapshot(
        self, workspace: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(cli, "make_provider", lambda ticker: FakeProvider())
        monkeypatch.setattr(cli, "utc_now", lambda: datetime(2025, 1, 15, tzinfo=UTC))
        code, out = run(["fetch", "--ticker", "MSFT", "--no-filings", "--no-fx"], capsys)
        assert code == 0
        assert (workspace / "cache" / f"{out['snapshot_id']}.json").exists()

    def test_fetch_rejects_bad_ticker(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, out = run(["fetch", "--ticker", "rm -rf /"], capsys)
        assert code == 2
        assert out["error"]["code"] == "INVALID_INPUT"

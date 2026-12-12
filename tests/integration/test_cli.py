from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from advisor.cli import main as cli
from advisor.io.cache import save_snapshot
from advisor.schemas.financials import FinancialSnapshot, ShareCount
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


class TestAgentHelpers:
    def test_metrics_out_writes_file(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, out = run(
            ["metrics", "--snapshot", SID, "--out", "reports/GROW/metrics.json"], capsys
        )
        assert code == 0
        assert out == {"saved": "reports/GROW/metrics.json"}
        saved = json.loads((workspace / "reports/GROW/metrics.json").read_text(encoding="utf-8"))
        assert "cashflow" in saved

    def test_metrics_out_rejects_outside_workspace(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, out = run(["metrics", "--snapshot", SID, "--out", "../escape.json"], capsys)
        assert code == 2
        assert out["error"]["code"] == "INVALID_INPUT"

    def test_benchmark_from_values(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, out = run(
            [
                "benchmark",
                "--multiple",
                "forward_psr",
                "--values",
                "8,6,-1",
                "--history-avg",
                "5.5",
                "--out",
                "bench.json",
            ],
            capsys,
        )
        assert code == 0
        assert out["benchmark"] == {
            "peer_avg": 7.0,
            "history_5y_avg": 5.5,
            "user": None,
            "basis": "forward",
        }
        assert out["peer_count"] == 2
        assert (workspace / "bench.json").exists()

    def test_benchmark_from_peers(
        self, workspace: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        infos = {"AAA": {"forwardPE": 20.0}, "BBB": {"forwardPE": 30.0}, "CCC": {}}
        monkeypatch.setattr(cli, "peer_info", lambda t: infos[t])
        code, out = run(
            ["benchmark", "--multiple", "forward_per", "--peers", "aaa,BBB,CCC"], capsys
        )
        assert code == 0
        assert out["benchmark"]["peer_avg"] == 25.0
        assert out["benchmark"]["basis"] == "forward"
        assert out["missing_peers"] == ["CCC"]

    def test_benchmark_needs_source(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, _ = run(["benchmark", "--multiple", "pbr"], capsys)
        assert code == 2

    def test_macro(
        self, workspace: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(cli, "history_closes", lambda s: [float(x) for x in range(1, 300)])
        code, out = run(["macro"], capsys)
        assert code == 0
        assert {i["symbol"] for i in out["indicators"]} == {"^TNX", "KRW=X", "^GSPC", "^KS11"}


class TestEvidenceAcrossEngineOutputs:
    def test_engine_output_saved_and_used_as_evidence(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        bench = write(workspace / "bench.json", {"peer_avg": 25, "basis": "forward"})
        run(["metrics", "--snapshot", SID, "--out", "run/metrics.json"], capsys)
        code, out = run(
            [
                "valuation",
                "--snapshot",
                SID,
                "--benchmark",
                bench,
                "--out",
                "run/engine/valuation.json",
            ],
            capsys,
        )
        assert (code, out) == (0, {"saved": "run/engine/valuation.json"})
        report = write(
            workspace / "r.json",
            {
                "snapshot_id": SID,
                "agent": "valuation",
                "criterion": "price",
                "score": 0,
                "findings": [
                    {
                        "claim": "적용 PER 25배",
                        "evidence_refs": ["valuation.applied_multiple"],
                        "stance": "neutral",
                    },
                    {"claim": "FCF", "evidence_refs": ["cashflow.fcf"], "stance": "positive"},
                ],
                "metrics": {},
            },
        )
        code, out = run(
            [
                "validate-report",
                "--kind",
                "analyst",
                "--file",
                report,
                "--metrics",
                "run/metrics.json",
                "--metrics",
                "run/engine/valuation.json",
            ],
            capsys,
        )
        assert (code, out) == (0, {"valid": True, "missing_refs": []})


def final_report(conditions: list[dict[str, object]]) -> dict[str, object]:
    criteria = ("outlook", "price", "risk", "chart", "account")
    return {
        "ticker": "AAPL",
        "snapshot_id": SID,
        "rows": [
            {"criterion": c, "summary": "s", "evidence_refs": ["cashflow.fcf"]} for c in criteria
        ],
        "decision": "hold",
        "allowed_amount": "0",
        "change_conditions": conditions,
    }


class TestFinalValidation:
    """판단을 바꿀 조건도 실제 지표 경로·값이어야 한다."""

    def _validate(self, workspace: Path, capsys: pytest.CaptureFixture[str], report: str) -> Any:
        bench = write(workspace / "bench.json", {"peer_avg": 25, "basis": "forward"})
        run(["metrics", "--snapshot", SID, "--out", "run/metrics.json"], capsys)
        run(
            [
                "valuation",
                "--snapshot",
                SID,
                "--benchmark",
                bench,
                "--out",
                "run/engine/valuation.json",
            ],
            capsys,
        )
        return run(
            [
                "validate-report",
                "--kind",
                "final",
                "--file",
                report,
                "--metrics",
                "run/metrics.json",
                "--metrics",
                "run/engine/valuation.json",
            ],
            capsys,
        )

    def test_known_metric_and_value_pass(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Arrange
        condition = {
            "metric": "valuation.price_position",
            "operator": "==",
            "threshold": "in_band",
            "then_decision": "buy",
        }
        report = write(workspace / "f.json", final_report([condition]))

        # Act
        code, out = self._validate(workspace, capsys, report)

        # Assert
        assert (code, out["valid"], out["invalid_conditions"]) == (0, True, [])

    def test_unknown_enum_value_fails(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Arrange
        condition = {
            "metric": "valuation.price_position",
            "operator": "==",
            "threshold": "within_band",
            "then_decision": "buy",
        }
        report = write(workspace / "f.json", final_report([condition]))

        # Act
        code, out = self._validate(workspace, capsys, report)

        # Assert
        assert code != 0
        assert out["valid"] is False
        assert out["invalid_conditions"][0]["metric"] == "valuation.price_position"
        assert "in_band" in out["invalid_conditions"][0]["allowed"]

    def test_unknown_metric_path_fails(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Arrange
        condition = {
            "metric": "valuation.no_such_field",
            "operator": ">",
            "threshold": 1.0,
            "then_decision": "buy",
        }
        report = write(workspace / "f.json", final_report([condition]))

        # Act
        code, out = self._validate(workspace, capsys, report)

        # Assert
        assert code != 0
        assert out["invalid_conditions"][0]["metric"] == "valuation.no_such_field"

    def test_numeric_threshold_on_text_metric_fails(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Arrange
        condition = {
            "metric": "valuation.price_position",
            "operator": ">",
            "threshold": 3.0,
            "then_decision": "buy",
        }
        report = write(workspace / "f.json", final_report([condition]))

        # Act
        code, out = self._validate(workspace, capsys, report)

        # Assert
        assert code != 0
        assert "숫자 임계값" in out["invalid_conditions"][0]["reason"]


class TestBooleanConditions:
    def test_boolean_threshold_on_boolean_metric_passes(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Arrange: 참·거짓 지표를 metrics.json에 넣는다
        run(["metrics", "--snapshot", SID, "--out", "run/metrics.json"], capsys)
        condition = {
            "metric": "technicals.breakout_volume_ok",
            "operator": "==",
            "threshold": True,
            "then_decision": "buy",
        }
        report = write(workspace / "f.json", final_report([condition]))
        bundle = json.loads((workspace / "run" / "metrics.json").read_text(encoding="utf-8"))
        bundle["technicals"]["breakout_volume_ok"] = False
        write(workspace / "run" / "metrics.json", bundle)

        # Act
        code, out = run(
            [
                "validate-report",
                "--kind",
                "final",
                "--file",
                report,
                "--metrics",
                "run/metrics.json",
            ],
            capsys,
        )

        # Assert
        assert (code, out["invalid_conditions"]) == (0, [])

    def test_boolean_threshold_on_number_fails(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run(["metrics", "--snapshot", SID, "--out", "run/metrics.json"], capsys)
        condition = {
            "metric": "cashflow.cash_runway_months",
            "operator": "==",
            "threshold": True,
            "then_decision": "buy",
        }
        report = write(workspace / "f.json", final_report([condition]))
        code, out = run(
            [
                "validate-report",
                "--kind",
                "final",
                "--file",
                report,
                "--metrics",
                "run/metrics.json",
            ],
            capsys,
        )
        assert code != 0
        assert "참·거짓" in out["invalid_conditions"][0]["reason"]


class TestEvidenceMerge:
    def test_same_stem_is_merged_not_overwritten(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Arrange: metrics.json에 technicals가 있고, 넥라인을 넣은 technicals.json이 따로 있다
        run(["metrics", "--snapshot", SID, "--out", "run/metrics.json"], capsys)
        (workspace / "run" / "engine").mkdir(parents=True)
        write(workspace / "run" / "engine" / "technicals.json", {"neckline_breakout": {"x": 1}})
        report = write(
            workspace / "r.json",
            {
                "snapshot_id": SID,
                "agent": "technical",
                "criterion": "chart",
                "score": 0,
                "findings": [
                    {
                        "claim": "일봉 추세",
                        "evidence_refs": [
                            "technicals.daily_trend",
                            "technicals.neckline_breakout.x",
                        ],
                        "stance": "neutral",
                    }
                ],
                "metrics": {},
            },
        )

        # Act
        code, out = run(
            [
                "validate-report",
                "--kind",
                "analyst",
                "--file",
                report,
                "--metrics",
                "run/metrics.json",
                "--metrics",
                "run/engine/technicals.json",
            ],
            capsys,
        )

        # Assert
        assert (code, out) == (0, {"valid": True, "missing_refs": []})


class TestClassify:
    def test_classify_without_benchmark(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Act
        code, out = run(["classify", "--snapshot", SID], capsys)

        # Assert
        assert code == 0
        assert set(out) == {
            "company_type",
            "classification_reason",
            "primary_multiple",
            "benchmark_basis",
        }

    def test_classify_force_type(self, workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
        code, out = run(["classify", "--snapshot", SID, "--force-type", "financial"], capsys)
        assert (code, out["company_type"], out["primary_multiple"]) == (0, "financial", "pbr")


class TestSignals:
    def test_signals_then_decide_uses_engine_flags(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Arrange: 품질 좋음 + 밴드 위(비쌈) → 규칙 1이 CIO 입력과 무관하게 걸려야 한다
        bench = write(workspace / "bench.json", {"user": 80, "basis": "forward"})
        run(
            [
                "valuation",
                "--snapshot",
                SID,
                "--benchmark",
                bench,
                "--out",
                "run/engine/valuation.json",
            ],
            capsys,
        )
        valuation = json.loads((workspace / "run/engine/valuation.json").read_text("utf-8"))
        valuation["price_position"] = "above_band"
        write(workspace / "run" / "engine" / "valuation.json", valuation)
        code, out = run(
            [
                "signals",
                "--snapshot",
                SID,
                "--valuation",
                "run/engine/valuation.json",
                "--out",
                "run/engine/signals.json",
            ],
            capsys,
        )
        assert code == 0
        payload = write(
            workspace / "decide.json",
            {
                "scores": {"outlook": 2, "price": 0, "risk": 1, "chart": 1},
                "conflict": {"quality_good": False, "expensive": False},
                "allowed_amount": "1000000",
            },
        )

        # Act
        code, out = run(
            ["decide", "--input", payload, "--signals", "run/engine/signals.json"], capsys
        )

        # Assert
        assert code == 0
        assert out["applied_rule"] == "rule_1_quality_expensive"
        assert {"quality_good", "expensive"} <= set(out["derived_inputs"])

    def test_decide_without_signals_keeps_manual_inputs(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        payload = write(
            workspace / "decide.json",
            {
                "scores": {"outlook": 2, "price": 1, "risk": 1, "chart": 1},
                "conflict": {},
                "allowed_amount": "1000000",
            },
        )
        code, out = run(["decide", "--input", payload], capsys)
        assert (code, out["derived_inputs"]) == (0, [])


class TestCompoundConditions:
    def test_all_of_clauses_are_each_validated(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Arrange: "밴드 안 AND 일봉 상승"처럼 여러 조건을 함께 충족해야 판단이 바뀐다
        bench = write(workspace / "bench.json", {"peer_avg": 25, "basis": "forward"})
        run(["metrics", "--snapshot", SID, "--out", "run/metrics.json"], capsys)
        run(
            [
                "valuation",
                "--snapshot",
                SID,
                "--benchmark",
                bench,
                "--out",
                "run/engine/valuation.json",
            ],
            capsys,
        )
        condition = {
            "metric": "valuation.price_position",
            "operator": "==",
            "threshold": "in_band",
            "then_decision": "buy",
            "all_of": [
                {"metric": "technicals.daily_trend", "operator": "==", "threshold": "up"},
                {"metric": "technicals.no_such", "operator": ">", "threshold": 1},
            ],
        }
        report = write(workspace / "f.json", final_report([condition]))

        # Act
        code, out = run(
            [
                "validate-report",
                "--kind",
                "final",
                "--file",
                report,
                "--metrics",
                "run/metrics.json",
                "--metrics",
                "run/engine/valuation.json",
            ],
            capsys,
        )

        # Assert
        assert code != 0
        assert [p["metric"] for p in out["invalid_conditions"]] == ["technicals.no_such"]


def committee_report(refs: list[str], votes: tuple[str, ...]) -> dict[str, object]:
    investors = ("buffett", "soros", "dalio", "wood", "ackman", "burry")
    return {
        "ticker": "GROW",
        "snapshot_id": SID,
        "votes": [
            {
                "investor": investor,
                "vote": vote,
                "rationale": "r",
                "key_condition": "c",
                "evidence_refs": refs,
            }
            for investor, vote in zip(investors, votes, strict=True)
        ],
        "devils_advocate": ["반론"],
    }


class TestCommittee:
    def test_committee_refs_are_validated(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Arrange
        run(["metrics", "--snapshot", SID, "--out", "run/metrics.json"], capsys)
        votes = ("hold",) * 6
        report = write(workspace / "c.json", committee_report(["cashflow.fcf", "nope.x"], votes))

        # Act
        code, out = run(
            [
                "validate-report",
                "--kind",
                "committee",
                "--file",
                report,
                "--metrics",
                "run/metrics.json",
            ],
            capsys,
        )

        # Assert
        assert code != 0
        assert out["missing_refs"] == ["nope.x"] * 6

    def test_tally_counts_votes(self, workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
        # Arrange
        votes = ("buy", "hold", "hold", "avoid", "hold", "avoid")
        report = write(workspace / "c.json", committee_report(["cashflow.fcf"], votes))

        # Act
        code, out = run(["tally", "--file", report], capsys)

        # Assert
        assert code == 0
        assert out == {"buy": 1, "hold": 3, "avoid": 2, "majority": "hold"}

    def test_tally_tie_has_no_majority(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        votes = ("buy", "buy", "buy", "avoid", "avoid", "avoid")
        report = write(workspace / "c.json", committee_report(["cashflow.fcf"], votes))
        code, out = run(["tally", "--file", report], capsys)
        assert (code, out["majority"]) == (0, None)


class TestKoreanFetch:
    def test_fetch_attaches_dart_share_count(
        self, workspace: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Arrange
        count = ShareCount(
            year=2026,
            report_code="11014",
            common_issued=10.0,
            common_treasury=0.0,
            common_outstanding=10.0,
        )
        monkeypatch.setattr(cli, "make_provider", lambda ticker: FakeProvider())
        monkeypatch.setattr(cli, "utc_now", lambda: datetime(2026, 12, 12, tzinfo=UTC))
        monkeypatch.setattr(cli, "korean_filings", lambda ticker, settings: ((), count))

        # Act
        code, out = run(["fetch", "--ticker", "005930.KS", "--no-fx"], capsys)

        # Assert
        assert code == 0
        saved = json.loads((workspace / "cache" / f"{out['snapshot_id']}.json").read_text("utf-8"))
        assert saved["share_count"]["common_outstanding"] == 10.0


class TestDecimalAndConstraintConditions:
    def _position(self, workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
        run(["metrics", "--snapshot", SID, "--out", "run/metrics.json"], capsys)
        account = write(
            workspace / "acct.json",
            {
                "total_assets": "100000000",
                "cash": "100000000",
                "max_tolerable_loss_pct": 0.1,
                "holdings": [],
            },
        )
        run(
            [
                "position-size",
                "--account",
                account,
                "--ticker",
                "AAPL",
                "--category",
                "blue_chip",
                "--out",
                "run/engine/position_size.json",
            ],
            capsys,
        )

    def _validate(
        self, workspace: Path, capsys: pytest.CaptureFixture[str], condition: dict[str, object]
    ) -> tuple[int, dict[str, Any]]:
        report = write(workspace / "f.json", final_report([condition]))
        return run(
            [
                "validate-report",
                "--kind",
                "final",
                "--file",
                report,
                "--metrics",
                "run/metrics.json",
                "--metrics",
                "run/engine/position_size.json",
            ],
            capsys,
        )

    def test_decimal_amount_accepts_numeric_threshold(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Arrange: 금액은 Decimal이라 JSON에 문자열("10000000")로 저장된다
        self._position(workspace, capsys)
        condition = {
            "metric": "position_size.allowed_buy_amount",
            "operator": ">",
            "threshold": 0,
            "then_decision": "buy",
        }

        # Act
        code, out = self._validate(workspace, capsys, condition)

        # Assert
        assert (code, out["invalid_conditions"]) == (0, [])

    def test_unknown_binding_constraint_fails(
        self, workspace: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._position(workspace, capsys)
        condition = {
            "metric": "position_size.binding_constraint",
            "operator": "==",
            "threshold": "money",
            "then_decision": "buy",
        }
        code, out = self._validate(workspace, capsys, condition)
        assert code != 0
        assert set(out["invalid_conditions"][0]["allowed"]) == {
            "weight",
            "cash_floor",
            "loss_limit",
        }

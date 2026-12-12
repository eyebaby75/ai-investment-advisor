from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from advisor.errors import InvalidInputError
from advisor.io.cache import load_snapshot, save_snapshot
from advisor.io.fx import to_krw
from advisor.io.report_store import save_report
from advisor.schemas.financials import FinancialSnapshot


class TestCache:
    def test_roundtrip(self, tmp_path: Path, growth_company: FinancialSnapshot) -> None:
        path = save_snapshot(growth_company, tmp_path)
        assert path.name == f"{growth_company.snapshot_id}.json"
        assert load_snapshot(growth_company.snapshot_id, tmp_path) == growth_company

    @pytest.mark.parametrize("bad", ["../../etc/passwd", "ABC", "a" * 8])
    def test_rejects_unsafe_ids(self, tmp_path: Path, bad: str) -> None:
        with pytest.raises(InvalidInputError):
            load_snapshot(bad, tmp_path)

    def test_missing_snapshot(self, tmp_path: Path) -> None:
        with pytest.raises(InvalidInputError, match="스냅샷"):
            load_snapshot("c" * 16, tmp_path)


class TestReportStore:
    def test_saves_under_ticker_and_date(
        self, tmp_path: Path, growth_company: FinancialSnapshot
    ) -> None:
        path = save_report(
            "005930.KS", "fundamental", growth_company, tmp_path, day=date(2025, 1, 2)
        )
        assert path == tmp_path / "005930.KS" / "2025-01-02" / "fundamental.json"
        assert path.read_text(encoding="utf-8").startswith("{")

    def test_rejects_bad_name(self, tmp_path: Path, growth_company: FinancialSnapshot) -> None:
        with pytest.raises(InvalidInputError):
            save_report("AAPL", "../x", growth_company, tmp_path)


class TestFx:
    def test_usd_to_krw(self) -> None:
        assert to_krw(Decimal("10.5"), "USD", 1400.0) == Decimal("14700")

    def test_krw_passthrough(self) -> None:
        assert to_krw(Decimal("5000"), "KRW", None) == Decimal("5000")

    def test_usd_requires_rate(self) -> None:
        with pytest.raises(InvalidInputError):
            to_krw(Decimal("1"), "USD", None)

    def test_unsupported_currency(self) -> None:
        with pytest.raises(InvalidInputError):
            to_krw(Decimal("1"), "JPY", 9.0)

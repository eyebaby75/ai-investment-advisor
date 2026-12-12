from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Callable
from datetime import date
from typing import Any

import httpx
import pytest

from advisor.errors import DataUnavailableError
from advisor.io.dart_source import (
    MAX_DART_PAGES,
    DartClient,
    parse_corp_codes,
    parse_dart_list,
    parse_share_count,
)
from advisor.io.edgar_source import EdgarClient, parse_submissions
from advisor.io.http import get_json

SUBMISSIONS: dict[str, Any] = {
    "filings": {
        "recent": {
            "form": ["8-K", "4", "S-3", "424B5", "10-Q"],
            "filingDate": ["2024-12-01", "2024-11-20", "2024-10-01", "2024-10-03", "2024-08-01"],
            "accessionNumber": ["0001-24-1", "0001-24-2", "0001-24-3", "0001-24-4", "0001-24-5"],
            "primaryDocument": ["a.htm", "b.xml", "c.htm", "d.htm", "e.htm"],
            "primaryDocDescription": ["8-K", "", "S-3", "424B5", "10-Q"],
        }
    }
}


def no_sleep(_: float) -> None:
    return None


class TestHttp:
    def test_retries_then_succeeds(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(429) if calls["n"] < 3 else httpx.Response(200, json={"ok": 1})

        client = httpx.Client(transport=httpx.MockTransport(handler))
        assert get_json(client, "https://x.test/a", sleep=no_sleep) == {"ok": 1}
        assert calls["n"] == 3

    def test_error_message_hides_query_secrets(self) -> None:
        client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
        with pytest.raises(DataUnavailableError) as info:
            get_json(client, "https://x.test/a", params={"crtfc_key": "SECRET"}, sleep=no_sleep)
        assert "SECRET" not in info.value.user_message


class TestEdgar:
    def test_parse_submissions_keeps_relevant_forms(self) -> None:
        events = parse_submissions(SUBMISSIONS, cik=320193)
        assert [e.form for e in events] == ["8-K", "424B5", "S-3", "10-Q"]
        assert events[0].filed == date(2024, 12, 1)
        assert events[0].url.startswith("https://www.sec.gov/Archives/edgar/data/320193/")

    def test_client_sends_user_agent_and_resolves_cik(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            if request.url.path.endswith("company_tickers.json"):
                return httpx.Response(200, json={"0": {"cik_str": 320193, "ticker": "AAPL"}})
            return httpx.Response(200, json=SUBMISSIONS)

        http = httpx.Client(transport=httpx.MockTransport(handler))
        client = EdgarClient("Tester tester@example.com", http=http, sleep=no_sleep)
        events = client.recent_filings("aapl")
        assert len(events) == 4
        assert all(r.headers["User-Agent"] == "Tester tester@example.com" for r in seen)
        assert "CIK0000320193.json" in str(seen[-1].url)

    def test_unknown_ticker(self) -> None:
        http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
        client = EdgarClient("Tester t@example.com", http=http, sleep=no_sleep)
        with pytest.raises(DataUnavailableError, match="CIK"):
            client.recent_filings("ZZZZ")


def corp_zip() -> bytes:
    xml = (
        "<result><list><corp_code>00126380</corp_code><corp_name>가상전자</corp_name>"
        "<stock_code>005930</stock_code></list><list><corp_code>00000001</corp_code>"
        "<corp_name>비상장</corp_name><stock_code> </stock_code></list></result>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("CORPCODE.xml", xml.encode("utf-8"))
    return buffer.getvalue()


DART_LIST = {
    "status": "000",
    "list": [
        {
            "report_nm": "주요사항보고서(유상증자결정)",
            "rcept_dt": "20241105",
            "rcept_no": "20241105000001",
        },
        {"report_nm": "분기보고서 (2024.09)", "rcept_dt": "20241114", "rcept_no": "20241114000002"},
    ],
}


class TestDart:
    def test_parse_corp_codes(self) -> None:
        assert parse_corp_codes(corp_zip()) == {"005930": "00126380"}

    def test_parse_list(self) -> None:
        events = parse_dart_list(DART_LIST)
        assert [e.form for e in events] == ["DART:분기보고서", "DART:유상증자"]
        assert events[0].filed == date(2024, 11, 14)
        assert "rcpNo=20241114000002" in events[0].url

    def test_no_data_status_returns_empty(self) -> None:
        assert parse_dart_list({"status": "013", "message": "조회된 데이타가 없습니다."}) == ()

    def test_error_status_raises_without_key(self) -> None:
        with pytest.raises(DataUnavailableError) as info:
            parse_dart_list({"status": "010", "message": "등록되지 않은 키입니다."})
        assert "010" in info.value.user_message

    def test_client_flow(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("corpCode.xml"):
                return httpx.Response(200, content=corp_zip())
            assert request.url.params["corp_code"] == "00126380"
            return httpx.Response(200, content=json.dumps(DART_LIST).encode())

        client = DartClient(
            "KEY", http=httpx.Client(transport=httpx.MockTransport(handler)), sleep=no_sleep
        )
        events = client.recent_filings("005930.KS", start=date(2024, 1, 1), end=date(2024, 12, 31))
        assert len(events) == 2

    def test_rejects_us_ticker(self) -> None:
        client = DartClient(
            "KEY",
            http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))),
            sleep=no_sleep,
        )
        with pytest.raises(DataUnavailableError, match="한국"):
            client.recent_filings("AAPL", start=date(2024, 1, 1), end=date(2024, 12, 31))


def dart_page(rows: list[dict[str, str]], page: int, total_page: int) -> dict[str, object]:
    return {"status": "000", "page_no": page, "total_page": total_page, "list": rows}


def dart_row(name: str, day: str, no: str) -> dict[str, str]:
    return {"report_nm": name, "rcept_dt": day, "rcept_no": no}


class TestDartPaging:
    """대기업은 공시가 100건을 넘어 정기보고서가 첫 페이지에서 밀려난다."""

    def _client(self, handler: Callable[[httpx.Request], httpx.Response]) -> DartClient:
        return DartClient(
            "KEY", http=httpx.Client(transport=httpx.MockTransport(handler)), sleep=no_sleep
        )

    def test_queries_periodic_and_major_reports_separately(self) -> None:
        # Arrange
        seen: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("corpCode.xml"):
                return httpx.Response(200, content=corp_zip())
            kind = request.url.params["pblntf_ty"]
            seen.append(kind)
            row = (
                dart_row("분기보고서 (2024.09)", "20241114", "1")
                if kind == "A"
                else dart_row("주요사항보고서(유상증자결정)", "20241105", "2")
            )
            return httpx.Response(200, json=dart_page([row], 1, 1))

        # Act
        events = self._client(handler).recent_filings(
            "005930.KS", start=date(2024, 1, 1), end=date(2024, 12, 31)
        )

        # Assert
        assert sorted(seen) == ["A", "B"]
        assert [e.form for e in events] == ["DART:분기보고서", "DART:유상증자"]

    def test_follows_pages_until_total_page(self) -> None:
        # Arrange
        pages: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("corpCode.xml"):
                return httpx.Response(200, content=corp_zip())
            if request.url.params["pblntf_ty"] == "B":
                return httpx.Response(200, json={"status": "013", "message": "없음"})
            page = int(request.url.params["page_no"])
            pages.append(str(page))
            row = dart_row(f"분기보고서 (2024.0{page})", f"2024010{page}", f"A{page}")
            return httpx.Response(200, json=dart_page([row], page, 3))

        # Act
        events = self._client(handler).recent_filings(
            "005930.KS", start=date(2024, 1, 1), end=date(2024, 12, 31)
        )

        # Assert
        assert pages == ["1", "2", "3"]
        assert len(events) == 3

    def test_page_limit_caps_requests(self) -> None:
        # Arrange
        calls: list[int] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("corpCode.xml"):
                return httpx.Response(200, content=corp_zip())
            page = int(request.url.params["page_no"])
            calls.append(page)
            row = dart_row(
                "사업보고서 (2023.12)", "20240301", f"{request.url.params['pblntf_ty']}{page}"
            )
            return httpx.Response(200, json=dart_page([row], page, 999))

        # Act
        self._client(handler).recent_filings(
            "005930.KS", start=date(2024, 1, 1), end=date(2024, 12, 31)
        )

        # Assert
        assert max(calls) == MAX_DART_PAGES

    def test_duplicate_receipts_are_merged(self) -> None:
        # Arrange
        same = dart_row("주요사항보고서(자기주식취득결정)", "20240601", "SAME")

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("corpCode.xml"):
                return httpx.Response(200, content=corp_zip())
            return httpx.Response(200, json=dart_page([same], 1, 1))

        # Act
        events = self._client(handler).recent_filings(
            "005930.KS", start=date(2024, 1, 1), end=date(2024, 12, 31)
        )

        # Assert
        assert len(events) == 1


def share_payload() -> dict[str, object]:
    def row(se: str, issued: str, treasury: str, outstanding: str) -> dict[str, str]:
        return {
            "se": se,
            "istc_totqy": issued,
            "tesstk_co": treasury,
            "distb_stock_co": outstanding,
        }

    return {
        "status": "000",
        "list": [
            row("보통주", "5,919,637,922", "210,000,000", "5,709,637,922"),
            row("우선주", "815,974,664", "-", "815,974,664"),
            row("합계", "6,735,612,586", "210,000,000", "6,525,612,586"),
        ],
    }


class TestDartShareCount:
    """OpenDART 주식총수 현황(stockTotqySttus)으로 보통주·우선주를 직접 받는다."""

    def test_parse_common_and_preferred(self) -> None:
        # Act
        count = parse_share_count(share_payload(), 2026, "11014")

        # Assert
        assert count is not None
        assert count.common_outstanding == 5_709_637_922
        assert count.preferred_outstanding == 815_974_664
        assert count.common_treasury == 210_000_000
        assert (count.year, count.report_code) == (2026, "11014")

    def test_no_data_returns_none(self) -> None:
        assert parse_share_count({"status": "013"}, 2026, "11014") is None

    def test_client_falls_back_to_older_reports(self) -> None:
        # Arrange: 3분기·반기 보고서는 아직 없고 1분기 보고서만 있다
        asked: list[tuple[str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("corpCode.xml"):
                return httpx.Response(200, content=corp_zip())
            key = (request.url.params["bsns_year"], request.url.params["reprt_code"])
            asked.append(key)
            if key == ("2026", "11013"):
                return httpx.Response(200, json=share_payload())
            return httpx.Response(200, json={"status": "013", "message": "없음"})

        client = DartClient(
            "KEY", http=httpx.Client(transport=httpx.MockTransport(handler)), sleep=no_sleep
        )

        # Act
        count = client.share_count("005930.KS", today=date(2026, 12, 12))

        # Assert
        assert asked == [("2026", "11014"), ("2026", "11012"), ("2026", "11013")]
        assert count is not None
        assert count.report_code == "11013"

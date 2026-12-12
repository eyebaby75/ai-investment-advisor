"""SEC EDGAR 공시 목록 (미국 종목)."""

from __future__ import annotations

import time
from datetime import date
from typing import Any

import httpx

from advisor.errors import DataUnavailableError
from advisor.io.http import RateLimiter, Sleep, get_json
from advisor.schemas.filings import FilingEvent

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"
RELEVANT_FORMS = frozenset({"10-K", "10-Q", "8-K", "S-3", "S-3ASR", "424B5", "424B3", "S-1"})
MAX_EVENTS = 60


def parse_submissions(payload: dict[str, Any], cik: int) -> tuple[FilingEvent, ...]:
    recent = payload.get("filings", {}).get("recent", {})
    rows = zip(
        recent.get("form", []),
        recent.get("filingDate", []),
        recent.get("accessionNumber", []),
        recent.get("primaryDocument", []),
        recent.get("primaryDocDescription", []),
        strict=False,
    )
    events = [
        FilingEvent(
            form=form,
            filed=date.fromisoformat(filed),
            title=(description or form)[:300],
            url=ARCHIVE_URL.format(
                cik=cik, accession=accession.replace("-", ""), document=document
            ),
        )
        for form, filed, accession, document, description in rows
        if form in RELEVANT_FORMS
    ]
    return tuple(sorted(events, key=lambda e: e.filed, reverse=True)[:MAX_EVENTS])


class EdgarClient:
    def __init__(
        self, user_agent: str, http: httpx.Client | None = None, sleep: Sleep = time.sleep
    ) -> None:
        self._http = http or httpx.Client()
        self._headers = {"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"}
        self._sleep = sleep
        self._limiter = RateLimiter(0.11, sleep=sleep)

    def _get(self, url: str) -> Any:
        self._limiter.wait()
        return get_json(self._http, url, headers=self._headers, sleep=self._sleep)

    def cik_for(self, ticker: str) -> int:
        table = self._get(TICKERS_URL)
        wanted = ticker.upper()
        for row in table.values():
            if str(row.get("ticker", "")).upper() == wanted:
                return int(row["cik_str"])
        raise DataUnavailableError(f"{wanted}의 SEC CIK를 찾을 수 없습니다")

    def recent_filings(self, ticker: str) -> tuple[FilingEvent, ...]:
        cik = self.cik_for(ticker)
        return parse_submissions(self._get(SUBMISSIONS_URL.format(cik=cik)), cik)

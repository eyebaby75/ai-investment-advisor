"""금융감독원 OpenDART 공시 목록 (한국 종목)."""

from __future__ import annotations

import io
import time
import zipfile
from datetime import date, datetime
from typing import Any
from xml.etree import ElementTree

import httpx

from advisor.errors import DataUnavailableError
from advisor.io.http import Sleep, get_json, get_response
from advisor.schemas.common import market_of
from advisor.schemas.filings import FilingEvent
from advisor.schemas.financials import ShareCount

CORP_CODE_URL = "https://opendart.fss.or.kr/api/corpCode.xml"
LIST_URL = "https://opendart.fss.or.kr/api/list.json"
SHARES_URL = "https://opendart.fss.or.kr/api/stockTotqySttus.json"
# 최신 보고서부터: 당해 3분기 → 반기 → 1분기 → 전년 사업보고서
SHARE_REPORTS = (("0", "11014"), ("0", "11012"), ("0", "11013"), ("-1", "11011"))
VIEWER_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"
NO_DATA = "013"
# A=정기공시(사업·반기·분기), B=주요사항보고(증자·사채·자기주식). 전체 조회는 최신 100건만 와서
# 대기업은 정기보고서가 밀려나므로 유형별로 나눠 페이지를 따라간다.
REPORT_TYPES = ("A", "B")
PAGE_SIZE = "100"
MAX_DART_PAGES = 5
# 보고서명 키워드 → 분류 (희석·정기 공시만 추린다)
KEYWORDS = (
    ("유상증자", "DART:유상증자"),
    ("전환사채", "DART:전환사채"),
    ("신주인수권부사채", "DART:신주인수권부사채"),
    ("사업보고서", "DART:사업보고서"),
    ("반기보고서", "DART:반기보고서"),
    ("분기보고서", "DART:분기보고서"),
    ("자기주식", "DART:자기주식"),
)


def parse_corp_codes(archive: bytes) -> dict[str, str]:
    """corpCode.xml(zip)에서 상장사 종목코드 → 고유번호 매핑을 만든다."""
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            xml = bundle.read(bundle.namelist()[0])
    except (zipfile.BadZipFile, IndexError) as exc:
        raise DataUnavailableError("DART 고유번호 파일 형식이 올바르지 않습니다") from exc
    root = ElementTree.fromstring(xml)
    mapping = {}
    for item in root.iter("list"):
        stock = (item.findtext("stock_code") or "").strip()
        if stock:
            mapping[stock] = (item.findtext("corp_code") or "").strip()
    return mapping


def _classify(report_name: str) -> str | None:
    return next((label for key, label in KEYWORDS if key in report_name), None)


def parse_dart_list(payload: dict[str, Any]) -> tuple[FilingEvent, ...]:
    status = str(payload.get("status", ""))
    if status == NO_DATA:
        return ()
    if status != "000":
        raise DataUnavailableError(f"DART 응답 오류 (status {status})")
    events = []
    for row in payload.get("list", []):
        label = _classify(str(row.get("report_nm", "")))
        if label is None:
            continue
        events.append(
            FilingEvent(
                form=label,
                filed=datetime.strptime(row["rcept_dt"], "%Y%m%d").date(),
                title=str(row["report_nm"])[:300],
                url=VIEWER_URL.format(rcept_no=row["rcept_no"]),
            )
        )
    return tuple(sorted(events, key=lambda e: e.filed, reverse=True))


def _count(raw: object) -> float:
    text = str(raw or "").replace(",", "").strip()
    return float(text) if text and text != "-" else 0.0


def parse_share_count(payload: dict[str, Any], year: int, report_code: str) -> ShareCount | None:
    status = str(payload.get("status", ""))
    if status == NO_DATA:
        return None
    if status != "000":
        raise DataUnavailableError(f"DART 응답 오류 (status {status})")
    rows = {str(r.get("se", "")).strip(): r for r in payload.get("list", [])}
    common, preferred = rows.get("보통주"), rows.get("우선주")
    if common is None or _count(common.get("distb_stock_co")) <= 0:
        return None
    return ShareCount(
        year=year,
        report_code=report_code,
        common_issued=_count(common.get("istc_totqy")),
        common_treasury=_count(common.get("tesstk_co")),
        common_outstanding=_count(common.get("distb_stock_co")),
        preferred_outstanding=_count(preferred.get("distb_stock_co")) if preferred else 0.0,
    )


class DartClient:
    def __init__(
        self, api_key: str, http: httpx.Client | None = None, sleep: Sleep = time.sleep
    ) -> None:
        self._key, self._http, self._sleep = api_key, http or httpx.Client(), sleep
        self._corp_codes: dict[str, str] | None = None

    def corp_code_for(self, stock_code: str) -> str:
        if self._corp_codes is None:  # 고유번호 파일(수 MB)은 한 번만 받는다
            response = get_response(
                self._http, CORP_CODE_URL, params={"crtfc_key": self._key}, sleep=self._sleep
            )
            self._corp_codes = parse_corp_codes(response.content)
        mapping = self._corp_codes
        if stock_code not in mapping:
            raise DataUnavailableError(f"{stock_code}의 DART 고유번호를 찾을 수 없습니다")
        return mapping[stock_code]

    def share_count(self, ticker: str, today: date) -> ShareCount | None:
        """가장 최근 정기보고서의 주식총수 현황. 없으면 None."""
        corp_code = self.corp_code_for(ticker.split(".", maxsplit=1)[0])
        for offset, code in SHARE_REPORTS:
            year = today.year + int(offset)
            params = {
                "crtfc_key": self._key,
                "corp_code": corp_code,
                "bsns_year": str(year),
                "reprt_code": code,
            }
            payload = get_json(self._http, SHARES_URL, params=params, sleep=self._sleep)
            found = parse_share_count(payload, year, code)
            if found is not None:
                return found
        return None

    def recent_filings(self, ticker: str, start: date, end: date) -> tuple[FilingEvent, ...]:
        if market_of(ticker) != "KR":
            raise DataUnavailableError("DART는 한국 상장 종목(######.KS/KQ)만 조회할 수 있습니다")
        corp_code = self.corp_code_for(ticker.split(".", maxsplit=1)[0])
        base = {
            "crtfc_key": self._key,
            "corp_code": corp_code,
            "page_count": PAGE_SIZE,
            "bgn_de": start.strftime("%Y%m%d"),
            "end_de": end.strftime("%Y%m%d"),
        }
        events = [e for kind in REPORT_TYPES for e in self._pages({**base, "pblntf_ty": kind})]
        unique = {event.url: event for event in events}
        return tuple(sorted(unique.values(), key=lambda e: e.filed, reverse=True))

    def _pages(self, params: dict[str, str]) -> list[FilingEvent]:
        events: list[FilingEvent] = []
        for page in range(1, MAX_DART_PAGES + 1):
            payload = get_json(
                self._http, LIST_URL, params={**params, "page_no": str(page)}, sleep=self._sleep
            )
            events.extend(parse_dart_list(payload))
            if page >= int(payload.get("total_page", 1) or 1):
                break
        return events

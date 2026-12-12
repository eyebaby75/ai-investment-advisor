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

CORP_CODE_URL = "https://opendart.fss.or.kr/api/corpCode.xml"
LIST_URL = "https://opendart.fss.or.kr/api/list.json"
VIEWER_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"
NO_DATA = "013"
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


class DartClient:
    def __init__(
        self, api_key: str, http: httpx.Client | None = None, sleep: Sleep = time.sleep
    ) -> None:
        self._key, self._http, self._sleep = api_key, http or httpx.Client(), sleep

    def corp_code_for(self, stock_code: str) -> str:
        response = get_response(
            self._http, CORP_CODE_URL, params={"crtfc_key": self._key}, sleep=self._sleep
        )
        mapping = parse_corp_codes(response.content)
        if stock_code not in mapping:
            raise DataUnavailableError(f"{stock_code}의 DART 고유번호를 찾을 수 없습니다")
        return mapping[stock_code]

    def recent_filings(self, ticker: str, start: date, end: date) -> tuple[FilingEvent, ...]:
        if market_of(ticker) != "KR":
            raise DataUnavailableError("DART는 한국 상장 종목(######.KS/KQ)만 조회할 수 있습니다")
        corp_code = self.corp_code_for(ticker.split(".", maxsplit=1)[0])
        params = {
            "crtfc_key": self._key,
            "corp_code": corp_code,
            "page_count": "100",
            "bgn_de": start.strftime("%Y%m%d"),
            "end_de": end.strftime("%Y%m%d"),
        }
        return parse_dart_list(get_json(self._http, LIST_URL, params=params, sleep=self._sleep))

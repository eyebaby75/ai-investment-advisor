"""yfinance 데이터 → FinancialSnapshot 변환. 필드 매핑은 이 파일 한곳에만 둔다."""

from __future__ import annotations

import hashlib
import math
from datetime import datetime
from typing import Any, Literal, Protocol

import pandas as pd
import yfinance as yf

from advisor.errors import DataUnavailableError
from advisor.schemas.filings import FilingEvent
from advisor.schemas.financials import FinancialSnapshot, PeriodFinancials, ShareCount
from advisor.schemas.market import EstimateSet, PriceBar, PriceHistory

StatementKind = Literal["income", "balance", "cashflow"]
PeriodType = Literal["annual", "quarterly"]
# 스키마 필드 → yfinance 행 이름 후보 (앞의 것 우선)
FIELDS: dict[str, tuple[str, ...]] = {
    "revenue": ("Total Revenue", "Operating Revenue"),
    "gross_profit": ("Gross Profit",),
    "operating_income": ("Operating Income", "Total Operating Income As Reported"),
    "sga": ("Selling General And Administration",),
    "rnd": ("Research And Development",),
    "net_income": ("Net Income", "Net Income Common Stockholders"),
    "ebitda": ("EBITDA", "Normalized EBITDA"),
    "shares_basic": ("Basic Average Shares", "Ordinary Shares Number"),
    "shares_diluted": ("Diluted Average Shares", "Basic Average Shares", "Ordinary Shares Number"),
    "cash_and_equivalents": (
        "Cash And Cash Equivalents",
        "Cash Cash Equivalents And Short Term Investments",
    ),
    "current_assets": ("Current Assets",),
    "current_liabilities": ("Current Liabilities",),
    "inventory": ("Inventory",),
    "ppe_net": ("Net PPE",),
    "long_term_debt": ("Long Term Debt",),
    "total_debt": ("Total Debt",),
    "retained_earnings": ("Retained Earnings",),
    "total_equity": ("Stockholders Equity", "Common Stock Equity"),
    "cfo": ("Operating Cash Flow",),
    "capex": ("Capital Expenditure",),
    "sbc": ("Stock Based Compensation",),
    "buyback": ("Repurchase Of Capital Stock",),
}
REQUIRED = ("revenue", "net_income", "cfo", "shares_diluted")
NULLABLE = ("inventory", "ppe_net", "ebitda", "sbc")
SILENT_ZERO = ("buyback",)  # 없으면 자사주 매입이 없었던 것으로 본다
PREFERRED = ("Preferred Shares Number",)
SHARE_FIELDS = ("shares_basic", "shares_diluted")
# 기간별 주식수 차이가 우선주 수의 절반 이상이면 우선주가 섞였다 빠졌다 하는 것으로 본다
MIXED_CLASS_RATIO = 0.5


class MarketDataProvider(Protocol):
    def statement(self, kind: StatementKind, quarterly: bool) -> pd.DataFrame: ...
    def history(self) -> pd.DataFrame: ...
    def info(self) -> dict[str, Any]: ...
    def eps_trend(self) -> pd.DataFrame | None: ...
    def earnings_history(self) -> pd.DataFrame | None: ...


def _value(frame: pd.DataFrame, labels: tuple[str, ...], column: Any) -> float | None:
    for label in labels:
        if label in frame.index and column in frame.columns:
            raw = frame.at[label, column]
            if raw is not None and not (isinstance(raw, float) and math.isnan(raw)):
                return float(raw)
    return None


def _lookup(frames: tuple[pd.DataFrame, ...], labels: tuple[str, ...], column: Any) -> float | None:
    for frame in frames:
        value = _value(frame, labels, column)
        if value is not None:
            return value
    return None


def _period(
    values: dict[str, float | None], end: Any, kind: PeriodType, gaps: list[str]
) -> PeriodFinancials | None:
    label = pd.Timestamp(end).date().isoformat()
    missing = [f for f in REQUIRED if values.get(f) is None]
    if missing:
        gaps.append(f"{label}: 필수 항목 없음({', '.join(missing)}) - 기간 제외")
        return None
    if values.get("gross_profit") is None:
        values["gross_profit"] = values["revenue"]
        gaps.append(f"{label}: gross_profit 없음 - 매출로 대체(금융업 등)")
    filled: dict[str, Any] = {}
    for name, raw in values.items():
        if raw is None and name not in NULLABLE:
            if name not in SILENT_ZERO:
                gaps.append(f"{label}: {name} 없음 - 0으로 처리")
            raw = 0.0  # noqa: PLW2901 - 결측을 0으로 대체
        filled[name] = raw
    if filled["operating_income"] == 0.0 and values.get("operating_income") is None:
        filled["operating_income"] = filled["net_income"]
    return PeriodFinancials(period_end=pd.Timestamp(end).date(), period_type=kind, **filled)


def frames_to_periods(
    income: pd.DataFrame, balance: pd.DataFrame, cashflow: pd.DataFrame, kind: PeriodType
) -> tuple[tuple[PeriodFinancials, ...], tuple[str, ...]]:
    """yfinance 재무제표(최신 열 먼저)를 오래된 순 기간 목록으로 바꾼다."""
    gaps: list[str] = []
    periods = []
    preferred = 0.0
    frames = (income, balance, cashflow)
    for column in sorted(income.columns):
        values = {name: _lookup(frames, labels, column) for name, labels in FIELDS.items()}
        preferred = max(preferred, _value(balance, PREFERRED, column) or 0.0)
        period = _period(values, column, kind, gaps)
        if period is not None:
            periods.append(period)
    normalized, share_gaps = normalize_share_classes(tuple(periods), preferred)
    return normalized, tuple(gaps) + share_gaps


def normalize_share_classes(
    periods: tuple[PeriodFinancials, ...], preferred: float
) -> tuple[tuple[PeriodFinancials, ...], tuple[str, ...]]:
    """한국 종목: 우선주가 빠진 기간에 우선주를 더해 보통주+우선주(한국 EPS) 기준으로 맞춘다."""
    if preferred <= 0 or len(periods) < 2:
        return periods, ()
    low = min(p.shares_diluted for p in periods)
    high = max(p.shares_diluted for p in periods)
    if high - low < preferred * MIXED_CLASS_RATIO:
        return periods, ()  # 한 종류로 일관됨
    result, gaps = [], []
    for period in periods:
        if period.shares_diluted - low >= preferred * MIXED_CLASS_RATIO:
            result.append(period)
            continue
        update = {f: getattr(period, f) + preferred for f in SHARE_FIELDS}
        result.append(period.model_copy(update=update))
        label = f"{period.period_end.isoformat()}({period.period_type})"
        gaps.append(f"{label}: 주식수에 우선주 누락 - 보통주+우선주 기준으로 보정")
    return tuple(result), tuple(gaps)


def history_to_prices(frame: pd.DataFrame) -> PriceHistory:
    if frame is None or frame.empty:
        raise DataUnavailableError("가격 이력을 가져오지 못했습니다")
    bars = tuple(
        PriceBar(
            day=pd.Timestamp(idx).date(),
            open=float(row["Open"]),
            high=float(row["High"]),
            low=float(row["Low"]),
            close=float(row["Close"]),
            volume=float(row["Volume"]),
        )
        for idx, row in frame.dropna(subset=["Close"]).iterrows()
    )
    return PriceHistory(bars=bars)


def estimates_from(
    eps_trend: pd.DataFrame | None, earnings_history: pd.DataFrame | None
) -> EstimateSet | None:
    trend: tuple[float, ...] = ()
    if eps_trend is not None and not eps_trend.empty and "+1y" in eps_trend.index:
        order = ("90daysAgo", "60daysAgo", "30daysAgo", "7daysAgo", "current")
        row = eps_trend.loc["+1y"]
        trend = tuple(float(row[c]) for c in order if c in row and pd.notna(row[c]))
    surprise = None
    if (
        earnings_history is not None
        and not earnings_history.empty
        and "surprisePercent" in earnings_history
    ):
        last = earnings_history["surprisePercent"].dropna()
        surprise = float(last.iloc[-1]) if not last.empty else None
    if not trend and surprise is None:
        return None
    return EstimateSet(
        eps_trend=trend, last_surprise_pct=surprise, next_fy_eps=trend[-1] if trend else None
    )


def snapshot_id_for(ticker: str, fetched_at: datetime, sources: tuple[str, ...]) -> str:
    seed = f"{ticker}|{fetched_at.isoformat()}|{','.join(sources)}"
    return hashlib.sha256(seed.encode()).hexdigest()[:16]


Statements = tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]


def _statements(provider: MarketDataProvider, quarterly: bool) -> Statements:
    return (
        provider.statement("income", quarterly),
        provider.statement("balance", quarterly),
        provider.statement("cashflow", quarterly),
    )


def build_snapshot(
    ticker: str,
    provider: MarketDataProvider,
    now: datetime,
    filings: tuple[FilingEvent, ...] = (),
    usd_krw: float | None = None,
    overrides: dict[str, Any] | None = None,
    share_count: ShareCount | None = None,
) -> FinancialSnapshot:
    symbol = ticker.strip().upper()
    annual, annual_gaps = frames_to_periods(*_statements(provider, False), "annual")
    if not annual:
        raise DataUnavailableError(f"{symbol}의 연간 재무제표를 가져오지 못했습니다")
    quarterly, q_gaps = frames_to_periods(*_statements(provider, True), "quarterly")
    info = provider.info()
    estimates = estimates_from(provider.eps_trend(), provider.earnings_history())
    if overrides:
        base = estimates.model_dump() if estimates else {}
        estimates = EstimateSet(**{**base, **overrides})
    sources = ("yfinance", *sorted({f.form.split(":")[0] for f in filings}))
    return FinancialSnapshot(
        snapshot_id=snapshot_id_for(symbol, now, sources),
        ticker=symbol,
        fetched_at=now,
        source=sources,
        currency=str(info.get("financialCurrency") or info.get("currency") or "USD")[:3].upper(),
        sector=info.get("sector"),
        industry=info.get("industry"),
        annual=annual,
        quarterly=quarterly,
        price=history_to_prices(provider.history()),
        estimates=estimates,
        filings=filings,
        usd_krw=usd_krw,
        share_count=share_count,
        data_gaps=annual_gaps + q_gaps,
    )


class YFinanceProvider:
    """실제 yfinance 호출 (테스트에서는 가짜 구현을 주입한다)."""

    def __init__(self, ticker: str) -> None:
        self._ticker = yf.Ticker(ticker)

    def statement(self, kind: StatementKind, quarterly: bool) -> pd.DataFrame:
        names = {"income": "income_stmt", "balance": "balance_sheet", "cashflow": "cashflow"}
        attr = ("quarterly_" if quarterly else "") + names[kind]
        frame = getattr(self._ticker, attr)
        return frame if isinstance(frame, pd.DataFrame) else pd.DataFrame()

    def history(self) -> pd.DataFrame:
        return self._ticker.history(period="5y", interval="1d", auto_adjust=False)

    def info(self) -> dict[str, Any]:
        return dict(self._ticker.info or {})

    def eps_trend(self) -> pd.DataFrame | None:
        return _safe_frame(lambda: self._ticker.eps_trend)

    def earnings_history(self) -> pd.DataFrame | None:
        return _safe_frame(lambda: self._ticker.earnings_history)


def _safe_frame(getter: Any) -> pd.DataFrame | None:
    """추정치는 종목에 따라 없을 수 있으므로 실패를 결측으로 처리한다."""
    try:
        frame = getter()
    except Exception:
        return None
    return frame if isinstance(frame, pd.DataFrame) else None


def fetch_usd_krw() -> float:
    frame = yf.Ticker("KRW=X").history(period="5d")
    if frame.empty:
        raise DataUnavailableError("USD/KRW 환율을 가져오지 못했습니다")
    return float(frame["Close"].dropna().iloc[-1])

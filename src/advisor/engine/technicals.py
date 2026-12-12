"""차트 신호: 탑다운 추세, 지지·저항, 피보나치, 스토캐스틱, 5일 돌파 규칙 (순수 함수)."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import groupby
from statistics import fmean
from typing import Literal

from advisor.config import EngineConfig
from advisor.schemas.common import Trend
from advisor.schemas.market import PriceBar, PriceHistory
from advisor.schemas.metrics import TechnicalSignals

Timeframe = Literal["weekly", "monthly"]
FibZone = Literal["shallow", "ideal", "deep", "broken", "unknown"]
StochState = Literal["overbought", "oversold", "neutral", "unknown"]
Divergence = Literal["bearish", "bullish", "none", "unknown"]
BreakoutStatus = Literal["confirmed", "pending", "failed", "none"]
TREND_WINDOWS = {"monthly": 10, "weekly": 20, "daily": 50}
SLOPE_LOOKBACK = 5
SWING_LOOKBACK = 120
VOLUME_BASE = 20


def sma(values: Sequence[float], window: int) -> tuple[float | None, ...]:
    if window <= 0:
        raise ValueError("window must be positive")
    return tuple(
        fmean(values[i - window + 1 : i + 1]) if i >= window - 1 else None
        for i in range(len(values))
    )


def trend_from_closes(closes: Sequence[float], window: int, tolerance: float = 1e-4) -> Trend:
    """종가가 이평선 위 + 이평선 상승 = up, 반대 = down, 그 외 flat."""
    if len(closes) < window + SLOPE_LOOKBACK:
        return "unknown"
    averages = sma(closes, window)
    now, before = averages[-1], averages[-1 - SLOPE_LOOKBACK]
    if now is None or before is None:
        return "unknown"
    slope = (now - before) / before if before else 0.0
    if closes[-1] > now and slope > tolerance:
        return "up"
    if closes[-1] < now and slope < -tolerance:
        return "down"
    return "flat"


def resample(bars: Sequence[PriceBar], timeframe: Timeframe) -> tuple[PriceBar, ...]:
    def key(bar: PriceBar) -> tuple[int, int]:
        if timeframe == "weekly":
            iso = bar.day.isocalendar()
            return iso.year, iso.week
        return bar.day.year, bar.day.month

    out = []
    for _, group in groupby(bars, key=key):
        chunk = list(group)
        out.append(
            PriceBar(
                day=chunk[-1].day,
                open=chunk[0].open,
                close=chunk[-1].close,
                high=max(b.high for b in chunk),
                low=min(b.low for b in chunk),
                volume=sum(b.volume for b in chunk),
            )
        )
    return tuple(out)


def fibonacci_retracement(
    swing_low: float, swing_high: float, price: float
) -> tuple[float | None, FibZone]:
    """되돌림 비율 = (고점 − 현재가) ÷ (고점 − 저점). 30~50% 이상적, 61.8% 초과는 이탈."""
    if swing_high <= swing_low:
        return None, "unknown"
    if price < swing_low:
        return None, "broken"  # 스윙 저점 아래: 되돌림 비율(>100%)은 의미가 없다
    ratio = (swing_high - price) / (swing_high - swing_low)
    if ratio < 0.30:
        return ratio, "shallow"
    if ratio <= 0.50:
        return ratio, "ideal"
    return ratio, "deep" if ratio <= 0.618 else "broken"


def _swing(bars: Sequence[PriceBar]) -> tuple[float, float]:
    window = bars[-SWING_LOOKBACK:]
    peak = max(range(len(window)), key=lambda i: window[i].high)
    before = window[: peak + 1]
    return min(b.low for b in before), window[peak].high


def ma_support(bars: Sequence[PriceBar], window: int, tolerance: float = 0.02) -> bool | None:
    """최근 저가가 이평선 근처(±2%)까지 내려왔지만 종가는 이평선 위에서 마감."""
    averages = sma([b.close for b in bars], window)
    level = averages[-1] if averages else None
    if level is None:
        return None
    last = bars[-1]
    return last.low <= level * (1 + tolerance) and last.close >= level * (1 - tolerance / 4)


def _pivots(values: Sequence[float], window: int, lows: bool) -> list[float]:
    found = []
    for i in range(window, len(values) - window):
        segment = values[i - window : i + window + 1]
        target = min(segment) if lows else max(segment)
        if values[i] == target:
            found.append(values[i])
    return found


def higher_low(lows: Sequence[float], window: int = 2) -> bool | None:
    pivots = _pivots(lows, window, lows=True)
    return None if len(pivots) < 2 else pivots[-1] > pivots[-2]


def stochastic(
    bars: Sequence[PriceBar], k: int = 14, d: int = 3
) -> tuple[float | None, float | None, StochState]:
    """스토캐스틱 %K·%D와 80/20 과열·침체 상태."""
    if len(bars) < k + d - 1:
        return None, None, "unknown"
    ks = _stochastic_series(bars, k)
    k_last, d_last = ks[-1], fmean(ks[-d:])
    state: StochState = "overbought" if k_last >= 80 else "oversold" if k_last <= 20 else "neutral"
    return k_last, d_last, state


def divergence(
    closes: Sequence[float], oscillator: Sequence[float], lookback: int = 40
) -> Divergence:
    """가격 고점은 높아지는데 지표 고점이 낮아지면 약세 다이버전스 (저점은 반대)."""
    if len(closes) < lookback or len(oscillator) < lookback:
        return "unknown"
    half = lookback // 2
    p1, p2 = closes[-lookback:-half], closes[-half:]
    o1, o2 = oscillator[-lookback:-half], oscillator[-half:]
    if max(p2) > max(p1) and max(o2) < max(o1):
        return "bearish"
    if min(p2) < min(p1) and min(o2) > min(o1):
        return "bullish"
    return "none"


def support_resistance_zones(
    bars: Sequence[PriceBar], window: int = 5, tolerance: float = 0.03
) -> tuple[tuple[float, ...], tuple[float, ...]]:
    levels = sorted(
        _pivots([b.low for b in bars], window, True)
        + _pivots([b.high for b in bars], window, False)
    )
    zones: list[list[float]] = []
    for level in levels:
        if zones and abs(level - fmean(zones[-1])) / fmean(zones[-1]) <= tolerance:
            zones[-1].append(level)
        else:
            zones.append([level])
    centers = [round(fmean(z), 4) for z in zones]
    price = bars[-1].close
    support = tuple(sorted((c for c in centers if c < price), reverse=True)[:3])
    resistance = tuple(sorted(c for c in centers if c > price)[:3])
    return support, resistance


def _breakout_index(bars: Sequence[PriceBar], neckline: float, multiple: float) -> int | None:
    for i in range(1, len(bars)):
        crossed = bars[i].close > neckline >= bars[i - 1].close
        base = [b.volume for b in bars[max(0, i - VOLUME_BASE) : i]]
        if crossed and base and bars[i].volume >= multiple * fmean(base):
            return i
    return None


def breakout_status(
    bars: Sequence[PriceBar], neckline: float, volume_multiple: float, hold_days: int
) -> tuple[BreakoutStatus, int]:
    """정규장 종가 + 거래량 동반 돌파 후 hold_days 이상 유지해야 확정, 그 전에 이탈하면 실패."""
    start = _breakout_index(bars, neckline, volume_multiple)
    if start is None:
        return "none", 0
    held = 0
    for bar in bars[start:]:
        if bar.close < neckline:
            return ("confirmed", held) if held >= hold_days else ("failed", held)
        held += 1
    return ("confirmed", held) if held >= hold_days else ("pending", held)


def _stochastic_series(bars: Sequence[PriceBar], k: int = 14) -> list[float]:
    out = []
    for i in range(k - 1, len(bars)):
        window = bars[i - k + 1 : i + 1]
        low, high = min(b.low for b in window), max(b.high for b in window)
        out.append(50.0 if high == low else (bars[i].close - low) / (high - low) * 100)
    return out


def compute_technicals(
    history: PriceHistory, config: EngineConfig, neckline: float | None = None
) -> TechnicalSignals:
    bars, closes = history.bars, history.closes
    weekly, monthly = resample(bars, "weekly"), resample(bars, "monthly")
    low, high = _swing(bars)
    ratio, zone = fibonacci_retracement(low, high, closes[-1])
    k, d, state = stochastic(bars)
    support, resistance = support_resistance_zones(bars)
    osc = _stochastic_series(bars)
    status, held = (
        breakout_status(bars, neckline, config.breakout_volume_multiple, config.breakout_hold_days)
        if neckline is not None
        else ("none", 0)
    )
    volumes = [b.volume for b in bars]
    return TechnicalSignals(
        monthly_trend=trend_from_closes([b.close for b in monthly], TREND_WINDOWS["monthly"]),
        weekly_trend=trend_from_closes([b.close for b in weekly], TREND_WINDOWS["weekly"]),
        daily_trend=trend_from_closes(closes, TREND_WINDOWS["daily"]),
        last_close=closes[-1],
        sma20=sma(closes, 20)[-1],
        sma50=sma(closes, 50)[-1],
        sma200=sma(closes, 200)[-1],
        support_zones=support,
        resistance_zones=resistance,
        fib_retracement=ratio,
        fib_zone=zone,
        ma_support={f"sma{n}": bool(ma_support(bars, n)) for n in (20, 50) if len(bars) >= n},
        higher_low=higher_low([b.low for b in bars], window=5),
        pullback_volume_declining=(fmean(volumes[-5:]) < fmean(volumes[-20:]))
        if len(volumes) >= 20
        else None,
        stochastic_k=k,
        stochastic_d=d,
        stochastic_state=state,
        divergence=divergence(closes[-len(osc) :], osc) if osc else "unknown",
        breakout_status=status,
        breakout_days_held=held,
    )

"""통화 환산 (계좌는 원화 기준)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from advisor.errors import InvalidInputError

SUPPORTED = frozenset({"KRW", "USD"})


def to_krw(amount: Decimal, currency: str, usd_krw: float | None) -> Decimal:
    """금액을 원화로 환산한다. 환율은 스냅샷 시점 값을 쓴다."""
    code = currency.upper()
    if code not in SUPPORTED:
        raise InvalidInputError(f"지원하지 않는 통화입니다: {code}")
    if code == "KRW":
        return amount
    if usd_krw is None or usd_krw <= 0:
        raise InvalidInputError("USD 환산에는 USD/KRW 환율이 필요합니다")
    return (amount * Decimal(str(usd_krw))).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

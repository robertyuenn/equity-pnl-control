"""One day's P&L for one line of the book, and its explanation. All results are in HKD.

A gain is positive and a loss is negative, everywhere.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from pnl_control.errors import PnlError, require_number
from pnl_control.pricing import greeks, price

OPTION_KINDS = ("CALL", "PUT")
KINDS = ("SHARE", "FUTURE", *OPTION_KINDS)
COMPONENTS = ("delta", "gamma", "vega", "theta", "rho", "new_trades", "dividends", "fees")


@dataclass(frozen=True)
class Mark:
    """What one line needs to be valued at one close.

    spot is the share price (HKD), the futures price or the index level (points).
    The others are for options only: strike, calendar days left, then rate, vol and dividend yield
    as decimals.
    """

    spot: float
    strike: float | None = None
    days: float | None = None
    rate: float | None = None
    vol: float | None = None
    dividend_yield: float = 0.0


@dataclass(frozen=True)
class Trade:
    """One trade done today. Bought is positive, sold is negative."""

    quantity: float  # shares or contracts
    price: float  # per unit, same unit as unit_value
    fee: float = 0.0  # HKD, positive = paid

    def __post_init__(self):
        for name in ("quantity", "price", "fee"):
            require_number(getattr(self, name), f"Trade {name}")


def _option_inputs(mark):
    return mark.spot, mark.strike, mark.days, mark.rate, mark.vol, mark.dividend_yield


def unit_value(kind: str, mark: Mark) -> float:
    """Value of one unit: HKD per share, or index points for a future or an index option."""
    if kind in OPTION_KINDS:
        return price(kind, *_option_inputs(mark))
    if kind not in KINDS:
        raise PnlError(f"Unknown instrument kind {kind!r}.")
    return require_number(mark.spot, "Price", positive=True)


def unit_greeks(kind: str, mark: Mark) -> dict[str, float]:
    """Per-unit Greeks. A share or a future moves one for one with its own price."""
    if kind in OPTION_KINDS:
        return greeks(kind, *_option_inputs(mark))
    return {"delta": 1.0, "gamma": 0.0, "vega": 0.0, "theta": 0.0, "rho": 0.0}


def explain(
    kind: str,
    quantity: float,
    multiplier: float,
    opening: Mark,
    closing: Mark,
    trades: Iterable[Trade] = (),
    dividend_per_share: float = 0.0,
) -> dict[str, float]:
    """Split one day's P&L (HKD) into causes, using the Greeks at the previous close.

    quantity: position held at the previous close (short is negative), in shares or contracts.
    multiplier: shares per option contract, HKD per index point, or 1 for shares.
    Returns the eight COMPONENTS, "unexplained" and "total". Components plus unexplained = total.
    """
    trades = list(trades)
    size = require_number(quantity, "Quantity") * require_number(multiplier, "Multiplier", True)
    open_value, close_value = unit_value(kind, opening), unit_value(kind, closing)
    g = unit_greeks(kind, opening)
    move = closing.spot - opening.spot
    result = {
        "delta": size * g["delta"] * move,
        "gamma": size * g["gamma"] * move**2 / 2,
        "vega": 0.0,
        "theta": 0.0,
        "rho": 0.0,
    }
    if kind in OPTION_KINDS and opening.days > 0:
        # On expiry day there may be no closing vol. Then no P&L is put down to vol.
        expired_without_vol = closing.days <= 0 and closing.vol is None
        vol_move = 0.0 if expired_without_vol else closing.vol - opening.vol
        result["vega"] = size * g["vega"] * vol_move * 100
        result["theta"] = size * g["theta"] * (opening.days - closing.days)
        result["rho"] = size * g["rho"] * (closing.rate - opening.rate) * 10_000

    result["new_trades"] = sum(
        (t.quantity * multiplier * (close_value - t.price) for t in trades), 0.0
    )
    result["dividends"] = size * require_number(dividend_per_share, "Dividend")
    result["fees"] = -sum((t.fee for t in trades), 0.0)

    total = size * (close_value - open_value)
    total += result["new_trades"] + result["dividends"] + result["fees"]
    result["unexplained"] = total - sum(result.values())
    result["total"] = total
    return result

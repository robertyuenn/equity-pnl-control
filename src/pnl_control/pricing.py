"""Black-Scholes price and Greeks for one European option, and the fair value of a future.

Units everywhere: prices in HKD per share or index points, rate, vol and dividend yield as decimals
(0.25 = 25%), time in calendar days (divided by 365 inside). The dividend yield is continuous. It
is zero for a share that pays no dividend.
"""

from math import exp, log, pi, sqrt

from scipy.special import ndtr  # the cumulative normal distribution, N(x)

from pnl_control.errors import PnlError, require_number

DAYS_PER_YEAR = 365


def price(
    kind: str,
    spot: float,
    strike: float,
    days: float,
    rate: float,
    vol: float,
    dividend_yield: float = 0.0,
) -> float:
    """Option value per unit. At or after expiry this is the payoff (intrinsic value)."""
    sign = _sign(kind)
    _check(spot, strike, days)
    if days <= 0:
        return max(sign * (spot - strike), 0.0)
    d1, d2, spot_part, strike_part = _parts(spot, strike, days, rate, vol, dividend_yield)
    return float(sign * (spot_part * ndtr(sign * d1) - strike_part * ndtr(sign * d2)))


def greeks(
    kind: str,
    spot: float,
    strike: float,
    days: float,
    rate: float,
    vol: float,
    dividend_yield: float = 0.0,
) -> dict[str, float]:
    """How much the value of one unit moves when one input moves.

    delta: per 1 (HKD or point) on the spot   gamma: change in delta per 1 on the spot
    vega: per 1 vol point (25% to 26%)        theta: per calendar day that passes
    rho: per 1 basis point (3.50% to 3.51%)
    """
    sign = _sign(kind)
    _check(spot, strike, days)
    if days <= 0:  # only the payoff is left: it moves one for one, or not at all
        delta = float(sign) if sign * (spot - strike) > 0 else 0.0
        return {"delta": delta, "gamma": 0.0, "vega": 0.0, "theta": 0.0, "rho": 0.0}

    d1, d2, spot_part, strike_part = _parts(spot, strike, days, rate, vol, dividend_yield)
    t = days / DAYS_PER_YEAR
    bell = exp(-d1 * d1 / 2) / sqrt(2 * pi)  # normal density at d1
    time_decay = spot_part * bell * vol / (2 * sqrt(t))
    interest = rate * strike_part * ndtr(sign * d2)
    dividends = dividend_yield * spot_part * ndtr(sign * d1)
    return {
        "delta": float(sign * spot_part / spot * ndtr(sign * d1)),
        "gamma": spot_part / spot * bell / (spot * vol * sqrt(t)),
        "vega": spot_part * bell * sqrt(t) / 100,
        "theta": float(-time_decay - sign * interest + sign * dividends) / DAYS_PER_YEAR,
        "rho": float(sign * t * strike_part * ndtr(sign * d2)) / 10_000,
    }


def future_fair_value(spot: float, days: float, rate: float, dividend_yield: float) -> float:
    """Index points. Holding the index costs interest but earns dividends: only the gap counts."""
    require_number(spot, "Index level", positive=True)
    return spot * exp((rate - dividend_yield) * days / DAYS_PER_YEAR)


def _parts(spot, strike, days, rate, vol, dividend_yield):
    rate, vol = require_number(rate, "Rate"), require_number(vol, "Vol", positive=True)
    require_number(dividend_yield, "Dividend yield")
    t = days / DAYS_PER_YEAR
    d1 = (log(spot / strike) + (rate - dividend_yield + vol * vol / 2) * t) / (vol * sqrt(t))
    spot_part, strike_part = spot * exp(-dividend_yield * t), strike * exp(-rate * t)
    return d1, d1 - vol * sqrt(t), spot_part, strike_part


def _sign(kind):
    if kind not in ("CALL", "PUT"):
        raise PnlError(f"Option kind must be CALL or PUT, but it is {kind!r}.")
    return 1 if kind == "CALL" else -1


def _check(spot, strike, days):
    require_number(spot, "Spot", positive=True)
    require_number(strike, "Strike", positive=True)
    require_number(days, "Days to expiry")

"""Black-Scholes price and Greeks for one European option on a share that pays no dividend.

Units everywhere: prices in HKD per share, rate and vol as decimals (0.25 = 25%),
time in calendar days (divided by 365 inside).
"""

from math import exp, log, pi, sqrt

from scipy.special import ndtr  # the cumulative normal distribution, N(x)

from pnl_control.errors import PnlError, require_number

DAYS_PER_YEAR = 365


def price(kind: str, spot: float, strike: float, days: float, rate: float, vol: float) -> float:
    """Option value in HKD per share. At or after expiry this is the payoff (intrinsic value)."""
    _check(kind, spot, strike, days)
    if days <= 0:
        return max(spot - strike, 0.0) if kind == "CALL" else max(strike - spot, 0.0)
    t, d1, d2 = _d1_d2(spot, strike, days, rate, vol)
    strike_today = strike * exp(-rate * t)
    if kind == "CALL":
        return float(spot * ndtr(d1) - strike_today * ndtr(d2))
    return float(strike_today * ndtr(-d2) - spot * ndtr(-d1))


def greeks(
    kind: str, spot: float, strike: float, days: float, rate: float, vol: float
) -> dict[str, float]:
    """How much the option value moves, in HKD per share, when one input moves.

    delta: per HKD 1 on the share        gamma: change in delta per HKD 1 on the share
    vega: per 1 vol point (25% to 26%)   theta: per calendar day that passes
    rho: per 1 basis point (3.50% to 3.51%)
    """
    _check(kind, spot, strike, days)
    call = kind == "CALL"
    if days <= 0:  # only the payoff is left: it moves one for one, or not at all
        in_the_money = spot > strike if call else spot < strike
        delta = (1.0 if call else -1.0) if in_the_money else 0.0
        return {"delta": delta, "gamma": 0.0, "vega": 0.0, "theta": 0.0, "rho": 0.0}

    t, d1, d2 = _d1_d2(spot, strike, days, rate, vol)
    bell = exp(-d1 * d1 / 2) / sqrt(2 * pi)  # normal density at d1
    strike_today = strike * exp(-rate * t)
    exercise = strike_today * (ndtr(d2) if call else -ndtr(-d2))
    return {
        "delta": float(ndtr(d1) if call else ndtr(d1) - 1),
        "gamma": bell / (spot * vol * sqrt(t)),
        "vega": spot * bell * sqrt(t) / 100,
        "theta": float(-spot * bell * vol / (2 * sqrt(t)) - rate * exercise) / DAYS_PER_YEAR,
        "rho": float(t * exercise) / 10_000,
    }


def _d1_d2(spot, strike, days, rate, vol):
    rate, vol = require_number(rate, "Rate"), require_number(vol, "Vol", positive=True)
    t = days / DAYS_PER_YEAR
    d1 = (log(spot / strike) + (rate + vol * vol / 2) * t) / (vol * sqrt(t))
    return t, d1, d1 - vol * sqrt(t)


def _check(kind, spot, strike, days):
    if kind not in ("CALL", "PUT"):
        raise PnlError(f"Option kind must be CALL or PUT, but it is {kind!r}.")
    require_number(spot, "Share price", positive=True)
    require_number(strike, "Strike", positive=True)
    require_number(days, "Days to expiry")

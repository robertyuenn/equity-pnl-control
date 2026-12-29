"""A second calculation of option values, using only the Python standard library.

It must never import from src. It takes a different route: instead of the Black-Scholes formula,
it averages the payoff over many possible share prices at expiry, then discounts to today.
Greeks come from moving one input a little and valuing again.

Run it directly to print the reference option values: python tests/independent_recalc.py
"""

from math import exp, log, pi, sqrt


def value(kind, spot, strike, days, rate, vol, dividend_yield=0.0, steps=4000):
    t = days / 365
    drift, width = (rate - dividend_yield - vol * vol / 2) * t, vol * sqrt(t)
    # start or stop exactly at the strike, so the payoff has no corner inside the range
    corner = (log(strike / spot) - drift) / width
    low, high = (max(corner, -10.0), 10.0) if kind == "CALL" else (-10.0, min(corner, 10.0))
    if low >= high:
        return 0.0
    h, total = (high - low) / steps, 0.0
    for i in range(steps + 1):
        z = low + i * h
        payoff = spot * exp(drift + width * z) - strike
        weight = 1 if i in (0, steps) else 4 if i % 2 else 2  # Simpson's rule
        total += weight * (payoff if kind == "CALL" else -payoff) * exp(-z * z / 2)
    return exp(-rate * t) * total * h / 3 / sqrt(2 * pi)


def bumped_greeks(kind, s, k, d, r, v, q=0.0):
    def slope(up, down, size):
        return (value(kind, *up, q) - value(kind, *down, q)) / size

    h = s * 1e-4
    middle = value(kind, s, k, d, r, v, q)
    up, down = value(kind, s + h, k, d, r, v, q), value(kind, s - h, k, d, r, v, q)
    return {
        "delta": (up - down) / (2 * h),
        "gamma": (up - 2 * middle + down) / h**2,
        "vega": slope((s, k, d, r, v + 1e-4), (s, k, d, r, v - 1e-4), 2e-4) / 100,
        "theta": slope((s, k, d - 0.01, r, v), (s, k, d + 0.01, r, v), 0.02),
        "rho": slope((s, k, d, r + 1e-4, v), (s, k, d, r - 1e-4, v), 2e-4) / 10_000,
    }


if __name__ == "__main__":
    for option in [
        ("CALL", 100, 100, 60, 0.035, 0.25),
        ("PUT", 100, 95, 60, 0.035, 0.28),
        ("CALL", 52.4, 60, 21, 0.04, 0.42),
        ("PUT", 310, 300, 1, 0.035, 0.2),
        ("CALL", 20_000, 20_400, 45, 0.035, 0.22, 0.03),
        ("PUT", 20_000, 19_000, 24, 0.035, 0.26, 0.03),
    ]:
        print(option, round(value(*option), 8), bumped_greeks(*option))

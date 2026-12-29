"""Reference answers fixed before the code was written.

If a test here fails, the code is wrong. Do not change an answer to make it pass.
Rates and vols are decimals (0.25 = 25%). Days are calendar days.
"""

import pytest

from pnl_control.pnl import Mark, Trade, explain
from pnl_control.pricing import greeks, price

# kind, spot, strike, days, rate, vol, then the expected price and Greeks (per share)
OPTIONS = [
    (
        ("CALL", 100, 100, 60, 0.035, 0.25),
        (4.32370931, 0.54278093, 0.03913219, 0.16081722, -0.03829373, 0.00082117),
    ),
    (
        ("PUT", 100, 95, 60, 0.035, 0.28),
        (2.17200515, -0.28798857, 0.03005403, 0.1383309, -0.0293074, -0.00050911),
    ),
    (
        ("CALL", 52.4, 60, 21, 0.04, 0.42),
        (0.24511514, 0.10183179, 0.03368812, 0.02235193, -0.02290983, 0.00002929),
    ),
    (
        ("PUT", 310, 300, 1, 0.035, 0.2),
        (0.00073381, -0.0008258, 0.0008702, 0.00045823, -0.00455764, -0.00000007),
    ),
]
NAMES = ("delta", "gamma", "vega", "theta", "rho")


@pytest.mark.parametrize(("option", "expected"), OPTIONS)
def test_price_and_greeks(option, expected):
    assert price(*option) == pytest.approx(expected[0], abs=6e-9)
    result = greeks(*option)
    for name, value in zip(NAMES, expected[1:], strict=True):
        assert result[name] == pytest.approx(value, abs=6e-9), name


# Friday close to Monday close: 60 days left becomes 57
LONG_CALL = explain(
    "CALL", 10_000, 1, Mark(100, 100, 60, 0.035, 0.25), Mark(103, 100, 57, 0.036, 0.27)
)
SHORT_PUT = explain(
    "PUT", -5_000, 1, Mark(100, 95, 60, 0.035, 0.28), Mark(103, 95, 57, 0.036, 0.30)
)


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (LONG_CALL, dict(delta=16283.4279, gamma=1760.9485, vega=3216.3444, theta=-1148.8120,
                         rho=82.1168, unexplained=-245.6237, total=19948.4018)),
        (SHORT_PUT, dict(delta=4319.8285, gamma=-676.2158, vega=-1383.3090, theta=439.6110,
                         rho=25.4555, unexplained=196.6044, total=2921.9747)),
    ],
)  # fmt: skip
def test_option_explain(result, expected):
    for name, value in expected.items():
        assert result[name] == pytest.approx(value, abs=6e-5), name


def test_linear_book():
    # 20,000 shares from 50.00 to 49.20, 0.50 dividend going ex today
    shares = explain("SHARE", 20_000, 1, Mark(50.0), Mark(49.2), dividend_per_share=0.5)
    # short 4 index futures, HKD 50 a point, 20,000 to 20,150
    futures = explain("FUTURE", -4, 50, Mark(20_000), Mark(20_150))
    # nothing at the open, bought 3,000 shares at 81.10, closed at 81.60, fee 120
    bought = explain("SHARE", 0, 1, Mark(81.0), Mark(81.6), [Trade(3_000, 81.1, 120)])
    lines = [shares, futures, bought]

    assert sum(x["delta"] for x in lines) == pytest.approx(-46_000)
    assert sum(x["dividends"] for x in lines) == pytest.approx(10_000)
    assert sum(x["new_trades"] for x in lines) == pytest.approx(1_500)
    assert sum(x["fees"] for x in lines) == pytest.approx(-120)
    assert sum(x["unexplained"] for x in lines) == pytest.approx(0, abs=1e-9)
    assert sum(x["total"] for x in lines) == pytest.approx(-34_620)

    book = [LONG_CALL, SHORT_PUT, *lines]
    assert sum(x["total"] for x in book) == pytest.approx(-11749.6235, abs=6e-5)

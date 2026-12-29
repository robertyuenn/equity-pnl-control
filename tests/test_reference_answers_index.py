"""Second set of reference answers: index options with a continuous dividend yield.

Fixed before the code was extended. If a test here fails, the code is wrong.
Units are the same as in test_reference_answers.py. Prices are in index points.
"""

import pytest

from pnl_control.pnl import Mark, explain
from pnl_control.pricing import future_fair_value, greeks, price

# kind, index, strike, days, rate, vol, dividend yield
CALL = ("CALL", 20_000, 20_400, 45, 0.035, 0.22, 0.03)
PUT = ("PUT", 20_000, 19_000, 24, 0.035, 0.26, 0.03)


@pytest.mark.parametrize(
    ("option", "value", "expected"),
    [
        (
            CALL,
            445.873823,
            dict(
                delta=0.41539199,
                gamma=0.00025167,
                vega=27.30487184,
                theta=-6.74557523,
                rho=0.09692835,
            ),
        ),
        (
            PUT,
            163.029437,
            dict(
                delta=-0.20924048,
                gamma=0.0002155,
                vega=14.73692846,
                theta=-7.9095438,
                rho=-0.02858853,
            ),
        ),
    ],
)
def test_index_option(option, value, expected):
    assert price(*option) == pytest.approx(value, abs=6e-7)
    result = greeks(*option)
    for name, number in expected.items():
        assert result[name] == pytest.approx(number, abs=6e-9), name


def test_zero_yield_is_the_first_reference_file():
    option = ("CALL", 100, 100, 60, 0.035, 0.25)
    assert price(*option, 0) == price(*option) == pytest.approx(4.32370931, abs=6e-9)
    assert greeks(*option, 0) == greeks(*option)


def test_short_index_puts_over_a_weekend():
    """Short 3 puts, HKD 50 a point, index 20,000 to 19,400."""
    opening = Mark(20_000, 19_000, 24, 0.035, 0.26, 0.03)
    closing = Mark(19_400, 19_000, 21, 0.0345, 0.29, 0.03)
    result = explain("PUT", -3, 50, opening, closing)
    expected = dict(
        delta=-18831.6429,
        gamma=-5818.6070,
        vega=-6631.6178,
        theta=3559.2947,
        rho=-21.4414,
        unexplained=-879.8385,
        total=-28623.8528,
    )
    for name, number in expected.items():
        assert result[name] == pytest.approx(number, abs=6e-5), name


def test_futures_fair_value():
    assert future_fair_value(20_000, 45, 0.035, 0.03) == pytest.approx(20012.332568, abs=6e-7)

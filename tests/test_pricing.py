from math import exp

import pytest
from hypothesis import given
from hypothesis import strategies as st
from independent_recalc import bumped_greeks, value

from pnl_control.errors import PnlError
from pnl_control.pricing import future_fair_value, greeks, price

SPOT, STRIKE = st.floats(20, 400), st.floats(0.7, 1.4)
DAYS, RATE, VOL = st.integers(1, 400), st.floats(0, 0.08), st.floats(0.08, 0.9)


@given(SPOT, STRIKE, DAYS, RATE, VOL, st.floats(0, 0.06))
def test_put_call_parity_and_limits(spot, ratio, days, rate, vol, dividend_yield):
    strike = spot * ratio
    call, put = (price(k, spot, strike, days, rate, vol, dividend_yield) for k in ("CALL", "PUT"))
    strike_today = strike * exp(-rate * days / 365)
    future = future_fair_value(spot, days, rate, dividend_yield)
    spot_today = future * exp(-rate * days / 365)  # today's value of getting the index at expiry
    assert call - put == pytest.approx(spot_today - strike_today, abs=1e-9 * spot)
    assert max(spot_today - strike_today, 0) - 1e-9 <= call <= spot_today
    assert max(strike_today - spot_today, 0) - 1e-9 <= put <= strike_today


@pytest.mark.parametrize("kind", ["CALL", "PUT"])
@pytest.mark.parametrize(
    "inputs",
    [
        (100, 100, 60, 0.035, 0.25),
        (48, 60, 200, 0.01, 0.5),
        (300, 260, 7, 0.05, 0.3),
        (20_000, 20_400, 45, 0.035, 0.22, 0.03),
        (18_700, 20_000, 3, 0.03, 0.35, 0.05),
    ],
)
def test_against_a_second_method(kind, inputs):
    option = (kind, *inputs)
    assert price(*option) == pytest.approx(value(*option), rel=1e-9, abs=1e-8)
    expected = bumped_greeks(*option)
    for name, result in greeks(*option).items():
        assert result == pytest.approx(expected[name], rel=2e-4, abs=1e-7), name


@pytest.mark.parametrize("days", [0, -3])
def test_at_and_after_expiry_only_the_payoff_is_left(days):
    assert price("CALL", 105, 100, days, 0.03, 0.2) == 5
    assert price("CALL", 95, 100, days, 0.03, 0.2) == 0
    assert price("PUT", 95, 100, days, 0.03, 0.2) == 5
    assert greeks("CALL", 105, 100, days, 0.03, 0.2)["delta"] == 1
    assert greeks("PUT", 95, 100, days, 0.03, 0.2)["delta"] == -1
    assert greeks("PUT", 105, 100, days, 0.03, 0.2)["delta"] == 0
    assert greeks("CALL", 105, 100, days, 0.03, 0.2)["theta"] == 0


@pytest.mark.parametrize(
    "bad",
    [
        ("call", 100, 100, 60, 0.03, 0.2),
        ("CALL", 0, 100, 60, 0.03, 0.2),
        ("CALL", 100, -1, 60, 0.03, 0.2),
        ("CALL", 100, 100, 60, 0.03, 0),
        ("CALL", 100, 100, 60, None, 0.2),
        ("CALL", float("nan"), 100, 60, 0.03, 0.2),
        ("CALL", 100, 100, 60, 0.03, "0.2"),
    ],
)
def test_impossible_inputs_stop(bad):
    with pytest.raises(PnlError):
        price(*bad)
    with pytest.raises(PnlError):
        greeks(*bad)

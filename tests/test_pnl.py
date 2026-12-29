import pytest
from hypothesis import given
from hypothesis import strategies as st

from pnl_control.errors import PnlError
from pnl_control.pnl import COMPONENTS, Mark, Trade, explain, unit_value

QUANTITY = st.integers(-50_000, 50_000)
MOVE, VOL = st.floats(0.85, 1.15), st.floats(0.1, 0.8)


@given(st.sampled_from(["CALL", "PUT"]), QUANTITY, QUANTITY, MOVE, VOL, VOL, st.integers(0, 90))
def test_components_plus_unexplained_equal_an_independent_total(
    kind, held, bought, move, v0, v1, d
):
    opening, closing = Mark(100, 104, d + 3, 0.035, v0), Mark(100 * move, 104, d, 0.036, v1)
    day = explain(kind, held, 1, opening, closing, [Trade(bought, 2.5, 80)])
    before, after = unit_value(kind, opening), unit_value(kind, closing)
    cash_in_hand = (held + bought) * after - held * before - bought * 2.5 - 80
    assert day["total"] == pytest.approx(cash_in_hand, abs=1e-6)
    parts = sum(day[name] for name in COMPONENTS)
    assert parts + day["unexplained"] == pytest.approx(day["total"], abs=1e-6)


@given(st.sampled_from(["SHARE", "FUTURE", "CALL", "PUT"]), QUANTITY, MOVE)
def test_short_is_the_mirror_of_long(kind, quantity, move):
    opening, closing = Mark(100, 95, 20, 0.03, 0.3), Mark(100 * move, 95, 19, 0.03, 0.28)
    long, short = (explain(kind, q, 5, opening, closing) for q in (quantity, -quantity))
    for name, value in long.items():
        assert short[name] == pytest.approx(-value, abs=1e-9)


def test_small_moves_are_almost_fully_explained():
    opening, closing = Mark(100, 100, 60, 0.035, 0.25), Mark(100.2, 100, 59, 0.0351, 0.251)
    day = explain("CALL", 10_000, 1, opening, closing)
    assert abs(day["unexplained"]) < 0.01 * abs(day["total"])


def test_theta_covers_the_weekend():
    opening = Mark(100, 100, 60, 0.035, 0.25)
    one = explain("CALL", 1_000, 1, opening, Mark(100, 100, 59, 0.035, 0.25))
    three = explain("CALL", 1_000, 1, opening, Mark(100, 100, 57, 0.035, 0.25))
    assert three["theta"] == pytest.approx(3 * one["theta"])


def test_expiry_day_pays_the_intrinsic_value():
    opening, closing = Mark(100, 98, 1, 0.035, 0.25), Mark(103, 98, 0, 0.035)
    day = explain("CALL", 1_000, 1, opening, closing)
    assert day["total"] == pytest.approx(1_000 * (5 - unit_value("CALL", opening)))
    assert day["vega"] == 0


def test_an_expired_option_only_moves_with_its_payoff():
    day = explain("CALL", 1_000, 1, Mark(100, 98, 0, 0.035), Mark(103, 98, -3, 0.035))
    assert day["delta"] == day["total"] == 3_000
    assert day["theta"] == day["unexplained"] == 0


def test_short_position_pays_the_dividend_and_todays_purchase_does_not_earn_it():
    short = explain("SHARE", -1_000, 1, Mark(50), Mark(49.5), dividend_per_share=0.5)
    assert short["dividends"] == -500
    assert short["total"] == 0
    new = explain("SHARE", 0, 1, Mark(50), Mark(49.5), [Trade(1_000, 49.5)], 0.5)
    assert new["dividends"] == 0


def test_unknown_kind_and_bad_trade_stop():
    with pytest.raises(PnlError):
        explain("BOND", 1, 1, Mark(100), Mark(101))
    with pytest.raises(PnlError):
        Trade(100, float("nan"))

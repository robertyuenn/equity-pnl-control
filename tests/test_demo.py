import numpy as np
import pandas as pd
import pytest

from pnl_control.book import explain_days, roll_forward
from pnl_control.demo import DATES, FUTURE, INDEX, make_control
from pnl_control.plant import make_demo
from pnl_control.pnl import OPTION_KINDS

SEEDS = range(9_000, 9_006)


@pytest.fixture(scope="module", params=SEEDS)
def demo(request):
    return make_demo(request.param)


def test_book_matches_the_scope(demo):
    shared, control, _, _ = demo
    new = control.trades[control.trades["action"] == "NEW"]
    assert len(DATES) == 20
    assert len(shared.instruments) + len(new) == 40
    options = shared.instruments[shared.instruments["kind"].isin(OPTION_KINDS)]
    assert set(options["underlying"]) == {INDEX}
    assert set(options["multiplier"]) == {50}
    assert options["expiry"].between(DATES[1], DATES[-2]).any()


def test_genuine_oddities_are_present(demo):
    _, control, desk, _ = demo
    details = ["trade_date", "instrument_id", "quantity", "price"]
    assert control.trades.duplicated(details).any()  # two genuine identical trades
    ember = control.closes[control.closes["item"] == "EMBER"]["close"]
    assert (ember.diff() == 0).any()  # a genuinely unchanged close
    assert not desk.closes["close"].equals(control.closes["close"])


def test_control_roll_forward_is_zero_every_day(demo):
    shared, control, _, _ = demo
    assert roll_forward(control, shared)["difference"].abs().max() < 1e-6


def test_desk_roll_forward_fails_only_where_an_amount_was_added_by_hand(demo):
    shared, _, desk, key = demo
    table = roll_forward(desk, shared).set_index("date")["difference"].abs()
    added = key.set_index("check").loc[10]
    assert table.pop(added["start"]) == pytest.approx(added["hkd"], abs=0.1)
    assert table.max() < 0.1  # only the desk's rounding to the cent


def test_market_has_the_required_shape():
    """Over many months: jumps, index and vol in opposite directions, skew, wider spreads."""
    moves, vol_moves, fair_gaps = [], [], []
    for seed in range(9_400, 9_460):
        shared, control = make_control(seed)
        closes = control.closes.pivot(index="date", columns="item", values="close")
        vols = control.vols.pivot(index="date", columns="instrument_id", values="vol")
        moves.append(closes[INDEX].pct_change().iloc[1:])
        vol_moves.append(vols[f"{INDEX}-C20000-JAN27"].diff().iloc[1:])
        fair_gaps.append((closes[FUTURE] / closes[INDEX] - 1).abs().max())
        first = control.vols[control.vols["date"] == DATES[0]].set_index("instrument_id")
        assert first.loc[f"{INDEX}-P18400-JAN27", "vol"] > first.loc[f"{INDEX}-P20000-JAN27", "vol"]
        assert (first.loc[f"{INDEX}-P18400-JAN27", "half_spread"]
                > first.loc[f"{INDEX}-P20000-JAN27", "half_spread"])  # fmt: skip
    moves, vol_moves = pd.concat(moves), pd.concat(vol_moves)
    assert 0.02 < (moves.abs() > 0.03).mean() < 0.10
    assert np.corrcoef(moves, vol_moves)[0, 1] < -0.5
    assert max(fair_gaps) < 0.005


def test_each_error_is_planted_once_and_two_start_on_one_day(demo):
    _, _, _, key = demo
    assert sorted(key["check"]) == list(range(1, 11))
    start = key.set_index("check")["start"]
    assert start[3] == start[6]
    later = key["fixed"].dropna()
    assert (later > key.loc[later.index, "start"]).all()


def test_same_seed_same_book_and_errors_leave_the_control_side_alone():
    (_, control, desk, key), (_, _, desk2, key2) = make_demo(5), make_demo(5)
    pd.testing.assert_frame_equal(desk.trades, desk2.trades)
    pd.testing.assert_frame_equal(key, key2)
    again = make_control(5)[1]
    for name in ("trades", "closes", "vols", "positions"):
        pd.testing.assert_frame_equal(getattr(control, name), getattr(again, name))
    assert len(make_demo(5, errors=False)[3]) == 0


def test_a_whole_month_adds_up(demo):
    """Shares and futures: total P&L equals cash and value counted from the raw records."""
    shared, control, _, _ = demo
    days = explain_days(control, shared)
    spot = control.closes.pivot(index="date", columns="item", values="close")
    simple = shared.instruments[~shared.instruments["kind"].isin(OPTION_KINDS)]
    for line in simple.itertuples():
        mine = control.positions[control.positions["instrument_id"] == line.instrument_id]
        held = mine.set_index("date")["quantity"].reindex(DATES, fill_value=0)
        deals = control.trades[control.trades["instrument_id"] == line.instrument_id]
        assert held.iloc[-1] == held.iloc[0] + deals["quantity"].sum()
        first, last = spot[line.underlying].iloc[[0, -1]]
        cost = (deals["quantity"] * deals["price"]).sum()
        expected = line.multiplier * (held.iloc[-1] * last - held.iloc[0] * first - cost)
        expected -= deals["fee"].sum()
        for d in control.dividends[
            control.dividends["instrument_id"] == line.instrument_id
        ].itertuples():
            expected += held.shift()[d.ex_date] * d.per_share
        total = days.loc[days["instrument_id"] == line.instrument_id, "total"].sum()
        assert total == pytest.approx(expected, abs=1e-4)

import pandas as pd
import pytest

from pnl_control.book import explain_days
from pnl_control.demo import DATES, OPTIONS, make_control
from pnl_control.plant import make_demo

SEEDS = range(9_000, 9_006)


@pytest.fixture(scope="module", params=SEEDS)
def demo(request):
    return make_demo(request.param)


def test_book_matches_the_scope(demo):
    shared, control, _, _ = demo
    assert len(DATES) == 20
    assert len(shared.instruments) + len(control.trades) == 40
    assert set(control.dividends["instrument_id"]).isdisjoint(share for share, *_ in OPTIONS)
    assert any(DATES[0] < expiry < DATES[-1] for *_, expiry in OPTIONS)


def test_genuine_oddities_are_present(demo):
    _, control, desk, _ = demo
    details = ["date", "instrument_id", "quantity", "price"]
    assert control.trades.duplicated(details).any()  # two genuine identical trades
    ember = control.closes[control.closes["item"] == "EMBER"]["close"]
    assert (ember.diff() == 0).any()  # a genuinely unchanged close
    assert not desk.closes["close"].equals(control.closes["close"])


def test_control_positions_roll_forward_and_drop_expired_options(demo):
    shared, control, _, _ = demo
    held = control.positions.pivot(index="date", columns="instrument_id", values="quantity")
    held = held.reindex(DATES[1:]).fillna(0)
    for line in shared.instruments.itertuples():
        if line.instrument_id not in held:
            continue
        mine = control.trades[control.trades["instrument_id"] == line.instrument_id]
        traded = mine.groupby("date")["quantity"].sum().reindex(DATES[1:]).fillna(0)
        rolled = (held[line.instrument_id] + traded).shift(1).iloc[1:]
        alive = pd.isna(line.expiry) | (rolled.index <= line.expiry)
        assert (held[line.instrument_id].iloc[1:][alive] == rolled[alive]).all()
        assert (held[line.instrument_id].iloc[1:][~alive] == 0).all()


def test_each_error_is_planted_once_and_only_on_the_desk_side(demo):
    _, control, desk, key = demo
    assert sorted(key["check"]) == list(range(1, 11))
    for name in ("trades", "closes", "vols", "dividends", "positions"):
        assert not getattr(desk, name).equals(getattr(control, name)), name


def test_same_seed_same_book_and_errors_leave_the_control_side_alone():
    (_, control, desk, key), (_, control2, desk2, key2) = make_demo(5), make_demo(5)
    pd.testing.assert_frame_equal(desk.trades, desk2.trades)
    pd.testing.assert_frame_equal(key, key2)
    pd.testing.assert_frame_equal(control.trades, control2.trades)
    pd.testing.assert_frame_equal(control.closes, make_control(5)[1].closes)
    assert len(make_demo(5, errors=False)[3]) == 0


def test_a_whole_month_adds_up(demo):
    """Total P&L from the daily table equals cash and value counted from the raw records."""
    shared, control, _, _ = demo
    days = explain_days(control, control, shared)
    spot = control.closes.pivot(index="date", columns="item", values="close")
    for line in shared.instruments[
        shared.instruments["kind"].isin(["SHARE", "FUTURE"])
    ].itertuples():
        mine = control.positions[control.positions["instrument_id"] == line.instrument_id]
        start = mine.loc[mine["date"] == DATES[1], "quantity"].sum()
        deals = control.trades[control.trades["instrument_id"] == line.instrument_id]
        end = start + deals["quantity"].sum()
        first, last = spot[line.underlying].iloc[[0, -1]]
        cash = line.multiplier * (
            end * last - start * first - (deals["quantity"] * deals["price"]).sum()
        )
        cash -= deals["fee"].sum()
        paid = control.dividends.merge(mine, on=["date", "instrument_id"])
        cash += (paid["quantity"] * paid["per_share"]).sum()
        total = days.loc[days["instrument_id"] == line.instrument_id, "total"].sum()
        assert total == pytest.approx(cash, abs=1e-4)

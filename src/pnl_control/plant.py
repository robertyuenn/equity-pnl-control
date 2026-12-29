"""Plants one error of each of the ten types in the desk's records, and writes the answer key.

Only the measurement and the tests may read the answer key. checks.py must never import this.
Error sizes are drawn at random and some are deliberately too small to be found.
"""

from dataclasses import replace

import numpy as np
import pandas as pd

from pnl_control.demo import make_control, make_front_office, report_pnl, tick_size, to_tick
from pnl_control.pnl import OPTION_KINDS

KEY_COLUMNS = ["check", "date", "item", "underlying", "detail"]


def make_demo(seed: int, errors: bool = True):
    """Return shared facts, control records, front-office records and the answer key."""
    shared, control = make_control(seed)
    desk, key = make_front_office(seed, control), pd.DataFrame(columns=KEY_COLUMNS)
    if errors:
        desk, key = _plant(np.random.default_rng([seed, 3]), desk, control, shared)
    else:
        desk = report_pnl(desk, control, shared)
    return shared, control, desk, key


def _size(rng, low, high):
    """A random size between low and high, small ones more often, with a random sign."""
    return float(np.exp(rng.uniform(np.log(low), np.log(high))) * rng.choice([-1, 1]))


def _plant(rng, desk, control, shared):
    key = []
    underlying = shared.instruments.set_index("instrument_id")["underlying"]

    def note(check, date, item, instrument, detail):
        key.append((check, date, item, underlying[instrument], detail))

    trades = _plant_trade_errors(rng, desk.trades, note)
    closes = _plant_close_errors(rng, desk.closes, note)

    # 7. vol typed wrongly for one option
    vols = desk.vols.copy()
    row = rng.choice(vols.index[vols["date"] > vols["date"].min()])
    points, old = _size(rng, 0.5, 15), vols.at[row, "vol"]
    vols.at[row, "vol"] = round(max(old + points / 100, 0.02), 4)
    note(7, vols.at[row, "date"], vols.at[row, "instrument_id"], vols.at[row, "instrument_id"],
         f"vol {old:.4f} entered as {vols.at[row, 'vol']:.4f}")  # fmt: skip

    # 8. the desk forgets the dividend
    for d in desk.dividends.itertuples():
        note(8, d.date, d.instrument_id, d.instrument_id, "dividend left out")

    # 9. an option that expired at the previous close is still in the opening position
    expired = _expired_positions(control, shared)
    pick = expired.iloc[rng.integers(len(expired))]
    positions = pd.concat([desk.positions, pick.to_frame().T.astype(desk.positions.dtypes)])
    note(9, pick["date"], pick["instrument_id"], pick["instrument_id"], "still in the book")

    desk = replace(
        desk, trades=trades, closes=closes, vols=vols, positions=positions.reset_index(drop=True),
        dividends=desk.dividends.iloc[:0],
    )  # fmt: skip
    desk = report_pnl(desk, control, shared)

    # 10. a manual amount added to the reported P&L, which the desk's own data do not support
    reported = desk.reported.copy()
    row, amount = rng.choice(reported.index), round(_size(rng, 2_000, 200_000), 2)
    reported.at[row, "pnl"] = round(reported.at[row, "pnl"] + amount, 2)
    name = reported.at[row, "instrument_id"]
    note(10, reported.at[row, "date"], name, name, f"HKD {amount:,.2f} added by hand")
    return replace(desk, reported=reported), pd.DataFrame(key, columns=KEY_COLUMNS)


def _plant_trade_errors(rng, trades, note):
    trades = trades.copy()
    missing, doubled, quantity, price = rng.choice(trades.index, 4, replace=False)

    def note_trade(check, row, detail, trade_id=None):
        t = trades.loc[row]
        note(check, t["date"], trade_id or t["trade_id"], t["instrument_id"], detail)

    # 3. wrong quantity: sign flipped, an extra zero, or one lot too many
    old = int(trades.at[quantity, "quantity"])
    lot = 1_000 if abs(old) >= 1_000 else 1
    new = int(rng.choice([-old, old * 10, old + lot]))
    trades.at[quantity, "quantity"] = new
    note_trade(3, quantity, f"quantity {old} booked as {new}")

    # 4. wrong price
    old = float(trades.at[price, "price"])
    new = max(round(old * (1 + _size(rng, 0.001, 0.10)), 2), 0.01)
    if new == old:  # the change was lost in rounding, so make it one cent
        new = round(old + 0.01, 2)
    trades.at[price, "price"] = new
    note_trade(4, price, f"price {old} booked as {new}")

    # 2. the same trade booked twice, under a new number or under the same number
    copy = trades.loc[[doubled]].copy()
    if rng.random() < 0.5:
        copy["trade_id"] = "T901"
    note_trade(2, doubled, "booked twice", copy["trade_id"].item())

    # 1. a trade on one side only: dropped by the desk, or booked by the desk without a control
    if rng.random() < 0.5:
        note_trade(1, missing, "left out by the desk")
        trades = trades.drop(index=missing)
    else:
        extra = trades.loc[[missing]].assign(trade_id="T902")
        extra["quantity"] = -extra["quantity"]
        note_trade(1, missing, "booked by the desk only", "T902")
        copy = pd.concat([copy, extra])
    return pd.concat([trades, copy]).sort_values(["date", "trade_id"], ignore_index=True)


def _plant_close_errors(rng, closes, note):
    wide = closes.pivot(index="date", columns="item", values="close")
    stale_item, wrong_item = rng.choice(wide.columns, 2, replace=False)

    # 5. yesterday's close used again on a day the price moved
    moved = [i for i in range(1, len(wide)) if wide[stale_item].iloc[i - 1 : i + 1].nunique() == 2]
    day = int(rng.choice(moved))
    old, stale = wide[stale_item].iloc[day], wide[stale_item].iloc[day - 1]
    wide.loc[wide.index[day], stale_item] = stale
    note(5, wide.index[day], stale_item, stale_item, f"close {old} left at {stale}")

    # 6. wrong close
    day = int(rng.integers(1, len(wide)))
    old = wide[wrong_item].iloc[day]
    new = to_tick(old * (1 + _size(rng, 0.002, 0.10)))
    if new == old:  # the change was lost in rounding, so make it one tick
        new = round(old + tick_size(old), 2)
    wide.loc[wide.index[day], wrong_item] = new
    note(6, wide.index[day], wrong_item, wrong_item, f"close {old} entered as {new}")
    return wide.stack().rename("close").reset_index()


def _expired_positions(control, shared):
    """Positions as they stood at the expiry close, dated the next business day."""
    options = shared.instruments[shared.instruments["kind"].isin(OPTION_KINDS)]
    dates, rows = list(shared.rates["date"]), []
    for line in options[options["expiry"] < dates[-1]].itertuples():
        mine = control.positions[control.positions["instrument_id"] == line.instrument_id]
        last = mine[mine["date"] == line.expiry]
        if len(last):
            next_day = dates[dates.index(line.expiry) + 1]
            rows.append((next_day, line.instrument_id, int(last["quantity"].iloc[0])))
    return pd.DataFrame(rows, columns=["date", "instrument_id", "quantity"])

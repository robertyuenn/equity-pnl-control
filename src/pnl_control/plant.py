"""Plants one error of each of the ten types in the desk's records, and writes the answer key.

Only the measurement and the tests may read the answer key. checks.py must never import this.
Most errors stay for several days: they run until the desk corrects them, or to the end of the
month. Error sizes are drawn at random and some are deliberately too small to be found.
"""

import numpy as np
import pandas as pd

from pnl_control.book import Records, accounts
from pnl_control.demo import (
    DATES,
    make_control,
    make_front_office,
    report_pnl,
    settle_and_count,
    tick_size,
    to_tick,
)
from pnl_control.pnl import OPTION_KINDS

KEY_COLUMNS = ["check", "item", "instrument_id", "start", "fixed", "detail", "hkd"]


def make_demo(seed: int, errors: bool = True):
    """Return shared facts, control records, front-office records and the answer key.

    In the key, "fixed" is the day of the correction (empty if never) and "hkd" is the largest
    amount by which the error moved the desk's total value or, for check 10, its reported P&L.
    """
    shared, control = make_control(seed)
    desk = make_front_office(seed, control)
    if not errors:
        return shared, control, report_pnl(desk, shared), pd.DataFrame(columns=KEY_COLUMNS)

    planter = _Planter(np.random.default_rng([seed, 3]), shared, control, desk)
    for step in (planter.trades, planter.stale_close, planter.wrong_close, planter.wrong_vol,
                 planter.missed_dividend, planter.expired_option):  # fmt: skip
        step()
    desk = report_pnl(planter.records(), shared)
    planter.unsupported_pnl(desk)
    return shared, control, desk, pd.DataFrame(planter.key, columns=KEY_COLUMNS)


class _Planter:
    def __init__(self, rng, shared, control, desk):
        self.rng, self.shared, self.control = rng, shared, control
        new = desk.trades["action"] == "NEW"
        self.ledger = desk.trades[new].reset_index(drop=True)
        self.closes, self.vols, self.dividends = (
            desk.closes.copy(),
            desk.vols.copy(),
            desk.dividends,
        )
        self.empty_report, self.settle_from, self.key = desk.reported, {}, []
        first = control.positions[control.positions["date"] == DATES[0]]
        self.start = dict(zip(first["instrument_id"], first["quantity"], strict=True))
        self.total = self._total()

    def records(self) -> Records:
        trades, positions = settle_and_count(
            self.start, self.ledger, self.shared, self.control.closes, self.settle_from
        )
        return Records(positions, trades, self.closes, self.vols, self.dividends, self.empty_report)

    def _total(self):
        table = accounts(self.records(), self.shared)
        return table["value"] + table["cash"]

    def note(self, check, item, instrument, start, fixed, detail):
        """Write the answer key. The HKD size is measured by comparing with the book before."""
        before, self.total = self.total, self._total()
        hkd = (self.total - before).abs().max()
        self.key.append((check, item, instrument, start, fixed, detail, hkd))

    def size(self, low, high):
        """A random size between low and high, small ones more often, with a random sign."""
        size = np.exp(self.rng.uniform(np.log(low), np.log(high)))
        return float(size * self.rng.choice([-1, 1]))

    def fix_after(self, start, days=(1, 2, 3, 5, 99)):
        """The business day on which the desk corrects the error, or None if it never does."""
        day = DATES.get_loc(start) + int(self.rng.choice(days))
        return DATES[day] if day < len(DATES) else None

    def book(self, trade, **changes):
        """Append one booking to the desk's ledger."""
        self.ledger = pd.concat([self.ledger, pd.DataFrame([trade | changes])], ignore_index=True)

    def cancel(self, trade, day):
        self.book(trade, booked=day, action="CANCEL", quantity=-trade["quantity"],
                  fee=-trade["fee"])  # fmt: skip

    def trades(self):
        """Checks 1 to 4, on four different trades."""
        rows = self.rng.choice(len(self.ledger), 4, replace=False)
        one_sided, doubled, quantity, price = (self.ledger.loc[i].to_dict() for i in rows)

        # 1. on one side only: left out by the desk, or booked by the desk alone
        t, day = one_sided, one_sided["trade_date"]
        fixed = self.fix_after(day)
        if self.rng.random() < 0.5:
            self.ledger = self.ledger[self.ledger["trade_id"] != t["trade_id"]]
            if fixed is not None:
                self.book(t, booked=fixed)
            self.note(1, t["trade_id"], t["instrument_id"], day, fixed, "left out by the desk")
        else:
            extra = t | {"trade_id": "T902", "quantity": -t["quantity"]}
            self.book(extra)
            if fixed is not None:
                self.cancel(extra, fixed)
            self.note(1, "T902", t["instrument_id"], day, fixed, "booked by the desk only")

        # 2. booked twice, under a new number or under the same number
        t, day = doubled, doubled["trade_date"]
        fixed = self.fix_after(day)
        copy = t | {"trade_id": "T901" if self.rng.random() < 0.5 else t["trade_id"]}
        self.book(copy)
        if fixed is not None:
            self.cancel(copy, fixed)
        self.note(2, copy["trade_id"], t["instrument_id"], day, fixed, "booked twice")

        # 3. wrong quantity: sign flipped, an extra zero, or one lot too many
        old = quantity["quantity"]
        lot = 1_000 if abs(old) >= 1_000 else 1
        new = int(self.rng.choice([-old, old * 10, old + lot]))
        self._amend(3, quantity, {"quantity": new}, f"quantity {old} booked as {new}")
        self.double_day = quantity["trade_date"]  # a second error starts on this day too

        # 4. wrong price
        old = price["price"]
        new = max(round(old * (1 + self.size(0.001, 0.10)), 2), 0.01)
        new = round(old + 0.01, 2) if new == old else new
        self._amend(4, price, {"price": new}, f"price {old} booked as {new}")

    def _amend(self, check, trade, change, detail):
        """Book the trade wrongly, and later cancel it and book it again correctly."""
        wrong, fixed = trade | change, self.fix_after(trade["trade_date"])
        self.ledger = self.ledger[self.ledger["trade_id"] != trade["trade_id"]]
        self.book(wrong)
        if fixed is not None:
            self.cancel(wrong, fixed)
            self.book(trade, booked=fixed)
        self.note(
            check, trade["trade_id"], trade["instrument_id"], trade["trade_date"], fixed, detail
        )

    def stale_close(self):
        """5. The price stops updating for 1 to 3 days."""
        items = sorted(self.closes["item"].unique())
        self.stale_item, self.wrong_item = self.rng.choice(items, 2, replace=False)
        mine = self.closes[self.closes["item"] == self.stale_item]["close"]
        moved = [i for i in range(1, len(DATES)) if mine.iloc[i] != mine.iloc[i - 1]]
        day = int(self.rng.choice(moved))
        fixed = self.fix_after(DATES[day], (1, 2, 3))
        stay = mine.index[day : len(DATES) if fixed is None else DATES.get_loc(fixed)]
        old, stale = mine.iloc[day], mine.iloc[day - 1]
        self.closes.loc[stay, "close"] = stale
        self.note(5, self.stale_item, self.stale_item, DATES[day], fixed,
                  f"close {old} left at {stale}")  # fmt: skip

    def wrong_close(self):
        """6. A wrong price source for 1 to 3 days, starting on the day of the wrong quantity."""
        mine = self.closes[self.closes["item"] == self.wrong_item]["close"]
        day, change = DATES.get_loc(self.double_day), 1 + self.size(0.002, 0.10)
        fixed = self.fix_after(DATES[day], (1, 2, 3))
        old = mine.iloc[day]
        for row in mine.index[day : len(DATES) if fixed is None else DATES.get_loc(fixed)]:
            right = self.closes.at[row, "close"]
            wrong = to_tick(right * change)
            if wrong == right:  # the change was lost in rounding, so make it one tick
                wrong = round(right + tick_size(right), 2)
            self.closes.at[row, "close"] = wrong
        self.note(6, self.wrong_item, self.wrong_item, DATES[day], fixed,
                  f"close {old} entered as {self.closes.at[mine.index[day], 'close']}")  # fmt: skip

    def wrong_vol(self):
        """7. One option's vol is wrong by the same number of points until corrected."""
        row = self.rng.choice(self.vols.index[self.vols["date"] > DATES[0]])
        start, name = self.vols.loc[row, ["date", "instrument_id"]]
        points, fixed = self.size(0.3, 10), self.fix_after(start)
        wrong = (self.vols["instrument_id"] == name) & (self.vols["date"] >= start)
        if fixed is not None:
            wrong &= self.vols["date"] < fixed
        old = self.vols.at[row, "vol"]
        self.vols.loc[wrong, "vol"] = (self.vols["vol"] + points / 100).clip(lower=0.02).round(4)
        self.note(
            7, name, name, start, fixed, f"vol {old:.4f} entered as {self.vols.at[row, 'vol']:.4f}"
        )

    def missed_dividend(self):
        """8. The desk forgets one dividend, and may book it later."""
        row = self.rng.choice(self.dividends.index)
        missed = self.dividends.loc[row]
        fixed = self.fix_after(missed["ex_date"])
        self.dividends = self.dividends.drop(index=row)
        if fixed is not None:
            late = missed.to_frame().T.assign(booked=fixed)
            self.dividends = pd.concat([self.dividends, late]).astype({"per_share": float})
        name = missed["instrument_id"]
        self.note(8, name, name, missed["ex_date"], fixed, "dividend left out")

    def expired_option(self):
        """9. The desk does not settle an option on its expiry date."""
        lines = self.shared.instruments
        lines = lines[lines["kind"].isin(OPTION_KINDS) & (lines["expiry"] < DATES[-1])]
        held = self.start | {}
        for t in self.ledger.itertuples():
            if t.booked <= lines["expiry"].min():
                held[t.instrument_id] = held.get(t.instrument_id, 0) + t.quantity
        name = self.rng.choice([n for n in lines["instrument_id"] if held.get(n)])
        start = lines.set_index("instrument_id")["expiry"][name]
        fixed = self.fix_after(start)
        self.settle_from = {name: fixed or DATES[-1] + pd.Timedelta(days=1)}
        self.note(9, name, name, start, fixed, "still in the book")

    def unsupported_pnl(self, desk):
        """10. An amount typed into the reported P&L, which the desk's own data do not support."""
        row, amount = self.rng.choice(desk.reported.index), round(self.size(3_000, 300_000), 2)
        name, day = desk.reported.at[row, "instrument_id"], desk.reported.at[row, "date"]
        desk.reported.at[row, "pnl"] = round(desk.reported.at[row, "pnl"] + amount, 2)
        self.key.append(
            (10, name, name, day, None, f"HKD {amount:,.2f} added by hand", abs(amount))
        )

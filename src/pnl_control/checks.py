"""Ten checks that compare the desk's records with the control records, day by day.

The checks see only the two sides' records. They never see which errors were planted.

A difference that stays for several days is one break that gets older, not a new break each day.
HKD effect of checks 1 to 9 = how far the break moves the desk's total value (positions plus cash)
from the truth at that close. Positive: the desk shows too much. Negative: too little.
HKD effect of check 10 = the unexplained part of that one day's reported P&L.
"""

from collections import defaultdict
from dataclasses import dataclass, replace

import pandas as pd

from pnl_control.book import Marks, Records, Shared, explain_days, lookup
from pnl_control.pnl import COMPONENTS, OPTION_KINDS, unit_greeks, unit_value
from pnl_control.settings import thresholds

# number: (name, unit of the two values, suggested next step)
CHECKS = {
    1: ("Trade on one side only", "quantity",
        "Ask the desk and trade support for the trade ticket, then book or cancel it."),
    2: ("Duplicate trade", "times booked",
        "Confirm with the desk that there was one trade, then cancel the extra booking."),
    3: ("Wrong quantity or sign", "quantity",
        "Compare with the trade confirmation and have the booking amended."),
    4: ("Wrong trade price", "price",
        "Compare with the trade confirmation and have the price amended."),
    5: ("Stale close", "price",
        "Ask why the price feed did not update, then reload today's close."),
    6: ("Close away from independent price", "price",
        "Check both sources and the time each price was taken, then correct the mark."),
    7: ("Vol away from independent vol", "vol",
        "Ask the desk for the quotes behind its vol, then agree or correct the mark."),
    8: ("Dividend missed or wrong", "HKD per share",
        "Check the ex-date and amount against the dividend notice, then book the cash."),
    9: ("Expired option still in the book", "quantity",
        "Confirm the settlement and remove the position."),
    10: ("Unexplained P&L above threshold", "HKD P&L",
         "Ask the desk what supports the reported figure, and test for large market moves."),
}  # fmt: skip
WRONG_POSITION = (1, 2, 3, 9)  # the effect changes with the market every day until corrected
SEVERITY_ORDER = {"High": 0, "Medium": 1, "Low": 2}
REGISTER_COLUMNS = [
    "break_id", "check", "check_name", "item", "instrument_id", "first_seen", "last_seen",
    "status", "age", "front_office", "control", "unit", "pnl_effect", "largest_effect",
    "severity", "next_step",
]  # fmt: skip
HISTORY_COLUMNS = [
    "date", "break_id", "check", "age", "front_office", "control", "pnl_effect", "change",
    "severity", "status",
]  # fmt: skip


@dataclass
class Finding:
    """One difference seen at one close."""

    check: int
    date: pd.Timestamp
    item: str
    instrument: str
    front: float
    back: float
    effect: float


def run_checks(
    desk: Records, control: Records, shared: Shared, limits: dict[str, float] | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return the break register (one row per break) and its history (one row per break and day).

    Age is in business days since first seen: 0 on the first day.
    """
    limits = limits or thresholds()
    days = explain_days(desk, shared)  # first, because it stops on unknown instruments and dates
    truth = _Truth(control, shared)
    findings = [
        *_check_trades(desk, control, truth, limits),
        *_check_closes(desk, control, truth, limits),
        *_check_vols(desk, control, truth, limits),
        *_check_dividends(desk, control, truth),
        *_check_expired(desk, truth),
        *_check_unexplained(days, limits),
    ]
    return _age(findings, truth.dates, limits)


def _age(findings, dates, limits):
    """Join findings on consecutive days into breaks."""
    number = {date: i for i, date in enumerate(dates)}
    by_key = defaultdict(list)
    for f in findings:
        # P&L of one day can only be explained by a person, so each day of check 10 stands alone
        by_key[(f.check, f.item, f.date if f.check == 10 else None)].append(f)
    breaks = []
    for same in by_key.values():
        same.sort(key=lambda f: f.date)
        previous = None
        for f in same:
            if previous is not None and number[f.date] == previous + 1:
                breaks[-1].append(f)
            else:
                breaks.append([f])
            previous = number[f.date]
    breaks.sort(key=lambda b: (b[0].date, b[0].check, b[0].item))

    register, history = [], []
    for count, seen in enumerate(breaks, 1):
        first, last, break_id = seen[0], seen[-1], f"B{count:03d}"
        name, unit, step = CHECKS[first.check]
        start, end = number[first.date], number[last.date]
        effects = [f.effect for f in seen]
        if first.check == 10:  # stays open until a person signs it off
            effects += [first.effect] * (len(dates) - 1 - end)
            end = len(dates) - 1
        is_open = end == len(dates) - 1
        largest = max(effects, key=abs)
        register.append(
            (break_id, first.check, name, first.item, first.instrument, first.date, dates[end],
             "Open" if is_open else "Closed", end - start, last.front, last.back, unit,
             last.effect + 0.0, largest + 0.0, _severity(first.check, largest, limits), step)
        )  # fmt: skip
        before = 0.0
        for age, effect in enumerate(effects if is_open else [*effects, 0.0]):
            closed = age == len(effects)  # the correction day: the effect goes back to zero
            day = None if closed else seen[min(age, len(seen) - 1)]
            history.append(
                (dates[start + age], break_id, first.check, age, day and day.front,
                 day and day.back, effect + 0.0, effect - before,
                 "" if closed else _severity(first.check, effect, limits),
                 "Closed" if closed else "Open")
            )  # fmt: skip
            before = effect
    return (
        pd.DataFrame(register, columns=REGISTER_COLUMNS),
        pd.DataFrame(history, columns=HISTORY_COLUMNS).sort_values(
            ["date", "break_id"], ignore_index=True
        ),
    )


def _severity(check, effect, limits):
    if abs(effect) >= limits["severity_high_hkd"]:
        return "High"
    if abs(effect) >= limits["severity_medium_hkd"] or check in WRONG_POSITION:
        return "Medium"
    return "Low"


class _Truth:
    """Control positions and values, used to turn a wrong input into an HKD effect."""

    def __init__(self, control, shared):
        self.marks = Marks(control, shared)
        self.lines = {x.instrument_id: x for x in shared.instruments.itertuples(index=False)}
        self.dates = sorted(shared.rates["date"])
        self.later = self.dates[1:]  # the first close only gives opening positions and marks
        self.held = lookup(control.positions, ["date", "instrument_id"], "quantity")

    def value(self, name, date, **wrong):
        """Control value of one contract or share in HKD, or its value with a wrong spot or vol.

        After expiry it stays at the settlement amount.
        """
        line = self.lines[name]
        if line.kind in OPTION_KINDS:
            date = min(date, line.expiry)
        mark = replace(self.marks.get(line, date), **wrong)
        return line.multiplier * unit_value(line.kind, mark)

    def trade_value(self, t, date, quantity=None):
        """What a booking adds to total value by this close, after its fee (HKD)."""
        quantity = t["quantity"] if quantity is None else quantity
        cost = self.lines[t["instrument_id"]].multiplier * t["price"]
        return quantity * (self.value(t["instrument_id"], date) - cost) - t["fee"]

    def effect_of_mark(self, name, date, **wrong):
        held = self.held.get((date, name), 0)
        return held * (self.value(name, date, **wrong) - self.value(name, date)) if held else 0.0


def _live(trades, date):
    """Bookings still standing at this close: new ones, less those cancelled so far."""
    live = []
    for t in trades:
        if t["booked"] > date:
            continue
        if t["action"] == "NEW":
            live.append(t)
        elif t["action"] == "CANCEL":
            same = [
                i for i, x in enumerate(live)
                if x["trade_id"] == t["trade_id"] and x["quantity"] == -t["quantity"]
                and x["price"] == t["price"]
            ]  # fmt: skip
            if same:
                live.pop(same[-1])
            else:
                live.append(t)  # a cancellation of nothing is itself a wrong booking
    return live


def _key(t):
    return t["trade_id"], t["trade_date"], t["instrument_id"]


def _details(t):
    return t["trade_date"], t["instrument_id"], t["quantity"], t["price"]


def _check_trades(desk, control, truth, limits):
    """Checks 1 to 4. Trades are matched by trade number, trade date and instrument."""
    order = ["booked", "trade_id"]
    desk_trades = desk.trades.sort_values(order, kind="stable").to_dict("records")
    control_trades = control.trades.sort_values(order, kind="stable").to_dict("records")
    price_limits = {
        _key(t): _price_limit(t, control, truth, limits)
        for t in control_trades if t["action"] == "NEW"
    }  # fmt: skip
    for date in truth.later:
        back = {_key(t): t for t in _live(control_trades, date)}
        front = defaultdict(list)
        for t in _live(desk_trades, date):
            front[_key(t)].append(t)

        def found(check, t, desk_value, control_value, effect, date=date):
            return Finding(check, date, t["trade_id"], t["instrument_id"], desk_value,
                           control_value, effect)  # fmt: skip

        for key, t in back.items():
            if key not in front:
                yield found(1, t, 0, t["quantity"], -truth.trade_value(t, date))

        # Two identical trades can be genuine. An extra one is a duplicate only if the desk already
        # has at least as many of them as the control side does.
        desk_has = [_details(rows[0]) for key, rows in front.items() if key in back]
        control_has = [_details(t) for t in back.values()]
        for key, rows in front.items():
            t, extra = rows[0], rows[1:]
            if extra:
                effect = sum(truth.trade_value(x, date) for x in extra)
                yield found(2, t, len(rows), 1, effect)
            if key not in back:
                already = desk_has.count(_details(t))
                if already and already >= control_has.count(_details(t)):
                    yield found(2, t, already + 1, already, truth.trade_value(t, date))
                else:
                    yield found(1, t, t["quantity"], 0, truth.trade_value(t, date))
                desk_has.append(_details(t))
                continue
            true = back[key]
            if t["quantity"] != true["quantity"]:
                effect = truth.trade_value(true, date, t["quantity"]) - truth.trade_value(
                    true, date
                )
                yield found(3, t, t["quantity"], true["quantity"], effect)
            if _exceeds(abs(t["price"] - true["price"]), price_limits[key]):
                multiplier = truth.lines[t["instrument_id"]].multiplier
                effect = t["quantity"] * multiplier * (true["price"] - t["price"])
                yield found(4, t, t["price"], true["price"], effect)


def _price_limit(t, control, truth, limits):
    """For an option the limit is a part of its own bid/offer half-spread, in index points."""
    line, date = truth.lines[t["instrument_id"]], t["trade_date"]
    share = limits["trade_price_share"] * t["price"]
    if line.kind in OPTION_KINDS:
        spreads = lookup(control.vols, ["date", "instrument_id"], "half_spread")
        vega = unit_greeks(line.kind, truth.marks.get(line, date))["vega"]
        share = limits["option_price_spreads"] * spreads[date, line.instrument_id] * vega
    return max(limits["trade_price_floor"], share)


def _check_closes(desk, control, truth, limits):
    """Checks 5 and 6. One wrong close is one break: stale (5) or simply away (6).

    Stale means the desk's close did not change although the control close did. A break that lasts
    keeps its first label.
    """
    front, back = (lookup(side.closes, ["date", "item"], "close") for side in (desk, control))
    for item in sorted({name for _, name in back}):
        label = None  # the check that was open at the previous close
        for before, date in zip(truth.dates, truth.later, strict=False):
            close, right = front.get((date, item)), back[date, item]
            if close is None:
                label = None
                continue  # explain_days has already stopped if this close was needed
            stale = close == front.get((before, item)) and right != back[before, item]
            check = label or (5 if stale else 6)
            limit = limits["stale_close_share" if check == 5 else "close_share"]
            if not _exceeds(abs(close - right) / right, limit):
                label = None
                continue
            label = check
            lines = [n for n, x in truth.lines.items() if x.underlying == item]
            effect = sum(truth.effect_of_mark(n, date, spot=close) for n in lines)
            yield Finding(check, date, item, item, close, right, effect)


def _check_vols(desk, control, truth, limits):
    both = desk.vols[["date", "instrument_id", "vol"]].merge(
        control.vols, on=["date", "instrument_id"], suffixes=("", "_control")
    )
    for v in both[both["date"].isin(truth.later)].itertuples():
        limit = limits["vol_spreads"] * v.half_spread
        if _exceeds(abs(v.vol - v.vol_control) * 100, limit):
            effect = truth.effect_of_mark(v.instrument_id, v.date, vol=v.vol)
            yield Finding(7, v.date, v.instrument_id, v.instrument_id, v.vol, v.vol_control, effect)


def _check_dividends(desk, control, truth):
    """Only shares held at the close before the ex-date earn (or, if short, pay) the dividend."""
    for date in truth.later:
        front, back = (
            {(d.ex_date, d.instrument_id): d.per_share
             for d in side.dividends.itertuples() if d.booked <= date}
            for side in (desk, control)
        )  # fmt: skip
        for ex_date, name in sorted(front | back):
            before = truth.dates[truth.dates.index(ex_date) - 1]
            held = truth.held.get((before, name), 0)
            paid, due = (side.get((ex_date, name), 0.0) for side in (front, back))
            if held and _exceeds(abs(paid - due), 0):
                yield Finding(8, date, name, name, paid, due, held * (paid - due))


def _check_expired(desk, truth):
    """On the expiry close the option is settled, so it must be gone from the closing position."""
    for p in desk.positions.itertuples():
        line = truth.lines[p.instrument_id]
        if line.kind in OPTION_KINDS and p.quantity and line.expiry <= p.date:
            payoff_now = line.multiplier * unit_value(line.kind, truth.marks.get(line, p.date))
            effect = p.quantity * (payoff_now - truth.value(p.instrument_id, p.date))
            yield Finding(9, p.date, p.instrument_id, p.instrument_id, p.quantity, 0, effect)


def _check_unexplained(days, limits):
    """Values shown: the P&L the desk reports, and the P&L its own data and Greeks explain.

    The amount must pass a floor in HKD and a share of the GROSS components. Net P&L is not used:
    it can be close to zero on a day with large gains and losses.
    """
    gross = days[list(COMPONENTS)].abs().sum(axis=1)
    size = days["unexplained"].abs()
    big = (size > limits["unexplained_hkd"]) & (size > limits["unexplained_share"] * gross)
    for d in days[big].itertuples():
        explained = d.total - d.unexplained
        yield Finding(
            10, d.date, d.instrument_id, d.instrument_id, d.total, explained, d.unexplained
        )


def _exceeds(gap, limit):
    """Strictly above the limit, ignoring the tiny noise of decimal numbers in a computer."""
    return gap > limit + 1e-9

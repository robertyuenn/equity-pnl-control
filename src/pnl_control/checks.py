"""Ten checks that compare the desk's records with the control records.

The checks see only the two sides' records. They never see which errors were planted.
P&L effect (HKD) = how much this break moves the desk's P&L of the day: positive means the desk
shows too much, negative means it shows too little.
"""

from dataclasses import replace

import pandas as pd

from pnl_control.book import Marks, Records, Shared, explain_days
from pnl_control.pnl import COMPONENTS, unit_value
from pnl_control.settings import thresholds

# number: (name, unit of the two values, suggested next step)
CHECKS = {
    1: ("Trade on one side only", "quantity",
        "Ask the desk and trade support for the trade ticket, then book or cancel it."),
    2: ("Duplicate trade", "times booked",
        "Confirm with the desk that there was one trade, then cancel the extra booking."),
    3: ("Wrong quantity or sign", "quantity",
        "Compare with the trade confirmation and have the booking amended."),
    4: ("Wrong trade price", "HKD per unit",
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
WRONG_POSITION = (1, 2, 3, 9)  # left alone, these also make tomorrow's P&L wrong
SEVERITY_ORDER = {"High": 0, "Medium": 1, "Low": 2}
BREAK_COLUMNS = [
    "date", "item", "instrument_id", "check", "check_name", "front_office", "control", "unit",
    "pnl_effect", "severity", "next_step",
]  # fmt: skip


def run_checks(
    desk: Records, control: Records, shared: Shared, limits: dict[str, float] | None = None
) -> pd.DataFrame:
    """Return one row per break, by date, most severe and largest first."""
    limits = limits or thresholds()
    book, days = _ControlBook(control, shared), explain_days(desk, control, shared)
    found = [
        *_check_trades(desk, control, book, limits),
        *_check_closes(desk, control, book, limits),
        *_check_vols(desk, control, book, limits),
        *_check_dividends(desk, control, book),
        *_check_expired(desk, book),
        *_check_unexplained(days, limits),
    ]
    rows = []
    for number, date, item, instrument, front, back, effect in found:
        name, unit, step = CHECKS[number]
        severity = _severity(number, effect, limits)
        rows.append(
            (date, item, instrument, number, name, front, back, unit, effect + 0.0, severity, step)
        )
    breaks = pd.DataFrame(rows, columns=BREAK_COLUMNS)
    order = breaks["severity"].map(SEVERITY_ORDER)
    breaks = breaks.assign(order=order, size=-breaks["pnl_effect"].abs())
    breaks = breaks.sort_values(["date", "order", "size", "check", "item"], ignore_index=True)
    return breaks.drop(columns=["order", "size"])


def _severity(number, effect, limits):
    if abs(effect) >= limits["severity_high_hkd"]:
        return "High"
    if abs(effect) >= limits["severity_medium_hkd"] or number in WRONG_POSITION:
        return "Medium"
    return "Low"


class _ControlBook:
    """Control positions and values, used to turn a wrong input into a P&L effect."""

    def __init__(self, control, shared):
        self.marks = Marks(control, shared)
        self.lines = {x.instrument_id: x for x in shared.instruments.itertuples(index=False)}
        dates = sorted(shared.rates["date"])
        self.previous = dict(zip(dates[1:], dates, strict=False))
        self.opening = control.positions.set_index(["date", "instrument_id"])["quantity"].to_dict()
        self.traded = control.trades.groupby(["date", "instrument_id"])["quantity"].sum().to_dict()

    def value(self, instrument, date):
        """Control value of one contract or share at the close, in HKD."""
        line = self.lines[instrument]
        return line.multiplier * unit_value(line.kind, self.marks.get(line, date))

    def effect_of_mark(self, instrument, date, **wrong):
        """P&L effect on one line if its closing spot or vol were the wrong one given."""
        line, key = self.lines[instrument], (date, instrument)
        held = self.opening.get(key, 0) + self.traded.get(key, 0)
        if not held:
            return 0.0
        mark = replace(self.marks.get(line, date), **wrong)
        wrong_value = line.multiplier * unit_value(line.kind, mark)
        return held * (wrong_value - self.value(instrument, date))


def _check_trades(desk, control, book, limits):
    """Checks 1 to 4. Trades are matched by trade number, date and instrument."""
    match_on = ["trade_id", "date", "instrument_id"]
    back = {tuple(t[c] for c in match_on): t for t in control.trades.to_dict("records")}
    front, unmatched, extra = {}, [], []
    for trade in desk.trades.to_dict("records"):
        key = tuple(trade[c] for c in match_on)
        if key in front:
            extra.append(trade)  # same trade number twice
        elif key in back:
            front[key] = trade
        else:
            front[key] = trade
            unmatched.append(trade)

    def match_details(t):
        return t["date"], t["instrument_id"], t["quantity"], t["price"]

    def pnl(t, quantity=None):
        """P&L of this trade on its own day, from trade price to control close, after its fee."""
        quantity = t["quantity"] if quantity is None else quantity
        multiplier = book.lines[t["instrument_id"]].multiplier
        value = book.value(t["instrument_id"], t["date"])
        return quantity * (value - multiplier * t["price"]) - t["fee"]

    def row(number, t, desk_value, control_value, effect):
        return (
            number,
            t["date"],
            t["trade_id"],
            t["instrument_id"],
            desk_value,
            control_value,
            effect,
        )

    for key, t in back.items():
        if key not in front:
            yield row(1, t, 0, t["quantity"], -pnl(t))
    for t in extra:
        yield row(2, t, 2, 1, pnl(t))
    # Two identical trades can be genuine. An extra one is a duplicate only if the desk already has
    # at least as many of them as the control side does.
    desk_has = [match_details(t) for key, t in front.items() if key in back]
    control_has = [match_details(t) for t in back.values()]
    for t in unmatched:
        already = desk_has.count(match_details(t))
        if already and already >= control_has.count(match_details(t)):
            yield row(2, t, 2, 1, pnl(t))
        else:
            yield row(1, t, t["quantity"], 0, pnl(t))
        desk_has.append(match_details(t))

    for key, t in front.items():
        if key not in back:
            continue
        true, multiplier = back[key], book.lines[t["instrument_id"]].multiplier
        if t["quantity"] != true["quantity"]:
            effect = pnl(true, t["quantity"]) - pnl(true)
            yield row(3, t, t["quantity"], true["quantity"], effect)
        limit = max(limits["trade_price_hkd"], limits["trade_price_share"] * true["price"])
        if _exceeds(abs(t["price"] - true["price"]), limit):
            effect = t["quantity"] * multiplier * (true["price"] - t["price"])
            yield row(4, t, t["price"], true["price"], effect)


def _check_closes(desk, control, book, limits):
    """Checks 5 and 6. A stale close is reported once, as stale, not again as a wrong price."""
    front = desk.closes.set_index(["date", "item"])["close"].to_dict()
    for t in control.closes.itertuples():
        if t.date not in book.previous:
            continue  # the first day only provides opening marks
        close = front.get((t.date, t.item))
        if close is None:
            continue  # explain_days stops with a clear message if this close is needed
        gap = abs(close - t.close) / t.close
        unchanged = close == front.get((book.previous[t.date], t.item))
        if unchanged and _exceeds(gap, limits["stale_close_share"]):
            number = 5
        elif _exceeds(gap, limits["close_share"]):
            number = 6
        else:
            continue
        lines = [name for name, line in book.lines.items() if line.underlying == t.item]
        effect = sum(book.effect_of_mark(name, t.date, spot=close) for name in lines)
        yield number, t.date, t.item, t.item, close, t.close, effect


def _check_vols(desk, control, book, limits):
    both = desk.vols.merge(control.vols, on=["date", "instrument_id"], suffixes=("", "_control"))
    for v in both[both["date"].isin(book.previous)].itertuples():
        if _exceeds(abs(v.vol - v.vol_control) * 100, limits["vol_points"]):
            effect = book.effect_of_mark(v.instrument_id, v.date, vol=v.vol)
            yield 7, v.date, v.instrument_id, v.instrument_id, v.vol, v.vol_control, effect


def _check_dividends(desk, control, book):
    """Only shares held at the previous close earn (or, if short, pay) the dividend."""
    front = desk.dividends.set_index(["date", "instrument_id"])["per_share"].to_dict()
    back = control.dividends.set_index(["date", "instrument_id"])["per_share"].to_dict()
    for key in sorted(front | back):
        held, paid, due = book.opening.get(key, 0), front.get(key, 0.0), back.get(key, 0.0)
        if held and _exceeds(abs(paid - due), 0):
            date, name = key
            yield 8, date, name, name, paid, due, held * (paid - due)


def _check_expired(desk, book):
    for p in desk.positions.itertuples():
        line = book.lines[p.instrument_id]
        if p.quantity and line.expiry < p.date:  # on the expiry date itself it still belongs
            today, before = (
                book.value(p.instrument_id, d) for d in (p.date, book.previous[p.date])
            )
            effect = p.quantity * (today - before)
            yield 9, p.date, p.instrument_id, p.instrument_id, p.quantity, 0, effect


def _check_unexplained(days, limits):
    """Values shown: the P&L the desk reports, and the P&L its own data and Greeks explain."""
    size = days[list(COMPONENTS)].abs().sum(axis=1)
    big = days["unexplained"].abs() > limits["unexplained_hkd"]
    big &= days["unexplained"].abs() > limits["unexplained_share"] * size
    for d in days[big].itertuples():
        explained = d.total - d.unexplained
        yield 10, d.date, d.instrument_id, d.instrument_id, d.total, explained, d.unexplained


def _exceeds(gap, limit):
    """Strictly above the limit, ignoring the tiny noise of decimal numbers in a computer."""
    return gap > limit + 1e-9

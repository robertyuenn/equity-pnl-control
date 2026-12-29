"""The whole book: one side's records, its daily P&L line by line, and its roll-forward.

There are two sides. "Control" is the independent record. "Front office" is what the desk reports.
Each side is complete in itself: it opens every day with its own records of the previous close.
A correction is a new booking on the day it is made, so old bookings are never changed.
"""

from dataclasses import dataclass, fields
from pathlib import Path

import pandas as pd

from pnl_control.errors import PnlError
from pnl_control.pnl import COMPONENTS, OPTION_KINDS, Mark, Trade, explain, unit_greeks, unit_value

DATE_COLUMNS = {"date", "expiry", "trade_date", "booked", "ex_date"}


@dataclass
class Shared:
    """Facts both sides agree on."""

    instruments: pd.DataFrame  # instrument_id, kind, underlying, strike, expiry, multiplier
    rates: pd.DataFrame  # date, rate, dividend_yield (decimals). One row per business day


@dataclass
class Records:
    """One side's records. Quantities are signed: bought or long is positive."""

    positions: pd.DataFrame  # date, instrument_id, quantity held at that close
    trades: (
        pd.DataFrame
    )  # trade_id, trade_date, booked, action, instrument_id, quantity, price, fee
    closes: pd.DataFrame  # date, item (a share, the future or the index), close
    vols: pd.DataFrame  # date, instrument_id (an option), vol (decimal), half_spread (vol points)
    dividends: pd.DataFrame  # ex_date, booked, instrument_id, per_share (HKD)
    reported: pd.DataFrame  # date, instrument_id, pnl (HKD). Empty for the control side


# trades.action is NEW, CANCEL (takes back an earlier booking: same number, opposite quantity and
# fee) or SETTLE (an expired option leaves the book at its payoff).


def save(tables: Shared | Records, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for field in fields(tables):
        getattr(tables, field.name).to_csv(folder / f"{field.name}.csv", index=False)


def load(kind: type, folder: Path) -> Shared | Records:
    """Read back what save() wrote. kind is Shared or Records."""
    tables = {f.name: pd.read_csv(folder / f"{f.name}.csv") for f in fields(kind)}
    for table in tables.values():
        for column in DATE_COLUMNS & set(table.columns):
            table[column] = pd.to_datetime(table[column])
    return kind(**tables)


class Marks:
    """Looks up the Mark of any instrument on any date, from one side's closes and vols."""

    def __init__(self, records: Records, shared: Shared):
        self.closes = lookup(records.closes, ["date", "item"], "close")
        self.vols = lookup(records.vols, ["date", "instrument_id"], "vol")
        self.rates = lookup(shared.rates, ["date"], "rate")
        self.yields = lookup(shared.rates, ["date"], "dividend_yield")

    def get(self, line, date) -> Mark:
        spot = _find(self.closes, (date, line.underlying), "closing price")
        if line.kind not in OPTION_KINDS:
            return Mark(spot)
        days = (line.expiry - date).days
        vol = _find(self.vols, (date, line.instrument_id), "vol") if days > 0 else None
        rate = _find(self.rates, date, "rate")
        return Mark(spot, line.strike, days, rate, vol, self.yields[date])


def explain_days(records: Records, shared: Shared) -> pd.DataFrame:
    """One row per date and line, with every input and every P&L component (HKD).

    "revalued" is the P&L that this side's own data support. "total" is the P&L this side reports;
    for the control side the two are the same. Trades count on the day they are booked.
    """
    stop_on_unknown(records, shared)
    marks = Marks(records, shared)
    held = lookup(records.positions, ["date", "instrument_id"], "quantity")
    reported = lookup(records.reported, ["date", "instrument_id"], "pnl")
    paid = dividends_booked(records, shared)
    trades = {key: rows for key, rows in records.trades.groupby(["booked", "instrument_id"])}
    dates = sorted(shared.rates["date"])

    rows = []
    for before, date in zip(dates, dates[1:], strict=False):
        for line in shared.instruments.itertuples(index=False):
            key = (date, line.instrument_id)
            opening_quantity, closing_quantity = (
                held.get((day, line.instrument_id), 0) for day in (before, date)
            )
            if not (opening_quantity or closing_quantity or key in trades or key in reported
                    or key in paid):  # fmt: skip
                continue
            opening, closing = marks.get(line, before), marks.get(line, date)
            deals = [
                Trade(t.quantity, t.price, t.fee)
                for t in (trades[key].itertuples() if key in trades else ())
            ]
            parts = explain(line.kind, opening_quantity, line.multiplier, opening, closing, deals)
            entitled, per_share = paid.get(key, (0, 0.0))
            parts["dividends"] = entitled * per_share
            revalued = parts["total"] + parts["dividends"]
            total = reported.get(key, revalued)
            option = line.kind in OPTION_KINDS
            rows.append(
                {
                    "date": date,
                    "instrument_id": line.instrument_id,
                    "kind": line.kind,
                    "underlying": line.underlying,
                    "quantity": opening_quantity,
                    "closing_quantity": closing_quantity,
                    "multiplier": line.multiplier,
                    "open_spot": opening.spot,
                    "close_spot": closing.spot,
                    "open_value": unit_value(line.kind, opening),
                    "close_value": unit_value(line.kind, closing),
                    "open_days": opening.days,
                    "close_days": closing.days,
                    "open_vol": opening.vol,
                    "close_vol": closing.vol,
                    "open_rate": opening.rate,
                    "close_rate": closing.rate,
                    "dividend_yield": closing.dividend_yield if option else None,
                    **{f"unit_{k}": v for k, v in unit_greeks(line.kind, opening).items()},
                    "entitled": entitled,
                    "dividend_per_share": per_share,
                    **{name: parts[name] for name in COMPONENTS},
                    "unexplained": total - sum(parts[name] for name in COMPONENTS),
                    "revalued": revalued,
                    "total": total,
                }
            )
    return pd.DataFrame(rows)


def accounts(records: Records, shared: Shared) -> pd.DataFrame:
    """Position value and cash (HKD) at each close, counted without using the P&L.

    Cash starts at zero. A future is settled in cash every day, so its position value is zero.
    """
    marks = Marks(records, shared)
    held = lookup(records.positions, ["date", "instrument_id"], "quantity")
    paid = dividends_booked(records, shared)
    lines = {line.instrument_id: line for line in shared.instruments.itertuples(index=False)}
    dates, cash, rows = sorted(shared.rates["date"]), 0.0, []
    trades = {day: list(t.itertuples()) for day, t in records.trades.groupby("booked")}
    for i, date in enumerate(dates):
        value = 0.0
        for name, line in lines.items():
            quantity = held.get((date, name), 0)
            if line.kind == "FUTURE":
                before = held.get((dates[i - 1], name), 0) if i else 0
                if before:
                    move = marks.get(line, date).spot - marks.get(line, dates[i - 1]).spot
                    cash += before * line.multiplier * move
            elif quantity:
                value += quantity * line.multiplier * unit_value(line.kind, marks.get(line, date))
            entitled, per_share = paid.get((date, name), (0, 0.0))
            cash += entitled * per_share
        for t in trades.get(date, []) if i else []:
            line = lines[t.instrument_id]
            if line.kind == "FUTURE":
                move = marks.get(line, date).spot - t.price
                cash += t.quantity * line.multiplier * move - t.fee
            else:
                cash -= t.quantity * line.multiplier * t.price + t.fee
        rows.append((date, value, cash))
    return pd.DataFrame(rows, columns=["date", "value", "cash"])


def roll_forward(records: Records, shared: Shared, days: pd.DataFrame | None = None):
    """Opening value + opening cash + daily P&L - closing value - closing cash, each day (HKD).

    The difference must be zero. If not, the P&L and the records do not belong together.
    days: the result of explain_days, if the caller already has it.
    """
    days = explain_days(records, shared) if days is None else days
    table = accounts(records, shared)
    opening = table[["value", "cash"]].shift().add_prefix("opening_")
    table = pd.concat(
        [table["date"], opening, table[["value", "cash"]].add_prefix("closing_")], axis=1
    )
    pnl = days.groupby("date")["total"].sum()
    table.insert(3, "pnl", table["date"].map(pnl).fillna(0.0))
    table = table.iloc[1:].reset_index(drop=True)
    before = table["opening_value"] + table["opening_cash"] + table["pnl"]
    return table.assign(difference=before - table["closing_value"] - table["closing_cash"])


def dividends_booked(records: Records, shared: Shared) -> dict:
    """(booked date, share) -> (quantity held at the close before the ex-date, HKD per share)."""
    held = lookup(records.positions, ["date", "instrument_id"], "quantity")
    dates = sorted(shared.rates["date"])
    before = dict(zip(dates[1:], dates, strict=False))
    lookup(records.dividends, ["booked", "instrument_id"], "per_share")  # stops on a repeated row
    return {
        (d.booked, d.instrument_id): (
            held.get((before[d.ex_date], d.instrument_id), 0),
            d.per_share,
        )
        for d in records.dividends.itertuples()
    }


def stop_on_unknown(records: Records, shared: Shared) -> None:
    """A row for an unknown instrument or date would otherwise vanish from the P&L unnoticed."""
    dates = sorted(shared.rates["date"])
    later = dates[1:]  # the first day only gives opening positions and marks
    columns = {"positions": ("date", dates), "trades": ("booked", later),
               "dividends": ("booked", later), "reported": ("date", later)}  # fmt: skip
    for name, (column, known) in columns.items():
        table = getattr(records, name)
        bad = ~table["instrument_id"].isin(shared.instruments["instrument_id"])
        bad |= ~table[column].isin(known)
        if name == "dividends":
            bad |= ~table["ex_date"].isin(known)
        if bad.any():
            row = table[bad].iloc[0].to_dict()
            raise PnlError(f"{name} has an unknown instrument or date: {row}")


def lookup(table: pd.DataFrame, keys: list[str], value: str) -> dict:
    """Turn a table into a dictionary, and stop on repeated keys or empty values."""
    columns = [table[key] for key in keys]
    found = list(zip(*columns, strict=True)) if len(keys) > 1 else list(columns[0])
    if len(set(found)) != len(found):
        raise PnlError(f"The {value} table has two rows for the same {' and '.join(keys)}.")
    if table[value].isna().any():
        raise PnlError(f"The {value} table has an empty value.")
    return dict(zip(found, table[value], strict=True))


def _find(table, key, what):
    if key not in table:
        raise PnlError(f"No {what} for {key}.")
    return table[key]

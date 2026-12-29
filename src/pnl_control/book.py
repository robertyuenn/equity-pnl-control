"""The whole book: one side's records, and its daily P&L line by line.

There are two sides. "Control" is the independent record. "Front office" is what the desk reports.
Each day starts from the agreed book: yesterday's errors are taken as corrected overnight, so both
sides open with the control closing prices and vols.
"""

from dataclasses import dataclass, fields
from pathlib import Path

import pandas as pd

from pnl_control.errors import PnlError
from pnl_control.pnl import COMPONENTS, OPTION_KINDS, Mark, Trade, explain, unit_greeks, unit_value


@dataclass
class Shared:
    """Facts both sides agree on."""

    instruments: pd.DataFrame  # instrument_id, kind, underlying, strike, expiry, multiplier
    rates: pd.DataFrame  # date, rate (decimal). One row for each business day in the period


@dataclass
class Records:
    """One side's records. Quantities are signed: bought or long is positive."""

    positions: pd.DataFrame  # date, instrument_id, quantity held at the previous close
    trades: pd.DataFrame  # trade_id, date, instrument_id, quantity, price, fee (HKD)
    closes: pd.DataFrame  # date, item (a share or the future), close
    vols: pd.DataFrame  # date, instrument_id (an option), vol (decimal)
    dividends: pd.DataFrame  # date (ex-date), instrument_id, per_share (HKD)
    reported: pd.DataFrame  # date, instrument_id, pnl (HKD). Empty for the control side


def save(tables: Shared | Records, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for field in fields(tables):
        getattr(tables, field.name).to_csv(folder / f"{field.name}.csv", index=False)


def load(kind: type, folder: Path) -> Shared | Records:
    """Read back what save() wrote. kind is Shared or Records."""
    tables = {f.name: pd.read_csv(folder / f"{f.name}.csv") for f in fields(kind)}
    for table in tables.values():
        for column in {"date", "expiry"} & set(table.columns):
            table[column] = pd.to_datetime(table[column])
    return kind(**tables)


class Marks:
    """Looks up the Mark of any instrument on any date, from one side's closes and vols."""

    def __init__(self, records: Records, shared: Shared):
        self.closes = _lookup(records.closes, "item", "close")
        self.vols = _lookup(records.vols, "instrument_id", "vol")
        self.rates = dict(zip(shared.rates["date"], shared.rates["rate"], strict=True))

    def get(self, line, date) -> Mark:
        spot = _find(self.closes, (date, line.underlying), "closing price")
        if line.kind not in OPTION_KINDS:
            return Mark(spot)
        days = (line.expiry - date).days
        vol = _find(self.vols, (date, line.instrument_id), "vol") if days > 0 else None
        return Mark(spot, line.strike, days, _find(self.rates, date, "rate"), vol)


def explain_days(records: Records, control: Records, shared: Shared) -> pd.DataFrame:
    """One row per date and line, with every input and every P&L component (HKD).

    For the control side pass the control records twice. "revalued" is the P&L that this side's own
    data support. "total" is the P&L this side reports; for control the two are the same.
    """
    _stop_on_unknown(records, shared)
    opening_marks, closing_marks = Marks(control, shared), Marks(records, shared)
    positions = _lookup(records.positions, "instrument_id", "quantity")
    dividends = _lookup(records.dividends, "instrument_id", "per_share")
    reported = _lookup(records.reported, "instrument_id", "pnl")
    trades = {key: rows for key, rows in records.trades.groupby(["date", "instrument_id"])}
    dates = sorted(shared.rates["date"])

    rows = []
    for previous, date in zip(dates, dates[1:], strict=False):
        for line in shared.instruments.itertuples(index=False):
            key = (date, line.instrument_id)
            quantity, today = positions.get(key, 0), trades.get(key)
            if quantity == 0 and today is None and key not in reported:
                continue
            opening, closing = opening_marks.get(line, previous), closing_marks.get(line, date)
            deals = [] if today is None else [
                Trade(t.quantity, t.price, t.fee) for t in today.itertuples()
            ]  # fmt: skip
            dividend = dividends.get(key, 0.0)
            parts = explain(line.kind, quantity, line.multiplier, opening, closing, deals, dividend)
            revalued = parts["total"]
            total = reported.get(key, revalued)
            rows.append(
                {
                    "date": date,
                    "instrument_id": line.instrument_id,
                    "kind": line.kind,
                    "underlying": line.underlying,
                    "quantity": quantity,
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
                    **{f"unit_{k}": v for k, v in unit_greeks(line.kind, opening).items()},
                    "traded_quantity": sum(d.quantity for d in deals),
                    "dividend_per_share": dividend,
                    **{name: parts[name] for name in COMPONENTS},
                    "unexplained": total - sum(parts[name] for name in COMPONENTS),
                    "revalued": revalued,
                    "total": total,
                }
            )
    return pd.DataFrame(rows)


def _stop_on_unknown(records, shared):
    """A row for an unknown instrument or date would otherwise vanish from the P&L unnoticed."""
    known_dates = sorted(shared.rates["date"])[1:]  # the first day only gives opening marks
    for name in ("positions", "trades", "dividends", "reported"):
        table = getattr(records, name)
        unknown = ~table["instrument_id"].isin(shared.instruments["instrument_id"])
        unknown |= ~table["date"].isin(known_dates)
        if unknown.any():
            raise PnlError(
                f"{name} has an unknown instrument or date: {table[unknown].iloc[0].to_dict()}"
            )


def _lookup(table, item, value):
    keys = list(zip(table["date"], table[item], strict=True))
    if len(set(keys)) != len(keys):
        raise PnlError(f"The {value} table has two rows for the same date and item.")
    if table[value].isna().any():
        raise PnlError(f"The {value} table has an empty value.")
    return dict(zip(keys, table[value], strict=True))


def _find(lookup, key, what):
    if key not in lookup:
        raise PnlError(f"No {what} for {key}.")
    return lookup[key]

"""Makes a synthetic book: shared facts, the control records, and the desk's version of them.

Every company, price and trade is invented by a random number generator. The same seed always gives
the same book. The desk's version made here has only ordinary small differences, no errors;
plant.py adds the errors.
"""

from dataclasses import replace

import numpy as np
import pandas as pd

from pnl_control.book import Records, Shared, explain_days
from pnl_control.pnl import OPTION_KINDS, Mark, unit_value

DATES = pd.bdate_range("2026-11-02", periods=20)  # Monday to Friday, no holidays
INSIDE, LATER = pd.Timestamp("2026-11-20"), pd.Timestamp("2027-01-28")
INDEX = "HB50-DEC"  # future on the invented Harbour 50 index

# share: first price (HKD), yearly vol, sensitivity to the index
SHARES = {
    "ALDER": (102.0, 0.26, 1.1),
    "BAMBOO": (48.0, 0.32, 0.9),
    "CORAL": (310.0, 0.24, 1.0),
    "DUNE": (15.5, 0.45, 1.3),
    "EMBER": (4.2, 0.12, 0.4),  # cheap and quiet, so its close is often genuinely unchanged
    "FERN": (61.0, 0.20, 0.7),  # pays the dividend, so it has no options
}
# underlying, kind, strike, expiry
OPTIONS = [
    ("ALDER", "CALL", 100.0, INSIDE),
    ("ALDER", "PUT", 95.0, LATER),
    ("BAMBOO", "CALL", 50.0, LATER),
    ("BAMBOO", "PUT", 48.0, INSIDE),
    ("CORAL", "CALL", 330.0, LATER),
    ("CORAL", "PUT", 300.0, LATER),
    ("DUNE", "CALL", 16.0, LATER),
    ("DUNE", "PUT", 14.0, LATER),
]
INDEX_VOL, INDEX_START, DIVIDEND = 0.18, 20_000.0, 0.60
TRADE_COUNT = 25  # with 15 opening positions this makes 40


def make_control(seed: int) -> tuple[Shared, Records]:
    """The independent, correct records for one seed."""
    rng = np.random.default_rng([seed, 1])
    shared = Shared(_instruments(), _rates(rng))
    dividends = pd.DataFrame(
        {"date": [DATES[rng.integers(5, 15)]], "instrument_id": ["FERN"], "per_share": [DIVIDEND]}
    )
    closes = _closes(rng, dividends["date"][0])
    vols = _vols(rng, shared.instruments, closes)
    trades = _trades(rng, shared, closes, vols)
    positions = _positions(rng, shared.instruments, trades)
    empty = pd.DataFrame(columns=["date", "instrument_id", "pnl"])
    return shared, Records(positions, trades, closes, vols, dividends, empty)


def make_front_office(seed: int, control: Records) -> Records:
    """The desk's copy with ordinary small differences only. None of these is an error.

    - 1 close in 10 is 1 to 3 ticks away, because the desk took a slightly different last price;
    - vols differ by about 0.3 vol points, because two people fit the same market differently;
    - trade prices are rounded to 2 decimals.
    """
    rng = np.random.default_rng([seed, 2])
    closes, vols, trades = control.closes.copy(), control.vols.copy(), control.trades.copy()
    ticks = rng.integers(1, 4, len(closes)) * rng.choice([-1, 1], len(closes))
    differs = (rng.random(len(closes)) < 0.10) & (closes["date"] > DATES[0])
    closes["close"] = [
        round(c + n * tick_size(c), 2) if d else c
        for c, n, d in zip(closes["close"], ticks, differs, strict=True)
    ]
    vols["vol"] = (vols["vol"] + rng.normal(0, 0.003, len(vols))).round(4)
    trades["price"] = trades["price"].round(2)
    return replace(control, closes=closes, vols=vols, trades=trades)


def report_pnl(front_office: Records, control: Records, shared: Shared) -> Records:
    """Fill in the P&L the desk reports: its own data, revalued and rounded to the cent."""
    empty = replace(front_office, reported=front_office.reported.iloc[:0])
    days = explain_days(empty, control, shared)
    reported = days[["date", "instrument_id"]].assign(pnl=days["revalued"].round(2))
    return replace(front_office, reported=reported)


def tick_size(price: float) -> float:
    """Smallest price step in this invented market: 1 index point, HKD 0.05, or HKD 0.01."""
    return 1.0 if price > 5_000 else 0.05 if price >= 20 else 0.01


def _instruments():
    rows = [(name, "SHARE", name, None, pd.NaT, 1) for name in SHARES]
    rows.append((INDEX, "FUTURE", INDEX, None, pd.NaT, 50))
    for share, kind, strike, expiry in OPTIONS:
        name = f"{share}-{kind[0]}{strike:g}-{expiry:%b%y}".upper()
        rows.append((name, kind, share, strike, expiry, 1_000))
    return pd.DataFrame(
        rows, columns=["instrument_id", "kind", "underlying", "strike", "expiry", "multiplier"]
    )


def _rates(rng):
    moves = np.append(0, rng.normal(0, 0.0002, len(DATES) - 1))
    return pd.DataFrame({"date": DATES, "rate": (0.035 + moves.cumsum()).round(6)})


def to_tick(price: float) -> float:
    tick = tick_size(price)
    return round(round(price / tick) * tick, 2)


def _closes(rng, ex_date):
    index_moves = rng.normal(0, INDEX_VOL / np.sqrt(252), len(DATES))
    quiet_day = rng.integers(1, len(DATES))  # at least one close is genuinely unchanged
    paths = {}
    for name, (start, vol, beta) in {**SHARES, INDEX: (INDEX_START, INDEX_VOL, 1.0)}.items():
        own_vol = np.sqrt(max(vol**2 - (beta * INDEX_VOL) ** 2, 0))
        moves = beta * index_moves + rng.normal(0, own_vol / np.sqrt(252), len(DATES))
        path = [start]
        for i in range(1, len(DATES)):
            fall = DIVIDEND if name == "FERN" and DATES[i] == ex_date else 0
            still = name == "EMBER" and i == quiet_day
            path.append(path[-1] if still else to_tick(path[-1] * np.exp(moves[i]) - fall))
        paths[name] = path
    wide = pd.DataFrame(paths, index=DATES).rename_axis(index="date", columns="item")
    return wide.stack().rename("close").reset_index()


def _vols(rng, instruments, closes):
    """Each share has one vol that drifts; each option adds a fixed amount for its strike."""
    rows = []
    options = instruments[instruments["kind"].isin(OPTION_KINDS)]
    for share, group in options.groupby("underlying"):
        level = SHARES[share][1] + rng.normal(0, 0.007, len(DATES)).cumsum()
        for line in group.itertuples():
            skew = 0.10 * (1 - line.strike / SHARES[share][0])
            rows += [
                (date, line.instrument_id, round(max(v + skew, 0.05), 4))
                for date, v in zip(DATES, level, strict=True)
                if date < line.expiry
            ]
    return pd.DataFrame(rows, columns=["date", "instrument_id", "vol"])


def _trades(rng, shared, closes, vols):
    spot = closes.set_index(["date", "item"])["close"]
    vol = vols.set_index(["date", "instrument_id"])["vol"]
    rate = shared.rates.set_index("date")["rate"]
    rows = []
    for day in np.sort(rng.integers(1, len(DATES), TRADE_COUNT - 2)):
        date = DATES[day]
        alive = shared.instruments[~(shared.instruments["expiry"] <= date)]
        line = alive.iloc[rng.integers(len(alive))]
        close, side = spot[date, line["underlying"]], rng.choice([-1, 1])
        if line["kind"] in OPTION_KINDS:
            days = (line["expiry"] - date).days
            mark = Mark(close, line["strike"], days, rate[date], vol[date, line["instrument_id"]])
            value = unit_value(line["kind"], mark)
            quantity = int(side * rng.integers(5, 41))
            price = max(round(value * (1 + rng.normal(0, 0.02)), 4), 0.01)
            fee = 10.0 * abs(quantity)
        elif line["kind"] == "FUTURE":
            quantity = int(side * rng.integers(1, 9))
            price, fee = float(round(close * (1 + rng.normal(0, 0.003)))), 10.0 * abs(quantity)
        else:
            quantity = int(side * rng.integers(2, 41) * 1_000)
            price = round(close * (1 + rng.normal(0, 0.004)), 4)
            fee = round(max(abs(quantity) * price * 0.0003, 30.0), 2)
        rows.append((date, line["instrument_id"], quantity, price, fee))

    # Two genuinely identical small trades: a client order filled in two equal parts
    date = DATES[rng.integers(1, len(DATES))]
    twin = (date, "EMBER", 2_000, float(spot[date, "EMBER"]), 30.0)
    rows = sorted([*rows, twin, twin], key=lambda row: row[0])
    table = pd.DataFrame(rows, columns=["date", "instrument_id", "quantity", "price", "fee"])
    table.insert(0, "trade_id", [f"T{i:03d}" for i in range(1, len(table) + 1)])
    return table


def _positions(rng, instruments, trades):
    """Position held at each previous close: the opening book plus all earlier trades."""
    rows = []
    for line in instruments.itertuples():
        size = {"SHARE": rng.integers(10, 101) * 1_000, "FUTURE": rng.integers(3, 21)}
        held = int(rng.choice([-1, 1]) * size.get(line.kind, rng.integers(10, 81)))
        mine = trades[trades["instrument_id"] == line.instrument_id]
        for date in DATES[1:]:
            if line.kind in OPTION_KINDS and date > line.expiry:
                break  # settled in cash at the expiry close, so it leaves the book
            quantity = held + int(mine.loc[mine["date"] < date, "quantity"].sum())
            if quantity:
                rows.append((date, line.instrument_id, quantity))
    return pd.DataFrame(rows, columns=["date", "instrument_id", "quantity"])

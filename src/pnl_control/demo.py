"""Makes a synthetic book: shared facts, the control records, and the desk's version of them.

Every company, price and trade is invented by a random number generator. The same seed always gives
the same book. The desk's version made here has only ordinary small differences, no errors;
plant.py adds the errors.
"""

from dataclasses import replace

import numpy as np
import pandas as pd

from pnl_control.book import Marks, Records, Shared, explain_days
from pnl_control.pnl import OPTION_KINDS, Mark, unit_greeks, unit_value
from pnl_control.pricing import future_fair_value

DATES = pd.bdate_range("2026-11-02", periods=20)  # Monday to Friday, no holidays
INSIDE = pd.Timestamp("2026-11-20")
DECEMBER, JANUARY = pd.Timestamp("2026-12-30"), pd.Timestamp("2027-01-28")
INDEX, FUTURE = "HB50", "HB50-DEC"  # the invented Harbour 50 index and its future

# share: first price (HKD), yearly vol, sensitivity to the index, dividend per share (HKD)
SHARES = {
    "ALDER": (102.0, 0.26, 1.1, 0.0),
    "BAMBOO": (48.0, 0.32, 0.9, 0.45),
    "CORAL": (310.0, 0.24, 1.0, 0.0),
    "DUNE": (15.5, 0.45, 1.3, 0.0),
    "EMBER": (4.2, 0.12, 0.4, 0.0),  # cheap and quiet: its close is often genuinely unchanged
    "FERN": (61.0, 0.20, 0.7, 0.60),
}
# European options on the index: kind, strike, expiry
OPTIONS = [
    ("CALL", 20_000, INSIDE),
    ("PUT", 19_600, INSIDE),
    ("CALL", 20_600, DECEMBER),
    ("PUT", 19_000, DECEMBER),
    ("CALL", 20_000, JANUARY),
    ("CALL", 21_600, JANUARY),
    ("PUT", 20_000, JANUARY),
    ("PUT", 18_400, JANUARY),
]
MULTIPLIER = 50  # HKD per index point, for options and the future
INDEX_START, INDEX_VOL, DIVIDEND_YIELD = 20_000.0, 0.18, 0.03
JUMP_CHANCE = 0.05  # a day: about one jump day a month, 3% to 6%, more often down
OPTION_VOL, SKEW = 0.20, 0.35  # a strike 5% lower has a vol 1.75 points higher
TRADE_COUNT = 25  # with 15 opening positions this makes 40


def make_control(seed: int) -> tuple[Shared, Records]:
    """The independent, correct records for one seed."""
    rng = np.random.default_rng([seed, 1])
    shared = Shared(_instruments(), _rates(rng))
    dividends = _dividends(rng)
    closes = _closes(rng, shared.rates, dividends)
    vols = _vols(rng, shared.instruments, closes)
    trades = _trades(rng, shared, closes, vols)
    start = _starting_positions(rng, shared.instruments)
    trades, positions = settle_and_count(start, trades, shared, closes)
    empty = pd.DataFrame(columns=["date", "instrument_id", "pnl"])
    return shared, Records(positions, trades, closes, vols, dividends, empty)


def make_front_office(seed: int, control: Records) -> Records:
    """The desk's copy with ordinary small differences only. None of these is an error.

    - 1 close in 10 is 1 to 3 ticks away, because the desk took a slightly different last price;
    - vols differ by a fraction of the bid/offer half-spread (standard deviation 0.3 of it);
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
    noise = rng.normal(0, 0.3, len(vols)) * vols["half_spread"] / 100
    vols["vol"] = (vols["vol"] + noise.where(vols["date"] > DATES[0], 0)).round(4)
    new = trades["action"] == "NEW"
    trades.loc[new, "price"] = trades.loc[new, "price"].round(2)
    return replace(control, closes=closes, vols=vols, trades=trades)


def report_pnl(front_office: Records, shared: Shared) -> Records:
    """Fill in the P&L the desk reports: its own data, revalued and rounded to the cent."""
    days = explain_days(replace(front_office, reported=front_office.reported.iloc[:0]), shared)
    reported = days[["date", "instrument_id"]].assign(pnl=days["revalued"].round(2))
    return replace(front_office, reported=reported)


def settle_and_count(start: dict, trades, shared, closes, settle_from=None):
    """Add the settlement of expired options, and count the position at every close.

    closes: official closes, which set the payoff. settle_from: option -> later settlement date,
    used to plant an option that stays in the book after it expired.
    """
    settle_from, held = settle_from or {}, dict(start)
    official = closes.set_index(["date", "item"])["close"]
    options = shared.instruments[shared.instruments["kind"].isin(OPTION_KINDS)]
    settled, positions = [], []
    for date in DATES:
        for t in trades[trades["booked"] == date].itertuples():
            held[t.instrument_id] = held.get(t.instrument_id, 0) + t.quantity
        for line in options[options["expiry"] <= date].itertuples():
            name, late = line.instrument_id, settle_from.get(line.instrument_id, line.expiry)
            if held.get(name) and date >= late:
                spot = official[line.expiry, line.underlying]
                payoff = unit_value(line.kind, Mark(spot, line.strike, 0))
                settled.append((f"S-{name}-{date:%d}", line.expiry, date, "SETTLE", name,
                                -held[name], payoff, 0.0))  # fmt: skip
                held[name] = 0
        positions += [(date, name, quantity) for name, quantity in held.items() if quantity]
    if settled:
        trades = pd.concat([trades, pd.DataFrame(settled, columns=trades.columns)])
    trades = trades.sort_values(["booked", "trade_id"], kind="stable", ignore_index=True)
    return trades, pd.DataFrame(positions, columns=["date", "instrument_id", "quantity"])


def tick_size(price: float) -> float:
    """Smallest price step in this invented market: 1 index point, HKD 0.05, or HKD 0.01."""
    return 1.0 if price > 5_000 else 0.05 if price >= 20 else 0.01


def to_tick(price: float) -> float:
    tick = tick_size(price)
    return round(round(price / tick) * tick, 2)


def _instruments():
    rows = [(name, "SHARE", name, None, pd.NaT, 1) for name in SHARES]
    rows.append((FUTURE, "FUTURE", FUTURE, None, DECEMBER, MULTIPLIER))
    for kind, strike, expiry in OPTIONS:
        name = f"{INDEX}-{kind[0]}{strike}-{expiry:%b%y}".upper()
        rows.append((name, kind, INDEX, strike, expiry, MULTIPLIER))
    return pd.DataFrame(
        rows, columns=["instrument_id", "kind", "underlying", "strike", "expiry", "multiplier"]
    )


def _rates(rng):
    moves = np.append(0, rng.normal(0, 0.0002, len(DATES) - 1))
    rate = (0.035 + moves.cumsum()).round(6)
    return pd.DataFrame({"date": DATES, "rate": rate, "dividend_yield": DIVIDEND_YIELD})


def _dividends(rng):
    payers = {name: facts[3] for name, facts in SHARES.items() if facts[3]}
    days = DATES[rng.choice(np.arange(4, 16), len(payers), replace=False)]
    return pd.DataFrame(
        {"ex_date": days, "booked": days, "instrument_id": payers.keys(),
         "per_share": payers.values()}
    )  # fmt: skip


def _closes(rng, rates, dividends):
    count = len(DATES)
    index_moves = rng.normal(0, INDEX_VOL / np.sqrt(252), count)
    jump = rng.random(count) < JUMP_CHANCE
    index_moves += jump * rng.uniform(0.03, 0.06, count) * rng.choice([-1, 1], count, p=[0.7, 0.3])
    index_moves[0] = 0
    index = [to_tick(level) for level in INDEX_START * np.exp(index_moves.cumsum())]
    basis = rng.normal(0, 8, count)  # the future trades a few points away from its fair value
    paths = {
        INDEX: index,
        FUTURE: [
            to_tick(
                future_fair_value(level, (DECEMBER - r.date).days, r.rate, r.dividend_yield) + b
            )
            for level, r, b in zip(index, rates.itertuples(), basis, strict=True)
        ],
    }
    quiet_day = rng.integers(1, count)  # at least one close is genuinely unchanged
    ex_dates = dividends.set_index("instrument_id")["ex_date"].to_dict()
    for name, (start, vol, beta, dividend) in SHARES.items():
        own_vol = np.sqrt(max(vol**2 - (beta * INDEX_VOL) ** 2, 0))
        moves = beta * index_moves + rng.normal(0, own_vol / np.sqrt(252), count)
        path = [start]
        for i in range(1, count):
            fall = dividend if DATES[i] == ex_dates.get(name) else 0
            still = name == "EMBER" and i == quiet_day
            path.append(path[-1] if still else to_tick(path[-1] * np.exp(moves[i]) - fall))
        paths[name] = path
    wide = pd.DataFrame(paths, index=DATES).rename_axis(index="date", columns="item")
    return wide.stack().rename("close").reset_index()


def _vols(rng, instruments, closes):
    """One vol level that tends to rise when the index falls, plus a fixed amount per strike.

    half_spread (vol points) is half the gap between the market's bid and offer. It is wider for
    options further out of the money, because they trade less.
    """
    index = closes[closes["item"] == INDEX].set_index("date")["close"]
    moves = np.log(index).diff().fillna(0)
    own = rng.normal(0, 0.005, len(DATES))
    own[0] = 0
    level = OPTION_VOL + (own - 0.8 * moves).cumsum()
    rows = []
    for line in instruments[instruments["kind"].isin(OPTION_KINDS)].itertuples():
        skew = SKEW * (1 - line.strike / INDEX_START)
        for date in DATES[line.expiry > DATES]:
            distance = line.strike / index[date] - 1
            out_of_the_money = max(distance if line.kind == "CALL" else -distance, 0)
            half_spread = round(0.4 + 10 * out_of_the_money, 3)
            vol = round(max(level[date] + skew, 0.06), 4)
            rows.append((date, line.instrument_id, vol, half_spread))
    return pd.DataFrame(rows, columns=["date", "instrument_id", "vol", "half_spread"])


def _trades(rng, shared, closes, vols):
    empty = pd.DataFrame(columns=["date", "instrument_id", "pnl"])
    marks = Marks(Records(None, None, closes, vols, None, empty), shared)
    spread = vols.set_index(["date", "instrument_id"])["half_spread"]
    lines, rows = shared.instruments, []
    for day in np.sort(rng.integers(1, len(DATES), TRADE_COUNT - 2)):
        date = DATES[day]
        alive = list(lines[~(lines["expiry"] <= date)].itertuples())
        line = alive[rng.integers(len(alive))]
        mark, side = marks.get(line, date), int(rng.choice([-1, 1]))
        if line.kind in OPTION_KINDS:  # pay up to the half-spread away from the middle
            half = spread[date, line.instrument_id] * unit_greeks(line.kind, mark)["vega"]
            price = unit_value(line.kind, mark) + side * half * rng.uniform(0.2, 1)
            quantity, price = side * int(rng.integers(5, 31)), max(round(price, 4), 0.01)
            fee = 10.0 * abs(quantity)
        elif line.kind == "FUTURE":
            quantity = side * int(rng.integers(1, 9))
            price = float(round(mark.spot * (1 + rng.normal(0, 0.003))))
            fee = 10.0 * abs(quantity)
        else:
            quantity = side * int(rng.integers(2, 41)) * 1_000
            price = round(mark.spot * (1 + rng.normal(0, 0.004)), 4)
            fee = round(max(abs(quantity) * price * 0.0003, 30.0), 2)
        rows.append((date, date, "NEW", line.instrument_id, quantity, price, fee))

    # Two genuinely identical small trades: a client order filled in two equal parts
    date = DATES[rng.integers(1, len(DATES))]
    twin = (date, date, "NEW", "EMBER", 2_000, float(marks.closes[date, "EMBER"]), 30.0)
    rows = sorted([*rows, twin, twin], key=lambda row: row[0])
    names = ["trade_date", "booked", "action", "instrument_id", "quantity", "price", "fee"]
    table = pd.DataFrame(rows, columns=names)
    table.insert(0, "trade_id", [f"T{i:03d}" for i in range(1, len(table) + 1)])
    return table


def _starting_positions(rng, instruments):
    held = {}
    for line in instruments.itertuples():
        size = {"SHARE": rng.integers(10, 101) * 1_000, "FUTURE": rng.integers(3, 21)}
        held[line.instrument_id] = int(
            rng.choice([-1, 1]) * size.get(line.kind, rng.integers(5, 41))
        )
    return held

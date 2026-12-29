"""Measures how many planted errors the checks find, and how often they raise a false alarm.

Each seed is one synthetic month, used twice:
- with one error of each of the ten types planted. The tenth, an amount added to the reported P&L by
  hand, is what both check 10 and check 11 look for, so it is counted once for each;
- with no errors, only ordinary small differences: every break raised is a false alarm.

Thresholds were chosen on seeds 10000 to 10099. The reported seeds were not used for that, nor for
the earlier version, which was reported on 30001 to 30200.
"""

from multiprocessing import Pool

import pandas as pd

from pnl_control.book import explain_days
from pnl_control.checks import CHECKS, ONE_DAY, run_checks
from pnl_control.demo import DATES, INDEX
from pnl_control.plant import make_demo
from pnl_control.pnl import OPTION_KINDS

REPORTED_SEEDS = range(40_001, 40_201)
LARGE_MOVE = 0.025  # an index move of more than 2.5% in a day


def measure_seed(seed: int) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return the planted errors (found or not), all breaks with their kind, and option lines."""
    shared, control, desk, key = make_demo(seed)
    key = pd.concat([key, key[key["check"] == 10].assign(check=11)], ignore_index=True)
    register, _ = run_checks(desk, control, shared)
    underlying = shared.instruments.set_index("instrument_id")["underlying"].to_dict()
    kinds, found = [], set()
    for b in register.itertuples():
        kind = "false alarm"
        for error in key.itertuples():
            fixed = DATES[-1] if pd.isna(error.fixed) else error.fixed
            in_time = error.start <= b.first_seen <= fixed
            on_the_day = error.check not in ONE_DAY or b.first_seen == error.start
            if (b.check, b.item) == (error.check, error.item) and in_time and on_the_day:
                kind = "right"
                found.add(error.Index)
                break
            # A second break on the same instrument, while the error lasts or on the day of its
            # correction, is counted as a consequence of that error
            same = b.instrument_id == error.instrument_id
            if error.check in (5, 6):
                same = underlying.get(b.instrument_id, b.instrument_id) == error.item
            if same and in_time:
                kind = "side effect"
        kinds.append(kind)
    key = key.assign(seed=seed, found=key.index.isin(found))
    breaks = register.assign(kind=kinds)

    shared, control, desk, _ = make_demo(seed, errors=False)
    clean, _ = run_checks(desk, control, shared)
    breaks = pd.concat([breaks, clean.assign(kind="false alarm, clean month")]).assign(seed=seed)

    index = control.closes[control.closes["item"] == INDEX].set_index("date")["close"]
    options = explain_days(desk, shared)
    options = options[options["kind"].isin(OPTION_KINDS)]
    options = options[["date", "instrument_id", "open_days", "unexplained"]].assign(
        large_move=options["date"].map(index.pct_change().abs() > LARGE_MOVE)
    )
    alarms = clean[clean["check"] == 10].rename(columns={"first_seen": "date"})
    alarms = alarms[["date", "instrument_id"]].assign(alarm=True)
    options = options.merge(alarms, on=["date", "instrument_id"], how="left")
    return key, breaks, options.assign(alarm=options["alarm"].eq(True))


def measure(seeds=REPORTED_SEEDS, workers: int = 4) -> tuple[pd.DataFrame, ...]:
    """Return the table by check, the missed errors, and clean unexplained P&L by market move."""
    with Pool(workers) as pool:
        results = pool.map(measure_seed, seeds)
    key, breaks, options = (pd.concat(part) for part in zip(*results, strict=True))
    planted = key.groupby("check")
    missed = key[~key["found"]]
    table = pd.DataFrame({"name": {number: CHECKS[number][0] for number in CHECKS}})
    table.index.name = "check"
    table["planted"], table["found"] = planted.size(), planted["found"].sum()
    table["recall_%"] = (100 * table["found"] / table["planted"]).round(1)
    counts = breaks.groupby(["check", "kind"]).size().unstack(fill_value=0)
    columns = ["right", "side effect", "false alarm", "false alarm, clean month"]
    counts = counts.reindex(index=table.index, columns=columns, fill_value=0)
    raised = counts[columns[:3]].sum(axis=1)
    table["precision_%"] = (100 * counts["right"] / raised).round(1)
    table = table.join(counts.rename(columns={"right": "right breaks"}))
    table["planted_hkd"] = planted["hkd"].sum().round()
    table["missed_hkd"] = missed.groupby("check")["hkd"].sum().round()
    table["missed_hkd"] = table["missed_hkd"].fillna(0)
    table["missed_hkd_%"] = (100 * table["missed_hkd"] / table["planted_hkd"]).round(2)

    size = options.assign(size=options["unexplained"].abs()).groupby("large_move")
    moves = pd.DataFrame(
        {"option_lines": size.size(), "median_size_hkd": size["size"].median().round(),
         "mean_size_hkd": size["size"].mean().round(), "false_alarms": size["alarm"].sum()}
    )  # fmt: skip
    return table.reset_index(), missed, moves.reset_index()

"""Measures how many planted errors the checks find, and how often they raise a false alarm.

Each seed is one synthetic month, used twice:
- with one error of each of the ten types planted: how many are found?
- with no errors, only ordinary small differences: every break raised is a false alarm.

Thresholds were chosen on seeds 10000 to 10099. The reported seeds were not used for that.
"""

from multiprocessing import Pool

import pandas as pd

from pnl_control.checks import CHECKS, run_checks
from pnl_control.plant import make_demo

REPORTED_SEEDS = range(20_001, 20_201)


def measure_seed(seed: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return the planted errors, marked found or not, and every break that matches none of them."""
    shared, control, desk, key = make_demo(seed)
    breaks = run_checks(desk, control, shared)
    match = ["check", "date", "item"]
    key = key.merge(breaks[match].drop_duplicates().assign(found=True), on=match, how="left")
    key["found"] = key["found"].eq(True)

    other = breaks.merge(key[match].assign(planted=True), on=match, how="left")
    other = other[~other["planted"].eq(True)]
    underlying = shared.instruments.set_index("instrument_id")["underlying"]
    other = other.assign(underlying=other["instrument_id"].map(underlying))
    touched = set(zip(key["date"], key["underlying"], strict=True))
    pairs = zip(other["date"], other["underlying"], strict=True)
    # A second break on the same share and day as a planted error is a consequence of that error
    other["kind"] = ["side effect" if pair in touched else "false alarm" for pair in pairs]

    shared, control, desk, _ = make_demo(seed, errors=False)
    clean = run_checks(desk, control, shared).assign(kind="false alarm, clean month")
    columns = ["check", "date", "item", "pnl_effect", "kind"]
    return key.assign(seed=seed), pd.concat([other[columns], clean[columns]]).assign(seed=seed)


def measure(seeds=REPORTED_SEEDS, workers: int = 4) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return the summary table by check, and the list of missed errors."""
    with Pool(workers) as pool:
        results = pool.map(measure_seed, seeds)
    planted = pd.concat([planted for planted, _ in results])
    other = pd.concat([other for _, other in results])
    counts = other.groupby(["check", "kind"]).size().unstack(fill_value=0)
    table = pd.DataFrame({"name": {number: CHECKS[number][0] for number in CHECKS}})
    table.index.name = "check"
    table["planted"] = planted.groupby("check").size()
    table["found"] = planted.groupby("check")["found"].sum()
    table["missed"] = table["planted"] - table["found"]
    table["found_%"] = (100 * table["found"] / table["planted"]).round(1)
    for kind in ("false alarm", "side effect", "false alarm, clean month"):
        table[kind] = counts.get(kind, pd.Series(dtype=int)).reindex(table.index, fill_value=0)
    return table.reset_index(), planted[~planted["found"]]

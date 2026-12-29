import pandas as pd

from pnl_control.measure import REPORTED_SEEDS, measure_seed


def test_every_break_and_every_error_is_counted_once():
    results = [measure_seed(seed) for seed in range(9_200, 9_206)]
    key, breaks, options = (pd.concat(part) for part in zip(*results, strict=True))
    assert (key.groupby("check").size() == 6).all()
    assert key.loc[key["check"].isin([3, 8, 9, 11]), "found"].all()  # exact comparisons
    assert set(breaks["kind"]) <= {
        "right", "side effect", "false alarm", "false alarm, clean month"
    }  # fmt: skip
    assert not breaks.duplicated(["seed", "kind", "break_id"]).any()
    right = breaks[breaks["kind"] == "right"].drop_duplicates(["seed", "check", "item"])
    assert len(right) == key["found"].sum()
    clean = breaks[breaks["kind"] == "false alarm, clean month"]
    assert options["alarm"].sum() == (clean["check"] == 10).sum()


def test_reported_seeds_are_new():
    """Not used to choose thresholds, to test, or to report an earlier version."""
    assert len(REPORTED_SEEDS) >= 50
    used = [*range(9_000, 10_100), *range(20_001, 20_201), *range(30_001, 30_201)]
    assert set(REPORTED_SEEDS).isdisjoint(used)

import pandas as pd

from pnl_control.measure import REPORTED_SEEDS, measure_seed


def test_every_break_and_every_error_is_counted_once():
    planted, other = zip(*[measure_seed(seed) for seed in range(9_200, 9_206)], strict=True)
    planted, other = pd.concat(planted), pd.concat(other)
    assert (planted.groupby("check").size() == 6).all()
    exact = planted[planted["check"].isin([1, 2, 3, 8, 9])]
    assert exact["found"].all()  # these are exact comparisons, so size does not matter
    assert set(other["kind"]) <= {"false alarm", "side effect", "false alarm, clean month"}
    assert not other["check"].isin([1, 2, 3, 8, 9]).any()


def test_reported_seeds_were_not_used_to_choose_thresholds():
    assert len(REPORTED_SEEDS) >= 50
    assert set(REPORTED_SEEDS).isdisjoint(range(9_000, 10_100))

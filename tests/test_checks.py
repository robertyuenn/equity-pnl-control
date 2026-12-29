"""Each check on its own: one error on top of a perfect copy of the control records.

The strongest test is on the P&L effect: with a single error, the effect shown on the break must
equal the whole gap between the desk's daily P&L and the control P&L.
"""

import ast
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest

from pnl_control import checks
from pnl_control.book import Records, Shared, explain_days, load, save
from pnl_control.checks import run_checks
from pnl_control.demo import DATES, make_control
from pnl_control.errors import PnlError
from pnl_control.plant import make_demo

SHARED, CONTROL = make_control(9_100)
QUIET = {"unexplained_hkd": 1e12}  # switch check 10 off when it is not the subject
LIMITS = checks.thresholds() | QUIET


def edit(name, row, column, value):
    table = getattr(CONTROL, name).copy()
    table.loc[row, column] = value
    return replace(CONTROL, **{name: table})


def only_break(desk, number, limits=LIMITS):
    breaks = run_checks(desk, CONTROL, SHARED, limits)
    assert list(breaks["check"]) == [number]
    return breaks.iloc[0]


def pnl_gap(desk, date):
    def total(side):
        days = explain_days(side, CONTROL, SHARED)
        return days.loc[days["date"] == date, "total"].sum()

    return total(desk) - total(CONTROL)


def assert_effect_is_the_whole_gap(desk, number):
    found = only_break(desk, number)
    assert found["pnl_effect"] == pytest.approx(pnl_gap(desk, found["date"]), abs=1e-6)
    return found


def test_perfect_copy_has_no_breaks():
    assert run_checks(CONTROL, CONTROL, SHARED, LIMITS).empty


@pytest.mark.parametrize("row", [0, 7, 15, 24])
def test_1_and_2_trades_missing_extra_and_doubled(row):
    trades = CONTROL.trades
    missing = replace(CONTROL, trades=trades.drop(index=row))
    assert assert_effect_is_the_whole_gap(missing, 1)["front_office"] == 0

    extra = trades.loc[[row]].assign(trade_id="X1", quantity=777)
    assert_effect_is_the_whole_gap(replace(CONTROL, trades=pd.concat([trades, extra])), 1)

    for new_id in ("X1", trades.at[row, "trade_id"]):
        copy = trades.loc[[row]].assign(trade_id=new_id)
        doubled = replace(CONTROL, trades=pd.concat([trades, copy]))
        assert assert_effect_is_the_whole_gap(doubled, 2)["item"] == new_id


def test_genuine_twins_are_not_duplicates_even_if_one_gets_another_number():
    trades = CONTROL.trades
    twins = trades[trades.duplicated(["date", "instrument_id", "quantity", "price"], keep=False)]
    assert len(twins) == 2
    renamed = trades.copy()
    renamed.loc[twins.index[1], "trade_id"] = "X1"
    breaks = run_checks(replace(CONTROL, trades=renamed), CONTROL, SHARED, LIMITS)
    assert list(breaks["check"]) == [1, 1]  # a numbering problem, not a double booking
    third = pd.concat([trades, twins.iloc[[0]].assign(trade_id="X1")])
    only_break(replace(CONTROL, trades=third), 2)


@pytest.mark.parametrize("row", [0, 7, 15, 24])
def test_3_and_4_quantity_sign_and_price(row):
    quantity, price = CONTROL.trades.loc[row, ["quantity", "price"]]
    for wrong in (-quantity, quantity * 10, quantity + 1):
        found = assert_effect_is_the_whole_gap(edit("trades", row, "quantity", wrong), 3)
        assert (found["front_office"], found["control"]) == (wrong, quantity)
    assert_effect_is_the_whole_gap(edit("trades", row, "price", price * 1.02 + 0.01), 4)
    inside = edit("trades", row, "price", price + 0.009)
    assert run_checks(inside, CONTROL, SHARED, LIMITS).empty


def test_5_and_6_stale_and_wrong_close_are_reported_once():
    closes = CONTROL.closes
    for item in ("ALDER", "HB50-DEC", "FERN"):
        mine = closes[closes["item"] == item]
        moves = mine["close"].pct_change().abs()
        row, before = moves.idxmax(), mine["close"].shift()[moves.idxmax()]
        found = assert_effect_is_the_whole_gap(edit("closes", row, "close", before), 5)
        assert found["item"] == item
        wrong = closes.at[row, "close"] * 1.03
        assert_effect_is_the_whole_gap(edit("closes", row, "close", wrong), 6)


def test_7_vol():
    row = CONTROL.vols.index[CONTROL.vols["date"] == DATES[4]][0]
    vol = CONTROL.vols.at[row, "vol"]
    assert_effect_is_the_whole_gap(edit("vols", row, "vol", vol + 0.03), 7)
    assert run_checks(edit("vols", row, "vol", vol + 0.01), CONTROL, SHARED, LIMITS).empty


def test_8_dividend_missed_wrong_or_invented():
    paid = CONTROL.dividends
    other_day = paid.assign(date=DATES[1])
    assert_effect_is_the_whole_gap(replace(CONTROL, dividends=paid.iloc[:0]), 8)
    assert_effect_is_the_whole_gap(replace(CONTROL, dividends=paid.assign(per_share=0.06)), 8)
    assert_effect_is_the_whole_gap(replace(CONTROL, dividends=pd.concat([paid, other_day])), 8)


def test_9_expired_option_is_flagged_after_the_expiry_date_not_on_it():
    options = SHARED.instruments.dropna(subset="expiry")
    line = options[options["expiry"] < DATES[-1]].iloc[0]
    on_expiry = CONTROL.positions["date"] == line["expiry"]
    assert (CONTROL.positions[on_expiry]["instrument_id"] == line["instrument_id"]).any()
    next_day = DATES[list(DATES).index(line["expiry"]) + 1]
    extra = pd.DataFrame(
        {"date": [next_day], "instrument_id": line["instrument_id"], "quantity": 9}
    )
    desk = replace(CONTROL, positions=pd.concat([CONTROL.positions, extra]))
    found = assert_effect_is_the_whole_gap(desk, 9)
    assert found["severity"] != "Low"


def test_10_unsupported_pnl():
    days = explain_days(CONTROL, CONTROL, SHARED)
    reported = days[["date", "instrument_id"]].assign(pnl=days["total"])
    share = reported.index[reported["instrument_id"] == "FERN"][3]
    reported.loc[share, "pnl"] -= 80_000
    breaks = run_checks(replace(CONTROL, reported=reported), CONTROL, SHARED)
    found = breaks[breaks["item"] == "FERN"].iloc[0]
    assert (found["check"], found["severity"]) == (10, "High")
    assert found["pnl_effect"] == pytest.approx(-80_000)
    assert found["front_office"] - found["control"] == pytest.approx(-80_000)


def test_detection_does_not_need_the_answer_key(tmp_path):
    """Same breaks from files on disk, where the answer key does not exist."""
    shared, control, desk, _ = make_demo(9_101)
    for name, tables in {"shared": shared, "control": control, "desk": desk}.items():
        save(tables, tmp_path / name)
    from_files = run_checks(
        load(Records, tmp_path / "desk"), load(Records, tmp_path / "control"),
        load(Shared, tmp_path / "shared"),
    )  # fmt: skip
    pd.testing.assert_frame_equal(from_files, run_checks(desk, control, shared))
    tree = ast.parse(Path(checks.__file__).read_text(encoding="utf-8"))
    imports = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not {"pnl_control.plant", "pnl_control.demo", "pnl_control.measure"} & imports


def test_unknown_instrument_or_date_stops():
    for column, value in {"instrument_id": "NOPE", "date": pd.Timestamp("2026-11-07")}.items():
        with pytest.raises(PnlError):
            run_checks(edit("trades", 3, column, value), CONTROL, SHARED, LIMITS)


@pytest.mark.parametrize("seed", [9_102, 9_103, 9_104])
def test_the_gap_that_no_break_covers_is_only_small_differences_added_up(seed):
    """With every limit at zero, the breaks must account for the whole daily gap."""
    shared, control, desk, _ = make_demo(seed, errors=False)
    zero = dict.fromkeys(LIMITS, 0) | QUIET
    breaks = run_checks(desk, control, shared, zero)
    effects = breaks.groupby("date")["pnl_effect"].sum()

    def total(side):
        return explain_days(side, control, shared).groupby("date")["total"].sum()

    gap = total(desk) - total(control)
    left = (gap - effects.reindex(gap.index, fill_value=0)).abs()
    # A price and a vol that differ on the same option have a small joint effect, left out here
    assert left.max() < 0.03 * gap.abs().max()

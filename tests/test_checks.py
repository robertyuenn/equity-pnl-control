"""Each check on its own: one error on top of a perfect copy of the control records.

The strongest test is on the HKD effect: with a single error, the effect shown on the break must
equal the whole gap between the two sides' total value, on every day the error lasts.
"""

import ast
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest

from pnl_control import checks
from pnl_control.book import Records, Shared, accounts, explain_days, load, save
from pnl_control.checks import run_checks
from pnl_control.demo import DATES, INDEX, make_control, settle_and_count
from pnl_control.errors import PnlError
from pnl_control.plant import make_demo

SHARED, CONTROL = make_control(9_100)
QUIET = {"unexplained_hkd": 1e12}  # switch check 10 off when it is not the subject
LIMITS = checks.thresholds() | QUIET
NEW = CONTROL.trades[CONTROL.trades["action"] == "NEW"].reset_index(drop=True)
FIRST = CONTROL.positions[CONTROL.positions["date"] == DATES[0]]
START = dict(zip(FIRST["instrument_id"], FIRST["quantity"], strict=True))


def desk_with(ledger, settle_from=None):
    """A desk whose only difference is its ledger. Positions follow from it."""
    trades, positions = settle_and_count(START, ledger, SHARED, CONTROL.closes, settle_from)
    return replace(CONTROL, trades=trades, positions=positions)


def edit(name, rows, column, value):
    table = getattr(CONTROL, name).copy()
    table.loc[rows, column] = value
    return replace(CONTROL, **{name: table})


def total_value(side):
    return accounts(side, SHARED).set_index("date").sum(axis=1)  # positions plus cash


def assert_one_break_is_the_whole_gap(desk, check):
    register, history = run_checks(desk, CONTROL, SHARED, LIMITS)
    assert list(register["check"]) == [check]
    gap = (total_value(desk) - total_value(CONTROL)).iloc[1:]
    effect = history.set_index("date")["pnl_effect"].reindex(gap.index, fill_value=0)
    pd.testing.assert_series_equal(effect, gap, check_names=False, atol=1e-5)
    return register.iloc[0]


def test_perfect_copy_has_no_breaks():
    register, history = run_checks(CONTROL, CONTROL, SHARED, LIMITS)
    assert register.empty and history.empty


@pytest.mark.parametrize("row", [0, 7, 15, 24])
def test_1_and_2_trades_missing_extra_and_doubled(row):
    trade = NEW.loc[[row]]
    found = assert_one_break_is_the_whole_gap(desk_with(NEW.drop(index=row)), 1)
    assert (found["front_office"], found["control"]) == (0, trade["quantity"].item())
    assert found["first_seen"] == trade["trade_date"].item()

    extra = trade.assign(trade_id="X1", quantity=777)
    assert_one_break_is_the_whole_gap(desk_with(pd.concat([NEW, extra])), 1)
    for new_id in ("X1", trade["trade_id"].item()):
        copy = trade.assign(trade_id=new_id)
        found = assert_one_break_is_the_whole_gap(desk_with(pd.concat([NEW, copy])), 2)
        assert found["item"] == new_id


def test_genuine_twins_are_not_duplicates_even_if_one_gets_another_number():
    details = ["trade_date", "instrument_id", "quantity", "price"]
    twins = NEW[NEW.duplicated(details, keep=False)]
    assert len(twins) == 2
    renamed = NEW.copy()
    renamed.loc[twins.index[1], "trade_id"] = "X1"
    register, _ = run_checks(desk_with(renamed), CONTROL, SHARED, LIMITS)
    assert list(register["check"]) == [1, 1]  # a numbering problem, not a double booking
    third = pd.concat([NEW, twins.iloc[[0]].assign(trade_id="X1")])
    assert_one_break_is_the_whole_gap(desk_with(third), 2)


@pytest.mark.parametrize("row", [0, 7, 15, 24])
def test_3_and_4_quantity_sign_and_price(row):
    quantity, price = NEW.loc[row, ["quantity", "price"]]
    for wrong in (-quantity, quantity * 10, quantity + 1):
        ledger = NEW.copy()
        ledger.loc[row, "quantity"] = wrong
        found = assert_one_break_is_the_whole_gap(desk_with(ledger), 3)
        assert (found["front_office"], found["control"]) == (wrong, quantity)
    for change, checks_found in ((price * 0.05 + 0.01, [4]), (0.009, [])):
        ledger = NEW.copy()
        ledger.loc[row, "price"] = price + change
        register, _ = run_checks(desk_with(ledger), CONTROL, SHARED, LIMITS)
        assert list(register["check"]) == checks_found


def test_an_error_is_one_break_that_ages_and_then_closes():
    """Forgotten on its trade date, booked four business days later."""
    row = NEW.index[NEW["trade_date"] <= DATES[10]][-1]
    day = DATES.get_loc(NEW.at[row, "trade_date"])
    ledger = NEW.copy()
    ledger.loc[row, "booked"] = DATES[day + 4]
    register, history = run_checks(desk_with(ledger), CONTROL, SHARED, LIMITS)
    found = register.iloc[0]
    assert len(register) == 1 and found["check"] == 1
    assert (found["first_seen"], found["last_seen"]) == (DATES[day], DATES[day + 3])
    assert (found["age"], found["status"]) == (3, "Closed")
    assert list(history["age"]) == [0, 1, 2, 3, 4]
    assert list(history["status"]) == ["Open"] * 4 + ["Closed"]
    assert history["pnl_effect"].iloc[-1] == 0
    assert history["change"].sum() == pytest.approx(0, abs=1e-9)

    never = run_checks(desk_with(NEW.drop(index=row)), CONTROL, SHARED, LIMITS)[0].iloc[0]
    assert (never["status"], never["age"]) == ("Open", len(DATES) - 1 - day)


def test_cancel_and_rebook_closes_a_wrong_quantity():
    trade = NEW.loc[5].to_dict()
    day = DATES.get_loc(trade["trade_date"]) + 2
    wrong = trade | {"quantity": trade["quantity"] * 10}
    cancel = wrong | {"booked": DATES[day], "action": "CANCEL", "quantity": -wrong["quantity"],
                      "fee": -wrong["fee"]}  # fmt: skip
    ledger = pd.concat(
        [NEW.drop(index=5), pd.DataFrame([wrong, cancel, trade | {"booked": DATES[day]}])]
    )
    found = assert_one_break_is_the_whole_gap(desk_with(ledger), 3)
    assert (found["age"], found["status"]) == (1, "Closed")


@pytest.mark.parametrize("item", [INDEX, "HB50-DEC", "ALDER", "FERN"])
def test_5_and_6_stale_and_wrong_close_are_one_break_each(item):
    closes = CONTROL.closes
    mine = closes[closes["item"] == item]["close"]
    row = mine.pct_change().abs().idxmax()
    position = mine.index.get_loc(row)
    stale = edit("closes", row, "close", mine.iloc[position - 1])
    assert assert_one_break_is_the_whole_gap(stale, 5)["item"] == item
    three_days = mine.index[8:11]
    wrong = edit("closes", three_days, "close", (mine[three_days] * 1.03).round(2))
    assert assert_one_break_is_the_whole_gap(wrong, 6)["age"] == 2


def test_a_wrong_close_keeps_its_label_when_the_market_stands_still():
    ember = CONTROL.closes[CONTROL.closes["item"] == "EMBER"]["close"]
    still = [i for i in range(2, 20) if ember.iloc[i] == ember.iloc[i - 1]][0]
    rows = ember.index[[still - 1, still]]
    desk = edit("closes", rows, "close", round(ember[rows[0]] * 1.05, 2))
    assert assert_one_break_is_the_whole_gap(desk, 6)["age"] == 1


def test_7_vol_limit_follows_the_bid_offer_spread():
    options = CONTROL.vols[CONTROL.vols["date"] == DATES[4]]
    for row in (options["half_spread"].idxmin(), options["half_spread"].idxmax()):
        vol, half_spread = CONTROL.vols.loc[row, ["vol", "half_spread"]]
        outside = edit("vols", row, "vol", vol + 1.05 * half_spread / 100)
        assert_one_break_is_the_whole_gap(outside, 7)
        inside = edit("vols", row, "vol", vol + 0.95 * half_spread / 100)
        assert run_checks(inside, CONTROL, SHARED, LIMITS)[0].empty


def test_8_dividend_missed_late_wrong_or_invented():
    paid = CONTROL.dividends
    one = paid.iloc[1:]
    assert_one_break_is_the_whole_gap(replace(CONTROL, dividends=one), 8)
    late = paid.copy()
    late.loc[0, "booked"] = DATES[DATES.get_loc(paid.at[0, "ex_date"]) + 3]
    assert assert_one_break_is_the_whole_gap(replace(CONTROL, dividends=late), 8)["age"] == 2
    wrong = paid.assign(per_share=paid["per_share"] * [0.1, 1])
    assert_one_break_is_the_whole_gap(replace(CONTROL, dividends=wrong), 8)
    invented = paid.iloc[[0]].assign(ex_date=DATES[1], booked=DATES[1], instrument_id="ALDER")
    both = pd.concat([paid, invented])
    assert_one_break_is_the_whole_gap(replace(CONTROL, dividends=both), 8)


def test_9_expired_option_is_flagged_from_the_expiry_close():
    settled = CONTROL.trades[CONTROL.trades["action"] == "SETTLE"].iloc[0]
    late = DATES[DATES.get_loc(settled["booked"]) + 3]
    desk = desk_with(NEW, {settled["instrument_id"]: late})
    found = assert_one_break_is_the_whole_gap(desk, 9)
    assert (found["first_seen"], found["age"]) == (settled["booked"], 2)
    assert found["severity"] != "Low"


def test_10_needs_both_the_floor_and_the_share_of_gross():
    days = explain_days(CONTROL, SHARED)
    components = days[list(checks.COMPONENTS)].abs().sum(axis=1)
    limits = checks.thresholds()

    def alarms(row, amount):
        reported = days[["date", "instrument_id"]].assign(pnl=days["total"])
        reported.loc[row, "pnl"] += amount
        register, _ = run_checks(replace(CONTROL, reported=reported), CONTROL, SHARED)
        mine = register["item"] == days.at[row, "instrument_id"]
        return register[mine & (register["first_seen"] == days.at[row, "date"])]

    shares = days["kind"] == "SHARE"  # nothing is unexplained on a share by itself
    quiet, busy = components[shares].idxmin(), components[shares].idxmax()
    floor, share = limits["unexplained_hkd"], limits["unexplained_share"]
    assert share * components[busy] > floor  # so on this line the share is the higher limit
    assert alarms(quiet, -(floor - 1)).empty
    assert alarms(busy, share * components[busy] - 1).empty
    found = alarms(busy, -(share * components[busy] + 1)).iloc[0]
    assert found["pnl_effect"] == pytest.approx(-(share * components[busy] + 1))
    assert found["status"] == "Open"  # until a person signs it off


@pytest.mark.parametrize("seed", [9_102, 9_103, 9_104])
def test_the_gap_that_no_break_covers_is_only_small_differences_added_up(seed):
    """With every limit at zero, the breaks must account for the whole gap in value."""
    shared, control, desk, _ = make_demo(seed, errors=False)
    _, history = run_checks(desk, control, shared, dict.fromkeys(LIMITS, 0) | QUIET)
    sides = [accounts(side, shared).set_index("date").sum(axis=1) for side in (desk, control)]
    gap = sides[0] - sides[1]
    effects = history.groupby("date")["pnl_effect"].sum().reindex(gap.index, fill_value=0)
    # A price and a vol that differ on the same option have a small joint effect, left out here
    assert (gap - effects).abs().max() < 0.03 * gap.abs().max()


def test_detection_does_not_need_the_answer_key(tmp_path):
    """Same breaks from files on disk, where the answer key does not exist."""
    shared, control, desk, _ = make_demo(9_101)
    for name, tables in {"shared": shared, "control": control, "desk": desk}.items():
        save(tables, tmp_path / name)
    from_files = run_checks(
        load(Records, tmp_path / "desk"), load(Records, tmp_path / "control"),
        load(Shared, tmp_path / "shared"),
    )  # fmt: skip
    for table, same in zip(from_files, run_checks(desk, control, shared), strict=True):
        pd.testing.assert_frame_equal(table, same)
    tree = ast.parse(Path(checks.__file__).read_text(encoding="utf-8"))
    imports = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not {"pnl_control.plant", "pnl_control.demo", "pnl_control.measure"} & imports


def test_unknown_instrument_or_date_stops():
    for column, value in {"instrument_id": "NOPE", "booked": pd.Timestamp("2026-11-07")}.items():
        with pytest.raises(PnlError):
            run_checks(edit("trades", 3, column, value), CONTROL, SHARED, LIMITS)

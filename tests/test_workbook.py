"""The workbook is recalculated by LibreOffice here. Without LibreOffice those tests are skipped."""

import pandas as pd
import pytest
from openpyxl import load_workbook

from pnl_control.book import explain_days, roll_forward
from pnl_control.checks import run_checks
from pnl_control.demo import DATES
from pnl_control.plant import make_demo
from pnl_control.settings import thresholds
from pnl_control.workbook import (
    BREAK_SLOTS,
    compare_with_python,
    find_libreoffice,
    recalculate,
    write_workbook,
)

OFFICE = find_libreoffice()
needs_libreoffice = pytest.mark.skipif(OFFICE is None, reason="LibreOffice is not installed")
SHEETS = ["Daily report", "P&L explain", "Breaks", "Positions", "Market data", "Notes"]


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    shared, control, desk, _ = make_demo(9_300)
    register, history = run_checks(desk, control, shared)
    path = tmp_path_factory.mktemp("book") / "report.xlsx"
    write_workbook(path, shared, control, desk, register, history, "test")
    return path, shared, control, desk, register, history


def recalculated(path, target, day=None):
    """Choose a date as a user would (None keeps the opening date), then work out the formulas."""
    book = load_workbook(path)
    if day is not None:
        book["Daily report"]["B3"] = DATES[day].to_pydatetime()
    book.save(target)
    target.write_bytes(recalculate(target, OFFICE))
    return load_workbook(target, data_only=True)


def test_sheets_and_live_formulas(made):
    book = load_workbook(made[0])
    assert book.sheetnames == SHEETS
    for row in book["P&L explain"].iter_rows(min_row=5, min_col=5, max_col=19, values_only=True):
        assert all(str(value).startswith("=") for value in row)
    daily = book["Daily report"]
    assert daily.page_setup.fitToWidth == daily.page_setup.fitToHeight == 1
    notes = " ".join(str(cell.value) for cell in book["Notes"]["A"])
    assert "Live formulas" in notes and "Values from Python" in notes


def test_commentary_and_sign_offs_are_left_blank(made):
    book, register = load_workbook(made[0]), made[4]
    daily, breaks = book["Daily report"], book["Breaks"]
    heading = 40 + BREAK_SLOTS + 3
    assert "for the reviewer to write" in daily.cell(heading, 1).value
    assert daily.cell(heading + 1, 1).value is None
    assert all(daily.cell(row, 9).value is None for row in range(41, 41 + BREAK_SLOTS))
    assert [breaks.cell(4, column).value for column in (16, 17)] == [
        "Signed off by",
        "Sign-off date",
    ]
    rows = range(5, 5 + len(register))
    assert all(breaks.cell(row, column).value is None for row in rows for column in (16, 17))


@needs_libreoffice
@pytest.mark.parametrize("day", [None, 1, 6, 14, 19])
def test_recalculated_workbook_agrees_with_python(made, tmp_path, day):
    path, shared, control, desk, register, history = made
    target = tmp_path / "chosen.xlsx"
    daily = recalculated(path, target, day)["Daily report"]
    result = compare_with_python(target, shared, control, desk)
    assert result["errors"] == [] and result["totals_agree"]
    assert result["largest_gap"] < 0.001

    date = pd.Timestamp(daily["B3"].value)
    for column, side in (("B", desk), ("C", control)):
        days = explain_days(side, shared)
        days = days[days["date"] == date]
        rolled = roll_forward(side, shared).set_index("date").loc[date]
        assert daily[f"{column}6"].value == pytest.approx(days["total"].sum(), abs=0.001)
        assert daily[f"{column}19"].value == pytest.approx(days["unexplained"].sum(), abs=0.001)
        assert daily[f"{column}37"].value == pytest.approx(rolled["difference"], abs=0.51)

    today = history[history["date"] == date]
    assert len(today) <= BREAK_SLOTS
    lines = [daily.cell(row, 1).value for row in range(41, 41 + BREAK_SLOTS)]
    shown = [line.split()[0] for line in lines if line]
    assert sorted(shown) == sorted(today["break_id"])
    ages = dict(zip(today["break_id"], today["age"], strict=True))
    assert [daily.cell(41 + i, 6).value for i in range(len(shown))] == [ages[b] for b in shown]
    changes = today.loc[today["check"] < 10, "change"].sum()
    assert daily["D7"].value == pytest.approx(changes, abs=0.001)


@needs_libreoffice
def test_a_month_without_errors_or_breaks_still_makes_a_workbook(tmp_path):
    shared, control, _, _ = make_demo(9_301, errors=False)
    register, history = run_checks(
        control, control, shared, thresholds() | {"unexplained_hkd": 1e12}
    )
    assert register.empty and history.empty
    path = tmp_path / "clean.xlsx"
    write_workbook(path, shared, control, control, register, history, "test")
    daily = recalculated(path, path)["Daily report"]
    assert compare_with_python(path, shared, control, control)["totals_agree"]
    assert daily["D6"].value == 0 and daily["A41"].value in (None, "")

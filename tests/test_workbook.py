"""The workbook is recalculated by LibreOffice here. Without LibreOffice those tests are skipped."""

import pandas as pd
import pytest
from openpyxl import load_workbook

from pnl_control.book import explain_days, roll_forward
from pnl_control.checks import run_checks
from pnl_control.demo import DATES, report_pnl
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
    for row in book["P&L explain"].iter_rows(min_row=5, min_col=5, max_col=20, values_only=True):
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
    changes = today.loc[today["check"] != 10, "change"].sum()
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


@needs_libreoffice
def test_rounding_is_a_dash_but_a_real_cent_is_not_hidden(tmp_path):
    """The desk differs only by rounding to the cent, except one line where a cent was added."""
    shared, control, _, _ = make_demo(9_302, errors=False)
    desk = report_pnl(control, shared)
    row = desk.reported.index[desk.reported["date"] == DATES[5]][0]
    desk.reported.loc[row, "pnl"] += 0.01
    register, history = run_checks(desk, control, shared)
    path = tmp_path / "cent.xlsx"
    write_workbook(path, shared, control, desk, register, history, "test")
    for day, expected in ((5, 0.01), (6, 0)):
        daily = recalculated(path, tmp_path / "day.xlsx", day)["Daily report"]
        assert daily["B28"].value == pytest.approx(expected, abs=0.0051)
        assert (daily["B28"].value == 0) == (expected == 0)
        assert daily["B38"].value == "Yes"


def test_trade_amounts_are_in_hkd(made):
    """Contracts count with their multiplier, in the amount and in the formula that uses it."""
    sheet = load_workbook(made[0])["Positions"]
    assert sheet["Y4"].value == "Quantity x price x multiplier (HKD)"
    rows = list(sheet.iter_rows(min_row=5, min_col=15, max_col=25, values_only=True))
    rows = [row for row in rows if row[0]]
    assert {row[9] for row in rows if row[5].startswith("HB50")} == {50}
    assert {row[9] for row in rows if not row[5].startswith("HB50")} == {1}
    assert all(row[10] == f"=U{i}*V{i}*X{i}" for i, row in enumerate(rows, 5))


def test_a_wrong_date_is_refused_by_the_list(made):
    (rule,) = load_workbook(made[0])["Daily report"].data_validations.dataValidation
    assert str(rule.sqref) == "B3"
    assert rule.showErrorMessage and rule.errorStyle in (None, "stop")


@needs_libreoffice
def test_a_pasted_wrong_date_gives_a_warning(made, tmp_path):
    book = load_workbook(made[0])
    book["Daily report"]["B3"] = pd.Timestamp("2026-11-15").to_pydatetime()  # a Sunday
    path = tmp_path / "sunday.xlsx"
    book.save(path)
    path.write_bytes(recalculate(path, OFFICE))
    sheet = load_workbook(path, data_only=True)["Daily report"]
    assert "NOT A REPORT DATE" in sheet["C3"].value
    assert sheet["B38"].value == "NO: CHECK"
    good = recalculated(made[0], tmp_path / "good.xlsx")["Daily report"]
    assert not good["C3"].value

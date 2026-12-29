"""The workbook is recalculated by LibreOffice here. Without LibreOffice those tests are skipped."""

import pandas as pd
import pytest
from openpyxl import load_workbook

from pnl_control.book import explain_days
from pnl_control.checks import run_checks
from pnl_control.demo import DATES
from pnl_control.plant import make_demo
from pnl_control.settings import thresholds
from pnl_control.workbook import (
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
    breaks = run_checks(desk, control, shared)
    path = tmp_path_factory.mktemp("book") / "report.xlsx"
    write_workbook(path, shared, control, desk, breaks, "test")
    return path, shared, control, desk, breaks


def test_sheets_formulas_and_blank_commentary(made):
    book = load_workbook(made[0])
    assert book.sheetnames == SHEETS
    for row in book["P&L explain"].iter_rows(min_row=5, min_col=5, max_col=16, values_only=True):
        assert all(str(value).startswith("=") for value in row)
    daily = book["Daily report"]
    assert daily["A44"].value is None and "reviewer to write" in daily["A43"].value
    assert daily.page_setup.fitToWidth == daily.page_setup.fitToHeight == 1


def test_a_month_without_errors_still_makes_a_workbook(tmp_path):
    shared, control, _, _ = make_demo(9_301, errors=False)
    none = run_checks(control, control, shared, thresholds() | {"unexplained_hkd": 1e12})
    assert none.empty
    write_workbook(tmp_path / "clean.xlsx", shared, control, control, none, "test")


@needs_libreoffice
@pytest.mark.parametrize("day", [None, 6, 14])
def test_recalculated_workbook_agrees_with_python(made, tmp_path, day):
    """None keeps the date the report opens on; the others are chosen as a user would."""
    path, shared, control, desk, breaks = made
    book = load_workbook(path)
    if day is not None:
        book["Daily report"]["B3"] = DATES[day].to_pydatetime()
    chosen = tmp_path / "chosen.xlsx"
    book.save(chosen)
    chosen.write_bytes(recalculate(chosen, OFFICE))

    result = compare_with_python(chosen, shared, control, desk)
    assert result["errors"] == [] and result["totals_agree"]
    assert result["largest_gap"] < 0.001

    daily = load_workbook(chosen, data_only=True)["Daily report"]
    date = pd.Timestamp(daily["B3"].value)
    for column, side in (("B", desk), ("C", control)):
        days = explain_days(side, control, shared)
        days = days[days["date"] == date]
        assert daily[f"{column}6"].value == pytest.approx(days["total"].sum(), abs=0.001)
        assert daily[f"{column}19"].value == pytest.approx(days["unexplained"].sum(), abs=0.001)
    today = breaks[breaks["date"] == date]
    shown = [daily.cell(row, 2).value for row in range(33, 41)]
    assert [x for x in shown if x] == list(today["item"])[:8]
    effects = today.loc[today["check"] < 10, "pnl_effect"].sum()
    assert daily["D7"].value == pytest.approx(effects, abs=0.001)

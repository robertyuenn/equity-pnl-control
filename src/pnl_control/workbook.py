"""Writes the Excel workbook. Totals, P&L explain and roll-forward are live formulas.

Python supplies the inputs (records, option values, Greeks, breaks). Excel does the arithmetic,
and compare_with_python() checks that both reach the same answer.
"""

import shutil
import subprocess
import tempfile
from pathlib import Path

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as letter
from openpyxl.worksheet.datavalidation import DataValidation

from pnl_control.book import Records, Shared, accounts, explain_days
from pnl_control.errors import PnlError
from pnl_control.pnl import COMPONENTS, OPTION_KINDS
from pnl_control.settings import load_settings

HALF_CENT = 0.0051  # up to half a cent is rounding; the last digit leaves room for binary noise
MONEY = f"[>{HALF_CENT}]#,##0;[<-{HALF_CENT}](#,##0);-"  # a dash for zero and for rounding
WHOLE = "#,##0;-#,##0;0"
PRICE, UNIT, PERCENT, DATE = "#,##0.00", "#,##0.0000", "0.00%", "yyyy-mm-dd"
INPUT, FORMULA, LINK = "0000FF", "000000", "006100"  # blue, black, green text
HEAD, YELLOW = PatternFill("solid", fgColor="1F3864"), PatternFill("solid", fgColor="FFFF99")
THIN = Side(style="thin", color="BFBFBF")
BREAK_SLOTS = 16  # lines for breaks on the Daily report
TOP = 4  # header row of every table; data start on the next row
COMPONENT_LABELS = {
    "delta": "Delta: the price moved", "gamma": "Gamma: delta itself moved",
    "vega": "Vega: the vol moved", "theta": "Theta: days passed",
    "rho": "Rho: the interest rate moved", "new_trades": "New trades: trade price to close",
    "dividends": "Dividends", "fees": "Fees",
}  # fmt: skip


def write_workbook(
    path: Path,
    shared: Shared,
    control: Records,
    desk: Records,
    register: pd.DataFrame,
    history: pd.DataFrame,
    source: str,
) -> None:
    """Write all six sheets. The Daily report opens on the day with the most new breaks."""
    book = Workbook()
    names = ["Daily report", "P&L explain", "Breaks", "Positions", "Market data", "Notes"]
    daily, explain, found, positions, market, notes = (
        book.active if i == 0 else book.create_sheet() for i in range(len(names))
    )
    for sheet, name in zip(book, names, strict=True):
        sheet.title = name
        sheet.sheet_view.showGridLines = False

    sides = {"Front office": desk, "Control": control}
    days = pd.concat([explain_days(side, shared).assign(side=name) for name, side in sides.items()])
    days = days.sort_values(["date", "instrument_id", "side"], ignore_index=True)
    _positions_sheet(positions, shared, sides, days)
    _explain_sheet(explain, days)
    _breaks_sheet(found, register, history)
    _market_sheet(market, shared, control, desk)
    _notes_sheet(notes, source)
    start = register["first_seen"].mode().max() if len(register) else days["date"].max()
    _daily_sheet(daily, start, len(shared.rates))
    book.calculation.fullCalcOnLoad = True
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)


# ---------- small helpers ----------


def _put(sheet, row, column, value, number_format=None, color=None, bold=False, fill=None):
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        value = None
    elif isinstance(value, pd.Timestamp):
        value, number_format = value.to_pydatetime(), number_format or DATE
    cell = sheet.cell(row, column, value)
    if color is None:
        is_formula = isinstance(value, str) and value.startswith("=")
        color = FORMULA if is_formula or isinstance(value, str) else INPUT
    cell.font = Font(name="Arial", size=10, bold=bold, color=color)
    if number_format:
        cell.number_format = number_format
    if number_format == DATE:
        cell.alignment = Alignment(horizontal="center")
    if fill:
        cell.fill = fill
    return cell


def _title(sheet, title, subtitle):
    _put(sheet, 1, 1, title, bold=True).font = Font(name="Arial", size=14, bold=True)
    _put(sheet, 2, 1, subtitle, color="595959")


def _header(sheet, row, column, labels, widths=None):
    for i, label in enumerate(labels):
        cell = _put(sheet, row, column + i, label, color="FFFFFF", bold=True, fill=HEAD)
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        if widths:
            sheet.column_dimensions[letter(column + i)].width = widths[i]


def _table(sheet, column, spec, rows):
    """spec: list of (header, width, number format). rows: lists of values or formulas."""
    _header(sheet, TOP, column, [s[0] for s in spec], [s[1] for s in spec])
    sheet.row_dimensions[TOP].height = 54  # room for four lines of text
    for r, row in enumerate(rows, TOP + 1):
        for i, (value, (_, _, number_format)) in enumerate(zip(row, spec, strict=True)):
            _put(sheet, r, column + i, value, number_format)


def _print_setup(sheet, landscape=True, one_page=False, area=None, repeat=None):
    sheet.page_setup.orientation = "landscape" if landscape else "portrait"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 1 if one_page else 0
    sheet.page_margins.left = sheet.page_margins.right = 0.4
    sheet.page_margins.top = sheet.page_margins.bottom = 0.5
    sheet.oddFooter.center.text = "&A, page &P of &N"
    if area:
        sheet.print_area = area
    if repeat:
        sheet.print_title_rows = repeat


# ---------- one function per sheet ----------


def _positions_sheet(sheet, shared, sides, days):
    _title(sheet, "Positions and trades",
           "Left: positions at each close. Right: every booking on each side. Bought is positive, "
           "sold is negative. Options and futures are counted in contracts.")  # fmt: skip
    facts = shared.instruments.set_index("instrument_id")
    multiplier = facts["multiplier"]
    trades = pd.concat([side.trades.assign(side=name) for name, side in sides.items()])
    trades = trades.sort_values(["booked", "trade_id", "side"], kind="stable")
    trade_spec = [
        ("Side", 13, None), ("Trade", 24, None), ("Action", 10, None), ("Trade date", 12, DATE),
        ("Booked", 12, DATE), ("Instrument", 20, None), ("Quantity", 11, WHOLE),
        ("Price (HKD or points)", 13, UNIT), ("Fee (HKD)", 10, PRICE), ("Multiplier", 10, WHOLE),
        ("Quantity x price x multiplier (HKD)", 17, "#,##0.00;-#,##0.00"),
    ]  # fmt: skip
    rows = [
        [t.side, t.trade_id, t.action, t.trade_date, t.booked, t.instrument_id, t.quantity,
         t.price, t.fee, multiplier[t.instrument_id], f"=U{r}*V{r}*X{r}"]
        for r, t in enumerate(trades.itertuples(), TOP + 1)
    ]  # fmt: skip
    _table(sheet, 15, trade_spec, rows)  # columns O to Y

    keys = ["date", "instrument_id"]
    desk, true = (
        days[days["side"] == name].set_index(keys)[["quantity", "closing_quantity", "close_value"]]
        for name in sides
    )
    both = true.join(desk, how="outer", suffixes=("", "_desk")).fillna(0).reset_index()
    spec = [
        ("Date", 12, DATE), ("Instrument", 20, None), ("Kind", 9, None), ("Expiry", 12, DATE),
        ("Previous close, control", 12, WHOLE), ("Booked today, control", 11, WHOLE),
        ("This close, control", 12, WHOLE), ("Previous + booked - close (must be 0)", 14, WHOLE),
        ("This close, front office", 12, WHOLE), ("Front office less control", 12, WHOLE),
        ("Multiplier", 10, WHOLE), ("Value per unit, control", 13, UNIT),
        ("Control position (HKD)", 16, MONEY),
    ]  # fmt: skip
    rows = []
    for r, p in enumerate(both.itertuples(), TOP + 1):
        line = facts.loc[p.instrument_id]
        booked = f'=SUMIFS($U:$U,$O:$O,"Control",$S:$S,A{r},$T:$T,B{r})'
        rows.append(
            [p.date, p.instrument_id, line["kind"], line["expiry"], p.quantity, booked,
             p.closing_quantity, f"=E{r}+F{r}-G{r}", p.closing_quantity_desk, f"=I{r}-G{r}",
             line["multiplier"], p.close_value, f"=G{r}*K{r}*L{r}"]
        )  # fmt: skip
    _table(sheet, 1, spec, rows)
    sheet.freeze_panes = "C5"
    sheet.column_dimensions["N"].width = 3
    _print_setup(sheet, repeat=f"1:{TOP}")


def _explain_sheet(sheet, days):
    """Results on the left are formulas. The inputs they use are on the right."""
    _title(sheet, "P&L explain, line by line (HKD)",
           "Results are live formulas using the inputs on the right. Greeks are those at the "
           "previous close. Unexplained = reported P&L less the eight components.")  # fmt: skip
    results = [
        ("Date", 12, DATE), ("Side", 13, None), ("Instrument", 20, None), ("Kind", 9, None),
        *[(n.replace("_", " ").capitalize(), 11, MONEY) for n in COMPONENTS],
        ("Unexplained", 12, MONEY), ("Reported P&L", 13, MONEY),
        ("P&L from this side's own data", 14, MONEY),
        ("Price change on opening position", 14, MONEY),
        ("Position value, previous close", 14, MONEY), ("Position value, today", 14, MONEY),
        ("Cash in or out today", 14, MONEY),
        ("Reported, but not in own data", 14, MONEY),
    ]  # fmt: skip
    inputs = {
        "reported": ("Reported by the desk", 13, MONEY),
        "qty": ("Quantity, previous close", 11, WHOLE),
        "qty1": ("Quantity, today", 11, WHOLE),
        "mult": ("Multiplier", 10, WHOLE),
        "s0": ("Price, previous close", 11, PRICE),
        "s1": ("Price, today", 11, PRICE),
        "v0": ("Unit value, previous close", 12, UNIT),
        "v1": ("Unit value, today", 12, UNIT),
        "days": ("Calendar days passed", 10, "0"),
        "vol0": ("Vol, previous close", 10, PERCENT),
        "vol1": ("Vol, today", 10, PERCENT),
        "r0": ("Rate, previous close", 10, "0.000%"),
        "r1": ("Rate, today", 10, "0.000%"),
        "delta": ("Delta per 1", 10, "0.0000"),
        "gamma": ("Gamma per 1", 10, "0.000000"),
        "vega": ("Vega per vol point", 10, "0.0000"),
        "theta": ("Theta per calendar day", 10, "0.0000"),
        "rho": ("Rho per basis point", 10, "0.00000"),
        "tq": ("Booked quantity", 11, WHOLE),
        "tc": ("Booked quantity x price x multiplier (HKD)", 17, "#,##0.00;-#,##0.00"),
        "entitled": ("Shares earning a dividend", 11, WHOLE),
        "div": ("Dividend per share", 10, PRICE),
    }
    first = len(results) + 2  # one empty column between results and inputs
    result_rows, input_rows = [], []
    for r, d in enumerate(days.itertuples(), TOP + 1):
        c = {name: f"{letter(first + i)}{r}" for i, name in enumerate(inputs)}
        size, move = f"{c['qty']}*{c['mult']}", f"({c['s1']}-{c['s0']})"

        def booked(column, r=r):
            """Today's bookings on this side in this instrument, from the Positions sheet."""
            p = "Positions!$"
            return (f"SUMIFS({p}{column}:${column},{p}O:$O,$B{r},{p}S:$S,$A{r},"
                    f"{p}T:$T,$C{r})")  # fmt: skip

        option, front = d.kind in OPTION_KINDS, d.side == "Front office"
        input_rows.append(
            [d.total if front else None, d.quantity, d.closing_quantity, d.multiplier, d.open_spot,
             d.close_spot, d.open_value, d.close_value,
             d.open_days - d.close_days if option else None, d.open_vol, d.close_vol, d.open_rate,
             d.close_rate, d.unit_delta, d.unit_gamma, d.unit_vega, d.unit_theta, d.unit_rho,
             "=" + booked("U"), "=" + booked("Y"), d.entitled, d.dividend_per_share]
        )  # fmt: skip
        future = d.kind == "FUTURE"  # settled in cash every day, so its position value is zero
        result_rows.append(
            [d.date, d.side, d.instrument_id, d.kind,
             f"={size}*{c['delta']}*{move}",
             f"={size}*{c['gamma']}*{move}^2/2",
             f"=IF(OR({c['vol0']}=\"\",{c['vol1']}=\"\"),0,"
             f"{size}*{c['vega']}*({c['vol1']}-{c['vol0']})*100)",
             f"={size}*{c['theta']}*{c['days']}",
             f"={size}*{c['rho']}*({c['r1']}-{c['r0']})*10000",
             f"={c['mult']}*{c['tq']}*{c['v1']}-{c['tc']}",
             f"={c['entitled']}*{c['div']}",
             "=-" + booked("W"),
             f"=N{r}-SUM(E{r}:L{r})",
             f"={c['reported']}" if front else f"=O{r}",
             f"=P{r}+J{r}+K{r}+L{r}",
             f"={size}*({c['v1']}-{c['v0']})",
             "=0" if future else f"={size}*{c['v0']}",
             "=0" if future else f"={c['qty1']}*{c['mult']}*{c['v1']}",
             f"=P{r}+J{r}+K{r}+L{r}" if future else f"=K{r}+L{r}-{c['tc']}",
             f"=N{r}-O{r}"]
        )  # fmt: skip
    _table(sheet, 1, results, result_rows)
    _table(sheet, first, list(inputs.values()), input_rows)
    for column, label in (
        (5, "RESULTS (HKD, live formulas)"),
        (first, "INPUTS (blue: values from Python, including unit values and Greeks)"),
    ):
        _put(sheet, TOP - 1, column, label, bold=True)
    sheet.column_dimensions[letter(first - 1)].width = 3
    sheet.freeze_panes = "E5"
    last = TOP + len(days)
    sheet.auto_filter.ref = f"A{TOP}:{letter(len(results))}{last}"
    _print_setup(sheet, repeat=f"1:{TOP}", area=f"A1:{letter(len(results))}{last}")


def _breaks_sheet(sheet, register, history):
    _title(sheet, "Breaks: differences to follow up",
           "One row per break. HKD effect: positive means the desk shows too much, negative too "
           "little. Age is in business days. Yellow sign-off cells are for a person.")  # fmt: skip
    value_formats = {4: UNIT, 5: PRICE, 6: PRICE, 7: PERCENT, 8: PRICE}
    spec = [
        ("ID", 7, None), ("Check", 30, None), ("Item", 19, None), ("Instrument", 19, None),
        ("First seen", 12, DATE), ("Last day open", 12, DATE), ("Status", 9, None),
        ("Age", 6, "0"), ("Front office", 12, None), ("Control", 12, None), ("Unit", 14, None),
        ("HKD effect, last day open", 13, MONEY), ("Largest HKD effect", 13, MONEY),
        ("Severity", 10, None), ("Suggested next step", 46, None), ("Signed off by", 14, None),
        ("Sign-off date", 12, DATE), ("Check no.", 8, "0"),
    ]  # fmt: skip
    rows = [
        [b.break_id, b.check_name, b.item, b.instrument_id, b.first_seen, b.last_seen, b.status,
         b.age, b.front_office, b.control, b.unit, b.pnl_effect, b.largest_effect, b.severity,
         b.next_step, None, None, b.check]
        for b in register.itertuples()
    ]  # fmt: skip
    _table(sheet, 1, spec, rows)
    for r, check in enumerate(register["check"], TOP + 1):
        for column in range(1, len(spec) + 1):
            middle = column in (1, 5, 6, 7, 8, 11, 14, 18)
            sheet.cell(r, column).alignment = Alignment(
                wrap_text=column == 15, vertical="top", horizontal="center" if middle else None
            )
        for column in (9, 10):
            sheet.cell(r, column).number_format = value_formats.get(check, WHOLE)
        for column in (16, 17):
            sheet.cell(r, column).fill = YELLOW
            sheet.cell(r, column).border = Border(bottom=THIN)
    last = TOP + max(len(register), 1)
    _severity_colors(sheet, f"N{TOP + 1}:N{last}")

    # The same breaks day by day. The Daily report looks up its list here.
    order = history["severity"].map({"High": 0, "Medium": 1, "Low": 2, "": 3})
    history = history.assign(order=order, size=-history["pnl_effect"].abs())
    history = history.sort_values(["date", "order", "size", "break_id"], ignore_index=True)
    day_spec = [
        ("Date", 12, DATE), ("ID", 7, None), ("Check no.", 8, "0"), ("Age", 6, "0"),
        ("Front office", 12, None), ("Control", 12, None), ("HKD effect", 13, MONEY),
        ("Change in effect today", 13, MONEY), ("Severity", 10, None), ("Status", 9, None),
        ("Key: date x 100 + place in the day", 16, "0"),
    ]  # fmt: skip
    rows = [
        [h.date, h.break_id, h.check, h.age, h.front_office, h.control, h.pnl_effect, h.change,
         h.severity, h.status, f"=T{r}*100+COUNTIF(T${TOP + 1}:T{r},T{r})"]
        for r, h in enumerate(history.itertuples(), TOP + 1)
    ]  # fmt: skip
    _put(sheet, TOP - 1, 20, "DAY BY DAY (feeds the Daily report)", bold=True)
    _table(sheet, 20, day_spec, rows)  # columns T to AD
    for r, check in enumerate(history["check"], TOP + 1):
        for column in (24, 25):
            sheet.cell(r, column).number_format = value_formats.get(check, WHOLE)
    sheet.column_dimensions["S"].width = 3
    sheet.auto_filter.ref = f"A{TOP}:R{last}"
    sheet.freeze_panes = "C5"
    _print_setup(sheet, area=f"A1:R{last}", repeat=f"1:{TOP}")


def _severity_colors(sheet, cells):
    for word, color in (("High", "F8CBAD"), ("Medium", "FFE699")):
        fill = PatternFill("solid", bgColor=color)
        sheet.conditional_formatting.add(cells, CellIsRule("equal", [f'"{word}"'], fill=fill))


def _market_sheet(sheet, shared, control, desk):
    _title(
        sheet,
        "Market data on both sides",
        "The control side is the independent source. Differences are live formulas.",
    )

    def pair(name, keys, value):
        return getattr(control, name).merge(
            getattr(desk, name)[[*keys, *value]], on=keys, how="outer", suffixes=("", "_desk")
        )

    closes = pair("closes", ["date", "item"], ["close"])
    vols = pair("vols", ["date", "instrument_id"], ["vol"])
    paid = pair("dividends", ["ex_date", "instrument_id"], ["per_share", "booked"])
    rows = [[c.date, c.item, c.close, c.close_desk, f"=D{r}/C{r}-1"]
            for r, c in enumerate(closes.itertuples(), TOP + 1)]  # fmt: skip
    spec = [("Date", 12, DATE), ("Close of", 12, None), ("Control", 11, PRICE),
            ("Front office", 11, PRICE), ("Difference", 11, "0.00%;-0.00%;-")]  # fmt: skip
    _table(sheet, 1, spec, rows)
    rows = [[v.date, v.instrument_id, v.vol, v.vol_desk, f"=(J{r}-I{r})*100", v.half_spread]
            for r, v in enumerate(vols.itertuples(), TOP + 1)]  # fmt: skip
    spec = [("Date", 12, DATE), ("Vol of", 20, None), ("Control vol", 10, PERCENT),
            ("Front office vol", 10, PERCENT), ("Difference (vol points)", 11, "0.00;-0.00;-"),
            ("Bid/offer half-spread (vol points)", 13, "0.00")]  # fmt: skip
    _table(sheet, 7, spec, rows)
    spec = [("Date", 12, DATE), ("Interest rate, both sides", 11, "0.000%"),
            ("Index dividend yield, both sides", 12, "0.00%")]  # fmt: skip
    rates = shared.rates[["date", "rate", "dividend_yield"]]
    _table(sheet, 14, spec, [list(row) for row in rates.itertuples(index=False)])
    spec = [("Ex-date", 12, DATE), ("Dividend of", 12, None), ("HKD per share, control", 11, PRICE),
            ("HKD per share, front office", 11, PRICE),
            ("Booked by front office", 12, DATE)]  # fmt: skip
    rows = [[d.ex_date, d.instrument_id, *(0 if pd.isna(x) else x
             for x in (d.per_share, d.per_share_desk)), d.booked_desk]
            for d in paid.itertuples()]  # fmt: skip
    _table(sheet, 18, spec, rows)
    for column in "FMQ":
        sheet.column_dimensions[column].width = 3
    sheet.freeze_panes = "A5"
    _print_setup(sheet, repeat=f"1:{TOP}")


def _notes_sheet(sheet, source):
    _title(sheet, "Notes", "How to read this workbook, the thresholds used, and its limits.")
    paragraphs = [
        ("Source", source),
        ("Data", "All companies, prices and trades are invented by a random number generator. "
                 "Personal learning project, built with AI assistance."),
        ("Two sides", "Front office is what the desk reports. Control is the independent record. "
                      "Each side opens every day with its own previous close."),
        ("Live formulas", "Black numbers are live Excel formulas: every P&L component, "
                          "unexplained, totals, position values, cash, roll-forward, differences "
                          "and the whole Daily report."),
        ("Values from Python", "Blue numbers are pasted values: records, prices, vols, rates, unit "
                               "values of options, Greeks, and the breaks with their HKD effect. "
                               "Changing a price or a vol here does not reprice an option."),
        ("Signs", "Gains are positive. Losses are negative, shown in brackets. Bought or long is "
                  "positive, sold or short is negative."),
        ("Daily P&L", "Price change on opening positions + new bookings (trade price to close) + "
                      "dividends + futures variation - fees."),
        ("P&L explain", "Delta, gamma, vega, theta and rho at the previous close, times what "
                        "actually moved. What is left is shown as unexplained and never spread."),
        ("Units", "Delta and gamma per index point or HKD 1; vega per 1 vol point (25% to 26%); "
                  "theta per calendar day; rho per 1 basis point (0.01%). All per unit, before the "
                  "multiplier."),
        ("Roll-forward", "Opening positions + opening cash + daily P&L must equal closing "
                         "positions + closing cash. Cash starts at zero on the first day. Futures "
                         "are settled in cash daily, so their position value is zero."),
        ("Breaks", "HKD effect of checks 1 to 9: how far the break moves the desk's total value "
                   "from the truth at that close. Check 10: that day's unexplained P&L. Check "
                   "11: the part that does not roll forward. Both stay open until signed off."),
        ("Checks 10 and 11", "One amount can raise both. Check 10 then says 'see' and the ID of "
                             "check 11: follow up that one first. It is one amount, not two. "
                             "Their 'Control' column is what the desk's own data support."),
        ("Rounding", "The desk rounds its P&L to the cent on each line. Up to half a cent on a "
                     "line is shown as a dash. 0 or (0) is a real amount below 50 cents."),
        ("Yellow cells", "For a person: the report date, the commentary and the sign-offs."),
        ("Left out", "Stamp duty, stock borrow, funding cost, American options, splits and rights "
                     "issues, settlement timing, flash versus official P&L, step revaluation, "
                     "FX, bid/offer reserves, VaR. Holidays are ignored."),
    ]  # fmt: skip
    for r, (label, text) in enumerate(paragraphs, TOP):
        _put(sheet, r, 1, label, bold=True).alignment = Alignment(vertical="top")
        sheet.merge_cells(start_row=r, start_column=2, end_row=r, end_column=4)
        _put(sheet, r, 2, text).alignment = Alignment(wrap_text=True, vertical="top")
        sheet.row_dimensions[r].height = 28
    row = TOP + len(paragraphs) + 1
    _put(sheet, row, 1, "Thresholds: proposed, not yet confirmed", bold=True)
    _header(sheet, row + 1, 1, ["Setting", "Value", "Unit", "Reason"], [24, 12, 34, 80])
    for r, (name, s) in enumerate(load_settings().items(), row + 2):
        _put(sheet, r, 1, name)
        _put(sheet, r, 2, s["value"], "#,##0.####")
        _put(sheet, r, 3, s["unit"])
        _put(sheet, r, 4, s["reason"]).alignment = Alignment(wrap_text=True, vertical="top")
    _print_setup(sheet, one_page=True)


def _daily_sheet(sheet, start, date_count):
    """One printable page. Every number follows the date in B3."""
    _title(
        sheet, "Daily P&L control report", "Synthetic data. All amounts in HKD; losses in brackets."
    )
    for column, width in zip("ABCDEFGHI", (40, 20, 16, 16, 14, 7, 10, 9, 22), strict=True):
        sheet.column_dimensions[column].width = width
    _put(sheet, 3, 1, "Report date (choose from the list)", bold=True)
    _put(sheet, 3, 2, start, DATE, bold=True, fill=YELLOW)
    dates = f"'Market data'!$N${TOP + 2}:$N${TOP + date_count}"
    choices = DataValidation("list", formula1=dates, allow_blank=False, showErrorMessage=True)
    choices.errorTitle, choices.error = "Not a report date", "Choose a date from the list."
    sheet.add_data_validation(choices)
    choices.add("B3")
    # A pasted date gets past the list. An empty report must not look like a day without breaks.
    warning = f'=IF(COUNTIF({dates},$B$3)=0,"NOT A REPORT DATE: choose from the list","")'
    _put(sheet, 3, 3, warning, bold=True, color="C00000")
    x, sides = "'P&L explain'!", ("Front office", "Control")

    def total(column, side, extra="", when="$B$3"):
        return f'SUMIFS({x}{column}:{column},{x}$A:$A,{when},{x}$B:$B,"{side}"{extra})'

    def line(row, label, formulas, bold=False, difference=True):
        """Front office, control and, where it helps, the difference."""
        _put(sheet, row, 1, label, bold=bold)
        for column, formula in enumerate(formulas, 2):
            _put(sheet, row, column, "=" + formula, MONEY, bold=bold)
        if difference:
            _put(sheet, row, 4, f"=B{row}-C{row}", MONEY, bold=bold)

    def both(column, **options):
        return [total(column, side, **options) for side in sides]

    def rule(row, last="D"):
        for cell in sheet[f"B{row}:{last}{row}"][0]:
            cell.border = Border(top=THIN)

    heads = ["Front office", "Control", "Difference"]
    _header(sheet, 5, 1, ["1. Result of the day", *heads])
    line(6, "Reported P&L", both("$N"), bold=True)
    _put(sheet, 7, 1, "   of which breaks appearing, moving or closing (all but check 10)")
    change = 'SUMIFS(Breaks!$AA:$AA,Breaks!$T:$T,$B$3,Breaks!$V:$V,"<>10")'
    _put(sheet, 7, 4, f"={change}", MONEY)
    _put(sheet, 8, 1, "   of which everything else")
    _put(sheet, 8, 4, "=D6-D7", MONEY)

    _header(sheet, 10, 1, ["2. P&L explain", *heads])
    for r, name in enumerate(COMPONENTS, 11):
        line(r, COMPONENT_LABELS[name], both(f"${letter(5 + list(COMPONENTS).index(name))}"))
    line(19, "Unexplained", both("$M"), bold=True)
    line(20, "Total P&L", ["SUM(B11:B19)", "SUM(C11:C19)"], bold=True)
    rule(20)

    kind = f",{x}$D:$D"
    _header(sheet, 22, 1, ["3. P&L by source", *heads])
    line(23, "Price change, shares and options", both("$P", extra=f'{kind},"<>FUTURE"'))
    line(24, "Futures variation", both("$P", extra=f'{kind},"FUTURE"'))
    line(25, "New bookings, trade price to close", both("$J"))
    line(26, "Dividends", both("$K"))
    line(27, "Fees", both("$L"))
    # Half a cent on a line is the desk's rounding. Over many lines it would add up and show here
    above = [f',{x}$T:$T,"{sign}{HALF_CENT}"' for sign in (">", "<-")]
    own = ["+".join(total("$T", side, extra=limit) for limit in above) for side in sides]
    line(28, "Reported, but not in own data", own)
    line(29, "Total P&L", ["SUM(B23:B28)", "SUM(C23:C28)"], bold=True)
    rule(29)

    _header(sheet, 31, 1, ["4. Roll-forward", *heads[:2]])
    before = '"<"&$B$3'
    line(32, "Opening positions", both("$Q"), difference=False)
    line(33, "Opening cash", both("$S", when=before), difference=False)
    line(34, "Daily P&L", ["B6", "C6"], difference=False)
    line(35, "Closing positions", both("$R"), difference=False)
    line(36, "Closing cash", both("$S", when='"<="&$B$3'), difference=False)
    left = [f"ROUND({c}32+{c}33+{c}34-{c}35-{c}36,0)" for c in "BC"]
    line(37, "Difference (must be zero, to the dollar)", left, bold=True, difference=False)
    rule(37, "C")
    red = PatternFill("solid", bgColor="F8CBAD")
    sheet.conditional_formatting.add("B37:C37", CellIsRule("notEqual", ["0"], fill=red))
    _put(sheet, 38, 1, "All P&L totals agree, control rolls forward", color="595959")
    gaps = "+".join(f"ABS({c}6-{c}20)+ABS({c}6-{c}29)" for c in "BC")
    rounding = f"{HALF_CENT}*COUNTIFS({x}$A:$A,$B$3)"  # half a cent for every line of the day
    agree = f'=IF(AND({gaps}<{rounding},C37=0),"Yes","NO: CHECK")'
    _put(sheet, 38, 2, agree).alignment = Alignment(horizontal="right")

    first, last = 41, 40 + BREAK_SLOTS
    _header(sheet, 40, 1, ["5. Breaks open or closed today", "Item", "Front office", "Control",
                           "HKD effect", "Age", "Severity", "Status",
                           "Signed off by, date"])  # fmt: skip
    for r in range(first, last + 1):
        place = f"MATCH($B$3*100+{r - first + 1},Breaks!$AD:$AD,0)"

        def day(column, place=place):
            return f"INDEX(Breaks!${column}:${column},{place})"

        def fact(column, day=day):
            return f"INDEX(Breaks!${column}:${column},MATCH({day('U')},Breaks!$A:$A,0))"

        def value(column, day=day):  # a vol in %, P&L in whole HKD; empty when a break closes
            number = f"IF({day('V')}>=10,ROUND({day(column)},0),{day(column)})"
            shown = f'IF({day("V")}=7,TEXT({day(column)},"0.00%"),{number})'
            return f'IF({day("AC")}="Closed","",{shown})'

        formulas = [f'{day("U")}&"  "&{fact("B")}', fact("C"), value("X"), value("Y"),
                    day("Z"), day("W"), day("AB"), day("AC")]  # fmt: skip
        for column, formula in enumerate(formulas, 1):
            number_format = (
                MONEY if column == 5 else "#,##0.####" if column in (3, 4) else "General"
            )
            cell = _put(sheet, r, column, f'=IFERROR({formula},"")', number_format)
            side = "left" if column < 3 else "right" if column < 6 else "center"
            cell.alignment = Alignment(horizontal=side)
            cell.border = Border(bottom=THIN)
        _put(sheet, r, 9, None, fill=YELLOW).border = Border(bottom=THIN)
    _severity_colors(sheet, f"G{first}:G{last}")
    count = "COUNTIF(Breaks!$T:$T,$B$3)"
    text = (f'={count}&" in total. Next steps are on the Breaks sheet."&IF({count}>{BREAK_SLOTS},'
            f'" ONLY THE FIRST {BREAK_SLOTS} FIT HERE.","")')  # fmt: skip
    _put(sheet, last + 1, 1, text, color="595959")

    top = last + 3
    _header(sheet, top, 1, ["6. Commentary: for the reviewer to write. The tool leaves it blank."])
    sheet.merge_cells(f"A{top}:I{top}")
    for row in (5, 10, 22, 31, 40, top):
        sheet.cell(row, 1).alignment = Alignment(horizontal="left")
    box = f"A{top + 1}:I{top + 12}"
    sheet.merge_cells(box)
    for row in sheet[box]:
        for cell in row:
            cell.fill = YELLOW
    sheet.cell(top + 1, 1).alignment = Alignment(wrap_text=True, vertical="top")
    sheet.cell(top + 1, 1).font = Font(name="Arial", size=10)
    _print_setup(sheet, landscape=False, one_page=True, area=f"A1:I{top + 12}")


# ---------- recalculation ----------


def find_libreoffice() -> str | None:
    mac = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    return shutil.which("soffice") or (str(mac) if mac.exists() else None)


def recalculate(path: Path, office: str, target: str = "xlsx") -> bytes:
    """Open the workbook in LibreOffice, work out every formula, and return the new file."""
    with tempfile.TemporaryDirectory() as folder:
        profile = (Path(folder) / "profile").as_uri()  # keeps an open LibreOffice undisturbed
        subprocess.run(
            [office, f"-env:UserInstallation={profile}", "--headless", "--convert-to", target,
             "--outdir", folder, str(path)],
            check=True, capture_output=True, timeout=180,
        )  # fmt: skip
        return (Path(folder) / f"{path.stem}.{target}").read_bytes()


def compare_with_python(path: Path, shared: Shared, control: Records, desk: Records) -> dict:
    """Compare a recalculated workbook with Python: every explain result, and value and cash."""
    book = load_workbook(path, data_only=True)
    errors = [
        f"{sheet.title}!{cell.coordinate}"
        for sheet in book for row in sheet.iter_rows() for cell in row
        if isinstance(cell.value, str) and cell.value.startswith("#")
    ]  # fmt: skip
    sides = {"Front office": desk, "Control": control}
    python = {
        (name, d["date"], d["instrument_id"]): d
        for name, side in sides.items()
        for d in explain_days(side, shared).to_dict("records")
    }
    names = [*COMPONENTS, "unexplained", "total", "revalued"]
    gaps, moves = [], []
    for row in book["P&L explain"].iter_rows(min_row=TOP + 1, max_col=19, values_only=True):
        if None in row:
            raise PnlError("The workbook has formulas without results. Recalculate it first.")
        date, side = pd.Timestamp(row[0]), row[1]
        expected = python.pop((side, date, row[2]))
        gaps += [abs(value - expected[name]) for name, value in zip(names, row[4:15], strict=True)]
        moves.append((side, date, row[17], row[18]))
    if python:
        raise PnlError(f"{len(python)} lines are missing from the P&L explain sheet.")

    moves = pd.DataFrame(moves, columns=["side", "date", "value", "cash"])
    for name, side in sides.items():
        excel = moves[moves["side"] == name].groupby("date")[["value", "cash"]].sum()
        excel["cash"] = excel["cash"].cumsum()
        true = accounts(side, shared).set_index("date").iloc[1:]
        gaps += (excel - true).abs().to_numpy().ravel().tolist()
    agrees = book["Daily report"]["B38"].value == "Yes"
    return {"cells": len(gaps), "largest_gap": max(gaps), "errors": errors, "totals_agree": agrees}

"""Writes the Excel workbook. Totals and the P&L explain are live formulas, not pasted numbers.

Python supplies the inputs (records, option values, Greeks). Excel does the arithmetic, and
compare_with_python() checks that both reach the same answer.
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

from pnl_control.book import Records, Shared, explain_days
from pnl_control.errors import PnlError
from pnl_control.pnl import COMPONENTS
from pnl_control.settings import load_settings

MONEY, WHOLE = "#,##0;(#,##0);-", "#,##0;-#,##0;0"
PRICE, UNIT, PERCENT, DATE = "#,##0.00", "#,##0.0000", "0.00%", "yyyy-mm-dd"
INPUT, FORMULA, LINK = "0000FF", "000000", "006100"  # blue, black, green text
HEAD, GROUP = PatternFill("solid", fgColor="1F3864"), PatternFill("solid", fgColor="D9E1F2")
THIN = Side(style="thin", color="BFBFBF")
TOP = 4  # header row of every table; data start on the next row
COMPONENT_LABELS = {
    "delta": "Delta: the price moved", "gamma": "Gamma: delta itself moved",
    "vega": "Vega: the vol moved", "theta": "Theta: days passed",
    "rho": "Rho: the interest rate moved", "new_trades": "New trades: trade price to close",
    "dividends": "Dividends", "fees": "Fees",
}  # fmt: skip


def write_workbook(
    path: Path, shared: Shared, control: Records, desk: Records, breaks: pd.DataFrame, source: str
) -> None:
    """Write all six sheets. The Daily report opens on the day with the most breaks."""
    book = Workbook()
    names = ["Daily report", "P&L explain", "Breaks", "Positions", "Market data", "Notes"]
    daily, explain, found, positions, market, notes = (
        book.active if i == 0 else book.create_sheet() for i in range(len(names))
    )
    for sheet, name in zip(book, names, strict=True):
        sheet.title = name
        sheet.sheet_view.showGridLines = False

    days = pd.concat(
        [
            explain_days(desk, control, shared).assign(side="Front office"),
            explain_days(control, control, shared).assign(side="Control"),
        ]
    ).sort_values(["date", "instrument_id", "side"], ignore_index=True)
    _positions_sheet(positions, shared, control, desk, days)
    _explain_sheet(explain, days)
    _breaks_sheet(found, breaks)
    _market_sheet(market, shared, control, desk)
    _notes_sheet(notes, source)
    start = breaks["date"].mode().max() if len(breaks) else days["date"].max()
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
        cell.alignment = Alignment(horizontal="center", vertical="top")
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


def _positions_sheet(sheet, shared, control, desk, days):
    _title(sheet, "Positions and trades",
           "Left: positions each day. Right: every trade on each side. Bought is positive, sold is "
           "negative. Options and futures are counted in contracts.")  # fmt: skip
    trades = pd.concat(
        [control.trades.assign(side="Control"), desk.trades.assign(side="Front office")]
    ).sort_values(["date", "trade_id", "side"])
    trade_spec = [
        ("Side", 13, None), ("Trade", 8, None), ("Date", 12, DATE), ("Instrument", 20, None),
        ("Quantity", 11, WHOLE), ("Price (HKD or points)", 12, UNIT), ("Fee (HKD)", 10, PRICE),
        ("Quantity x price", 15, "#,##0.00;-#,##0.00"),
    ]  # fmt: skip
    rows = [
        [t.side, t.trade_id, t.date, t.instrument_id, t.quantity, t.price, t.fee, f"=R{r}*S{r}"]
        for r, t in enumerate(trades.itertuples(), TOP + 1)
    ]
    _table(sheet, 14, trade_spec, rows)  # columns N to U

    both = days[days["side"] == "Control"].merge(
        desk.positions.rename(columns={"quantity": "desk_quantity"}),
        on=["date", "instrument_id"], how="outer",
    )  # fmt: skip
    facts = shared.instruments.set_index("instrument_id")
    spec = [
        ("Date", 12, DATE), ("Instrument", 20, None), ("Kind", 9, None),
        ("Expiry", 12, DATE), ("Opening quantity, control", 12, WHOLE),
        ("Opening quantity, front office", 12, WHOLE), ("Front office less control", 12, WHOLE),
        ("Traded today, control", 11, WHOLE), ("Closing quantity, control", 12, WHOLE),
        ("Multiplier", 10, WHOLE), ("Closing value per unit, control", 13, UNIT),
        ("Closing position (HKD)", 16, MONEY),
    ]  # fmt: skip
    rows = []
    for r, p in enumerate(both.itertuples(), TOP + 1):
        line = facts.loc[p.instrument_id]
        traded = f'=SUMIFS($R:$R,$N:$N,"Control",$P:$P,A{r},$Q:$Q,B{r})'
        rows.append(
            [p.date, p.instrument_id, line["kind"], line["expiry"],
             0 if pd.isna(p.quantity) else p.quantity,
             0 if pd.isna(p.desk_quantity) else p.desk_quantity,
             f"=F{r}-E{r}", traded, f"=E{r}+H{r}", line["multiplier"], p.close_value,
             f"=I{r}*J{r}*K{r}"]
        )  # fmt: skip
    _table(sheet, 1, spec, rows)
    sheet.freeze_panes = "C5"
    sheet.column_dimensions["M"].width = 3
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
    ]  # fmt: skip
    inputs = [
        ("Reported by the desk", 13, MONEY), ("Opening quantity", 11, WHOLE),
        ("Multiplier", 10, WHOLE), ("Price, previous close", 11, PRICE),
        ("Price, today", 11, PRICE), ("Unit value, previous close", 11, UNIT),
        ("Unit value, today", 11, UNIT), ("Calendar days passed", 10, "0"),
        ("Vol, previous close", 10, PERCENT), ("Vol, today", 10, PERCENT),
        ("Rate, previous close", 10, "0.000%"), ("Rate, today", 10, "0.000%"),
        ("Delta per HKD 1", 10, "0.0000"), ("Gamma per HKD 1", 10, "0.0000"),
        ("Vega per vol point", 10, "0.0000"), ("Theta per calendar day", 10, "0.0000"),
        ("Rho per basis point", 10, "0.00000"), ("Traded quantity", 11, WHOLE),
        ("Traded quantity x price", 14, "#,##0.00;-#,##0.00"), ("Dividend per share", 10, PRICE),
    ]  # fmt: skip
    first = len(results) + 2  # one empty column between results and inputs
    names = [
        "reported", "qty", "mult", "s0", "s1", "v0", "v1", "days", "vol0", "vol1", "r0", "r1",
        "delta", "gamma", "vega", "theta", "rho", "tq", "tc", "div",
    ]  # fmt: skip
    result_rows, input_rows = [], []
    for r, d in enumerate(days.itertuples(), TOP + 1):
        c = {name: f"{letter(first + i)}{r}" for i, name in enumerate(names)}
        size, move = f"{c['qty']}*{c['mult']}", f"({c['s1']}-{c['s0']})"
        trade_sum = (
            "=SUMIFS(Positions!${0}:${0},Positions!$N:$N,$B{1},"
            "Positions!$P:$P,$A{1},Positions!$Q:$Q,$C{1})"
        )
        option = d.kind in ("CALL", "PUT")
        input_rows.append(
            [d.total if d.side == "Front office" else None, d.quantity, d.multiplier, d.open_spot,
             d.close_spot, d.open_value, d.close_value,
             d.open_days - d.close_days if option else None, d.open_vol, d.close_vol, d.open_rate,
             d.close_rate, d.unit_delta, d.unit_gamma, d.unit_vega, d.unit_theta, d.unit_rho,
             trade_sum.format("R", r), trade_sum.format("U", r), d.dividend_per_share]
        )  # fmt: skip
        result_rows.append(
            [d.date, d.side, d.instrument_id, d.kind,
             f"={size}*{c['delta']}*{move}",
             f"={size}*{c['gamma']}*{move}^2/2",
             f"=IF(OR({c['vol0']}=\"\",{c['vol1']}=\"\"),0,"
             f"{size}*{c['vega']}*({c['vol1']}-{c['vol0']})*100)",
             f"={size}*{c['theta']}*{c['days']}",
             f"={size}*{c['rho']}*({c['r1']}-{c['r0']})*10000",
             f"={c['mult']}*({c['tq']}*{c['v1']}-{c['tc']})",
             f"={size}*{c['div']}",
             "=-" + trade_sum.format("T", r)[1:],
             f"=N{r}-SUM(E{r}:L{r})",
             f"={c['reported']}" if d.side == "Front office" else f"=O{r}",
             f"=P{r}+J{r}+K{r}+L{r}",
             f"={size}*({c['v1']}-{c['v0']})"]
        )  # fmt: skip
    _table(sheet, 1, results, result_rows)
    _table(sheet, first, inputs, input_rows)
    for column, label in ((5, "RESULTS (HKD, live formulas)"), (first, "INPUTS")):
        _put(sheet, TOP - 1, column, label, bold=True)
    sheet.column_dimensions[letter(first - 1)].width = 3
    sheet.row_dimensions[TOP].height = 42
    sheet.freeze_panes = "E5"
    last = TOP + len(days)
    sheet.auto_filter.ref = f"A{TOP}:{letter(len(results))}{last}"
    _print_setup(sheet, repeat=f"1:{TOP}", area=f"A1:{letter(len(results))}{last}")


def _breaks_sheet(sheet, breaks):
    _title(
        sheet,
        "Breaks: differences to follow up",
        "P&L effect: positive means the desk shows too much P&L, negative too little.",
    )
    spec = [
        ("Date", 12, DATE), ("Check", 32, None), ("Item", 20, None), ("Instrument", 20, None),
        ("Front office", 13, None), ("Control", 13, None), ("Unit", 15, None),
        ("P&L effect (HKD)", 14, MONEY), ("Severity", 10, None), ("Suggested next step", 60, None),
        ("Check no.", 8, "0"), ("Key: date x 100 + number within the day", 16, "0"),
    ]  # fmt: skip
    rows = [
        [b.date, b.check_name, b.item, b.instrument_id, b.front_office, b.control, b.unit,
         b.pnl_effect, b.severity, b.next_step, b.check,
         f"=A{r}*100+COUNTIF(A${TOP + 1}:A{r},A{r})"]
        for r, b in enumerate(breaks.itertuples(), TOP + 1)
    ]  # fmt: skip
    _table(sheet, 1, spec, rows)
    formats = {4: UNIT, 5: PRICE, 6: PRICE, 7: PERCENT, 8: PRICE}
    for r, number in enumerate(breaks["check"], TOP + 1):
        for column in range(2, 13):
            wrap, middle = column == 10, column in (7, 9, 11)
            sheet.cell(r, column).alignment = Alignment(
                wrap_text=wrap, vertical="top", horizontal="center" if middle else None
            )
        for column in (5, 6):
            sheet.cell(r, column).number_format = formats.get(number, WHOLE)
    last = TOP + max(len(breaks), 1)
    _severity_colors(sheet, f"I{TOP + 1}:I{last}")
    sheet.auto_filter.ref = f"A{TOP}:L{last}"
    sheet.freeze_panes = "C5"
    _print_setup(sheet, area=f"A1:K{last}", repeat=f"1:{TOP}")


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

    def pair(name, value, item):
        return getattr(control, name).merge(
            getattr(desk, name)[["date", item, value]], on=["date", item], how="outer",
            suffixes=("", "_desk"),
        )  # fmt: skip

    closes, vols = pair("closes", "close", "item"), pair("vols", "vol", "instrument_id")
    paid = pair("dividends", "per_share", "instrument_id")
    two = ("Control", 11, PRICE), ("Front office", 11, PRICE)
    vol_two = ("Control vol", 10, PERCENT), ("Front office vol", 10, PERCENT)
    _table(sheet, 1, [("Date", 12, DATE), ("Close of", 12, None), *two,
                      ("Difference", 11, "0.00%;-0.00%;-")],
           [[c.date, c.item, c.close, c.close_desk, f"=D{r}/C{r}-1"]
            for r, c in enumerate(closes.itertuples(), TOP + 1)])  # fmt: skip
    _table(sheet, 7, [("Date", 12, DATE), ("Vol of", 20, None), *vol_two,
                      ("Difference (vol points)", 11, "0.00;-0.00;-")],
           [[v.date, v.instrument_id, v.vol, v.vol_desk, f"=(J{r}-I{r})*100"]
            for r, v in enumerate(vols.itertuples(), TOP + 1)])  # fmt: skip
    _table(sheet, 13, [("Date", 12, DATE), ("Interest rate, both sides", 11, "0.000%")],
           shared.rates[["date", "rate"]].to_numpy(dtype=object).tolist())  # fmt: skip
    _table(sheet, 16, [("Ex-date", 12, DATE), ("Dividend of", 12, None), *two],
           [[d.date, d.instrument_id, 0 if pd.isna(d.per_share) else d.per_share,
             0 if pd.isna(d.per_share_desk) else d.per_share_desk]
            for d in paid.itertuples()])  # fmt: skip
    for column in "FLO":
        sheet.column_dimensions[column].width = 3
    sheet.freeze_panes = "A5"
    _print_setup(sheet, repeat=f"1:{TOP}")


def _notes_sheet(sheet, source):
    _title(sheet, "Notes", "How to read this workbook, the thresholds used, and its limits.")
    paragraphs = [
        ("Source", source),
        ("Data", "All companies, prices and trades are invented by a random number generator. "
                 "Personal learning project, built with AI assistance."),
        ("Two sides", "Front office is what the desk reports. Control is the independent record."),
        ("Signs", "Gains are positive. Losses are negative, shown in brackets. Bought or long is "
                  "positive, sold or short is negative."),
        ("Each day", "Each day starts from the control book: errors of the day before count as "
                     "corrected overnight."),
        ("Daily P&L", "Price change on opening positions + new trades (trade price to close) + "
                      "dividends + futures variation - fees."),
        ("P&L explain", "Delta, gamma, vega, theta and rho at the previous close, times what "
                        "actually moved. What is left is shown as unexplained and never spread."),
        ("Units", "Delta and gamma per HKD 1 of share price; vega per 1 vol point (25% to 26%); "
                  "theta per calendar day; rho per 1 basis point (0.01%). All per share."),
        ("Colours", "Blue text is an input. Black text is a formula or a label. Yellow is for you "
                    "to fill in or change."),
        ("Left out", "Funding cost, bid/offer reserves, FX, American and exotic options, early "
                     "exercise, VaR. Holidays are ignored."),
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
    for column, width in zip("ABCDEFG", (36, 19, 15, 15, 14, 10, 46), strict=True):
        sheet.column_dimensions[column].width = width
    _put(sheet, 3, 1, "Report date (choose from the list)", bold=True)
    yellow = PatternFill("solid", fgColor="FFFF99")
    _put(sheet, 3, 2, start, DATE, bold=True, fill=yellow)
    choices = DataValidation("list", formula1=f"'Market data'!$M${TOP + 2}:$M${TOP + date_count}")
    sheet.add_data_validation(choices)
    choices.add("B3")

    def total(column, side, extra=""):
        x = "'P&L explain'!"
        return f'SUMIFS({x}{column}:{column},{x}$A:$A,$B$3,{x}$B:$B,"{side}"{extra})'

    def three(row, label, column, extra="", bold=False, minus=None):
        """Front office, control and difference for one column of the explain sheet."""
        _put(sheet, row, 1, label, bold=bold)
        for i, side in enumerate(("Front office", "Control")):
            formula = "=" + total(column, side, extra)
            if minus:
                formula += "-" + total(minus, side, extra)
            _put(sheet, row, 2 + i, formula, MONEY, bold=bold)
        _put(sheet, row, 4, f"=B{row}-C{row}", MONEY, bold=bold)

    def sum_row(row, first, last):
        _put(sheet, row, 1, "Total P&L", bold=True)
        for column in "BCD":
            cell = _put(sheet, row, "ABCD".index(column) + 1,
                        f"=SUM({column}{first}:{column}{last})", MONEY, bold=True)  # fmt: skip
            cell.border = Border(top=THIN)

    heads = ["Front office", "Control", "Difference"]
    _header(sheet, 5, 1, ["1. Result of the day", *heads])
    three(6, "Reported P&L", "$N", bold=True)
    _put(sheet, 7, 1, "   of which input breaks (checks 1 to 9)")
    in_breaks = 'SUMIFS(Breaks!$H:$H,Breaks!$A:$A,$B$3,Breaks!$K:$K,"<10")'
    _put(sheet, 7, 4, f"={in_breaks}", MONEY)
    _put(sheet, 8, 1, "   of which everything else")
    _put(sheet, 8, 4, "=D6-D7", MONEY)

    _header(sheet, 10, 1, ["2. P&L explain", *heads])
    for r, name in enumerate(COMPONENTS, 11):
        three(r, COMPONENT_LABELS[name], f"${letter(5 + list(COMPONENTS).index(name))}")
    three(19, "Unexplained", "$M", bold=True)
    sum_row(20, 11, 19)

    x = "'P&L explain'!$D:$D"
    _header(sheet, 22, 1, ["3. P&L by source", *heads])
    three(23, "Price change, shares and options", "$P", f',{x},"<>FUTURE"')
    three(24, "Futures variation", "$P", f',{x},"FUTURE"')
    three(25, "New trades", "$J")
    three(26, "Dividends", "$K")
    three(27, "Fees", "$L")
    three(28, "Reported, but not in own data", "$N", minus="$O")
    sum_row(29, 23, 28)
    _put(sheet, 30, 1, "All three totals agree", color="595959")
    agree = '=IF(ABS(B6-B20)+ABS(B6-B29)+ABS(C6-C20)+ABS(C6-C29)<0.01,"Yes","NO: CHECK")'
    _put(sheet, 30, 2, agree).alignment = Alignment(horizontal="right")

    slots = range(33, 41)
    _header(sheet, 32, 1, ["4. Breaks of the day", "Item", "Front office", "Control",
                           "P&L effect", "Severity", "Suggested next step"])  # fmt: skip
    for r in slots:
        match = f"MATCH($B$3*100+{r - 32},Breaks!$L:$L,0)"
        for column, source in enumerate("BCEFHIJ", 1):
            value = f"INDEX(Breaks!${source}:${source},{match})"
            if source in "EF":  # show a vol as a percentage, everything else as it is
                value = f'IF(INDEX(Breaks!$K:$K,{match})=7,TEXT({value},"0.00%"),{value})'
            number_format = MONEY if source == "H" else "General"
            cell = _put(sheet, r, column, f'=IFERROR({value},"")', number_format)
            side = "right" if source in "EFH" else "center" if source == "I" else "left"
            cell.alignment = Alignment(wrap_text=source in "BJ", vertical="top", horizontal=side)
            cell.border = Border(bottom=THIN)
        sheet.row_dimensions[r].height = 26
    _severity_colors(sheet, "F33:F40")
    count = "COUNTIF(Breaks!$A:$A,$B$3)"
    text = f'={count}&" breaks today. "&IF({count}>8,"Only 8 fit here, see the Breaks sheet.","")'
    _put(sheet, 41, 1, text, color="595959")

    _header(sheet, 43, 1, ["5. Commentary: for the reviewer to write. The tool leaves it blank."])
    sheet.merge_cells("A43:G43")
    for row in (5, 10, 22, 32, 43):
        sheet.cell(row, 1).alignment = Alignment(horizontal="left")
    sheet.merge_cells("A44:G62")
    for row in sheet["A44:G62"]:
        for cell in row:
            cell.fill = yellow
    sheet["A44"].alignment = Alignment(wrap_text=True, vertical="top")
    sheet["A44"].font = Font(name="Arial", size=10)
    _print_setup(sheet, landscape=False, one_page=True, area="A1:G62")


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
    """Compare every explain result in a recalculated workbook with Python's own numbers."""
    book = load_workbook(path, data_only=True)
    errors = [
        f"{sheet.title}!{cell.coordinate}"
        for sheet in book for row in sheet.iter_rows() for cell in row
        if isinstance(cell.value, str) and cell.value.startswith("#")
    ]  # fmt: skip
    python = {
        (side, d["date"], d["instrument_id"]): d
        for side, records in (("Front office", desk), ("Control", control))
        for d in explain_days(records, control, shared).to_dict("records")
    }
    names = [*COMPONENTS, "unexplained", "total", "revalued"]
    gaps = []
    for row in book["P&L explain"].iter_rows(min_row=TOP + 1, max_col=15, values_only=True):
        expected = python.pop((row[1], pd.Timestamp(row[0]), row[2]))
        for name, value in zip(names, row[4:], strict=True):
            if value is None:
                raise PnlError("The workbook has formulas without results. Recalculate it first.")
            gaps.append(abs(value - expected[name]))
    if python:
        raise PnlError(f"{len(python)} lines are missing from the P&L explain sheet.")
    agrees = book["Daily report"]["B30"].value == "Yes"
    return {"cells": len(gaps), "largest_gap": max(gaps), "errors": errors, "totals_agree": agrees}

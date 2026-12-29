# Equity derivatives daily P&L control tool

Synthetic data, personal learning project, built with AI assistance.

A small tool that goes through a product controller's daily steps on an invented book of shares,
index futures and European options in HKD:

1. calculate the day's P&L, line by line;
2. explain it: how much came from the price, the vol, time, interest rates, new trades, dividends
   and fees, and how much is left **unexplained**;
3. compare what the desk reports with an independent control record, using ten checks;
4. report the result in an Excel workbook with live formulas.

The daily commentary box in the workbook is left blank on purpose. A person writes it.

## Run it

Tested with Python 3.14.5 on macOS (Apple silicon).

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python run_demo.py
```

This creates the synthetic data in `output/data/` and the workbook `output/daily_pnl_report.xlsx`.
If LibreOffice is installed, it also recalculates every formula and compares the results with
Python. Add `--seed 7` (or any number) for a different invented month.

To check the code and repeat the measurement:

```bash
.venv/bin/python -m pytest
.venv/bin/python -m ruff check .
.venv/bin/python run_measure.py
```

## One example

In the default month (`--seed 2026`), the report for 23 November 2026 shows:

| HKD | Front office | Control | Difference |
|---|---|---|---|
| Reported P&L | (56,350) | (30,572) | (25,778) |
| of which input breaks | | | (27,415) |
| of which everything else | | | 1,638 |

Three breaks are listed that day. The largest is trade T013: the control record says 10,000 shares
sold, the desk booked 10,000 bought. "Everything else" is small price and vol differences inside
the limits. Pick another date in the yellow cell and the whole page follows.

## How the P&L is calculated

Daily P&L = price change on opening positions + new trades (trade price to close) + dividends
+ futures variation - fees. Gains are positive and losses are negative.

The explain uses the Greeks at the **previous** close. The components plus unexplained always equal
the total. Unexplained is shown, never spread over the other lines.

| Greek | Unit |
|---|---|
| Delta | HKD per share, per HKD 1 on the share price |
| Gamma | change in delta, per HKD 1 on the share price |
| Vega | HKD per share, per 1 vol point (25% to 26%) |
| Theta | HKD per share, per calendar day |
| Rho | HKD per share, per 1 basis point (0.01%) |

Options use Black-Scholes with no dividend yield, time in calendar days / 365 and a continuous
rate. At expiry the value is the payoff.

## The ten checks

Trade on one side only; duplicate trade; wrong quantity or sign; wrong trade price; stale close;
close away from the independent price; vol away from the independent vol; dividend missed or wrong;
expired option still in the book; unexplained P&L above the threshold.

The checks never see which errors were planted. On 200 months that were not used to choose the
thresholds, they found 75% to 100% of the planted errors, depending on the check, and they raise
false alarms too. The full table, including misses, is in
[docs/detection-results.md](docs/detection-results.md).

## Files

| File | What it does |
|---|---|
| `src/pnl_control/pricing.py` | Option price and Greeks |
| `src/pnl_control/pnl.py` | One line's daily P&L and its explanation |
| `src/pnl_control/book.py` | Tables for each side; the same calculation for the whole book |
| `src/pnl_control/demo.py`, `plant.py` | Invented data; planted errors and their answer key |
| `src/pnl_control/checks.py`, `settings.toml` | The ten checks; every threshold with its reason |
| `src/pnl_control/measure.py` | Counts errors found, missed and false alarms |
| `src/pnl_control/workbook.py` | The Excel workbook |
| `tests/` | Reference answers, a second calculation method, and tests for each check |
| [DECISIONS.md](DECISIONS.md) | Choices made. Thresholds are proposed, not confirmed |

## Limits

- **Funding cost is left out.** So are bid/offer reserves, FX, American and exotic options, and VaR.
- All data are invented. The results say nothing about a real desk or a real market.
- The control records are assumed to be right, and both sides share the same trade numbers. Real
  reconciliations have neither luxury.
- Each day starts from the control book, as if yesterday's errors were corrected overnight. An
  error that lasts for days, and its later reversal, is not shown.
- Nothing checks the interest rate, the fees, or opening positions (other than expired options).
- Options settle in cash on the expiry close. Holidays are ignored.
- Near expiry, Greeks at the previous close explain option P&L badly, so check 10 raises more false
  alarms there.

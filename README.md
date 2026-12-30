# Equity derivatives daily P&L control tool

Synthetic data, personal learning project, built with AI assistance.

A small tool that goes through a product controller's daily steps on an invented book of cash
shares, index futures and European index options in HKD:

1. calculate the day's P&L, line by line;
2. explain it: how much came from the price, the vol, time, interest rates, new trades, dividends
   and fees, and how much is left **unexplained**;
3. roll it forward: opening positions + opening cash + daily P&L must equal closing positions +
   closing cash;
4. compare what the desk reports with an independent control record, using eleven checks, and follow
   each difference (a **break**) until it is corrected;
5. report the result in an Excel workbook with live formulas.

The commentary and the sign-off cells in the workbook are left blank on purpose. A person fills
them in.

![The one-page daily report for 27 November 2026: P&L of both sides, explain, roll-forward and open breaks](docs/daily-report.png)

## Run it

Tested with Python 3.14.5 on macOS (Apple silicon).

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python run_demo.py
```

This creates the synthetic data in `output/data/` and the workbook `output/daily_pnl_report.xlsx`.
If LibreOffice is installed, it also recalculates every formula and compares the results with
Python. Add `--seed 7` (or any number) for a different invented month. Running it again **replaces
the workbook**, so save a copy first if you have written in it.

To check the code and repeat the measurement:

```bash
.venv/bin/python -m pytest
.venv/bin/python -m ruff check .
.venv/bin/python run_measure.py
```

## One example

In the default month (`--seed 2026`), the report for 27 November 2026 shows:

| HKD | Front office | Control | Difference |
|---|---|---|---|
| Reported P&L | 846,726 | 511,165 | 335,561 |
| of which breaks appearing, moving or closing | | | 352,128 |
| of which everything else | | | (16,567) |

Six breaks are open. The largest is B010: 22 contracts of the put `HB50-P19600-NOV26` expired on
20 November and were settled in the control record, but are still in the desk's book. It is five
business days old, and by now the desk shows HKD 611,600 too much. "Everything else" is small price
and vol differences inside the limits. Pick another date in the yellow cell and the whole page
follows.

On 10 November the desk's roll-forward is out by HKD 5,966, and the line turns red. That amount was
added by hand to the reported P&L of the share CORAL, and no booking supports it. Check 11 raises
it as B004. Check 10 sees the same amount as unexplained P&L, B003, and points to B004 as the cause.

## How the P&L is calculated

Daily P&L = price change on opening positions + new trades (trade price to close) + dividends
+ futures variation - fees. Gains are positive and losses are negative.

The explain uses the Greeks at the **previous** close. The components plus unexplained always equal
the total. Unexplained is shown, never spread over the other lines.

| Greek | Unit, for one option before the multiplier of 50 |
|---|---|
| Delta | index points, per 1 point on the index |
| Gamma | change in delta, per 1 point on the index |
| Vega | index points, per 1 vol point (25% to 26%) |
| Theta | index points, per calendar day |
| Rho | index points, per 1 basis point (0.01%) |

Options use Black-Scholes with a continuous dividend yield, time in calendar days / 365 and a
continuous rate. At expiry the value is the payoff. The futures price is the index grown at the
rate less the dividend yield, plus a small random basis.

## The eleven checks

Trade on one side only; duplicate trade; wrong quantity or sign; wrong trade price; stale close;
close away from the independent price; vol away from the independent vol; dividend missed or wrong;
expired option still in the book; unexplained P&L above the threshold; roll-forward difference.

A difference that lasts for several days stays one break with one ID, and its age in business days
goes up. The checks never see which errors were planted. On 200 months that were not used to choose
the thresholds, they found 72% to 100% of the planted errors, depending on the check. Some checks
also raise many false alarms: only 36% of the breaks raised by check 10 were the planted error.
Check 11 found everything, but that is by design: in this invented data only an amount added by hand
can break the roll-forward. The full table, including the HKD size of what was missed, is in
[docs/detection-results.md](docs/detection-results.md).

## Files

| File | What it does |
|---|---|
| `src/pnl_control/pricing.py` | Option price, Greeks, futures fair value |
| `src/pnl_control/pnl.py` | One line's daily P&L and its explanation |
| `src/pnl_control/book.py` | Tables for each side; the whole book; the roll-forward |
| `src/pnl_control/demo.py`, `plant.py` | Invented data; planted errors and their answer key |
| `src/pnl_control/checks.py`, `settings.toml` | The eleven checks; every threshold with its reason |
| `src/pnl_control/measure.py` | Counts errors found, missed and false alarms |
| `src/pnl_control/workbook.py` | The Excel workbook |
| `tests/` | Reference answers, a second calculation method, and tests for each check |
| [DECISIONS.md](DECISIONS.md) | Choices made. Thresholds are proposed, not confirmed |

## Limits

- **Funding cost is left out.** So are stamp duty, stock borrow, American options, splits and rights
  issues, settlement timing, flash versus official P&L, and step revaluation. FX, exotic options,
  bid/offer reserves and VaR are not covered either.
- All data are invented, and the generator and the checks share one author. The results show that
  the parts are consistent with each other, not how the tool would do on a real desk.
- The control records are assumed to be right, and both sides share the same trade numbers. Real
  reconciliations have neither luxury.
- Nothing checks the interest rate, the dividend yield or the fees. Both sides use the same rate
  and the same dividend yield.
- Option prices and Greeks in the workbook are values from Python. Changing a price or a vol in
  Excel does not reprice an option.
- Options settle in cash on the expiry close. Real Hang Seng Index options settle on an average of
  the index over the expiry day, so a real desk would see a difference here. Holidays are ignored.
- On days with a large market move, and close to expiry, Greeks at the previous close explain option
  P&L badly, so check 10 raises more false alarms then.

## Licence

[MIT](LICENSE). For learning only; not investment advice.

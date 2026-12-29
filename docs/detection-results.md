# How well do the checks work?

Reproduce with `.venv/bin/python run_measure.py` (about 15 seconds). It also writes
`output/detection.csv` and `output/missed_errors.csv`, the list of every missed error.

**Setup.** 200 synthetic months, seeds 20001 to 20200. Thresholds were chosen on other seeds
(10000 to 10099) and were not changed after seeing the table below. Each month is used twice: once
with one error of each type planted, and once clean, with only ordinary small differences between
the two sides.

| # | Check | Planted | Found | Missed | Found % | False alarms, planted months | Side effects | False alarms, clean months |
|---|---|---|---|---|---|---|---|---|
| 1 | Trade on one side only | 200 | 200 | 0 | 100.0 | 0 | 0 | 0 |
| 2 | Duplicate trade | 200 | 200 | 0 | 100.0 | 0 | 0 | 0 |
| 3 | Wrong quantity or sign | 200 | 200 | 0 | 100.0 | 0 | 0 | 0 |
| 4 | Wrong trade price | 200 | 163 | 37 | 81.5 | 0 | 0 | 0 |
| 5 | Stale close | 200 | 191 | 9 | 95.5 | 67 | 5 | 65 |
| 6 | Close away from independent price | 200 | 151 | 49 | 75.5 | 105 | 4 | 110 |
| 7 | Vol away from independent vol | 200 | 157 | 43 | 78.5 | 16 | 5 | 23 |
| 8 | Dividend missed or wrong | 200 | 200 | 0 | 100.0 | 0 | 0 | 0 |
| 9 | Expired option still in the book | 200 | 200 | 0 | 100.0 | 0 | 0 | 0 |
| 10 | Unexplained P&L above threshold | 200 | 150 | 50 | 75.0 | 61 | 28 | 62 |

The false alarm columns are totals over 200 months. For example, 110 for check 6 means about one
false alarm every two months.

- **Found** means the right check flagged the right item on the right date.
- **Side effect**: a break on the same share and day as a planted error, but not the planted error
  itself. For example, a very wrong close also leaves a large unexplained amount.
- **False alarm**: any other break.

## How to read this

- **These numbers belong to this simulation.** Error sizes were drawn at random, small ones more
  often. With bigger planted errors the percentages would be higher. They say nothing about a real
  desk.
- **The 100% rows are easy cases.** Both sides share the same trade numbers and the control records
  are always right. Real reconciliations have to match trades without a common number.
- **Checks 4 to 7 miss small errors on purpose.** A lower limit would find more of them and raise
  more false alarms.
- **An error can hide behind an ordinary difference.** A few vol errors a little above 1 point were
  missed because the desk's normal difference pointed the other way.
- **Check 10 misses small amounts, and amounts on lines with a large P&L that day,** because it also
  compares the amount with the size of the line's components.
- **Check 10's false alarms are real option P&L that Greeks do not capture.** In clean
  months, 43 of the 62 were options with 3 calendar days or fewer left at the previous close, though
  such lines are only about 4% of all option lines. Gamma changes fast there, so an explain that
  uses the opening Greeks fits badly.
- **Genuine oddities.** Every month has two identical genuine trades; none was ever flagged. Every
  month also has a genuinely unchanged close. Of the 65 stale-close alarms in clean months, 3 fell
  on a day the control close was unchanged; in the other 62 the desk's last price landed on its
  close of the day before by chance.

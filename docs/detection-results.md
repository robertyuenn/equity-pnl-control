# How well do the checks work?

**Read this first.** The program that invents the data and the checks have the same author. The
results show that the two are consistent with each other. They do not show how the tool would
perform on a real desk.

Reproduce with `.venv/bin/python run_measure.py` (about 25 seconds). It also writes
`output/missed_errors.csv`, the list of every missed error.

**Setup.** 200 synthetic months, seeds 40001 to 40200. Thresholds were chosen on other seeds (10000
to 10099) and were not changed after seeing the tables below. Each month is used twice: once with
one error of each of ten types planted, so with ten errors in one month and at least two on the
same day, and once clean, with only ordinary small differences between the two sides. The tenth
error, an amount added to the reported P&L by hand, is what both check 10 and check 11 look for. The
same 200 amounts are counted in both rows.

| # | Check | Found of 200 | Recall % | Right breaks | Side effects | False alarms | Precision % | Planted HKD | Missed HKD | Missed HKD % | False alarms, clean months |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Trade on one side only | 200 | 100.0 | 200 | 1 | 0 | 99.5 | 13,176,046 | 0 | 0.00 | 0 |
| 2 | Duplicate trade | 199 | 99.5 | 199 | 0 | 0 | 100.0 | 14,217,362 | 30 | 0.00 | 0 |
| 3 | Wrong quantity or sign | 200 | 100.0 | 200 | 0 | 0 | 100.0 | 72,852,247 | 0 | 0.00 | 0 |
| 4 | Wrong trade price | 144 | 72.0 | 144 | 0 | 0 | 100.0 | 5,527,776 | 34,018 | 0.62 | 0 |
| 5 | Stale close | 197 | 98.5 | 199 | 4 | 43 | 80.9 | 24,673,138 | 7,060 | 0.03 | 48 |
| 6 | Close away from independent price | 172 | 86.0 | 172 | 19 | 85 | 62.3 | 77,639,210 | 353,640 | 0.46 | 109 |
| 7 | Vol away from independent vol | 169 | 84.5 | 189 | 0 | 19 | 90.9 | 20,979,971 | 426,590 | 2.03 | 20 |
| 8 | Dividend missed or wrong | 200 | 100.0 | 200 | 0 | 0 | 100.0 | 6,060,750 | 0 | 0.00 | 0 |
| 9 | Expired option still in the book | 200 | 100.0 | 200 | 0 | 0 | 100.0 | 29,606,350 | 0 | 0.00 | 0 |
| 10 | Unexplained P&L above threshold | 165 | 82.5 | 165 | 121 | 176 | 35.7 | 14,309,631 | 430,219 | 3.01 | 222 |
| 11 | Roll-forward difference | 200 | 100.0 | 200 | 0 | 0 | 100.0 | 14,309,631 | 0 | 0.00 | 0 |

- **Recall**: of the 200 planted errors, how many the right check found, on the right item, while the
  error lasted.
- **Precision**: of all breaks this check raised in the planted months, how many were a planted
  error of its own type. One error can raise more than one right break (check 7: a vol error close
  to the limit can close and open again).
- **Side effect**: a break on the same instrument as another planted error while that error lasted
  or on the day it was corrected, but not the planted error itself. It lowers precision.
- **False alarm**: any other break. Both false alarm columns are totals over 200 months, so 222 for
  check 10 is a little more than one a month.
- **Missed HKD**: the size of the missed errors, each at its largest day.

## Old and new rules side by side

After the review three rules changed: check 11 is new, the index and its future have a tighter close
limit, and check 10 uses only a small floor on shares and futures. To see the effect of the rules
and not of luck, the old program was run on the same new months, 40001 to 40200. The first recall
column is what was reported before, on seeds 30001 to 30200. Bold: changed by the new rules.

| # | Check | Recall %, old seeds, old rules | Recall %, old rules | Recall %, new rules | Precision %, old rules | Precision %, new rules | Missed HKD, old rules | Missed HKD, new rules | False alarms in clean months, old / new |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Trade on one side only | 100.0 | 100.0 | 100.0 | 99.5 | 99.5 | 0 | 0 | 0 / 0 |
| 2 | Duplicate trade | 100.0 | 99.5 | 99.5 | 100.0 | 100.0 | 30 | 30 | 0 / 0 |
| 3 | Wrong quantity or sign | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0 | 0 | 0 / 0 |
| 4 | Wrong trade price | 75.5 | 72.0 | 72.0 | 100.0 | 100.0 | 34,018 | 34,018 | 0 / 0 |
| 5 | Stale close | 96.0 | 98.5 | 98.5 | 80.9 | 80.9 | 7,060 | 7,060 | 48 / 48 |
| 6 | Close away from independent price | 73.0 | 81.5 | **86.0** | 61.0 | **62.3** | 756,049 | **353,640** | 109 / 109 |
| 7 | Vol away from independent vol | 84.0 | 84.5 | 84.5 | 90.9 | 90.9 | 426,590 | 426,590 | 20 / 20 |
| 8 | Dividend missed or wrong | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0 | 0 | 0 / 0 |
| 9 | Expired option still in the book | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0 | 0 | 0 / 0 |
| 10 | Unexplained P&L above threshold | 63.0 | 67.5 | **82.5** | 31.2 | **35.7** | 718,099 | **430,219** | 222 / 222 |
| 11 | Roll-forward difference | - | - | **100.0** | - | **100.0** | - | **0** | - / 0 |

**Better.** Check 6 now finds every wrong close of the index and its future; before, 9 were missed,
worth HKD 402,409 of the 756,049 missed. Check 10 finds 30 more amounts, all on shares and futures.
Neither change added a false alarm.

**Worse, or not better:**

- **The list of breaks is longer.** An amount added by hand now takes one or two lines instead of
  none or one: 239 more breaks over the 200 planted months. Checks 10 and 11 are linked so that they
  are not followed up twice.
- **Check 10 is still weak on options.** All 35 amounts it still misses are on options, and it raises
  as many false alarms as before.
- **Against the earlier seeds, checks 2 and 4 are lower** (100 to 99.5 and 75.5 to 72.0). Their rules
  did not change, and the old rules give the same figures on the new months, so this is the draw of
  the errors, not the new rules.
- **The perfect result of check 6 on the index is easier than it looks.** The smallest planted error
  is 0.2%, four times the limit. An error below 0.05% would still be missed.

## Check 11 is near perfect by design

In this data the desk's reported P&L is its own data revalued and rounded to the cent, plus the
amounts planted by hand. Nothing else can break the roll-forward, so finding 200 of 200 with no false
alarm says little. On a real desk late bookings, system cut-off times and manual adjustments for good
reasons would all show up here.

## Large market moves leave real unexplained P&L

Option lines on the desk's side in the 200 clean months, where nothing is wrong:

| Day | Option lines | Middle (median) unexplained, HKD | Average unexplained, HKD | False alarms, check 10 |
|---|---|---|---|---|
| Index moved up to 2.5% | 26,266 | 637 | 2,112 | 90 |
| Index moved more than 2.5% | 2,007 | 16,033 | 33,633 | 132 |

Sizes ignore the sign. On a large move the price and the vol change together, delta and vega change
on the way, and Greeks from the previous close cannot describe that. This remainder is genuine, not
an error. Only 7% of the option lines fall on such days, but they give 59% of check 10's false
alarms.

## How to read this

- **Error sizes were drawn at random**, small ones more often. With larger planted errors the recall
  would be higher.
- **The 100% rows are easy cases.** Both sides share the same trade numbers and the control records
  are always right. Real reconciliations have to match trades without a common number.
- **Check 4 misses many errors but little money**: 56 missed, together HKD 34,018. A count and an
  HKD figure can tell different stories.
- **Check 6 still misses small errors on shares.** All 28 misses are inside the 0.5% limit; the
  largest was worth HKD 63,700.
- **Two errors at once can be confused.** The one duplicate missed by check 2 copied a genuine trade
  that the desk had also left out. It was flagged as a trade on one side only, under check 1.

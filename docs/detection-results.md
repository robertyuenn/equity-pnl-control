# How well do the checks work?

**Read this first.** The program that invents the data and the checks have the same author. The
results show that the two are consistent with each other. They do not show how the tool would
perform on a real desk.

Reproduce with `.venv/bin/python run_measure.py` (about 25 seconds). It also writes
`output/missed_errors.csv`, the list of every missed error.

**Setup.** 200 synthetic months, seeds 30001 to 30200. Thresholds were chosen on other seeds (10000
to 10099) and were not changed after seeing the tables below. Each month is used twice: once with
one error of each of the ten types planted, so with ten errors in one month and at least two on the
same day, and once clean, with only ordinary small differences between the two sides.

| # | Check | Found of 200 | Recall % | Right breaks | Side effects | False alarms | Precision % | Planted HKD | Missed HKD | Missed HKD % | False alarms, clean months |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Trade on one side only | 200 | 100.0 | 200 | 0 | 0 | 100.0 | 17,299,244 | 0 | 0.00 | 0 |
| 2 | Duplicate trade | 200 | 100.0 | 200 | 0 | 0 | 100.0 | 13,828,331 | 0 | 0.00 | 0 |
| 3 | Wrong quantity or sign | 200 | 100.0 | 200 | 0 | 0 | 100.0 | 53,200,897 | 0 | 0.00 | 0 |
| 4 | Wrong trade price | 151 | 75.5 | 151 | 0 | 0 | 100.0 | 4,309,874 | 15,174 | 0.35 | 0 |
| 5 | Stale close | 192 | 96.0 | 193 | 12 | 38 | 79.4 | 31,040,736 | 43,021 | 0.14 | 47 |
| 6 | Close away from independent price | 146 | 73.0 | 146 | 14 | 116 | 52.9 | 39,694,401 | 1,440,245 | 3.63 | 135 |
| 7 | Vol away from independent vol | 168 | 84.0 | 182 | 6 | 17 | 88.8 | 18,106,015 | 455,708 | 2.52 | 24 |
| 8 | Dividend missed or wrong | 200 | 100.0 | 200 | 0 | 0 | 100.0 | 5,500,650 | 0 | 0.00 | 0 |
| 9 | Expired option still in the book | 200 | 100.0 | 200 | 0 | 0 | 100.0 | 44,568,250 | 0 | 0.00 | 0 |
| 10 | Unexplained P&L above threshold | 126 | 63.0 | 126 | 113 | 195 | 29.0 | 13,432,714 | 920,238 | 6.85 | 254 |

- **Recall**: of the 200 planted errors, how many the right check found, on the right item, while the
  error lasted.
- **Precision**: of all breaks this check raised in the planted months, how many were a planted
  error of its own type. One error can raise more than one right break (check 7: a vol error close
  to the limit can close and open again).
- **Side effect**: a break on the same instrument as another planted error while that error lasted
  or on the day it was corrected, but not the planted error itself. It lowers precision.
- **False alarm**: any other break. Both false alarm columns are totals over 200 months, so 254 for
  check 10 is a little more than one a month.
- **Missed HKD**: the size of the missed errors, each at its largest day.

## Large market moves leave real unexplained P&L

Option lines on the desk's side in the 200 clean months, where nothing is wrong:

| Day | Option lines | Middle (median) unexplained, HKD | Average unexplained, HKD | False alarms, check 10 |
|---|---|---|---|---|
| Index moved up to 2.5% | 26,055 | 624 | 2,139 | 101 |
| Index moved more than 2.5% | 2,226 | 15,327 | 35,568 | 153 |

Sizes ignore the sign. On a large move the price and the vol change together, delta and vega change
on the way, and Greeks from the previous close cannot describe that. This remainder is genuine, not
an error. Only 8% of the option lines fall on such days, but they give 60% of check 10's false
alarms. Another weak spot is expiry: 81 of the 254 came with 3 calendar days or fewer left.

## How to read this

- **Error sizes were drawn at random**, small ones more often. With larger planted errors the recall
  would be higher.
- **The 100% rows are easy cases.** Both sides share the same trade numbers and the control records
  are always right. Real reconciliations have to match trades without a common number.
- **Check 4 misses many errors but little money**: 49 missed, together HKD 15,174. A count and an
  HKD figure can tell different stories.
- **Check 6 is the opposite.** 11 of its 54 misses were the index or its future, and they make up
  52% of the missed HKD, because every option depends on the index close. The largest was an index
  close wrong by 0.3%, inside the 0.5% limit, with an effect of HKD 292,183.
- **Check 10 is the weakest.** An amount added by hand must stand out from ordinary unexplained P&L,
  so 74 of 200 were missed and many honest lines were flagged.
- **The roll-forward is not one of the ten checks, but it shows what check 10 misses.** In all 200
  planted months the desk's roll-forward difference equals the hand-added amount to within 3 cents,
  and it is within 3 cents of zero on every other day. That is by design here: nothing else in the
  invented data can break the roll-forward. Whether to turn it into a check is an open question in
  [DECISIONS.md](../DECISIONS.md).
- **Two errors at once can be confused.** While testing on other seeds, one duplicate was labelled
  as a trade on one side only, because the genuine trade it copied was itself missing.

# Decisions

**Everything in the first three tables is proposed and NOT yet confirmed by the user.** Only the
user can confirm it.

## Thresholds

Values live in [settings.toml](src/pnl_control/settings.toml). A difference must be larger than the
threshold to be reported. They were chosen on seeds 10000 to 10099 only.

| Setting | Proposed | Reason | Status |
|---|---|---|---|
| `trade_price_floor` | 0.01 (HKD or index points) | The desk rounds trade prices to 2 decimals | Proposed, unconfirmed |
| `trade_price_share` | 0.05% of the price | For shares and futures. The larger of floor and share applies | Proposed, unconfirmed |
| `option_price_spreads` | 0.10 of the half-spread | For options: a small part of the market's own bid/offer spread | Proposed, unconfirmed |
| `close_share` | 0.5% | The desk's last price may be a few ticks from the official close | Proposed, unconfirmed |
| `stale_close_share` | 0.1% | An unchanged price while the market moved is extra evidence | Proposed, unconfirmed |
| `index_close_share` | 0.05% (about 10 points) | For the index and its future, stale or not. 3 times the largest ordinary difference on the tuning seeds (0.017%). At the limit the effect on this book is typically HKD 12,000, close to Medium; at 0.5% it would be about HKD 119,000 | Proposed, unconfirmed |
| `vol_spreads` | 1 half-spread | A vol inside the market's own bid/offer spread cannot be called wrong | Proposed, unconfirmed |
| `unexplained_hkd` | HKD 10,000 per line per day | Options only. Greeks are an approximation, so small amounts are normal | Proposed, unconfirmed |
| `unexplained_share` | 20% of the gross components | Options only. Large moves leave a larger honest remainder. Both limits must be passed | Proposed, unconfirmed |
| `unexplained_hkd_linear` | HKD 100 per line per day | Shares and futures only. They have no gamma or vega, so only cents of rounding are normal | Proposed, unconfirmed |
| `roll_forward_hkd` | HKD 1 per line and per day | The desk rounds its P&L to the cent on each line | Proposed, unconfirmed |
| `severity_medium_hkd` | HKD 10,000 | Size of the HKD effect | Proposed, unconfirmed |
| `severity_high_hkd` | HKD 50,000 | Size of the HKD effect | Proposed, unconfirmed |

Checks 1, 2, 3 and 9 are at least Medium even when the HKD effect is small, because a wrong position
also makes the next day's P&L wrong. Also proposed, unconfirmed.

## Changes after the review

The first measurement (seeds 30001 to 30200) raised three questions. A review asked for the changes
below. They were made before looking at any new seed, and measured on seeds 40001 to 40200.

| Change | Why | Status |
|---|---|---|
| 1. A roll-forward difference above HKD 1 is a break of its own, check 11 | Check 10 missed 74 of 200 hand-added amounts; the roll-forward showed all of them. It is near perfect **by design**: in this data nothing else can break the roll-forward | Applied on review, user has not yet confirmed |
| 2. The index and its future have a tighter close limit than shares | Every option depends on the index close. One index close, wrong by only 0.3%, moved the desk's value by HKD 292,183 and was missed | Applied on review, user has not yet confirmed |
| 3. Check 10 on shares and futures uses only a small floor | They have no gamma or vega, so nothing should be left. The share-of-gross rule hid 27 of 91 amounts | Applied on review, user has not yet confirmed |

The planted index errors could not choose the limit in change 2. The smallest planted error is 0.2%,
so on the tuning seeds every limit from 0.02% to 0.2% finds all of them without a false alarm. The
limit comes from the ordinary differences and the HKD effect instead.

## Method choices

| Question | Proposed | Alternative | Status |
|---|---|---|---|
| What does each side open with? | Its own previous close, so an error lasts until the desk corrects it, and the correction shows as an opposite P&L | Start each day from the control book | Proposed, unconfirmed |
| What is the HKD effect of checks 1 to 9? | Desk positions + cash, less the truth, at that close | The effect on one day's P&L only | Proposed, unconfirmed |
| What if checks 10 and 11 meet the same amount? | Both are listed, and check 10 names the check 11 break as the cause | Show only one of them | Proposed, unconfirmed |
| Where is check 11 measured? | Line by line, so that two amounts that cancel cannot hide; what is left is a break of the whole book | Only the total of the book | Proposed, unconfirmed |
| What is compared in check 10? | The P&L the desk reports, less the components from its own data | The control side's unexplained amount | Proposed, unconfirmed |
| When does a break close? | Checks 1 to 9: the day the difference is gone. Checks 10 and 11: never by themselves, a person has to sign them off | Close them after a day | Proposed, unconfirmed |
| What if a price break changes character? | It keeps its first label (stale or wrong) and its ID while it lasts | A new break | Proposed, unconfirmed |
| How does the desk correct a trade? | Cancel the booking and book it again, as in a real ledger | Overwrite the old booking | Proposed, unconfirmed |
| How do options settle? | In cash at the payoff on the expiry close; the line then leaves the book | Settle a day later | Proposed, unconfirmed |
| Vega on expiry day | Zero, as there is no closing vol; the remainder shows in unexplained | Carry the last vol forward | Proposed, unconfirmed |

## Fixed by the specification

| Choice | Reason |
|---|---|
| Options are European, on the index only, multiplier 50 | Black-Scholes fits European options; options on single shares are often American |
| Black-Scholes with a continuous dividend yield, calendar days / 365 | An index pays many small dividends through the year |
| Explain uses Greeks at the previous close | They are known before the day's move |
| Unexplained is always shown and never spread | It is the signal that something needs a question |
| Unexplained is compared with gross components, never net P&L | Net P&L can be close to zero on a day with large gains and losses |
| All data synthetic | No data licence and no other person involved |

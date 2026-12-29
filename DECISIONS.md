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
| `vol_spreads` | 1 half-spread | A vol inside the market's own bid/offer spread cannot be called wrong | Proposed, unconfirmed |
| `unexplained_hkd` | HKD 10,000 per line per day | Greeks are an approximation, so small amounts are normal | Proposed, unconfirmed |
| `unexplained_share` | 20% of the gross components | Large moves leave a larger honest remainder. Both limits must be passed | Proposed, unconfirmed |
| `severity_medium_hkd` | HKD 10,000 | Size of the HKD effect | Proposed, unconfirmed |
| `severity_high_hkd` | HKD 50,000 | Size of the HKD effect | Proposed, unconfirmed |

Checks 1, 2, 3 and 9 are at least Medium even when the HKD effect is small, because a wrong position
also makes the next day's P&L wrong. Also proposed, unconfirmed.

## Questions the measurement raised

Nothing was changed after seeing the results. Each of these needs a decision, and any new limit must
then be measured on seeds that have not been used.

| Question | What was seen | Suggestion | Status |
|---|---|---|---|
| Should the desk's roll-forward difference be a break of its own? | In all 200 planted months it equals the hand-added amount to within 3 cents, and is within 3 cents of zero on every other day. Check 10 missed 74 of those 200 amounts | Yes, with a limit of about HKD 1. Here it is almost perfect by design, because a hand-added amount is the only thing that can break it | Open |
| Should the index and its future have a tighter close limit than a share? | 11 of the 54 closes missed by check 6 were the index or its future, but they were 52% of the missed HKD. One index close, wrong by only 0.3%, moved the desk's value by HKD 292,183 | Yes, or set the limit on the HKD effect | Open |
| Should check 10 use the share-of-gross rule on shares and futures? | They have no gamma or vega, so any unexplained amount is suspicious, yet 27 of 91 were missed | Use only a small floor there | Open |

## Method choices

| Question | Proposed | Alternative | Status |
|---|---|---|---|
| What does each side open with? | Its own previous close, so an error lasts until the desk corrects it, and the correction shows as an opposite P&L | Start each day from the control book | Proposed, unconfirmed |
| What is the HKD effect of checks 1 to 9? | Desk positions + cash, less the truth, at that close | The effect on one day's P&L only | Proposed, unconfirmed |
| What is compared in check 10? | The P&L the desk reports, less the components from its own data | The control side's unexplained amount | Proposed, unconfirmed |
| When does a break close? | Checks 1 to 9: the day the difference is gone. Check 10: never by itself, a person has to sign it off | Close check 10 after a day | Proposed, unconfirmed |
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

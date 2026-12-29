# Decisions

**Everything in the first two tables is proposed and NOT yet confirmed by the user.** Only the user
can confirm it.

## Thresholds

Values live in [settings.toml](src/pnl_control/settings.toml). A difference must be larger than the
threshold to be reported.

| Setting | Proposed | Reason | Status |
|---|---|---|---|
| `trade_price_hkd` | HKD 0.01 | The desk rounds trade prices to 2 decimals | Proposed, unconfirmed |
| `trade_price_share` | 0.05% | Larger limit for expensive items; the larger of the two applies | Proposed, unconfirmed |
| `close_share` | 0.5% | The desk's last price may be a few ticks from the official close | Proposed, unconfirmed |
| `stale_close_share` | 0.1% | An unchanged price while the market moved is extra evidence | Proposed, unconfirmed |
| `vol_points` | 1 vol point | Honest estimates differ by about 0.3 points in this simulation | Proposed, unconfirmed |
| `unexplained_hkd` | HKD 5,000 per line | Greeks are an approximation, so small amounts are normal | Proposed, unconfirmed |
| `unexplained_share` | 10% of the components | Large moves leave a larger honest remainder; both limits apply | Proposed, unconfirmed |
| `severity_medium_hkd` | HKD 10,000 | Size of the P&L effect | Proposed, unconfirmed |
| `severity_high_hkd` | HKD 50,000 | Size of the P&L effect | Proposed, unconfirmed |

Checks 1, 2, 3 and 9 are at least Medium even when the HKD effect is small, because a wrong position
also makes the next day's P&L wrong. Also proposed, unconfirmed.

## Method choices

| Question | Proposed | Alternative | Status |
|---|---|---|---|
| What does each day start from? | The control book: yesterday's errors count as corrected overnight | Let errors run on, and also show the next day's reversal | Proposed, unconfirmed |
| Which vol and price enter the desk's explain? | Control marks at the open, the desk's marks at the close | The desk's marks at both ends | Proposed, unconfirmed |
| What is compared in check 10? | The P&L the desk reports, less the components from its own data | The control side's unexplained amount | Proposed, unconfirmed |
| How do options settle? | In cash at the payoff on the expiry close; the line then leaves the book | Delivery of shares | Proposed, unconfirmed |
| Vega on expiry day | Zero, as there is no closing vol; the remainder shows in unexplained | Carry the last vol forward | Proposed, unconfirmed |

## Fixed by the specification

| Choice | Reason |
|---|---|
| Black-Scholes, no dividend yield, calendar days / 365 | Options are European, on shares that pay no dividend |
| Explain uses Greeks at the previous close | They are known before the day's move |
| Unexplained is always shown and never spread | It is the signal that something needs a question |
| All data synthetic | No data licence and no other person involved |

# FundingPips daily reset — evidence, limits and the support question

## 2026-12-27 update · current 2 Step Pro countdown

Two signed-in Match-Trader 2 Step Pro Phase 1 dashboards (one ongoing, one archived) counted down to 22:00 UTC on December 28. At 23:25:21 UTC on December 27 the ongoing evaluation displayed 22:34:39 remaining. Repeated readings agreed within one second, matching the [published winter schedule](https://help.fundingpips.com/hc/en-us/articles/34502027344017). The daily and fixed-floor amounts on the ongoing evaluation agreed to the cent with the reconstructed display case. No provider writes or account identifiers in this record.

PR #355 uses one published countdown in the Risk Center and retires the historical 20:00 UTC hint for these winter estimates. It does not rewrite saved overrides, change the verified reference policy, authorize alerts or enable execution. A countdown does not demonstrate the precise instant the provider takes its equity sample. Check both sides of rollover before using that as evidence for automated actions. Summer switch dates, other platforms and Standard accounts were not independently verified in this observation.

## Historical observations (read-only, owner's own FundingPips dashboard)

| Date (UTC) | Account | Platform | Dashboard said | Next reset |
|---|---|---|---|---|
| 2026-11-30 ~01:43 | 2-Step Standard, Phase 1, $100K | Match-Trader | "Resets in 18:16:58" | ≤ 20:00:13 UTC |
| 2026-12-03 13:09:59.9 | 2-Step Pro, Phase 2, $50K | Match-Trader | "Resets In: 06:50:00" | 20:00:00 UTC |
| 2026-12-03 13:10:20.0 | 2-Step Pro, Phase 1, $100K | Match-Trader | "Resets In: 06:49:40" | 20:00:00 UTC |

Browser time zone was America/Los_Angeles (20:00 UTC = 12:00 there), so this is not a local-midnight countdown.
FundingPips' help article for 2-Step Standard says the reset is 00:00 "platform time", UTC+2 in winter and UTC+3
in summer — 22:00 UTC in winter, two hours later than the dashboard.

## What the earlier readings did and did not prove

- Proves: on these dates the dashboard countdown for these two programs on Match-Trader ended at 20:00 UTC.
- Does not prove: that "Today's Starting Equity" is taken at that instant; anything about summer; anything about
  1-step, instant-funding or funded (master) accounts; anything about MT5 or cTrader accounts.

## What TaliTrade does with it (`backend/app/services/matchtrader_api/progress.py`, `reset_conflict`)

| Situation (FundingPips account) | Result |
|---|---|
| Winter, 2-phase evaluation, saved reset = 20:00 UTC (or 00:00 Asia/Dubai) | Can be verified (if the opening figures are) |
| Winter, 2-phase evaluation, any other saved reset | Estimate — "differs from the firm's dashboard" |
| Winter, any other program | Estimate — "not observed for this account type" |
| Summer (EU or US clocks on summer time) | Estimate — "not observed in summer" |
| Clock-change weeks | Estimate — existing "reset uncertain" |

An estimate is never alert-eligible. Saved reset settings are never changed by TaliTrade.
**Discipline requirement:** a "verified" achievement may only use daily figures whose reference status is
`verified` with `reset_uncertain` and `reset_conflict` both false.

## Message for FundingPips support (ready to send)

> Hello, I use FundingPips on Match-Trader (2-Step Standard and 2-Step Pro). Could you confirm, for each of your
> account types and platforms:
> 1. The exact time the daily loss limit resets, with its time zone or UTC offset.
> 2. Whether that time moves with daylight saving time, and if so on which dates (EU or US calendar).
> 3. Whether it differs between account types (1-Step, 2-Step Standard, 2-Step Pro, funded/master) or between
>    platforms (Match-Trader, MT5, cTrader).
> 4. Whether "Today's Starting Equity" is recorded at that same instant.
> 5. Whether the "Resets In" countdown on the account dashboard is the authoritative reset time.
> Your help article says 00:00 platform time (UTC+2 in winter, i.e. 22:00 UTC), but my dashboard countdown on
> 3 December ended at 20:00 UTC. Thank you.

Evidence to keep with the answer: the reply itself (screenshot or email), its date, and the account types it covers.

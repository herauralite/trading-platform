# Revision 2.1 rules onboarding (founder beta, local candidate)

## What the trader answers

Up front: **phase, profit target, daily loss and maximum loss** (plus starting size and, for another firm, the
number of phases). Everything about *how* a limit is measured (daily basis, reset time and zone, drawdown method
and reference) is under **Advanced details (optional)**.

Without the advanced details the limits are saved as percentages and shown as **Limits unverified**. The existing
progress service already reports such limits as not measurable, so there is no room-to-trade figure and no alert.
Limit alerts stay off for every account (`limitAlerts:false`).

## Published firm rules (presets)

Offered as a starting point the trader reviews. They are stored as provenance (`profile.preset`) only when the
confirmed values exactly match. Edited values are the trader's own. Nothing is inferred from the broker
connection, the balance or the trading history. The broker name and platform host only **suggest** the firm.

| Program | Profit target | Daily loss | Maximum loss | Sizes | Source (read 2026-12-18) |
|---|---|---|---|---|---|
| FundingPips 2 Step Standard | 8% Phase 1, 5% Phase 2 | 3% or 5% (checkout choice, asked) of the higher of the day's starting balance or equity | 10% of starting size, static | $5K–$100K | https://help.fundingpips.com/hc/en-us/articles/34501809112081 |
| FundingPips 2 Step Pro | 6% each phase | 3% of the higher of the day's starting balance or equity | 6% of starting size, static | $5K–$200K | https://help.fundingpips.com/hc/en-us/articles/34502027344017 |

For both evaluations a fixed floor is checked against the lower of balance and equity. Either touching the floor counts. A fresh measurement is still required.

Left unconfirmed:

- **Reset time and zone.** The help center says "00:00 Platform Time" without naming a zone. The repo's own
  evidence (`docs/FUNDINGPIPS_RESET_EVIDENCE.md`) recorded dashboards ending at 20:00 UTC.
- **Master (funded) limits.**
- Other programs.

To update a preset, re-read the official article, change `FIRM_PRESETS` in `frontend/revision-2-1/entry-data.js`,
bump `checked`, and update the tests that pin the values.

## "Show me how" key guide

There are five simulated screens built from plain text. They contain no input fields, and the only token shown
is `SAMPLE-0000-NOT-A-REAL-KEY`. The guide can be skipped and navigated with the keyboard (Back/Next, arrow keys,
Skip). Focus moves to each step heading, and the guide returns focus to the token field when it closes.

Steps follow Match-Trader's trader guide (https://match-trader.com/mcp-for-traders/, read 2026-12-18; the page
shows no date):

- tokens are created in the API Access view;
- each token works for one trading account and carries a name the trader sets;
- access is granted per function group (Account, Market data, Portfolio, Trading);
- tokens last up to one year and can be revoked;
- brokers can switch API access off.

Not stated there, so the guide says menus can differ by firm:

- the menu path;
- how the token is copied;
- the exact mapping of TaliTrade's read calls to function groups. The guide's "Account and Portfolio, Trading off"
  is TaliTrade's read-only requirement and still needs checking on a real Match-Trader screen.

## Data and rollback

- `Profile.preset` is an optional, strictly validated field. Old clients ignore it, and no migration is needed.
- `detected.platform_host` is added to the setup read. It is a hint only, and it is `null` when unverified.
- Roll back the frontend first. Keep compatible readers for both preset metadata and the lower-of-two static rule. Do not downgrade persisted profiles or silently substitute one observation. Backend rollback requires a reviewed compatibility patch if new profiles exist.
- New host hints and writes using preset metadata or the lower reference require single-founder eligibility. Existing profile operations remain available.

## Local preview

```
cd frontend && node revision-2-1/onboarding-preview.mjs
open http://127.0.0.1:5288/founder-beta?scenario=new
```

Scenarios: `new`, `draft`, `saved`, `other` and `empty`. All are synthetic. The server binds to 127.0.0.1 and
contacts nothing else.

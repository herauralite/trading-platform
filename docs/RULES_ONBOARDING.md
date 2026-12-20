# Revision 2.1 rules onboarding (founder beta, local candidate)

## What the trader answers

Up front: **phase, profit target, daily loss and maximum loss** (plus starting size and, for another firm, the
number of phases). Everything about *how* a limit is measured (daily basis, reset time and zone, drawdown method
and reference) is under **Advanced details (optional)**.

**Account sync is independent of the daily reset.** Keep the broker's own sync status and
show only fresh measurements. A missing reset prevents daily loss calculations. Overall
drawdown remains visible when independently measured. A partial profile cannot produce
a combined room-to-trade figure. This change does not enable limit alerts.

**Add limit details** opens the limits editor directly for a saved, otherwise valid account.
In Profile, **Phase & limits** still opens the saved summary first. The new **Add account**
action opens the same read-only Match-Trader flow as Accounts. Neither path saves a rule
or connects another account without explicit input.

## Daily reset evidence, reviewed December 19, 2026

Suggestions require the selected program, matching broker and masked login, active USD
account and valid terms. They expire January 19, 2027 UTC pending recheck. Suggestions fill
empty fields on entry to the editor. A saved clock or measurement basis takes precedence.
Review and confirmation remain mandatory. Never infer a clock from the device time zone.

| Program | Handling | Evidence |
| --- | --- | --- |
| Pipster, including funded Entry | 17:00 America/New_York, opening equity. Entry evaluation has no daily reset. | [Loss limits](https://www.pipster.io/faq) |
| E8 Pro, One and Classic with daily loss | Midnight server time. Fixed percentage of initial size measured from the new day's starting balance. Europe/Athens represents the seasonal offsets. Its exact switch dates are unconfirmed, so withhold this daily row in March and October 24 through November 10 UTC. The date ranges are conservative product safeguards. | [Daily drawdown](https://help.e8markets.com/en/articles/11769446-daily-drawdown) and [server clock](https://help.e8markets.com/en/articles/10305202-server-time) |
| FundingPips Standard and Pro two-step evaluations | Offer the observed winter 20:00 UTC countdown only as a manual confirmation shortcut. Published hours conflict. Keep the existing program, season, opening evidence and pilot checks. | [Dashboard observations](FUNDINGPIPS_RESET_EVIDENCE.md) |
| Other or unmatched accounts | Leave clock fields editable. Unsupported programs and trials gain no new limit coverage. | Account agreement required |

E8 One's dynamic maximum remains reference-only. Free trials retain their separate flow.
No existing account is rewritten. For rollback remove the UI suggestions first and keep
the server's clock guard for profiles already saved with the seasonal proxy.

The profile picture first uses the approved Telegram login image. If missing or unreachable,
the founder workspace makes one session-bound request to `GET /auth/me/avatar` per source.
The server checks the exact founder, limits requests and returns a small re-encoded JPEG
or an empty result. No user-supplied identity, arbitrary URL, shared cache or local storage.
When no photo is accessible, initials remain. Verify photo, saved rules, self-service linking
and sync on an authorized founder session before accepting live behavior.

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

- **Reset time and zone.** The help center gives midnight platform time. The exact cutover is disputed. The repo's own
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

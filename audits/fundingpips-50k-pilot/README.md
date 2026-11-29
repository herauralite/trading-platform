# 10-trading-day pilot: FundingPips $50K account vs TaliTrade

A local template for comparing, once per trading day, what FundingPips shows with what TaliTrade shows
for the **separate $50K FundingPips audit account**. This is not the $100K Match-Trader demo
account used for the ledger fix; don't mix readings from the two.

Files:

| File | Use |
| --- | --- |
| `audit-template.csv` | One row per reading. Copy it to `audit.filled.csv` before filling it in. |
| `.gitignore` | Keeps `*.filled.csv` (your account's figures) out of git. |

Keep tokens, logins, account numbers and screenshots that show them out of these files. A reading
needs only figures and times.

## 1. Program rules: verify before treating anything as confirmed

Fill in the "Your account" column from your FundingPips dashboard or purchase receipt. A default from
the table counts as confirmed only after you have checked it against your own account. Rules change.
The 10% Phase 1 target, for example, stopped being offered on 24 July 2026.

| Rule | FundingPips documentation (2 Step Standard, read 2026-11-29) | Your account | Confirmed? |
| --- | --- | --- | --- |
| Program | 2 Step Standard (other models differ: 2 Step Pro 3 % / 6 %, 2 Step Flex 4 % / 12 %, Zero trails) | | ☐ |
| Starting size | $50K is an offered size | | ☐ |
| Phase / target | Phase 1: 8 %, Phase 2: 5 %; minimum 3 trading days unless the 3 % daily option was bought | | ☐ |
| Daily loss option | 3 % or 5 %, chosen at purchase | **3 %** (confirmed by the owner, 2026-11-29) | ☑ |
| Daily loss baseline | **Higher of opening balance or opening equity** for the day. Equity may not fall more than the limit below it, floating P&L included | | ☐ |
| Daily reset | 00:00 Platform Time: UTC+3 in summer (21:00 UTC), UTC+2 in winter (22:00 UTC). **The page doesn't say which daylight-saving calendar sets the switch dates** | | ☐ |
| Max loss | 10 % of starting size, static; equity or balance may not touch it at any time | | ☐ |
| Inactivity | Breach after 30 calendar days without a fully closed trade | | ☐ |

Source: [FundingPips help centre, 2 Step Standard, Account Violations](https://help.fundingpips.com/hc/en-us/articles/34501809112081-2-Step-Standard#violations).
If your account is another model, use that model's page and record it in the `program` column.

### How TaliTrade's setup maps to these rules, and where it can only approximate

- **Max loss** → static drawdown, measured on **equity**, 10 % of the starting size. This can be measured exactly.
- **Daily loss** → in account setup choose *Daily limit measured from: Higher of start-of-day balance or equity*,
  the percent you bought, reset `00:00`, zone `Europe/Athens`. TaliTrade then measures room against
  max(opening balance, opening equity), and the card shows how sure it is of that reference:
  - **Verified**: nothing was open at the reset (opening equity = opening balance, rebuilt from history), or you
    recorded the firm's own opening figures for that day. Only verified, fresh figures could ever feed an alert.
  - **Estimated**: a position was open at the reset; opening equity is taken from the nearest balance reading
    within 15 minutes. Room is shown, with no percentage and no limit status. Count these readings as approximate.
  - **Reference stale** / **No opening reference**: the nearest reading was more than 15 minutes from the reset, or
    there was none. No room is shown.

  Choosing *start-of-day balance* instead understates the firm's limit whenever a position held over the reset
  was in profit at the reset. Don't use it for this account.
- **Reset zone** → `00:00 Europe/Athens` matches FundingPips' documented UTC+2/UTC+3 platform time on every day
  where the EU and US daylight-saving calendars agree. The page doesn't name the switch dates. On the few weeks a
  year when the two calendars differ (in 2027, firm days 15–28 March and 1–7 November), TaliTrade marks the reference
  **Estimated** and gives the reason under "How it’s measured". On those days set `reset_status = approximate`
  and write down the reset time the firm's dashboard countdown shows.

## Still unconfirmed: leave these marked until there is evidence

| Item | Status | What settles it |
| --- | --- | --- |
| Seasonal switch dates for UTC+2 / UTC+3 platform time | UNVERIFIED | FundingPips support, or the date the dashboard countdown moved |
| How the live demo account's $100,000 opening credit is classified in its ledger (a separate investigation, not the $50K pilot) | UNVERIFIED | The entry's exact type, amount and UTC time, plus the account opening date |

Record `daily_loss_option_pct = 3` (confirmed). Keep `program` as `UNCONFIRMED` until checked and `reset_status` as `missing` until the switch dates are known.
In this release TaliTrade does not guess what an undocumented opening entry is: on the demo account it stays an unknown entry, so the target and drawdown
cards read Unconfirmed with no percentage and no breach, and "How it’s measured" names it as a possible opening balance.
Estimated, stale and missing daily references are never eligible for alerts, whatever these turn out to be.

## Turning the pilot on and off (one account only)

The reset reference is **off for every account** unless its connection is listed in the backend variable
`TALITRADE_FIRM_RESET_PILOT`, as `<connection id>:<owner's TaliTrade user id>`. An entry only counts when that
user really owns that connection, so it can't switch the feature on for anyone else. While a connection is not
listed: no balance readings are kept for it, the worker records no reference, the daily rule shows "Not available
yet", the opening-figures form doesn't appear, the save endpoint refuses (403), and setup doesn't offer the rule.

- **Find the ids** (read-only, in the production database console):
  `SELECT id, user_id, broker_name, account_type, created_at FROM mtapi_connections WHERE status <> 'disconnected' ORDER BY id;`
  Pick the row for the $50K FundingPips account. Use its `id` and `user_id` exactly as shown. Don't put either in this repo.
- **Turn on:** set `TALITRADE_FIRM_RESET_PILOT=<connection id>:<user id>` on the backend service. Then, in account setup,
  set the daily loss rule to 3 % of the *higher of start-of-day balance or equity*, reset 00:00 Europe/Athens.
- **Turn off:** delete the variable (or remove that entry). **This needs a restart:** the running process only reads
  the new value when it starts. On Railway, saving a variable redeploys the service with the same code (no code
  deploy), which has taken about a minute here. From then on nothing new is recorded and the rule shows "Not available
  yet". Already recorded readings and references stay in the database and come back if the pilot is turned on again.

## Day one: the exact fields to compare

### Before the reset (5 minutes)

1. Write down the time on the FundingPips reset countdown and your computer's UTC time.
2. Note whether any position is open. If one will be held over the reset, write its symbol, side and the floating P&L
   shown just before the reset.
3. Confirm the TaliTrade worker is running: the dashboard header says "synced … ago" within the last minute. You
   don't need to keep the dashboard open after this; TaliTrade records the reference on its own.

### At the reset (the first 2 minutes after it)

4. On FundingPips, write down exactly as shown: the time the daily figures changed, the day's **opening balance**,
   the day's **opening equity** (if shown), the **daily loss baseline** and **floor** (if shown).
5. In TaliTrade, open **Trading Rules → Today's opening figures**. Write down the status ("Daily reference: …") and
   the amount.
6. If a position was held over the reset, choose **Enter FundingPips figures**. Type the opening balance and opening
   equity exactly as FundingPips shows them, and the time it shows (optional). Choose **Review** and check the review
   lists the right firm day, the reset time, the source "FundingPips dashboard, entered by you" and the values you
   entered. Then choose **Save figures**. The status should become **Confirmed from your figures**. If you mistype,
   choose **Correct figures** and save again; the new figures replace the old.
7. If nothing was open at the reset, don't enter anything. TaliTrade's reference should already read **Verified**.
   Compare its amount with the firm's opening balance (they should match to the cent).

### During the session (once with a position open, once after your last close)

8. Within 60 seconds of each other: FundingPips **equity**, **daily loss room** (or equity and floor), **max loss
   room**, then TaliTrade's three cards and the daily card's "How it’s measured" lines (reference, source, reference
   time, limit and floor).
9. Record differences as firm minus TaliTrade, as in section 2.

Copy each figure from the firm's dashboard **as shown**, rounded or not. The table below says where each one goes.

| # | FundingPips (as shown) | TaliTrade | CSV columns | Match rule |
| --- | --- | --- | --- | --- |
| 1 | Time the firm's daily figures reset (countdown reaching zero, or the time beside the day's figures) | "the 00:00 Europe/Athens reset (… UTC)" under How it’s measured | `reset_observed_utc`, `tt_reset_at_utc` | Same minute |
| 2 | Day's opening balance | "balance $…" in the opening reference line | `firm_opening_balance`, `tt_opening_balance` | Within $0.01 |
| 3 | Day's opening equity (if shown) | "equity $…" in the opening reference line | `firm_opening_equity`, `tt_opening_equity` | Within $0.01 when verified; an estimate only needs to be close |
| 4 | Daily loss baseline (the higher of 2 and 3) | "Opening reference $…" | `firm_daily_baseline`, `tt_reference_amount` | Within $0.01 when verified |
| 5 | Daily loss floor (equity may not go below) | "floor $…" in the limit line | `firm_daily_floor`, `tt_daily_floor` | Within $0.01 when verified |
| 6 | Room left today (equity − floor), or derive it from the firm's equity and floor | Card headline "$… left" | `firm_daily_room`, `tt_daily_room` | Within $0.01, readings ≤ 60 s apart |
| 7 | Current equity | Equity tile on the dashboard | `firm_equity`, `tt_equity` | Within $0.01, readings ≤ 60 s apart |
| 8 | Positions open at the reset (from your own trade list) | "nothing was open" / "a position was open" | `positions_over_reset`, `tt_reference_source` | Same answer |
| 9 | — | Card status: Within limit / Estimated / Reference stale / No opening reference | `tt_daily_status`, `tt_reference_status` | Record as shown |
| 10 | — | "Reference time …" | `tt_reference_at_utc` | Record as shown |

Then the max loss and target cards as before (`firm_max_floor`/`firm_max_room` against `tt_max_room`, and so on).

### Worked example (made-up numbers, same arithmetic as TaliTrade's tests)

The $50K 2-Step pilot account with its confirmed 3 % daily option. A gold long was held over the 00:00 reset.

- At the reset the firm shows opening balance **$50,000.00** and opening equity **$51,200.00** (the long is $1,200 up).
- Baseline = max(50,000.00, 51,200.00) = **$51,200.00**. Limit = 3 % × 51,200.00 = **$1,536.00**. Floor = 51,200.00 − 1,536.00 = **$49,664.00**.
- Mid-session the firm shows equity **$50,900.00**. Room = 50,900.00 − 49,664.00 = **$1,236.00**; $300.00 of the limit is used (19.5 %).
- TaliTrade before you enter the firm's figures: its first balance reading was 2 minutes after the reset, at equity
  $51,180.00. Its reference is **Estimated**: $51,180.00, limit $1,535.40, floor $49,644.60, room **$1,255.40**.
  Row: `match = approximate`, `approx_reason = estimated_reference`, `diff_daily_room = 1236.00 − 1255.40 = −19.40`.
- After you enter the firm's opening figures under Trading Rules (step 6), the reference reads **Confirmed from your
  figures**: room **$1,236.00**, diff 0.00, `match = yes`.
- For comparison, the balance-only setting would count only losses since the reset (none: the long is still $900 up)
  and show **$1,500.00** left (3 % of the $50,000 opening balance). That's **$264.00 more than the firm allows**, because the $300 given back from the
  opening equity high counts against the firm's limit.

### Account settings that still need your confirmation

Check each one against your FundingPips dashboard or receipt, then tick it in section 1:

1. Program and model (2 Step Standard, or another model with different limits).
2. Current phase and its target (Phase 1: 8 %, Phase 2: 5 %).
3. Starting size: exactly $50,000.
4. Daily loss option: **3 %** (confirmed 2026-11-29).
5. The daily baseline really is the higher of opening balance and opening equity for your model.
6. Reset time: the countdown on the firm's dashboard, and the date it moved (or will move) between UTC+2 and UTC+3 (UNVERIFIED).
7. Max loss: 10 % static, measured on equity as well as balance.
8. Whether the firm's dashboard shows the day's opening balance and opening equity (needed to verify estimated days).

## 2. Each trading day

Take readings at the same moments each day: (a) just after the reset, (b) once mid-session with a position open
if you trade, (c) at your last close. For each reading:

1. Note the time (UTC) before you look. Then read the firm's dashboard and write the time it shows, if it shows one.
2. Within a minute, open TaliTrade and record the three cards (target, daily loss room, drawdown room), each status label,
   and the "Checked …" time above the cards. Open "How it’s measured" on the target card and copy the reconciliation line.
3. Write differences as firm minus TaliTrade. A difference within one cent counts as a match.
4. When they differ, give one `mismatch_reason` code (below) and a sentence in `notes`. If you can't tell why, use
   `unknown`. Never leave a mismatch blank.

A reading is **approximate** when either side wasn't exact: a firm figure rounded on screen, equity read while prices
moved, readings more than 60 seconds apart, or a known model difference (above). Say so in `approximate` and
`approx_reason`, and don't count it as a pass or a fail.

## 3. Columns

| Column | Meaning |
| --- | --- |
| `trading_day` | 1–10, counted in the firm's trading days |
| `firm_day` | The firm's trading date (Platform Time), YYYY-MM-DD |
| `reading` | `after_reset`, `mid_session`, `last_close` or `other` |
| `observed_at_utc` | When you started the reading, ISO 8601 UTC |
| `firm_shown_at` | The timestamp on the firm's screen, as shown, or blank if it shows none |
| `talitrade_checked_at` | The "Checked …" time on the TaliTrade dashboard |
| `program`, `phase`, `starting_size`, `daily_loss_option_pct` | As confirmed in section 1 |
| `reset_time`, `reset_zone` | What you entered in TaliTrade (e.g. `00:00`, `Europe/Athens`), or blank |
| `reset_status` | `confirmed` (firm told you the exact time and switch dates), `approximate`, or `missing` |
| `reset_observed_utc` | When the firm's daily figures actually reset that day, if you saw it |
| `positions_over_reset` | `yes` / `no` |
| `firm_balance`, `firm_equity` | From the firm's dashboard |
| `firm_opening_balance`, `firm_opening_equity` | The day's opening figures the firm shows, if it shows them |
| `tt_reset_at_utc` | The reset time under the daily card's How it’s measured, in UTC |
| `tt_equity` | TaliTrade's equity tile |
| `tt_opening_balance`, `tt_opening_equity`, `tt_reference_amount` | The opening reference line under How it’s measured |
| `tt_reference_status` | `verified`, `estimated`, `stale` or `missing` (card status: Within limit and the like / Estimated / Reference stale / No opening reference) |
| `tt_reference_source` | `nothing open at reset`, `firm figures`, `reading after reset` or `reading before reset` |
| `tt_reference_at_utc` | "Reference time …" |
| `tt_daily_floor` | "floor $…" in the limit line |
| `firm_daily_baseline`, `firm_daily_floor`, `firm_daily_room` | Daily loss figures as the firm shows them |
| `firm_max_floor`, `firm_max_room` | Max loss floor and room left |
| `firm_target_progress` | Profit toward the phase target, as the firm shows it |
| `firm_trade_count` | Closed trades the firm lists for the account |
| `tt_balance` | Balance TaliTrade shows |
| `tt_daily_room`, `tt_daily_status` | Daily loss card |
| `tt_max_room`, `tt_max_status` | Drawdown card |
| `tt_target_current`, `tt_target_status` | Target card |
| `tt_recon_status`, `tt_recon_difference`, `tt_trade_count` | From the reconciliation line under "How it’s measured" |
| `diff_daily_room`, `diff_max_room`, `diff_target` | Firm minus TaliTrade |
| `match` | `yes`, `no` or `approximate` |
| `approximate`, `approx_reason` | `yes` / `no`, then why |
| `mismatch_reason` | A code from the list below |
| `notes` | One sentence |

### `mismatch_reason` codes

`none` · `reset_time_unknown` · `reset_zone_switch` · `equity_baseline` (firm used opening equity) ·
`positions_over_reset` · `history_importing` · `ledger_unknown_entry` · `opening_credit` · `timing_skew` ·
`firm_rounding` · `stale_balance` · `setup_mismatch` (TaliTrade setup differs from the confirmed rules) ·
`estimated_reference` (TaliTrade's opening equity came from a reading near the reset) · `talitrade_bug` · `unknown`

## 4. At the end of the 10 days

Count the readings that match, the approximate readings (with their reasons), and the mismatches (by code). Any
`talitrade_bug` or `unknown` mismatch on the drawdown or daily loss card blocks treating those figures as trusted.

# Guardian private Telegram pilot

Only the sole numeric founder in the existing founder gate can opt in through a signed private Telegram webhook. The API sync worker must be enabled. No new environment variables or broker calls. No changes to trading, market preferences or subscription defaults.

- /guardian_on starts monitoring new Match-Trader sequences across active logins.
- /guardian_test requests a labeled private timing probe. /guardian_status reports the last Telegram acceptance latency and configured sync intervals. Device receipt is separate.
- /guardian_off disables Guardian only. /stop disables both Guardian and general subscriptions.

Three same-symbol losing intervals must end within ten minutes, with both waits at most 90 seconds. Partial and overlapping closes count together. No inference of intent. Only the latest interval qualifies. Require recent, contiguous imported coverage and fresh positions, skip ongoing exposure in that symbol, stale or ambiguous records and histories over 100 fills in 30 days. No replay of events before subscription or linking. Receipt claimed before delivery means at most one attempt. A network error may lose an alert. Trade history can lag the broker by a full polling cycle or longer. No promise of delivery before re-entry.

The startup schema step adds telegram_guardian_pilot with consent, command sequencing and latest timing values. Existing private receipts store deduplication keys. Use /guardian_off to disarm before rollback. Restore the prior service deployment and leave the additive table dormant. Do not drop history. Acceptance requires synthetic disposable Postgres, isolated Telegram transport, exact head CI and independent review before founder-only release. Never use real trades to test.

## Fast monitoring · private opt-in

After /guardian_on, send /guardian_fast to target one unfiltered read of active positions per account every 4.4 seconds after observing open positions and every six seconds when flat. These intervals are scheduling targets, not delivery guarantees. The immediate detector uses the current position snapshot and confirmed incremental closes. It never waits for a personalized model or an advisory review. A reduction or disappearance requests one incremental history read. A roughly 30-second fallback catches round trips between observations. Full balance, pending order, reconciliation and ledger passes continue. A fast participant's live quote target is at least 15 seconds to preserve shared broker capacity. No new trading permissions. Account budgets, backoff, contention and delayed broker publication can extend these targets.

The first fresh, positive open net P&L observation can produce one reminder per linked position. This includes positions already profitable when monitoring starts. Missing net values do not qualify. A receipt is claimed before sending. A delivery failure can therefore lose a reminder. An existing trailing distance is acknowledged. No order is modified. /guardian_slow stops profit reminders and restores ordinary scheduling. /guardian_off disables both. Stop commands cannot recall in-flight requests.

Use /guardian_probe once to request a clearly labeled test after the next fresh position snapshot on any eligible account. It expires after 90 seconds. /guardian_status reports the latest probe delay, most recent observed positive sample to Telegram acknowledgement, and up to 40 process-local gaps between observed fresh position samples across eligible accounts. A sample gap includes missed observations. These are not device receipt times. Real close latency remains separate.

Startup adds nullable fast_since, probe_at, probe_ms and profit_ms columns to the existing pilot table. Rollback via /guardian_slow and verify status before restoring the #254 service. Leave the additive columns dormant. Never simulate trades on a live account to measure latency.

Fast polling pauses during queued backfill or reconciliation and resumes after recovery. While the fast monitor is active, background market reads may use the live chart global share, retaining endpoint ceilings, the reserved sync share and retry gates. This temporary allowance expires without fresh worker activity.
During catch-up, market calls temporarily yield above 40% of the account budget so background reads can progress under the 50% ceiling. Quote updates may be delayed.

## Browser entry guard and fast monitoring

The FundingPips and E8 browser guards activate, pair and report no pause only while fast monitoring is running. /guardian_slow, a history import, a stopped worker or an exhausted request budget pauses recognized entries in paired browsers. Exits, cancellations and stop edits are never paused. For guarded FundingPips accounts, fast passes also read ledgers about every 30 seconds.

**Who it runs for.** Set `TALITRADE_GUARDIAN_OWNER` to one numeric Telegram ID. It controls check-ins, fast monitoring, the entry guards and E8 trial setup, and gives no access to Discipline. Any other value turns Guardian monitoring off. While it is unset, the original founder setting `TALITRADE_DISCIPLINE` still applies. Opting in with /guardian_on and /guardian_fast is still required.

**What the browser guard cannot do.** It pauses recognized entry buttons in one paired browser profile. It enforces nothing at the broker. Removing the pairing, turning off the extension, private windows, other browsers, apps, API access, keyboard shortcuts, external charts and pending orders all bypass it. Order tickets in frames of the FundingPips platform page follow the main page's decision. Embedded E8 frames stay paused.

**After a close.** A close, reduction or exit started in the paired browser is never blocked. It ends the current clearance in every tab, and entries wait until positions and trades have been read again. A stop-loss, take-profit or close from another device is found only by the next read, so a new entry in the first seconds after it may not be paused.

**A loss beside an open position.** A realized loss counts when it closes, even if a position opened with it is still open. A gain counts only when the whole group is closed.

**Temporary E8 pilot limitation.** Entries stay paused while any E8 position is open. The guard needs equity under 8 seconds old while exposed. Fast monitoring reads it about every 33 seconds, and the 30 requests a minute allowed per account cannot support the higher rate. The limit stays at 8 seconds. Lift this only when the provider confirms a higher request allowance, or another equity feed is approved, and the faster cadence is measured.

## Optional Telegram pause and trade review

This candidate defaults off. The live founder pilot remains independent. Only after independent review, green CI, private acceptance and scoped founder authorization may the operator set TALITRADE_GUARDIAN_REVIEW_ENABLED=true on the bot backend. This also requires the existing single-founder allowlist, enabled sync worker and private Guardian opt-in. Do not enable general Discipline or cross-account personalization for this flow.

An eligible loss warning offers **Pause 5 min** or **Review**. The pause is voluntary. It cannot change a broker order or silence urgent warnings. The first tap starts a five-minute reminder, which can end early. The independent scheduler checks every five seconds and skips expiries over two minutes late. The bot offers a link to the authenticated workspace after expiry, early ending or direct review. With multiple accounts the trader must select a login. The link opens a 30-day replay for that account. It does not identify a particular event, create a journal entry, change saved selection or award XP.

An opaque action token is registered asynchronously only after Telegram accepts the alert. There is no added broker call or prerequisite lookup on the immediate path. Very early taps can ask the user to try again. Registration failure leaves the immediate warning and ordinary workspace link available. The callback accepts only the private founder on the signed webhook, with the same active login generation and opt-in. A pause can start within three minutes of registration and a direct review within fifteen. A repeat callback cannot restart a timer. Opt-out, relinking and an inactive connection invalidate pending actions. Already dispatched messages cannot be recalled. The optional table telegram_guardian_reviews stores event references, consent and timer state. Each hour the worker removes offers older than one day. Claims precede sends to avoid duplicate delivery after an ambiguous timeout.

### Acceptance and rollback

- Verify Telegram actually delivers callback_query updates in the isolated bot environment. The existing webhook registration leaves allowed_updates unchanged. See [Telegram Bot API](https://core.telegram.org/bots/api#setwebhook). Do not overwrite a shared subscription during QA.
- Use simulated closes and a private test recipient. Test instant delivery with review storage delayed, repeated taps, restart, opt-out, revoked sessions and reconnect. Verify the resulting link after Telegram sign-in, account selection and stale data. Check the masked suffix against the alert before reviewing. Never place an order for QA.
- Roll back by disabling the review switch and restarting the service. Keep the additive table. Recheck immediate warnings, opted-out users and the ordinary founder link. Disablement does not delete any broker history. Keep disabled until acceptance and release approval.

After review, CI and founder approval, use TALITRADE_GUARDIAN_REVIEW_ENABLED=rehearsal
for the private phone test. Real loss alerts retain their original format in this mode.
Verify the full phone flow before switching to true. The opted-in founder sends
`/guardian_review_test` in the signed private bot chat. It checks webhook metadata
without changing subscriptions and binds a labeled test to one active connection.
The test uses its own timer, shares the real callback and expiry worker, and opens
the usual authenticated account chooser. It creates no alert receipt, order or
trade. This tests buttons and delivery after a tap, not detection or loss latency.

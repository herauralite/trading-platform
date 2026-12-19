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

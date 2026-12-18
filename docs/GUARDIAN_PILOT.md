# Guardian private Telegram pilot

Only the sole numeric founder in the existing founder gate can opt in through a signed private Telegram webhook. The API sync worker must be enabled. No new environment variables or broker calls. No changes to trading, market preferences or subscription defaults.

- /guardian_on starts monitoring new Match-Trader sequences across active logins.
- /guardian_test requests a labeled private timing probe. /guardian_status reports the last Telegram acceptance latency and configured sync intervals. Device receipt is separate.
- /guardian_off disables Guardian only. /stop disables both Guardian and general subscriptions.

Three same-symbol losing intervals must end within ten minutes, with both waits at most 90 seconds. Partial and overlapping closes count together. No inference of intent. Only the latest interval qualifies. Require recent, contiguous imported coverage and fresh positions, skip ongoing exposure in that symbol, stale or ambiguous records and histories over 100 fills in 30 days. No replay of events before subscription or linking. Receipt claimed before delivery means at most one attempt. A network error may lose an alert. Trade history can lag the broker by a full polling cycle or longer. No promise of delivery before re-entry.

The startup schema step adds telegram_guardian_pilot with consent, command sequencing and latest timing values. Existing private receipts store deduplication keys. Use /guardian_off to disarm before rollback. Restore the prior service deployment and leave the additive table dormant. Do not drop history. Acceptance requires synthetic disposable Postgres, isolated Telegram transport, exact head CI and independent review before founder-only release. Never use real trades to test.

# Guardian Pro in the founder workspace

The paper path adds optional paper automation to the existing Home risk card, Risk center, open Activity and Profile. Free alerts and Intelligence continue independently. There is no new navigation tab. The original isolated replay remains available through Trade replay. The paper service never places or amends orders, transfers funds, reads execution credentials, or treats a simulation as an actual trade.

An independent, default-off [execution pilot](GUARDIAN_PRO_EXECUTION.md) uses separate permissions and credentials. Paper consent never enables that path.

## Isolated rehearsal

Use a dedicated test database and synthetic identities only. The default build offers the editor and original replay. Server-side watch access requires all of the following.

- Existing Match-Trader API and worker flags, account setup, and `TALITRADE_GUARDIAN_PRO_PAPER_ENABLED=true`.
- A server grant for the session owner. For a private rehearsal set `TALITRADE_GUARDIAN_PRO_GRANTS` to a JSON mapping of synthetic user IDs to timezone-aware expiry timestamps. Alternatively follow [sandbox membership](GUARDIAN_PRO_MEMBERSHIP.md). No price has been set. This work authorizes no remote changes.
- An active, unarchived Match-Trader connection owned by that session. Authentication must use a user session. An extension token is insufficient.
- Fresh, consistent data. To exercise dollar rules use verified USD higher-of daily limits in the existing firm reset pilot. Buffer exits additionally require a supported static overall floor. Stop-only rules do not require a firm reset. Near the daily limit TRIS requires trade history less than 60 seconds old. Default 120-second history polling can cause a pause. Validate freshness and provider capacity in isolated staging before enabling any wider cohort.

Open Guardian Pro and adjust rules. The chart illustrates a single favorable move. It is independent of the account measurements. Review the rules and confirm the selected account, then start the paper watch. Close the app, advance the test feed, reopen the same account, inspect its stop levels and decision history and pause. Simulate a stale input, archive, change of generation or setup, concurrent update or revoked grant. Verify the service pauses, does not silently resume and never touches free alert settings. A second identity must not see or modify the first watch.

## Decisions and storage

1. A session-authenticated GET reads `/guardian-pro/{connection_id}`. A PUT supplies an action, current revision, and, for arm, consent and validated rules. Only the server reads positions, limits, the user and entitlement. A revision conflict requires a reload. Pause before changing an active watch.
2. A separate supervised loop checks due watches using the existing read model. It checks stored data about every five seconds under light load. The optional scheduling change below can bring forward regular history reads. Long and short stops ratchet using the first observed protective distance. Entry is before costs. Trades with missing or unknown initial risk cannot be trailed. Up to 200 positions are supported.
3. The first account-level trigger takes priority over ticket-level decisions. The closest verified floor takes precedence over session profit giveback. Session gains use observed equity relative to the verified reset reference. The peak starts when armed. Individual simulated stops never change the provider equity used for the account. There is no fill model. Missed ticks, gaps, fees and latency can change real outcomes.
4. Startup creates the additive `guardian_pro_paper` table and due index only when enabled. The row contains rules, consent expiry, revision, account versions, simulated levels, decision memory and the latest 40 events. The sheet shows the latest 15. The subscription table is separately gated. No extension of broker scopes is involved.

## Optional history refresh in isolated testing

Leave `TALITRADE_GUARDIAN_PRO_FRESH_HISTORY_ENABLED` unset by default. With this switch set to `true`, only an active, authorized paper watch using the loss buffer or profit rule can bring forward its own next history pass. Once closed trade data reaches 30 seconds old, the service checks ownership, connection generation, grant expiry, leases and both history resources again. It skips locked, failed, in-progress and already due work. It persists a 30-second cooldown on a successful request and wakes the existing worker after commit. It does not edit live deadlines, manual requests or the worker’s concurrency and retry settings.

This can increase history traffic and shared worker load. Measure provider capacity, queue delay and impact on Free syncs before widening access. The age shown in the panel is measured at evaluation time. A request is not a successful refresh. If history reaches 60 seconds near the daily limit or the balance no longer reconciles, the paper watch pauses and requires a fresh review and consent. Turning off the switch and restarting stops future promotions. An already scheduled read may still run.

## Verification and rollback

Run the backend pytest suite with isolated PostgreSQL, including `tests/test_pro_*.py`. From frontend run `node --test revision-2-1/*.test.mjs`, `npm run build`, `node revision-2-1/rehearse-cutover.mjs` and `python revision-2-1/guardian-pro-acceptance.py`. Browser tests intercept both the API and Telegram. They cannot establish live provider acceptance.

Keep production flags unset. To disable in a rehearsal, pause watches first, disable the Pro flags including the optional history refresh and restart all workers. Retain tables for review. Revert the scoped change for a complete UI rollback. No live checkout, broker execution, public release or Discipline activation is part of a paper watch. Real enforcement requires a separately authorized execution connector, per-action permissions, broker-native tick and distance validation, idempotent handling of partial fills and uncertain responses, independent reconciliation and a verified emergency stop.

# TaliTrade Intelligence — behavior replay

Founder request, 2026-12-14 UTC. Synthetic, offline research only. No import into the app, live feature flag, trading permission, Telegram messages or model calls. Run from this folder with Node 22 or newer.

    node --test monitor.test.mjs
    node build.mjs /tmp/TaliTrade_Intelligence.html

Open the generated file in a browser. Restart the first example and advance one event at a time. Compare the second example with identical losses. The stop-risk values are supplied by the simulation. The replay evaluates each prefix and shows current evidence. Responses and the timer are ephemeral. The demo does not run a trading account or a notification service.

## One decision, three responsibilities

Discipline owns the trader's voluntary, dated plan. Intelligence evaluates the sequence of decisions. Guardian keeps existing firm alerts separate and presents one optional check-in with the evidence, a short pause and a chance to correct the interpretation. Never silently classify motivation. A planned re-entry can resemble loss chasing. A user can acknowledge a warning without clearing a breached limit.

| Signal | First experiment | Important distinction |
| --- | --- | --- |
| Excess entries | First independent entry above the saved cap, including a zero-trade day | Pace alone is not a breach |
| Fast pace | Fourth independent entry in a rolling ten-minute window | Test scalpers separately |
| Excess risk | Verified opening loss-to-stop relative to equity above the saved percentage | Size, leverage and realized losses cannot substitute for initial risk |
| Daily stop | Cumulative realized net at or below negative personal money limit, once per session | This is not the firm's drawdown rule or an equity stop |
| Possible loss chasing | Two consecutive losing closes within 30 minutes before the new entry, last within five minutes, plus either at least 1.5 times previous initial risk, fast pace or excess entries | Never infer intent or predict the next outcome |

Time and multiplier settings are design hypotheses. Validate before rollout. Findings on entry arrive **after** the fill. Pre-entry warnings would need an explicit order preview with proposed stop, size and price, which this monitor does not have.

## Integration requirements and blockers

1. **Server identity and coverage.** Use the authenticated principal and owned account. Build a session using the actual reset zone, including DST, and the trading day. Keep the initial experiment to one account per day. In the #241 candidate, backend/app/services/discipline.py PlanIn permits missing account, risk and stop values. Require an account-specific plan committed before the first fill. Store immutable plan versions. Do not backdate edits. The replay supports money stops in account currency with two decimal places only. Percentage stops, carry-in positions and missing mandatory limits need separate handling.
2. **Execution ledger.** Start with backend/app/services/matchtrader_api/read_models.py for positions, history coverage, open/close times and net results. Reconcile stable execution IDs, broker sequence, parent orders, position lifecycle and corrections. Collapse duplicate snapshots, split fills and partial exits into one decision with final net after commissions, swaps and conversion. Define scale-ins and hedges before supporting them. Polling can miss quick trades. Extension snapshots, absent positions or imported history alone do not prove a complete sequence. Do not issue live prompts from a backfill. Withhold on gaps, ties without sequence, crossed accounts, expired sessions or stale sources. The caller must establish complete and asOf from trusted connector evidence.
3. **Risk evidence.** Capture equity, fill, original protective stop, instrument contract size, currency conversion and costs at the decision time. Use provider-validated loss estimates, with direction and instrument-specific valuation. Normalize once to basis points (100 bp = 1%). A current stop may have moved. Use null for missing evidence. No stop is a coverage gap, never zero risk. Gaps and slippage can exceed estimates. Combined open exposure, correlated trades and risk added after entry are separate future signals.
4. **Delivery.** Evaluate on confirmed changes and after reconnection. assess returns history. checkIn only combines events at most one minute old and deduplicates within its supplied Set: one behavioral check-in per independent entry even if corrected evidence adds another signal; a later realized daily-stop event retains its separate identity. For production replace this with a transactional unique key per owner/account/session/decision/signal, expiry, correction handling and a per-session cooldown for behavioral prompts. Persist actual limit states separately. Never silence existing Guardian warnings. Keep prompts in-app first, private, dismissible and opt-in. Never place, cancel or block orders.
5. **Feedback and validation.** Offer Planned, Felt rushed, or Dismiss. Ask later whether the prompt helped. Never use P&L as the label for intent. Test synthetic delayed fills, disconnections, repeated webhooks, out-of-order events, timezone boundaries, unplanned risk and planned rapid strategies. After Phase 1 acceptance and separate authorization, shadow-test against consented, verified accounts without messaging. Compare prompt counts per active session, false positives on planned setups, missed self-reports, feed coverage, latency, corrections and duplicate rate by strategy. Review with the founder before a gated pilot. Suppress personalization when history is sparse. A future baseline can compare the trader's own matching sessions, with explicit sample size and uncertainty. No ML is needed for this first experiment.

## Release boundary

This draft is separate from #239 and #241. No customer data, journal text or credentials in logs. Before production require consent, deletion and retention controls, independent review, connector reconciliation, authorization and rollback that disables behavioral prompts without touching Guardian. Current production and #186 restrictions remain unchanged.

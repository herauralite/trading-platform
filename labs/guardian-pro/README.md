# Guardian Pro · offline paper trading

This branch leaves the existing free product, production credentials, deployment settings and trading permissions untouched. It exercises the proposed paid features against deterministic paper quotes. No broker, payment gateway, customer accounts or outbound messaging are connected. Never enter a key.

## See the product

With Node 22.24 or 24, from this folder run `node build.js` and open **TaliTrade-Guardian-Pro.html** in a browser. The file is self-contained. There is no local server or network access.

1. Play the preset reversal. Compare the original venue stop against a stop that follows a rising high. Use the slider to inspect the price path. Free and Pro both start with the same position and initial stop.
2. Select **View plans → Run in Free mode**. Replay **Loss limit**. Then use **Set up protection**, set an activation move, trailing distance and exit buffer, review the two individual permissions, and arm the paper account. Applying settings creates a new trade replay.
3. Try the $50,000 Summit account. Its overall floor takes priority. Each account needs its own consent. Try **Short** to mirror the executable price and trailing direction.
4. Try **Price gap**. Both default runs breach. A submitted stop does not guarantee the fill price. Try rejection, partial fill and missing confirmation. Feed interruption disarms Guardian until a fresh quote and manual resume. **Pause all** blocks new actions. Accepted stops remain and outstanding requests may still settle.
5. Open **Permissions** to revoke, or **Paper Pro** to return to Free. Export any replay as JSON. The viewer stores only the rule settings and global pause on the device when storage is available. Reloading discards permissions. Seeking changes the paper timeline and keeps current controls. Only one account is replayed at a time.

The default runs are illustrations, not a performance forecast. A position is already open. Prices are synthetic US30 points. The long exits on bid, the short on ask. Quotes include a two-point spread. Each point is $10. The paper position has a $4 round-trip fee and one point of adverse exit slippage, or three on the gap. The activity log records actions. The comparison continues to mark the other tier after a position closes. The replay chart summarizes successive quotes, not historical market candles.

## Reproduce the service

Run these from this folder. Node may print an experimental SQLite warning on version 22.

```sh
node replay.js
node replay.js rally --account alpine --side long --events
node replay.js outage --account summit --side short --tier pro --rearm --events
node replay.js all --json
```

The CLI runs both tiers through the same in-process service as the tests. For a persistent synthetic rehearsal, use a fresh local SQLite path with SubscriptionDesk. Use a single worker per file. The service fences older workers on startup and requires manual rearming. There is no HTTP listener.

| Component | What runs |
| --- | --- |
| engine.js | Immutable, sequence-aware paper decisions. An existing venue stop takes priority, then an exit at the stricter daily or overall equity floor plus buffer, then a tighter trail. One net position per account, one fixed trading window. |
| service.js | SQLite ownership, granular scope checks, pause, kill switch, audit, protected replays and confirmation recovery. A partial exit tracks only its remaining exposure. |
| entitlements.js | Server-side synthetic subscription ledger. Ordered snapshots, replay rejection, expiry, cancellation, past due, revocation, restart and renewal. Only a trusted host can apply a billing snapshot. A plan never grants trade permissions. |
| scenarios.js and replay.js | Seven tapes × two accounts × two sides × two tiers. Uses the subscription, consent and worker APIs. |
| app.js and build.js | Offline browser presentation. Uses the same engine and tapes. Local plan selections simulate UX and cannot grant access to the service. UI regression tests compare all preset outcomes to the SQLite service. |
| tris_bridge.py | Synthetic integration rehearsal with the repository's actual TRIS Guardian policy and verified progress fixture. Confirms ownership key, reference, timestamps, currency, equity and floor for one higher-of rule. Unconfirmed evidence suppresses new actions. It does not feed a real account or the offline browser. |

## Verify from the repository root

```sh
npm ci --prefix frontend --ignore-scripts
node --test labs/guardian-pro/*.test.js
python -m pip install -r backend/requirements.txt pytest playwright==1.51.0
PYTHONPATH=backend python -m unittest discover -s labs/guardian-pro -p tris_bridge_test.py
PYTHONPATH=backend python labs/guardian-pro/tris_bridge.py
python -m playwright install chromium webkit
python labs/guardian-pro/acceptance.py
```

## Before a live product

Free keeps the existing dashboard, reports, learning, monitoring and alerts. Pro would gate automation only. The owner has not selected a price or payment provider. Production trade execution remains disabled under the release plan.

- Verify provider and firm permission per program, platform, trade method and jurisdiction. Confirm close-only and stop-amend capabilities in a dedicated broker sandbox. Keep existing read-only credentials isolated. Require fresh account-specific consent, least privilege, revocation and credential rotation. Reject entry, reversal, size increases and transfers.
- Bind each owner to authenticated server identity. Map verified, authoritative provider subscriptions to the ledger. Validate signature, environment, customer ownership, product and event freshness. Handle reconciliation, outages, cancellation, refunds and expiry. Never trust a client plan flag.
- Model every position, correlated exposure, pending orders, trading halts, partial fills, cash movements, variable spreads, commissions, conversion, order precision, minimum stop distances, rule changes, resets and rolling drawdowns. Reconcile actual venue stops, positions and pending orders before resuming. No blind resubmission. A stopped or disconnected client cannot guarantee an exit.
- Extend TRIS to continuously verified account-wide equity and floor data. The current pilot warning is specific to one rule and only emits in certain states. Silence cannot establish safety or adequate time to exit. Dashboard polling is unsuitable for execution. Require monitored broker streams, bounded decision latency, broker-held stops, cancellation controls, immutable audit and operator escalation.
- Require independent security and operational reviews, isolated payment and broker tests, recovery drills, explicit owner approval and separate release gates before live access. Keep main and production unchanged. To discard this experiment, close its draft PR. No production database cleanup is needed.

Provider reference [Match-Trader Trader API](https://docs.match-trade.com/docs/match-trader-api-documentation/). General execution risk background [FINRA on stop order execution](https://www.finra.org/investors/insights/stop-orders-factors-consider-during-volatile-markets).

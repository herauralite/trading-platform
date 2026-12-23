# Guardian Pro in the 2.1 sample workspace

Run with Node 24 from the repository root. Open the resulting local file. Keep it out of public and dist.

```sh
node labs/guardian-pro/build-workspace.js TaliTrade-Pro-Workspace.html
npm ci --prefix frontend --ignore-scripts
node --test labs/guardian-pro/*.test.js
# With the same Playwright environment as the paper workflow
python labs/guardian-pro/workspace-acceptance.py
```

## Founder walkthrough

1. Choose Pro from Home. Drag the replay to the end of Rally & reversal, then try Clean trend. Net combines two synthetic positions and reserves both fees immediately. Open exposure is marked at bid for longs and ask for shorts. Only exits incur modeled slippage. An open profit at the final quote remains unrealized.
2. Compare the effect of removing one rule at a time. Interactions mean those differences cannot be summed. Try Lock in early against False breakout. Tune the sliders and visit Stress test to compare the full draft with original stops alone. These are constructed examples, unsuitable for estimating real returns.
3. Review paper access. Each enabled action requires separate approval. Change the plan or switch accounts and check that permission clears. Settings for the two sample accounts stay separate until reload. A global pause discards grants and resets the simulated positions. A per-plan pause retains accepted stops. Revocation starts a new monitoring replay.
4. Run Feed delay and resume only after advancing to a fresh quote. Try Price gap and inspect Activity. Export a local JSON snapshot. Only the current playback and up to 40 recent session changes are included. This is a rewindable illustration, not an immutable audit log.

## Boundaries and integration

The builder starts with the existing Revision 2.1 offline renderer. It inserts the lab into the generated document only. The simulated account picker supplies equity and the two remaining loss amounts. The adapter rejects unfamiliar sample IDs, stale data, non-USD values and unconfirmed floors. Fixed floors, example position sizes and synthetic quotes apply for the whole replay. The UI does not load real open positions or call a server.

The shared book engine applies accepted stops first, then checks account exits, trims and tighter stops. The paper SQLite service independently enforces entitlement, per-account permissions, sequence, fresh evidence and restart behavior. The browser emulates that permission flow locally. Tests compare its engine with independent worker sessions on every quote for two accounts, three presets, two tiers and eight paths. The separate original single-position lab covers ambiguous fills and a fixed TRIS warning fixture. The multi-position replay assumes immediate fills. No live TRIS authority, payments or order routing exist here.

Any future integration needs a separately approved server-side feed with verified rule windows, broker position identity, active permissions, entitlement and a durable reconciliation path for rejected, partial, unknown and duplicate fills. Do not infer execution authority from client state, subscription alone or a TRIS warning. Review firm permissions and provider capabilities before any broker sandbox work. Keep production read only.

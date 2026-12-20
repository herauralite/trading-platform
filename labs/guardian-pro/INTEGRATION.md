# Guardian Pro inside /app

The original single-position setup lives in Challenge progress, the Open positions section, Trading Rules and Profile. No new navigation item, subscription checkout, trade permission or execution client. The two rules can be tested independently. The optional replay is sandboxed, uses dashboard colors and cannot send network requests.

## Verification and private review

Use Node 24. Run from the repository root with dependencies installed from the frontend lockfile.

```sh
npm run build --prefix frontend
test ! -e frontend/dist/tali-guardian-pro.js
VITE_GUARDIAN_PRO_PAPER=1 npm run build --prefix frontend
node --test labs/guardian-pro/*.test.js
node labs/guardian-pro/build-classic.mjs TaliTrade-Guardian-Classic.html
python labs/guardian-pro/classic-acceptance.py
(cd backend && python -m pytest -q tests/test_guardian_pro.py)
```

The walkthrough uses the existing dashboard and synthetic preview fixtures with temporary storage. Keep it outside public and dist. Try the simulated short position, confirm both paper rules, look for the stop next to Open positions, then return and stop the watch. Try the replay and inspect the price gap scenario. Browser tests also serve the real built app in a clean context with intercepted fixtures using its normal session restoration.

## Pilot boundaries

- Both release surfaces default off. The Vite build needs access to the repository's labs/guardian-pro directory. The private server route requires TALITRADE_GUARDIAN_PRO_PAPER=1 plus a comma-separated exact session subject allowlist in TALITRADE_GUARDIAN_PRO_PAPER_USERS, the existing connector and account setup gates, and a verified firm reset. A real subject must come from the authenticated session. Never commit an identifier or session. No migration.
- GET /connectors/matchtrader-api/connections/{connection_id}/guardian-pro uses owner-scoped stored data. The independent TRIS policy checks daily warnings. A stale, unverified, unsupported or conflicting snapshot cannot start a linked watch. No estimates. The supported baseline is USD, verified higher-of daily reset and reconciled static equity floor. A new replay requires more than $5 of initial room. An existing watch still handles a verified positive reading below $5. At or beyond a breach a rejected reading pauses monitoring, never confirming a successful exit.
- The dashboard checks the paper threshold every ten seconds while visible. It uses the dashboard's own position snapshots to follow one current US30 ticket with an existing valid stop. The ticket, side and entry under review must still match at confirmation. The active tab displays observations only. It can miss intratick moves. Paused and triggered signals latch until manual review. A switch or sign-out clears state. A hidden tab pauses checks. Closing the review sheet returns to the prior screen. A separate replay uses frozen equity, fixed example pricing and fictional orders. Its controls apply only to that replay.
- To withdraw a pilot, turn off the server gate, then restore a default frontend artifact. Existing checks pause on failed verification. Reload or close the tab to clear in-memory controls. No broker orders or data migration to reverse.
- This draft has no live billing, background trading, credential upgrades, provider writes or payment entitlements. The separate SQLite simulation in the lab is test-only. Any execution release requires a separately authorized provider scope, account and firm capability checks, server-enforced consents and entitlements, order reconciliation and isolated provider sandbox evidence. No release or merge authorized by this document.

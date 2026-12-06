# TaliTrade release management

Each release record identifies the candidate SHA, target environment, date, tester, result and redacted evidence. Use Pass, Fail, Blocked or Not applicable with a reason. A code-review or simulated result cannot satisfy a live gate.

## QA environments

| Target | Data and entry point | Boundary |
| --- | --- | --- |
| Local QA | From frontend run npm ci, then npm run preview:dashboard. Open http://127.0.0.1:5199/. Main supplies synthetic Match-Trader dashboards, history, reset states and errors. The Discipline branch adds routine scenarios. | Loopback only. Fixture API state is in memory and restarting clears writes. Never expose this server through an internet tunnel, reverse proxy or public preview. |
| CI | Run npm test, npm run test:flow, node --test preview/server.test.mjs, and the extension tests from frontend. Existing backend integration CI supplies isolated PostgreSQL and PgBouncer. | Generated test identities and fixtures. Never use customer data or production credentials. |
| Private staging | Provision a separate API, PostgreSQL database and restricted frontend, a dedicated Telegram bot and approved test chat, and designated test broker accounts. Use separate app/session and extension keys. | Requires access controls, budget approval for paid services, and confirmation that production DB, bot and secrets are absent. Never deploy loopback fixture authentication. No staging service is provisioned by this change. Local and existing CI add no paid infrastructure. |
| Production | Read-only smoke and specifically authorized test identities at the production domains. | No synthetic writes to customer accounts. Confirm feature flags by presence and effective behavior without exposing values. |

For network recovery, use a disposable test tab. Record the current sync status, interrupt only that browser's network, then restore it. Verify stale or disconnected UI, a fresh successful request and a fresh sync indicator without reload. Match-Trader uses polling. There is no SSE path in the application (see "Requirement change" below). Check duplicate application and account isolation after switching.

## Verification matrix

| Area | Automated and simulated evidence | Isolated staging acceptance | Production acceptance |
| --- | --- | --- | --- |
| Infrastructure | Startup and DB tests, CORS, rate limits and TLS configuration tests | API and DB readiness, SHA consistency, variable names, DNS, TLS, runtime errors | Same checks against real aliases, two independent edge networks, no shared identity, verify configured rejection behavior using approved defensive test coverage |
| Auth and security | Session expiry/refresh, ownership, unauthorized access, extension-token restrictions, replay tests, Gitleaks exact range | Telegram sign-in, ordinary/test-user isolation, token scope, retry | Authorized normal sign-in and read-only smoke. Historical Neon evidence remains a separate release gate |
| Guardian | API disclosure, legacy comparison fixtures, threshold and estimate calculations | Demo and legacy fixture switching, notifying eligible test users only, no unsupported alerts, desktop/tablet/mobile | API disclosure and accurate risk meters on real desktop/mobile, legacy state and authorized delivery |
| Sync | Polling and stale-state unit coverage, connector flows, extension worker/queue tests, `scripts/qa/polling_recovery_check.mjs` and `scripts/qa/extension_runtime_check.mjs` (real Chromium) | Live synchronization recovery (below), deduplication and account isolation | Live synchronization recovery (below) on a designated account, and the v1.2 extension on test connectivity |
| Discipline | Flag defaults and allowlist, ownership, routine and rest days, late reflection, timezone, calendar, persistence and idempotency tests | Full owner and ordinary-user acceptance, mobile keyboard flow, persistence after reload, safe additive schema rollback | Disabled and inaccessible before owner allowlist. Owner/control-account verification requires separate release approval |
| Learning and XP | Scoring, wrong answers, deduplication and PostgreSQL race tests | Retry and reconnect with designated correct/incorrect and concurrent submissions | Test only with designated identities and authorized writes |
| UI and related flows | Built frontend flows including analytics, pagination, account setup, empty and retry paths | Desktop, tablet, mobile, keyboard, accessibility, journal, notifications, settings, network and console | Redacted screenshots and actual failed-request trace from signed-in test session |

## Requirement change: live synchronization recovery (2026-12-04)

**SSE reconnection: not applicable.** No server-sent events transport exists in the inspected application
(no `EventSource` or `text/event-stream` in `frontend/public` or `backend/app` at `main` `b0c2264`).
Match-Trader data is polled (snapshot read about every 10 s; 8 s throttle), and the legacy extension
pushes heartbeats every 5 s. If an event stream is added later, this requirement must be extended to
it before release.

**Replaced by: live synchronization recovery using the application's actual transport.** For a
designated Match-Trader account (and, where used, a legacy extension account), verify:

| # | Requirement | Pass condition |
|---|---|---|
| S1 | Polling recovery | After network loss of at least 30 s, a fresh successful snapshot read occurs within about 20 s of reconnection, **without a page reload**. |
| S2 | Truthful states | While unreachable, the status says so ("connection error" / "delayed"/"stale" with an age) for the whole outage and never reads "synced". The last known figures stay visible and labelled. (Fixed by #191; see #192 evidence.) |
| S3 | Stale data | A feed that stops (extension heartbeat, broker freshness) is shown as stale with its age, never as live. |
| S4 | Account isolation | Switching accounts during or after an outage never shows one account's figures under another (header, balance and status follow the selection). |
| S5 | Duplicate protection | Re-delivered or repeated sync data creates no duplicate accounts, positions, snapshots or alerts. |

**Local evidence does not satisfy the production gate.** Loopback results (`docs/qa-evidence/local-live-2026-12/`:
polling recovery 7/7, extension runtime 7/7, duplicate heartbeats, account switching) satisfy the
automated and isolated-QA columns only. Production acceptance still requires S1–S5 to be observed on a
designated live account with authorization, recorded with redacted evidence.

## Promotion gates

1. **Development.** Scoped PR, linked requirements, no credentials or unrelated changes, migrations and rollback documented.
2. **Automated verification.** Every required hosted check green on the exact head, zero unresolved blocking review threads, and evidence for any skipped tests.
3. **Isolated QA.** All applicable staging matrix checks passed, two identities where ownership matters, evidence at desktop/tablet/mobile, recovery tested, no open critical or high release blockers.
4. **Owner-only private beta.** Explicit owner approval, rollback candidate IDs recorded, default-off verified before allowlisting, and owner/control-user results captured. Keep production separate from staging approvals.
5. **Closed beta.** Explicit approval and named cohort, support and monitoring coverage, no open critical or high defects, and one complete reporting cycle with healthy readiness and no unexplained elevated errors.
6. **Public release.** All mandatory gates passed, including Neon revocation evidence, owner approval recorded and on-call/recovery ownership assigned. Calendar targets do not override a failed gate.

## Deployment and incidents

After merge, wait for required main checks and both deployment providers to report success. Verify active aliases and SHAs, readiness, expected flag state and key read-only flows. Log deployment links and check errors during the observation window. For a severe regression, stop rollout, record time and scope, turn off the affected flag if applicable, restore known-good deployments where required, and repeat the readiness and smoke checks. Preserve additive tables during rollback. Document recovery and follow-up work. Keep security evidence redacted.

## Neon provider request preparation

Through an authorized support channel, identify the historical project, branch, endpoint and role privately using ownership records. Request dated confirmation of role or project deletion, or a password reset after the later exposure. Ask whether any branch retained the affected role and whether audit retention covers the relevant period. Supply incident dates and provider identifiers only. Both values were exposed, production uses Railway PostgreSQL, no historical authentication attempt was performed, and provider revocation remains unconfirmed. This draft is for the owner and has not been sent.

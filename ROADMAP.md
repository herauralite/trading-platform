# TaliTrade — Product roadmap and release objectives

**Canonical shared plan for the owner, Claude Code, ChatGPT Work, Codex, and other engineering sessions.**
Latest release checkpoint 2026-12-22 Pacific. The December 4 snapshot is historical. This is a living document, not a guarantee that the snapshot is still current. Verify current GitHub refs, CI and deployment evidence before acting.

**Release decision: NO-GO for production Discipline and public launch. GO for scoped stabilization and isolated local QA.**
**Public launch target: January 1, 2027.** It is a target, not permission to bypass a release gate.

**December 21 decision.** Keep the private pilot at its existing scope. Hold public access, live Guardian Pro actions, real payments and production Discipline. The January 1 read-only cohort is conditional on the [December 28 checklist](docs/qa-evidence/2026-12-21-launch.md). Monitor the deployed baseline while engineering resolves release blockers in drafts. This checkpoint takes precedence over older status entries.

## 1. Mission and product direction

TaliTrade is a daily companion for prop-firm traders: account aggregation and monitoring, risk awareness, analytics, education and behavioral discipline. The goal is to help traders stay funded, build consistent habits and improve through reflection and evidence. We aim to become a trusted industry-standard trading companion, not to promise profits or replace a trader's judgment.

The product is software, not a bank, brokerage, custodian or execution service. Current scope is read-only monitoring and educational/productivity tools. Keep trading execution disabled. Explain provider limitations and estimates honestly; never imply a notification or protection capability that does not exist.

| Pillar | Purpose | Current direction |
| --- | --- | --- |
| Guardian | Protect capital | Reliable account monitoring, truthful risk and sync indicators, supported alerts, clear limitations. Stabilize before expansion. |
| Discipline | Master habits | Phase 1 Daily Discipline Loop: preparation, plan or rest/observation day, learning, reflection, private routine calendar. Owner-only beta only after release gates. |
| Intelligence | Learn and improve | Future evidence-based feedback from analytics, journal and learning. Discovery only after Phase 1 acceptance; no implementation authorized yet. |

Success means users can understand account status and limitations, complete a useful daily routine without needing to trade, and trust that data and permissions are correct. Measure completion, reliability, retention, support issues and accessibility in beta; establish targets from evidence rather than inventing adoption numbers.

## 2. Current technical baseline

- Repository: `herauralite/trading-platform`. Main is the production source; check actual aliases and deployed SHAs.
- Frontend: Vercel, https://www.talitrade.com/app; public landing at https://www.talitrade.com.
- Backend: FastAPI on Railway, https://api.talitrade.com; production database is **Railway PostgreSQL**, not Neon.
- Cloudflare DNS/edge for the API; Telegram authentication, bot and Mini App; FundingPips legacy extension v1.2 and Match-Trader API connector. Connector-first ingestion and authenticated user ownership remain invariants.
- Match-Trader dashboard uses polling. No SSE implementation was found in the inspected app. Replace the obsolete SSE-only gate with live transport recovery; apply SSE-specific tests only if an actual event stream is introduced.
- Earlier `TALITRADE_CONTEXT.md` and original blueprint documents include historical architecture, routes and assumptions. They are not current release authorization. Inspect source and current provider configuration; do not reuse obsolete auth paths, credentials, or insecure compatibility behavior.

### Current release baseline · December 21 Pacific

GitHub main, Vercel production and Railway backend matched [7f3b6cfc](https://github.com/herauralite/trading-platform/commit/7f3b6cfc0ebcff128e01e6dc69f69f518b9e2a05) after #304. All four main workflows passed. Revision 2.1 serves /app. Founding access and broker authorization remain separate. The public login configuration reported legacy widget with OIDC off. Startup and database readiness passed at the observation time. No new freeze or rollout was authorized.

### Historical GitHub snapshot, 2026-12-04

| Item | Observed state at baseline |
| --- | --- |
| main | `2a813dc58745d7a7cb96f5b5564ad63c02b497d4`; four hosted push workflows passed |
| [#187](https://github.com/herauralite/trading-platform/pull/187) | Merged: visible API-account alert capability disclosure |
| [#188](https://github.com/herauralite/trading-platform/pull/188) | Merged: Gitleaks application-key coverage and deterministic fixture correction |
| [#189](https://github.com/herauralite/trading-platform/pull/189) | Merged: loopback QA smoke test and release verification runbook |
| [#190](https://github.com/herauralite/trading-platform/pull/190) | Merged: legacy-only dashboard initialization |
| [#191](https://github.com/herauralite/trading-platform/pull/191) | Merged: keep connection error visible through polling outage |
| [#193](https://github.com/herauralite/trading-platform/pull/193) | Merged: floor legacy target progress at zero, reset stale bar width, show actual loss separately |
| [#194](https://github.com/herauralite/trading-platform/pull/194) | Merged (`a899abd`): ingestion treats timestamps without an offset as UTC; repeated heartbeats without a timestamp no longer return 500 |
| [#186](https://github.com/herauralite/trading-platform/pull/186) | Draft at `bcceabb187e279bdf1c49fad379c90b4552621a3`. Same-tab token replacement and superseded-login findings corrected, with separate source re-review and all hosted checks green. Production rollout remains blocked. |
| [#192](https://github.com/herauralite/trading-platform/pull/192) | Draft at `3ae711813a0e163d3dca23bf48f6d5f4a4e460f5`. Launcher-owned scratch provisioning, OID guard and cleanup tested. All hosted checks green. Independent source review complete for the documented scratch boundary. Owner approval open. |
| [#196](https://github.com/herauralite/trading-platform/pull/196) | Draft at `cbc713e35b1472490a7594255163134839ce794b`. Outage deadline and rapid-switch isolation corrected. All hosted checks green, with separate source re-review and isolated combined Chromium evidence. |
| [#195](https://github.com/herauralite/trading-platform/pull/195) | Canonical roadmap ancestor at `81e34a52c1f708bf1d2e54eea90a762c66acff47`. |
| [#197](https://github.com/herauralite/trading-platform/pull/197) | Roadmap checkpoint at `6ea3870dd9e82640829cc5e40978fcba9b87bdc5`, based on #195. |
| [#198](https://github.com/herauralite/trading-platform/pull/198) | Documentation follow-up based on #197. Its previous head `ae5acdb1947270bfb0dbe26dd855308d00f879ab` passed the exact commit-range scan on retry. Verify checks on each update to the branch. |
| [#199](https://github.com/herauralite/trading-platform/pull/199) | Draft at `abbe47fff9cac632fe7208995b76249cc5e20848`. Confirmed partial breaches, unknown eligibility and stale Telegram reports corrected. Separate source re-review confirmed the last breach-precedence fix. |
| [#200](https://github.com/herauralite/trading-platform/pull/200) | Draft at `22e6e4b188bea1dabfab4a5b20905b12c45ef92a`. The 95 XP total includes the practice bonus. Four workflows, Vercel and independent source review passed. |
| [#201](https://github.com/herauralite/trading-platform/pull/201) | Draft at `897fc1004b7e4cbbe2b43edaf2385735df5e8db8`. All four hosted workflows passed, including synthetic fixture and actual range scanning. |

| [#202](https://github.com/herauralite/trading-platform/pull/202) | Backend and dashboard contract draft `3cfaa438064a219690289eb8a58e1c0c5ce86500`. Legacy compatibility, explicit unknowns and trade validation verified. Integrate after #196/#199. |
| [#203](https://github.com/herauralite/trading-platform/pull/203) | Extension source draft `ddf61813f91dd5855c37960f1e1bac9c8a4c194a`, based on #202. Thirteen targeted tests and independent source re-review passed. Demo acceptance and publication approval open. |


Vercel production READY on the main SHA above at baseline; Railway API and PostgreSQL reported online, no recent failures or service issues. Exact Railway commit identity, live readiness and runtime logs must be independently rechecked after changes. Railway variable names confirmed `TALITRADE_DISCIPLINE` absent. Never expose variable values. Production acceptance of all recently merged hotfixes is not established by this snapshot.

## 3. Roadmap and exit criteria

### Milestone A — Guardian stabilization (active priority)
- Verify current main CI, deployment SHAs, API/database readiness, and runtime errors.
- Confirm the live API-only disclosure is visible beside risk meters on desktop/mobile and is absent on legacy accounts. Estimated/unconfirmed risk figures must not trigger unsupported alerts.
- Validate legacy-only dashboard rendering, legacy/API account switching and correct payout progress. Preserve account isolation.
- Validate live Match-Trader polling interruption/recovery without reload: retain honest stale/error state until a successful fresh request; no duplicate data or cross-account state.
- Validate supported Telegram alerts, commands, Mini App authentication and parity, and real extension v1.2 on an authorized demo/legacy broker session.
- Close security/operations blockers in section 4.
- Exit: mandatory live acceptance passes, no open critical/high release-blocking defects, rollback readiness and owner signoff recorded.

### Milestone B — Reusable QA and release engineering (parallel, active)
- Use local isolated QA and existing CI at zero added paid infrastructure cost.
- Maintain the isolation verified for merged #192: loopback-only services, isolated TLS-verified QA database, fail-closed environment/host checks, staging-only or ephemeral keys, test tokens and artifacts gitignored, no production auth paths, no external broker or Telegram traffic from synthetic QA. Inspect actual deployment packaging and outbound controls, not only documented intent.
- Preserve repeatable real FastAPI/PostgreSQL acceptance, browser/keyboard tests, extension runtime on a local-only QA build, concurrency/replay tests and outage checks. Investigate the account-setup timing flake rather than masking it.
- Use [release verification](docs/RELEASE_VERIFICATION.md) as the test matrix and promotion process. Use the [local QA runbook](docs/LOCAL_QA_RUNBOOK.md) from #192.
- Hosted staging is deferred pending actual budget/allowance verification and explicit approval. If approved, use separate API/database/frontend and restricted ingress, separate secrets and test bot, no production data or authentication bypasses. A protected frontend preview alone is not an isolated staging system.
- Exit: reviewed, reproducible isolated QA and evidence; no path for synthetic users or secrets into production; tests distinguish fixture, real local backend, staging, and live production.

### Milestone C — Discipline Phase 1 owner-only private beta (blocked)
- Preserve Phase 1 scope: morning preparation, personal plan or observation/no-trade/rest day, existing Challenges learning, evening reflection, private self-reported calendar and Pace/turtle routine cue. No account or actual trade is required; no new XP currency or reward for an incorrect answer; learning participation counts independently of score.
- Keep draft #186 unmerged and production `TALITRADE_DISCIPLINE` unset until mandatory gates pass and owner explicitly authorizes the gated production release. Do not start Phase 2.
- Preserve session-only authorization, per-user/account ownership, 404 for disabled/non-allowlisted access, extension-token refusal, no personal details in logs, concurrency/idempotency, date-bound drafts, day-zone formatting and yesterday-only late reflection for a started day with actual timestamp. Do not backfill preparation/plans/learning.
- Three additive Discipline tables initialize safely even while off. Verify schema, persistence, rollback compatibility, access denial and no regressions in Guardian/Challenges. Keep stored data during flag rollback.
- Local evidence from Claude includes real FastAPI and PostgreSQL with verified TLS, synthetic owner/control identities, persistence after reload, late reflection, network retry with exactly one revision, ten concurrent correct quiz submissions with one 20-XP award, and 7/7 local-only Chromium extension runtime checks. These are not production passes. Refresh evidence after synchronization.
- After separate approval and mandatory stabilization: synchronize with main, review, exact-head CI, merge with flag off, verify production readiness/schema and ordinary-user denial, then allowlist only the verified owner Telegram ID. Test full daily loop and control account; roll back by unsetting flag if needed. Never guess an ID or set the flag to all.
- Exit: owner completes real routine, no user-access leakage, no duplicate XP, honest status, persisted state, and documented feedback/rollback results.

### Milestone D — Closed beta and TaliTrade 1.0
- Owner explicitly approves named beta cohort; test ordinary users, actual devices, supported connectors and notifications, onboarding/support and one complete reporting cycle with healthy runtime/monitoring.
- Publish accurate capability disclosures, privacy policy, terms, support/contact information and required owner/legal review. Resolve extension distribution/store requirements if extension is part of public onboarding; verify plan/entitlement behavior if monetization is included. Do not invent commercial terms or claim regulatory status.
- Obtain all mandatory security/operational evidence including historical Neon revocation, resolve critical/high release blockers, prove rollback, confirm support/incident ownership and owner approval.
- Public launch target January 1, 2027; move date if evidence is insufficient. Do not confuse deployment with public release.

### Milestone E — Intelligence and post-1.0 growth (future)
- Only after Phase 1 acceptance and separate product approval, explore journal/analytics-based learning, personalized feedback, richer connector coverage and sustainable growth.
- No autonomous trading, unapproved financial integrations, unsupported risk predictions, or promises of profitability. Proposals are not authorization to implement.

## 4. Release blocker register

All items remain open unless new, attributable evidence closes them. Use exact candidate SHA, environment, date, actor, result and redacted evidence. A local pass or green CI alone never closes an explicitly live gate.

| Priority | Gate | Baseline and next action | Lead / dependency |
| --- | --- | --- | --- |
| P0 | Historical Neon credentials | **INCONCLUSIVE**. Owner reported project deletion on Dec 21. Preserve private dated provider evidence covering both exposures and retained branches. Never try the historical credentials. | Owner + Work / Neon |
| P0 | QA isolation (#192) | Merged. Preserve disposable local data and per-run identity checks. Recheck isolation before each rehearsal. | Codex |
| P0 | FundingPips and fee integrity | #308 adapts #173 to #304 and addresses duplicate fees on incomplete fills. Choose one integration path. #202 → #203, demo comparisons, payout and firm-day evidence remain open. | Engineering + owner |
| P0 | Live Guardian Pro only | Owner reported execution approval Dec 21. #296 → #297 → #298 → #305 remain drafts. Verify written scope, expiry, account consent and isolated demo behavior before activation. | Engineering + owner |
| P1 | Recovery | Logical F7 PASS, export allowance consumed. Prior pair listed as candidates. Local code reversal loses open-swap verification. See #309 for isolated rehearsal. Managed restore and operator rollback remain open. | Operations + owner |
| P1 | Telegram and OIDC | #306 scoped review passed. #309 covers synthetic founder access. Verify real sign-in, opt-outs and scoped test delivery. Keep OIDC disabled. | Engineering + Work |
| P1 | API TLS hardening | Last public report: apex A+, www A+/A, API B for TLS 1.0/1.1 support; chains passed. Verify current settings and overrides, propose minimum TLS 1.2 with TLS 1.3 retained, obtain approval for changes and retest protocols/readiness. Do not weaken TLS. | Work + owner Cloudflare access |
| P1 | Safari certificate warning / reputation | Cause unconfirmed; do not infer categorization is the cause. Capture affected hostname, issuer, dates, error and network without bypassing warning. Check authoritative reputation/category and request accurate SaaS/IT categorization only if warranted and authorized. | Owner device + Work / provider |
| P1 | Guardian production acceptance | Desktop API disclosure previously passed; live mobile, legacy dashboard, account switching, payout progress and supported delivery need current evidence. Local real-API acceptance of #190/#191/#193/#194 passed 2026-12-04 and found the #196 defects below. | Work + designated test session |
| P1 | Guardian reliability and financial integrity (#196/#199/#202) | Outage deadline, account switching, both partial breach directions and unsupported availability corrected. Integrated Chromium passed 14/14 at `4b5903181f04c305e620833c2d01f4461e3df84b`. Production acceptance and owner integration approvals remain open. | Codex + owner |
| P1 | Live transport recovery | Local real-browser polling fix passed; production outage/recovery and truthfulness still open. SSE-specific gate not applicable unless implemented. | Work + disposable authorized tab |
| P1 | Telegram / Mini App | Real sign-in, /status, /accounts, /alerts, Mini App parity and supported notification delivery; designated test bot/chat and identities. | Work + owner |
| P1 | Extension v1.2 | 7/7 local Chromium QA-copy checks reported; production build against actual authorized demo broker session remains open. | Claude + owner |
| P1 | XP replay | Real local PostgreSQL concurrency passed; designated production test identity and explicit write authorization required. | Work + owner |
| P1 | Edge identity | Two genuinely independent egress networks, no shared bucket, approved defensive header rejection tests; redact identifiers and secrets. | Work + owner cellular/second network |
| P1 | Railway billing/runtime | Previously reported $5.49 invoice status unresolved; detailed runtime logs inaccessible from connected log query. Obtain redacted billing/runtime evidence or authorized access. No payments without explicit approval. | Work + owner |
| P1 | Discipline release | Same-tab and delayed-response privacy fixes passed exact-head CI and scoped independent review. #186 remains unmerged and the flag stays unset pending separate owner approval and the gated rollout. | Codex + owner |
| P2 | UX completeness | Live analytics filters/history pagination/journal/settings, error/empty states, browser request trace, keyboard/accessibility (including bottom-nav labels / Narrator), mobile/tablet. | Claude + Work / test accounts |
| P2 | Hosted staging | Optional until explicitly required and approved; no paid provisioning. Estimate from provider allowances and usage, not assumptions. | Work + owner budget |

Keep the older historical risk assessment distinct from the current release gate: the old Neon credential issue is not resolved or waived. Escalate promptly if an exposed credential is confirmed active; obtain explicit authorization before rotation/deletion and check service dependencies.

## 5. Ownership and shared workflow

| Role | Primary work |
| --- | --- |
| Owner | Product direction, budget, provider sign-in, test identities, legal/launch decisions, production changes and release approvals. |
| Codex (temporary combined lead) | Local engineering, QA, GitHub coordination, roadmap evidence, historical-review follow-up, and authorized operational and production verification. |
| Separate reviewer | Read-only review against exact candidate SHAs, distinct from Codex author tests. |
| ChatGPT project / other assistants | Product strategy, roadmap maintenance, independent checks and handoffs. Do not imply access to other sessions or claim autonomous background work. |

One integration lead per shared PR/branch. Before touching a branch, fetch remote refs, inspect worktree status and open PRs, and coordinate with the current lead. Prefer scoped PRs from current main. Do not force-push, reset another agent's work, duplicate fixes, or merge a PR already assigned to another agent. Synchronize via normal merge or fast-forward where appropriate. Verify exact-head CI after meaningful changes. If blocked by access, complete independent tasks and report precise dependency; avoid loops of repeated audits.

No agent may treat this roadmap as authorization to merge #186, enable Discipline, change production infrastructure, create paid services, initiate payment, perform trades, send real customer notifications, alter real customer data, or rotate/delete credentials. Existing specific owner approvals apply only to their stated scope. Reconfirm before new gated actions.

### Session handoff template

At the start of each session read this roadmap, AGENTS.md, current main and relevant runbook/PR. At the end of meaningful work update the relevant PR/evidence, then propose a scoped roadmap update if priorities or gate status changed:

- Date/time, agent and task owner.
- Starting and ending branch/commit; PR links; observed main/deployment SHAs.
- Completed work and evidence (local / hosted CI / isolated staging / authenticated production).
- Status for each affected gate: PASS, FAIL, BLOCKED, INCONCLUSIVE, or N/A with reason.
- Changes made, approvals used, risks, rollback, and any flaky/skipped tests.
- Remaining dependency, next executable action and who owns it.
- Explicit release decision and flag state; never claim PASS without evidence.

Keep this document concise and current; detailed test evidence lives in the corresponding PR/runbook, not private chat-only state. Do not publish credentials, user identifiers, sensitive account data or screenshots containing personal information.

## 6. Progress log

Newest first. Detailed evidence lives in the linked PRs and `docs/qa-evidence/`.

### 2026-12-22 Pacific · E8 trial browser entry checks

- [Draft #324](https://github.com/herauralite/trading-platform/pull/324) starts at main `af1cadd72e82cbcffb552a26f17ad232b424120d` and leaves the execution stack out. Restrict the candidate to one founder, one separately verified USD Match-Trader Classic free trial and one explicitly verified E8X day. Browser-only permission for this trial is owner-reported. Keep the flag absent, execution disabled and production unchanged. This supersedes the inactive evaluation as the candidate for no-order QA only.
- An operator compared the selected workspace trial, E8X dashboard and numeric trading header privately. The dashboard gave separate daily and dynamic levels, with a 22:00 UTC rollover for the observed day only. Never infer later reset dates or limits. A temporary read-only counter on the normal page recognized the header and exactly one Buy, Sell and Advanced Order control. A second inspection found that the inline Pending ticket missed both quoted buttons. The corrected counter recognized both Market sides, both Pending limits and the observed change from Buy Limit to Buy Stop. Both inspections used local counts only. The operator returned to Market, dismissed the panel, removed the inspector, restored Developer Mode and verified there were no open positions. Risk Mode was unchanged. No real blocking, pairing or exit behavior was tested.
- The draft checks the tighter daily, personal and capped dynamic floors using reconciled balances, closed history and sampled equity. A completed losing attempt pauses entries for 30 minutes. Two consecutive losses or a cap touch latch the pause for that verified day. Open positions require equity less than eight seconds old. Between-sample dips can be missed. Missing coverage, a reduction awaiting its fill, ambiguous simultaneous closes, overnight exposure and expired pairing keep recognized entries paused. Refresh the E8X evidence and re-pair after reset. The per-account cap remains an explicit owner choice.
- All five workflows passed at `8b954cb4d21c3d732665ac8aec0f8ff0cd5d0ac8`. [PostgreSQL](https://github.com/herauralite/trading-platform/actions/runs/51161179592) passed 1,299 tests with two unrelated skips for the private bot database and the Python TLS version. A prior worker fixture omitted the pilot table. The corrected test covers the fast positions-only pass, urgent close history, a pause while awaiting reconciliation, cooldown, stalled observation writes and recovery. The [workspace suite](https://github.com/herauralite/trading-platform/actions/runs/51161180032) and 44 focused local JavaScript tests passed. All 13 changed files matched the local review copy. A separate offline extension identity on reserved domains exercised simulated pairing, failure, re-entry pauses and preserved exit controls. Phone layout checked at 320 and 390 pixels.
- **Hold before real use.** Claude reviewed the changes and cleared simulated no-order QA only. Railway production remains at #321. That version has no competing entry endpoint. The hosted QA project has no services. Require an isolated signed-in pairing with a dedicated browser profile, fresh flat-account evidence and sustained fast sync. Verify remaining risk modes and confirmations, plus close, partial close, cancellation and stop-edit controls against sanitized fixtures. Reconfirm E8X values and the linked trial identity before any private activation. No real order clicks. Verify reconnect, stale data, account changes, unpair and recovery. A fresh authorization is required before any hosted run, production change or supervised order test. Never treat browser interception as a broker loss limit. Other devices, third-party charts, hotkeys, pending fills and existing exposure remain outside coverage. No change to the private Telegram pilot, trial payouts, payments, production Discipline or launch holds.

### 2026-12-22 Pacific · Private Telegram sign-in and Guardian scenarios

- [#322](https://github.com/herauralite/trading-platform/pull/322) passed all five workflows at `473cef16f5125f9fa9bae870af4a9110def5231e` after carrying over #317's mock quote timestamp correction following one integration failure. [Four browser cases](https://github.com/herauralite/trading-platform/actions/runs/51146390240) passed, including each entry pause and preserved exits on a synthetic ticket.
- [#323](https://github.com/herauralite/trading-platform/pull/323) passed all five workflows at `f95b97c972a6cc05aa5e4f415c8b43ed2aaa3685`. The [offline container](https://github.com/herauralite/trading-platform/actions/runs/51147778919) accepted a signed test owner and rejected a different identity and replay. [PostgreSQL integration](https://github.com/herauralite/trading-platform/actions/runs/51147778725) passed 1,348 tests with two skips. Claude reviewed this build for one isolated run. The public login page has a shared challenge limit and requires a working popup.
- The operator verified the pinned private service, one replica, no restarts, no production configuration, disposable PostgreSQL and signed-out denial. The in-app popup stalled. A real owner sign-in through the dedicated QA bot succeeded in desktop Chrome using OAuth. All five sample decisions matched, including a tighter firm limit overriding a larger personal cap. These are synthetic account scenarios. The QA bot uses OAuth going forward.
- The owner confirmed removal of the temporary trusted origin. The operator removed the only test service and verified zero services, volumes, buckets or pending changes at 19:34 UTC. The single approved window began at 19:27 UTC and is closed. No reusable private site or grant remains.
- **Entry pauses remain off on real tabs.** Browser-only program permission is owner-reported. Verify the exact scope privately. An authenticated real control user, a verified firm reset and current account evidence, per-account cap selection, dedicated browser pairing and coverage of supported controls including exits are still outstanding. Existing exposure, other clients, pending fills and unknown controls remain outside browser coverage. No production changes, new orders, position changes or payment activation. Keep the drafts unmerged and existing release holds in force.

### 2026-12-22 Pacific · Browser pauses and private alert delivery

- The production bot delivered a STOP TRADING image matching the entered-floor alert in the private pilot. The app briefly showed coverage paused before fresh data restored the entered-floor status. Treat delayed or missing data as unverified. No new settings or broader release.
- [Draft #322](https://github.com/herauralite/trading-platform/pull/322) builds on #319 at `7ce303403b1c348d5347cdef9722ec1a148281f5` for synthetic QA only. A dedicated extension uses reserved test hosts and a temporary loopback status listener. It excludes the legacy account scraper and general API relay. [All four Chromium cases passed](https://github.com/herauralite/trading-platform/actions/runs/51145125126) against disposable PostgreSQL. On a synthetic ticket, one completed loss, a second separate loss and a subsequent cap breach each blocked recognized entries while preserving exit clicks.
- **Entry blocking is off for linked accounts.** Browser-only permission is owner-reported. Keep the approval and program details private and verify the scope before demo admission. Operator and reviewer still need an isolated, authenticated test site, a separate control identity, a verified firm-day reference, an owner-set cap and a dedicated paired Chrome profile. Check alternative entry paths and preserve exits and protective edits. Do not install this synthetic build for real use. No broker or payment permissions, account-wide lock, change to production Discipline or public launch. Rollback for this test is to discard the temporary profile and leave the drafts unmerged.

### 2026-12-22 Pacific · Private Guardian alert release

[PR #321](https://github.com/herauralite/trading-platform/pull/321) merged at [af1cadd7](https://github.com/herauralite/trading-platform/commit/af1cadd72e82cbcffb552a26f17ad232b424120d). Owner approval covers the existing subscribed private Match-Trader identity only. The active Vercel alias and Railway API matched main with the new daily sender off. Startup and database readiness passed. All four post-merge checks passed ([main integration run](https://github.com/herauralite/trading-platform/actions/runs/51141874150)). After checking the default-off state on the live dashboard, the operator enabled one independently verified, explicitly opted-in Telegram identity only. The same release then reported healthy startup and database, fresh sync and active alerts for the entered floor in Guardian. No HTTP 5xx responses observed between 18:54 and 19:02 UTC. Verify each new daily reference after reset. This is a private alert pilot, with no broad account activation.

- Claude reviewed the code at `cd0b89e7` after fixes for corrected thresholds, opt-outs, uncertain delivery, stale closes and error isolation. The final candidate `d3db358c` added four reconnect tests only. All five candidate workflows passed, including [PostgreSQL](https://github.com/herauralite/trading-platform/actions/runs/51140349582) (1,289 passed, two unrelated skips) and [Chromium/WebKit](https://github.com/herauralite/trading-platform/actions/runs/51140349511) with desktop, tablet, mobile and 30-second simulated outage recovery. 200 local Workspace tests passed. The earlier browser job stalled during dependency setup.
- A separate QA bot and private recipient confirmed one labeled synthetic image on the preceding renderer. It did not exercise a real threshold crossing. An entered reference is a temporary personal comparison only. Delivery follows imported data, can lag and can be missed. Ambiguous sends are not automatically repeated.
- Hold broad release. Before expansion, address mixed subscriptions, older unrecorded mutes, partial fills, duplicate cross-connector notices and failed trade-card recovery. To revert, disable the daily rollout and restore the previous pair at `7f3b6cfc`, keeping delivery receipts. No new migration, payment changes, broker writes or trading enforcement.

### 2026-12-22 Pacific · Private Guardian synthetic rehearsal passed

The isolated [#320](https://github.com/herauralite/trading-platform/pull/320) retry at `5d3060e71c4ba24375dc41360d88552ddbb8b810` passed **34 synthetic identity, 13 loss-cap and four browser cases** on Railway. All five GitHub workflows passed at this revision, including the [constrained container check](https://github.com/herauralite/trading-platform/actions/runs/51124202088). Claude reviewed the test runner for one synthetic retry only. Codex verified the deployed revision and completion markers, removed the service and confirmed zero services and zero pending work.

- Both runs used a separate private project, pinned source, one replica, no public ingress, no persistent volume, no user secrets and no restart. Each runner created a new temporary TLS PostgreSQL database. The first attempt at `d5ea6a33` passed the identity and cap suites but failed one hosted Chromium case. Its logs did not identify the assertion. The follow-up added restricted diagnostics, image pinning, rejection checks and exact suite counts. A CI-only offline experiment blocked workspace login. Restoring a network interface with loopback DNS in CI resolved that experiment. The first hosted failure's cause remains unconfirmed.
- All six checks on [#317](https://github.com/herauralite/trading-platform/pull/317) at `c86fc4583caca89dd48db56bcffe2b3dee991900` passed after test-only timing corrections for the animated welcome and simulated quote. The latter prevents a rounded mock timestamp from landing ahead of the broker clock. These later test edits were outside the hosted commit.
- **Hold real demo and release.** This was a one-shot synthetic test with a simulated broker. It provided no interactive site, real Telegram callback, provider permission or account-wide lock. Engineering still needs a restricted separate origin and authenticated operator and control-user verification. The operator must verify written program clearance and exact demo scope before any real credential entry. Preserve the [admission and observation requirements](docs/qa-evidence/2026-12-21-pro-integration.md). Keep the stack unmerged, execution and payments off, and production Discipline and public launch on hold.

### 2026-12-22 Pacific · Guardian demo tab verification and isolated QA

This checkpoint supersedes earlier browser and pairing status below. Codex verified the visible demo account selector and Market Watch entry controls read-only. No trading control was exercised at the provider.

- [#318](https://github.com/herauralite/trading-platform/pull/318) covers the unpacked extension. [#319](https://github.com/herauralite/trading-platform/pull/319) at `efe0dd06df3c7ba4d1d9f9f1cdf7f608136c7dfc` binds a short clear decision to the full selected demo identity and current setup. Existing grants require re-pairing. All six workflows passed, including [four Chromium cases](https://github.com/herauralite/trading-platform/actions/runs/51109631120) and [Chromium and WebKit workspace checks](https://github.com/herauralite/trading-platform/actions/runs/51109631047). Claude passed this revision for isolated QA only.
- The extension exercised loopback HTTP, a simulated feed and disposable PostgreSQL. Tests cover a switch to a different login with matching final digits, an outage, recovery and a loss lock while exits remain available. These results cover fixture controls only. Other clients, pending orders, unrecognized controls and existing exposure remain outside this protection.
- [#320](https://github.com/herauralite/trading-platform/pull/320) prepares one owner-authorized private Railway rehearsal after checks, with a bounded window, disposable database and synthetic identities. No public ingress, operator account data or broker traffic. Remove test resources afterward. Record the outcome separately from real Telegram sign-in, provider clearance and attended demo acceptance.
- Keep all drafts unmerged, pairing off by default and execution, public rollout, real payments and production Discipline on hold. No account-wide cap or broker lock has been established.

### 2026-12-22 Pacific · Guardian entry pauses and per-account caps

The founder requested prevention of rapid re-entry and a configurable daily loss cap for each account. [Draft #317](https://github.com/herauralite/trading-platform/pull/317) at `e27d5fd22c44840e1bd093623179a4f80043920c` builds on #316 for isolated FundingPips DEMO verification only. Default off. This objective is separate from the stop-only pilot and grants no broker write permission.

- Guardian accepts a USD cap per eligible connection. A verified firm opening reference, equity including open P&L, observed lows and tighter firm floors determine a daily lock. Tightening applies immediately. Increases and disabling wait for a verified daily reset.
- Test defaults group partial closes by ticket and entries opened within five seconds before the first completed leg. A completed losing group starts 30 minutes of cooldown. Two consecutive losses in a firm day pause entries until reset. Preserve exits, cancellations and protective edits. No automatic liquidation.
- A paired Chrome profile receives a status-only grant for 24 hours. Recognized entry controls in supported tabs pause on a lock or unverified evidence. Profile-wide scope requires a dedicated profile for one login. Other devices, pending fills, unrecognized controls, disabling the extension, delayed data and losses on existing exposure remain possible. Account-wide blocking requires separately verified provider support.
- Local focused tests passed after independent review raised exit identification, delayed reset and pairing concerns. Follow exact-head checks and review evidence on #317. Before distribution verify authenticated pairing, stale-data behavior, account matching, exits and every supported order surface on the isolated demo. Confirm provider permission and private staging isolation. No release, paid resources, order submission or change to the launch hold.

### 2026-12-22 Pacific · Guardian Pro demo key check and monitoring

- Codex verified the signed-in workspace still shows paper-only protection and unavailable limit alerts on the selected API connection. One authorized private notification test reached Telegram Desktop. Fast monitoring was already enabled. This verifies chat delivery only. Device pushes, limit warnings and broker actions remain unverified.
- [Draft #315](https://github.com/herauralite/trading-platform/pull/315) at `760f0f52` passed [four Chromium cases](https://github.com/herauralite/trading-platform/actions/runs/51088889223). [Draft #316](https://github.com/herauralite/trading-platform/pull/316) at `f0459e11` adds an optional read-only demo login check with a separate scope, no credential persistence and no position prerequisite. It cannot verify write permissions. The existing sync connection stays separate. Watch activation still requires fresh key entry, reviewed positions and explicit consent.
- [Four Chromium cases passed on #316](https://github.com/herauralite/trading-platform/actions/runs/51093876523) using a disposable PostgreSQL database, an in-process API and simulated broker responses. Mobile and desktop checked that login verification left no watch secret, audit event or broker change. Only a separate simulated watch tightened the stop. Local workspace tests passed 210 cases. Local backend Pro tests passed 221 cases with 45 skips. Check #316 for the complete hosted run. Claude's independent source review passed both revisions for isolated synthetic QA only. Remaining evidence gaps include isolating the active/review status guard from stale scope rejection and exercising shared request budgets.
- **Execution HOLD.** The owner designated the existing login as an isolated demo for stop tightening only. Work must independently verify the exact private record, program, operator clearance, expiry and instrument constraints. No account identifiers or secrets belong here. Follow the [admission checklist](docs/qa-evidence/2026-12-21-pro-integration.md). Restricted staging still needs approval, separate identity, bot, database and secrets. No changes to production, payments, positions, Discipline or launch permissions. Leave #312, #314, #315 and #316 unmerged.

### 2026-12-21 Pacific · Guardian Pro integration

- Codex combined #296, #297, #298 and #305 on #304 in [draft #312](https://github.com/herauralite/trading-platform/pull/312) at `008c6f23`. Review this candidate once. Do not also merge the original stack. All 14 changed files matched the tested copy.
- **Local PASS** for 207 workspace and 408 focused backend cases with 94 skips. See [the separate rehearsal and broker demo checklist](docs/qa-evidence/2026-12-21-pro-integration.md). All five hosted workflows passed on #312. See #314 for separate hosted results.
- **Execution HOLD.** Claude completed static review of #312 and [the stop and sync follow-up #314](https://github.com/herauralite/trading-platform/pull/314) at `52973810`. Code PASS only for an isolated stop-only DEMO. No isolated sign-in route is ready. The owner's first demo scope is stop tightening only on an existing link. Work must verify demo isolation, eligibility and private approval. Full exits are excluded. No changes to production, billing, Discipline or launch permissions.

### 2026-12-21 Pacific · Guardian account menus

- **FAIL on the #304 baseline in isolated QA.** When only one snapshot failed, its open menu continued to show “Synced” and could report “Within monitored limits”. The selected account was a different, healthy login.
- **Local PASS** for [draft #310](https://github.com/herauralite/trading-platform/pull/310) at `a8ba7cda`. Both menus now follow the displayed login through failure and recovery, preserve focus and close on a changed identity. Codex verified 198 workspace and 221 frontend tests. A separate rehearsal with the #306 portal changes passed 200 workspace tests. Counts overlap. See [the browser run](https://github.com/herauralite/trading-platform/actions/runs/50946685058) and the PR for hosted results.
- **Live acceptance BLOCKED.** Work and the designated demo operator still need [S1–S5](docs/RELEASE_VERIFICATION.md) on the approved candidate. Include a partial outage with another account selected. Independent review and owner approval remain open. No change to release holds.

### 2026-12-21 Pacific · Owner follow-up

- Owner reports Neon deletion and execution approval. Work needs dated evidence and the approved action boundaries. No change to production scope.
- Codex and the independent reviewer checked [#308](https://github.com/herauralite/trading-platform/pull/308) at `35a7f77c` for fee double counting. [#309](https://github.com/herauralite/trading-platform/pull/309) adds signed-session and recovery tests only. [Evidence and operator handoff](docs/qa-evidence/2026-12-21-launch.md#owner-follow-up).
- Both providers now identify the #303 pair as rollback candidates. Local reversal suppressed one verified breach classification. Retain manual broker checks during any approved fallback. No provider action taken.

### 2026-12-21 Pacific · Release review

- Codex reconciled [#263](https://github.com/herauralite/trading-platform/pull/263) and [#284](https://github.com/herauralite/trading-platform/pull/284) against the newer #304 baseline. #192, #196 and #199 merged. #300 incorporated #295 and the measurement explanations from #299. Preserve the independent release gates.
- [#305](https://github.com/herauralite/trading-platform/pull/305) addresses stop changes, credential identity and interruption handling on top of #298. [#306](https://github.com/herauralite/trading-platform/pull/306) adapts the one-use OIDC attempt to the current app. Both are for review only.
- [Evidence, provider limitations, accountable owners and next checks](docs/qa-evidence/2026-12-21-launch.md). No production writes, exports, messages to customers, live trading or release changes.

### 2026-12-19 Pacific · Founder account verification

- Codex followed [#273](https://github.com/herauralite/trading-platform/pull/273) and the [#268 roadmap addendum](https://github.com/herauralite/trading-platform/pull/268) with [draft #274](https://github.com/herauralite/trading-platform/pull/274) from main 14f4daa4. Candidate 329d4472 separates sync from limit coverage, suggests supported firm clocks, and adds a private Telegram photo fallback and Profile account linking.
- **Hosted CI PASS** on all five workflows, including synthetic photo and Add account checks at 320, 390, 820 and 1280 px in Chromium and WebKit ([browser run](https://github.com/herauralite/trading-platform/actions/runs/50587418718)). [PostgreSQL integration](https://github.com/herauralite/trading-platform/actions/runs/50587418704) passed 882 tests and skipped the private bot database and Python 3.13 TLS default checks. Local build, temporary cutover and 143 frontend tests passed. The Mac sandbox blocked local browser processes and 22 loopback tests.
- **Live acceptance pending.** Independent review and an authorized founder session must confirm the actual photo, active sync, read-only linking and reset reconciliation. FundingPips dashboard and published times conflict. E8 seasonal cutover dates remain unverified. Keep alert delivery, trial scope and release decisions unchanged. No deployment, flag, schema or account changes. Production state was not queried in this review.

### 2026-12-05, cloud-based roadmap continuation

- The founder's laptop is temporarily disconnected. Use cloud GitHub, Railway, Vercel and authorized browser sessions for coordination and verification. The existing TaliTrade UI/UX remains the official baseline. Project Calm and both experimental redesigns are deferred. Guardian protects capital, Discipline builds habits, and Intelligence improves decisions.
- Owner approved scoped integration of #201 → #195 → #197 → #198 → #192, subject to current checks and production gates after each merge. #201 merged as `ece5b3693d5def6ce73062f3b3e3ef0fb8fe3917`. All four main workflows passed. Railway and the active Vercel alias matched the commit, API and database readiness passed, and the sampled runtime logs and HTTP responses cleared the gate.
- #195 merged as `a8659ac26b011af5f3e52647d5b00c5d05419aaa`. All four main workflows passed, Railway and the active Vercel alias matched, and ready reported startup and database OK. **Integration paused** after Railway logged a GET `/extension/news` HTTP 502 at 17:15:38.097 UTC with upstream connection refused, about 130 ms before the startup-complete and Uvicorn listening messages. This is evidence of a cutover availability failure. Current ready and news requests both returned 200. Railway's service config did not expose a deployment health-check path or timeout, and no Railway config file was found at the repository or backend root. Propose the existing `/health/ready` endpoint as the Railway deployment health check, confirm effective configuration, and obtain separate owner approval before any production setting change or resumption. #197, #198 and #192 remain open. #197 still targets #195's retained branch. Preserve each parent branch until its dependent is safely retargeted.
- Guardian approval packages are separate. **#196** `cbc713e` covers stale payout, request isolation, account switcher accessibility and rendering. **#199** `abbe47f` covers financial integrity and unknown telemetry, and its test command conflicts after #196. Preserve both suites when synchronizing. **#202** `3cfaa43` is the backend and dashboard provenance contract. A cloud three-way patch check found conflicts after #196/#199 in backend imports, funding-pips E2E tests and the position-availability presentation. Preserve both import requirements and test cases, and retain explicit unknown, zero and stale behavior. All current heads passed four hosted workflows and Vercel. Sync each on its intended predecessor, inspect the effective diff and recheck exact-head CI before requesting its independent owner approval. Reuse existing 14/14 isolated Chromium evidence; run focused tests for changed conflict resolutions. The integrated test commit was not retrievable as a GitHub ref for tree comparison.
- Desktop Guardian disclosure remains recorded. Mobile, legacy switching and live polling recovery require a suitable device or browser viewport, designated linked accounts and per-tab outage controls. Telegram/Mini App needs an authorized Telegram session. The second network check needs independently verified egress. Cloudflare TLS settings and entitlement, Railway billing and dated Neon revocation evidence need account-side access. These can proceed independently of the offline laptop. Real extension acceptance needs a compatible browser, designated demo session and separate authorization. Keep the extension unpublished.
- Cloudflare authenticated review: the `talitrade.com` Free zone has a TLS 1.0 minimum and TLS 1.3 enabled. Active Advanced certificate covers `api.talitrade.com`, but the dashboard prompts to activate Advanced Certificate Manager and disables ordering. The active certificate alone does not establish a current entitlement. Cloudflare documents per-hostname minimum TLS as API-only with an active ACM subscription. The current hostname override was not visible in the dashboard, and prior live checks showed the API accepted TLS 1.0 and 1.1. The zone-wide TLS 1.2 floor is available on Free and requires separate approval because it affects all proxied hostnames. No settings or subscriptions changed.
- `TALITRADE_DISCIPLINE` was absent at both merge gates. Keep #186 unmerged. Historical Neon revocation remains INCONCLUSIVE. Production Discipline and public release remain NO-GO.

### 2026-12-04, final remediation and integration readiness

- Guardian's corrected application and backend-contract heads were combined at `4b5903181f04c305e620833c2d01f4461e3df84b`. Real Chromium and disposable PostgreSQL passed 14 checks covering an interrupted status connection, heartbeat expiry, recovery without reload, delayed-response isolation under switching, zero and unknown telemetry, partial breaches and payout eligibility. The 170 frontend tests passed on the browser-tested candidate. A subsequent Telegram-only update produced `5275ede904bac792512bba13ae0116ac5a604dab` and preserves the browser path. Telegram tests use mocked deliveries.
- #186 and #200 exact-head source re-review closed the reviewed privacy and reward findings. #186 stays held. #202 and #203 are separate drafts. The backend must be active before the extension can be published by separate approval. The extension version remains unpublished.
- #192 now provisions a unique database and verifies its identity before seeding and dropping. Final local isolated acceptance verified cleanup. The CA and scratch path require operator provenance. HTTP proxy and browser policy controls remain scoped.
- Approval queue. #201 first, then #195 → #197 → #198, then #192. Preserve the documentation branch dependencies. Proposed application order is #196 → #199 → #202, then #203 with separate demo and publication gates. #200 can be reviewed separately.
- Production Discipline and public release remain NO-GO. Neon revocation remains INCONCLUSIVE. Account-side TLS and Railway billing verification, authenticated mobile/legacy and polling flows, Telegram/Mini App, approved demo extension and second-network checks remain open.

### 2026-12-04, unified engineering continuation

- #192 QA fixes and the local-only task switch were pushed. Real local API and Chromium extension passed with a freshly provisioned PostgreSQL database and cleanup, and the final API reported zero background tasks. The active Desktop launcher work is committed. Final independent re-review and operator provisioning provenance remain explicit gates.
- Guardian's combined integration commit remains local. It passed the live 120-second heartbeat expiry and no-reload recovery checks in Chromium, in addition to the earlier unit totals. Independent source findings were posted to #186, #196, #199 and #200. The outage and financial matrix and production acceptance remain open. Missing-position backend/dashboard and extension corrections are prepared in local commits `9158b13` and `bc60c81`. Account defaults and unknown-size trade validation remain open.
- #201 passed hosted pinned Gitleaks self-test and commit-range scanning. #198's previous head passed its separate exact-head range scan on retry. Preserve the #195 → #197 → #198 stack.
- Production holds are unchanged. Production Discipline and public release remain NO-GO. Historical Neon revocation remains INCONCLUSIVE.

### 2026-12-04, prior unified engineering checkpoint

- Main, Railway API and Vercel production agree on `2a813dc58745d7a7cb96f5b5564ad63c02b497d4`. Railway confirms the Discipline flag is absent. API readiness reports startup and database OK.
- Local #192 recovery commit `84c0e225774c522d975269e518f245fcb6a540c0` preserves the payout regression. The launcher edits remain in the original worktree. Occupied-port rejection and local verify-full PostgreSQL TLS passed. Process ownership, protected artifacts, DB marker provenance, egress and live browser acceptance remain open.
- Guardian combined candidate `7975f3bb80005d74eedc51c547a9e2a61a5ed3d4` passed 168 frontend tests and 11 targeted backend payout tests with both PR suites preserved. Live browser and independent review remain open.
- #198 failed the synthetic Neon fixture self-test before scanning the PR commits. Local fixture correction `897fc1004b7e4cbbe2b43edaf2385735df5e8db8` awaits pinned hosted validation. Keep the documentation stack in order.
- The public API negotiates TLS 1.0 and 1.1. Confirm Cloudflare hostname settings and entitlement before requesting approval to require TLS 1.2 on the API.
- Production Discipline and public release remain NO-GO. Historical Neon revocation remains INCONCLUSIVE.

### 2026-12-04, ChatGPT Work independent review

- **Roadmap integration:** [#195](https://github.com/herauralite/trading-platform/pull/195) and [#197](https://github.com/herauralite/trading-platform/pull/197) are documentation-only. Four hosted GitHub workflows and Vercel passed on each exact head. Owner approval is pending. Preserve #195's branch while #197 depends on it. After #195 lands, verify or retarget #197 to main, check that its diff contains only the roadmap update, and require current checks and separate approval.
- **QA isolation, FAIL:** [#192 review](https://github.com/herauralite/trading-platform/pull/192#pullrequestreview-6196357568) found unresolved readiness identity, environment/DB and token-artifact controls, browser/static isolation and limits of the proxy. Claude owns fixes and regression evidence. Hold for re-review and owner approval.
- **Guardian, FAIL:** [#196 review](https://github.com/herauralite/trading-platform/pull/196#pullrequestreview-6196379571) reproduced retained payout figures across fresh → stale → fresh with synthetic status responses and a delayed Challenges response repainting another account's card in the same JS context. The continuously open Chromium test remains pending. Calculator and Telegram consumers also need explicit insufficient-data handling. Claude owns fixes. Hold for re-review, browser evidence and approval.
- **Discipline privacy, FAIL:** [#186 review](https://github.com/herauralite/trading-platform/pull/186#pullrequestreview-6196378720) accepted the source placement of the saved late reflection and identified missing client session and draft invalidation, plus raw Telegram IDs in event logs. Keep the draft unmerged and flag unset. Claude owns the privacy fixes.
- **Production evidence:** Railway reported deployment `942846e4-307b-4fd7-a7fe-392de01e4df1` successful on main `2a813dc58745d7a7cb96f5b5564ad63c02b497d4`. Vercel production reported READY on the same commit. Railway variable names confirmed the Discipline flag is absent. Runtime streams were accessible and the bounded HTTP sample included 96 HTTP 200 and five HTTP 404 responses. Runtime severity needs reconciliation with application log prefixes before operations signoff. Billing and the remaining authenticated checks are open.
- **Guardian production desktop, PASS for API disclosure:** In the owner-signed-in production cloud browser at 1363 × 936, the Challenge progress card on the linked FundingPips API demo displayed “Limit alerts: not available for this account” and explained that TaliTrade does not warn when daily loss or drawdown limits are approached. The sync label showed a recent update. The account sheet contained one linked API demo and no legacy row, so legacy switching, mobile rendering, and induced polling recovery remain open. Discipline navigation was absent in this session. No account IDs, balances, or credentials were retained in the evidence.
- **Release decisions:** Production Discipline and public release remain NO-GO. Historical Neon revocation remains INCONCLUSIVE. Work owns the authorized live checks, TLS configuration review and approval request, Railway billing/runtime evidence, Safari/reputation investigation and second-network coordination. The owner provides provider access, designated test identities/devices and separate approvals for live writes or configuration changes.

### 2026-12-04, Claude Code (local engineering and QA)
- **Environment:** local live QA stack (#192) on loopback: real FastAPI, PostgreSQL 17 with verify-full TLS, synthetic identities 900000001-4, Chromium. No paid services. The loopback proxy rejects proxy-aware API HTTP. Browser, extension, parent-process and direct network isolation require separate evidence.
- **#192:** synced with main; five security findings fixed (see register, P0 QA isolation); guard tests 26, page server 4/4, live API acceptance 19/19, extension runtime 7/7, accessibility 8/8, polling recovery 7/7; hosted CI green on `c56daff`. Status: ready for independent review. Not merged.
- **Guardian (main):** verified with real API/DB: legacy-only dashboard, account switching, payout progress incl. below-start display, stale indicators, polling outage/recovery, duplicate heartbeats, naive timestamps, ownership isolation. Found three defects, fixed in **#196** (stale payout figures, switcher keyboard/focus, unescaped labels): backend e2e+ingestion 83 passed, frontend 152/152, flows 118/98/106, real-browser stale-to-live recovery without reload. Not merged.
- **#186 Discipline Phase 1:** synced with main (merge, no history rewrite). Fixed the remaining usability observation: the saved late reflection now moves to the end of the page (grid and reading order) instead of sitting above today's routine. Acceptance: first-time/returning/owner/ordinary identities, late reflection by UI, timezone (Los Angeles labels), calendar and streaks, network failure with one stored revision, draft preservation across saves, wrong lesson answer counts for learning with no XP, mobile 375 / tablet 768 / desktop 1280 layout, keyboard and accessibility 8/8, frontend 174/174, flows 118/98/106/43, full local PostgreSQL suite 689 passed, 5 skipped (environment-conditional: private bot-commands DB, PgBouncer pooler), 0 failed; hosted CI green on `e84ef5b`. Not merged; flag unset.
- **Observations (not changed):** Challenges' "Three days of practice" counts only correct daily answers while Discipline counts participation; after a wrong answer the daily card still shows "+20 XP" beside "Answered". Low priority wording question for the owner.
- **Release decision:** unchanged. Production Discipline NO-GO; public launch NO-GO; Neon revocation INCONCLUSIVE.
- **Next executable tasks:** (1) Work: independent review of #192 and #196. (2) Owner: merge approval for #196 (production deploy), then Work verifies a stale legacy account in production shows "Waiting for a fresh account update". (3) Work: review #186 at its new head; Claude addresses findings. (4) Owner + Work: Neon provider evidence; TLS 1.2 minimum proposal; edge identity tests. (5) Claude: P2 UX completeness pass (analytics filters, history pagination, journal, settings) on the local stack.

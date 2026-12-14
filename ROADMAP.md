# TaliTrade — Product roadmap and release objectives

**Canonical shared plan for the owner, Claude Code, ChatGPT Work, Codex, and other engineering sessions.**
Last baseline review: 2026-12-04 (UTC). This is a living document, not a guarantee that the snapshot is still current. Verify current GitHub refs, CI and deployment evidence before acting.

**Release decision: NO-GO for production Discipline and public launch. GO for scoped stabilization and isolated local QA.**
**Public launch target: January 1, 2027.** It is a target, not permission to bypass a release gate.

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

### Verified GitHub snapshot, 2026-12-04 (Codex continuation)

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
- Review #192 independently before merging: loopback-only services, isolated TLS-verified QA database, fail-closed environment/host checks, staging-only or ephemeral keys, test tokens and artifacts gitignored, no production auth paths, no external broker or Telegram traffic from synthetic QA. Inspect actual deployment packaging and outbound controls, not only documented intent.
- Preserve repeatable real FastAPI/PostgreSQL acceptance, browser/keyboard tests, extension runtime on a local-only QA build, concurrency/replay tests and outage checks. Investigate the account-setup timing flake rather than masking it.
- Use [release verification](docs/RELEASE_VERIFICATION.md) as the test matrix and promotion process. The local live QA runbook/evidence from #192 becomes canonical only after review and merge.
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
| P0 | Historical Neon credentials | **INCONCLUSIVE**: two historical exposed values; production migrated to Railway. No historical authentication was attempted and revocation not proven. Obtain dated provider reset/deletion evidence covering both values; no secret disclosure, no unauthorized testing, no silent waiver. | Owner + Work / Neon |
| P0 | QA isolation (#192) | Launcher-owned provision, OID-bound startup and cleanup verified against a fresh scratch database. Exact-head source review found no blocker in the documented boundary. The pinned CA and dedicated scratch path are trust anchors. Abrupt termination can leave an orphan. Owner approval open. | Codex + owner |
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

No agent may treat this roadmap as authorization to merge #186/#192, enable Discipline, change production infrastructure, create paid services, initiate payment, perform trades, send real customer notifications, alter real customer data, or rotate/delete credentials. Existing specific owner approvals apply only to their stated scope. Reconfirm before new gated actions.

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

### 2026-12-14, Founder-beta review transition

- Founder reiterated request to proceed with live founder access. #247 remains frozen at `d0f7773480e885ab4b5e65a9325078d6809135dd`, all five hosted workflows PASS. No independent review submission or assigned reviewer was available at inspection. Repository auto-merge disabled. Moved #247 from draft to ready for review; this does not approve or merge it. No code changes. Existing HOLD in PR body remains binding.
- Next dependency is an actual separate reviewer and normal authenticated founder/control-user session. HQ mission draft is not evidence of execution. No production deployment, flag activation, public release or additional approval request. Preserve pre-activation gates and existing /app; do not treat green CI as live acceptance.

### 2026-12-14, Freeze green founder-beta candidate for independent review

- #247 exact head `d0f7773480e885ab4b5e65a9325078d6809135dd`: all five hosted workflows PASS. PostgreSQL/PgBouncer integration logs: 795 passed, 2 skipped (private bot command DB unavailable; Python <3.13 TLS default behavior), 869 warnings, no failures. Replacement job: 22/22 contract/DOM tests, original CSS, build/rehearsal, actual Chromium desktop/tablet/mobile, 30-second intercepted outage and recovery, session rejection, packaged founder route denial and revocation all PASS. Evidence: [replacement](https://github.com/herauralite/trading-platform/actions/runs/49256098513), [PostgreSQL](https://github.com/herauralite/trading-platform/actions/runs/49256098621). These are CI and synthetic-browser evidence, not live acceptance.
- Frozen candidate: no further implementation changes unless a concrete review or acceptance failure requires them. No independent review submission or review thread was present at inspection. Request independent exact-head review and explicit disposition of all mandatory stabilization gates. The founder's deployment authorization is recorded; no need to request it again for unchanged scope.
- Rechecked production: Vercel READY deployment dpl_4p4ks9pMmdbkMzxtETVpLwjDegR6 and Railway SUCCESS deployment 418bfd80-4524-42b2-a6a0-ae18006c8209 both on main 6d452476b6665560f38f581fe2f7a7ef9094773a. Railway rollback eligibility true; TALITRADE_DISCIPLINE absent (names only). Rollback permissions and live acceptance remain to be independently reconciled.
- Next: separate reviewer inspects backend founder eligibility, production packaging, per-session ownership, persistence, sync and stale-data paths, rollback and release restrictions. Verify founder identity privately from normal authenticated session and designate separate control account. Once pre-activation gates pass, merge only exact reviewed candidate with flag off, verify main CI, provider SHAs, readiness and owner/control denial; only then allowlist verified founder and perform authenticated acceptance. No global flag, spending, trades, customer-data writes, or public launch. Stop on failures; restore known-good pair and retain additive tables. Do not count owner beta acceptance as a prerequisite for making the gated test route reachable with the flag off. No merge or activation performed in this session.

### 2026-12-14, Founder-only beta packaging and access gate (ChatGPT project)

- Starting #247 `39d780d91b5eb5abd45ac065068f49c25b27ce66`: all five hosted workflows PASS. Actual Chromium with intercepted synthetic requests passed desktop/tablet/mobile, 30-second outage, last-known values, recovery without reload, account isolation, rejected-session clearing and no page errors. This is not authenticated production acceptance.
- Founder-only testing is the immediate goal, not a general launch. Candidate `bde9bd4a6f27ba011b8dab9bd134cb3f159b2db9` adds temporary canonical /founder-beta packaging, using the same original Revision 2.1 renderer and existing normal /app authentication. Normal /app remains unchanged. New read-only /discipline/founder-access checks a session principal against exactly one numeric TALITRADE_DISCIPLINE allowlist entry; off, global and multiple-user values deny. Browser gate before workspace fetch and entry/Review actions; denial clears private UI without deleting normal session. Backend existing endpoint ownership controls remain authoritative; a static shell is not a private resource. No fixture data packaged for production.
- Added backend eligibility and no-day-side-effect tests, DOM denial and revocation tests, and actual Chromium checks of built founder route. On bde9bd4, the replacement workflow passed all 22 DOM/contract tests, original CSS check, build, cutover rehearsal and real Chromium checks of packaged founder-route denial/revocation plus prior transport checks. The frontend baseline test failed solely because the new explicit rewrites were not yet listed in its exact expected array. Corrected that expectation and added no-store/noindex assertions at d0f7773480e885ab4b5e65a9325078d6809135dd; npm test and secret scan now PASS, remaining exact-head jobs pending at observation. Need independent review, verified owner identity, authenticated owner/control-user acceptance, rollback/readiness and required release gates before any activation. Existing production app and flags unchanged; no merges, deployments, spending or production writes. The temporary founder route is a test bridge, not a change to the eventual replacement direction.

### 2026-12-14, Founder beta priority and Chromium acceptance (ChatGPT project)

- Founder clarified the objective is real owner-only product testing with their own trading accounts, not a public launch or another visual prototype. All five hosted workflows passed on starting #247 head `373a445f8f38041b4ad9637a44e0bf0259059692`.
- Added actual Chromium acceptance of the replacement with all site/API requests intercepted: desktop/tablet/mobile, multi-account identity, 30-second outage, last-known values, recovery without reload, session rejection. First CI attempt `e27d6db` failed during browser dependency installation because Ubuntu 26.04 is unsupported by the pinned Playwright version; browser assertions did not execute. Corrected to Ubuntu 24.04 at `4a1be062d23ce0fd611391bf9079d45a383f9382`; browser installed but Playwright wait_for_function was blocked by the candidate's CSP (unsafe-eval forbidden). Changed test assertions to direct Chromium CDP evaluation with CSP enforcement preserved; latest candidate `39d780d91b5eb5abd45ac065068f49c25b27ce66` awaits hosted evidence. Neither failed attempt establishes an application failure or a browser acceptance pass. This is synthetic transport acceptance, not live authenticated or independent acceptance.
- Railway development environment has a separate named PostgreSQL service and older application deployment; isolation, credential separation and actual suitability not established. No changes made. Production remains on main. Next executable dependency: verify exact-head browser results, independent review, authenticated founder/control-user checks and safe actual deployment integration with verified rollback. No public release or global Discipline activation; no production writes, merges, spending or deployments performed.

### 2026-12-14, Revision 2.1 Discipline completion and rollout review (ChatGPT project)

- Founder requested completion of Discipline and live replacement. Start #247 `c0bfaa898fd1a863d9092dcd5bb111bbe10971ed` (five hosted workflows PASS); candidate `373a445f8f38041b4ad9637a44e0bf0259059692` retains approved Revision 2.1 CSS and backend gates. Extended plan details, reflection inputs, four-week consistency, previous-day reflection and date/revision-bound drafts. Added synthetic DOM coverage of complete rest-day routine, wrong-answer participation, late-reflection separation, concurrent edit protection and access withdrawal. Replacement workflow (including normal build, cutover rehearsal and offline artifact) and secret scan PASS on this exact head; remaining hosted checks pending at observation. No live provider or real-browser acceptance claimed.
- Railway production API deployment `418bfd80-4524-42b2-a6a0-ae18006c8209` SUCCESS on main `6d452476b6665560f38f581fe2f7a7ef9094773a`; rollback candidacy reported true. Production variable names verify `TALITRADE_DISCIPLINE` absent. No variable values read into report. Existing Vercel rollback reference from previous checkpoint remains subject to recheck at activation.
- Remaining gates: real isolated browser and backend acceptance of the replacement on designated identities/devices, independently reviewed release candidate, verified founder identity for owner-only allowlist and control-user denial, actual production build/routing integration (rehearsal is not activation), coordinated recovery/readiness and unresolved provider/security gates. Preserve original design; do not merge #186's legacy visual shell or globally enable Discipline. No production changes, deployments, merge or spending performed. Production replacement HOLD; public release and production Discipline NO-GO until gates pass.

### 2026-12-14, Revision 2.1 production cutover preflight (ChatGPT project)

- Founder requested production replacement. Approval of the objective is recorded; required acceptance gates have not been waived. Start #247 `b3563ec50a60937c8f6abe57c54b9625b518745b`: all five hosted workflows PASS. Current Vercel production alias www.talitrade.com resolves to READY deployment `dpl_4p4ks9pMmdbkMzxtETVpLwjDegR6`, main `6d452476b6665560f38f581fe2f7a7ef9094773a`; listed as rollback candidate. No rollback or production promotion attempted.
- Deployment blocker: normal Vite output and Vercel /app rewrite still use the existing app.html. Draft #247 at `c0bfaa898fd1a863d9092dcd5bb111bbe10971ed` adds canonical account/connection deep-link initialization and a disposable build rehearsal using the actual replacement HTML, absolute assets, version marker and unchanged CSS, excluding offline fixture artifacts. Normal public/dist and production routing remain unchanged. All five exact-head hosted workflows PASS; replacement job confirms normal build, temporary cutover rehearsal, original CSS comparison, DOM tests and offline artifact build/upload. This does not establish real browser or production acceptance.
- Before activation: validate cutover package and real Chromium/authenticated isolated acceptance (Telegram, provider onboarding, account lifecycle and isolation, S1–S5, Review persistence, disabled Discipline for ordinary users), resolve blocking review findings, verify coordinated Railway/Vercel recovery controls and production gate dependencies. Actual build activation requires a reviewed deployment integration change with exact-head checks; do not promote the current preview or offline artifact.
- #247 remains HOLD; production Discipline and public release remain NO-GO, historical Neon revocation INCONCLUSIVE. No production writes, merges, deployment, feature activation or spending performed.

### 2026-12-14, Revision 2.1 entry UI and offline review (ChatGPT project)

- #247 start `3ac210a36db3f6ae9025f9fda03d6882166addd5`: all five hosted workflows PASS. Canonical Telegram web sign-in (existing widget/OIDC contracts), callback invalidation, local sign-out, read-only Match-Trader onboarding and service gating wired in replacement UI. Live entry restricted to canonical /app; no live credentials collected or production routes changed.
- Intermediate `02f2c5d4d84af6fe2234281ba6ebcab22a7f7789`: replacement contract and synthetic DOM tests PASS, exact original CSS check PASS, secret scan PASS. DOM coverage exercises noncanonical refusal, config/button, callback success/mismatch, onboarding availability and explicit submission, account refresh and local sign-out. This is jsdom with intercepted requests, not real Chromium or live Telegram/broker acceptance.
- Ending candidate `b3563ec50a60937c8f6abe57c54b9625b518745b`: adds offline HTML review builder and CI artifact output, with candidate renderer/CSS preserved and synthetic memory-only data, blocked network and no live login/onboarding. Exact-head replacement workflow (including DOM tests, CSS check, build and upload) and secret scan PASS. [Offline HTML artifact](https://github.com/herauralite/trading-platform/actions/runs/49242467887/artifacts/16729657094) generated; retention 3 days. Other exact-head checks pending at observation. Not live or verified real-browser acceptance.
- Next: check final exact-head CI/artifact, exercise isolated real-browser multi-account polling and recovery, private Review persistence and auth/onboarding against designated test services, and independent review. Other provider onboarding, real Telegram Mini App/extension parity, account setup lifecycle and release gates remain unverified. No production writes, merge, deployment, spending, or feature flags changed; #247 HOLD, production Discipline and public release NO-GO.

### 2026-12-14, Revision 2.1 replacement continuation (ChatGPT project)

- Founder direction: original Revision 2.1 (#246) is the replacement, not a hybrid of the legacy app. Candidate remains isolated from public/dist in draft [#247](https://github.com/herauralite/trading-platform/pull/247); original stylesheet unchanged by this session. Main observed at `6d452476b6665560f38f581fe2f7a7ef9094773a`. No production routing, flag, deployment, or customer-data changes authorized.
- Starting head `49cbabdd5425d8182d7c37809a5969bc71415cd5`: all five hosted workflows passed, including the replacement contract and CSS check. Review bindings remain subject to isolated persistence and browser acceptance.
- Ending candidate `3ac210a36db3f6ae9025f9fda03d6882166addd5`: bounded automatic refresh and retry, session invalidation, same-session stale balance reconciliation, focus handling, and additional contract tests committed. Intermediate `1cdd373` replacement, backend and secret-scan workflows passed; latest exact-head results not yet established. No live browser or database tests run by this session. S1–S5 remain open; verify request timing for multiple accounts, outage recovery, dialog/focus behavior and cross-session privacy.
- Telegram and read-only Match-Trader onboarding contract helpers prepared, not yet wired to the candidate UI. Canonical login host and provider acceptance gates must be preserved; never collect real credentials in an exposed preview. Next: wire entry UI and test against isolated synthetic services, then produce a downloadable interactive review of the actual replacement with explicit evidence labels. No fresh Telegram sign-in or connection creation performed.
- #247 remains HOLD; preserve the existing production release and Discipline NO-GO, Intelligence restrictions and unresolved historical Neon gate. No merge, rollout, production access, broker writes, spending, or flag changes in this session. Separate roadmap PR only; coordinate with other documentation branches before merging.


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

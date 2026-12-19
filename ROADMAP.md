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
| [#199](https://github.com/herauralite/trading-platform/pull/199) | Deployed with founder authorization on 2026-12-10 at main `a847ae0b226436411f6335d06b6c61471111de23` from candidate `5e5a35c310ad9a895d0171707dce5e14b4e97799`. Codex owns the [cutover evidence and main CI results](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7578185566). See the [final founder approval package](https://github.com/herauralite/trading-platform/pull/199#issuecomment-7577901352). |
| [#200](https://github.com/herauralite/trading-platform/pull/200) | Draft at `22e6e4b188bea1dabfab4a5b20905b12c45ef92a`. The 95 XP total includes the practice bonus. Four workflows, Vercel and independent source review passed. |
| [#201](https://github.com/herauralite/trading-platform/pull/201) | Draft at `897fc1004b7e4cbbe2b43edaf2385735df5e8db8`. All four hosted workflows passed, including synthetic fixture and actual range scanning. |

| [#202](https://github.com/herauralite/trading-platform/pull/202) | Draft against accepted #199 main `a847ae0`, candidate `0fdee23057ddc02149d0811910b5dbc862a4d4b5`. Codex owns integration. The [independent backend source PASS](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7582177683) applies to the preceding head. Browser testing reproduced reversed timestamp order in both published clients. [Exact-head CI passed; unchanged Claude probe 40/46 on both heads, independent disposition pending](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7582601877). The candidate separates client timestamp age from receipt age and withholds legacy position retirement. [Exact-head QA and independent re-review request](https://github.com/herauralite/trading-platform/pull/202#issuecomment-7582431937). Rollout HOLD. |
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

### Milestone B.1 — Motion & Craft (founder-approved direction, isolated; does not gate or outrank Milestone A)
- Founder decisions, 2026-12-07: account sheet uses the **immediate exit** (no held close; the switch runs first and in full); landing uses the **Cinematic + Connected Ecosystem hybrid**; onboarding uses the **state-driven progress rail** (Verify → Connected → First sync → History → Setup); **every risk alert stays immediately visible** (no delayed or animated risk warning). These decisions authorize scoped implementation and isolated QA only, not merges, deployments, spending or changes to release restrictions.
- Foundation #217 (`feat/motion-foundation`, `6d7e755`, browser checks 55/55): Motion System runtime, tokens, reduced-motion and a11y rules; independent source re-review PASS for prior findings; all hosted checks green; synchronization with #185/#198/#211 rehearsed with both test lists kept. Ready for integration review, not authorized to merge.
- Stacked on #217, one narrow PR per surface: #218 account sheet (`7e8e6b5`), #219 notifications (`6b169b2`), #220 onboarding rail (`5d98bdb`). Independent of #217 and based on main: #221 landing (`b13ebfc`). Heads as of 2026-12-07; check the PR before acting. Each carries `docs/qa-evidence/motion-*/` with before/after recordings, desktop/tablet/mobile screenshots, synthetic acceptance, regression, reduced-motion, performance, failure/recovery, rollback and untested environments. No prototype branch, prototype server, synthetic handler or fixture ships in deployed assets.
- Principles: no idle loops; no animated financial numbers and no interpolation between accounts; no delayed risk warnings; reduced motion, keyboard and fallbacks for every effect; load-time and post-load layout shift reported separately.
- Ownership: Claude Code implements and maintains #217–#221 and their evidence; Codex is integration lead and independent reviewer; the founder authorizes any merge or deployment. Sequencing after authorization: #217 first, then #218/#219/#220 rebased onto main in that order; #221 independently.
- Open findings for other owners (not fixed in these PRs): `formatMoney` builds an `Intl.NumberFormat` per call, a possible contributor to the account-switch long frames, not a confirmed root cause of all of them (they occur with and without motion); drawer `.btn-reset` specificity removes the tab pill styling; notification drawer height changes by tab (447 → 269 px); post-load layout shift from the app's dashboard rebuild and sheets (onboarding rail contributes 0); first-run `motion_browser_check` showPage reduced-motion flake.
- Not tested anywhere in this milestone: Safari/WebKit, Firefox, Telegram WebView, physical devices and screen readers.
- Exit: founder authorization per PR, exact-head CI, independent review, and post-merge production smoke with rollback by revert.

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
| P0 | QA isolation (#192) | Merged after independent review and exact-head checks. QA uses a launcher-owned scratch database and isolates browser requests within its documented boundary. Keep production QA overrides unset and keep the local proxy limitation in the runbook. | Work |
| P1 | API TLS hardening | TLS 1.2 minimum and TLS 1.3 enabled. Fresh external scan verified TLS 1.2/1.3 only on all four API edge addresses and a valid hostname certificate. Authenticated integration checks and independently verified second-network identity remain open. | Work + owner |
| P1 | Safari certificate warning / reputation | Cause unconfirmed; do not infer categorization is the cause. Capture affected hostname, issuer, dates, error and network without bypassing warning. Check authoritative reputation/category and request accurate SaaS/IT categorization only if warranted and authorized. | Owner device + Work / provider |
| P1 | Guardian production acceptance | Desktop API disclosure previously passed; live mobile, legacy dashboard, account switching, payout progress and supported delivery need current evidence. Local real-API acceptance of #190/#191/#193/#194 passed 2026-12-04 and found the #196 defects below. | Work + designated test session |
| P1 | Guardian reliability and financial integrity (#199/#202/#203, #173) | #199 deployed on founder authorization at 06:59 UTC on Dec 10. The [independent review](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7577570991) confirmed synchronization with main `9ebce40` and preservation of #225/#226/#227. Codex reproduced the retained payout window, linked-size trade exclusion and delayed journal repaint on `ebc4911`. Correction `5e5a35c` passed 183/183 local frontend tests. [Four hosted workflows and Vercel passed on that exact head](https://github.com/herauralite/trading-platform/pull/199#issuecomment-7577782137). It clears the countdown on every payout render, requires verified eligibility for a window, uses trade-reported size for exclusions, guards journal responses and labels unknown position status when it reaches the renderer. Older open tabs require a reload. Claude’s isolated QA and independent source re-review confirmed all three corrections. The separate probe improved from 2/18 to 16/18. Two P3 cases remain documented. Payout and journal are hidden in tested navigation, and the backend suppresses the countdown. Upstream telemetry provenance and integration conflicts remain for #202/#203. [Final founder package with primary evidence, quiet-window cutover and rollback](https://github.com/herauralite/trading-platform/pull/199#issuecomment-7577901352). Railway and Vercel serve main `a847ae0`. Public readiness and the served Guardian asset passed. [Independent infrastructure and public-only acceptance requested](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7578043058). #173 `49470f0`: fee-precision finding resolved within the reviewed scope (Dec 8). #202 `0fdee23` HOLD. Duplicate rows and out-of-order delivery reproduced on production-source main and the first synchronized candidate using disposable PostgreSQL. The candidate withholds ambiguous position writes and serializes updates by client timestamp. Installed v1.2 clients can timestamp an older scrape later. Unseen positions can remain active and listed positions can still be updated or reopened. A fresh scrape can still capture stale broker data. Rollback to current main reintroduces false closes/reopens. G1–G4 remain outstanding, including separately authorized notice and at least 48 hours of lead time; the merge deploys, so it cannot be authorized until they hold (user notice sent first). #203 `b11fc5f` HOLD: unknown counts and partial position lists are sent with `hasPositions: null`, so a backend without #202 answers 422 and leaves stored positions alone; complete and confirmed-zero snapshots still reconcile (20/20 on each backend). Deploy (N, D), extension acceptance (A, which needs its own ingestion scope) and distribution (P) each need separate founder authorization; see `docs/rollout/extension-provenance-upgrade-plan.md` on #202. Unpacked extensions are never assumed to be remotely revertible. | Claude Code (temporary review cover: ChatGPT) + owner |
| P1 | PA-014 production QA writes / authenticated acceptance | #225 merged and deployed (main `e9cfe0d`): Vercel and Railway at the merge SHA, 4/4 main workflows, public readiness 9/9, no 5xx in the bounded log sample (checkpoint 7524546950). Infrastructure and public acceptance PASS; authenticated functional acceptance PENDING. Dashboard read paths reviewed on loopback (Dec 8): no user-data change from the dashboard's GETs or a real browser session, but sign-in writes, and GET `/auth/me` can write for identities with legacy FundingPips rows (see 2026-12-08 log). Authenticated acceptance needs a founder-authorized scope with a designated synthetic or owner test identity; requirements listed in the log. | Owner authorization + Claude Code |
| P1 | FundingPips account lifecycle integrity (#226; integration prerequisite for #199) | Found Dec 8: `GET /auth/me`, sign-in, extension writes and "Remove account" paths undid explicit FundingPips disconnects and removals. Supplement (from the #199 preflight HOLD): the startup legacy backfill, which runs on every deployment and restart with no user signed in, restored disconnected legacy accounts and overwrote canonical details with stale legacy data. A legacy id owned by another user aborted startup. This predates #199; no production change has been established. Correction in draft #226 `330faab`: disconnect/removal markers, a guard in the shared writers (409), explicit reconnect only, atomic locked disconnect and account writes, read-only `/auth/me`, and an idempotent startup backfill that creates missing rows only and skips disconnected, removed and other-owner accounts. A refused sync is not retried. Review follow-ups (Dec 8): startup candidates are re-checked under the lock with an atomic insert-only write; "Remove account" takes the same lock and order as linking (the inverse-order deadlock is gone), and a legacy-only removal leaves a canonical marker. 24/24 PostgreSQL regressions (15 of the first 17 fail on `e9cfe0d`, 3 on `9e6a482`; 5 of the 7 interleaving tests fail on behaviour on `254efb6`, including a real deadlock); hosted CI 6/6 green at `330faab` (pytest-postgres 721 passed, 2 skipped). Merged and deployed 2026-12-09 at main `a7efb97` with founder authorization; independent infrastructure acceptance scoped PASS (#205 comment 7562952336), public acceptance pending. Restart lock-order fix: draft #227. Then #199 integration. Until then authenticated QA must not disconnect or remove accounts, and must count `/auth/me` as a possible write for legacy rows. Even after deployment, sign-in legitimately migrates unmigrated legacy accounts; the founder's conditional acceptance scope stands. Recovery evidence: F7 scoped PASS (#205 comment 7561676087). | Claude Code + owner |
| P1 | Live transport recovery | Local real-browser polling fix passed; production outage/recovery and truthfulness still open. SSE-specific gate not applicable unless implemented. | Work + disposable authorized tab |
| P1 | Telegram / Mini App | Real sign-in, /status, /accounts, /alerts, Mini App parity and supported notification delivery; designated test bot/chat and identities. | Work + owner |
| P1 | Extension v1.2 | 7/7 local Chromium QA-copy checks reported; production build against actual authorized demo broker session remains open. | Claude + owner |
| P1 | XP replay | Real local PostgreSQL concurrency passed; designated production test identity and explicit write authorization required. | Work + owner |
| P1 | Edge identity | Two genuinely independent egress networks, no shared bucket, approved defensive header rejection tests; redact identifiers and secrets. | Work + owner cellular/second network |
| P1 | Railway billing/runtime | Runtime and deployment readiness verified in the monitored rollout windows. Signed-in Billing shows a past-due $5.49 November 29 invoice after a declined card, with a service disruption warning. Owner handles billing separately. | Owner + Work |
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

### 2026-12-10, #227 PostgreSQL 18 verification

Engineering PASS at `bd20c1d` on isolated PostgreSQL 18.7: 38/38 startup and lifecycle tests, recovery from all 247 injected startup interruptions, and all three atomic groups roll back completely. The cross-table deadlock is resolved. #227 opens two narrow deadlocks, shown only on synthetic pre-migration data, with no production path found in the code; see the #227 description. #226 public acceptance is now a scoped PASS. Codex owns #199, which stays on HOLD. #227 awaits founder authorization.

### 2026-12-09, startup lock-order fix (draft #227)

Founder-requested correction of the restart finding below. Draft [#227](https://github.com/herauralite/trading-platform/pull/227) at `bd20c1d`, based on main `a7efb97`. No merge, deployment, production restart or authenticated QA; #199 unchanged.

- **#226 acceptance.** Independent infrastructure acceptance is a scoped PASS (comment 7562952336), and all four main workflows passed. Public acceptance (Grokbot) is pending.
- **Cause.** Two startup steps ran all their DDL in one transaction, holding strong locks on one table while waiting for the next: `ensure_connector_tables`, and the Match-Trader `ensure_schema` (found during this work; a history request deadlocks with it).
- **Fix.** Each startup statement runs in its own transaction, so startup never holds one table while waiting for another. The `positions` index swap, the `position_key` backfill and the account dedupe stay atomic. Request code and #226 protections are unchanged.
- **Evidence (isolated PostgreSQL 17.6, synthetic identities).** 14 new tests: 13 fail on `a7efb97` (the other guards against partial startup), all pass on #227. Full backend suite 732 passed, 5 skipped, including the 24 lifecycle tests; 95/95 in each of 3 repeats of the affected suites. Hosted CI: see the PR.
- **Deployment.** No schema, data or configuration change. The fix is in startup, so it protects its own deploy. Rollback is a revert, after which the risk returns.
- **Remaining risks.** Startup still briefly blocks one table at a time and waits behind long queries. A failed startup keeps the statements already run; the next start completes them. Row-level deadlocks during a marker carry-over remain theoretically possible.
- **Proposed order.** Review and authorize #227, deploy it first, then synchronize #199 (merges onto it without conflicts).
- **#199 HOLD** until: public acceptance of #226, this risk resolved or explicitly mitigated, exact-head CI, independent review and fresh founder authorization. Codex has not yet confirmed branch ownership. Public release and production Discipline remain NO-GO.

### 2026-12-09, #226 engineering assurance; #199 compatibility with the new main

Engineering only: no merge, deployment, production access or #199 change by this session.

- **State.** Codex merged #226 (main `a7efb97`; its tree is identical to `330faab`) and reports Railway and Vercel at that SHA (comment 7562606880). Independent infrastructure and public acceptance were not yet recorded at 19:08 UTC.
- **Assurance.** Migration, lifecycle guards, backfill and transaction boundaries re-read at `330faab`; no finding requiring rollback. Marker carry-over matches only the user's own disconnect. A refused heartbeat refreshes the in-memory cache, but no reader reviewed shows a removed account.
- **Finding (low severity, non-blocking): restart lock order.** The startup migration locks `connector_lifecycle`, then `trading_accounts`; some requests lock them the other way and can deadlock.
  - Already on `e9cfe0d`: `/accounts/workspaces`, `/connectors/overview`. Added by #226: `/auth/me`, disconnect, the add-account form, "Remove account".
  - Reproduced on isolated PostgreSQL 17 with forced timing. PostgreSQL normally cancels the request (one 500; the page keeps the session and offers retry). If the migration is stalled for over about a second, it can be cancelled instead, which fails that startup.
  - The #226 cutover itself had only the exposure `e9cfe0d` already had (old-code requests tested against the new migration). The wider exposure starts with the next deploy or restart.
  - Suggested fix, separate PR: skip startup DDL that is already applied.
- **#199 at `f8c676b`.** Merges into `a7efb97` with no conflicts (tree `6971912`); its net change is preserved line for line. Shared files: `backend/app/main.py`, `frontend/public/app.html`, in different functions.
- **Combined-tree evidence (local, PostgreSQL).** Backend 746 passed, 5 skipped, including the 24 lifecycle tests; frontend 181/181; browser flows, QA server and extension tests passed. Hosted CI on the combined tree is still required.
- **Plan for #199.** After independent acceptance of #226 and branch-ownership confirmation: normal merge of main into the branch, confirm the tree is `6971912`, exact-head CI, independent review, then refreshed founder approval (the conditional approval named `f8c676b`).
- Public release and production Discipline remain NO-GO; #202 and #203 stay on HOLD.

### 2026-12-08, #226 final concurrency safeguards

Responds to the #226 review at `254efb6` (checkpoints 7527662343 and 7527668679). No merge, deployment, production access or flag change. #199 is unchanged at `f8c676b`; its conditional approval needs refreshing only if its own head changes.

- **Startup selection race (fixed).** The `NOT EXISTS` selection ran outside the per-user lock, and the upsert that followed was unconditional.
  - Each candidate is now re-checked under the lifecycle lock (its legacy row must still be active) and created by an atomic `INSERT … ON CONFLICT (account_key) DO NOTHING`.
  - A row created by another process after the selection is never overwritten, and a legacy-only account removed meanwhile is skipped.
  - Sign-in hydration uses the same insert-only path, so a collision no longer returns 403.
- **Removal lock order (fixed).**
  - "Remove account" takes the same lifecycle lock and the same order as linking: lock, then `trading_accounts`, then `prop_accounts`.
  - Removing a legacy-only account leaves an inactive canonical row with the removal marker, so the extension's automatic link cannot restore it; only the add-account form can.
- **Evidence.**
  - 24/24 PostgreSQL tests, including 7 deterministic or randomized interleavings.
  - On `254efb6`, 5 of those 7 fail on behaviour: a stale overwrite, a removed account coming back active, a PostgreSQL `deadlock detected`, a randomized-mix failure and a sign-in 403. The other 2 need hooks that don't exist there.
  - Hosted CI: 6/6 green at `330faab` (pytest-postgres 721 passed, 2 skipped).
- **Deployment safety** (documented in the #226 evidence README).
  - Additive nullable columns: a brief catalog-only `ACCESS EXCLUSIVE` lock per table.
  - Idempotent marker carry-over, run under the startup schema lock.
  - Transaction-scoped advisory locks per (user, connector), compatible with PgBouncer transaction mode.
  - During any old/new overlap, old instances behave like production today. Disconnects or removals made on an old instance are recorded at the next start.
  - Rollback is a revert, with no migration rollback.
  - Backup: the owner confirms a restorable backup before deployment, as a separate prerequisite. Not touched here.
- **Acceptance limits.** Sign-in still legitimately migrates unmigrated legacy accounts, so authenticated identities are not all side-effect-free. The founder's conditional scope for #199 acceptance stands: either a synthetic identity, or explicit acceptance of the sign-in migration writes.
- **Order.**
  1. Founder approval of #226, including the deploy-time schema and marker writes.
  2. Confirm the backup.
  3. Deploy.
  4. Read-only verification.
  5. #199 integration and authenticated acceptance within scope.

### 2026-12-08, #226 supplement: restarts and deployments

Responds to the #199 acceptance preflight HOLD (checkpoints 7526147908 and 7526157284). No merge, deployment, production read or write, extension publication or flag change. #199 is unchanged at `f8c676b`; its engineering PASS stands and its integration is on HOLD.

- **Finding (P1, pre-existing on `e9cfe0d` and in #199).** `_run_schema_steps` runs the legacy backfill on every deployment and restart. It upserted every active `prop_accounts` row, which:
  - restored disconnected legacy accounts, for any user and without sign-in;
  - overwrote verified canonical label, size and phase with stale legacy values;
  - set the connector back to connected.

  Found while extending the fix:
  - a legacy id owned by another user aborted startup (`AccountOwnershipError`, so the process exits on every deployment);
  - a failure between the account write and the connector-state write left a half-migrated account;
  - a refused sync run retried as transient.
- **Correction (#226 `254efb6`, on top of `9e6a482`).**
  - The backfill creates missing rows only, one transaction per account. It skips disconnected, removed and other-owner accounts and logs counts only. Any other error still fails startup, as before.
  - `upsert_trading_account` writes the row and its connector state atomically.
  - A refused sync run fails as non-transient.
  - No auth or connector architecture refactor: the two shared writers stay the single choke point.
- **Evidence.** 17/17 PostgreSQL tests with synthetic identities. The startup tests use the real schema steps, schema lock and startup-step wrapper.
  - New tests cover:
    - repeated startups after disconnect and removal, with a whole-database fingerprint unchanged over 3 more restarts;
    - stale legacy metadata;
    - an ownership collision;
    - partial-failure rollback and retry;
    - background sync after disconnect.
  - Against older code:
    - **`e9cfe0d`: 15 fail.** The restart restores `FP-RS-B` and overwrites the label with `Old label`, the collision aborts startup, and heartbeats are accepted after a disconnect. Three tests are not comparable there.
    - **`9e6a482`: 3 fail** (the three supplement gaps).
  - Two tests only confirm behaviour main already had.
  - Suites: backend 711 passed, 5 skipped; frontend 167/167 and flows 118 + 98 + 106. The #225 companion tests are unchanged.
  - Hosted CI: 6/6 green at `254efb6` (pytest-postgres 714 passed, 2 skipped).
- **Remaining limitations.**
  - Disconnects already undone by the defect stay connected.
  - Old tabs cannot re-add a previously removed account until reloaded.
  - An extension running after a disconnect gets 409s.
  - The first start adds two nullable columns and marker backfills, which are production writes under deployment authorization.
- **Integration dependency.** Proposed order:
  1. founder authorization;
  2. merge and deploy #226;
  3. verify read-only (deployed SHA, public readiness);
  4. only then integrate #199 and resume authenticated acceptance within its authorized scope.

  After #226 is deployed, deployments no longer reconnect accounts, so authenticated acceptance can proceed under its existing conditions.
- **Rollback.** Revert the #226 merge commit; the columns are nullable and need no migration rollback. The defect, including the startup path, returns, so #199 integration and authenticated QA would pause again.

### 2026-12-08, FundingPips account lifecycle integrity (#226)

Responds to the independent review that confirmed the reconnection finding. No merge, deployment, production write, extension publication or flag change. #199 stays at `f8c676b` (mergeable, unchanged), awaiting its own decision.

- **Finding (P1).** These paths undid the trader's explicit FundingPips disconnect, or "Remove account":
  - `GET /auth/me`, through the legacy hydration and the legacy fallback listing;
  - Telegram legacy and OIDC sign-in;
  - the startup backfill;
  - extension heartbeats, trades and link calls;
  - the sign-in relink.

  All of them ended in the shared account upsert. The disconnect ran in two unlocked transactions.
- **Correction, draft #226 at `9e6a482`.**
  - Markers: `connector_lifecycle.user_disconnected_at` and `trading_accounts.user_removed_at`, carried over for disconnects and removals still in effect at upgrade.
  - The shared writers refuse to reactivate (409, rolled back) or reconnect.
  - Only `explicit_reconnect` clears the markers. It is set by `link-account?reconnect=true` (add-account form only), `/connectors/{type}/connect` and the provider connect routes, for the signed-in user and that connector.
  - The disconnect is one transaction under a per-(user, connector) advisory lock shared with account writes and hydration.
  - `GET /auth/me` is read only, and legacy-only accounts are still listed. Hydration (sign-in) and the startup backfill only create missing rows.
- **Verification.**
  - `test_fundingpips_lifecycle_integrity_db.py` passes 12/12 on PostgreSQL, synthetic identities. On `e9cfe0d` 11 fail, including heartbeats reactivating disconnected and removed accounts, and lost races.
  - It covers:
    - legacy-only, existing canonical and disconnected accounts;
    - repeated `/auth/me`;
    - sign-in after disconnect;
    - authorized reconnection;
    - "Remove account";
    - cross-user isolation;
    - concurrent hydration, heartbeats and disconnect or removal;
    - the upgrade;
    - all-table fingerprints around ordinary reads.
  - Backend 706 passed, 5 skipped; frontend 167/167 plus flows. The #225 mixed-version check passes 14/14.
  - On the loopback stack, the original reproduction now holds, and dashboard reads write nothing for 4 identities.
  - Hosted CI: 6/6 green at `9e6a482` (pytest-postgres 709 passed, 2 skipped).
- **Compatibility.**
  - An extension still running after a disconnect gets 409s, and nothing is stored; queued trades sync after reconnect.
  - A tab running the previous page cannot re-add a previously removed account until it is reloaded.
  - Disconnects already undone by the defect stay connected.
  - Deploy-time writes: two nullable columns plus the marker carry-over.
- **Rollback.** Revert the merge commit. The columns are nullable and need no migration rollback; the defect returns.
- **Authenticated acceptance impact.** Until #226 is deployed, authenticated QA must not use disconnect or "Remove account", and must count `GET /auth/me` as a possible write for identities with legacy FundingPips rows.

### 2026-12-08, #225 deployed; #199 synchronized; dashboard read-path review

Responds to checkpoint 7524546950. No merge, deployment, production write or flag change; #202 and #203 stay restricted; public release and production Discipline stay NO-GO.

- **#225 milestone.** Merged and deployed at main `e9cfe0d`: 4/4 main workflows, Vercel and Railway at the merge SHA, public readiness 9/9, no 5xx in the bounded sample. Infrastructure and public acceptance PASS. Authenticated functional acceptance is still pending.
- **#199 synchronized, head `f8c676b`** (normal merge of `e9cfe0d` into `2614f1b`).
  - One conflict, in the `frontend/package.json` test list. Resolved as main's 27 entries plus `guardianDataIntegrity.test.js` and `analyticsIntegrity.test.js`: 29, no duplicates, nothing missing, every file present. The rest of the file is identical to main.
  - The #225 files are byte-identical to main.
  - Tests: backend 722 passed, 5 skipped (loopback PostgreSQL); frontend `npm test` 180/180, of which `challengesReadOnly` 8/8 and Guardian/analytics 12/12; `test:flow`, preview, QA-page and extension suites green.
  - #225 at runtime on this head: `companion_mixed_version_check.py` 14/14; `companion_readonly_check.mjs` 5/5.
  - Hosted CI: 6/6 green at `f8c676b` (node-test, pytest, pytest-postgres, 2× gitleaks, Vercel preview); GitHub reports mergeable.
- **Dashboard read-path review** (static review plus loopback measurement; fingerprints of all 37 tables before and after).
  - Synthetic identities owner, ordinary, new and returning ran three rounds of every GET the dashboard issues: auth, accounts, workspaces, connectors, extension status/journal/payout/news, leaderboard, companion, account setup and MatchTrader cards. The ten per-connection MatchTrader reads ran against a synthetic connection. No table changed.
  - A real browser dashboard session (boot, polling, opening Challenges) also changed no table.
  - Market reads only select stored rows; the background worker writes them.
- **Writes that remain, which authenticated QA must account for:**
  - **Sign-in** (`POST /auth/telegram`, `/auth/telegram/oidc`): updates the `users` row (`last_seen_at`, profile) and the login rate-limit bucket.
    - In Chrome with the TaliTrade extension installed, sign-in also mints an extension token (`integration_tokens` insert, prior tokens revoked).
    - It also re-links FundingPips accounts stored in that browser (`/auth/link-account`).
  - **GET `/auth/me`** (page boot, and every 10 s while no account is linked) runs the legacy FundingPips hydration. For an identity with active `prop_accounts` but no active canonical row, it inserts or reactivates `trading_accounts` and sets the connector to `connected`.
    - Measured: after `POST /connectors/fundingpips_extension/disconnect`, one `GET /auth/me` restored the account and the connector. That route deactivates canonical rows but not `prop_accounts`.
    - The shipped dashboard does not call that route, and the behaviour predates #199 (also on main).
    - Recorded as a finding, not fixed here.
  - **Explicit actions:** Sync, connect, backfill, firm-day reference, account setup, "View risk limits" (records one review a day) and Challenges answers.
  - **Operational only:** request logs go to stdout (Railway), not the database. Rate-limit buckets cover only login, link, extension-token and connect POSTs. `integration_tokens.last_used_at` is touched only by extension tokens (at most every refresh interval).
- **Remaining authenticated acceptance requirements.**
  - Founder authorization naming the identity and the scope.
  - The identity is a designated test or owner identity: no real customer data, and no legacy FundingPips rows without canonical rows (or the hydration write accepted in advance).
  - Use a browser profile without the extension, or extension acceptance falls under F3.
  - Accept or avoid the sign-in write.
  - Observe without explicit actions.
  - Compare the identity's revision and account state before and after.
  - Stop on any unexpected write.

### 2026-12-08, final integration safeguards

Responds to the Dec 8 independent review, which confirmed 24/24 hosted workflows passing and accepted #199 `2614f1b` (PASS unchanged), the #173 fee-precision fix at `49470f0`, and the #202 gates in principle. No merge, deployment, production write, extension publication or flag change.

- **#203, `b11fc5f` (HOLD): partial position snapshots.**
  - Reproduced on main's backend: a nonempty, incomplete list with `hasPositions: true` closes every unlisted stored position.
  - The extension now sends `hasPositions: null` whenever the parsed rows don't match the page's count. Main answers 422 and changes nothing; #202 reconciles nothing.
  - `extension_backend_compat_check.py` covers unknown, partial, complete and confirmed-zero cases, one synthetic account each: 20/20 on main and 20/20 on #203. Pre-guard partial on main: GBPUSD closed (INFO).
  - Extension tests 20/20 (the new test fails on `ac1e464`); runtime check 7/7.
  - Remaining limit, documented on #202 `1a3c39e`: a page whose count and rows are both out of date is treated as complete. A position closed that way is set active again by the next heartbeat that lists it.
- **#225, `632a31e` (draft, owner review): deployment and session safety.**
  - A `risk` post without `value: "reviewed"` is answered as a read. This is the shape tabs still running main's script send automatically; it now records no review, no milestone and no time zone.
  - The review intent is bound to the session and expires after 2 minutes.
  - A successful action invalidates any read that started while it was in flight.
  - **Mixed-version matrix (loopback):**
    - new page + new backend: no request while monitoring, nothing stored.
    - old page + new backend: one preflight attempted while monitoring, nothing stored; the automatic risk post is answered as a read.
    - new page + old backend: no request while monitoring, but opening Challenges stores (revision 0→1).
    - So the backend half is what makes monitoring safe.
  - Backend 694 passed, 5 skipped. Frontend 166/166, of which 8/8 in `challengesReadOnly.test.js`. `companion_mixed_version_check.py`: 14/14 new, 8/8 + INFO old.
  - Two racing explicit reviews record once. A second review the same day creates no new revision. No XP is attached and no reward amounts changed.
  - Safe production acceptance procedure documented on #225.
- Hosted CI green on #202 `1a3c39e`, #203 `b11fc5f` and #225 `632a31e` (6/6 each).
- **Remaining blockers.**
  - Founder authorizations: #199 merge; #202 G1 user notice, then merge; #225 review and merge; extension acceptance ingestion scope (F3 HOLD; BLOCKED).
  - Production observation stays paused unless request-stage blocking is applied, until the #225 backend is live.
  - Unchanged: Discipline off, #186 restricted, Rankings (#216) and public release NO-GO, Neon F1 INCONCLUSIVE, PA-001 INCONCLUSIVE.

### 2026-12-07, Guardian closeout and production acceptance preparation

Responds to the #173 review (7506849095), the #202 rollout comment (7506656693) and the PA-014 finding. Nothing was merged, deployed, written to production, published or switched on. Every run used local loopback PostgreSQL and synthetic identities only.

- **#173, `49470f0` (HOLD, ready for re-review).**
  - **Storage:** fees are kept to sub-cent precision (NUMERIC columns, read as Decimal).
  - **Change:** fee rows count as already inside trade results only when the debits, the credits **and the separately rounded nets** all match at the cent.
  - **Regression:** rows net `-1.00`, trades net `-0.98`. The difference is `-0.02` (`-0.016` unrounded), so the day start stays unconfirmed. This case fails on `af95521`.
  - Backend 738 passed, 5 skipped. Hosted CI green. Kept separate from #199.
- **#202, `eb68e78` (HOLD).**
  - The plan now states that a merge to main deploys.
  - Step 0 gates, all required before the #202 merge can be authorized:
    - G1: the user notice has been sent and its lead time (proposed ≥48h) has passed;
    - G2: deployment controls are verified read-only, with Railway deployment `c75f3033…` at `a193f9e` recorded;
    - G3: rollback has been rehearsed on paper;
    - G4: the guarded #203 head exists.
  - Rollback is a redeploy of the recorded deployment. Unpacked extensions are not assumed to be remotely revertible, and only guarded builds may ever be distributed.
- **#203, `ac1e464` (HOLD).** Merges #202 and adds the compatibility guard: an unknown position count is sent as an explicit `null`.
  - On main the heartbeat is rejected with a 422 and positions stay active.
  - If the fields were left out instead, main's defaults would close every active position.
  - `scripts/qa/extension_backend_compat_check.py` passes 4/4 against both backends.
  - Extension unit tests 19/19; runtime 7/7 against both backends.
  - This **supersedes** the earlier finding that #203 needs #202 first: an old backend under the #203 extension is now safe, showing the older figures.
- **PA-014, draft #225 `c77e308` (new; for owner review).**
  - **Causes found:**
    - GET `/challenges/companion` inserted and updated rows (the initial profile, milestone XP, the time zone, the revision);
    - a `storage` event loaded companion state while another page was active;
    - an IntersectionObserver automatically POSTed the risk action.
  - **Fix:**
    - GET opens a read-only connection and works out its answer in memory;
    - the time zone is stored only through an explicit action;
    - the risk action fires only after a click on "Review risk";
    - a session change outside Challenges clears state without loading.
  - **Evidence:**
    - backend 694 passed, 5 skipped (the read-only regression fails on main);
    - `frontend/src/challengesReadOnly.test.js` 4/4 (all fail on main);
    - CDP request-stage check `scripts/qa/companion_readonly_check.mjs` 5/5 (main 4/5). With every companion method blocked it saw zero attempts across reload, focus, visibility, a storage event and scrolling to the meters. With GET allowed it saw no POST and revision 0.
  - Hosted CI green on all four heads (#173, #202, #203, #225). Discipline unchanged and no flag touched.
- **Supplemental findings (documentation only; no code, no invented definitions).**
  - **Day boundaries differ by surface:**
    - the API Daily P&L tile is a calendar day in the dashboard's time zone, and its subtitle already names the date and zone;
    - the legacy dashboard's "Closed trades today" is the browser's local calendar day;
    - the extension's daily-loss opening balance resets at the **UTC** date;
    - the firm's trading day (reset time and zone) is used only for the daily-loss row, which asks for it when it is missing.
    - Labels that just say "Today" and the extension's UTC reset should name their boundary; to be fixed in a separate scoped change.
  - **Opening credit and fees:** stay in the #173 reconciliation workstream; estimated and unconfirmed statuses are kept.
  - **Qualifying trading days:**
    - the API progress path computes none;
    - the legacy count (`COUNT(DISTINCT closed_at::date)`) uses closed trades and the database's date, against hardcoded phase tables.
    - An accurate API calculation needs firm rules verified in writing (what counts as a trading day, and which day boundary). **Not computable until then; no definition invented.**
  - **API limit-alert disclosures:** present on main, #199 and #203 ("Limit alerts: not available for this account").
  - **PA-001:** P1, INCONCLUSIVE; waits for Grokbot's authorized reproduction, with no speculation before then.
- Unchanged: production Discipline stays off; #186 stays restricted; Rankings (#216) and public release are NO-GO; Neon F1 is INCONCLUSIVE; F3 is HOLD; extension acceptance is BLOCKED.

### 2026-12-07, Guardian final acceptance corrections

Responds to the reviews of #199 (7499825067), #202 (7499839586), #203 (7499858219) and #173 (7499862401). Hosted CI green on all four heads. No merge, deployment, production write or extension publication. Supersedes the same-day preparation entry: #199 was then claimed PASS at `531750c` with one header assertion failing.

- **#199, `2614f1b` (PASS):**
  - **Cause of the failure.** The header fell back to the stored linked size. That value has no provenance (both link paths write what they are given, including v1.2's 10,000 default), so it was shown as confirmed. Fixed in #199: the header uses the update's own reported size, the same rule as the payout card.
  - **Same synthetic case:** main 9/14 (header `$10K`), candidate 14/14. The reported-size control ($25K) passes on both.
  - **Without #202-only fields,** the unknown-positions check reports N/A on a 422; it is not dropped.
  - Frontend 172/172, flows pass. Hosted CI green.
- **#202, `06d3d46` (HOLD):**
  - #199 merged in; matrix 15/15 with the positions check active.
  - New upgrade and rollback plan in `docs/rollout/extension-provenance-upgrade-plan.md`. It covers:
    - v1.2 installations, which are loaded unpacked and never update themselves;
    - the temporary loss of confirmed balances, risk readings and Telegram limit alerts;
    - a user notice to send before the deploy;
    - read-only deploy checks D1–D6 and founder-account acceptance A1–A5;
    - a separate distribution authorization (bump the version, replace the files and Reload so the stored sign-in is kept);
    - paired rollback.
  - **Finding:** a backend without #202 under the #203 extension marks stored open positions closed. Hence backend first to upgrade, extension first to roll back.
- **#203, `2daae97` (HOLD):**
  - Synchronized by merge; only `extension/` differs from #202.
  - Updated extension runtime 7/7 at this head.
  - Waits for #202 to be deployed and verified, then A and P.
- **#173, `af95521` (HOLD for independent review):**
  - **Rule.** A daily-loss start of day rebuilt from today's trade results is confirmed only when the fee rows booked since the reset equal the fees inside the trades closed since it, in whole cents per sign.
  - **When they differ:**
    - a start-of-day balance base is unavailable;
    - a fixed limit is shown but Unconfirmed;
    - a higher-of reference rebuilt from history is an estimate, with no breach or alert;
    - a stored non-firm reference can't lift such a day above an estimate.
  - **Kept:** the firm's own opening balance or equity stays verified, and accounts with no fee rows or with matching fees are unchanged.
  - **Evidence:** 14 PostgreSQL regressions, 11 of which fail without the change; backend 736 passed, 5 skipped.
- Unchanged: production Discipline stays off, #186 restricted, Rankings (#216), Intelligence and public release restricted, and Neon F1 INCONCLUSIVE.

### 2026-12-07, targeted closeout: evidence qualifications and provider observations

- **Hosted CI:** 52 workflows across 13 candidates passed (#173, #199, #202, #203, #145, #217–#224), all open and unmerged. No merge, deployment, production write or configuration change.
- **#217:** the harness follow-up `6d7e755` records 55/55 browser checks (earlier reports said 54/54).
- **#220:** the connector lifecycle finding from the independent review is fixed at the source in `5d98bdb`. A connect answer is bound to the sheet opening and session that sent it. A late success no longer closes a newer sheet or switches the dashboard. A late refusal stays on its own opening. A session change or sign-out drops the answer. Evidence: 210 unit tests; Chromium 42/42 with no skips, including a real account switch. The original connector fails exactly the five new browser checks. Awaiting exact-head re-review.
- **#221:** dynamic preference handling improved in source; full independent acceptance pending.
- **#222:** origin `no-store` is defense-in-depth. It does not prove that Cloudflare bypasses the API cache; that needs separate verification.
- **#215 leaderboard:** anonymous production containment observed (read-only). Authenticated production acceptance is **pending**.
- **Backup and restore rehearsal (local, synthetic):** passed three times on a disposable PostgreSQL 17.6. Content hashes and object counts were identical after restore, the app started on the restored copy, and both negative controls behaved as expected. This is isolated recovery acceptance, not production disaster recovery. Scripts, logs and the reproducible procedure are on branch `docs/backup-restore-rehearsal` (`012d1de`, `docs/qa-evidence/backup-restore-rehearsal/`).
- **Provider observations, read-only, as recorded on #205 with their limits:**
  - **Neon:** one accessible organization, with zero active projects and zero recoverable deleted projects. The historical project and account association and the revocation date are not verified, so the historical-credential gate stays **INCONCLUSIVE**.
  - **Railway:**
    - the production-named environment has deployment `c75f3033` SUCCESS and a `/health/ready` timeout of 300 s;
    - `TALITRADE_DISCIPLINE` is absent from the service variable names;
    - the PostgreSQL volume (us-west2, 500 MB) lists zero backups and zero schedules, and the development database likewise;
    - the backend custom domain is listed as `api-test.talitrade.com`: confirm the API routing and database association before any backup change.
  - **Production recovery: HOLD.** The owner-run drill restores into a new database, never over production.
- Still open: Guardian, historical Neon revocation, live FundingPips, legal, and the production gates. Production Discipline stays off and #186 restricted. No authorization for any merge or deployment.

### 2026-12-07, Motion & Craft founder approval and implementation handoff (Claude Code)

- Founder approved the four motion directions recorded in Milestone B.1. Implemented as draft PRs #218 (account sheet), #219 (notifications), #220 (onboarding rail) on #217, and #221 (landing) on main. No merge, deployment or production change. Guardian stabilization remains the primary release objective; production Discipline stays disabled; #186 stays restricted; Pace stays documentation-only; no Discipline Phase 2, Intelligence, trading execution, production writes or paid dependencies. The January 1, 2027 target does not override any gate.
- Evidence highlights: account sheet 19/19 Chromium checks, switch click median 9.3 ms vs 11.1 ms without motion; notifications 21/21, risk alerts never animated or delayed; onboarding rail 29/29, rail layout shift 0; landing 22/22, Earth renders 0 frames off screen, in a hidden tab and under reduced motion (main renders continuously), load-time and post-load CLS 0. Full unit suites and the three browser flows pass on each branch.

### 2026-12-06, independent production operations review

- **Production baseline:** GitHub main, active Railway API deployment `196f62a5-c478-4152-a3a3-e7c225c869dd`, and Vercel production alias deployment `dpl_F68LixMwrmDRLzdWD9iMd8c1k9WW` align at `eb770fb930ef4e067e83e76a198772993c9d5bd9`. Main workflows passed. Railway retains the `/health/ready` path and 300-second timeout. Its last cutover log contains a successful readiness check. Live ready reported startup and database OK, and the news and app routes returned 200. The available Railway sample contained 101 runtime entries with no ERROR/CRITICAL/traceback match, 44 HTTP 200 and 12 HTTP 404, and no 5xx. Production Discipline remains unset and its navigation was absent in the signed-in demo.
- **Guardian independent review:** all four hosted workflows and Vercel passed on each exact head. #196 `cbc713e35b1472490a7594255163134839ce794b` addresses freshness expiry, obsolete response guards, and switcher keyboard/rendering behavior. It is eligible for a separately authorized scoped integration with candidate browser acceptance. #199 `759f1c19a91b8a4e78cf797cf68196347634f7f4` is held. An isolated execution of the exact candidate evaluator reproduced a confirmed overall breach with balance missing. The route reports `inputs_available=false`, and both frontend guards suppress the confirmed breach before rendering. Keep breach truth visible while payout figures remain unavailable, and add backend and UI coverage for both loss directions. #202 `1b3bb679aa4d2b6bf471d27320a1424fe634246e` follows #199 and preserves telemetry provenance and explicit empty-position handling. Before approval, exercise a delayed older empty snapshot after a newer open-position snapshot. The inspected live path timestamps receipt and retires positions without an observed-time ordering check. Reuse the prior 14/14 isolated Chromium evidence as baseline only.
- **Authenticated production:** Telegram web sign-in restored. The 1363 × 936 browser showed one linked FundingPips API demo account and no legacy account. The API limit-alert disclosure was visibly present. Mobile/native Telegram Mini App, real bot command responses, legacy switching, induced Match-Trader recovery, and authenticated extension checks remain open. Use a designated demo with both account types, a mobile viewport or device, and a tab-scoped outage. Run S1–S5 in the release verification guide and record redacted results. The existing cloud paths share an edge identity. Obtain the second check on genuine cellular or other independent egress and record only source and shared-bucket status plus whether the network identity differs.
- **Launch surfaces:** the public privacy page returned 200 and provides account disconnection, removal requests and a support mailbox. The landing page advertises open beta, links Privacy and support, and describes read-only Match-Trader access. The tested `/terms` route returned 404 and no terms link appeared in the landing footer. Founder should resolve the open-beta wording against the current release hold, publish/link approved terms, confirm privacy scope and retention against actual handling, make alert coverage clear at onboarding, and designate and test a support owner. No legal conclusion was made.
- **Monitoring and rollback:** use readiness and app/news smoke at deployment, monitor sustained availability or unexpected 5xx, connector freshness and Telegram delivery failures, and assign a primary and backup incident owner before release. On a confirmed material regression, pause rollout, record affected time, commit, deployment IDs and scope, and use the approved last-known-good Railway/Vercel pair. The current known-good pair is listed above. Retain the readiness gate, avoid destructive database rollback, verify Discipline off, and repeat the public smoke and authorized sync checks. Provision monitoring or change production only with the appropriate authorization.
- **Founder dependencies:** the Nov 29 Railway invoice evidence remains the last verified billing state. Recheck Billing after the founder confirms resolution. For Neon, use the original project/branch/role identifiers privately and ask support for the dated password-reset or role/project-deletion event, whether it covered every relevant branch and both historical values, and what audit period is retained. No support message sent or credentials tested. Neon stays INCONCLUSIVE. Production Discipline and public release remain NO-GO. Project Calm remains deferred. No application branch or production configuration changed.



Newest first. Detailed evidence lives in the linked PRs and `docs/qa-evidence/`.

### 2026-12-05, deployment reliability and controlled integration

- **Railway configuration:** production API only, `healthcheckPath=/health/ready` and `healthcheckTimeout=300` seconds. Previously both fields were unset. No selected config-as-code file or default Railway config file was found at the repository or service root. The new deployment record confirmed the path. Source review verified 503 before successful schema startup or PostgreSQL failure, and 200 only after a bounded successful database probe. Startup DDL uses a PostgreSQL advisory transaction lock. Notification paths use database-backed delivery claims, while schedules and webhook registration can still run briefly in both processes. Overlap, drain, PostgreSQL settings, and variables were left untouched.
- **Controlled same-commit redeploy:** `89091654-bc44-48cb-aa76-6683c8bbf6a7` at `a8659ac26b011af5f3e52647d5b00c5d05419aaa`. Railway logged a successful readiness check before the deployment reached SUCCESS. 124 public readiness/news probes around the rollout returned HTTP 200, and the sampled deployment HTTP log showed no 5xx. This is a bounded observation. Prior deployment and original configuration rollback reference: `c14e5614-7455-4555-a421-0a6afd67d3e5`. Prefer the verified same-commit gated deployment for code rollback if available. Clear the path and timeout only to revert the service configuration itself, then verify readiness and public routes.
- **Cloudflare:** changed the Free zone minimum from TLS 1.0 to TLS 1.2, retaining TLS 1.3. DNS inventory showed the API Worker hostname as the sole proxied record. The apex and www are DNS-only. A fresh post-change SSL Labs scan that started at 18:51:29 UTC found TLS 1.2/1.3 only on all four edge addresses. The certificate covers `api.talitrade.com` and expires February 12, 2027. No subscription added. The website and app returned 200, API startup and database readiness returned 200, Telegram auth config returned 200, Railway logged successful Telegram webhook registration after the change, and the unauthenticated extension status request returned the expected 401. Authenticated extension and Telegram/Mini App behavior remain separate checks. If a supported client materially regresses, restore the Cloudflare minimum to TLS 1.0 while keeping TLS 1.3 enabled, then repeat the endpoint checks.
- **Independent network identity:** both available cloud paths received the same non-shared resolved client identity, so they count as one network. A second authorized, independent egress is required.

| PR | Main merge commit | Railway deployment | Vercel production deployment |
| --- | --- | --- | --- |
| #197 | `52bfc5bf96d2c72ae88fb6b62696b8e431c78124` | `d34b9cca-bfb7-4dc8-8c07-376081cbcfba` | `dpl_59mh7sH9yhXv8tP1kxdkqBWy2qEq` |
| #198 | `eb9a7d9a8042040bb53433c485575f8f899fd55c` | `af99176a-dbe1-4f22-bc8c-c7fe372c411e` | `dpl_6cQN8uR47WWouGqZeV23FzhWmB6M` |
| #192 | `ecb58ab9718adc72573b4b447e2b4ef0ccc0c950` | `5d27e0f6-133e-4289-a3b8-77114c481c6b` | `dpl_eFZuLwTe61Kmq3ZSmX71GbGGAZr4` |
| #204 | `eb770fb930ef4e067e83e76a198772993c9d5bd9` | `196f62a5-c478-4152-a3a3-e7c225c869dd` | `dpl_F68LixMwrmDRLzdWD9iMd8c1k9WW` |

- Each merge passed the four main workflows, Railway health check, Vercel production alias and commit identity, public startup/database readiness, news and app smoke, and bounded runtime/HTTP log review with no errors or 5xx. Production Discipline and the QA override remained unset. The dependent documentation PRs were retargeted before proceeding, with effective diffs unchanged and source branches retained.
- **Guardian approval queue:** #196 `cbc713e35b1472490a7594255163134839ce794b` first for stale payout and account switching. #199 `759f1c19a91b8a4e78cf797cf68196347634f7f4` next for financial integrity, stacked on #196 with both suites retained. #202 `1b3bb679aa4d2b6bf471d27320a1424fe634246e` last for telemetry provenance, stacked on #199 with both imports, both E2E cases, and explicit position availability preserved. All current heads passed four hosted workflows and Vercel. The prior 14/14 isolated browser result predates the conflict-resolution heads. Use final merge-candidate checks and targeted browser acceptance for changed paths. #200 is a separate presentation-only review. Its effective diff touches the quiz view and test, applies cleanly to current main in a dry run, and changes no XP scoring. No application merge or extension publication occurred.
- **Open operations:** Railway Billing showed a past-due November 29 invoice for $5.49 after a declined card. No payment or billing changes. The owner handles the invoice. A signed-in Neon review found zero projects in the single visible Free organization. No dated reset, role deletion, or project deletion record tying both historical values to revocation was available. The empty inventory does not establish revocation. Keep the gate INCONCLUSIVE pending provider evidence for the original project, branches and roles. Guardian mobile, legacy switching, live polling recovery, native Telegram/Mini App parity, authenticated extension and second-network checks remain open. Production Discipline and public release remain NO-GO. Keep #186 unmerged and #203 unpublished. Keep the current UI/UX and defer Project Calm and both experimental designs.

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

## Controlled rollout decision record — #202 and #203

**Founder decision.** Engineering accepted. Freeze #202 at `30c44081439e95f5bb9fae78f5b9306464dfdc2f` and stacked #203 at `f806967cb2848676c6639aa7eff4f135e2b1ddab`. Accepted #199 main is `a847ae0b226436411f6335d06b6c61471111de23`. Claude reported 47/47 isolated runtime checks and 194/194 frontend tests. Four workflows and Vercel passed on each head. Final F3 withholds unsupported counts. Earlier references to page-reported counts and draft b11fc5f are historical. [Engineering acceptance](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7601086678) · [Founder decision and preliminary controls](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7601325573)

| Gate | Prepared | Still required |
|---|---|---|
| G1 | Direct notice below, private coverage and receipt procedure | Separate recipient-access and sending approvals, delivery to every affected user, reconciliation and minimum lead time |
| G2 | Recorded #199 pair and preliminary Railway/Vercel identities | Named on-duty operators, quiet window, current branch controls, proof of both rollback paths, bounded baseline and separate cutover approval |
| G3 | Recovery decision procedure for zero, some or unknown installations | Operator walk-through, independent review of both scenarios, founder risk disposition and separate authority to execute recovery |
| G4 | Guarded engineering source and four-pair rehearsal accepted in scope | Verified deployed backend, operational contingency, separately reviewed versioned artifact, founder-only acceptance and distribution approvals |

**HOLD.** No cutover time is booked. The minimum 48-hour period has not started. Production Discipline and public release remain NO-GO.

### G1 — direct-user notice, ready for approval and unsent

> We’re preparing a change to how Guardian confirms readings from your FundingPips account. After the change, while you use TaliTrade Monitor v1.2, confirmed balance, equity, open P&L, risk readings and open-position counts will be temporarily unavailable. Extension-generated Telegram alerts for daily loss, overall loss and per-trade risk limits will be suspended. Closed-trade notifications can still arrive with reduced detail.
>
> Guardian keeps uncertain positions on record. A position you closed may still appear active or reflect an older observation. Please check open positions and risk limits directly in FundingPips. Refreshing the FundingPips tab alone cannot restore confirmed readings for v1.2. We’ll send separate instructions for the manual extension upgrade when it’s ready.
>
> Please reply to acknowledge receipt. We will allow at least 48 hours after the last affected user confirms receipt before making the change.

**Reported public announcement.** The founder reports Grokbot posted on X. Permalink, verbatim copy and publication time in UTC are pending. Grokbot has been asked for all three, plus any edit or thread context. On receipt, verify the post against the report, retain the original wording alongside any discrepancies, and add the public evidence here. Escalate material discrepancies before direct delivery. Impressions, likes and follower counts do not identify confirmed affected-user recipients. [Founder report](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7601749221) · [Evidence request](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7601829102)

**Private coverage and evidence procedure**

1. Obtain founder approval for a named operator, named read-only account-link/contact source or minimized export, restricted ledger location/access and retention period. Proposed fields are stable internal user key, affected extension-link indicator, and verified consented private contact route. Include canonical and legacy-only FundingPips extension links, offline/inactive clients with an existing link and unknown versions. Exclude financial data, trade history, tokens, and message histories. Resolve ambiguous linkage with the authorized source owner. No audience has been enumerated.
2. In private, reconcile source totals, deduplicate multiple accounts by stable user identity, and retain each user's coverage outcome. Do not merge different users solely because they share a contact address. Choose one verified private route per person. Keep identifiers and addresses out of GitHub; publish aggregates only.
3. Obtain separate founder approval for this exact copy, named sender, channels, audience, delivery window, fallback/retry scope and any cost. Use an established consented private channel with a reply or authenticated acknowledgement mechanism. Record send UTC, template revision, private message ID, attempts and delivery state. Require an attributable reply or authenticated acknowledgement for this notice. A queued, provider-accepted, opened or bounced message stays unconfirmed without that evidence.
4. Retry failures only within the approved scope. Resolve unavailable channels or missing acknowledgements through an approved private fallback. Hold cutover while any affected user lacks evidence. Record confirmation UTC, evidence reference and operator privately. Reconcile late/new links before scheduling and again immediately before cutover. A newly affected recipient needs notice and acknowledgement too.
5. Record eligible users, unique recipients, confirmed, unresolved, latest confirmed receipt UTC and earliest eligible UTC. The clock starts only with complete coverage; earliest eligible time equals the latest confirmed affected-user receipt plus 48 hours. Recalculate on later receipts. Any materially revised notice goes back for approval and acknowledgement. Codex records aggregate evidence and requests a separate deployment decision.

### G2 — window-specific cutover card

Recorded #199 backend is Railway `c7a33544-7670-49f4-9567-2d595484818f`. Frontend is Vercel `dpl_7DUS4dqZ77m75BcCpjbhcTCeRZzv`. Both were recorded on main `a847ae0b226436411f6335d06b6c61471111de23`. Preliminary evidence recorded one backend and one database instance online, Railway readiness at /health/ready, no named Discipline flag, no pending Railway change and Railway rollback/redeploy available. Railway checkSuites was false. The Vercel production branch policy and rollback eligibility were unverified. Treat these as point-in-time observations.

1. Codex owns the gate record. Name the Railway operator, Vercel operator, Git operator, independent verifier (ChatGPT Work), founder decision maker, and UTC window. One operator may cover multiple services if access and availability are verified. Record escalation contact and cutover/observation coverage privately.
2. Before requesting deployment authority, verify G1 timing, G3 disposition, G4 engineering guard, both frozen heads, current main and CI, main-only production triggers, actual alias/service identities, both known-good artifacts and operator rollback privileges. Confirm the Discipline flag remains unset, recovery-point retention, no unrelated pending work or active incident, and capture a bounded HTTP/latency/error/readiness baseline with UTC start/end. Record limits and agreed stop thresholds before starting. Drift or unavailable recovery stops the window.
3. Only on explicit founder approval for the exact #202 merge and its automatic deployments, advance #202 alone during the quiet window. Capture merge SHA, main CI (verify manually), both serving SHAs, Railway deployment ID and Vercel alias target. Leave #203 on HOLD.
4. D1–D6: verify identities; public health/readiness, startup, schema lock/backfill, deadlocks and errors; aggregate extension ingress 2xx/422/5xx against baseline; approved founder-account disclosure and absence of unexpected position closures; stable errors/latency through the agreed window (proposed 60 minutes). A 2xx alone does not establish accepted state. Use only separately authorized account viewing or ingestion. Record restricted checks as pending when authority is absent. Request independent infrastructure verification and separately authorized public-only acceptance. Stop on drift, failed startup/readiness, material Guardian misreporting or severe regression.

**Independent G2 update.** Vercel confirmed the recorded active main alias and a preview-only #203 build. Configured production branch, automatic promotion routes and pending changes are still inconclusive. The rollback-candidate read returned 403. On the recorded Hobby scope, confirm that the #199 target is the immediately previous eligible production deployment after cutover, and verify the designated operator can select it. If that path cannot be established, hold cutover. Capture a comparable 60-minute aggregate baseline. Once both providers serve the authorized SHA, exact main CI and readiness pass, record health, routing, intake, errors and latency at +0, +5, +15, +30, +45 and +60 minutes. Mark low-volume observations inconclusive. [Independent infrastructure assessment](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7601868324)

### G3 — recovery decision and operator actions

**Trigger and triage.** Stop progression and distribution. Record UTC, symptomatic checks, serving pair, main CI, error trend and whether any #203 copies may be installed. Use authorized operational metadata. Preserve existing database state. Prefer a reviewed, tested forward fix with fresh founder authority when service impact allows.

| Exposure at failure | Operator decision |
|---|---|
| Before any #203 installation | Keep v1.2 users on direct FundingPips monitoring. If a forward fix cannot recover within the approved window, present the exact #199 pair, expected data behavior and risks for founder rollback approval (R-B). |
| Some installations, founder acceptance copy installed, or coverage unknown | Freeze further distribution. Use approved release records to bound coverage. Unpacked copies cannot be remotely recalled. Prefer a forward fix. For unavoidable rollback, obtain R-B explicitly accepting mixed-version behavior and residual unknown installations. Separate R-E and communication approval cover any voluntary manual client rollback instructions. |

On #199, v1.2 default zero can falsely close stored positions. Guarded #203 unknown/partial payloads can receive 422; complete-looking duplicates can still falsely close unrelated positions. Delayed replay can reopen closed positions or overwrite newer readings. Rolling back application code cannot undo persisted changes or retract Telegram messages. [Four-pair rehearsal](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7594160631)

**If only one provider advances or fails:** record both active IDs/SHAs, aliases, traffic and health. Pause progression and keep the provider still serving baseline in place. Prefer an approved forward fix that converges the pair. If rollback is needed, identify the specific provider to restore under R-B, then verify both serving targets. After Vercel Instant Rollback, verify production routing and automatic domain assignment; any later promotion needs separate approval. Repeat the bounded observation window from convergence.

**After R-B only:** have the named operators reconfirm both IDs, prevent a competing queued deploy from superseding recovery, restore the recorded Railway artifact and Vercel production target as the approved matched pair, and record order, mixed-version interval, resulting active IDs and SHAs. Coordinate any required Git reconciliation with main auto-deploy under explicit authority. No database restore, data repair, schema or configuration change is part of this action. Verify both assets, readiness, startup and error trends against baseline; independently verify the served pair and observe for the agreed window. Stop on identity mismatch or persistent failure, escalate to the founder, and keep distribution held. Report remaining user/data exposure and separately authorize any remediation.

#### G3 founder decision card — HOLD

Claude's same-database rehearsal reproduced a v1.2 false close, an unrelated guarded-position closure, a replay-driven reopen and a repeated v1.2 alert. It used synthetic packets, one process and a Telegram recorder. ChatGPT Work independently identified the provider and measurement gaps. Successful HTTP responses established neither position integrity nor delivery. The primary report includes commands, four artifact digests and a forward-fix test procedure. [Claude primary review](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7602262658) · [Work reconciliation](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7602220998)

**Before opening the exclusive window**

1. **R1/R2/R8 — staffing and control.** Proposed assignments pending explicit acceptance and proof of scope: Codex operates Git and coordinates, the founder operates Railway and Vercel or names an available individual for each, ChatGPT Work verifies independently. Record operator identities, handoff contact, UTC start/end, signed stop thresholds and maximum forward-fix time. Claude estimates 30 minutes for frontend verification and 60 for backend verification, excluding build, review and deployment. Stop immediately for a wrong alias, unready backend, misleading financial state or unexpected position mutation. Compare absolute errors and sample sizes with the bounded baseline. Insufficient traffic leaves behavioral acceptance open.
2. Git and both provider operators reserve the entire cutover, recovery and observation interval. Block unrelated main merges **including this documentation PR**, queued releases and all unrelated production deployments or promotions. Confirm queues, triggers and alias ownership before starting and before every action. Any competing change invalidates the window. Do not assume Railway waits for CI.
3. **R1 — frontend target and fallback.** Vercel operator must attest that the recorded #199 deployment is available to the acting identity and will occupy the Hobby immediate-predecessor slot. A later production build can displace it. Before cutover, separately authorize and time a non-serving rehearsal of the fallback: reconstruct the #199 frontend from its full SHA, pinned dependencies, build runtime, project settings and attested build-time environment; compare served asset hashes and routing against retained original evidence, exercise #199 and #202 backend compatibility on disposable data, and verify that the resulting identified artifact can be promoted by this operator. Record artifact ID, differences, configuration provenance, elapsed time and verifier. Treat unexplained differences or missing originals as a failed equivalence check. An alternative with deliberate differences requires independent acceptance as a forward fix. No verified fallback or acceptable recovery time means no cutover. Neither the recorded 403 nor a matching Git SHA establishes availability. [Vercel rollback eligibility and promotion](https://vercel.com/docs/instant-rollback)
4. **R5 — Railway target.** Before the window and immediately before recovery, Railway operator verifies image identity, effective plan, retention deadline in UTC, available rollback action and privilege. Securely compare historical custom variables, reference targets and versions, start/build settings, environment/service identity and effective dependencies with the approved baseline and current environment. Explicitly attest Discipline unset. Record comparison scope, timestamp, operator and differences only; keep secrets private. Rollback restores historical custom variables with the image. Unresolved drift, expired image or unverifiable settings blocks rollback. A rebuild or configuration correction has its own approval. [Railway deployment actions](https://docs.railway.com/deployments/deployment-actions)

**Founder dispositions before R-B**

- **R3/R9 — alerts.** Founder must explicitly accept that reverting can make a previously active v1.2 Telegram limit alert appear new and send it again using guessed or unconfirmed figures. Delivered messages cannot be recalled. Communications owner must include this exposure in any separately approved recovery notice and include the temporary loss of Profit Drop and Position in Profit messages in the direct-user notice draft. Users should check FundingPips directly. G1 recipient access and delivery each still need separate approval.
- **R4 — position integrity.** Founder selects separately authorized read-only measurement or records acceptance of unmeasured potential damage before R-B. Specify reader, pseudonymous account cohort, exact fields, private storage, retention and deletion deadline. Capture just before rollback, immediately after routing and at observation end using the same scope. Compare active/closed totals per account, then matched stable position keys, state transitions and available observation/receipt times. Flag closes, reopens, unmatched keys and older overwrites. Exclude balances, trade values, contact data and raw identifiers. Publish only aggregate findings and limitations. Offsetting errors can leave counts unchanged. Ambiguous keys, concurrent legitimate trades and missing broker observations limit attribution. Without authorized comparable snapshots, affected accounts and damage remain unmeasured; health checks and dashboard counts cannot resolve them.

**Recovery and convergence under the exclusive lock**

1. Codex records actual main, Railway deployment, Vercel deployment and every production alias. Prefer the tested forward fix. Founder separately approves each corrective merge, rebuild, redeploy and production promotion by operator, exact target, order and window, including automatic builds/deployments triggered by a merge. R-B alone covers only the expressly named rollback actions. If any downstream action cannot be bounded, hold Git.
2. **R7.** If both providers require rollback, restore and verify the authorized #199 frontend first, then the verified #199 backend. This minimizes the interval in which the #202 frontend requests reconciliation from #199. The mixed-pair ordering recommendation is source-derived. If one provider is already on baseline, restore only the affected side. Record mixed interval, readiness and actual IDs at each step.
3. After Instant Rollback, Vercel operator confirms production domains point to #199 and automatic production domain assignment is paused. Keep main frozen while it still contains #202. Git operator prepares a scoped revert of the actual #202 integration, verifies resulting component trees against #199 and preservation of #225–#227, or prepares an independently reviewed forward fix. Run exact-candidate checks before seeking corrective merge approval.
4. With the Vercel alias held, merge only after the merge and its provider effects are individually authorized. Railway operator verifies resulting main revision, serving deployment and readiness. Vercel operator verifies the corresponding ready build, settings and compatibility, then obtains separate founder authority to promote that exact deployment and resume normal domain assignment. If any step fails, hold both queues and existing routing, record the divergence and return to founder. Never promote an incidental latest build.
5. **R6/R8.** Work independently checks Git, both serving revisions, production aliases and automatic assignment state. On a forward fix, an inherited clock warning or upgrade prompt can persist until the next accepted heartbeat; verify clearance with disposable fixtures and report any production visibility limitation. Restart the full +0/+5/+15/+30/+45/+60-minute observation from convergence. Reopen the window for ordinary changes only after verified convergence, completed observation and founder release of the lock.

**Decision pending.** Obtain named operator acceptance, target/retention/configuration evidence, timed fallback proof, founder R3/R4 choices and independent review of this amended card. None of these execution or data-access authorities follows from engineering PASS.

### G4 — release preparation and installation card

Frozen #203 manifest currently declares **1.2**. Proposed user-visible version **1.3** requires separate review and approval. Keep both frozen commits intact. After the intended backend is deployed and independently verified, prepare a separately authorized release revision from exact #203 with the reviewed version change. Record base/release SHAs, extension tree, manifest/version, permissions and host scope, packaged file inventory, immutable artifact location and SHA-256. Compare packaged contents to approved source and test the exact artifact on isolated fixtures. Hold on an unexpected file, permission, version, digest or provenance mismatch.

**Release acceptance checklist**

- Verify the packaged installed version, authenticated relay, isolated accounts, scrape-time timestamp/single-flight behavior and retained close queue on retry. Confirm unknown/partial/ambiguous observations retain stored positions, dashboard-only reads cannot clear recovery, guarded fresh complete/flat observations restore correct counts, and recognized v1.2 receives upgrade guidance. Cross-tab clocks and broker page age remain limitations.
- After independent D1–D6 verification and separate founder-account ingestion authorization A, accept the reviewed artifact only on the approved founder account(s). Compare reported balance/equity and size provenance with FundingPips, confirm position identity/flat evidence and account isolation. Observe a natural limit alert only if it occurs; log unobserved otherwise. Do not create a trade to force an alert. Record tester, UTC, artifact digest, backend identity, outcomes and unresolved checks. Stop on misreporting.
- Obtain separate P approval for version, artifact digest, private delivery audience/channel and instructions before distribution. Preserve the release ledger and monitor aggregate failure/support reports under approved scope. Mixed and offline clients remain covered by the recovery plan. No release artifact or distribution link has been issued by this preparation.

**Instructions to send only with an approved release:** Use the official fixed link in your private upgrade message and verify the approved version and checksum. In Chrome open chrome://extensions (Opera: opera://extensions) and enable Developer mode. Find **TaliTrade Monitor** and note its existing unpacked folder. Extract the approved files into that same folder, replacing the prior release files. Click **Reload** on the existing card and verify the approved version is displayed. Keep the existing installation to preserve sign-in. Refresh the FundingPips tab with the extension enabled, then open Guardian for that same account. Compare positions and risk limits directly in FundingPips. If the old version remains, the extension reports an error, or readings are still unconfirmed, keep monitoring FundingPips and use the approved support channel. Do not send account balances, tokens or trade details in a public post.

## #202 and #203 parallel integration checkpoint (historical; superseded above)

Both drafts remain HOLD. G1–G4 are outstanding. The 48-hour clock has not started. Production Discipline and public release remain NO-GO.

| Revision | Exact commit |
| --- | --- |
| Accepted #199 main baseline | `a847ae0b226436411f6335d06b6c61471111de23` |
| Frozen shared #202, Claude QA baseline | `0fdee23057ddc02149d0811910b5dbc862a4d4b5` |
| Local #202 cutover correction | `c8d25abadf5c38e7cea374e786e1322e788cbafe` |
| Published #203 | `b11fc5f87507b194d534e1e7e26937df43d5458f` |
| Local #203 prototype | `713cd09ccf45bdfe0eade12efeb1b7ea30aeeb6f` |
| Local #203 integrated with frozen #202 | `e8b7adf7de20995e63c4782921b7f1b46b9f9c07` |

Codex owns the integration worktrees. Claude retains independent QA on the frozen head. The 46-case result is pending. [Ownership record](https://github.com/herauralite/trading-platform/pull/203#issuecomment-7582792604) · [Independent source review](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7582679114)

**Local #202 evidence.** A fresh persisted #199 heartbeat can lack positionsReconciled. Rehydration now requires boolean true for confirmation. The dashboard can show a reported count without presenting reconciliation as confirmed or inferring zero from a false flag. Confirmed explicit zero remains supported. Changes cover backend/app/main.py, backend/tests/test_extension_telemetry_provenance.py, frontend/public/app.html and frontend/src/payoutTransition.test.js. Three focused backend cases and 185/185 frontend tests passed.

**Local #203 evidence.** The prototype merged cleanly with the frozen backend. Changes since the prototype beyond synchronization cover extension/content.js and extension/content.queue.test.mjs. The effective extension delta against frozen #202 also includes the existing scripts/qa/extension_backend_compat_check.py. Polls capture time at scrape and use a per-tab single-flight guard. Bounded storage and relay waits allow subsequent polls after a hung callback. Content and relay suites passed 25/25, including exceptions, delayed acknowledgements, timeout recovery, pending notifications across account changes and authentication recovery. A headless Edge run using synthetic positions and deferred storage emitted one position at +1 ms followed by two at +66 ms. Independent tabs and devices have independent guards. Clock skew can invert scrape order, equal timestamps cannot break ties, and fresh scraping does not establish the age of the broker DOM. Installed v1.2 clients retain their original overlapping-poll exposure.

**Review and publication.** Offline Git bundles contain each detached candidate. In a disposable clone containing the corresponding shared ancestors, run git bundle verify <bundle>, git fetch <bundle> HEAD and git rev-parse FETCH_HEAD, match the SHA above, then check out FETCH_HEAD detached. #203 is ready for offline independent source review against the frozen backend. After Claude reports, reconcile his findings before advancing #202. If the cutover fix is accepted, publish the coordinated candidate by normal push, obtain all four hosted checks and fresh independent review, synchronize #203 with that exact backend, and repeat paired checks. Distribution requires deployed and independently verified backend compatibility and separate founder authorization.

### G1 draft for affected users — unsent

We are preparing a Guardian update. If you use extension v1.2, your confirmed balance, equity and risk readings will be temporarily unavailable during the transition. Extension-generated Telegram alerts for daily, overall and per-trade limits will be temporarily suspended. A stored position may still appear active after you close it, and the positions shown may reflect an older observation. Until you upgrade, please check your open positions and risk limits directly in FundingPips. If you installed the extension manually, you will receive separate upgrade instructions. We will allow at least 48 hours after affected users receive this notice before the backend change.

**Delivery procedure.** Obtain separate founder notice approval. Using an authorized roster at that time, include every user with an extension-linked account, including offline users and unknown versions. Deduplicate users across accounts. Deliver privately through a verified, consented channel. Record the roster definition, extraction time, notice version, pseudonymous recipient, provider message ID, UTC delivery or acknowledgement, retries and exceptions in a restricted ledger. Provider acceptance alone leaves delivery unresolved. Reconcile bounces through an approved alternate channel and refresh coverage for new links before cutover. Hold for unresolved recipients. Record aggregate coverage and the latest confirmed delivery time in the roadmap. Earliest cutover is that time plus 48 hours, subject to founder deployment approval.

### G2–G4 operator contingency and compatibility gates

1. Before any cutover, identify the operator and independent verifier. Reverify the serving backend/frontend pair, rollback artifacts, application revisions, readiness, existing recovery evidence and quiet-window baseline under separate authority. Rehearse the matched #199 application rollback against disposable state first. Record UTC, exact artifact identities, results and stop criteria. Seek separate approvals for backend deployment, extension distribution and any rollback.
2. If backend deployment fails before extension distribution, hold distribution. Record serving revisions, readiness, errors and lock/deadlock/backfill status. Prefer a reviewed forward fix if viable. Otherwise obtain explicit founder approval for the exact #199 pair and its telemetry risks. Restore the verified application pair in the authorized window, coordinate Git and automatic deployment so a later build cannot undo recovery, and preserve existing database state. Verify serving identities, CI, readiness, error rates and locking against baseline. Escalate on mismatch. Rollback cannot retract Telegram messages or undo position changes already persisted.
3. If any #203 copy is installed, or installation coverage is unknown, stop further distribution. Use authorized delivery records to bound the cohort. Unpacked extensions cannot be remotely recalled. Prefer a scoped forward fix with independent review and fresh deployment authority. If recovery requires #199, present the mixed-version evidence and obtain fresh founder rollback authority explicitly accepting false closes, stale overwrites/reopens and misleading readings. A voluntary manual downgrade requires separately authorized instructions and leaves offline copies unaccounted for. Verify both client paths, record remaining exposure, and escalate any need for data repair separately.
4. On disposable stacks, capture actual serialized v1.2 and guarded #203 payloads against both the intended backend and accepted #199. Set QA_SESSIONS and QA_DATABASE_URL only for isolated fixtures. Use scripts/qa/extension_backend_compat_check.py --expect new --show-omitted and repeat with --expect old on the rollback stack. Supplement with assertions on stored state and presentation after each request. Cover explicit zero, unknown/null, omitted/incomplete rows, uniquely keyed complete snapshots, complete-but-ambiguous duplicates, delayed close/reopen, equal timestamps, cross-tab skew and retry after transport/authentication recovery. For v1.2 on the intended backend verify reduced readings/alerts and retained positions on omission. For #203 verify reconciliation only with sufficient evidence and an eligible observation. On #199 verify guarded explicit-null rejection leaves state intact, then exercise accepted complete ambiguous and late payloads that can falsely close or overwrite state. Record actual dispositions and before/after state for all four pairings. An explicit-null pass alone cannot clear the rollback gate.

The four-pair rehearsal, exact final hosted checks, Claude's independent matrix, final source acceptance, notice delivery, lead time and founder decisions remain outstanding. This checkpoint used engineering fixtures only.


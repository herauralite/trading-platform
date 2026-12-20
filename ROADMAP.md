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

### Guardian Pro in the founder workspace (December 20, 2026 Pacific)

The owner selected the first single-position Guardian Pro experience from d641e082 for the founder workspace at /app. [#286](https://github.com/herauralite/trading-platform/pull/286) supersedes the multi-position experiment [#283](https://github.com/herauralite/trading-platform/pull/283) and the legacy dashboard integration [#285](https://github.com/herauralite/trading-platform/pull/285). Codex coordinated the integration and independent QA.

- The authenticated app and private founder entry share one build. Telegram sign-in stays at /app. The founder route still checks server authorization before account reads. Manual rule editing and confirmed key disconnection remain available to ordinary users. Archive, private Review and special setup options retain their server restrictions.
- Open Guardian Pro from Home, Risk center or Profile. The original replay runs with sample positions only. Its sandbox has no account data or network access. No new navigation tab, broker execution, paid access or billing. Closing the replay clears its session.
- Verified head 528513bfd2ed6746385ab119c35665a3d0f56052. Local tests covered 221 frontend tests, 147 workspace tests, 388 isolated historical dashboard checks and the loopback preview. Hosted synthetic browser checks exercise desktop and mobile Chromium and WebKit. Vercel preview dpl_3iL7aLuynCMreyyEu11tjAr1TKPp served matching app routes and the original pinned replay as inert text. Read-only rollback references before the change were Vercel dpl_HCaYzy6HYPviFtbj3sVPr7AtDgzx and Railway 8f6d21a6-1bcd-4bba-a373-d48eca1e9208 on 0fe50046.
- All five checks on #286 passed. Merged to [33be96ae](https://github.com/herauralite/trading-platform/commit/33be96ae01c274f90c7b98dec5161b5c88721600). All four main checks passed, including [PostgreSQL integration](https://github.com/herauralite/trading-platform/actions/runs/50662654670) after a runner package repository 403 on the initial attempt. Production Vercel dpl_EZJ4diCs78aoYWmEEr5SH1X6h6tL and Railway 8fec3417-41fb-469d-b4f2-98dc54651474 matched that commit. Both site aliases verified. The app routes returned the same release, the four runtime scripts and inert replay matched the tested assets byte for byte, and API readiness reported startup and database OK.
- Incompatible historical drafts stay intact and cannot be edited in this workspace. No real Telegram sign-in, customer write or broker action was used as acceptance evidence. Production order management, global Discipline, #186 and public launch remain on hold. Permission checks, execution safety and recovery review, provider sandbox acceptance, and separate billing approval are outstanding for a paid pilot.

### Telegram login and bot recovery · 2026-12-20

- Codex reproduced the signed-out /app failure after #286. The Telegram widget’s callback tried to evaluate a string under the workspace content security policy. [#287](https://github.com/herauralite/trading-platform/pull/287) loads the Telegram frame directly, accepts only the active frame and origin, and keeps dynamic code evaluation disabled. The server accepts a fresh signed website response once. It reuses the Mini App receipt table with separate digest inputs.
- Claude reviewed backend behavior and the patch. Failed Guardian notifications no longer interrupt later checks or retry a claimed event. Grok supplied the bot routing and Guide changes. The private keyboard links to /app, preserves the founder-only Mini App gate and consent boundaries, and explains the paper replay. No global Telegram menu or flag changes.
- All five checks on a77cd9b7 passed. [Browser acceptance](https://github.com/herauralite/trading-platform/actions/runs/50666375953) used intercepted responses at 390 and 1280 pixels in Chromium and WebKit. [PostgreSQL integration](https://github.com/herauralite/trading-platform/actions/runs/50666375968) included two concurrent submissions of one synthetic login and active-account isolation. 982 passed and two skipped (private bot report database and Python TLS-version requirement). Local PostgreSQL startup was denied shared memory. All six report formats were also checked with mocked rows.
- Production [6b7c662c](https://github.com/herauralite/trading-platform/commit/6b7c662c2d4a6cb52a960ef498e3670763b6b0af) replaced the #286 deployment pair above. All four main checks passed, including the [integration rerun on main](https://github.com/herauralite/trading-platform/actions/runs/50667161455). Vercel dpl_2XddGTyNQF5Xk349bgNGAb12X874 served both aliases. /app and /founder-beta matched the reviewed workspace after accounting for the version tag and built script paths. Railway 0bd487db-90ee-497e-abfa-6d8e5f3a51e9 reported success and API readiness reported startup and database OK. Live Continue and Retry each showed one Telegram login prompt without console errors.
- Work + owner still need designated accounts for first and repeat approval, cancellation and retry on mobile Safari, and in-chat delivery. The legacy widget message contract is provider-controlled. No live identity approval, message send, trades or billing actions were used for verification. The existing public launch and Discipline holds remain.
- Separate backend follow-up from Claude’s review — check whether archived legacy extension accounts remain hidden after explicit reconnection. Test account ownership, archive preference and intentional disconnect behavior before changing it.

### Original Telegram portal restored · 2026-12-20

- The owner confirmed that #287 fixed sign-in and approved the original portal for the current workspace. Codex restored the pre-#286 layout from frontend/public/app.html in [#288](https://github.com/herauralite/trading-platform/pull/288). The landing links open /app and signed-out visitors see Telegram immediately. Retry appears only when needed. The signed workspace, Guardian Pro, Mini App priority and founder gate remain in place. No backend, bot, CSP, flag or schema changes.
- Local checks passed for 150 workspace and 221 frontend tests. All five PR workflows passed at d73746a2. [Hosted Chromium and WebKit checks](https://github.com/herauralite/trading-platform/actions/runs/50669452687) clicked the built landing link and confirmed one simulated exchange into the signed workspace at 390 and 1280 pixels. The local Chromium runner could not launch in its sandbox.
- Production [b5eeefe5](https://github.com/herauralite/trading-platform/commit/b5eeefe541bf37f05dc836c7f20c477ef821d5bd) replaced #287. All four main workflows passed, including [982 integration tests with two skips](https://github.com/herauralite/trading-platform/actions/runs/50670163736). Vercel dpl_7TYYMXd6xJPMeRQxqzjMrgiAMiD5 and Railway 9c52459b-6215-4a43-9e8c-1c6a499d7056 matched the merge commit. Both aliases and the two workspace routes were verified. On the live site, Open TaliTrade led to one centered real Telegram button without a preliminary dialog or console errors at both widths. API readiness reported startup and database OK. No live Telegram consent or message delivery was exercised. Existing release holds and follow-ups remain unchanged.

### Post-login welcome and first-account handoff · 2026-12-20

- Codex prepared [#289](https://github.com/herauralite/trading-platform/pull/289) at 94490d9e against #288. The original portal exit animation carries the existing Arctic onboarding scene into the firm chooser. Returning traders see their saved Home landscape. A verified new Telegram login can play the scene once. Restored sessions, background refreshes and private review links skip it. Reduced motion bypasses the timed animation.
- First-account setup opens only on Home with empty source lists, no reported archives, an accepting provider and a fresh provider recheck. Setup can be deferred. The app still requires explicit submission and confirmation. A confirmed rules or trial save reveals Home with the linked account selected.
- 158 local workspace tests, the production build and the route rehearsal passed. All five PR workflows passed. [Chromium and WebKit](https://github.com/herauralite/trading-platform/actions/runs/50676423531) covered intercepted Telegram replies, first and returning paths, automatic fade, skipping and reloads at 390 and 1280 pixels. [Database integration](https://github.com/herauralite/trading-platform/actions/runs/50676423507) reported 982 passes and two skips. Vercel preview dpl_9ExQCUVPeqdoBzZvJaP2rfqyvRfv served both matching workspace routes and the reviewed data script.
- The owner approved this scoped production update. [#289](https://github.com/herauralite/trading-platform/pull/289) merged as [fe06df4a](https://github.com/herauralite/trading-platform/commit/fe06df4a432264784616c51186f1720730a8120f). All four main workflows passed, including [PostgreSQL integration](https://github.com/herauralite/trading-platform/actions/runs/50679724094) with 982 passes and two skips. Vercel `dpl_2VmrutPbUDuFYrm1ktjwxXbjdQJe` and Railway `64b19408-aa61-431e-8bbe-d3757021257a` matched the merged commit. Both production aliases were active. The served `/app`, `/founder-beta` and `workspace-data.js` matched the reviewed build. API readiness reported startup and database OK. The live portal displayed the Telegram login button without console errors.
- Browser tests used synthetic identities for the signed-in flow. Real Telegram approval and linked-account testing remain with the owner. Rollback reference is #288 at b5eeefe5. No live account changes, trading, billing, or changes to the public launch and Discipline holds.

### Guardian Pro account automations · 2026-12-20 Pacific

- Codex opened draft [#290](https://github.com/herauralite/trading-platform/pull/290) from #289 at fe06df4a. Keep Free alerts and Intelligence intact. The founder workspace now has a candidate for configuring break-even, trailing stops, a verified loss buffer and session profit giveback in Home, Risk center, Activity and Profile. The original replay is still available. Production remains on #289.
- The gated server worker simulates decisions on fresh, owned Match-Trader snapshots. Account-level consent, expiry, revocation, pause, revision checks and recent decisions persist in PostgreSQL. The optional subscription adapter supports only the Stripe sandbox. Both features default off. [Operation and rollback](https://github.com/herauralite/trading-platform/blob/codex/guardian-pro-native/docs/GUARDIAN_PRO_PAPER.md).
- At 7b2539ac all five hosted checks passed, including [PostgreSQL](https://github.com/herauralite/trading-platform/actions/runs/50682359043) with 1,046 passes and two unrelated skips, plus [intercepted Chromium and WebKit](https://github.com/herauralite/trading-platform/actions/runs/50682359022) at 390 and 1280 pixels. Local synthetic exercises covered moving to entry, trailing, crossing a stop, reaching the loss buffer, and a session giveback. The follow-up at [08ad66a6](https://github.com/herauralite/trading-platform/commit/08ad66a609028e96f412073b22bccce1e5668551) refines the editor and repairs offline startup. See #290 for final checks on this revision.
- The owner has not authorized rollout of this feature. Remaining work includes isolated provider acceptance, price selection and evidence for feed latency. The default 120-second history interval can miss the near-limit TRIS freshness requirement of under 60 seconds, causing a pause. Live execution needs separate approved broker permissions, reconciliation, real-time safeguards and acceptance. No production writes, real orders or charges in this work. Public launch and Discipline holds remain.
- [#290 at 34a22845](https://github.com/herauralite/trading-platform/commit/34a22845087db8b552bb8d0335df39a21fa69754) adds a default-off test switch for bringing forward regular Match-Trader history reads on authorized paper watches using account limits or session gains. The 60-second near-limit cutoff stays in force. The panel reports data ages at evaluation, distinguishes a balance mismatch from missing rules and requires review after a pause. Local checks passed for the workspace build, route rehearsal, 165 workspace tests and 65 Pro backend tests. Three database tests require isolated PostgreSQL. See #290 for hosted results. Measure refresh latency, rate limits and impact on shared workers in isolation before considering rollout. No change to release authorization.

### Guardian Pro • December 20, 2026 Pacific • separate private execution candidate

- The owner requested a no-paywall execution build for already linked Match-Trader accounts. This supersedes the paper-only development objective. **Production stays read-only.** No deployment, real orders, credential changes, billing or changes to the Discipline and public launch holds.
- Codex prepared [#290 at 01f27b30](https://github.com/herauralite/trading-platform/commit/01f27b302120b8f78a18e3edaa37f0c671465dcb) on main fe06df4a. Independent live approval, per-action consent, credential isolation, stop amendments, full closes, server-side checks, emergency stop and ambiguous-result review are integrated with Guardian. The existing read-only key cannot trade. Local build and route checks, 176 workspace tests and 130 focused backend tests passed using synthetic inputs. Seven database cases deferred locally to PostgreSQL CI. See #290 for final evidence.
- **Activation BLOCKED.** Owner and engineering must confirm the exact broker program permits hosted automation, validate permissions, instrument limits, shared budgets, latency and reconciliation on a designated broker demo, and verify emergency stop and recovery before considering a live rollout. FundingPips remains excluded. See the [execution runbook](https://github.com/herauralite/trading-platform/blob/01f27b302120b8f78a18e3edaa37f0c671465dcb/docs/GUARDIAN_PRO_EXECUTION.md).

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

# Roadmap update for founder onboarding

December 19, 2026 · ChatGPT Work · [App review #267](https://github.com/herauralite/trading-platform/pull/267)

The founder review adds tap choices, rule sources, a compact risk view and an exposure check across instruments. Local verification on `2894fe5` passed 128 tests, the frontend build and package rehearsal. Synthetic onboarding and layout checks passed at 320, 390, 768 and 1280 CSS pixels.

Live account acceptance remains pending. Product research tracks published terms and candidate firms. Engineering must verify read-only access, purchased terms, reset timing and measurements for each supported account before expanding coverage. Published percentages alone cannot establish payout eligibility or activate alerts.

The release decision is unchanged. This update records review evidence only.

## December 19 follow-up · Read-only pilots and Guardian

ChatGPT Work reviewed main `c682e3c`. A separate private check on one E8 simulated Match-Trader trial confirmed a read-only initial sync, opening-deposit reconciliation and refresh with no closed trades. This narrows the earlier account evidence gap for that trial only. The hosted candidate in #267, nonempty live history, paid variants, measured loss levels and Pipster access still need acceptance. Never apply paid defaults to a competition or trial. Require account-specific evidence before configuring automated monitoring.

[Backend review #269](https://github.com/herauralite/trading-platform/pull/269) at `e8209d92591cdda07c57a7bf7ebf3166d05bb22d` covers Telegram command consent and delivery failure isolation. All four PR workflows passed, including [disposable PostgreSQL integration](https://github.com/herauralite/trading-platform/actions/runs/50567798528) with 907 passed and 2 skipped. Local backend QA passed 685 with 224 skipped. Results overlap.

Next, coordinate overlapping Guardian changes with #265. Verify delivery and button callbacks using an isolated test bot, review overlapping positions and late or simultaneous closes, and establish separate evidence for TRIS and account-limit delivery. No live alerts were sent in this review. Existing release restrictions remain in effect.

## December 19 · Guardian daily-loss delivery rehearsal

ChatGPT Work tested [backend draft #270](https://github.com/herauralite/trading-platform/pull/270) at `955e27d86afd52194a7f370e2e4043a312f8400b` on top of #269 at `c665c18`. This introduces a narrowly scoped TRIS decision function for existing verified daily-loss rows. The app preference endpoints use the same user subscription as Telegram account alerts. Behavioral pilot consent stays separate. The daily pilot defaults off.

**Pass for one synthetic event through a dedicated QA bot.** The local rehearsal used the server progress builder with synthetic account facts, an in-memory subscription and receipt store, and a paired private test recipient. The worker selected the near-limit message through the new rule checks. The test adapter labeled it as a simulation and allowed a single send. Telegram acknowledged it in 4.065 seconds. The desktop chat showed one message and the tester confirmed phone receipt. This duration measures Telegram API acknowledgement only. The one-use relay stopped. No broker access, production bot change or deployment.

Local backend tests passed 715 with 231 skipped. Use the checks on #270 for separate disposable PostgreSQL results. Claims happen before network I/O, so an ambiguous failure can lose a notification. The worker is periodic. No evidence here for real broker timing, firm coverage beyond existing eligible rows, live button callbacks, deployed preference synchronization or a complete TRIS integration. Keep the pilot disabled pending independent review. Release and recovery gates remain unchanged.

## Account program review · December 19, 2026

[Draft #271](https://github.com/herauralite/trading-platform/pull/271) at `b0c3d4a` builds on #267. E8 Pro, two E8 One configurations, Classic v2 with or without daily drawdown and Pipster use editable program choices. The existing owner check covers new metadata. Program selection does not establish a verified rule, measurement, payout or alert. No database migration. Keep compatible readers until saved JSON is reconciled before rolling back.

Local evidence covers 133 frontend checks, five schema checks, Vite, isolated review packaging and cutover rehearsal. The first hosted pass exposed a session transition race in the Chromium fixture and a signed-in helper leaking into the offline package. The new head separates those stages and retains the original access and network assertions. Check the current Actions runs on #271 before promotion. The protected app preview returned the expected founder bundle. Canonical login is intentionally disabled on previews.

Separate private walkthrough checks covered six flows at 320, 390, 768 and 1280 CSS pixels using synthetic data. Trial and competition terms are not persisted as evaluation or funded accounts. Engineering still needs provider permission, read-only reconciliation for each login, account-specific rules, two-user acceptance, recovery and review before rollout. Research should recheck program variations, dates and API eligibility. FundingPips free trial uses MT5. FundedNext US trial is a Match-Trader candidate. Unconfirmed token access remains outside supported coverage. No release or production configuration change.

## Existing founder route · [Combined review #272](https://github.com/herauralite/trading-platform/pull/272)

The owner authorized a deployment only after successful checks and independent review. Public access, owner eligibility, pilot membership, trading, production feature configuration, #186 and F7 are unchanged. No database migration. Keep the connector and offline sample private. The workflow now builds the isolated package without uploading it.

Independent code review of the application at `072ba341` cleared the draft-resume and classic-editor blockers. E8 trial terms require a provider-matched login and confirmation. They are stored separately from evaluation rules, payouts and live loss measurements. E8 One does not use the generic trailing calculation. Do not treat template selection as certification of a user's contract.

Local checks passed for 221 frontend tests, 136 workspace tests, six profile tests, build, cutover rehearsal and offline packaging. Browser evidence belongs to hosted CI. The additional browser scenario at `8018ed24` exercises trial save, reload and masked account identity with intercepted requests. Require green hosted results on the final revision.

Recovery baseline is `c682e3cd1750e71655a805f6aab960db2749a7f6`. Deployment identifiers are recorded privately. Roll back the frontend first on regression and retain the compatible server write protections. Reconcile any new saved profiles before reverting the API. Verify aliases, readiness, login, active owner and control-user isolation. Live S1–S5 acceptance remains separate from synthetic checks.

## Founder deployment · [Merged #272](https://github.com/herauralite/trading-platform/pull/272)

The reviewed head `b11825c00a9c5d83478e01d8443b3053a8974902` passed independent review, five required PR workflows and Vercel with zero review threads. A WebKit startup timeout passed on an unchanged rerun. [Browser evidence](https://github.com/herauralite/trading-platform/actions/runs/50579577515) covers intercepted E8 trial save, reload, all three figures, correct login, recovery and removal in Chromium and WebKit at 320, 390, 820 and 1280 pixels. [Isolated PostgreSQL verification](https://github.com/herauralite/trading-platform/actions/runs/50579577493) passed 879 tests. Two skips require the dedicated private bot test database and Python 3.13 strict TLS defaults. Database-dependent tests skipped in the unit job run in the integration job.

Owner-authorized production merge `354a38068ee16ca2c2c584f8410c462e8c5a936b` is serving on Vercel and Railway. Both canonical web aliases and the founder bundle were checked. API startup and database readiness returned OK. No pilot or flag changes. Track main checks separately on the [merge commit](https://github.com/herauralite/trading-platform/commit/354a38068ee16ca2c2c584f8410c462e8c5a936b).

Pending private acceptance requires normal owner authentication, a matching E8 login, completed first sync, broker reconciliation and live S1–S5. Do not infer trial limit protection or payout eligibility. No public rollout or broader provider approval.

## Production smoke check · December 19, 2026

All four push workflows passed on `354a3806`. Normal Telegram authentication opened the gated founder workspace. Existing account cards, refresh timestamps, scene controls and the Add account dialog rendered. The Match-Trader worker reported startup. The initial deployment observation showed successful HTTP responses and no runtime traceback or critical error markers. This is a point-in-time check. Individual account identifiers and financial data are excluded.

The owner must enter a read-only E8 key in the production form. E8 first-sync reconciliation and live S1–S5 remain open. No production control identity was used. Control denial was tested in isolated QA.

## Founder workspace correction · December 19, 2026

The founder identified a mismatch after #272. Its sign-in and Add account smoke check did not establish parity with the approved Check workspace. [PR #273](https://github.com/herauralite/trading-platform/pull/273) restores that workspace and adds the visible pre-key firm chooser. Future acceptance should check the actual signed-in Home, profile, switcher, Review and Add account together.

- Independent review covered `cdd0e68f`, including the zero-entry cap, legacy account references, per-account limit alert disclosures and wide-screen layout. Five hosted checks and Vercel passed with no unresolved review threads. The revision suite passed 138 tests. Synthetic Chromium and WebKit exercised the firm picker, E8 trial save and reload, reconnect, stale history recovery and review at 320, 390, 820 and 1280 pixels.
- The regular frontend suite passed 221 tests. Backend unit CI passed 655 tests with database coverage separated into integration CI. Integration passed 879 tests and skipped the private bot database and Python 3.13 default strict TLS checks. No changes to API code, storage, pilot scope, trading permissions, flags or workers.
- The local isolated browser check covered the six-scene Home controls, interactive P&L cursor, simplified switcher, mobile journal and full-width Arctic picker. The private connector and standalone walkthrough were excluded.
- [Merge commit](https://github.com/herauralite/trading-platform/commit/14f4daa4003f7e1e1b93d5c76d102a837b20ad26) replaced `354a3806` on the gated route. All four main workflows passed on that commit. Vercel reported READY and assigned both canonical aliases. Railway reported SUCCESS. The API reported startup and HTTP 200 readiness. Initial aggregate runtime checks found no traceback or critical error markers. Recovery references were recorded privately before promotion.

Owner acceptance still needs a fresh authenticated view of the Telegram photo, E8 read-only linking and reconciliation on production. No live control identity was exercised. Broker identity gates program selection, which still needs the owner's contract confirmation. Directory entries do not prove account eligibility. Live S1–S5 and wider rollout gates remain open.

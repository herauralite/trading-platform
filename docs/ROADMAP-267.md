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

# TaliTrade launch checkpoint · December 18, 2026 Pacific

**Revision 2.1 is live for the founder. Public expansion remains on hold.** The earlier public app has a separate audience. December 31 is the proposed decision date. Move the January 1 target if a mandatory gate or an entire reporting cycle is missing.

Codex reconciled repository history with the December 17 recovery record and December 18 launch, device and release reports. These are dated observations. Recheck the actual head, aliases, effective access and health on every candidate. The [release matrix](RELEASE_VERIFICATION.md) and [roadmap](../ROADMAP.md) govern promotion.

See the [December 14–18 review](LAUNCH_WEEK_2026_12_18.md) for the #264 founder pilot, remaining launch decisions and updated recovery evidence.

## Evidence that changes the earlier baseline

| Scope | Verified result | Remaining limit |
| --- | --- | --- |
| Founder build | #247 and #251–253 introduced the replacement workspace, Review, Learn and Guardian replay. #254–255 added private alerts and fast monitoring. | The one-account founder exception does not prove signed-in control denial. |
| Telegram entry | #256–258 addressed sign-in and routing. On December 18, Telegram Desktop on macOS opened the founder workspace directly at [#258](https://github.com/herauralite/trading-platform/pull/258). | The initial empty state and Accounts navigation need real-device regression checks. |
| Account lifecycle | #259–261 added assisted setup, shields, refined cards, archive, restore and selection. The archive API rejected anonymous access after activation. | Synthetic archive tests passed. Live archive/restore persistence, isolation and alerts still need designated acceptance. |
| [#262](https://github.com/herauralite/trading-platform/pull/262) | Independent code review and seven checks passed on `55d5ac3`. [Main 9c652f9](https://github.com/herauralite/trading-platform/commit/9c652f9542fa36eb276ef46ed58c9c4cf10f1ba5) matched the reviewed tree. Four main workflows passed. Railway, Vercel and API readiness passed. | The [founder pilot](GUARDIAN_PILOT.md) targets 4.4 seconds after observing open exposure and six seconds when flat. Short trades between polls can wait for fallback. |
| Delivery | A labeled sync probe took 2.844 seconds to Telegram acceptance. The founder reported a phone banner within roughly eight seconds. | No instrumented receipt or real loss-to-phone deadline was established. |
| Recovery | [Logical F7 passed](https://github.com/herauralite/trading-platform/pull/248#issuecomment-7820782155), the [build issue cleared](https://github.com/herauralite/trading-platform/pull/248#issuecomment-7820957128) and [rollback controls were observed](https://github.com/herauralite/trading-platform/pull/248#issuecomment-7821397879). | Export allowance consumed. No retry or transfer. Actual rollback and physical recovery remain unproven. |

## Work in parallel now

| Owner | Next action and evidence needed |
| --- | --- |
| Claude + Codex · Guardian | Keep immediate alerts independent of personalization. Simulate a delayed history read, partial exits, mirrored positions, repeat delivery, stale data and revoked consent. Verify one eligible notification and silence for ineligible cases. Separately observe a naturally occurring authorized event from close through import, decision, Telegram acceptance and device receipt. Never create a trade for testing. |
| Claude + Codex · Discipline | Isolated pause, duplicate tap, restart, cancellation, account switch, disconnect and opt-out tests passed. Confirm one phone reminder and the selected account after sign-in. The deep link opens an account review and does not identify an exact event. Check owner isolation, no duplicate XP and no broker action. Leave #186 on hold. No global flag changes. |
| Codex · Intelligence | Keep analysis internal and offline. Verify ownership, per-login consent and withdrawal, comparable instruments, complete history and independent decision counts. Show uncertainty with sparse data. Require Phase 1 acceptance and separate approval before production personalization. |
| Claude + independent reviewer · QA | The #238 launcher draft passed hosted checks and a local TLS rehearsal. Confirm the integrated head and resolve review feedback before considering a separate merge. |
| Codex + founder · devices | On desktop, tablet and mobile test Telegram cold start, reload, logout, account switching, browser fallback, signed-in control denial and revoked keys. Validate rule confirmation, reset boundaries, missing limits, stale data, correct history after reconnect, keyboard and screen reader use. Exercise extension v1.2 on an approved demo session. |
| Codex + founder · recovery | Run S1–S5 on an authorized disposable tab. Interrupt only that tab for 30 seconds, verify truthful stale state and fresh recovery within about 20 seconds without reload, switch accounts and check duplicates. Record prior deployments and rehearse rollback against additive schema in isolation. |

## External dependencies and owner decisions

- **Historical Neon revocation remains inconclusive.** Founder and Work should obtain dated private provider evidence covering both exposures and all retained branches. An empty project list cannot establish revocation dates. No credential testing or public support posts.
- **Railway physical recovery remains open.** Work should obtain engineer confirmation of continuous recoverability, gaps and the latest usable window. Archive observations alone do not prove restore success. Verify runtime error visibility. December 18 invoice review showed all displayed invoices paid.
- **Windows cleanup** remains scheduled for December 24 at 11:00:16 AM Pacific. Founder and Codex should verify the original task ran and recovery material was removed on that host. Record a redacted result and escalate a missed run.
- **Edge and browser checks** remain open. One Mac network verified certificate chains, TLS 1.2/1.3 and API rejection of TLS 1.0/1.1. Work should repeat from a genuinely independent network, verify separate rate-limit buckets and investigate any Safari warning without bypassing it.
- **Scope and communications** need founder sign-off. Select supported connectors and clients, cohort, support lead and backup, on-call owner, reporting window and any paid scope. Resolve the [terms questionnaire](legal/TERMS_OWNER_QUESTIONNAIRE.md), verify privacy and support delivery, and obtain owner/legal review. Grok should reconcile welcome, reconnect, cancellation and incident copy against shipped commands. Keep drafts private and avoid promising delivery speed or loss prevention.

## Decision record

A closed beta needs explicit cohort approval, verified controls, support coverage and no unresolved critical or high blockers. Record a full reporting cycle with health, errors, alert delays, incidents and support outcomes before public promotion. Record the final SHA, environment, UTC time, operator, independent review, redacted evidence, rollback owner and founder decision. Keep #202, #203 and #250 outside this rollout. No public activation, paid provisioning, production test writes or changes to trading permissions follow from this checklist.

# TaliTrade weekly launch review · December 14–18, 2026 Pacific

## What reached the founder

Fifteen pull requests merged during the week so far. The public rollout stays on hold. Only the existing founder is eligible for this Guardian pilot.

- #249 updated the landing page. #247 brought Revision 2.1 to the founder. #251–253 restored explicit Match-Trader linking and reconnect, the refined workspace with Learn, read-only trade review and account removal.
- #254–255 added private Telegram check-ins and profit reminders with fast position sampling. #256–258 fixed Telegram Mini App entry, reload and homepage routing. #259 added guided key practice, FundingPips suggestions and Guardian shields. Suggestions still require confirmation.
- #260–261 brought account cards, paged history, charts, archiving, restore and remembered selection. #262 set a 4.4-second target after an open position has been observed. The flat target is six seconds. Trades between samples can wait for the fallback history check. The last phone timing probe measured Telegram acceptance at 2.844 s with the banner reported within about eight seconds. No loss-to-phone deadline is proven.
- [#264](https://github.com/herauralite/trading-platform/pull/264) added voluntary private cooldown and authenticated trade review. Reviewed head `be0d438` and [main c682e3c](https://github.com/herauralite/trading-platform/commit/c682e3cd1750e71655a805f6aab960db2749a7f6) share a tree. Independent review, 23 local checks, eight hosted PR checks and all four post-merge workflows passed. The production web alias and backend matched. Startup and database readiness passed. The anonymous founder gate returned 401.

## December 14 checklist reconciled

| Priority | Verified progress | Remaining evidence and owner |
|---|---|---|
| P0 · F7 | The December 17 logical recovery exercise passed. The December 18 provider inventory showed five backups and three schedules. The export allowance is consumed. | Operations needs a dated engineer response on physical recovery continuity and gaps. Do not export again. Verify the original Windows cleanup on December 24 at 11:00:16 AM Pacific. |
| P0 · Historical Neon | Deletion was reported. No exposure was tested. | Private provider evidence covering both prior credentials and any retained branches remains outstanding. Keep this inconclusive. |
| P0 · #202 and #203 | Accepted engineering heads remain 30c4408 and f806967. | G1 needs notice and coverage. G2 needs live infrastructure evidence. G3 needs a qualified rollback option. Preserve G4 by rechecking the frozen pair and recovery references together before separate rollout approval. |
| P0 · FundingPips | Local extension and polling recovery checks passed. #238 has scoped launcher fixes and passing CI. | On designated hardware, reconcile extension v1.2, broker fees and account results against an approved session. #173 remains a draft. Exercise live S1–S5 with account isolation and independent networks. |
| P1 · Deployment | Vercel build capacity recovered and rollback controls were observed. | An actual coordinated rollback is untested. Keep prior deployment references current. |
| P1 · #247 | Founder delivery completed with the one-account exception. The scope is limited to that release audience. | Signed-in non-founder denial on a real control session remains unproven. Complete phone, tablet, accessibility, stale-state and reconnect acceptance. |
| P1 · Authentication and launch documents | #145 remains separate. The older OIDC verification condition persists in main. #211 and #231 are drafts. | Engineering must review the OIDC fix on current main. Keep existing sign-in settings. Founder and legal reviewers must finalize terms, privacy, support and accurate provider limits. |
| P1 · Stable candidate | Backend and web baseline are aligned. Keep personalized feedback isolated. | Target December 21 for a stable candidate and December 28 for reassessment. Name cohort, support and rollback owners. Complete a healthy reporting cycle before public release. |

Keep #186, #202, #203 and #250 outside this rollout. No trading permissions or public access changes. No cross-account feedback has been enabled.


## Phone rehearsal and follow-up

The single private test was labeled. The bot handled the request and the button callback successfully. The founder saw the break start. At this checkpoint the reminder count and authenticated landing still needed device confirmation. A callback acknowledgment alone cannot prove that a reminder appeared. Keep the rehearsal separate from the real loss detector until the end-to-end result is established. The read-only test introduced no broker actions.

Codex ran 102 isolated Guardian and Telegram checks on a local copy of the personalization changes aligned with the production merge. Claude's fault-injection run caught 27 deliberately introduced faults. The candidate remains isolated, with consent, sparse evidence and timing under review.

The follow-up [#265](https://github.com/herauralite/trading-platform/pull/265) keeps the approved base stylesheet. It presents the net result, re-entry timing and supporting evidence in stages. Local coverage includes 125 frontend tests, eight review flows and eight onboarding flows using synthetic accounts. Neither this UI draft nor personalization forms part of #264.

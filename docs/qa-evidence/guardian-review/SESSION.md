# Guardian trade review · December 18, 2026 Pacific

Codex prepared this checkpoint for [draft #265](https://github.com/herauralite/trading-platform/pull/265) on `codex/guardian-review-visual`. The starting draft was `64dd299`, based on the same source tree as `main` at `c682e3c`. The implementation commits are `74dfd40` and `0d2ce48`. The PR records the final reviewed commit, exact-head checks and any subsequent fixes. This is a repository checkpoint. No launch or production change was approved for this work.

## What the founder rehearsal established

- **Pass on the Mac, existing #264.** The first retry produced a test offer without a confirmed new pause callback. The founder reported no new reminder. For the authorized repeat, Telegram on the Mac sent the pause callback. The private conversation contained exactly one completion message following that start. The Mac was locked when the timer expired, so the exact arrival time and phone banner remain unverified.
- **Pass for the existing manual path.** Review trades opened the founder link in Safari. Normal Telegram sign-in returned to the account chooser. Both linked accounts had a sequence ending at the same second with different re-entry intervals. Selecting each account produced the corresponding evidence. Reloading restored the original selection.
- **Gap.** The previous link identified neither the account nor the triggering fills. A rehearsal has no originating trade. No production loss was generated, and the rehearsal provides no live evidence for the new automatic path.

## What changed in the draft

- Preserve the immediate alert path. The existing detector retains the three qualifying groups of fills during its final read. Registration still runs after Telegram accepts the notification. The review row stores an opaque reference, trigger time and fingerprint of the original evidence.
- The direct Review action, early end and five-minute completion lead to the same event-specific review. The browser removes the fragment and can carry the reference across one sign-in return in the same tab for up to ten minutes. Account identifiers, credentials and trades stay out of the link. A reference confers no access.
- The authenticated lookup checks the single founder, active subscription, original connection generation, archive status, completed action, 24-hour expiry and matching ledger. The UI checks the account and every fill, keeps the existing chart and keyboard disclosure, and leaves the saved account preference alone. Missing or revised evidence cannot substitute a newer sequence.
- A timer test opens an explicit account picker even if one account is available. An older live offer without a binding cannot create an event-specific link. No order, stop, broker write, journal entry or XP change is part of Review.
- The historical [version comparison](https://github.com/herauralite/trading-platform/tree/codex/revision-design-history/docs/previews/design-history) is maintained separately from the application.

## Verification

| Scope | Result | Evidence |
| --- | --- | --- |
| Independent first pass | Findings corrected | Two separate source reviewers reproduced a changed fill retaining its ID and an unrelated replay behind a profile dialog. Follow-up covers those cases, reselecting the current login, one-account tests, revoked links and large ledgers. Final disposition belongs to the exact-head PR record. |
| Frontend | Pass | 133 Revision tests using synthetic data, including same-tab authentication, session replacement, account switching and stale evidence. |
| Backend | Pass with skips | Disposable local PostgreSQL, Python 3.12. 868 passed, five conditional skips. Four need PgBouncer. One checks the Python 3.13 strict certificate default. Telegram transport was simulated. |
| Browser | Pass | The packaged review opened the original sequence despite a different default and newer streak. Chromium and WebKit at 320, 390, 820 and 1280 CSS pixels, including keyboard expansion, overflow and no preference write. Synthetic authentication and API only. |
| Package | Pass | Build, temporary cutover rehearsal, original baseline CSS and offline artifact exclusion. |
| Hosted CI and final independent review | See PR | Use the checks and review record for the precise GitHub commit, including any reruns. |
| Live automatic link and phone delivery | Pending | No deployment, new live alert, backend activation or authenticated production test of this draft. |

## Release boundary and next verification

The existing review setup adds nullable columns and a unique partial index. An eventual approved rollout must include the resolver, review schema and compatible frontend before real links are issued. For rollback, stop issuing new links using the existing controls under release authorization, restore the previous compatible build and retain the additive data. The normal review cleanup removes expired rows. No schema was applied to production.

Next, use isolated staging with two accounts, a newer streak and controlled Telegram delivery. Verify direct Review, early end, timed completion, a signed-out return, withdrawal and reconnection. Check that the immediate alert timing remains independent of review registration. A real founder phone trial requires separate authorization. Keep production Discipline and public release on hold. Historical Neon revocation remains inconclusive.

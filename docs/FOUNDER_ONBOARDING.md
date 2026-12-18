# Founder beta · account setup checkpoint

Local candidate based on main 7c0e783. The Vite founder package is the implementation target. No change to normal /app, production flags, authorization, schema, pricing, or broker permissions.

## Product decision

IntelliTrade is an internal capability of Intelligence in TRIS. Keep the engine name, component catalog and demo prompts out of customer navigation. Review can offer “Replay trade” when price history supports it. Guardian can offer a voluntary pause. Learn can offer a short exercise. Suppress prompts on routine outcomes. Show the evidence and account scope for each intervention. These are design requirements for future gated integration, not claims of live personalization. The separate #250 visual preview is not a deployable workspace.

## Account linking

- An accepted founder session with an empty account list can connect a read-only key or go straight to Review. Existing accounts are never cleared to simulate first use.
- A Match-Trader card marked needs_reauth offers Reconnect on the notice, card and risk detail. Re-check account status and use the existing owner-scoped rotate route. A different login must be linked separately.
- Connection and optional rule setup are separate writes. Closing after verification keeps the connection. Existing profiles, including partial profiles, are preserved without editing. New profiles use the broker-reported name, masked login and currency. Only supported percentage rules are offered. Check the phase, basis, reference, daily reset and time zone before committing.
- Account setup can be unavailable independently. Never treat a failed read as an empty profile. Use version zero only on confirmed new records, preserve the same save ID on retry, and stop on conflict.
- No demo keys or fictional amounts in the built form. No authenticated replay, history backfill change or alerts enabled by this patch.

## Verification before promotion

From frontend, run npm test, node --test revision-2-1/*.test.mjs, npm run build, then both revision-2-1/chromium-acceptance.py and revision-2-1/onboarding-acceptance.py with Playwright Chromium and WebKit. These intercept network requests. Independently review token handling, server ownership, profile payload and session loss. Verify exact-head CI, required release gates, founder-only eligibility, rollback readiness and separate release authorization before rollout. No F7 retry. Keep #186 unmerged and global Discipline off.

## Founder trade review candidate · December 17, 2026

The local founder branch carries the preview's progress ticket, phase markers, rule amounts and inline Review layout into the authenticated workspace. Never publish the file-based tour. The founder workspace continues to use the existing journal and daily routine. It does not ship the sample chart catalog, synthetic accounts or interactive sample Learn courses.

After separate release approval, sign in through the normal Telegram entry, open the founder beta and find the original masked login in Accounts. Use Reconnect Match-Trader only on a card requiring reauthorization. Enter the replacement key privately in the authenticated form. A different broker host or login must not replace the original. A saved profile remains in place. When asked to set up a new profile, verify all rule methods before saving. Open Review trades on the account card after sync.

Review uses the existing owner-scoped snapshot and complete closed-fill list. It inherits the adapter limit of 100 imported fills per account. Unsupported, stale, partial, mismatched or ambiguously ordered histories withhold the chart. The 7, 14 and 30 day windows use UTC timestamps and rolling days. A bar in After a loss is the net result of the next imported closing fill following a negative one. Imports may have gaps. Reject discrepant totals before filtering by date. Partial fills count separately. Overlapping positions prevent conclusions about trading intent. Supported local queries cover win rate, net profit and after-loss outcomes. CSV export is user initiated. Write a takeaway opens the existing reflection field without submitting it. No market replay, notifications or new broker requests for analytics.

Local evidence includes the Vite build, 30 revision tests, 220 frontend tests and intercepted Chromium and WebKit acceptance at 1280, 820, 390 and 320 pixels. The reconnect test exercises rejection, input clearing, successful replacement, setup, imported closes, date filters, questions and reflection. Chromium recovery checks cover offline polling, account isolation and access revocation. No live founder data was read. Verify retained history against the original broker login and statement privately after approval. Stop on mismatched identity, missing history, stale claims or cross-account evidence. Independent review, exact-head CI and release approval remain outstanding.

## Refined founder workspace · December 18, 2026

This follow-up restores the standalone Learn tab from the refined tour. Both chapters use illustrative practice exercises. Progress is in memory and resets on reload or a change of account. Daily routine completion remains server-confirmed. The home calendar uses available routine history and the performance view uses eligible imported fills. The trade review limits above still apply.

Choose Accounts → Add account for a different Match-Trader login even if the old card needs attention. Reconnect only rotates credentials for the same login. A saved connection is separate from a confirmed first sync. Check the masked login before setup and verify history against the corresponding account. Never enter real keys in local files or test fixtures.

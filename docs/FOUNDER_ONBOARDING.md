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

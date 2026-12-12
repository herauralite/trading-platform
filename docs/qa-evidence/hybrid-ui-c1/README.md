# C1 — mobile information integrity (December 12, 2026)

Hybrid UI/UX evolution, Phase C1, approved by the founder. Presentation only: no calculation, API, permission or execution change.

- Branch `feat/c1-mobile-information-integrity`, code commit `008b31f7d3cdf17b5146d016acf97e8b7fdaf8a5`, based on main `6d452476b6665560f38f581fe2f7a7ef9094773a`.
- Author: Claude (claude.ai session, read-only git access). Delivered as a patch; Codex or the owner opens the PR.

## Change

| Surface | Before (main) | After |
| --- | --- | --- |
| Header sync status, phone | Clipped: "synced 40…" at 390px; "connected · first sync pending" never fits | The account identifier shortens first; the status keeps its whole text at 360 and 390px. First-sync text is now "first sync pending" |
| Open positions, phone (<480px) | Lots and Open price columns hidden | Each row has two lines: symbol and P&L first, then side, "Lots 0.20" and "Open price 2651.40" |
| Pending orders, phone | Lots hidden | "Buy limit · Lots 1.00", price kept |
| Recent trades, phone | Lots hidden | Lots kept, close time kept |
| 480–699px, tablet, desktop | — | Unchanged (Opened still hidden below 700px, as before) |
| Screen readers | Native table | Explicit `table/rowgroup/row/columnheader/cell` roles, so stacked rows keep their table semantics |

Files: `frontend/public/app.html` (CSS), `frontend/public/tali-matchtrader-dashboard.js` (table helper adds `data-l` and roles), `frontend/public/tali-matchtrader-api.js` (one header string), `frontend/src/mobileInformationIntegrity.test.js`, `scripts/qa/mobile_integrity_check.mjs`, `frontend/package.json` (test list).

## Evidence (local, Linux, Chrome 1xx headless, synthetic preview `npm run preview:dashboard`)

| Check | Result |
| --- | --- |
| `npm test` | 211/211 (main 207 + 4 new; the 4 new fail on main) |
| `npm run test:flow` | 118/118, 98/98, 106/106 |
| `preview/server.test.mjs`, `preview/qa-live.test.mjs` | 7/7 |
| `extension/*.test.mjs` (not touched) | 13/13 |
| `scripts/qa/mobile_integrity_check.mjs` in real Chromium at 360/390/834/1440px | **52/52**, including a mutation self-test (the old phone rule is detected), all 11 header status texts, accessibility-tree table roles, no horizontal overflow ([log](mobile_integrity_check.log)) |
| Combined with C2, and test-merged with #209, #217, #220 (stack top), #221, #223 | The only text conflict is the `package.json` test list (resolved by union). Unit tests pass on each merge; the flows and this check pass on C1+C2, +#209 and +#220 |

Screenshots (main vs this branch, same synthetic state `positions`): `header-390-*`, `trades-{390,834,1440}-*`, `dashboard-fold-{390,834,1440}-*`.

## Not tested / remaining

- Safari/WebKit, Firefox, real iOS/Android devices, Telegram WebView, VoiceOver/TalkBack (the AX tree was checked in Chromium only).
- Production `/app` and live accounts were not used. Exact-head hosted CI and an independent review are still needed.
- Pending orders on phones show the price without a label on line 1 (as the last column). Accepted for now; can be revisited in C3.
- Rollback: revert the commit. No data or API change.

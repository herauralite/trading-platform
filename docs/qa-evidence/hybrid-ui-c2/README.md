# C2 — Guardian surface and overall status (December 12, 2026)

Hybrid UI/UX evolution, Phase C2, approved by the founder (Guardian becomes the named surface; Challenge progress stays as a subsection). Presentation only: no backend, calculation, threshold, permission, alert or execution change.

- Branch `feat/c2-guardian-surface`, code head `516c7c2fd795ffd8e9e6ff16356b71ed4f319a23`, based on main `6d452476b6665560f38f581fe2f7a7ef9094773a`. Independent of C1 (they merge with only a `package.json` test-list conflict).
- Author: Claude (claude.ai session, read-only git access). Delivered as a patch.

## Change

- The dashboard block for API accounts is titled **Guardian** (h2). Next to the title is one overall status pill, and below it a status line (`role="status"`, only rewritten when its text changes). **Challenge progress** stays as an h3 subsection; accounts without a profit target see "Targets and limits". The legacy section heading becomes "Guardian · risk parameters"; the legacy alert logic is unchanged.
- `frontend/public/tali-guardian-state.js` is a pure reducer. It judges four things separately before choosing a state:
  - **connection**: connected, transport error, disconnected, paused, removed or never synced;
  - **freshness**;
  - **availability** of the two monitored rules (daily loss, overall drawdown);
  - **severity**: taken only from the server's own statuses `breached`, `limit_reached`, `near` and `within`.
- Guarantees, each covered by unit tests:
  - A measured critical rule stays **Critical · last known** when the data goes stale, the transport fails, or the account is disconnected, paused or removed. The data problem is reported as well, never instead.
  - When a caution and a sync or connection problem happen together, both are stated.
  - Unmeasured, unconfirmed, estimated and missing rules are never treated as within limits; no figure becomes zero.
  - **Within limits** appears only with current data, a working connection and both monitored rules measured as within. The words "all clear" and "protected" never appear.
  - A temporary transport failure ("Connection error"), a disconnection such as "Reconnect needed", "Paused", "Account removed" and "Waiting for first sync" are worded differently.
  - Last known figures stay visible but dimmed, with their age and the masked account, as the release-verification outage contract requires.
- The API limit-alert disclosure (`#apiAlertCapability`, #187) is unchanged word for word and stays visible. Condensing it waits for reconciliation with #223.
- Bridge: adds a read-only accessor `TaliMatchTrader.fetchFailedFor(accountKey)`.
- **Defect fixed in passing.** The dashboard and the Challenges page both used `id="challengeMeta"`. On main, opening Challenges with an API account wrote "Not available for API accounts yet" into the dashboard block header, and left the Challenges page stuck on "Loading...". Reproduced in the preview on main and fixed: the dashboard now uses `#guardianMeta`.

## Evidence (local, Linux, Chrome headless, synthetic preview)

| Check | Result |
| --- | --- |
| `npm test` | 218/218 (main 207 + 11 new: `src/guardianState.test.js`) |
| `npm run test:flow` | 118/118, 98/98, 106/106 |
| `preview/*.test.mjs`, `extension/*.test.mjs` | 7/7, 13/13 |
| `scripts/qa/guardian_status_check.mjs` (real Chromium) | **61/61** ([log](guardian_status_check.log)): 6 preview states → expected status, heading, explanation and the unchanged visible disclosure; **network-layer polling outage** (snapshot requests refused) keeps Caution as "Caution · last known" with account and age, figures still visible and dimmed, repeated failure stays last known, **recovery without reload** returns to "Caution"; outage on a healthy account shows "Connection error", never "Within limits"; injected disconnected, removed, never-synced and critical-while-disconnected cases; heading levels, status region and note in the accessibility tree; 390/834/1440px without overflow |
| Mutation: reducer ignores freshness | Same check: 6 failures (outage and disconnection cases), so the check is sensitive |
| Combined with C1; test-merged with #209, #217, #220, #221, #223 | Only the `package.json` test list conflicts. Unit tests pass on every merge. Flows, the C1 check and this check pass on C1+C2, +#209 and +#220 |

Screenshots: `guardian-{390,834}-*` (Caution), `guardian-within-390-*`, `guardian-unmeasured-390-*`, `guardian-outage-390-*` (after: last known, with age and account), `dashboard-fold-1440-*`.

## Not covered

- Rapid account switching and delayed-response isolation. The reducer reads only per-account accessors that are already isolated (#196/#199), and the preview has one account per state. A two-account switch test on the local live QA stack (#192) is the next technical check (Codex).
- Real provider disconnection (needs_reauth) and removal were injected, not produced by a broker.
- Legacy (extension) accounts keep their existing risk card and wording; the reducer does not run for them yet.
- Telegram `/status` does not use the reducer. Keeping web and Telegram wording in step is a separate PR.
- No production, Safari/WebKit or physical devices. Exact-head hosted CI and an independent review are still needed.
- Rollback: revert the commits. No data or API change.

# API account limit-alert disclosure (December 7, 2026)

Launch-week item P1-C. This is a disclosure-only change: the alert system is not expanded.

## Audit by surface (main a193f9e)

| Surface | Before | After this PR |
| --- | --- | --- |
| Dashboard alert card and API meters | Says "Limit alerts not available" and shows a capability note | Unchanged |
| Account setup (Match-Trader API token form) | **No mention of alerts** | Note: limit alerts are not available for API accounts, and when Telegram messages are sent |
| Notifications, Risk alerts tab, empty | **"No active risk alerts" for every account.** For an API account this reads as all clear | API account: "Limit alerts are not available for API accounts. Check daily loss and drawdown on the dashboard." Other accounts unchanged |
| Settings | No alert settings on main; Help (#210) makes no alert claim | Not applicable |
| Telegram | Sends "account connected" and "trade closed" only (`community_bot.account_pass`). Profile text "Automated trading alerts and account tools" | Unchanged. Wording is a founder decision (see the launch report) |
| Landing | Future tense: "We are building personal risk plans and Telegram warnings" | Unchanged |
| Terms draft §5 | States that API accounts get connected and closed messages only, and that no message never means within limits | Unchanged |
| Privacy | "deliver alerts", generic | Unchanged |

## Browser check (local, Chromium over CDP, synthetic fixture)

The fixture is #220's `journey_preview_server.mjs` (QA only), serving this branch. It runs a synthetic Match-Trader connect lifecycle; nothing external is contacted.

| Check | This branch | main (mutation) |
| --- | --- | --- |
| API form shows the note (`role="note"`, visible) | PASS | FAIL |
| Empty Risk alerts tab with `mtapi:7` active says alerts are not available | PASS | FAIL |
| Dashboard card still reads "Limit alerts not available" | PASS | PASS |
| Non-API empty state still reads "No active risk alerts" | PASS | PASS |

Unit tests: `src/apiAlertDisclosure.test.js` (3 tests). Full `npm test`: 161/161.

**Untested:** Safari/WebKit, Firefox, Telegram WebView, screen readers (the note is static text with `role="note"`).

**Rollback:** revert the commit. No data or API change.

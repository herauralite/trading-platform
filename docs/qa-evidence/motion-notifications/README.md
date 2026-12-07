# Notification drawer motion: evidence (2026-12-07)

This is the founder-approved notification drawer motion. The PR description names the exact SHA.

## What was run

| Check | Result |
|---|---|
| `npm test` (frontend) | 193/193, including 8 new tests in `src/notificationMotion.test.js` (mutation-checked: animating alert rows fails them) |
| Flow suites | 118 / 98 / 106 |
| `scripts/qa/motion_browser_check.mjs` (#217 foundation) | 54/54 on two consecutive runs; see "Flake" below |
| `scripts/qa/motion_check.mjs` | pass |
| `scripts/qa/motion_notifications_check.mjs` | 21/21, see `notifications-check.json` |

Everything ran in headless Chromium against the synthetic dashboard preview. The drawer's items are synthetic and set in the page:
- three risk alerts, one of each severity (critical, warning, info);
- two news events.

Nothing is fetched for them.

## The acceptance check

`notifications-check.json` records these results.

### Risk alerts

- Every risk alert, of every severity, is fully visible in the first frame and has no fade attached. This holds:
  - on open;
  - on a tab change;
  - when a critical alert arrives while the drawer is open. The new alert is first in the list and visible in the next frame.
- Ordering and read state are the app's. They are identical to the drawer with the feature's files blocked.
- The bell's accessible label is unchanged.

### Motion

- News rows enter.
- The rows that were unread keep their tint and dot, then settle after about 1.8 s.
- Nothing runs once the rows have settled.
- The tab indicator slides, turns red on Risk alerts and ends under the selected tab.
- `aria-pressed` stays the app's.

### Input

- Keyboard: Enter on a tab selects it.
- Phone:
  - the drawer follows the finger and returns below the app's own 60 px rule;
  - past 60 px, the app closes the drawer and it carries on from the finger to closed;
  - a drag inside a scrolled list scrolls the list and does not move the drawer.

### Reduced motion

- Nothing animates.
- The acknowledgement still shows, then clears as one change after the hold.

### Fallbacks

Three variants of blocked files: the feature JS, the runtime, or all four motion files. In each, the drawer opens with every row visible and no indicator.

### Layout shift

| When | Score |
|---|---|
| Load | 0 |
| After load | 0 |

Measured separately in the phone run.

## Defects found in the existing drawer, for their owners (not changed here)

1. **Tab pill (CSS specificity).** `.btn-reset{border:0;padding:0}` (app.html, line 445) comes after `.drawer-tab` (line 325) and overrides its padding and border. On `main` the tabs render as bare words: padding is `0px` with the feature blocked.
   - This PR restores the pill only while the motion feature is on (`.tmn-on .drawer-tab`).
   - The root fix (for example `.drawer-tab.btn-reset{…}`) belongs to the drawer owner. When it lands, the scoped rule becomes redundant and harmless.
2. **Drawer height changes with the tab.** The drawer is content-sized (`max-height: 82vh`), so its top edge moves when the list length changes. With the synthetic items, its height is 447 px on All and on Risk alerts, and 269 px on News. That is a 178 px jump on a desktop viewport.
   - Motion does not hide this.
   - A fixed or minimum height is a layout decision for the drawer owner.

## Flake (pre-existing, #217's harness)

On one run, `motion_browser_check` reported "showPage under reduced motion jumps to the top at once" as failing with `start: 759`.

- The test could not scroll to 3000 because the smooth scroll from the previous iteration was still running.
- The behaviour under test passed in that same run (`sync: 0`).
- Two reruns passed 54/54.

## Recordings and screenshots

**Recordings.** `before-desktop-drawer.webm` and `after-desktop-drawer.webm`. Each one opens the drawer, then selects Risk alerts, then News. Animations are frame-stepped and played back at real speed.

**Stills.** For each of `before` and `after`:
- `*-open-60ms.jpg`: in `after`, the alerts are already fully shown and the news rows are still entering;
- `*-open-acknowledged.jpg`;
- `*-alerts-tab-120ms.jpg`.

**Screenshots.** `{before,after}-{desktop,tablet,mobile}-drawer-open.png`, at 1280×800, 820×1180 and 390×844, all at 2×.

"Before" blocks `motion/notifications.*`. That is #217 without this PR.

## Not tested here

- Safari / WebKit, including iOS touch-drag behaviour;
- Firefox;
- Telegram WebView;
- physical phones;
- VoiceOver, TalkBack and NVDA;
- a real High Contrast display.

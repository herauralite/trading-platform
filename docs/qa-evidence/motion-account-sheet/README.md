# Account sheet motion: evidence (2026-12-07)

The account sheet uses the founder-approved **immediate-exit** variant. The full branch is checked at the commit that adds this file. The PR description names the exact SHA.

## What was run

| Check | Result |
|---|---|
| `npm test` (frontend) | 193/193, including 8 new tests in `src/accountSheetMotion.test.js` |
| Flow suites | 118 / 98 / 106 pass |
| `scripts/qa/motion_browser_check.mjs` (#217 foundation) | 54/54 |
| `scripts/qa/motion_check.mjs` | pass |
| `scripts/qa/motion_account_sheet_check.mjs` | 19/19 pass, see `account-sheet-check.json` |
| `scripts/qa/account_switch_cost.mjs`, 6 runs on each side | see `switch-cost.json` and the table below |

Everything ran in headless Chromium against the synthetic dashboard preview, which has two synthetic accounts. No real account, broker or backend was used.

## The acceptance check

`account-sheet-check.json` records these results:

**Switching**
- The switch finishes in the click task, and the sheet starts closing in that same task. There is no hold.
- The selected account, the header, `aria-current` and the check mark update immediately.
- Balances are the same before, during and after the glide. Nothing is tweened between accounts.
- Focus returns to the account button.

**Motion**
- Rows enter with a stagger.
- The ring travels between the rows while the sheet exits.
- Nothing is animating at rest.
- A re-render during the glide continues from the ring's current position.

**Input**
- Keyboard Enter switches accounts.
- A phone tap switches accounts.

**Reduced motion**
- Nothing animates, and the result is the same.

**Fallbacks.** Three variants of blocked feature files: the CSS, the JS, or both. In each, the sheet behaves as before.

## Cost of a switch (click task, ms)

| | Median | Runs |
|---|---|---|
| With the feature | 9.3 | 11.6 8.8 11.6 5.5 4.4 9.8 |
| Without (files blocked) | 11.1 | 12.2 10.5 12.7 9.9 11.6 8.8 |

The feature adds no measurable cost to the click.

The feature measures geometry in `switching()`, before `switchAccount()` rebuilds the dashboard. That keeps a forced layout out of the click.

## Long frames after a switch (for the dashboard owner)

Long animation frames of 54–276 ms appear after a switch **with and without** the feature. The prototype baseline showed the same pattern.

| What the frames contain | Measurement |
|---|---|
| Script | under 15 ms |
| Style and layout | under 5 ms |
| Main thread during a profiled 1.5 s window | about 97 % idle |
| App work in that window | about 50 ms |

The frames are most likely headless frame scheduling, not work. A physical device is needed to confirm that.

The top self-time function is `formatMoney` (`tali-matchtrader-api.js`). It builds a new `Intl.NumberFormat` on every call. Caching formatters per currency is a cheap, separate fix for the dashboard owner. It is not changed here, because the brief excludes financial-display code from motion work.

## Recordings and screenshots

**Recordings.** `before-desktop-switch.webm` and `after-desktop-switch.webm`. Both show opening the sheet and choosing the other account. Animations are frame-stepped and played back at real speed. Timers and main-thread stalls are not slowed, so they look shorter in the video than they are.

**Stills from the recordings.** For each of `before` and `after`:
- `*-sheet-settled.jpg`: the open sheet;
- `*-switch-start.jpg`: the click;
- `*-switch-120ms.jpg`: 120 ms after the click. The header already shows the new account, the sheet is exiting, and in `after` the ring has reached the new row.

**Screenshots.** `{before,after}-{desktop,tablet,mobile}-sheet-open.png`, at 1280×800, 820×1180 and 390×844, all at 2×.

The "before" variant blocks `motion/account-sheet.*`. It is the exact behaviour of #217 without this PR.

## Not tested here

- Safari / WebKit;
- Firefox;
- Telegram WebView (iOS and Android);
- physical phones and tablets;
- VoiceOver, TalkBack and NVDA;
- Windows High Contrast on a real display (forced colours were checked in CSS only).

Long frames need confirming on a real device before anyone treats them as fixed or as caused by this feature.

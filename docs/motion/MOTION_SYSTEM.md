# TaliTrade Motion System

The shared motion language for the TaliTrade web app. Implemented in `frontend/public/tali-motion.css` (tokens,
shared rules, reduced-motion contract) and `frontend/public/tali-motion.js` (`window.TaliMotion`). Tests:
`frontend/src/motionSystem.test.js`. Browser check: `scripts/qa/motion_check.mjs`.

## 1. Principles

Every animation must do at least one of these:
- communicate information;
- explain a state change;
- keep spatial continuity;
- acknowledge an action;
- reinforce identity.

If it does none, it goes.

Rules for financial data:
1. **Figures are never animated.** Numbers change at once. No count-ups, no tweening of balances, P&L or limits.
2. **Graphics never pass their figure.** Bars, rings and curves showing money or limits use the Guardian curve. Its control points stay within [0, 1], so it is monotone and can't overshoot.
3. **Motion only follows a confirmed change on the same account.** There is no motion on:
   - a first view;
   - an account switch;
   - an identical poll;
   - a stale, error or "last figures" state;
   - a hidden tab;
   - reduced motion.
4. **Never between accounts.** A switch cancels per-account motion and empties hidden graphics first.
5. **Never hide uncertainty.** Stale, delayed, breached and unavailable states appear at once and stay still. Motion never delays a warning.
6. **Markup holds the truth.** Every animated element already carries its true end state, so assistive technology, disabled scripts and reduced motion all see the correct value.

## 2. Tokens

| Token | Value | Use | Spec range |
|---|---|---|---|
| `--m-press` | 120 ms | tap/press feedback | 100–150 |
| `--m-nav` | 180 ms | tab/selection, account identity | 150–200 |
| `--m-menu` | 220 ms | dropdowns, popovers | 180–250 |
| `--m-sheet` / `--m-sheet-exit` | 300 / 240 ms | sheets, drawers | 250–350 |
| `--m-page` | 240 ms | page entrance | 200–300 |
| `--m-progress` | 450 ms (JS: 300–500 by distance) | bar/ring/curve fills | 300–500 |
| `--m-celebrate` | 900 ms | confirmed achievements only | 600–1200 |
| `--m-stagger` | 40 ms | step in a group entrance | n/a |

| Easing | Curve | Personality |
|---|---|---|
| `--m-ease-out` / `--m-ease-guardian` | `cubic-bezier(.2,.7,.25,1)` | **Guardian: precise, calm.** Decelerates and never overshoots. Used for all data graphics and status. |
| `--m-ease-discipline` | `cubic-bezier(.3,1.25,.5,1)` | **Discipline: encouraging, human.** A soft settle, for acknowledgements of routine steps. Never on data. |
| `--m-ease-intelligence` | `cubic-bezier(.65,0,.35,1)` | **Intelligence: fluid, analytical.** Symmetric in-out, for chart and insight reveals. |
| `--m-ease-in-out` | `cubic-bezier(.45,0,.25,1)` | General moves between two places |
| `--m-ease-exit` | `cubic-bezier(.4,0,1,1)` | Leaving: quick, out of the way |

The page's older `--spring` (overshoot 1.56) is kept only for hover lifts on chrome such as buttons and avatars.
It is never for data. New work uses the tokens above.

## 3. Runtime API (`window.TaliMotion`)

| Call | What it does |
|---|---|
| `play(key, el, keyframes, options)` | Web Animations with **one live animation per key**. A new call cancels the old one, so rapid switching can't leave stale motion running. Returns `null` under reduced motion or in a hidden tab. |
| `cancel(key)`, `cancelAll(prefix?)` | Stop immediately: the element shows its true end state. |
| `enter(elements, {stagger, duration, distance})` | Group entrance (opacity and translate only), 40 ms stagger. |
| `progress(el, {scope, key, value, rule, status, tone, critical, confirmed})` | The single entry point for motion on a progress bar. Set the bar's width first; this call may then move it from the previously shown figure. See **Progress rules** below. Returns whether it moved. |
| `meters(container, {scope, fresh, meters})` | For the challenge block: calls `progress()` for each meter from `challengeView()`, matched by the stable `data-meter-id` on its bar (never by position), using the meter's `motion` record (`rule`, `confirmed`, `critical`). Meters that disappeared are forgotten. |
| `forget(prefix?)` | Drops remembered readings (all, or keys starting with `prefix`, e.g. `'meter:'`), so the next reading is a first view. Called when the challenge block is not ready (loading, error, disabled, legacy account). |
| `accountSwap()` | Call on account switch. Forgets every remembered reading, cancels per-account motion, empties hidden legacy meters without a transition, and lets the header's account name arrive (180 ms). |
| `progressDuration(fraction)` | 300 ms for a small move, up to 500 ms for a full-width one. |
| `reduced()`, `cursorEnabled()`, `tokens` | Read current state. |

Automatic behaviour:
- `<html data-motion="full|reduced">` and the `tm-cursor` class follow the OS settings, including changes made while the page is open. Turning on reduced motion cancels anything running.
- `<html class="tm-hidden">` pauses CSS animations in a hidden tab, and script animations are cancelled.
- The analytics equity line (`#equityPath`) draws in (520 ms, Intelligence curve) only when its `d` changes and the page is visible.

### Progress rules (Guardian)

A bar moves only from one **confirmed, current, same-account** reading of the **same rule** to the next, inside
the same status. Everything else is drawn at its figure at once:

| Situation | Behaviour |
|---|---|
| First view, or the first reading after a switch, reload, or a non-ready block | drawn at once (never from zero) |
| Identical reading (poll) | nothing happens |
| Unconfirmed, estimated, stale/"balance delayed", last-known figures after an error, not live (legacy) | drawn at once, and the memory is dropped, so the **recovery** is also drawn at once |
| Legacy feed: freshness expired (timer), account missing from telemetry, stale feed, connection error, or one rule's reading absent | the affected memory is dropped **when it happens**, even if no bar is redrawn then; the next reading is a first view |
| Critical reading (breach, `tone: bad`, no room left) | drawn at once, never interpolated from a safer figure |
| Semantic status change, e.g. Caution ↔ Warning (both orange), within ↔ near | drawn at once: compared by **status**, not by colour |
| Rule change: another target or limit, mode, measurement, reset reference or daily period | drawn at once: it is a different meter, not progress |
| Legacy daily-loss meter without a period id from the feed (none sends one today) | always drawn at once: a reset can't be told from a change, and the period is never inferred |
| Different account (scope), including A → B → A before B renders | memory cleared; drawn at once |
| Reduced motion, hidden tab | drawn at once; a running move is cancelled to its end state when the setting changes |
| Interrupted move | the next move starts from where the bar visibly is |

Confirmation comes from the data model, not the view: `meterFromRow()` in `tali-matchtrader-api.js` sets
`motion.confirmed` only for `state: 'ok'` rows that are neither estimated nor stale; balance comparisons are never
confirmed. Legacy bars are confirmed only while the payout status is live for the active account and the
extension freshness window has not expired; `fetchStatus()` and the freshness timer call
`forgetLegacyMeters()` on every loss of confirmation. `status` is the semantic label from `getRiskStatus()` (legacy) or the
row's `status` (Match-Trader), so two statuses that share a colour never glide into each other. Bars have **no CSS transition** (`.bar-fill`, `.meter-bar>span`), so
reduced motion can't be defeated by a more specific transition rule; all bar motion goes through `progress()`.

## 4. Reduced motion contract

Under `prefers-reduced-motion: reduce`:
- every animation and transition collapses to 0.01 ms, so end states and `animationend` handlers still apply;
- nothing loops;
- smooth scrolling is off, in CSS and in script (`showPage()` passes `behavior:'auto'`);
- the custom cursor is replaced by the system cursor;
- `TaliMotion.play` does nothing.

State changes still happen; they just don't move. Each module may add its own stricter rules (setup, Challenges
and the landing page already do).

## 5. Performance rules

- Animate `transform` and `opacity`. Bar fills animate `width` inside a fixed-size track; that is a small, contained layout. A `scaleX` fill would distort the end cap.
- No perpetual loops for decoration. A loop must stop when its purpose ends (the cursor ring stops once it arrives) and pause in hidden tabs.
- No replay on polling: render only when the figures changed (the challenge block already compares HTML), and animate only differences.
- Cascade, timing and pointer behaviour: `node scripts/qa/motion_browser_check.mjs http://127.0.0.1:5199` (real Chromium, 54 checks).
- Check with `node scripts/qa/motion_check.mjs http://127.0.0.1:5199`. It fails on:
  - idle frame loops;
  - infinite idle animations;
  - a replaced system cursor on touch or with reduced motion;
  - page animation under reduced motion;
  - CLS ≥ 0.1;
  - a meter drawn past its figure.

## 6. Adding motion: checklist

1. Which purpose does it serve (section 1)? If none, don't add it.
2. Does it touch a figure or a limit? Use the Guardian curve, animate only a confirmed same-account change, and never the number itself.
3. Use the tokens; don't invent new durations.
4. Under reduced motion is the end state correct? Does a hidden tab stop it? Can it replay on a poll?
5. Does rapid repetition (switching, double taps) cancel the older animation?
6. Add a test next to `motionSystem.test.js`.

## 7. Cursor

The native cursor is the default. The page hides it only under `html.tm-cursor.tm-cursor-live`:
- `tm-cursor` is set by the module for a precise hover pointer with motion allowed and no forced colours;
- `tm-cursor-live` is set only while the branded cursor is actually drawn: after a real mouse move, until the pointer
  leaves the window, the window blurs, the tab hides, or the capability or reduced-motion setting changes.

So on first load, after leaving and after any setting change the native cursor is visible until the next move.

## 8. Rollback

There are two different operations.

**Disable the layer** (fast, one file): remove the two lines that load `tali-motion.css` and `tali-motion.js` in
`app.html`. Every hook is guarded (`if(window.TaliMotion)` / `typeof TaliMotion`). Measured in Chromium with the
files blocked (`motion_browser_check.mjs`):
- risk bars are still drawn at their figure at once: the page's own `.bar-fill` no longer transitions (the
  overshooting 1.4 s spring was removed from the base CSS after review). Payout and phase bars rendered from
  templates still carry an inline `1.2s` spring, but they are created fresh on each render, so it does not run;
- the reduced-motion contract, tokens, sheet/page timings and hidden-tab pause are gone;
- the native cursor is shown everywhere and the branded cursor is not drawn;
- what stays from this PR: instant base bars, the idle-free cursor code, `showPage()`'s reduced-motion scroll,
  the legacy lifecycle hooks, the `data-meter-id` hooks and the `motion` fields in `challengeView()`. None of them
  change figures.

Partial loads, measured: without the script, the native cursor and instant bars; without the stylesheet, the
native cursor until a real mouse move, then the branded cursor (mouse with motion allowed only), and instant bars.
Without the stylesheet the reduced-motion contract for other animations (page entrance, sheets) is gone.

**Revert the implementation**: revert this PR's commits (`git revert` of the merge or of each commit). That also
restores the overshooting bar spring, the original cursor code (system cursor hidden on every device, perpetual
frame loop), the floating dials and the hidden skeleton shimmer.

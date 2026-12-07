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
| `meters(container, {scope, fresh, selector})` | Call after re-rendering progress bars. It compares with the last render for the same `scope` (account) and moves only bars whose figure changed. Movement starts from the **visible** position if an earlier move was interrupted. |
| `accountSwap()` | Call on account switch. Cancels per-account motion, empties hidden legacy meters without a transition, and lets the header's account name arrive (180 ms). |
| `progressDuration(fraction)` | 300 ms for a small move, up to 500 ms for a full-width one. |
| `reduced()`, `cursorEnabled()`, `tokens` | Read current state. |

Automatic behaviour:
- `<html data-motion="full|reduced">` and the `tm-cursor` class follow the OS settings, including changes made while the page is open. Turning on reduced motion cancels anything running.
- `<html class="tm-hidden">` pauses CSS animations in a hidden tab, and script animations are cancelled.
- The analytics equity line (`#equityPath`) draws in (520 ms, Intelligence curve) only when its `d` changes and the page is visible.

## 4. Reduced motion contract

Under `prefers-reduced-motion: reduce`:
- every animation and transition collapses to 0.01 ms, so end states and `animationend` handlers still apply;
- nothing loops;
- smooth scrolling is off;
- the custom cursor is replaced by the system cursor;
- `TaliMotion.play` does nothing.

State changes still happen; they just don't move. Each module may add its own stricter rules (setup, Challenges
and the landing page already do).

## 5. Performance rules

- Animate `transform` and `opacity`. Bar fills animate `width` inside a fixed-size track; that is a small, contained layout. A `scaleX` fill would distort the end cap.
- No perpetual loops for decoration. A loop must stop when its purpose ends (the cursor ring stops once it arrives) and pause in hidden tabs.
- No replay on polling: render only when the figures changed (the challenge block already compares HTML), and animate only differences.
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

## 7. Rollback

Remove the two lines that load `tali-motion.css` and `tali-motion.js` in `app.html`. Every hook in the page is
guarded with `if(window.TaliMotion)`. The cursor code then keeps the custom cursor (`cursorOn()` returns true
without the module), as before. Alternatively, revert the PR commit.

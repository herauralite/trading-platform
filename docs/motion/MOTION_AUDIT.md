# Motion audit: TaliTrade web app and landing page (2026-12-06)

Stage A of the Motion & Craft initiative. Source inspected at main `a193f9e`, plus the open PRs that touch the
same files (#186, #199, #200, #202, #206–#210, #213). Measurements came from real Chromium on the synthetic local
preview (`npm run preview:dashboard`, scenario `positions`); see [the evidence](../qa-evidence/motion-2026-12/README.md).
No production page, account or credential was used.

**Reference material.** The companion article ("Making Your App Feel Alive With Animations", J. Kim, Oct 2026)
was read. It lists techniques (keyframes, springs, gestures, physics, SVG paths, layout transitions, Rive/Lottie,
rigs, flipbooks, particles, shaders), says when each fits, and recommends trying one interaction in the real app
before scaling up. It gives **no durations, spring constants or easing values**. The video page returned only
page chrome: no transcript, description or chapters were accessible. So the timings below come from the
initiative brief and from measurement, not from the video.

## 1. Where motion lives

| File | Constructs | Reduced motion before this work |
|---|---|---|
| `frontend/public/app.html` (served `/app`) | 7 `@keyframes`, ~51 transitions, 1 rAF loop, `--spring` (overshoot 1.56) and `--out` easings | **None** |
| `tali-account-setup.js` (setup sheet, target rings) | 4 keyframe sets (SVG "detect" and "import" scenes, ring halo, float), JS ring fill with a monotone Hermite curve | Yes (CSS and JS) |
| `tali-challenges.js` (Challenges, Pace) | 7 keyframe sets (Pace walk/bob/blink/nod/skip, win stamp, XP rise) | Yes |
| `landing.html` | Equity-curve draw and "settle" entrance | Yes (`no-preference` gate) |
| Discipline (#186, held) | Own styles; not audited for change: release-restricted | n/a |

`frontend/app.html` (outside `public/`) is a stale copy and is not served (Vercel rewrites `/app` to `public/app.html`).

## 2. Findings

Severity: **H** = misrepresents data or blocks a user group; **M** = measurable cost or inconsistency; **L** = polish.

| # | Finding | Sev | Status |
|---|---|---|---|
| A1 | Legacy risk meters (`.bar-fill`, `setBar`) transitioned for **1.4 s on an overshooting spring**. The track is `overflow:visible`, so a meter going 60 → 97 % drew to **100.6 % of its track, past the limit marker**, before settling at about 1.3 s. | H | Fixed: bars have no CSS transition at all (`transition:none!important` also beats the inline 1.2 s spring); motion only through `TaliMotion.progress` (Guardian curve, never past the figure, never into Critical). Review correction: the first fix kept a 450 ms `!important` transition that out-ranked the reduced-motion rule |
| A2 | On an account switch, the hidden legacy meters kept the previous account's width, so the next account's first reading slid **from the other account's figure**. | H | Fixed: `TaliMotion.accountSwap()` empties hidden meters without a transition |
| A3 | `app.html` ignored `prefers-reduced-motion` entirely: page entrance, sheets, ripple, shimmer, blinking dot, smooth scroll and the trailing cursor all kept moving. | H | Fixed: a global reduced-motion contract, live-updated |
| A4 | `*{cursor:none!important}` hid the **system cursor on every device**, including touch, reduced motion and forced colours. A drawn dot replaced it. | H | Fixed: the custom cursor only on `(hover:hover) and (pointer:fine)`, with motion allowed and no forced colours |
| A5 | The cursor ring ran `requestAnimationFrame` **forever**: about 55–60 callbacks a second at idle, on every device. | M | Fixed: the loop runs only while the ring catches up (0/s at idle); composited `transform` instead of `left/top` |
| A6 | Target and limit dials floated forever (`suFloat`): about 60 style recalculations a second at idle, on figures that should read as steady. | M | Fixed: removed. The change-only halo is kept |
| A7 | Skeletons kept shimmering after fading out (opacity 0, height 0), for the life of the page. Four were found on Analytics. | M | Fixed |
| A8 | Hover lifts (`translateY(-2px)`) stuck after a tap on touch devices. | L | Fixed: lifts only where hover exists |
| A9 | Inconsistent durations: sheets 380/400 ms, page 350 ms, bars 1.2/1.4 s. No shared tokens. | L | Fixed for app.html via `tali-motion.css` tokens |
| A10 | Hover rings were bound only to elements present at load; dashboard cards rendered later never got them. | L | Fixed: delegated `pointerover` |
| A11 | No press feedback on buttons, account rows, sheet close buttons or the bottom nav. | L | Added: 120 ms press scale |
| A12 | Match-Trader challenge meters already skip identical re-renders (no polling replay), but a genuine change **snapped** with no continuity. | L | Added: same-account changes glide from the visible value (300–500 ms) |
| A13 | Equity line updated with no transition; identical redraws were harmless. | L | Added: draw-in only when the data changes, on the visible page |
| A14 | Pace idle loops (bob, blink, steps) run continuously while Challenges is open. They pause in hidden tabs now, but not when scrolled out of view. | L | Deferred: `tali-challenges.js` is being edited by #200/#208 |
| A15 | `showPage()` always smooth-scrolls to the top (`behavior:'smooth'` ignores the CSS reduced-motion rule). | L | Fixed: `behavior:'auto'` under reduced motion. Merges cleanly with #206 and #207 (rehearsed) |
| A16 | Several inline styles still declare `transition:width 1.2s var(--spring)` (now overridden). | L | Deferred clean-up after the readiness PRs merge |

### Independent review corrections (HOLD at 60e2bd4)

| # | Finding | Fix | Evidence |
|---|---|---|---|
| R1 | `.bar-fill` kept a 450 ms `!important` transition whose specificity beat the universal reduced-motion rule | Bars have no CSS transition; script motion is refused under reduced motion and cancelled when the setting changes | `motion_browser_check.mjs`: computed `transition`, all-element scan, setting changed mid-move |
| R2 | Challenge meters were matched by position | Stable `data-meter-id`; missing, reordered and renamed meters never inherit another's width | `motionSystem.test.js` meters tests |
| R3 | Memory survived an account change or a non-ready block | Memory scoped to the account; cleared by `accountSwap()` and `forget('meter:')` | A → B → A in jsdom and Chromium |
| R4 | Estimated, unconfirmed or stale readings could animate | `motion.confirmed` from the model; legacy confirmed only while live and fresh | model tests, legacy page test, browser check |
| R5 | A breach could glide in from a safe figure | `critical` and status (tone) changes are drawn at once | jsdom + Chromium (95 % and 97 % appear in the same frame) |
| R6 | First-view legacy meters could fill from 0 | No memory → no motion | jsdom + Chromium |
| R7 | `showPage()` smooth scroll under reduced motion | see A15 | Chromium: `scrollY` 0 synchronously under reduced motion |
| R8 | Cursor fallback unverified | The page hides the system cursor only under `html.tm-cursor`; the drawn cursor needs the module and a real mouse move, hides when the pointer leaves | Chromium: script blocked, stylesheet blocked, both, touch, reduced motion, capability change, pointer leaving |
| R9 | Rollback conflated disabling and reverting | Separate sections, with measured disabled-layer behaviour | `MOTION_SYSTEM.md` §8 |

### Second independent review (HOLD at 8281548, comment 7482188468)

| # | Finding | Fix | Evidence |
|---|---|---|---|
| S1 | Legacy memory survived freshness expiry, missing telemetry and absent rule readings when no `setBar()` ran | `forgetLegacyMeters()` on timer expiry, not-live (stale or missing), connection error, and per rule when its reading is absent | jsdom: real `fetchStatus()` with synthetic `/extension/status` responses and the real freshness timer; mutation-checked per call |
| S2 | Status compared by CSS colour: Caution and Warning share orange, so 55 → 85 glided across a boundary | `status` (semantic) compared besides tone; legacy passes the `getRiskStatus()` label, Match-Trader the row status | 74 → 75, 75 → 74 drawn at once; 55 → 70 glides (jsdom and Chromium) |
| S3 | Legacy daily meter had no period identity | Uses a period id from the feed if present (`period_id`/`reset_at`); none is sent today, so the daily legacy meter is always drawn at once. Never inferred | jsdom |
| S4 | Native cursor hidden from load until the first move, and after leave/blur/re-enable | Hidden only under `tm-cursor.tm-cursor-live`; live cleared on leave, blur, hidden tab and setting changes | Chromium: 10 cursor lifecycle checks, plus every partial-load state before a move; mutation fails 6 |
| S5 | Base CSS kept the overshooting spring if the optional motion files fail | `.bar-fill` base transition removed in `app.html` | Chromium: all partial-load states draw at once |
| S6 | Load-time CLS acceptance | Recorded separately and not judged; a probe PASS is not a whole-page CLS verdict | `motion_check.mjs` `notJudged` |

**What was already good and stays as is:**
- The onboarding scenes in `tali-account-setup.js` play only for the real state. The "detect" scene appears in invite mode, after the account was detected, and a scene-identity guard prevents replays.
- The target rings travel monotonically, with no overshoot, and the number is never animated.
- Challenges celebrates only a server-confirmed correct answer, and moves focus to the result.
- The landing page's curve draw and entrance are gated on `prefers-reduced-motion: no-preference`.

## 3. Baseline vs. branch (real Chromium, synthetic data, `scripts/qa/motion_check.mjs`)

Full JSON: `docs/qa-evidence/motion-2026-12/motion-check-*.json`. Earlier repeat runs gave similar ranges.

| Measure (positions scenario) | main `a193f9e` | motion branch |
|---|---|---|
| Idle rAF callbacks / s (all four modes) | 54–60 | **0** |
| Idle style recalculations / 5 s (motion allowed) | 277–305 | **1** |
| Idle main-thread task time / 5 s, warm mobile runs | 190–200 ms | 16–18 ms |
| Style recalculations over 6 navigations, reduced motion | 175–242 | 25–28 |
| Page entrance under reduced motion | 350 ms | instant |
| System cursor on touch / reduced motion | hidden | shown |
| Meter 60 → 97 %: peak drawn / settled | **100.6 % / ~1.35 s** | **97 %, drawn at once** (97 % is Critical: never interpolated) |
| Confirmed same-status move, Caution 55 → 70 % (real `setBar()` path) | n/a | peak 70 %, 330 ms Guardian curve |
| Layout shift after load (judged) | 0–0.0004 | 0–0.002 |
| Layout shift during load (reported, **not judged**) | masked by the page fade | up to 0.18 under reduced motion, timing-dependent; same with the motion layer blocked. Open with the dashboard layout owner |
| Rules failed by the check | 12 | 0 |

Cold-start runs (the first view after Chromium launches) vary by a few hundred ms of task time on both sides. Only
same-mode warm runs are compared above. The single CLS reading of 0.031 (well under 0.1) did not reproduce in
three later runs.

## 4. Accessibility gaps (motion-related)

- Reduced motion: closed for `app.html` (A3). Landing, setup and Challenges already handled it.
- Cursor: closed (A4). The system cursor now remains for touch, keyboard users with reduced motion, and forced colours.
- Focus: motion never moves focus. Press feedback is transform-only and doesn't change the focus outline.
- **Not tested here:** real screen readers (NVDA is not installed; Narrator was limited earlier), iOS Safari,
  Telegram WebView and physical low-end devices. Chromium device emulation is not a substitute.

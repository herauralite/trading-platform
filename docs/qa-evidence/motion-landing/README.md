# Landing motion: Cinematic hero + Connected Ecosystem (evidence)

Approved direction (founder, Dec 7 2026): **Cinematic + Connected Ecosystem hybrid**. This branch is based on `main`
and is independent of the Motion System foundation (#217): the landing page does not load the app runtime.

## What changed

| File | Change |
|---|---|
| `frontend/public/landing.html` | The Earth's frame loop now runs only while the canvas is on screen, the tab is visible and motion is allowed; otherwise it holds its current still frame. A static `<figure class="eco">` is added inside the existing "How it works" intro. Two asset tags (`/motion/landing.css`, `/motion/landing.js`, deferred). No copy, navigation, CTA or brand change. |
| `frontend/public/motion/landing.css` | Hero light layer, pointer depth (CSS variables), one-time headline sweep, scroll depth for later sections only where `animation-timeline: view()` exists, the figure's styles, reduced-motion and forced-colours rules. |
| `frontend/public/motion/landing.js` | Hero entrance, single headline sweep, mouse-only pointer depth (rAF-throttled), and the figure's one-time reveal + two-pass data flow. Does nothing unless landing.css applied (`--tl-ready`). |
| `frontend/src/landingMotion.test.js` | 7 unit tests (in `npm test`). |
| `scripts/qa/motion_landing_check.mjs` | Chromium acceptance check against `main`'s landing page (22 checks). |

## Results (head of this PR)

* `node scripts/qa/motion_landing_check.mjs` → **31/31** ([landing-check.json](landing-check.json)); 22 original checks plus 9 for reduced motion switched on mid-way (below).
* `npm test` → 165/165. `npm run test:flow` → 118/118, 98/98, 106/106. `vite build` copies only `motion/landing.{css,js}` into `dist/motion`.

| Measure | main | this branch |
|---|---|---|
| Earth frames / s on screen | 57 | 57 |
| Earth frames / s scrolled away | 54–57 (never stops) | **0**, resumes at 56–57 on return |
| Earth frames in a hidden tab | — | **0** |
| Reduced motion | Earth keeps rendering | one still frame, then **0** frames; no entrance, sweep, parallax or flow |
| Animations running after the entrance (besides the Earth) | 0 | 0 |
| Load-time CLS (check run) | 0.0027–0.0033 | **0** |
| Post-load CLS (scroll through the page, wait for the figure to finish; desktop 1440×900 and phone 390×844) | 0 | **0** |

Load-time and post-load layout shift are measured separately (post-load starts 2.5 s after `load`, input-driven
shifts excluded). Every new animation uses opacity, transform, stroke-dashoffset, background-position or SMIL motion,
none of which moves layout. The figure is in the markup at its final size, so it reserves its space with or without
the script.

## Reduced motion switched on mid-way (independent HOLD, 2026-12-07)

The review asked for these fixes:
- cancel active WAAPI animations;
- stop the SMIL flow;
- cancel a pending pointer frame and reset depth;
- keep a complete static final state;
- test toggles during the entrance, the sweep and the flow, including re-entry.

**Fix.** `landing.js` now keeps every WAAPI animation it starts and listens for `prefers-reduced-motion` changes. Switching reduced motion on does the following:
- every running animation is cancelled, so each element returns to its final CSS state;
- the headline sweep class is removed;
- a pending pointer frame is cancelled and `--px/--py` are reset to 0;
- the data flow ends for good, and the SVG timeline is paused. `flow()` also refuses to unpause under reduced motion.

Switching it off again does not replay anything that was cut short. It only lets what has not happened yet run: the figure's first appearance and pointer depth. The Earth loop in `landing.html` already followed the change, and a check now proves it.

**Second defect, found by the new checks.** A pass that ends early keeps its last sampled SMIL opacity when the timeline is paused in the same task. One packet (opacity 0.46) stayed visible once reduced motion was off again. An early or normal stop now adds `.tl-done`, which hides the packets by CSS.

**Checks (section 5 of the script).** State is captured inside the `change` event itself, right after `landing.js`'s own listener has run. This proves the cancellation happens together with the preference change. The browser's delivery delay is reported separately: 68 ms during a busy load.

| Toggle point | Result |
|---|---|
| Hero entrance (10 animations running) | all stop, final state |
| Headline sweep | cancelled, plain blue |
| Pointer depth with a frame pending | rest (0, 0), stage transform none |
| Figure reveal (11 running) | complete at once; flow never starts (re-checked 2 s later) |
| Mid-flow | packets gone, SMIL time frozen |
| Off again after mid-flow | no replay, still complete |
| On → off before the figure is seen | plays once, normally |
| Earth | 0 frames under reduced motion, resumes after |
| Hidden tab mid-flow | figure time frozen; finishes and stops when visible |

**Mutation checks.**
- With `reduceNow()` disabled, the 6 mid-way checks fail (25/31).
- Without `.tl-done`, the "off again" check fails (30/31).

**Asset fallbacks.** With `landing.js` blocked, or with `landing.css` blocked, the figure is complete and still, and nothing is added (unchanged checks). The figure's caption still says "Illustrative" and names only Match-Trader.

## The Connected Ecosystem figure

* Three **illustrative** Match-Trader accounts (Evaluation $100K, Funded $50K, Evaluation $25K) feeding one workspace
  (Balances, Open positions, Trade history, Challenge progress). The caption says: "Illustrative accounts and sizes,
  not real accounts. Match-Trader is the platform TaliTrade connects today." No other platform or broker is named,
  and no figure is animated between values.
* `role="img"` with an `aria-label`; packets are `aria-hidden`; no focus stop is added (focus order identical to main).
* Plays once, the first time it is 35 % visible: cards arrive, paths draw, workspace reveals, then data flows for two
  passes and stops (ended in the figure's own SMIL time, so pausing off screen or in a hidden tab never cuts a pass
  short or leaves a packet visible). Paused while off screen or hidden. Nothing loops at rest.
* Reduced motion, landing.js blocked, or landing.css blocked: the figure is shown complete and still, with no stray
  light layer (checked).

## Files

* Before/after recordings (1280×800, slowed 10×: load → hero entrance → scroll to "How it works" → flow):
  `before-desktop-hero-and-ecosystem.webm`, `after-desktop-hero-and-ecosystem.webm`; stills `*-entrance-500ms.jpg`,
  `*-hero-settled.jpg`, `*-ecosystem-1200ms.jpg`, `*-ecosystem-flowing.jpg`.
* Screenshots at 2×: `{before,after}-{desktop,tablet,mobile}-{hero,how-it-works}.png` (1440×900, 820×1180, 390×844).

## Failure and recovery

| Failure | Behaviour |
|---|---|
| landing.js fails to load | Page identical to main plus the static, complete figure. |
| landing.css fails to load | Script returns at once (no `--tl-ready`); figure is unstyled SVG but complete; no light layer. |
| No IntersectionObserver | Earth renders as on main (always); figure stays complete and still. |
| No SMIL (`beginElementAt` throws) | Flow is skipped; figure stays complete and still. |
| No `animation-timeline` | No scroll depth; sections appear as on main. |

## Rollback

Revert this PR's merge commit. The landing page then returns to main's exact markup; there are no data, API, auth or
backend changes, and no other page loads these assets.

## Not tested (unavailable here)

Safari / WebKit, Firefox, Telegram in-app WebView, physical phones and tablets, and screen readers (VoiceOver,
NVDA, TalkBack). All results are from Chromium (CDP, chromium-1255) with emulated viewports, reduced motion and
touch. Firefox has no `animation-timeline` by default, so scroll depth is off there by design; SMIL is supported by
Safari and Firefox but was not exercised.

# Motion evidence, December 2026

Synthetic data only: the local dashboard preview (`frontend/preview`) on loopback. No production page, account,
credential or personal data is shown. Chromium build `chromium-1255`, headless, run on 2026-12-07.

**Measured on:**
- the second review-correction commit `e927714`. The evidence commit that follows it changes no app code;
- `main` at `a193f9e`;
- integration rehearsals of `e927714`, built locally and never pushed:
  - with #206–#213 at the PR heads `12f1a80`, `8938815`, `19409fc`, `430c80b`, `0cc1e1b`, `4295778`, `91627e6` and `62702df`;
  - with #199 `452f378` together with #202 `c13f69f`.

| File | What it shows |
|---|---|
| `motion-browser-check.json` | `scripts/qa/motion_browser_check.mjs`: **54/54**. See the check list below the table |
| `motion-check-main-a193f9e.json` | `scripts/qa/motion_check.mjs` against main: **12 rule failures** (idle frame loop, infinite float, cursor hidden on touch and under reduced motion, page animation under reduced motion, meter drawn to 100.62 % for a 97 % figure) |
| `motion-check-motion-branch.json` | The same check on the branch: every motion rule passes. Load-time layout shift is recorded under `notJudged` (0.143 in this run's desktop reduced-motion pass; see below) |
| `meter-before-then-after.webm` | First main: a synthetic meter on the page's `.bar-fill` styles, 60 → 97 %, runs into the limit marker. Then the branch: the page's **real legacy card driven through `setBar()`**:<br>- Caution 55 → 70 % glides;<br>- Caution 70 % → Warning 75 % (same orange) is shown at once;<br>- Warning → Caution 55 % is shown at once;<br>- 55 → 97 % (Critical) is shown at once |
| `meter-before-peak-100.6pct.jpg` | main at its peak: the fill reaches the limit marker |
| `meter-after-glide-70pct.jpg`, `meter-after-boundary-75pct.jpg`, `meter-after-breach-97pct.jpg` | The branch after the glide, at the status boundary (its first frame), and at the breach (its first frame) |
| `meter-after-real-path.json` | Sampled widths for the branch recording:<br>- glide: first frame 55, peak 70;<br>- boundary: first frame 75;<br>- breach: first frame 97 |
| `dashboard-{desktop,mobile}-{before,after}.png` | Dashboard at 1280×800 and 390×844: layout and content unchanged by the motion layer |

What `motion_browser_check.mjs` covers:
- **cascade:** no bar transition; under reduced motion no element transitions or animates;
- **legacy meters, real `setBar()`:**
  - first view, identical poll;
  - same-status glide without overshoot;
  - Caution ↔ Warning at once;
  - critical and a deeper breach at once;
  - stale, recovery, limit change, A→B→A;
- **reduced motion:** turned on mid-move; also `showPage()` scroll under both settings;
- **cursor lifecycle:**
  - initial load before any move;
  - after a move, leaving the window, re-entry, window blur;
  - capability → touch and back, before a move;
  - reduced motion on and off, before a move;
- **partial loads:** the script, the stylesheet or both blocked, across mouse, reduced motion and touch. The native cursor shows before any move, nothing loops at idle, and meters are drawn at once.

The polling lifecycle is tested in `frontend/src/motionSystem.test.js` (jsdom). The real `fetchStatus()` runs with synthetic `/extension/status` responses and the real freshness timer, covering:
- freshness expiry with no poll in between;
- the account missing from telemetry;
- a stale feed;
- a network error;
- one rule's reading absent;
- daily period identity.

Each new safeguard was mutation-checked.

**Load-time layout shift (open, not a motion regression).**
- Under reduced motion the dashboard can shift by up to 0.18 in the first ~200 ms, as the API panels resolve (`dashLayout`, `mtApiPanel`, `apiAlertCapability`).
- The shift is timing-dependent: 0 to 0.18 across repeated runs.
- It is just as large with the motion layer blocked; with motion allowed the page fade hides it.
- `motion_check.mjs` judges only shift after load. **A PASS is not a whole-page CLS verdict.**
- Raised with the dashboard layout owner on #205. The fix (reserving the panels' space) is out of scope for #217.

Reproduce:

```
cd frontend && npm run preview:dashboard          # http://127.0.0.1:5199
node scripts/qa/motion_browser_check.mjs http://127.0.0.1:5199 docs/qa-evidence/motion-2026-12/motion-browser-check.json
node scripts/qa/motion_check.mjs http://127.0.0.1:5199 motion-branch docs/qa-evidence/motion-2026-12
cd frontend && node --test src/motionSystem.test.js
```

Every harness is labelled "Synthetic harness" on screen. None is part of the product.

## 2026-12-07: first-run `showPage` reduced-motion flake, fixed in the harness

- **Symptom.** On a cold first run, "showPage under reduced motion jumps to the top at once" failed with `start: 759`. Its behaviour assertion (`sync: 0`) passed in the same run; reruns passed.
- **Root cause (harness, not product).** Section 4 runs the motion-allowed iteration first. That iteration starts a smooth scroll to the top and returns after two frames. The reduced-motion iteration then began while that smooth scroll was still running, and the running scroll overtook the precondition `scrollTo(3000, instant)`. The race showed even on passing runs: they started at `2985`, not `3000`. The old precondition (`start >= 2000`) hid it, unless the page was slow enough to drift below 2000.
- **Fix.** Each iteration waits until `scrollY` is unchanged for 5 frames before and after the precondition scroll. The motion-allowed iteration also waits for the smooth scroll to finish, and a new check asserts it **arrives at the top** (`end: 0`). The precondition is now exact (`start === 3000`), and the reduced-motion check additionally requires `twoFrames === 0`.
- **Assertion strength.** It is raised, not lowered: there are 55 checks instead of 54, and no retry was added and no failure is skipped.
- **Mutation check.** With all three waits removed, the harness now fails deterministically: `start: 2992 ≠ 3000`, and the smooth scroll is caught mid-flight at `end: 2998`. The old harness passed that same state.
- **Runs** against a fresh `frontend/preview/server.mjs`:
  - one cold first run after a server start: 55/55 (`browser-check-cold-start.json`);
  - five consecutive warm runs: 55/55 each;
  - `motion_check.mjs`: PASS;
  - `npm test`: 185/185.
- **No app code changed.**

### Follow-up: cold-load readiness (same day)

- **Symptom.** While the stacked PRs were synchronised, a second cold-start weakness appeared in this harness. On a freshly started server, `open()` waited a fixed 4.5 s, so the harness setup could run before the legacy card (`#rb1`) existed. The run then crashed with 0 checks.
- **Fix.** `open()` now waits for the app itself: the page has loaded, `setBar`, `showPage` and `#rb1` exist, both preview accounts are hydrated and an account is active. It then waits 1.5 s for the first render to settle. If the app is not ready within 20 s, the run fails loudly.
- **Results.** One cold run, started immediately after the server came up: 55/55 (`browser-check-cold-start.json` refreshed). Three warm runs: 55/55 each.

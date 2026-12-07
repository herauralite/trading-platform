# Motion evidence, December 2026

Synthetic data only: the local dashboard preview (`frontend/preview`) on loopback. No production page, account,
credential or personal data is shown. Chromium build `chromium-1255`, headless, 2026-12-06.

**Measured on:**
- the review-correction commit `89434fc`; the evidence commit that follows changes no app code;
- `main` at `a193f9e`;
- integration rehearsals of `89434fc`, built locally and never pushed:
  - with #206–#213 at the PR heads `12f1a80`, `8938815`, `19409fc`, `430c80b`, `0cc1e1b`, `4295778`, `91627e6` and `62702df`;
  - with #199 at `452f378`.

| File | What it shows |
|---|---|
| `motion-browser-check.json` | `scripts/qa/motion_browser_check.mjs`: **36/36**. Checks:<br>- **cascade:** no bar transition; under reduced motion no element transitions or animates;<br>- **legacy meters, real `setBar()` with Web Animations:** first view, identical poll, a confirmed move (no overshoot), critical and deeper breach shown at once, status change, stale, recovery, limit change, A→B→A;<br>- **reduced motion:** turning it on mid-move;<br>- **`showPage()` scroll:** both settings;<br>- **cursor:** pointer leaving the window, capability change, the script, the stylesheet or both failing to load |
| `motion-check-main-a193f9e.json` | `scripts/qa/motion_check.mjs` against main: **12 rule failures**: idle frame loop, infinite float, cursor hidden on touch and under reduced motion, page animation under reduced motion, meter drawn to 100.62 % for a 97 % figure |
| `motion-check-motion-branch.json` | The same check on the branch: all rules pass |
| `meter-before-then-after.webm` | First main: a synthetic meter using the page's `.bar-fill` styles, 60 → 97 %, runs into the limit marker, about 1.35 s. Then the branch: the page's **real legacy card driven through `setBar()`**:<br>- a confirmed 55 → 85 % glides and stops at 85 %;<br>- a confirmed 55 → 97 % (Critical) is shown at once |
| `meter-before-peak-100.6pct.jpg` | main at its peak: the fill reaches the limit marker |
| `meter-after-glide-85pct.jpg`, `meter-after-breach-97pct.jpg` | The branch after the glide (Warning, 85 %) and after the breach (Critical, 97 %, first frame) |
| `meter-after-real-path.json` | Sampled widths for the branch recording. Glide peak 85 %; breach first frame 97 % |
| `dashboard-{desktop,mobile}-{before,after}.png` | Dashboard at 1280×800 and 390×844: layout and content unchanged by the motion layer |

Results that are not in the files:
- Disabling the layer (both files blocked) brings back the page's own spring transition. A move to 60 % peaks at **63.9 %** (see `MOTION_SYSTEM.md` §7).
- **Layout shift while loading.** Under reduced motion the dashboard can shift by up to 0.17 in the first ~200 ms, as the API panels resolve (`dashLayout`, `mtApiPanel`, `apiAlertCapability`):
  - The shift is timing-dependent: 0 to 0.18 across six runs.
  - It is just as large with the motion layer blocked, so it is not caused by motion. With motion allowed, the page fade covers it.
  - `motion_check.mjs` now reports load-time shift separately and judges only shift after load. The fix belongs to the dashboard layout (reserve the panels' space) and is out of scope here.

Reproduce:

```
cd frontend && npm run preview:dashboard          # http://127.0.0.1:5199
node scripts/qa/motion_browser_check.mjs http://127.0.0.1:5199 docs/qa-evidence/motion-2026-12/motion-browser-check.json
node scripts/qa/motion_check.mjs http://127.0.0.1:5199 motion-branch docs/qa-evidence/motion-2026-12
```

Every harness is labelled "Synthetic harness" on screen. None is part of the product.

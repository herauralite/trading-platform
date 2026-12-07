# Motion evidence, December 2026

Synthetic data only: the local dashboard preview (`frontend/preview`, scenario `positions`) on loopback. No
production page, account, credential or personal data is shown. Chromium build `chromium-1255`, headless, run on
2026-12-06.

| File | What it shows |
|---|---|
| `motion-check-main-a193f9e.json` | `scripts/qa/motion_check.mjs` against main: 12 rule failures (idle frame loop, infinite float, cursor hidden on touch/reduced motion, page animation under reduced motion, meter drawn to 100.57 % for a 97 % figure) |
| `motion-check-motion-branch.json` | The same check on the motion branch: all rules pass |
| `meter-60-to-97-before-then-after.webm` | A synthetic meter built from the page's own `.bar-fill` styles moving from 60 % to 97 %: main first (runs into the limit marker, ~1.35 s), then the branch (stops at 97 %, ~0.36 s) |
| `meter-before-peak-100.6pct.jpg` | main at its peak: the fill reaches the limit marker |
| `meter-after-moving.jpg`, `meter-after-settled-97pct.jpg` | branch mid-move and settled, short of the marker |
| `dashboard-{desktop,mobile}-{before,after}.png` | Dashboard at 1280×800 and 390×844: layout and content unchanged by the motion layer |

Reproduce:

```
cd frontend && npm run preview:dashboard          # http://127.0.0.1:5199
node scripts/qa/motion_check.mjs http://127.0.0.1:5199 local docs/qa-evidence/motion-2026-12
```

The meter harness is labelled "Synthetic harness" on screen. It is not part of the product.

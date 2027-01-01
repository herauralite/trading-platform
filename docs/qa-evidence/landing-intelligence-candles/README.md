# Landing Intelligence chart — visual refinement

Owner request, 2026-12-31 (Pacific). Base main: `2ebc901dd44654357899b2a0dd798850a1ea0a4e`.
Scope: landing Intelligence illustration only. The chart is fictional, not a live market feed. Both layouts share the same 32 OHLC bars and illustrative volumes; loss and next-entry marks follow the same candles. Existing claims, copy and reflection remain unchanged.

- Crisp square candle bodies, thin contrasting wicks, a quiet price lattice and an aligned volume strip.
- Candles fill from their opening value toward their fixed OHLC geometry as the existing scroll playhead advances. Reversing scroll deterministically unwinds the reveal. The existing scanning accent is softened at both edges and remains bounded to the plot. No new frame loop, dependencies, data source or animation controller changes.
- Both native-size completed PNG fallbacks are refreshed from the same renderer. They retain transparency and original dimensions.

## Verification

- Local `node --test frontend/src/landingSceneMotion.test.cjs`: **3/3 PASS**. The existing controller test checks 30/60/120 Hz across desktop/tablet/mobile, 200 randomized reversals in each combination, inertia, visibility, reduced motion, resize, and DPR alignment. New geometry coverage checks 32 candles, corresponding wicks/volumes, shared directions, ordered reveal, marker alignment, deterministic seeks, and PNG dimensions. A separate regression checks the soft scan edges in both scroll directions and both layouts.
- Isolated native Canvas rendering: **PASS** — visually inspected desktop 800×610 and mobile 420×475 at completion; six sampled progress values per layout produced byte-identical PNGs on reverse seeking. The native raster fallback uses a local sans-serif font. This is not browser- or device-level acceptance.
- Branch preview at predecessor `95d6bd4`: desktop Chrome browser smoke **PASS** for completed chart, reverse to partial reveal and forward to complete; checked the published preview, not production. Scan-light refinement followed the smoke. Physical iPad Safari, browser reduced-motion acceptance, and hosted exact-head CI remain **PENDING**. The shell environment lacked a working Chromium executable and full frontend dependencies.

## Rollback and release

Revert this scoped change if necessary. No changes to the app, backend, auth, trading, production configuration or feature flags. Existing release decisions and hold gates remain unchanged; no merge or deployment authorized.

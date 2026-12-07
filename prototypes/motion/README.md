# Motion prototypes (isolated, not part of the product)

Four creative prototypes for the TaliTrade Motion & Craft initiative. Each one sits **on top of the real, unmodified
pages** (`frontend/public/app.html`, `landing.html`) and is loaded only when a page is opened with `?proto=<name>`
on the local prototype server. Nothing here is imported by the app, built into the site or deployed. The existing
UI stays the official baseline; open any page without `?proto=` to see it.

| Prototype | Branch | Open |
|---|---|---|
| P1 Account switching | `proto/motion-account-sheet` | `/app?proto=account-sheet&preview=accounts` (`&exit=hold` for the held variant) |
| P2 Notifications | `proto/motion-notifications` | `/app?proto=notifications&preview=alerts` |
| P3 Onboarding journey | `proto/motion-onboarding` | `/app?proto=onboarding&preview=journey` |
| P4 Landing concepts | `proto/motion-landing` | `/landing?proto=landing&concept=precision` · `ecosystem` · `cinematic` |

## Run

```
node prototypes/motion/serve.mjs                  # http://127.0.0.1:5400/ (PROTO_PORT to change)
node prototypes/motion/<name>/check.mjs           # checks + recordings -> prototypes/motion/<name>/evidence/
```

Node 22+ only, no dependencies. The checks use the Chromium and ffmpeg that Playwright installs
(`%LOCALAPPDATA%\ms-playwright`; override with `PROTO_CHROME` / `PROTO_FFMPEG`).

## Data and safety

- **Synthetic only.** The server listens on 127.0.0.1 and answers the app's API from the local preview fixtures
  (`frontend/preview/fixtures.mjs`) plus three prototype scenarios (`accounts`, `alerts`, `journey`). No broker,
  Telegram or production API is contacted, and every page carries a "PROTOTYPE · synthetic data" badge.
- **No product code is changed.** Each prototype wraps existing page functions (`switchAccount`, `renderDrawer`,
  `setManualSyncState`, ...) to observe them and add motion after they run. It never replaces their logic, delays
  their effect or calls the API itself. The single exception is landing-only and is described in `serve.mjs`: the
  hero Earth's frame loop is given one extra pause condition, so a concept can stop it.
- **Financial figures are never tweened.** The prototypes never animate a balance between two values, and they
  never interpolate between accounts. The landing figures are illustrative and are labelled as such.
- **Reduced motion** shows the same states at once, with no motion.

## Tooling (`tools/`)

- `cdp.mjs`: a minimal DevTools-protocol driver plus probes for:
  - frame-loop requests attributed by call stack;
  - long animation frames;
  - layout shift attributed to a region;
  - running animations.

  It also includes the recorder.
- **The recorder:** headless screencast drops compositor-only frames. So, except on the landing and onboarding
  (real time), recordings slow every page animation to 1/10 and take screenshots back to back, then play the result
  at real speed. Under that time-scaling, timers and main-thread stalls look 10× shorter than they are. Their real
  durations are in each `check.json`.
- `common.mjs`: clean starts (storage cleared, scenario reset) and the results file.

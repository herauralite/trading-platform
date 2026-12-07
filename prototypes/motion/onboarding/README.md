# P3 · Onboarding: connection journey (prototype)

Open: `node prototypes/motion/serve.mjs`, then `http://127.0.0.1:5400/app?proto=onboarding&preview=journey`.

Then:
1. Choose **Connect account**.
2. Paste any token of 20 or more characters.
3. To see a refusal, put `decline` anywhere in the token.

The synthetic server answers the connect, sync, snapshot, history-import and setup calls as the real API shapes
them, with realistic delays. No broker is contacted.

## What it adds

A five-station rail, "Connecting your account", drawn in SVG:

**Verify → Connected → First sync → History → Setup**

- **Where it sits:** inside the open add-account or setup sheet, above the form. On the dashboard it becomes a small
  strip under the header.
- **Spinners:** a station spins only while that step is in progress.
- **Done and failed:** a done station fills and draws its check. A failed station turns red with an ✕.
- **Status line:** one line, `role="status"` and `aria-live="polite"`, says the same thing in words.
- **Hide:** dismisses the rail.

## Every station follows a real application state

The rail only observes. It wraps the page's existing functions and reads a cloned copy of the responses the page
already receives. It never calls the API, never decides an outcome and never moves ahead of the app.

| Station | Source of truth |
|---|---|
| Verify | `renderAddAccountFlow`: `addAcctFlowState.loading`, then `.error` |
| Connected | `TaliMatchTrader.submitToken` resolving with no error *and* the new `mtapi:` account present in `ACCOUNTS` |
| First sync | `setManualSyncState`: the app's own queued, running, completed, partial or failed label |
| History | the snapshot's `history.coverage_status` and the history-import `closed_trades` count and state |
| Setup | the setup sheet's own "step i of n" (the ring fills by step index) and a saved `account-setup` (version ≥ 1) |

A refused token stops the rail at Verify in red. Nothing after it moves, and no account is added. The status line
says "Not connected. The reason is shown in the form." and does not repeat the form's own alert.

## Evidence (`evidence/`)

`check.mjs` passed **15/15** on the last run.

**How it was checked:** a sampler reads the rail and the app state every 100 ms. Separately, the check reads the
server's own sync, snapshot and import records from Node, so the page never sees those reads. It asserts that:
- the sync station always equals the app's own sync label;
- sync is never shown completed before the server completed it;
- history is never shown imported before coverage is complete;
- the import count shown is the server's own count;
- after a refusal no spinner keeps running, and a retry succeeds only once the app has activated the account;
- under reduced motion the states change in place, with no spin or draw.

**Recordings** are real time, not frame-stepped, because every step waits on the server:
- `onboarding-desktop.webm` (18 s);
- `onboarding-desktop-refused.webm` (5 s);
- `onboarding-mobile.webm` (18 s).

**Stills:** `still-{desktop,mobile}-{ok|refused}-{verifying,connected,sync,later}.jpg`.

**Performance:**
- Spinners are CSS animations on two SVG strokes, and run only while a step is in progress.
- The rail requests no animation frames. Nothing runs once the journey completes or fails.
- Two observer loops were found and fixed during the build. Each could re-trigger itself and freeze the page at
  setup step 1. Both observers now ignore their own writes, and `paint()` writes only what changed.

## Decisions made without founder guidance

- **Where the rail lives:** docked inside the open sheet, and a strip on the dashboard. A floating panel covered
  the setup dialog.
- **Setup:** the station counts the setup sheet's steps. It does not wait for every optional step.
- **History:** "empty" and "limited" coverage both count as done, since the import has finished either way.

## Not covered

- **Real broker connections:** every response is synthetic.
- **Timing:** real timings vary. The rail follows the state, so slower answers simply hold a station longer.
- **Devices and browsers:** tested only in headless Chromium, at 1280×800 and at 390×844 with touch emulation. Not
  tested on real devices, in Safari or in Firefox.
- **Screen readers:** not tested with a real one. Only the live region's text was checked.

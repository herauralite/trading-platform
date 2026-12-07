# P1 · Account switching (prototype)

Open: `node prototypes/motion/serve.mjs`, then `http://127.0.0.1:5400/app?proto=account-sheet&preview=accounts`.
For the held variant, add `&exit=hold`. The synthetic data has four preview accounts.

## What it adds to the existing account sheet

- **Rows enter with a short stagger** when the sheet opens. Each row takes 260 ms, 38 ms apart.
- **One selection ring for the list.** It glides from the previous account's row to the chosen one (280 ms). It
  survives a re-render in the middle of the glide, such as a balance update, and carries on from where it is.
- **The check mark is drawn** on the chosen row, not swapped in.
- **Press feedback:** the row gives slightly (scale .985) under a finger or pointer.

## What it keeps exactly as today

- **The switch itself.** `switchAccount()` runs first and in full, in the same task as the click:
  - the active account;
  - the header identity;
  - the data reset and refetch;
  - focus returning to the account button.

  The prototype only mirrors the result in the closing sheet.
- **Balances.** Each row only ever shows its own account's cached figure. Nothing is tweened between accounts.
- **Keyboard and screen readers.** The row's real button, `aria-current` and focus order are unchanged.
- **Reduced motion.** No stagger, no glide, no draw and no hold. The ring is placed at once.

## Decision for the founder: how the sheet leaves

| Variant | Behaviour | Trade-off |
|---|---|---|
| default | The sheet starts closing in the click task, as today. The glide plays during its exit. | Fastest. On a slow device most of the glide is hidden by the exit. |
| `exit=hold` | The switch is still immediate, and the sheet stays 220 ms so the selection is seen, then closes. The hold runs on the animation clock, so it starts once the app's own switch frame has painted. | The selection reads clearly. The sheet is on screen ~0.2 s longer, and taps are ignored during the hold. Escape or ✕ closes at once. |

## Evidence (`evidence/`)

`check.mjs` passed **17/17** on the last run. `check.json` has every value. The checks cover:
- the switch's immediacy (in the click task, about 10 ms);
- the glide sampled between rows (on the main thread, which the app's own switch rendering can block for most of the glide, so the count of samples between rows varies from run to run);
- per-row balance constancy;
- focus and keyboard;
- both exit variants;
- reduced motion;
- idle loops.

Recordings (frame-stepped, see the workbench README):
- `account-sheet-desktop-hold.webm`;
- `account-sheet-desktop-default.webm`;
- `account-sheet-mobile-hold.webm`.

Stills `still-desktop-switch-*.jpg` are taken 0–500 ms after a click.

**Performance:**
- The prototype's own main-thread work is 20.6 ms in total on the last run, worst single call 4.2 ms. That includes layout it forces
  early, which the frame would do anyway.
- It requests no animation frames.
- Long animation frames come from the app's own switch rendering. The unmodified page measured long frames from
  76 to 1,136 ms for the same switch across runs (133 to 742 ms on the last). Those are an existing cost that the dashboard team owns.

## Not covered

- Real devices: tested only in headless Chromium on Windows, at 1280×800 and at 390×844 with touch emulation.
  Not tested in Safari, Firefox or on a physical phone.
- Screen readers: not tested with a real one (attributes checked only).

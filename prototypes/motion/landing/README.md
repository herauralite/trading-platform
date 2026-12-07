# P4 · Landing concepts (prototype)

Open: `node prototypes/motion/serve.mjs`, then one of:
- `http://127.0.0.1:5400/landing?proto=landing&concept=precision`
- `http://127.0.0.1:5400/landing?proto=landing&concept=ecosystem`
- `http://127.0.0.1:5400/landing?proto=landing&concept=cinematic`

`/landing` with no `proto` is today's page, untouched.

**What every concept keeps:** today's copy, layout, sections, brand and calls to action. The check asserts that
the copy is identical, the focus order unchanged and no layout shift beyond today's page. Only the hero figure and
how the page arrives change.

## The three concepts

| Concept | Hero figure | Motion character |
|---|---|---|
| **A. Precision** | An illustrative account panel in SVG: three limit meters (daily loss 42 %, overall drawdown 31 %, profit target 64 %) and a balance line. | Restrained. The grid, meters and line draw once, in order, and the copy steps in. Each meter is drawn to its figure and never past it. Then nothing moves. |
| **B. Connected Ecosystem** | Three Match-Trader account cards wired into one "TaliTrade workspace". | The cards slide in and the wires draw. Small packets then travel the wires (SMIL) and workspace rows pulse softly. This is the only concept with a loop. |
| **C. Cinematic** | Today's Earth, kept. | A light layer and a scale-in for the stage. The copy enters with more depth, and a single sweep crosses the blue headline word. Pointer parallax works on a mouse only. Depth changes as you scroll (`animation-timeline: view()`, where supported). |

Every figure is illustrative and labelled so on the page. A reads "Illustrative figures. Not a real account." B
reads "Illustrative accounts and sizes. Match-Trader is the platform TaliTrade connects today." No figure is
animated between two values. A's meters draw from empty to their own figure.

**Why not generic SaaS motion:** there are no floating blobs, no counters ticking up and no cards bouncing on scroll.
Each motion shows something the product does:
- **A:** limits measured exactly;
- **B:** accounts arriving in one place;
- **C:** the existing brand image given presence.

## Loops and reduced motion

| | Today (main) | A | B | C |
|---|---|---|---|---|
| On screen | Earth canvas, about 57 frames/s | nothing after the entrance | SMIL packets and CSS pulses; no frame loop | Earth, as today |
| Scrolled away | **Earth keeps running** | nothing | paused | Earth held |
| Reduced motion | **Earth keeps running** | final state, at once | final state, no packets | one still Earth frame |

To make A, B and C able to stop the Earth, `serve.mjs` patches one line of the page's loop: `window.__orbitHold`
becomes an extra pause condition. That is the only change the prototypes make to an existing page script. The check
reads the served script to confirm the patch applied.

## Found on main (not caused by the prototype)

- **The hero Earth never stops.**
  - **What runs:** `landing.html` repaints the canvas every frame while the tab is visible, about 57 frames/s.
  - **When it keeps running:** with the hero scrolled out of view, and with `prefers-reduced-motion: reduce`.
  - **Measured:** the same frame rate in all three cases, at 1280×800 and at 390×844.
  - **The fix:** an IntersectionObserver and a reduced-motion condition on its `schedule()`, two lines, for the
    landing owner. This matters more on phones, where it costs battery the whole time the page is open.

## Evidence (`evidence/`)

`check.mjs`: **60/60** on the last run (desktop and mobile).
- Per concept: identical copy, layout shift no greater than main's, unchanged focus order, the illustrative label,
  the loop expectations, loops stopping off-screen and resuming, and reduced motion.
- A only: meters that end exactly at 42 / 31 / 64 %.

**Recordings:** real time, `landing-{main,precision,ecosystem,cinematic}-{desktop,mobile}.webm`. Each covers the
entrance, a few seconds at rest, then a scroll down. The cinematic desktop recording adds a mouse sweep for the
parallax.

**Stills:** `still-<concept>-<viewport>-{entrance-500ms,settled}.jpg`.

## Decisions made without founder guidance

- **The figure each concept uses:** A replaces the Earth with an illustrative account panel. B replaces it with
  three illustrative Match-Trader accounts. C keeps the Earth. If the Earth is the approved layout's centrepiece,
  only C keeps it.
- **The illustrative values:** the figures in A and the account sizes in B are invented. None comes from a real
  account.
- **B's platform wording:** B names only Match-Trader, because that is the one platform TaliTrade connects today.
  It shows no other broker or prop-firm brand.

## Not covered

- **Browsers:** tested only in headless Chromium. Safari and Firefox were not tested. `animation-timeline: view()`
  is Chromium-only today, so elsewhere C's scroll depth simply doesn't happen.
- **Devices:** not tested on real ones. Mobile was emulated at 390×844 with touch.
- **Screen readers:** each figure has a single `role="img"` label. It was not tested with a real screen reader.
- **Load cost:** not measured on a slow network. The concepts add about 14 KB of uncompressed script and style (all three together), and
  no images.

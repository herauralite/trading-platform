# P2 · Notifications (prototype)

Open: `node prototypes/motion/serve.mjs`, then `http://127.0.0.1:5400/app?proto=notifications&preview=alerts`. The
synthetic account has two warnings, one info alert and four upcoming news events. To add a critical alert while the
drawer is open, send `POST /__proto/alert` (the next status poll, or `fetchStatus()`, shows it).

## What it adds to the existing drawer

- **A tab indicator** that slides between All, Risk alerts and News. It stretches toward the new tab, then settles.
  It turns red on Risk alerts, as the tab does today. It's painted with a clip, so there's no layout work.
- **News rows settle in** on open and on a tab change: 240 ms, 32 ms apart, at most seven staggered.
- **Acknowledgement:** today the drawer marks everything read the instant it opens, so you never see what was new.
  Here, rows that were unread when you looked keep their tint and dot for 1.2 s, then fade (0.6 s). Tapping a row
  fades it at once. The read state itself is unchanged.
- **Drag to dismiss** (touch): the drawer follows the finger and the backdrop lightens. Let go and it returns or
  closes from where it is, using the app's own 60 px threshold.

## What it never does

- **Animate a risk alert.** Rows of any level (critical, warning, info) are fully visible in the first frame on open,
  on every tab change, and when one arrives while the drawer is open. A live critical alert was measured at full
  opacity, unanimated and at the top of the list in the same render.
- Change ordering, read state, the bell or what the drawer contains.
- Move anything under reduced motion. The acknowledgement then changes once, without a fade.

## Found on main (not caused by the prototype)

- **The drawer tabs have lost their pill shape.** `app.html` declares `.btn-reset{border:0;padding:0}` (line 445)
  after `.drawer-tab` (line 325), so the tabs render as bare words. It was introduced when the tabs became buttons
  in `4d56583`. The prototype restores the intended padding inside its own CSS only, because the indicator needs it.
  Fixing it on main is a one-line selector change, for the dashboard owner.
- **The drawer's top jumps on a tab change.** The drawer is anchored to the bottom, so a shorter list moves its
  header. A scripted run measured the same layout shift on main (0.151) as with the prototype (0.144). Reserving the
  drawer's height would fix it. That is out of scope here.

## Evidence (`evidence/`)

`check.mjs` passed **21/21** on the last run. Recordings (frame-stepped): `notifications-desktop.webm` and
`notifications-mobile.webm` (the mobile one adds a partial drag that returns, and a drag that closes). Stills:
`still-{desktop,mobile}-{open-60ms,open-acknowledged,open-settled,tab-100ms}.jpg`.

**Performance:**
- The prototype's own main-thread work is 12.9 ms in total on the last run, worst call 2.5 ms.
- It requests no animation frames. Nothing runs in the drawer at rest.
- The page behind it still runs main's skeleton shimmer and cursor loops, which #217 removes.

## Not covered

- Real devices and browsers other than headless Chromium. Touch was emulated, not tested on a physical phone.
- Screen readers: not tested with a real one.

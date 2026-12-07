# Motion & Craft: prioritised implementation inventory

Status at 2026-12-06. Guardian stabilisation and release acceptance remain the roadmap priority. Motion work
must never delay them, change financial calculations or touch authentication. "Shipped in PR" means it is part of
the motion-foundation draft PR (not merged, not deployed).

## Priority order

| P | Item | Pillar | Purpose | Status |
|---|---|---|---|---|
| 1 | Reduced-motion contract for `/app`, live-updated | All | Accessibility | **Shipped in PR** |
| 2 | Limit meters never draw past their figure; 300–500 ms by distance, no overshoot, never into Critical | Guardian | Honest information | **Shipped in PR** |
| 3 | No cross-account slide on switch; header names the new account (180 ms) | Guardian | Continuity, isolation | **Shipped in PR** |
| 4 | System cursor restored for touch, reduced motion and forced colours; no idle frame loop | All | Accessibility, battery | **Shipped in PR** |
| 5 | Stop invisible and decorative loops (hidden skeleton shimmer, floating dials); pause in hidden tabs | Guardian | Battery, calm | **Shipped in PR** |
| 6 | Motion tokens; page entrance 240 ms; sheets 300/240 ms; press feedback 120 ms; no sticky hover on touch | All | Consistency, feedback | **Shipped in PR** |
| 7 | Meters (legacy and Match-Trader) glide only between confirmed, current, same-account readings of the same rule and status; critical readings appear at once | Guardian | Explain a change | **Shipped in PR** |
| 8 | Equity line draws in when its data changes (not on identical redraws) | Intelligence | Explain a change | **Shipped in PR** |
| 9 | `showPage()` honours reduced motion for its scroll-to-top | All | Accessibility | **Shipped in PR** (review correction; rehearsed against #206/#207) |
| 10 | Fold the overridden inline `1.2s var(--spring)` bar transitions and old sheet durations into the tokens | All | Maintainability | Next, after the readiness PRs merge |
| 11 | Account sheet: selected-row indicator glides between rows; a list entrance staggered at 40 ms | Guardian | Continuity | Next. Needs a two-account preview scenario first |
| 12 | Notification drawer and tabs: an indicator that slides between tabs; new items enter once (never on re-poll) | Guardian | Continuity | Next. #206 touches the drawer |
| 13 | Challenges answer feedback: a calm "not quite" shake-free state; correct-answer stamp on the Discipline curve; Pace idle loops only while in view | Discipline | Feedback | **Blocked** by #200/#208 editing `tali-challenges.js`; no scoring or XP changes |
| 14 | Onboarding: progress through the real steps (provider → details → connecting → retrieving → rules → workspace), each tied to an actual state | Guardian | Explain the process | Design ready. The existing scenes already play only for real states. Needs a review of `tali-account-setup.js` ownership |
| 15 | Landing: coordinated hero, aggregation story (several sources → one dashboard), labelled illustrative data | Brand | Explain the product | **Stage D:** isolated prototype only, then review. No copy or claim changes |
| 16 | Pace as a state-driven character | Discipline | Identity | **Stage E:** documentation only ([proposal](PACE_CHARACTER_PROPOSAL.md)). Discipline is release-restricted |
| 17 | Shaders and particles | Intelligence / Discipline | Identity | Deferred. No current moment justifies them. A restrained particle burst could fit a confirmed course completion later |

## Decisions made without explicit guidance (for review)

1. **The floating target/limit dials (`suFloat`) were stopped.** A constantly moving limit reads as unsteady, and the loop cost about 60 style recalculations a second. Rollback: delete one CSS line.
2. **The custom cursor is kept for desktop mouse users only.** Touch, reduced motion and forced colours get the system cursor. The brand dot and ring are unchanged where they remain.
3. **First views and account switches do not animate meters.** Only same-account changes do. The setup sheet's rings keep their existing first-view fill, because they explain a setup step.
4. **Equity curve segments stay straight.** A smoothed curve would draw invented values between closed trades, so "smooth curve rendering" was declined for data lines.
5. **No new dependencies.** CSS, SVG and the Web Animations API cover everything shipped. GSAP, Motion, Lottie and Rive were not needed; Rive is evaluated only in the Pace proposal.
6. **A status change is drawn at once.** When a reading crosses into another semantic status (Safe → Caution, Caution ↔ Warning, anything → Critical), the bar does not glide, even when the colour stays the same. Gliding is kept for changes within one status.
7. **The daily period is part of a meter's identity.** The legacy feed sends no period today, so its daily meter is always drawn at once (no inference from figures or clocks). For Match-Trader, a new reset reference or reset time means a new daily meter, so the first reading after a reset is drawn at once, never glided down from yesterday's figure.
8. **The branded cursor needs the motion script.** If it fails to load, the system cursor is used everywhere (the old page hid it on every device).
   The native cursor stays visible until the branded one is actually drawn (first mouse move).
   **Instant risk bars are the base page behaviour** (one CSS declaration in `app.html`), so a failed optional asset never brings back the overshooting spring.
9. **Overrides instead of edits.** `tali-motion.css` loads after the page's styles, so eight open readiness PRs that edit the same `<style>` block don't conflict. Item 10 consolidates later. One exception after review: the page's `*{cursor:none}` rule is scoped to `html.tm-cursor` (one line; rehearsed against the readiness PRs).

## Verification limits

- **Browser regression checks:** `scripts/qa/motion_browser_check.mjs` (36 checks, real cascade and Web Animations). It drives the page's own `setBar()` with its own freshness variables inside the synthetic preview; the hidden legacy card is made measurable by the harness.
- **Verified:** Chromium only, headless and desktop-pane, with device emulation (390, 1280 and 480 px) and emulated reduced motion and touch.
- **Not verified:**
  - iOS Safari, Android Chrome, Telegram WebView and physical low-end devices;
  - real screen readers;
  - 60 fps on a physical device.

  Frame cost was measured as idle and navigation work, not as on-device fps.
- Before/after recordings: one WebM of the meter (`docs/qa-evidence/motion-2026-12/`). Dashboard screenshots at mobile and desktop show the layout is unchanged.

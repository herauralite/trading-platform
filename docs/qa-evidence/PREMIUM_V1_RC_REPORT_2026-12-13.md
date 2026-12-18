# Premium V1 — integrated release candidate (Claude, technical lead) — 2026-12-13

Isolated/loopback verification only. Nothing pushed, merged, deployed or activated by Claude. Production: **HOLD**.
Discipline and public release: **NO-GO**. Historical Neon revocation: **INCONCLUSIVE**.

## 1. Proposed integration tree

| | |
|---|---|
| Branch (proposed) | `integration/premium-v1-rc` |
| Head | `282533a0b0f02543ba9170735d507c029ef267db` |
| Tree | `252681f3da8d24dc069b69b279d76b026d45324d` |
| Base | main `6d452476b6665560f38f581fe2f7a7ef9094773a` |
| Delivery | `premium-v1-rc.bundle` (only Claude's 7 commits; needs the six refs below). Verified on a clean clone → same head and tree. |

```
git fetch origin main pull/223/head pull/232/head pull/233/head pull/235/head pull/237/head
git fetch premium-v1-rc.bundle integration/premium-v1-rc:integration/premium-v1-rc
git rev-parse integration/premium-v1-rc integration/premium-v1-rc^{tree}   # 282533a…  252681f…
```

Commit order on main: merge #237 → #223 → #232 → #233 → #235, then `3464ebd` (reduced motion) and `282533a` (#209 hit-area port).
The only merge conflicts were `frontend/package.json` test lists, resolved as unions (39 → 41 test files with the two new
ones; none dropped). `app.html` merged automatically.

## 2. Dependency disposition

| PR | Head | Disposition |
|---|---|---|
| #235 Premium V1 | `736600b` | **Merged unchanged.** `tali-premium.css` and `tali-premium-public.css` byte-identical to #235. |
| #237 test clock | `c8f986a` | **Merged unchanged** (Codex PASS; hosted CI 4/4). Only backend change in the candidate. |
| #223 API alert disclosure | `3e02594` | **Merged unchanged.** Add Account note + truthful empty Alerts text for API accounts. |
| #232 C1 | `e765627` | **Merged unchanged.** Phone rows stack (lots/prices kept), header keeps sync status whole, switcher inert/focus-trapped/Escape, focus restored by action. |
| #233 C2 | `3c90941` | **Merged unchanged.** Guardian overall status from server rule statuses; context reset on switch/removal. |
| #209 accessibility | `430c80b` (base 36 commits behind main) | **Partially ported, not merged.** Imported: rules-sheet back 36→44px (0 changed pixels). Not imported: close/sheet/challenge/history targets (Premium already 44px; #209's sheet rule would shrink to 32px); all colour-token changes (visible) → design review §6. `contrastTargets.test.js` not imported (asserts those tokens). |
| Reduced motion | new `3464ebd` | Script-driven motion now honours `prefers-reduced-motion` (cursor ring, page scroll). Default motion unchanged. |
| #186 Discipline | — | Not included (stays unmerged). |
| #238 QA tooling | `1392701` + `ac64f79` | Separate PR; not part of the release tree. |

Premium's CSS already contained rules for C1/C2 markup (`.tb-acct-id`, `.tb-status`, `.guardian-summary`, `td.opt::before`) that #235's own HTML
lacked: integrating C1/C2 activates approved Premium rules rather than adding styling.

## 3. Verification on the candidate (exact tree `252681f`)

| Suite | Result |
|---|---|
| Frontend `npm test` | **250/250** (main 210; +C1, C2, #223, Premium, reduced-motion, hit-target tests) |
| `test:flow` (matchtrader / account-setup / dashboard-redesign) | **118/118, 98/98, 106/106** |
| C1 `mobile_integrity_check.mjs` | **74/74** |
| C2 `guardian_status_check.mjs` | **61/61** |
| Premium `premium_browser_check.mjs` | **53/53** |
| `polling_recovery_check.mjs` | **7/7** |
| Real backend (qa_live_stack, TLS PostgreSQL): cross-check probe — 4 identities × 360/390/834/1180/1440, real sign-in, console, requests, overflow, Premium applied, per-account Balance/Equity = API, no cross-account/user data | **146/146** |
| `a11y_check.mjs` owner / ordinary | **6/6, 6/6** |
| `payout_transition_check.mjs` (Guardian live → stale → new value, no reload) | **6/6** |
| Backend | Tree identical to #237 (hosted CI 4/4; local 760 passed, 6 env skips) |
| Mutation checks | Reduced-motion fixes each caught when reverted |
| Page scripts | All parse; no migrations, infra, dependency or `vercel.json` changes |

Earlier isolated results on #235 alone (API acceptance 6/6, auth probes 15/15, extension 7/7) remain valid: backend unchanged.

## 4. Visual preservation

- Premium assets byte-identical to #235. Every other style rule added vs #235 is listed in the commit diff: C1 header/phone-row rules,
  C2 Guardian spacing (3 rules), #209 rules-sheet back.
- Side-by-side screenshots #235 vs candidate, same synthetic data, 390/834/1440: dashboard, switcher, Add Account, alerts, Guardian
  (unconfirmed, challenge). Differences are confined to approved functional content: Guardian heading/pill/summary and "Challenge progress"
  subheading (C2), the #223 note, stacked phone rows (C1). Everything else is the same Premium styling, shifted down by the Guardian lines.

## 5. Release gates

| Gate | Status |
|---|---|
| Hosted CI on exact candidate head | **PENDING** — needs push (ChatGPT) |
| Independent review of the candidate and #238 correction | **PENDING** — Codex |
| Design review of §6 items | **PENDING** — ChatGPT + founder (not blocking the unchanged-styling candidate unless the founder decides so) |
| Real Telegram Mini App sign-in | **PENDING** — founder device |
| Screen-reader speech (Narrator/VoiceOver, ~10 min) | **PENDING** — person |
| Live sync recovery S1–S5 on a designated account | **PENDING** — founder authorization + read-only token |
| Founder merge approval | **PENDING** |
| Production | **HOLD** |

## 6. For separate design review (visible; not changed)

Measured on the rendered candidate under Premium (computed colours over composited backgrounds, WCAG 2.2 AA):

| Element | Now | Needs | #209's proposal |
|---|---|---|---|
| Switcher avatar number (white on blue) | 2.57:1 | 4.5 | dark text `#0b1620` |
| "Remove account" (red, 10px) | 4.14:1 | 4.5 | `--red:#f28b8b` |
| Guardian action links ("Add reset time"…) | 4.32:1 | 4.5 | — |
| Active bottom-nav label (desktop) | 4.49:1 | 4.5 | — |
| Alerts drawer tabs | 22px tall, first 18px wide | 24×24 minimum (2.5.8) | `min-height:36px` (visible change) |

## 7. Recovery and rollback

- Frontend-only runtime change; backend change is a test file. No migration, no data change, no new env var, no dependency change.
- Before promotion: record the current production deployment (aliases on `6d45247`) as the rollback target.
- Rollback: re-promote that deployment in Vercel (instant alias swap); then revert the merge on main so the next deploy matches.
  Railway needs no action (runtime identical); PostgreSQL untouched.
- Post-deploy checks (read-only, authorized identity): sign-in, account switch, Guardian status, one sync cycle, alerts disclosure, console clean.

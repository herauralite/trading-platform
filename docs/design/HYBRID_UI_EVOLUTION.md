# Hybrid UI/UX evolution — Phase A/B findings and C1/C2 drafts

Date: 2026-12-12 · Author: Claude (claude.ai session, design lead for this initiative) · Status: **C1 implemented in draft #232 and C2 in draft #233. HOLD pending independent re-review and explicit founder merge approval.**

Founder-directed initiative: evolve the existing TaliTrade interface (GUI → adaptive → generative/conversational/multimodal later) without a redesign. This document records the Phase A baseline and Phase B design validation. It does not authorise any merge, deployment or feature activation.

**Founder directive · UI expansion paused.** The [Visual Identity Preservation gate](VISUAL_IDENTITY_PRESERVATION.md) governs this document and supersedes contrary proposal language. Improve navigation, responsiveness, organization, verified state and interaction without changing the established appearance or voice. Founder visual acceptance precedes separate merge authorization.

## Permanent direction · 13 December

Use the [original founder-supplied proposal](TaliTrade_Original_Hybrid_UI_Proposal.md) for structure and interaction. The authenticated founder-approved application governs appearance and voice. The proposal is preserved verbatim as historical input. Its feature, schedule and release suggestions convey no authorization. C1 and C2 lay the foundation. Future design can rethink navigation, layout, information hierarchy, responsive and unified account experiences, adaptive interactions, motion and generative assembly of native components. Keep the existing aesthetic throughout. D1 remains blocked.

## 1. Baseline

| Item | Observed |
| --- | --- |
| main | `6d452476b6665560f38f581fe2f7a7ef9094773a` (merge of #230, 2026-12-11 10:22 PT) |
| Served `/app` | `frontend/public/app.html` (5,561 lines, static) + `tali-*.js` modules; React `src/` holds tests and secondary flows |
| Design tokens | `--bg #17212b`, `--s1..s3`, `--blue #2aabee`, Inter + JetBrains Mono, 12px cards, pill badges (see project design-system doc). Separate accessibility proposal #209 changes contrast tokens (`--red #f28b8b`, `--t3 #93aec2`, dark text on blue); the archival prototype uses those. Exclude them from the hybrid baseline pending separate review. |
| Open UI-touching PRs (refs not merged into main) | #206 product readiness, #208 calm copy, #209 contrast/touch targets, #210 help & settings, #217–#221 motion system, #222/#223 API caching/alert disclosure, #186 Discipline (held), #200 Challenges reward clarity, #216 private leaderboard |
| Release decision | Unchanged: production Discipline and public launch NO-GO; Neon revocation INCONCLUSIVE |

Not done in this session, with reasons:
- **Production `/app` inspection**: no authorised browser session was available to this session; the founder's laptop bridge was offline. All "before" captures come from the repository's own synthetic preview (`npm run preview:dashboard`, scenarios `positions`, `empty`, `unconfirmed`, `rules-error`, `no-setup`) at 1440×900, 834×1112 and 390×844. They show the code on main, not necessarily the deployed build.
- **Open PR list via GitHub API**: anonymous API and web fetch were rate-limited; PR state was inferred from `refs/pull/*/head` not contained in main. Confirm before coordinating.
- **No push**: this session has read-only git access. Branch content is supplied as a patch.

## 2. Audit findings (synthetic preview, main `6d45247`)

1. **No single risk answer.** Guardian appears only as "Challenge progress": three cards with separate pills. There is no overall state and no named Guardian surface.
2. **Order ignores urgency.** Profit is always first, even when the daily-loss rule says "Close to limit".
3. **Freshness truncated on mobile.** Header reads "synced 40…" at 390px — the one signal that says figures are current.
4. **Desktop space.** Bottom navigation spans 1440px with three items; Analytics is a ~580px column (≈60% of width empty); dashboard first screen is half setup answers.
5. **Tablet squeeze.** Three Guardian cards at 834px wrap "$359.75 / left" and labels onto 3–4 lines.
6. **Mobile drops data.** Open positions lose Lots and Open price; pending orders lose Lots.
7. **No multi-account overview.** Status of other accounts requires switching one at a time.
8. **Possible inconsistency.** Profile shows "Trading Rules: Not set up" while the dashboard shows configured rules for the same synthetic account. Verify in production before treating as a defect.
9. **Error-state styling.** Challenges sync failure renders an unstyled browser button and shows "Loading…" and "Connect an account" beside it for a connected account (preview; verify in production).
10. **Disclosure weight.** The required "Limit alerts: not available" text is 4 lines on mobile on every view; it should stay visible but shorter.

What already satisfies the mission and must be kept: honest Unconfirmed / Not measured / Not set up states, stale "Waiting for a fresh account update" handling (#196/#199), API alert disclosure (#187/#223), per-currency formatting, account-isolated requests.

## 3. Historical proposal (prototype: `docs/design/hybrid-ui/prototype.html`)

The original proposal included an unconditional all-clear and hiding disconnected figures. Both were superseded. Section 5 records the adopted requirements. D1 remains blocked.

The prototype is one self-contained page using only existing tokens and synthetic fixture data. For each screen it shows today's capture beside a resizable proposal and documents limitation, improvement, benefit, engineering change, regression risk and release dependency.

Core ideas:
- **Priority slot (adaptive, deterministic).** A fixed position at the top of Home whose content comes from a pure function over verified state, in this precedence: no account → sync failure / disconnected → Guardian critical → caution → delayed → setup incomplete → verified current readings only. Cards below never reorder, so controls do not move.
- **Guardian state reducer.** `guardianState(rules, freshness, connection)` maps existing outputs to six states: healthy, caution, critical, delayed, disconnected, unknown. The draft labels retained readings as last known, identifies disconnection and preserves verified critical conditions. Missing readings cannot authorize healthy status. No calculation changes; no "protected" wording anywhere.
- **Desktop rail ≥1000px**, same destinations; bottom nav kept on phone and tablet.
- **12-column responsive grid** (container queries) for Home and Analytics; three-up Guardian only at ≥1000px.
- **Trading activity** card with Open / Pending / Closed segments; two-line cards on mobile that keep size and price.
- **Accounts overview** with cards/table toggle, per-account freshness and Guardian state, per-currency totals that exclude stale/disconnected accounts and say so.
- **Analytics**: KPI row, curve beside by-instrument bars (labelled with the loaded range), weekly review prompt when trades exist and no review is saved.
- **Discipline (concept only)**: preparation checklist, routine week where rest days count, reflection, milestones that reward preparation and learning only. Flag stays off; #186 stays unmerged.
- **Intelligence (concept only)**: the model returns a JSON spec of approved components (MetricRow, BarByDimension, ComparisonTable, AccountSummary, TradeBreakdown, Explanation, Notice); a server-side resolver computes every number for the session user's accounts; provenance chips separate computed numbers from AI wording. No HTML, code execution, account actions or trading. Conversational and voice input later reuse the same spec.

Measured differences (screenshots vs prototype frame): lots visible on mobile positions (no → yes); freshness on mobile header (truncated → full); analytics width used at 1440px (~40% → ~100%); mobile rules + payout height (~720px → ~620px). Task time and comprehension still need a moderated test with ~5 traders.

## 4. Development sequence and dependencies

| # | Change | Files | Depends on |
| --- | --- | --- | --- |
| C1 | Freshness pill in header (no truncation) + mobile activity cards keeping lots/price | `app.html`, `tali-matchtrader-dashboard.js`, tests | #209 merged or closed |
| C2 | `guardianState` reducer + overall Guardian pill; last-known status and unchanged API alert disclosure | new `tali-guardian-state.js`, `app.html`, `guardianState.test.js` | #223 wording, #199 rules |
| D1 | Priority slot with `priorityFor(state)` and unit tests for precedence and stale cases | `app.html`, new module + tests | C2 |
| C3 | Desktop rail and 12-column grid for Home/Analytics | `app.html` CSS | #217–#221 motion stack decision (avoid three branches on the same blocks) |
| C4 | Accounts overview (cards/table, per-currency fresh-only totals) | `tali-account-setup.js`/new module, tests | per-account status load budget agreed with Work |
| C5 | Analytics by-instrument bars + review prompt (read-only) | analytics module, tests | P2 UX completeness owner |
| E | Discipline/Intelligence architecture docs only | docs | Milestones C/E |

Verification per PR: existing `npm test` (35 files) and `test:flow`, preview-server screenshots at 390/834/1440 with overflow check, keyboard and screen-reader labels on new controls, account-switch isolation test (no previous account's figures after switch), stale/unknown never rendered as healthy.

## 5. Founder decisions (December 12, 2026) and status

Development direction only. Each merge requires separate explicit founder authorization.
1. **C1 and C2 approved for development** as the first scoped PRs, once dependencies are reconciled. Built and evidenced; see `docs/qa-evidence/hybrid-ui-c1/` and `docs/qa-evidence/hybrid-ui-c2/`. Return them for review before going further.
2. **Historical desktop rail direction, paused** at ≥1000px. Mobile and tablet keep the bottom navigation and the existing destinations (C3).
3. **Sequencing.** Resolve #209 before overlapping changes. Coordinate #217 and the stacked #218–#220 before larger layout changes (C3). #221 (landing page) is separate. Keep every test registration when combining branches. #218 also overlaps account-sheet rendering. See the [review corrections](../qa-evidence/hybrid-ui-integration/REVIEW_CORRECTIONS.md).
4. **Guardian is the named surface**, with Challenge progress kept as a subsection (done in C2).
5. **Usability testing.** Claude designs the test and coordinates it ([plan](HYBRID_UI_USABILITY_TEST_PLAN.md)). Codex does the technical verification, the founder recruits participants, and ChatGPT reviews the evidence.

Corrections adopted from the founder's Phase C/D direction:
- The Guardian status keeps connection, freshness, rule availability and severity separate, and uses only server outputs.
- A verified critical state is never hidden by stale data.
- Positive wording appears only when the data is verified and current; no unconditional "all clear".
- The disclosure stays visible and unchanged until it is reconciled with #187 and #223.
- If separately authorized, the priority slot (D1) must state coexisting critical and sync problems together.

Order of work: Phase 0 coordination → C1 → C2 → (review) → D1 → C3 → C4 → C5. Discipline and Intelligence remain concepts only.

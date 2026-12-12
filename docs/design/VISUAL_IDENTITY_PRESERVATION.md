# Visual Identity Preservation

**HOLD · 12 December 2026. UI expansion paused.** The founder-approved authenticated production interface is authoritative. Main is provisional. Founder visual acceptance is required before separate merge authorization. Green automation and development direction cannot satisfy either decision.

## Identity contract

Keep the existing palette, tokens, families, type sizes, weights, hierarchy, voice, icons, buttons, chart treatments, card surfaces, borders, shadows, radii and brand assets. Reuse existing components. Keep working copy unless an identified functional need requires a change. Scope improvements to interaction, navigation, information order, responsiveness, purposeful transitions, efficient use of space and verified state. Avoid a separate theme or design system.

Guardian, Discipline and Intelligence inherit this contract. Adaptive presentation prioritizes verified information. Generative presentation may assemble only approved native components. No new visual language, financial inference, feature activation or D1 work follows from this direction.

## Required gate for every revision

1. Record the approved authenticated reference and exact candidate revisions. Until the reference is available mark the gate HOLD. Exclude the historical prototype and dependency stack from the baseline.
2. Compare identical synthetic accounts, response hashes, time, app states, viewport, engine version, DPR, locale, motion and font assets. Wait for fonts and navigation to settle. Check actual glyph faces where supported. Repeat with fonts withheld as a separate diagnostic.
3. Capture paired dashboard, trading and Analytics views on phone, tablet and desktop. Compare exact pixels and computed typography, tokens, colors, dimensions, cards, buttons, icons and charts. Check scrolling and data differences before attributing drift to CSS. Review fresh, delayed, critical, disconnected, unavailable and recovery states. Mask private information and use no production account data in artifacts.
4. Block unexplained changes. Record the purpose and approval of each exception. Review accessibility and financial wording separately with the founder. Preserve legibility, keyboard behavior, account isolation, freshness, truthful severity and alert limitations. Repeat after dependency reconciliation and on each changed head. Require independent review, exact-head CI and explicit founder visual acceptance, then separate merge approval.

## 12 December evidence · provisional

| Source | Revision |
| --- | --- |
| Main | `6d452476b6665560f38f581fe2f7a7ef9094773a` |
| #232 | `9e80ba6b9f05c62a75d3076733e0a4100f9e78d0` |
| #233 | `db690ae1e139e7b01d0a7b779db2145b38a8f55a` |

The public www.talitrade.com/app shell differed from main only in its app-version field. All six linked local scripts matched main byte for byte. No authenticated production inspection or deployment SHA verification. The comparisons below establish a repository reference only.

The QA harness used synthetic positions and challenge fixtures at 16:00 UTC on 12 December, en-US, UTC, DPR 1 and reduced motion. Each engine ran matching pairs. Chromium reported Inter and JetBrains Mono via rendered glyph inspection. Blocking fonts substituted Liberation Sans and DejaVu Sans Mono despite unchanged CSS declarations. WebKit loaded the expected web faces. Simulated WebKit does not establish device Safari results. The 180 × 98 region at (36, 204) of the historical 390 px after image differed from the recreated prior pair in 274 pixels with fonts loaded and 5,234 with fallback. Fallback can affect captures but cannot explain every difference. Historical screenshots lack per-capture glyph logs.

## Deviation register

| Area | Finding and disposition | Approval |
| --- | --- | --- |
| C1 phone trading rows | Removed added symbol bolding and secondary 12 px muted treatment. Keep original 12.5 px values. Below 480 px, move padding and divider to the row, stack cells and visually hide the header. Use existing Inter and secondary text for Lots and price labels. Preserve table roles and prices. | Founder layout and accessibility review |
| C1 account header | Sync text takes priority. Masked identifier can shorten first. First sync and stale age strings are shortened to fit. Preserve accessible identity, focus containment, semantic restoration and Close fallback. | Founder accessibility and wording review |
| C2 presentation | Removed custom dot, pill spacing, tinted critical background and standalone summary typography. Reuse meter status, explanation and heading styles. Restored legacy “Risk Parameters” with heading semantics. | Corrected, verify visually |
| C2 status integrity | Guardian title, status, summary, check time and Challenge progress or Targets and limits subsection shift content vertically. Retain the separate metadata ID, checking state, last-known wording, muted stale amounts and reduced stale bar opacity. Previous server row labels can remain under the last-known warning. Keep the API disclosure unchanged. | Founder layout and financial-status review, including whether stale rows are understood |
| #209 alone | Red #ef7676 → #f28b8b, muted #86a3b8 → #93aec2, dark foreground #0b1620 on blue, gradient, opacity and target-size adjustments. The historical prototype includes proposed colors. | Separate contrast and touch review. Resolve first. Neither imported into C1/C2 nor reverted |
| #217–#221 | #217 changes animation, cursor and transitions. #218 adds account-sheet motion, #219 notifications and #220 the connection journey. #221 modifies the landing page only. Reduced-motion stills cannot approve transitions. | Separate motion review. Retain the #218 hook and semantic focus lookup during reconciliation |
| #223 | API-specific alert explanation and empty state are separate. The C2 dashboard disclosure is preserved. | Separate wording review |
| Synthetic data and browser | Fixture names, amounts, rule labels, age and wrapping vary by state. Browser rasterization and fallback faces affect measurements. | Diagnostic only. No permission to change product styling |

No financial calculations, thresholds, account rules, polls or feature gates changed in this visual correction. The earlier [functional review](../qa-evidence/hybrid-ui-integration/REVIEW_CORRECTIONS.md) remains historical. Actual Safari, physical devices, spoken screen-reader testing, five-trader understanding, authenticated comparison, independent re-review and founder decisions remain open. Withdraw the drafts to roll back without a migration. Retain all release restrictions.

## Controlled comparisons

Each row shows the synthetic Chromium dashboard. Pink marks every changed pixel, including vertical displacement. The first amount moved down 35.125 CSS px at 390 px and 60.125 px at the other Chromium widths because the status and explanation occupy additional space. WebKit wrapped differently at 390 px. The Analytics chart position and path matched within each engine. Residual Analytics differences were confined to the header, including sync layout and small Chromium edge differences around the header controls. These remain subject to visual review.

| Viewport | Main | C1 + C2 | Pixel diff | Positions |
| --- | --- | --- | --- | --- |
| 360 × 800 | [Reference](../qa-evidence/hybrid-ui-integration/identity/360-reference.png) | [Candidate](../qa-evidence/hybrid-ui-integration/identity/360-candidate.png) | [Changed](../qa-evidence/hybrid-ui-integration/identity/360-changed.png) | [Before](../qa-evidence/hybrid-ui-integration/identity/360-before.png) · [After](../qa-evidence/hybrid-ui-integration/identity/360-after.png) |
| 390 × 844 | [Reference](../qa-evidence/hybrid-ui-integration/identity/390-reference.png) | [Candidate](../qa-evidence/hybrid-ui-integration/identity/390-candidate.png) | [Changed](../qa-evidence/hybrid-ui-integration/identity/390-changed.png) | [Before](../qa-evidence/hybrid-ui-integration/identity/390-before.png) · [After](../qa-evidence/hybrid-ui-integration/identity/390-after.png) |
| 834 × 1112 | [Reference](../qa-evidence/hybrid-ui-integration/identity/834-reference.png) | [Candidate](../qa-evidence/hybrid-ui-integration/identity/834-candidate.png) | [Changed](../qa-evidence/hybrid-ui-integration/identity/834-changed.png) | [Before](../qa-evidence/hybrid-ui-integration/identity/834-before.png) · [After](../qa-evidence/hybrid-ui-integration/identity/834-after.png) |
| 1440 × 900 | [Reference](../qa-evidence/hybrid-ui-integration/identity/1440-reference.png) | [Candidate](../qa-evidence/hybrid-ui-integration/identity/1440-candidate.png) | [Changed](../qa-evidence/hybrid-ui-integration/identity/1440-changed.png) | [Before](../qa-evidence/hybrid-ui-integration/identity/1440-before.png) · [After](../qa-evidence/hybrid-ui-integration/identity/1440-after.png) |

All 24 root tokens matched. Across 22 shared samples, the only measured style changes in the revised positions scenario were phone cell padding. Cards, buttons, icon strokes, existing text colors and fonts, chart geometry and disclosure styles matched. New elements and their layout are reviewed separately above. [Computed style deltas](../qa-evidence/hybrid-ui-integration/identity/styles.csv) and [pixel counts](../qa-evidence/hybrid-ui-integration/identity/pixels.csv) include diagnostic controls. Main is provisional, pair is the two corrected drafts, prior is 013f10f plus 502571e, a209 and m217 are independent dependency heads, stack includes #209, #217–#220 and #223. Fallback rows deliberately block web fonts. Chromium 160.0.8195.19 and WebKit 27.2 were measured separately.

Standalone C1, C2, pair and stack passed 214, 225, 232 and 307 unit tests respectively. Each passed 118 browser-flow, 98 setup, 106 dashboard, 7 preview and 13 extension checks. Applicable Chromium checks passed 74 mobile and 61 Guardian cases. All 18 sync strings fit at 360 and 390 px with loaded fonts on C1 and the pair in both engines. Prior isolated database-backed evidence predates this review. This round used synthetic previews only.

## State and component checks

**HOLD.** This supplement extends Codex’s prior measurements. It does not represent integration of Claude’s unavailable visual-identity-patches.zip. Obtain and inspect the original series before integrating the mobile label correction, Claude’s gate or assurance evidence. Reconcile both methods without duplicate rules. There is no founder authorization recorded for the proposed exceptions. The original C1/C2 heads above remain the subjects of this check.

For every future UI revision run [the capture](../../scripts/qa/visual_state_capture.cjs) and [the verifier](../../scripts/qa/visual_state_gate.py) alongside the relevant flow, browser, accessibility and independent review checks. Extend selectors and states when adding or changing a surface. The current fixture set covers the dashboard, not the entire product. A manual release requirement remains in force even if hosted CI passes. No workflow or infrastructure configuration changed.

1. Use clean reference and candidate trees. For this comparison main is the reference. The local C1 + C2 tree is `05e4e8582ddbc2c015888eb17c6a64c07a75c0f4`. Its parents are the code heads above with both package test lists preserved. Verify sources and tree hashes separately before capture. The QA scripts cannot authenticate arbitrary server revisions.
2. Start the repository synthetic preview on 127.0.0.1 ports 5360 and 5361 in the respective trees. Use a disposable Node preload containing `Date.now = () => Date.parse("2026-12-12T16:00:00Z")` with `PREVIEW_PORT=5360 node --import /absolute/path/clock.mjs frontend/preview/server.mjs` and repeat with 5361. Never apply this clock to a live service. The browser clock, UTC, en-US, reduced motion, DPR 1, engine version, rendered payload hashes and state must agree. The delayed frame aborts snapshot transport. Recovery retries without reload. Disconnection returns synthetic needs_reauth responses. The critical fixture supplies a breached daily limit with negative remaining room. No backend write is needed.
3. Provide Playwright 1.66.0 with Chromium and a local directory containing fonts.css and the eight TTF files identified by [SHA-256](../qa-evidence/hybrid-ui-integration/gate/fonts.sha256). The assets were retrieved via the app stylesheet URL for QA. No equivalence to production font binaries is asserted. Chromium’s platform font records identify the actual glyph faces. A declared font stack alone is insufficient.
4. Run the following commands from the gate checkout with Node 24, Python 3 and ImageMagick 7. Use a fresh output directory per revision. Replace example heads on subsequent runs.

```sh
node scripts/qa/visual_state_capture.cjs "$FONT_DIRECTORY" "$OUTPUT_DIRECTORY"
python3 scripts/qa/visual_state_gate.py "$OUTPUT_DIRECTORY" \
  6d452476b6665560f38f581fe2f7a7ef9094773a \
  9e80ba6b9f05c62a75d3076733e0a4100f9e78d0 \
  db690ae1e139e7b01d0a7b779db2145b38a8f55a
```

5. Inspect audit.json, paired PNGs and diff masks. Exit 2 means HOLD for unapproved differences or a financial wording blocker. Other errors invalidate the evidence. Exit 0 permits independent review only. Do not accept an unexplained change by copying the output into the register. Pixel changes include movement. Review each changed area against its component, text and geometry, including changes outside sampled selectors.

### Approval register and results

The [machine register](../qa-evidence/hybrid-ui-integration/gate/exceptions.json) is empty. After explicit founder confirmation only, an entry must include the exact audit `scope`, one `delta` tuple, `decision` of `approved` and a traceable `founderEvidence` reference. Reviewers must verify that reference. Scope includes the exact heads, state, viewport, browser, DPR, font manifest and payloads. The tuple binds category, component, property and exact before/after values. A pixel exception binds both image hashes and cannot waive individual component changes. No generic palette, wildcard or cross-component approval. Financial and disclosure mismatches cannot be waived. Visual acceptance and merge approval remain separate decisions.

| State | Component and disposition |
| --- | --- |
| Normal, positions and recovered | Guardian status and explanation move existing meters. Mobile rows and labels expose lots and prices. Confirm layout and label treatment. Preserve current status components, original Risk Parameters heading and keyboard access. |
| Delayed and critical outage | Main can show a green dot beside connection error. The current pair uses existing red #ef7676. Retain truthful text, identity, age and last-known severity. Founder decision pending. |
| Delayed, disconnected and critical outage | C2 mutes three financial values and reduces bar opacity to 0.55. Proposed removal awaits confirmation. Do not remove any last-known wording or stale-state safeguards. |
| Critical and critical outage | Both main and the pair can pair “$140.25 past the limit” with “can still be lost today”. Block acceptance. Proposed suppression of the latter when confirmed room is exhausted needs founder review. |
| Unknown | Preserve explicit unmeasured status, missing-rule explanation and disclosure. Never promote unknown to healthy. |
| All states | No visual exceptions approved. Keep #209 separate. Evaluate dark text only on failing blue controls, and higher-contrast foregrounds on failing surface pairs before considering global changes. Keep sufficient touch areas. Test every state and background before approval. |

Integration evidence covers 32 Chromium pairs across 360, 390, 834 and 1440 px. The gate returned HOLD. Eight negative controls detected a changed token, card radius, unrelated font reuse, financial color, fallback face, icon stroke, bar opacity and control geometry. A separate live browser mutation also changed the heading to the baseline financial font and was detected by both computed style and actual glyph comparison. These are synthetic integration checks only. Retain the independent review, founder and usability gates.
## Automated gate (v2) · Claude, 12 December

**Permanent requirement:** every future TaliTrade UI change runs `scripts/qa/visual_identity_check.mjs` against main and attaches the report before founder visual review. Codex's controlled comparison method above and this gate are combined. Both sides are captured under identical conditions: one Chromium, DPR 1, viewport, synthetic state, en-US, America/Los_Angeles, reduced motion, transitions off, and the same font files. Ages in seconds and clock times are normalised; ages in minutes are kept.

| Check | Rule |
| --- | --- |
| Tokens | Every `:root` custom property is compared as computed. Any change is a deviation. |
| Components | Each visible element (and each `::before`/`::after`) is keyed by tag, classes and nearest classed ancestor. Its look (family, size, weight, style, colour, spacing, case, background, border, radius, shadow, opacity, filter, SVG stroke and fill) must be a look **that same component** has in the baseline. A look that another component has does not count, so a style that exists somewhere in the baseline cannot be applied to an unrelated component. Unknown keys are new components. |
| Layout | Padding, margin, display, gap, order, position and wrap are compared per component and must be listed as intentional. |
| Fonts | Painted faces are recorded per sample node (`CSS.getPlatformFontsForNode`). The run records font package versions and SHA-256 hashes: @fontsource/inter 5.3.2, @fontsource/jetbrains-mono 5.3.1 (hashes in `report-final.json`). They are not claimed to equal production's Google Fonts files. |
| Pixels | Changed pixels, height and diff images are produced for every capture. Displacement is explained by the listed layout changes. |
| States | fresh, within limits, critical (server status `breached`), delayed (summary 14 minutes old), disconnected (`needs_reauth`), outage (snapshot requests failing), recovered (successful refresh without reload), unknown (unconfirmed rules), no account, and Analytics, each at 390, 834 and 1440px. Delayed, critical and disconnected states are produced by identical transforms of the preview API responses on both sides. |
| Exceptions | [visual-identity-exceptions.json](visual-identity-exceptions.json) is scoped by deviation type, component key, state or width, and properties. Each exception carries a category (functional, layout, accessibility, visual-exception, environment) and a status (approved, pending, proposed). |
| Verdict | FAIL if any deviation is unlisted. PENDING if all deviations are listed but some are not yet approved. PASS otherwise. `--rematch` re-applies an edited exceptions file without capturing again. |
| Negative controls | `--self-test` must catch all six injected changes: a token change, a component colour, an existing pill look moved onto the unrelated check-time text, a font swap, an unlisted layout change, and the C2 last-known dimming. Main against itself must show 0 deviations. Result: all caught, 0 noise ([self-test.json](../qa-evidence/hybrid-ui-integration/identity-gate/self-test.json)). |

### Result on the projected final candidate

The candidate is #232 `9e80ba6` plus the label fix `dcc428c`, and #233 `db690ae` with the two last-known dimming rules removed (founder correction 2; local `1d02eb3`, to be integrated by Codex). Baseline is main `6d45247` (provisional). Across 30 captures the verdict is **PENDING**: 16 distinct deviations, 0 unlisted, 0 token changes, and no component wearing a look it does not have in the baseline ([report](../qa-evidence/hybrid-ui-integration/identity-gate/report-final.md)). The pending items:

- **Phone table stacking** (C1, layout). This covers the stacked rows, an invisible row break, and revealed Lots and price cells at the 12.5px phone table size.
- **Phone labels** (C1, accessibility). Their look is exactly the table header's.
- **Guardian status line container and Challenge progress subsection** (C2, functional). Both reuse existing looks.
- **`is-last-known` state class** (C2, functional). It has no visual effect now that the dimming is removed.
- **Red "connection error" header in outages** (founder correction 1, accessibility). Main shows it green.

On this candidate: 232/232 unit tests, the Guardian check 61/61 and the phone check 74/74 all pass. The founder review package (interactive, all states and widths) accompanies this report.

### Root causes of the earlier discrepancies

| Source | Effect | Disposition |
| --- | --- | --- |
| Phase A/B prototype | Its own layout and components, plus #209 colours | Historical; the published copy now uses main's colours and carries a banner |
| First C1/C2 drafts | New emphasis, muted cells, dotted pill, tinted critical background, new summary type | Removed (`9e80ba6`, `db690ae`, `dcc428c`) |
| C2 last-known dimming | Figures shown in `--t2` and bars at 55%, which hides green and red | Removal recommended by the founder; caught by the self-test |
| #209 | 20 new looks (palette and dark text on blue) | Separate targeted contrast review |
| #217–#221 | No static style change | Separate motion review |
| Fonts | Sandboxes cannot load Google Fonts. Fallback paints DejaVu Sans Mono for every figure (3–5% of pixels differ) | A capture is only evidence with painted faces recorded |
| Synthetic preview | Fixture data, removed switcher | Main stays provisional until authenticated production is compared |

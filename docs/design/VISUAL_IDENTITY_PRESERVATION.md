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

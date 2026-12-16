# Visual Identity Preservation

**HOLD · 13 December 2026. UI expansion paused.** The founder-approved authenticated production interface is authoritative. Main is provisional. Founder visual acceptance is required before separate merge authorization. Green automation and development direction cannot satisfy either decision.

## Identity contract

Keep the existing palette, tokens, families, type sizes, weights, hierarchy, voice, icons, buttons, chart treatments, card surfaces, borders, shadows, radii and brand assets. Reuse existing components. Keep working copy unless an identified functional need requires a change. Scope improvements to interaction, navigation, information order, responsiveness, purposeful transitions, efficient use of space and verified state. Avoid a separate theme or design system.

Guardian, Discipline and Intelligence inherit this contract. Adaptive presentation prioritizes verified information. Generative presentation may assemble only approved native components. No new visual language, financial inference, feature activation or D1 work follows from this direction.

## Required gate for every revision

1. Record the approved authenticated reference and exact candidate revisions. Until the reference is available mark the gate HOLD. Exclude the historical prototype and dependency stack from the baseline.
2. Compare identical synthetic accounts, response hashes, time, app states, viewport, engine version, DPR, locale, motion and font assets. Wait for fonts and navigation to settle. Check actual glyph faces where supported. Repeat with fonts withheld as a separate diagnostic.
3. Capture paired dashboard, trading and Analytics views on phone, tablet and desktop. Compare exact pixels and computed typography, tokens, colors, dimensions, cards, buttons, icons and charts. Check scrolling and data differences before attributing drift to CSS. Review fresh, delayed, critical, disconnected, unavailable and recovery states. Mask private information and use no production account data in artifacts.
4. Block unexplained changes. Record the purpose and approval of each exception. Review accessibility and financial wording separately with the founder. Preserve legibility, keyboard behavior, account isolation, freshness, truthful severity and alert limitations. Repeat after dependency reconciliation and on each changed head. Require independent review, exact-head CI and explicit founder visual acceptance, then separate merge approval.

## State and component checks

Run the [single entry point](../../scripts/qa/visual_identity_check.mjs) for every UI revision. It incorporates Claude’s visible-element scan and live mutations, component checks and an internal Python comparator. Node 24, Playwright 1.66.0 with Chromium and WebKit, Python 3 and ImageMagick 7 are required. Use isolated local dependencies. Install @fontsource/inter 5.3.2 and @fontsource/jetbrains-mono 5.3.1 there. The [asset manifest](../qa-evidence/hybrid-ui-integration/gate/font-assets.json) pins eight Latin WOFF2 files. Production font equivalence remains unverified.

Verify the source trees before starting. SHA arguments are evidence labels. Use the synthetic preview server only. Run each server in its own terminal from its checkout, with PREVIEW_PORT set to 5360 for main and 5361 for the candidate. Use the same temporary preload for both.

```sh
: "${TMPDIR:=/tmp}"
printf '%s\n' 'Date.now=()=>Date.parse("2026-12-12T16:00:00Z")' > "$TMPDIR/visual-clock.mjs"
PREVIEW_PORT=5360 node --import "$TMPDIR/visual-clock.mjs" frontend/preview/server.mjs
```

This comparison uses main and a throwaway combination of both draft heads. Preserve the union of frontend/package.json test registrations. Combined tree `93d07e1d53481d5b83d6d304e26ec915ec66b89f`. From #234 set MODULES to the absolute node_modules path and OUT to an existing parent with unused engine subdirectories. Use the Playwright WebKit launcher or set WEBKIT_EXECUTABLE to its local path.

```sh
for engine in chromium webkit
do
  VISUAL_ENGINE="$engine" NODE_PATH="$MODULES" MAGICK_THREAD_LIMIT=1 \
    node scripts/qa/visual_identity_check.mjs "$MODULES/@fontsource" "$OUT/$engine" \
    6d452476b6665560f38f581fe2f7a7ef9094773a \
    e765627331d3875ab3a3591a0f9530d45c072dfa \
    3c90941390174f1fbc799042b0787af5d96334b5
done
```

Inspect both exit codes. Exit 1 means verification failed. Exit 2 means HOLD. Zero allows independent review only. Require both audit.json files and inspect every blocker. Each engine compares main twice and the pair at 360×800, 390×844, 834×1112 and 1440×900, DPR 1, fixed UTC, en-US and reduced motion. Inspect normal (within limits), positions (fresh caution), critical, delayed (failed request), critical-outage, stale (14 minutes), disconnected, unknown, recovered, empty and Analytics. Static capture defers recurring intervals of five seconds or more to avoid replacing nodes mid-measurement. It drives refresh explicitly. Verify live polling and motion separately. Each frame includes response hashes, viewport and full pixels, differences, root variables, component styles, visible elements and generated labels, boxes and content. Chromium records rendered fonts and glyph counts for selected nodes. WebKit records loaded faces only. Neither run establishes physical-device or Safari acceptance.

Review geometry separately from paint. A stacked row or added summary shifts later content and can change many pixel and element records. Check every unmatched item. Six live mutations and eight comparator probes test drift including reuse of a legitimate style on the wrong element. Check the [register](visual-identity-exceptions.json). Its reviewItems describe intent only. For a founder-approved exception add an entry to approved with exact scope and one delta copied from the audit check and its changes array, decision "approved" and a founderEvidence reference. Never approve a pattern. Scope binds the heads, engine, viewport, state and fixture. A changed component or property needs its own decision. Baseline instability cannot be waived this way.

## Review disposition

- C1 preserves table semantics and focus. Phone lots and prices reappear in stacked rows with existing header type. Review label placement and sync wrapping.
- C2 retains native Guardian and legacy Risk Parameters. Review summary hierarchy, account/time context and red connection error separately. Last-known amounts and bars keep their original appearance. Daily loss and overall drawdown use distinct reached and breached notes from measured server statuses. Exercise both meters with the dashboard unit suite in addition to the visual critical fixture.
- Keep #209 contrast changes outside these drafts. Earlier discrepancies included genuine prototype and draft styling, stale dimming and substituted fonts. Earlier motion comparisons did not identify a static theme change. Preview scenarios and the hidden fixture switcher differ from production. No authenticated production match has been established.
- [Claude’s projected comparison](../qa-evidence/hybrid-ui-integration/identity-gate/report-final.md) and [earlier integration evidence](../qa-evidence/hybrid-ui-integration/README.md) remain historical. They predate final meter wording. Earlier commands and approval formats are superseded. Exact-head evidence accompanies the draft handoff. No release decision changes.

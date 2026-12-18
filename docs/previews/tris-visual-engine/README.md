# TRIS Visual Engine — Revision 2.1 Refined (offline preview)

This is an **isolated design preview**, not a release candidate or production integration. Baseline: `bcf62c83586a7df764be5966cc8bae6b9671529e` / original preview blob `7166ad40335462d9e9d9dddbf8b3ab086b577a6f`. Main/production, the Revision 2.1 release gates, #186, F7 and Discipline flag are not changed.

## Try it
Open `docs/previews/TaliTrade-2.1-Refined.html` locally. Choose the existing profile menu > **IntelliTrade**, or Learn > **Ask IntelliTrade** (also available in the TRIS learning plan). No new primary navigation, identity or layout replacement. The existing Home and Accounts code, local TRIS recommendation function, Learn exercises, Activity candle renderer and motion definitions are unchanged.

- Ask a supported question, select a component, change its 7/14/30 day range, or inspect its source data.
- Selected account uses the existing synthetic account snapshot, not live broker records. The local keyword rules select approved components; this is not a connected LLM. Unsupported questions do not execute code or invent an answer.
- Illustrative catalog exercises all 64 registered components across eight categories. It uses separate, explicitly fictional fixtures, never an account-data replacement. Some specialized templates reuse rendering primitives. In account mode, missing OHLC, equity history, contract exposure, payout data, and incomplete/stale history yield explicit unavailable states.
- Guardian rule calculations are the preview's modeled rules, not confirmed prop-firm restrictions or payout eligibility. Closed P&L is not equity; counts of closes are not verified decisions; causal intent is not inferred. Calculators use explicit hypothetical inputs. CSV export is local only and formula-escaped. No persistence, network adapter, credentials, orders, or external AI dependency.

## Sources
The standalone HTML embeds the engine, scoped modal stylesheet and adapter. Editable sources: `visual-engine.js`, `visual-studio.js`, `visual-studio.css`.
To reproduce from the exact immutable baseline (run from repository root):

```sh
git show bcf62c83586a7df764be5966cc8bae6b9671529e:docs/previews/TaliTrade-2.1-Refined.html > /tmp/refined-original.html
python docs/previews/tris-visual-engine/build-preview.py /tmp/refined-original.html docs/previews/TaliTrade-2.1-Refined.html
node --test docs/previews/tris-visual-engine/visual-engine.test.cjs
```

## Verification and release boundary
- 70 local Node tests passed: 64 catalog renders, registry counts, sample metric arithmetic, account/period isolation, stale/partial/invalid data, component allowlist/escaping, deterministic routing and interactive arithmetic.
- JavaScript syntax validation passed for the combined inline script; original CSP remains offline `connect-src 'none'`. Source comparison confirms changes outside the new blocks are limited to the existing profile/Learn entry points and local command cases.
- Browser acceptance **BLOCKED** in author workspace: Chromium launcher exists but the executable is missing. Run `python docs/previews/tris-visual-engine/test-browser.py` with Playwright Chromium installed to verify three viewports, component selection, preview flows, overflow, keyboard, download and outbound request checks. Independent reviewer should additionally run baseline screenshots and full Learn exercise/animation regression; no browser pass claimed.
- Full production TRIS wiring remains out of scope: authenticated real read models, audited metrics, validated AI tool dispatch, product authorization, independent exact-head review, and applicable release gates. No changes to production, customer data or feature flags. No new provider or deployment is requested.

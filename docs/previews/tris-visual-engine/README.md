# TRIS Visual Engine · isolated integration

The approved standalone page at 60d0a71126d55562b6ec4d7ff9d2b9ef0ba083b9 remains byte-identical. Generate the candidate separately from the hash-checked pre-engine design. From the repository root:

```sh
d=docs/previews/tris-visual-engine
git show bcf62c83586a7df764be5966cc8bae6b9671529e:docs/previews/TaliTrade-2.1-Refined.html > /tmp/refined-original.html
python3 "$d/build-preview.py" /tmp/refined-original.html /tmp/TRIS.html
```

Open /tmp/TRIS.html locally. Choose Profile → IntelliTrade or Learn → Ask IntelliTrade. Try “Compare my win rate by asset”, inspect a symbol, change the date range, move the data point slider and export the table. The catalog uses fictional data across 64 components in eight categories. Local routing recognizes supported topics and component titles. It cannot infer unrestricted intent or provide advice. The offline page keeps its original network-denying CSP, sample data, personalization and exercises.

## Data boundary

The isolated host hook openTRISAccount({request, epoch, workspace}) uses the host's existing authenticated request function, session generation callback, current account selection and TaliRevisionData.fromApi. Call its returned disposer on logout or switch. The client requires server-side ownership enforcement and a new epoch for each session. No credentials, network transport, flags or production call sites were added. The offline shell has no authenticated session. Never inject credentials into the sample.

Only recent, complete, reconcilable USD Match-Trader closed fills are eligible. The requested backfill end is a historical coverage boundary, never an inferred live watermark. A missing or old boundary, partial page, more than 100 fills, unavailable range, non-cent precision or unsupported currency withholds the result. Calendar periods use UTC through the stated cutoff. Comparisons require both windows. No reconstructed equity, risk, OHLC, lot conversion, behavioral diagnoses or payouts. The integration is deliberately limited pending a reliable server coverage watermark and coherent paginated snapshot contract.

## Reproduction and evidence

Run `bash docs/previews/tris-visual-engine/verify.sh` with full git history, Node 22+, Python and Playwright 1.51 Chromium. December 17 isolated Mac run:

- Original 70 tests retained. 18 additional tests cover the read boundary, selection and session races, freshness, arithmetic, injected scope, coverage, routing and response shape.
- Chromium at 1280×900, 820×1180, 390×844 and 320×720 rendered all 64 catalog selections per viewport. Tested keyboard input, data inspection, drill-down, calculator, CSV download, missing payout, modal overflow, Learn entry, Escape, lesson launch and no outbound requests.
- Fixed clock, reduced motion, same browser. Full-page PNGs identical to the supplied source across Home, Accounts, Activity, Review, Learn and lesson launch at all four sizes. These 24 checks exclude changed modal content, transitions and other states.

No live QA, exhaustive accessibility certification, independent release sign-off or activation implied. Phase 1, F7, public launch and production restrictions remain unchanged. Review and hosted checks belong to the PR head.

> [Current visual gate and revised candidates](../../design/VISUAL_IDENTITY_PRESERVATION.md). Earlier captures are historical and cannot authorize visual acceptance.

> **Initial candidates only.** See [independent review and revised candidates](REVIEW_CORRECTIONS.md). The screenshots and earlier polling results below predate those corrections.

# Hybrid UI integration verification · 12 December 2026

**HOLD.** Codex integration evidence for independent ChatGPT Work review and founder decision. All data is synthetic. No production checks, release authorization or human acceptance.

| Draft | Candidate on main `6d452476b6665560f38f581fe2f7a7ef9094773a` | Claude mail series |
| --- | --- | --- |
| [C1 #232](https://github.com/herauralite/trading-platform/pull/232) | `528a944dae510f61cfd912701955f3774d41ddf5` | 008b31f → 07deb3d |
| [C2 #233](https://github.com/herauralite/trading-platform/pull/233) | `a354a39ba5658a243e34e96faa1055640c0f529f` | 5bc6ebb → 29b92c4 → 516c7c2 → 0c88c68 |
| Design and roadmap | Claude import `fdd6aa31b1d7c03e1cbd01f5c568b41aa0f2624a`, followed by integration notes | 7f232cf → 5ffc9db |

Archive SHA-256 `de3fa46aba8cfbffe0e486b95cebc1c8d8cbe9727da3218e5c7ab6b4b4451334`. All eight mail patches applied independently by series with git am. Matched every available old and new index hash to Git blobs at each step (68 file deltas including binary images). Original commits absent from fetched history. The mail headers identify the source commits, without independent proof of the source trees or signatures. Claude authorship retained. Equivalent import boundaries are C1 `30c4eac` and C2 `6ef6e8b`. Later fixes are separate commits.

## Findings and test scope

- C1 alone reproduced 211 unit tests and 52 Chromium checks. A further 360px check found clipping of a long legacy age. Tab also left the switcher for the bell. Shortened the legacy label to “stale · 123d ago”, retained the masked account name for assistive technology and added dialog focus, wrapping, Escape and inert handling. Updated Chromium suite passed 70/70.
- C2 reproduced 218 unit tests and 61 Chromium checks. Before correction, switching from AlphaQA to BetaQA briefly displayed AlphaQA's “delayed · 2m ago”. After correction, both Chromium and WebKit displayed “checking…” before the new read. Cancelled reads no longer throttle a rapid return. Membership changes evict removed account data. Missing freshness and pending progress cannot authorize a healthy reading. Stale values use readable secondary text. Updated C2 passed 220 unit tests and 61 Chromium checks.
- C1+C2 passed 224 unit tests. On each original series and C2 correction, the three built jsdom flows passed 118/98/106 checks, preview servers 7 and extension 13. See the draft discussions for final hosted checks and the full retest. Negative controls detected hidden lots, forced-current freshness (five failures) and deliberately substituted account cache (one failure).
- Local Chromium and Playwright WebKit, 360/390/834/1440 CSS pixels, C1, pair and dependency stack. No dashboard horizontal overflow in the positions scenario. Checked 18 status strings, labelled account control, keyboard entry/Tab/Escape, mobile lots and price, tablet/desktop Opened column, Dashboard and Challenges metadata independence. Chromium accessibility tree includes table, row, header and cell. No physical devices, Safari, spoken screen-reader test or whole-app accessibility certification.
- Guardian uses existing /progress rule statuses and measured flags. No thresholds, money calculations, backend routes, bot or alert delivery changed. #187 stays visible. #223 adds disclosure elsewhere. The legacy card retains its own logic. Telegram /status first tries api_report for the sender’s API accounts, showing recorded equity with time or a waiting message. The legacy override or fallback uses the primary live legacy account through handle_status and format_legacy_status. Neither path runs the web reducer. No bot session or real delivery attempted.

## Integration retest

| Local build | Unit passes | Built jsdom flows | Preview / extension | Chromium C1 / C2 |
| --- | ---: | --- | --- | --- |
| C1 | 211 | 118 + 98 + 106 | 7 / 13 | 70 / n.a. |
| C2 | 220 | 118 + 98 + 106 | 7 / 13 | n.a. / 61 |
| Pair | 224 | 118 + 98 + 106 | 7 / 13 | 70 / 61 |
| Pair + #209 | 228 | 118 + 98 + 106 | 7 / 13 | 70 / 61 |
| Pair + #220 including #217 | 276 | 118 + 98 + 106 | 7 / 13 | 70 / 61 |
| Pair + #209 + #217–220 + #223 | 299 on retry | 118 + 98 + 106 | 7 / 13 | 70 / 61 |

Node 24.22.3. The final C1 change only corrected the CDP Enter key in the standalone QA script. Verified the local test merges against fresh merges of both exact heads. Frontend trees were identical and the corrected standalone script was run separately. Independent hosted results belong to the individual draft heads, never the temporary combinations.

On the #209 stack, measured Guardian pill contrast ranged from 5.28 to 7.48 against the card including the tinted critical background. The account button measured 46px high and close target 44 × 44. No visible dashboard button or link below 24px in the positions scenario. Escape restored the opener in both engines. Keep #209 as a prerequisite.

Python 3.12 backend suite passed 582 with 183 skips without a database. The disposable PostgreSQL run passed 759 with six skips. Re-ran the private bot database case in a separate disposable bot_commands_test database with the mobile bot and loss-limit tests (22 passed). Four local PgBouncer cases are covered by hosted integration CI. The Python 3.13 strict-TLS default test is inapplicable on 3.12. The #192 legacy duplicate and additional ownership checks passed 6/6. No Discipline scenario was run.

## Isolated recovery and isolation

Used #192 with loopback FastAPI, TLS-verified PostgreSQL 17 scratch provisioning and real browser polling. The temporary launcher omitted the Discipline allowlist. No broker worker, broker credentials or Telegram bot. The harness seeded stored broker rows locally and advanced them on recovery. It exercised actual API reads, without a live broker. Synthetic AlphaQA …4417 had $87,123 and XAUEUR, measured critical overall drawdown. BetaQA …9982 had $54,321 and NZDJPY with no measured limits. Initial summary ages differed by 29 seconds. A legacy extension account had $9,850.

| Gate | Local observation |
| --- | --- |
| S1 | Same document, fresh HTTP 200 snapshot and synced UI after reconnect in 12.025 s on C2 and 11.992 s on the pair. Fixture polling also passed 7/7. |
| S2 | 60 samples over 31.273 s on C2 and 53 over 31.047 s on the pair from the first detected error. Balance and checked timestamp retained, Critical · last known with age and masked account. No synced sample. |
| S3 | A ten-minute-old summary produced delayed plus last-known critical. Legacy heartbeat expiry observed after 117 s, recovery 2 s after a new heartbeat. Payout matrix 14/14 applicable, unknown position count N/A because backend requires a boolean. |
| S4 | Rapid A/B/A, API to legacy and back, measured to unmeasured, offline B and return, a held A response released after B and disconnection in the database during an outstanding A request. No foreign markers observed in sampled header, balance, positions, Guardian or notes after correction. Removed caches empty. Separate user denied snapshot and progress. |
| S5 | Repeated reads left two API connections, two positions and two summary rows. Three identical extension heartbeats produced one account. Local Chromium extension runtime 7/7. API limit alerts unavailable. No live notification evidence. |

## Synthetic screenshots

The preview control was hidden for the fixture captures. Browser widths simulate layouts. The isolated API images retain the local QA badge.

| Width | Dashboard | Open positions |
| --- | --- | --- |
| 360 | [Main](before-360.png) · [C1+C2](after-360.png) | [Main](before-positions-360.png) · [C1+C2](after-positions-360.png) |
| 390 | [Main](before-390.png) · [C1+C2](after-390.png) | [Main](before-positions-390.png) · [C1+C2](after-positions-390.png) |
| 834 | [Main](before-834.png) · [C1+C2](after-834.png) | [Main](before-positions-834.png) · [C1+C2](after-positions-834.png) |
| 1440 | [Main](before-1440.png) · [C1+C2](after-1440.png) | [Main](before-positions-1440.png) · [C1+C2](after-positions-1440.png) |

[Critical](api-current.png) → [Outage](api-outage.png) → [Recovered](api-recovered.png)

## Order and rollback

Resolve #209 first. Reconcile #217 foundation and its #218/#219/#220 siblings before larger layout work. Preserve #223 alerts wording. #221 remains separate. C1 precedes C2. Only frontend/package.json conflicted in the final local test merges. Union every test filename and recheck CI on changed heads. Combined unit counts with #209/#217/#218/#219/#220/#223/#221 respectively were 228/251/259/259/276/227/231. The full stack excluding #221 passed 299 on retry after a motion timer assertion failed under parallel load (50 ms freshness margin). Retain that timing risk for independent review.

Keep both drafts held for independent exact-head review, explicit founder approval and green checks. If reverted after landing, revert C2 before C1 and preserve other test registrations. No migration or data rollback. Reverting reopens the timestamp leak, duplicate metadata and mobile readability risks. D1 remains blocked. #186 stays unmerged, Discipline must remain unset and Intelligence inactive. Public launch and production Discipline remain NO-GO. Historical Neon revocation remains INCONCLUSIVE.

### Dependency refs at verification

Each column below is an independent temporary combination with that dependency. #218, #219 and #220 each include #217. No remote dependency branches were changed.

| PR | SHA | C1 unit | C2 unit | Pair unit |
| --- | --- | ---: | ---: | ---: |
| #209 | 430c80b33e98a4edbad013b47e9ad15e366065e7 | 215 | 224 | 228 |
| #217 | 6d7e7552d73b38582856ebc15197ce72f0deaba6 | 238 | 247 | 251 |
| #218 | 7e8e6b58b5d8392db9ab1a3079725470e2dc0b58 | 246 | 255 | 259 |
| #219 | 6b169b2632efbee3ddbc0ce74885da1bd3647870 | 246 | 255 | 259 |
| #220 | 5d98bdb0e72b84e5c80d21e5a52b02f092438ab2 | 263 | 272 | 276 |
| #223 | 3e0259405d3050dfc70565bfb102a32dd3831df1 | 214 | 223 | 227 |
| #221 | b13ebfc5275aebe83e7da646594e57604edf87f1 | 218 | 227 | 231 |

[Hosted C1 checks](https://github.com/herauralite/trading-platform/pull/232/checks) and [hosted C2 checks](https://github.com/herauralite/trading-platform/pull/233/checks) each passed frontend, backend, PostgreSQL/PgBouncer integration and secret scan at the candidate heads above. Review and founder decisions remain outstanding.

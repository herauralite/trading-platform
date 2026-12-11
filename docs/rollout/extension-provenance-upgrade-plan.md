# Backend #202 and extension #203: upgrade and rollback plan

**Status:** plan only. Nothing here has been deployed, distributed or published. Each step marked **Authorization** needs its own explicit founder approval. Approval of one step does not cover the next.

**Components:**
- **Backend #202** (`fix/extension-ingest-provenance`, includes #199). Accepts heartbeats that say where each figure came from. Withholds what a v1.2 heartbeat can't vouch for.
- **Extension #203** (`fix/legacy-position-telemetry`, includes #202). Sends those sources and never sends a guessed size, type or position count. When it can't read the position count, or the rows it parsed don't match that count, it sends `hasPositions` as explicit `null` (the compatibility guard, §1).

Neither change alters the database schema.

**How the extension reaches users today:** it is loaded unpacked (Developer mode), not from the Chrome Web Store. It never updates itself. Every installed copy stays at whatever folder the user loaded until that user reloads a new one. Expect v1.2 and the new extension to run side by side for as long as any user hasn't upgraded.

**Engineering checkpoint after #199.** [Consolidated scoped acceptance](https://github.com/herauralite/trading-platform/pull/205#issuecomment-7578865428) covers the production predecessor. G1 is outstanding. Separate notice authorization, delivery to all affected users and at least 48 hours of lead time are required before deployment approval. G2 and G3 require a window-specific control check, an available rollback operator and a paper rehearsal against both recorded deployments. G4 refers to guarded #203 at `b11fc5f87507b194d534e1e7e26937df43d5458f`. Recheck its exact SHA and passing checks, and repeat the guarded client matrix on the intended backend and rollback baseline. Keep #203 on HOLD until #202 is deployed and independently verified. Its eventual acceptance and distribution need separate authorization.

## 1. Which combinations are safe

| Backend | Extension | Result |
|---|---|---|
| Without #202 (today) | v1.2 (today) | Current behaviour. Guessed figures (a $10K default size, a `2step_master` default type, derived losses) can appear as if observed. |
| **#202** | **v1.2** | **Safe, reduced.** The heartbeat is accepted. Anything v1.2 may have defaulted or derived is withheld. Details in §2 and in `docs/qa-evidence/extension-v12-compatibility/README.md`. |
| **#202** | **#203** | **Full.** Observed figures are shown with their source; unknown ones say "not confirmed". |
| Without #202 | **#203 with the guard** | **Partial protection.** Explicit-null guarded packets are rejected. Count-matching duplicates and delayed packets can still close or reopen positions and replace newer readings. The dashboard shows the older behaviour (an unknown size reads $10K; sources are ignored), as it does for v1.2 today. |

**The compatibility guard (on #203).**
- **Unknown count.** When the page shows no position count, the extension sends `hasPositions: null, openPositionCount: null` and lists no positions.
- **Partial list.** When the page shows a count but the parsed rows don't match it (for example 2 open positions reported, 1 row parsed), the extension sends `hasPositions: null` with the count it read and the rows it parsed.
- A backend with #202 reads `hasPositions: null` as unknown. It updates the listed rows and reconciles nothing, because the snapshot isn't complete.
- A backend without #202 declares both fields non-nullable (`bool = False`, `int = 0`), so it **refuses that heartbeat with 422 and changes nothing**. The extension logs the refusal, keeps any pending trade notifications for the next poll, and carries on. The account shows as stale until a heartbeat with a known count arrives.
- Complete heartbeats (the count read and every row parsed, including a confirmed zero with no rows) are accepted by either backend, and may reconcile stored positions. The older backend cannot distinguish a count-matching ambiguous list or a delayed flat reading from a current complete observation.
- Closed-trade posts use only fields the older backend already accepts as null.
- **Before the guard,** #203 left both fields out when the count was unknown; the older backend then defaulted them to `false`/`0` and marked every stored open position closed. And it sent a partial list with `hasPositions: true`; the older backend then closed every stored position missing from that list.

**Evidence** (local live stack, synthetic account; `scripts/qa/extension_backend_compat_check.py` on #203):

Each case uses its own synthetic account. 20/20 checks pass on each backend.

| Case (stored → heartbeat) | main `a193f9e` (without #202) | #203 head (with #202) |
|---|---|---|
| Unknown count: 1 stored → explicit nulls, no rows | **422, refused**; position still active | 200; position still active |
| Partial list: 2 stored → `hasPositions: null`, count 2, 1 row | **422, refused**; both still active | 200; both still active |
| Complete list: 2 stored → count 1, 1 row (one really closed) | 200; the unlisted one closed, the listed one active | same |
| Confirmed zero: 2 stored → `false`, count 0, no rows | 200; both closed | same |
| *Pre-guard, unknown:* fields left out (INFO) | 200; **position closed** | 200; still active |
| *Pre-guard, partial:* `hasPositions: true`, count 2, 1 row (INFO) | 200; **the unlisted position closed** | 200; both still active |

- The full updated extension in Chromium against main's backend: extension runtime 7/7 (heartbeats with a seen count are accepted, live figures shown).
- **Only builds that contain the guard may ever be distributed.** No #203 build has been distributed, so no unguarded copy exists outside development.

**Position identity.** The v1.2 and draft #203 scrapers send symbol, side, volume, entry price and floating profit without an opening timestamp or broker ticket. Equal symbol/side/entry rows cannot establish two identities, even when floating profit differs. #202 withholds ambiguous position writes and deactivation. It can keep distinguishable same-symbol legs matched by their entry prices across reordering. Multiple unkeyed same-symbol legs in a packet still withhold destructive reconciliation. A later unambiguous complete list or confirmed zero can reconcile.

**Delivery order.** #202 serializes the observation check and state writes using the existing PostgreSQL lifecycle lock. The durable heartbeat stores the client scrape timestamp across workers and restarts. Older and equal samples do not replace newer state. An untimed packet can initialize a view with unknown positions. Samples beyond the 120-second live window or more than 30 seconds ahead of server time are ignored for state writes. Queued closed-trade delivery can retry independently. The client timestamp orders scrapes, not broker events. A fresh scrape can still see an internally consistent but stale page, and clock differences across clients limit ordering. Server receipt time measures arrival only.

**Browser ordering check.** A disposable Chromium page running the published content scripts reproduced timestamp inversion on v1.2 and #203 `b11fc5f`. Two overlapping polls scraped one and two positions. Releasing the second storage read first emitted the two-position heartbeat first; the older list then carried a later client timestamp. Run `scripts/qa/poll_observation_probe.py CONTENT_JS --chromium BROWSER --expect inversion`. A local #203 prototype captures the timestamp at extraction and serializes polls with a finally-released guard; use `--expect serialized` for that variant. This covers one tab. Independent tabs, clock skew and stale broker DOM remain possible.

**Installed v1.2.** Recognized legacy heartbeats can update listed positions but cannot close omitted positions, including when the reported count matches the list. Such positions may remain active too long; delayed listed rows can still update or reopen a position. A later corrected client with trustworthy ordering is needed to reconcile. The dashboard labels unreconciled counts as page-reported. Client timestamp age and receipt age are exposed separately; effective age uses the older reading. An untimed initial view has receipt age only. Neither clock verifies when the broker observed a change.

**Rollback decision.** Before distribution, test the exact rollback baseline against unknown, partial, zero, duplicate, reordered and delayed data. After distribution, a provider rollback alone reintroduces the false-close/reopen risks on already-installed clients. Keep G3/G4 open until a separately approved contingency addresses that exposure. Prefer a forward fix; rollback needs explicit founder risk acceptance and operator availability.

## 2. What v1.2 users lose while they wait to upgrade

From the moment #202 is live until a user loads the #203 extension, that user's v1.2 heartbeats are treated as legacy.

**Confirmed figures and risk readings: temporarily unavailable**
- Balance, equity and open P&L show `$—`.
- The daily loss, overall loss and risk-per-trade readings, and their limits, show "Not confirmed" or "Limit not confirmed".
- Size shows "Size not confirmed" when it is v1.2's 10,000 default.
- The payout card says "Extension upgrade required to confirm balance and zero positions".
- A stored earlier balance appears only labelled "last known", never as current.

**Telegram limit alerts: unavailable**
- v1.2's extension-generated alerts (daily loss, overall loss, risk per trade) are dropped (`alerts=[]`), so none reach Telegram for that account.
- This is the most important loss. A user relying on those alerts gets none until they upgrade.
- Closed-trade notifications still arrive, but with trade P&L only. Balance-after and limit usage are not reported.

**Still available:** listed open positions as scraped, the account id and label, the live or stale state, and closed trades with a valid P&L.

These losses are deliberate. Showing v1.2's guessed figures as confirmed is the problem #202 fixes. The notice must reach users before the #202 merge is authorized, because the merge itself deploys (§3, gate G1).

## 3. Upgrade sequence

**A merge to `main` deploys.** The backend (Railway) and the frontend (Vercel) deploy automatically from `main`. Authorizing a merge is therefore authorizing a production deploy. Everything users must know, and every control needed to undo the deploy, has to be in place **before** the merge is authorized.

### Step 0: Before any merge is authorized
| # | Gate | Pass condition |
|---|---|---|
| G1 | **User notice sent** (Authorization N) | Every affected user (anyone with an extension-linked account) has received the notice below, and the agreed lead time has passed (proposed: at least 48 hours). |
| G2 | **Deployment controls verified** (read-only) | The provider settings confirm which service deploys `main` and that `main` is the only auto-deploying branch. The current known-good deployment is recorded (the accepted #199 baseline is main `a847ae0b226436411f6335d06b6c61471111de23`, Railway `c7a33544-7670-49f4-9567-2d595484818f` and Vercel `dpl_7DUS4dqZ77m75BcCpjbhcTCeRZzv`; re-check both providers, production branch controls and rollback eligibility on the day). The person who can redeploy it is named and available during the window. |
| G3 | **Rollback rehearsed on paper** | §5 is read against the recorded deployment. The rollback is a redeploy of that deployment, with no settings change. |
| G4 | **The guarded #203 head exists** | §1's guard is committed and green on #203, even though it is not distributed yet. |

Notice text (proposed):

> We're changing how TaliTrade reads your FundingPips account, so it never shows a guessed figure as confirmed. From [date], until you install the updated TaliTrade extension, your dashboard will not show balance, equity or loss limits for extension-linked accounts, and **Telegram loss-limit alerts from the extension will stop**. Trade notifications continue. Please watch your limits on FundingPips directly from [date] until you've upgraded. Upgrade instructions will follow.

### Step 1: Merge #202 only after G1–G4 and founder authorization (#199 already deployed)
1. Verify the accepted #199 predecessor and the recorded rollback targets still match production.
2. Merge #202 at its authorized exact head, inside the announced window. It deploys.
3. Keep #203 on HOLD until independent verification of the deployed #202 backend is complete. Obtain separate founder authorization before advancing #203 or distributing its build.

### Step 2: Verify the deployed backend
**Verification is read-only. Use no synthetic production writes.**

| # | Check | Pass condition |
|---|---|---|
| D1 | Deployed commit | The provider's active deployment shows the authorized `main` SHA. |
| D2 | Health | `/health` and `/health/ready` return 200. Startup steps are logged OK and nothing new is in the error log. |
| D3 | v1.2 ingest still accepted | In the logs, `/extension/data` returns 200 for existing v1.2 clients. There is no 422 rise against the pre-deploy baseline. |
| D4 | Disclosure (founder's own linked account, authorized viewing only) | Balance `$—`, "Size not confirmed" unless a size is reported, "Extension upgrade required to confirm balance and zero positions", and no stale figure labelled current. |
| D5 | Positions unchanged | The founder's open positions shown before and after the deploy are the same, with none closed by the deploy. |
| D6 | Observation window | Error rate and response times hold at baseline for the agreed window (proposed: 60 minutes). |

If a check fails, stop and assess §5 with the founder before choosing rollback or a forward fix. No updated extension has been distributed at this point.

### Step 3: Accept the extension (Authorization A, after Step 2 passes)
**Evidence already collected locally (loopback API, local PostgreSQL, synthetic FundingPips page, FundingPips never contacted):**
- #203 in Chromium: extension runtime 7/7, with sources reported.
- Payout matrix 15/15 on the #202 head, including unknown size and positions, the reported-size control, partial breaches, unconfirmed eligibility, and rapid switching.
- Polling recovery 7/7.
- Extension unit tests 13 and 6.
- With the guard: extension runtime 7/7 against main's backend, and `extension_backend_compat_check.py` (§1) on both backends.

**Still needed: acceptance on the founder's own real account.** This writes the founder's own live heartbeats to production, so it needs its own approval of that ingestion scope. Load the #203 folder unpacked in the founder's browser and open the founder's own FundingPips account. Confirm all of the following:

| # | Check | Pass condition |
|---|---|---|
| A1 | Source reported | Within about 10 s the dashboard drops "Extension upgrade required" for that account. |
| A2 | Figures | Balance and equity match FundingPips. The size matches the account name on FundingPips, or reads "Size not confirmed". |
| A3 | Positions | Open positions match FundingPips. With none open, "No open positions" appears only after the page has actually shown an empty list. |
| A4 | Alerts | A limit alert, when the founder's own trading reaches one, reaches Telegram. Do not open or force trades to trigger one: if no limit is reached during acceptance, record A4 as not observed. |
| A5 | Isolation | A second linked account still shows its own figures. |

### Step 4: Distribute the extension (Authorization P, separate from all of the above)
1. Distribute only a build that contains the §1 guard. Give it a version users can see, e.g. `1.3`. #203's manifest still says `1.2`, which would make "did I upgrade?" impossible to answer. Bump it in a reviewed commit under this authorization.
2. Make the folder or zip available at a fixed link.
3. Instructions for users (Chrome; Opera uses `opera://extensions`):
   1. Open `chrome://extensions` and turn on **Developer mode** (top right).
   2. On the **TaliTrade Monitor** card, note the folder it was loaded from.
   3. Unzip the new download and copy its files **over the files in that same folder**, replacing them.
   4. Click the card's **Reload** button (circular arrow).
   5. Check that the card shows version **1.3**.
   6. Open your FundingPips account tab and reload it.
   7. Within a few seconds, your TaliTrade dashboard should show your balance again, and the "Extension upgrade required" note should be gone.
   8. If you still see "Extension upgrade required" after a minute, reload the FundingPips tab once more, then contact support.

   **Why not Remove and Load unpacked:**
   - Removing the extension deletes its stored sign-in (the session and ingest tokens).
   - Loading from a different folder creates a new extension with no sign-in.
   - Either way the user has to sign in again: open the TaliTrade dashboard while signed in so the extension picks the sign-in up, and confirm the account appears.
   - Replacing the files in the same folder and clicking Reload keeps the sign-in.
4. Chrome Web Store publication is a further, separate decision.

### Step 5: Track the upgrade
Accounts still sending v1.2 heartbeats are visible as `extensionUpgradeRequired: true` on `/extension/status`. Follow up with those users. Their Telegram limit alerts stay off until they upgrade.

## 4. Extension rollback (Authorization R-E)
**When:** the #203 extension misreports a figure, or its heartbeats fail.
1. Give users the v1.2 files from the current release, and the same steps: replace the files in the same folder, then Reload.
2. Users who roll back get the reduced v1.2 view from §2. That is safe while the backend keeps #202.
3. The backend needs no change.

## 5. Backend rollback (Authorization R-B)
**When:** a Step 2 check fails, or #202 causes a regression.

**How**
1. Stop progression and distribution. Confirm the fallback identities in G2 and identify which client versions remain installed. The accepted #199 baseline permits duplicate/delayed observations to close or reopen positions. A provider rollback cannot undo writes or recall unpacked clients. If the founder accepts this exposure and authorizes R-B, redeploy the recorded pair without settings or database changes. Otherwise keep the rollout halted and seek authorization for a forward fix.
2. There are no schema changes to undo. Rows written while #202 was live may hold nulls (balance, equity), which the earlier code already accepts.
3. Verify D1, D2 and D6 against the old SHA.

**If users already run the updated extension**
- Assess installed client versions and obtain authorization for the documented exposure before reverting the backend.
- Unpacked copies can't be reverted or switched off remotely, and the plan doesn't assume they can.
- The guard rejects some unknown or partial packets on the rollback backend. It cannot protect against count-matching ambiguous or delayed observations.
- They see the older display until the backend returns.
- Tell users that the dashboard figures return to the earlier behaviour for a while.

**Prefer a forward fix on top of #202** whenever the problem allows: it keeps the provenance protection for everyone.

## 6. Not covered by this plan
- A real Telegram delivery for an extension limit alert (A4 may stay unobserved).
- Chrome Web Store review.
- Any production write made in order to test.
- Remote revert of unpacked extensions (unavailable).

### Device clock recovery and notification settlement

The dashboard can report an account-specific clock warning to installed v1.2 users. Outside the inclusive server receipt window of 120 seconds behind to 30 seconds ahead, the account can establish its link and submit receipt-backed closed-trade notifications. Financial and position observations and limit alerts are withheld. Rejected numbers never become the live view. Check automatic device time and refresh FundingPips. Network delays can also put an observation outside the window.

The heartbeat response reports stateAccepted and stateDisposition separately from closedTradesDelivered, closedTradesSettled, disabled delivery and permanent rejection. A retryable delivery failure returns 503 even if the state transaction committed. With the bot disabled the established queue behavior remains unchanged. A 2xx permits the legacy client to finish its queue attempt. It does not establish financial freshness.

An accepted prior observation orders later packets. When a stored timestamp exceeds its own authenticated server receipt by more than the future allowance, the recovery barrier uses that receipt plus 30 seconds. A corrected client must advance beyond the barrier. The discarded timestamp stays in the heartbeat until a later accepted observation passes it. Missing receipt evidence leaves the ordinary ordering guard in place. Independent tabs and devices provide no shared broker sequence. Fresh-looking delayed or altered timestamps cannot establish broker freshness. Stable device skew is insufficient to enable balance, risk or position reconciliation.

Identical opening instants match existing offset-form keys. Multiple equivalent stored keys or same-entry untimed rows are ambiguous. Other identifiable groups can still contribute positive observations. Repeated unkeyed legs, even at distinguishable entries, cannot prove that a missing unrelated row closed: both scrapers can count a duplicate while omitting an unreadable row. Missing positions stay active until a sufficiently complete and identifiable snapshot arrives. A changed entry on a single untimed slot can denote scale-in or replacement. Preserve the stored slot until better evidence arrives. Legacy linking remains in the lifecycle transaction so a failure rolls back the financial writes and the request can retry.

A delayed packet at or before a still-fresh, receipt-validated accepted observation leaves the healthy account live. An exact duplicate of a trusted observation is ignored even after expiry. After the last accepted reading expires, a device continuing to report unusable old times can produce a clock warning. A warning retains the prior accepted heartbeat as historical. Accounts without an accepted heartbeat have no financial receipt or observation age. Diagnostic receipts track attempts separately and do not refresh financial values.

**Position recovery.** Ambiguous groups and changed entries can leave stored positions active. The dashboard hides the count and shows “Refresh to sync positions”. FundingPips users refresh their broker tab with the extension enabled. A v1.2 installation that cannot establish reconciliation directs the user to check FundingPips until upgraded. Repeated dashboard reads and duplicate heartbeats cannot complete recovery. A later accepted, live heartbeat with explicit reconciliation restores the count, including zero.

The FundingPips connector's manual sync reads stored account data or probes a configured endpoint. Neither commands a tab rescrape. Direct-provider accounts retain their existing provider-specific Sync Now flow. A new extension scrape observes the broker page as rendered. It cannot establish when the broker last updated its page.

**Telegram cache limitation.** A process using its existing account cache without hydration can retain the last accepted figures until the freshness TTL expires. A rejected packet does not replace them with its financial values.

**Inherited weekly report.** Independent QA reported a legacy Telegram /week crash. It remains a separate defect requiring reproduction and disposition.

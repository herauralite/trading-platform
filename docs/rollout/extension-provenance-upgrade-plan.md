# Backend #202 and extension #203: upgrade and rollback plan

**Status:** plan only. Nothing here has been deployed, distributed or published. Each step marked **Authorization** needs its own explicit founder approval. Approval of one step does not cover the next.

**Components:**
- **Backend #202** (`fix/extension-ingest-provenance`, includes #199). Accepts heartbeats that say where each figure came from. Withholds what a v1.2 heartbeat can't vouch for.
- **Extension #203** (`fix/legacy-position-telemetry`, includes #202). Sends those sources and never sends a guessed size, type or position count.

Neither change alters the database schema.

**How the extension reaches users today:** it is loaded unpacked (Developer mode), not from the Chrome Web Store. It never updates itself. Every installed copy stays at whatever folder the user loaded until that user reloads a new one. Expect v1.2 and the new extension to run side by side for as long as any user hasn't upgraded.

## 1. Which combinations are safe

| Backend | Extension | Result |
|---|---|---|
| Without #202 (today) | v1.2 (today) | Current behaviour. Guessed figures (a $10K default size, a `2step_master` default type, derived losses) can appear as if observed. |
| **#202** | **v1.2** | **Safe, reduced.** The heartbeat is accepted. Anything v1.2 may have defaulted or derived is withheld. Details in §2 and in `docs/qa-evidence/extension-v12-compatibility/README.md`. |
| **#202** | **#203** | **Full.** Observed figures are shown with their source; unknown ones say "not confirmed". |
| Without #202 | #203 | **Not safe. Never allow this combination.** When #203 can't see the positions list it omits `hasPositions` and `openPositionCount`. A backend without #202 defaults them to `false` and `0`, and then marks every stored open position as closed. It also turns a missing size into $10K and ignores every source. |

This one combination sets the order in both directions:
- **Upgrade:** backend first, then the extension.
- **Rollback:** extension first, then the backend.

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

These losses are deliberate. Showing v1.2's guessed figures as confirmed is the problem #202 fixes. The notice below must reach users before the backend goes live.

## 3. Upgrade sequence

### Step 0: Merge (Authorization M)
1. Merge #199, then #202 (which contains #199). Use the exact heads named in the authorization.
2. Wait for every required check on `main`.
3. #203 may merge at any time after #202. Merging it distributes nothing (see Step 4).

### Step 1: Notify users (Authorization N, before Step 2)
Proposed text:

> We're changing how TaliTrade reads your FundingPips account, so it never shows a guessed figure as confirmed. Until you install the updated TaliTrade extension, your dashboard will not show balance, equity or loss limits for extension-linked accounts, and **Telegram loss-limit alerts from the extension will stop**. Trade notifications continue. Please keep watching your limits on FundingPips directly until you've upgraded. Upgrade instructions: [link].

### Step 2: Deploy the backend (Authorization D)
1. Deploy the merged `main` that contains #202.
2. Do not change any production settings.
3. #202 adds no flag and no migration.

**Verification is read-only. Use no synthetic production writes.**

| # | Check | Pass condition |
|---|---|---|
| D1 | Deployed commit | The provider's active deployment shows the authorized `main` SHA. |
| D2 | Health | `/health` and `/health/ready` return 200. Startup steps are logged OK and nothing new is in the error log. |
| D3 | v1.2 ingest still accepted | In the logs, `/extension/data` returns 200 for existing v1.2 clients. There is no 422 rise against the pre-deploy baseline. |
| D4 | Disclosure (founder's own linked account, authorized viewing only) | Balance `$—`, "Size not confirmed" unless a size is reported, "Extension upgrade required to confirm balance and zero positions", and no stale figure labelled current. |
| D5 | Positions unchanged | The founder's open positions shown before and after the deploy are the same, with none closed by the deploy. |
| D6 | Observation window | Error rate and response times hold at baseline for the agreed window (proposed: 60 minutes). |

If any check fails, follow §5 (backend rollback). No extension has been distributed at this point, so rolling back is safe.

### Step 3: Accept the extension (Authorization A, after Step 2 passes)
**Evidence already collected locally (loopback API, local PostgreSQL, synthetic FundingPips page, FundingPips never contacted):**
- #203 in Chromium: extension runtime 7/7, with sources reported.
- Payout matrix 15/15 on the #202 head, including unknown size and positions, the reported-size control, partial breaches, unconfirmed eligibility, and rapid switching.
- Polling recovery 7/7.
- Extension unit tests 13 and 6.

**Still needed: acceptance on the founder's own real account.** Load the #203 folder unpacked in the founder's browser and open the founder's own FundingPips account. Confirm all of the following:

| # | Check | Pass condition |
|---|---|---|
| A1 | Source reported | Within about 10 s the dashboard drops "Extension upgrade required" for that account. |
| A2 | Figures | Balance and equity match FundingPips. The size matches the account name on FundingPips, or reads "Size not confirmed". |
| A3 | Positions | Open positions match FundingPips. With none open, "No open positions" appears only after the page has actually shown an empty list. |
| A4 | Alerts | A limit alert, when the founder's own trading reaches one, reaches Telegram. Do not open or force trades to trigger one: if no limit is reached during acceptance, record A4 as not observed. |
| A5 | Isolation | A second linked account still shows its own figures. |

### Step 4: Distribute the extension (Authorization P, separate from all of the above)
1. Give the build a version users can see, e.g. `1.3`. #203's manifest still says `1.2`, which would make "did I upgrade?" impossible to answer. Bump it in a reviewed commit under this authorization.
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
1. **If no user has the #203 extension yet** (before Step 4):
   - Redeploy the previous known-good deployment on the provider.
   - No schema changes to undo. Rows written while #202 was live may hold nulls (balance, equity), which the earlier code already accepts.
   - Verify D1, D2 and D6 against the old SHA.
2. **If any user has the #203 extension:**
   - **Roll the extension back first (§4)**, or ask those users to switch the extension **off** in `chrome://extensions`.
   - Only then redeploy the old backend. Without #202 it would mark their open positions as closed and show $10K for an unknown size.
   - Where the extension can't be reverted in time, prefer a forward fix on top of #202 over a rollback.
3. In both cases, tell users that the dashboard figures return to the earlier behaviour.

## 6. Not covered by this plan
- A real Telegram delivery for an extension limit alert (A4 may stay unobserved).
- Chrome Web Store review.
- Any production write made in order to test.

# Independent re-review of #365 and backend corrections to #371

December 29, 2026 Pacific. Codex. Local Python 3.12 with isolated PostgreSQL 16, fake broker and synthetic identities. No production access, Telegram calls, trading, credentials, deployment, frontend changes or activation. These are engineering results only.

## #365 at fa78d7503461f2a179cc0975258601c3e6180c75

Reviewed the changes since 79bf1483 in enrollment, limiter, request ledger, routes, schema seed and tests. Local request tests used the PR's Match-Trader router in a minimal FastAPI app with the real SQL store. GitHub returned six successful workflows on this SHA.

**The two ceiling regressions pass.** Re-ran the [original counterexamples](2026-12-29-guardian-budget-and-telegram.md). Five submissions now sent 7, 14, 21, 28 and 30 cumulative reads instead of 35. Rotation at 30 now returned 503 without sending anything, previously 37. With the first account full, another user's valid key also received 503 without a call. An unrelated user could not disconnect the first account. The owner disconnected successfully and the local credential row disappeared without broker traffic. This does not revoke the provider key.

All 35 link tests passed, including a 200-second rehearsal with 14 processes, 211 mock departures and peaks of 30 total and 14 position reads per account in a rolling minute. 307 other targeted checks passed, including broker interlocks, cancellations, replay of reservations, late arrivals and restart boundaries. The first local run lacked the suite rate-limit reset fixture and PostgreSQL driver. The independent cancellation check was corrected to expect refusal of slot 30 after a cancelled request and 29 subsequent departures. The final runs include the missing dependencies.

An additional 60 seeds (655 through 714, 15 minutes each, three accounts, linking and restarts) simulated 346 kills and 334 overlaps. Maximum departures and modelled possible arrivals were 30 overall and 14 for positions. No simulated provider 429 without other clients. This relies on the assumed travel bound, shared database, and all callers using this limiter. Simulated writes do not imply the provider can implement an atomic stop change.

### New finding · fast monitoring startup loses a scheduled position read

**Changes needed.** In enrollment.py, _polls_lost returns zero before six recent position reads. A link following the fifth fast poll can reserve a position read even though all 14 are needed. The ownership conflict is checked after probing. Using the real limiter and PostgreSQL at 4.4-second intervals, both a successful link and a separate duplicate link (409) displaced poll 14 at about 57.2 seconds. The control delivered all 14. The duplicate test sent 34 requests across two accounts, 20 on A and 14 on B. No per-account ceiling breach. A refused poll can retry later. This is a priority defect, not a permanent loss of synchronization.

Claude should protect the startup window before the sixth sample, including across workers. Defer capability reads while the account may need the slot. Keep immediate local disconnect and retry behavior. Add the following regression in backend/tests using the repository's disposable PostgreSQL guards. Also test rotations, restarts and unrelated users. No live credentials.

```python
import asyncio
import time
from tests.test_matchtrader_api_db import ctx, run_db, connect, TOKEN_A, TOKEN_B, pytestmark
from tests.test_link_accounting import KEY_A, KEY_B, budget, rl

def test_fast_poll_start(ctx,monkeypatch):
    monkeypatch.setenv(rl.GLOBAL_PER_MINUTE_ENV, "30")
    ctx.broker.add_account(TOKEN_B,login="800002",platform_url="https://mtr.broker-one.example")
    async def scenario():
        from sqlalchemy import text
        from tests.mt_fakes import minute_passes
        assert (await connect(ctx)).status_code == 200
        assert (await connect(ctx,token=TOKEN_B)).status_code == 200
        # The setup minute has elapsed before fast monitoring begins.
        minute_passes()
        async with ctx.db.begin() as db:
            await db.execute(text("UPDATE mtapi_request_windows SET updated_at=NOW()-interval '15 minutes'"))
        ctx.broker.requests.clear()
        start = time.monotonic()
        refused = []
        a, b = budget(ctx, KEY_A), budget(ctx, KEY_B)
        async with ctx.factory(TOKEN_A,budget=a) as first, ctx.factory(TOKEN_B,budget=b) as control:
            for i in range(14):
                await asyncio.sleep(max(0,start+4.4*i-time.monotonic()))
                for client, counter, key in ((first,a,'A'),(control,b,'B')):
                    counter.set_fast_monitor(True)
                    try:
                        await client.positions()
                    except rl.BudgetExhausted:
                        refused.append((key,i+1))
                if i==4:
                    print('relink', (await connect(ctx)).status_code,flush=True)
        print('seconds',round(time.monotonic()-start,2),'refused',refused,flush=True)
        print('outbound',len(ctx.broker.requests),flush=True)
        assert not refused
    run_db(ctx,scenario)
```

A separate simulation using tests.stress_shared_stop with INTERVALS=(30,), seeds 655 through 674, 15 minutes per seed, conditional=False and restarts=False found five refused position checks among the model's clean accounts with linking and none without. Peak clean position gap went from 4.7 to 6.5 seconds and peak interval between ledger reads from 32.6 to 63.3 seconds. Timings vary between runs. With restarts, injected database faults and conditional=True in simulation only, the maximum gap reached 13.8 seconds with linking. Do not promise five-second monitoring or uninterrupted fresh evidence. Keep simultaneous edits blocked. These simulations do not establish provider safety.

## #371 at 8dbf7be88bafcb1956d19337427b8a212c8c7235

Codex implementation responding to [Claude's independent review](2026-12-29-pr371-review.md). Reproduced 45 passes and seven failures at 438ed705. On the new head all 52 independent cases and all 129 additional targeted checks passed (181 total). Local suite included nonce, PostgreSQL replay, lifecycle and ingestion security. The new test for stored names initially read mapping keys instead of values. The test was fixed before the final run.

1. Sessions now require a signed identity version. Historical pairings cannot match the new extension token hash namespace. Neither historical credentials nor account data were deleted. No automatic ownership transfer. New Telegram IDs must be positive integers with at most [52 significant bits](https://core.telegram.org/bots/api#user).
2. Read the signed display name without guessing how to split it. Preserve prior structured names when those fields are absent.
3. Require a single matching audience and a nonblank string subject. Reject a contradictory authorized party.
4. Offload verification and key retrieval from the event loop. Reuse the client and coalesce overlapping lookups by provider, key ID and algorithm. Verify signatures, claims and single-use login attempts independently. A simultaneous invalid signature remains refused.

**Cutover is disruptive.** Old sessions lack reliable issuer-path provenance. A coordinated release requires owner approval for all users to sign in again and re-pair extensions. Audit historical subject-keyed users and linked accounts privately first. Drain old workers and address rollback risks, since old versions can still recognize old credentials. Revoke prior pairings and ensure legacy sessions cannot revive before reverting. No activation until independent review and device acceptance. The #306 browser redirect requests an ID token fragment while [Telegram discovery](https://oauth.telegram.org/.well-known/openid-configuration) lists code. Follow [Telegram Login](https://core.telegram.org/bots/telegram-login) in a separately authorized client change. Test real profile and nonce claims, cancellation and A to B to A isolation. The provider controls the chooser.

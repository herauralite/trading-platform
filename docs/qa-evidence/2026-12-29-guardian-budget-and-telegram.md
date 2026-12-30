# Week 8 follow-up · 29 December 2026

Independent Codex review of #365 at `79bf1483f40bb2eadfcc0766a1dc9ce9aab4d9ea` relative to #364 at `715b0529`, including the timing correction since `553d0e39`. The 13 changed application files were checked against the GitHub head. Tests used isolated Python 3.12, disposable PostgreSQL 16.2, an isolated FastAPI router harness, simulated clients and synthetic identities. No production settings, account records or provider requests. All six hosted workflows passed at the reviewed head.

**Changes needed.** Both earlier timing findings pass. The account-wide ceiling in GUARDIAN_STOP_PREFLIGHT.md remains too strong. This affects link and rotation reads independently of whether stop changes are enabled. The direct stop adapter still refuses an unconditional update. Keep execution disabled.

## Reproduction with the existing fake broker

Run the following as a scratch pytest module under backend/tests against an empty local test database using the repository's disposable database guard. Both final bounds fail on 553d0e39 and 79bf1483. These are read calls. The limit of 30 is a local test setting.

```python
import time
import pytest
from tests.test_matchtrader_api_db import (
    ctx, run_db, connect, sync_engine, P, auth, ALICE, TOKEN_A, pytestmark
)

@pytest.mark.parametrize("operation", ["relink", "rotate"])
def test_shared_ceiling(ctx, monkeypatch, operation):
    monkeypatch.setenv("TALITRADE_MT_API_GLOBAL_PER_MINUTE", "30")

    async def scenario():
        start = time.monotonic()
        cid = (await connect(ctx)).json()["connection"]["id"]
        if operation == "relink":
            for _ in range(4):
                await connect(ctx)
        else:
            for _ in range(16):
                await sync_engine.sync_connection(
                    ctx.store, cid, client_factory=ctx.factory, live=True, history=True
                )
            assert len(ctx.broker.requests) == 30
            await ctx.http.post(f"{P}/{cid}/rotate", headers=auth(ALICE),
                                json={"token": TOKEN_A})
        assert time.monotonic() - start < 60
        departures = len(ctx.broker.requests)
        assert departures <= 30
    run_db(ctx, scenario)
```

- **Relinking** reached 7, 14, 21, 28, then 35 requests in 0.55 seconds. The first link returned 200. Each duplicate returned 409 after the reads.
- **Rotation** reached 30 through normal worker passes. Rotation returned 200 and brought the total to 37 in 1.73 seconds.
- In `routes._probe`, identity reads leave before the account is known. Failures at this stage can return without a charge. `AccountRateBudget.charge` records seven requests without first deciding whether they fit. Its successful accounting slows later polling but cannot undo the overrun. The connect throttle allows five attempts. The stress model does not cover this path.

**Claude handoff.** Reserve before dispatch when the account is known, including rotation. Serialize against overlapping workers using the same atomic budget. Cover duplicate links, cancellation, identity failure and mismatched tokens. For unknown identities explicitly account for discovery traffic or isolate enrollment from active monitoring. Reserving only the last five cannot enforce the first two. Do not advertise a hard account-wide bound while discovery traffic bypasses it. Preserve existing ownership checks, position priority, fail-closed behavior and stop locks.

## Timing and transport

- All 152 late-arrival and restart tests passed. Independent probes varied 40 worker offsets. The old code let a second process through 0.2 ms before the minute ended in all 40 cases. Separately, with a timeout followed by 29 successful reads, a fresh process could spend a 30th slot before the 20-second travel allowance ended in all 40 cases. The correction refused both sets and allowed use after expiry.
- Keep rounding up and counting from response headers for now. Counting from dispatch alone loses coverage for slow responses. Verify slow-response capacity separately. A 20-second grace period is a model assumption. The 10-second TCP user timeout is conditional on platform support and cannot bound downstream queues. Direct transport skips environment proxies. Verify direct egress in isolated QA before promoting. No production network or proxy test.
- The virtual PostgreSQL comparison exercises the real statements with a substituted timestamp. It checks consistency under the selected times. It cannot prove timing under real clock jumps or arbitrary scheduling delays. A separate local network namespace was unavailable, so the kernel packet-loss experiment was not independently repeated.

## Extended synthetic restart run

An additional 366 broker, reservation, shared stop and scheduling tests passed (518 focused repository tests total). The command `python -m tests.stress_shared_stop 60 60 restarts` exercised 180 synthetic account-hours, 1,646 process kills and 1,661 overlaps. In this workload, both departures and modeled arrivals peaked at 30 overall and 14 position reads per minute. This workload excludes the link and rotate reproductions above. The longest clean-account position gap was 10.7 seconds with restarts, and ledger age reached 63.9 seconds, beyond the 60-second freshness limit. Retain stale-data refusal.

The synthetic adapter deliberately allows unconditional changes. The simulator flagged one overwrite among 164 applied stop changes. This does not describe a real trade or a successful production write. Leave the actual adapter interlock in place. Capacity improvements do not resolve simultaneous manual edits.

## Telegram sign-in · separate draft #371

Backend-only delta `438ed705` on #306 `e826a574`. [Telegram's documented example](https://core.telegram.org/bots/telegram-login) distinguishes OIDC subject and numeric profile ID. The parent bound the session and workspace to the subject. The new code requires the verified top-level numeric profile ID and retains the signed subject and nonce requirements. There is no fallback to usernames or nested IDs.

Eleven regression cases failed on the parent. All 43 focused tests passed on the correction in an extracted FastAPI route harness with synthetic signatures, simulated signing key lookup and isolated SQLite/PostgreSQL. The A → B → A scenario uses identical handles and opposing subjects and checks the session, displayed identity and accounts each time. The initial combined harness omitted the repository's per-test rate-limit fixture. Restoring it fixed the test-only 429 responses.

Telegram owns the chooser. Its JS popup documents client ID, scope, language and nonce. No documented switch forces multi-account display. Before rollout, separately approve browser work, use the official popup with profile scope, keep the attempt secret in the originating tab, clear stale session data on switch, verify cancellation and two isolated users, and reconcile any historic subject-based records without automatic reassignment. No frontend edits, BotFather changes, mode switches or actual Telegram login. #306 is a separate, older integration candidate. Do not merge it automatically.

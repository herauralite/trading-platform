import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app import main
from tests.test_fundingpips_e2e import ALICE, bearer, ctx, pytestmark, run, session  # noqa: F401

A = "1000001"
async def view(c, user):
    return (await c.http.get("/extension/status", headers=session(user))).json()
def beat(account=A, at=None, **more):
    return {"accountId": account, "accountType": "2_step_phase1", "accountTypeSource": "reported", "accountSize": 100000, "accountSizeSource": "reported",
            "balance": 100000.0, "equity": 100000.0, "profit": 0.0, "timestamp": (at or datetime.now(timezone.utc)).isoformat(),
            "hasPositions": False, "openPositionCount": 0, "positions": []} | more


POSITION = dict(symbol="US30", direction="Buy", volume=1, openPrice=42000.5, profit=-5.0)


async def send(c, token, body):
    res = await c.http.post("/extension/data", headers=bearer(token), json=body)
    return res.status_code, res.json()

@pytest.mark.parametrize("what", ["scale-in", "replacement"])
def test_finding_B1_a_changed_entry_does_not_freeze_the_position(ctx, what):      # noqa: F811
    async def scenario():
        token = await ctx.pair(ALICE)
        await send(ctx, token, beat(hasPositions=True, openPositionCount=1, positions=[POSITION]))
        changed = dict(POSITION, openPrice=42050.5, volume=2 if what == "scale-in" else 1, profit=-900.0)
        for poll in range(5):
            await asyncio.sleep(0.01)
            await send(ctx, token, beat(hasPositions=True, openPositionCount=1, positions=[changed]))
            if poll == 0:
                assert not (await view(ctx, ALICE))["accounts"][A]["positionsReconciled"]
        row, = await ctx.q("SELECT size, average_entry, unrealized_pnl, is_active FROM positions")
        seen = (await view(ctx, ALICE))["accounts"][A]
        assert float(row["average_entry"]) == 42050.5 and row["is_active"]
        assert float(row["unrealized_pnl"]) == -900 and float(row["size"]) == changed["volume"]
        assert seen["positionsReconciled"] and seen["positions"][0]["openPrice"] == 42050.5
    run(ctx, scenario)


def test_finding_B2_a_close_without_a_result_is_not_reported_as_zero(ctx):      # noqa: F811
    async def scenario():
        token = await ctx.pair(ALICE)
        await send(ctx, token, beat(closedTrades=[dict(symbol="US30", direction="Buy", pnl=None, balanceAfter=None)]))
        assert len(ctx.telegram) == 1 and "Result unavailable" in ctx.telegram[0][1]
    run(ctx, scenario)

def test_failed_warning_retries_on_next_heartbeat(ctx):
    async def scenario():
        token = await ctx.pair(ALICE)
        ctx.telegram_failures = 1
        for count in (0, 1, 1):
            await asyncio.sleep(.01)
            await send(ctx, token, beat(alerts=[dict(type="daily_loss", level="critical", message="Daily loss")]))
            main.account_data_store.clear()
            assert len(ctx.telegram) == count
        assert ctx.telegram_attempts == 2
    run(ctx, scenario)

def test_equal_same_second_closes_remain_distinct_on_replay(ctx):
    async def scenario():
        token = await ctx.pair(ALICE)
        for index in (0, 1, 0, 1):
            res = await ctx.http.post("/extension/trade", headers=bearer(token), json=dict(
                accountId=A, source="scraper", closedAt="2026-12-02T10:00:00Z",
                symbol="US30", direction="Buy", pnl=-22, closeOccurrence=index))
            assert res.status_code == 200 and res.json()["persisted"]
        assert len(await ctx.q("SELECT id FROM trades")) == 2
    run(ctx, scenario)


def test_unreadable_poll_does_not_rearm_a_warning(ctx):
    async def scenario():
        token = await ctx.pair(ALICE)
        warning = dict(type="daily_loss", level="critical", message="Daily loss")
        for level in ("critical", None, "critical", "danger", "critical", "clear", "critical"):
            await asyncio.sleep(.01)
            if level is None:
                data = beat(balance=None, equity=None, alerts=[])
            elif level == "clear":
                data = beat(dailyLoss={"used": 0}, alerts=[])
            else:
                data = beat(alerts=[dict(warning, level=level)])
            assert (await send(ctx, token, data))[0] == 200
            main.account_data_store.clear()
        assert len(ctx.telegram) == 3
    run(ctx, scenario)


def test_tabs_share_daily_reference_and_recover_once(ctx):
    async def scenario():
        key = await ctx.pair(ALICE)
        for value in [100000, 95200, 95200, None, 95200, 100000, 95200]:
            status, reply = await send(ctx, key, beat(balance=value, equity=value, dailyLoss={
                "used": 0, "limit": 5000, "basis": "first_observed_utc"}))
            assert status == 200 and reply["dailyBasis"]["balance"] == 100000
            main.account_data_store.clear()
        assert len(ctx.telegram) == 2
        account = (await view(ctx, ALICE))["accounts"][A]
        assert account["dailyLoss"]["used"] == 4800
        assert "_dailyBasis" not in account and "_warningEpisodes" not in account
    run(ctx, scenario)

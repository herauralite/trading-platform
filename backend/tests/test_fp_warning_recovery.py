import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

import pytest

from app import main
from tests.test_fundingpips_e2e import ALICE, BOB, bearer, ctx, pytestmark, run, session  # noqa: F401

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
        for _ in range(5):
            await asyncio.sleep(0.01)
            await send(ctx, token, beat(hasPositions=True, openPositionCount=1, positions=[changed]))
        row, = await ctx.q("SELECT size, average_entry, unrealized_pnl, is_active FROM positions")
        seen = (await view(ctx, ALICE))["accounts"][A]
        print("stored after five polls", dict(row), "shown", seen["positions"], seen["openPositionCount"], seen.get("positionsReconciled"))
        spaces = (await ctx.http.get("/accounts/workspaces", headers=session(ALICE))).json()
        detail = (await ctx.http.get(f"/accounts/workspaces/{(await ctx.q('SELECT account_key FROM trading_accounts'))[0]['account_key']}", headers=session(ALICE))).json()
        print("workspace", json.dumps(detail)[:1500] if "42000.5" in json.dumps(detail) else "does not show it", len(json.dumps(spaces)))
        assert float(row["average_entry"]) == 42050.5 and row["is_active"]
        assert not seen["positionsReconciled"]
    run(ctx, scenario)


def test_finding_B2_a_close_without_a_result_is_not_reported_as_zero(ctx):      # noqa: F811
    async def scenario():
        token = await ctx.pair(ALICE)
        await send(ctx, token, beat(closedTrades=[dict(symbol="US30", direction="Buy", pnl=None, balanceAfter=None)]))
        print(ctx.telegram)
        assert not any("0.00" in m for _, m in ctx.telegram)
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

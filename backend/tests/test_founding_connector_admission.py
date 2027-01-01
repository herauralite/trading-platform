"""Private founding pilot rehearsal. Disposable DB and the existing scripted broker only."""
from tests.test_matchtrader_api_db import (
    ALICE, BOB, P, TOKEN_B, auth, connect, ctx, pytestmark, q, run_db, sync,
)


def test_founding_read_only_invitation_and_removal(ctx, monkeypatch):
    monkeypatch.setenv("TALITRADE_ORDER_EXECUTION", "disabled")
    monkeypatch.setenv("TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED", "false")
    monkeypatch.setenv("TALITRADE_GUARDIAN_PRO_HALT", "true")
    monkeypatch.setenv("TALITRADE_MT_API_CONNECT_ENABLED", "false")
    roster = "TALITRADE_MT_API_PILOT_USER_IDS"
    monkeypatch.setenv(roster, f" {ALICE}, {BOB}0 ")
    owner, outsider = auth(ALICE), auth(BOB)

    async def scenario():
        ctx.broker.add_account(TOKEN_B, login="800002", platform_url="https://mtr.broker-one.example")
        before = len(ctx.broker.requests)
        listing = await ctx.http.get(P, headers=outsider)
        assert listing.status_code == 200  # connector admission alone does not restrict sign-in
        assert listing.json()["service"]["accepting_connections"] is False
        refused = await connect(ctx, BOB, TOKEN_B)
        assert refused.status_code == 503 and TOKEN_B not in refused.text
        assert len(ctx.broker.requests) == before
        assert not await q(ctx,"SELECT 1 FROM mtapi_credentials")

        cid = (await connect(ctx)).json()["connection"]["id"]
        await sync(ctx, cid)
        url = f"{P}/{cid}"
        assert (await ctx.http.get(url+"/snapshot", headers=owner)).status_code == 200
        before = len(ctx.broker.requests)
        for suffix in ("snapshot", "trades", "progress", "sync", "reconciliation"):
            denied = await ctx.http.get(url+"/"+suffix, headers=outsider)
            assert denied.status_code == 404 and "700001" not in denied.text
        assert (await ctx.http.post(url+"/rotate",headers=outsider,json={"token":TOKEN_B})).status_code == 404
        assert (await ctx.http.delete(url,headers=outsider)).status_code == 404
        assert len(ctx.broker.requests) == before

        # Removal is two distinct actions. Confirm the existing session cannot
        # reconnect, and explicitly disconnect its existing connection.
        monkeypatch.setenv(roster, "")
        assert (await connect(ctx)).status_code == 503
        assert len(ctx.broker.requests) == before
        assert (await ctx.http.get(url+"/snapshot", headers=owner)).status_code == 200
        assert (await ctx.http.delete(url, headers=owner)).status_code == 200
        assert not await q(ctx,"SELECT 1 FROM mtapi_credentials")
        assert (await ctx.http.get(url+"/snapshot", headers=owner)).status_code == 404
        assert (await ctx.http.get(P,headers=owner)).json()["connections"] == []
        assert (await connect(ctx)).status_code == 503
        assert len(ctx.broker.requests) == before

    run_db(ctx, scenario)

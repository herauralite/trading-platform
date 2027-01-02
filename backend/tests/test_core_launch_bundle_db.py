"""QA only. Disposable member session, picker, pilot and broker-history checks."""
from copy import deepcopy


from app.services import telegram_limits as limits
from app.services.matchtrader_api import progress as pg
from tests import test_firm_reset_reference_db as support
from tests.test_matchtrader_api_db import ALICE, BOB, P, auth, ctx, pytestmark, run_db


def test_core_invite_picker_and_alert(ctx, monkeypatch):
    monkeypatch.setenv("TALITRADE_ACCOUNT_SETUP_ENABLED", "true")
    monkeypatch.setenv("TALITRADE_MT_API_INITIAL_BACKFILL_DAYS", "7")
    monkeypatch.setenv("TALITRADE_CORE_INVITATIONS", f"{ALICE}:1,{BOB}:1")
    monkeypatch.setenv(limits.DAILY_MEMBERS, ALICE)
    monkeypatch.setenv("TALITRADE_ACCOUNT_PROGRAM_USER_IDS", ALICE)
    ctx.broker.accounts[support.TOKEN_A]["details"]["brokerName"]="FundingPips"
    store = support.setup_store(ctx, monkeypatch)
    profile = deepcopy(support.HIGHER)
    profile["preset"] = dict(firm="fundingpips",program="2step_pro",version="2026-12-19")
    profile.pop("done")
    profile["evaluation"]["phaseTarget"]=dict(unit="percent",value="6")
    profile["firmRules"]["dailyLoss"]["value"]="3"
    profile["firmRules"].update(overall=dict(unit="percent",value="6",base="starting"),
                                overallMode="static",overallRef="lower")
    monkeypatch.setattr(support,"HIGHER",profile)

    async def scenario():
        await support.fresh_setup_table(ctx, store)
        cid, start, _ = await support._higher_account(ctx, monkeypatch, held=False)
        await support.rounds(ctx,5)
        url=f"{P}/{cid}/progress"
        session=auth(ALICE)
        async def daily():
            result=await ctx.http.get(url,headers=session)
            assert result.status_code==200
            return next(row for row in result.json()["rows"] if row["id"]=="daily_loss")
        assert (await ctx.http.get(url,headers=auth(BOB))).status_code==404
        row=await daily()
        assert row["reference"]["reset_conflict"] and not row["alert_eligible"]
        monkeypatch.setenv(pg.WINTER_RECORDS,f"{cid}:{ALICE}:1:{start.date()}")
        row=await daily()
        winter = "2026-12-27" <= str(start.date()) < "2027-03-01"
        assert row["alert_eligible"] is winter, row
        if winter:
            assert row["remaining"]=="1500.00" and row["reference"]["dashboard_reset_utc"]=="22:00"
        monkeypatch.delenv(pg.WINTER_RECORDS)
        assert not (await daily())["alert_eligible"]
        monkeypatch.setenv("TALITRADE_CORE_INVITATIONS",f"{BOB}:1")
        assert (await ctx.http.get(url,headers=session)).status_code==401

    run_db(ctx,scenario)

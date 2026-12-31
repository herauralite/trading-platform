"""Second independent round on the corrected #372, #373 and #374: what the corrections themselves may have changed.

Same harness as test_fp_review.py. ``test_open_*`` assert what a release needs and FAIL on the reviewed heads.
"""
import asyncio
from collections import Counter
import json
import os
from pathlib import Path

import pytest
from sqlalchemy import text

from app import main
from tests.test_fp_review import A, A2, ALICE, B, BOB, POSITION, RENDER, ROW, beat, bearer, broker, ctx, grid, history, pytestmark, run, send, session, stored, tab, trade, view  # noqa: F401

LEGACY = os.getenv("LEGACY_CONTENT_JS", "")


async def trades(c):
    return [dict(r) for r in await c.q("SELECT account_id, symbol, pnl, closed_at FROM trades ORDER BY closed_at, pnl")]


# ── results of a position ───────────────────────────────────────────────────
@pytest.mark.parametrize("pnl,value", [("-2,950.00", -2950), ("-$2,950.00", -2950), ("−2,950.00", None), ("(2,950.00)", None), ("-2.950,00", None), ("-2,950", -2950),
                                       ("-2\u00a0950.00", -2950), ("-2\u202f950.00", -2950), ("-12,950.75", -12950.75), ("-1,234,567.89", -1234567.89), ("-29,50.00", None), ("- 2,950.00", None)])
def test_a_result_is_read_whole_or_the_position_is_unknown(ctx, pnl, value):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(header="2-Step Master 100K", rows=[ROW(pnl=pnl)])) as me:
            sent, _ = await me.poll()
            print(repr(pnl), [p["profit"] for p in sent["positions"]], sent["hasPositions"], sent["riskPerTradeIdea"])
            if value is None:
                assert not sent["positions"] and sent["hasPositions"] is not False and sent["riskPerTradeIdea"] is None
            else:
                assert sent["positions"][0]["profit"] == value and sent["riskPerTradeIdea"]["floatingLoss"] == -value
    run(ctx, scenario)


# ── switching ───────────────────────────────────────────────────────────────
def test_open_R1_two_accounts_with_the_same_balance_are_both_read(ctx):      # noqa: F811
    """Two fresh 100K accounts. After a switch the second one shows exactly the first one's balance."""
    async def scenario():
        async with tab(ctx, ALICE, broker(A, rows=[ROW()])) as me:
            await me.poll()
            await me.show(broker(A2, rows=[ROW("XAUUSD", "Sell")]))
            seen = [(await me.poll())[0] for _ in range(6)]
            print("balances sent after the switch, six polls:", [s and s["balance"] for s in seen], "stored", await stored(ctx, A2))
            assert seen[-1]["balance"] == 100000 and await stored(ctx, A2)
    run(ctx, scenario)


def test_open_R1_no_warning_for_an_account_with_the_same_balance(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(A, header="2-Step Master 100K")) as me:
            await me.poll()
            await me.show(broker(A2, header="2-Step Master 100K", equity="97050.00", rows=[ROW(pnl="-2,950.00")]))
            for _ in range(4):
                sent, _ = await me.poll()
            print("alerts", sent["alerts"], "telegram", len(ctx.telegram), "balance", sent["balance"])
            assert sent["alerts"] and ctx.telegram
    run(ctx, scenario)


def test_open_R2_old_figures_that_moved_meanwhile_are_not_the_new_accounts(ctx):      # noqa: F811
    """The old panel books a close (100,000 becomes 99,400) in the moment the selector changes."""
    async def scenario():
        async with tab(ctx, ALICE, broker(A2, header="2-Step Phase 1 50K", balance="50000.00", equity="50000.00", profit="0.00")) as me:
            await me.poll()
            await me.show(broker(A, balance="100000.00", rows=[ROW()]))
            await me.poll()
            await me.show(broker(A2, header="2-Step Phase 1 50K", balance="99400.00", equity="99400.00", profit="0.00"))
            sent, _ = await me.poll()
            await me.show(broker(A2, header="2-Step Phase 1 50K", balance="50000.00", equity="50000.00", profit="0.00"))
            after, _ = await me.poll()
            print("for", sent["accountId"], sent["balance"], "| next", after["balance"], after["dailyLoss"], [a["type"] for a in after["alerts"]], "telegram", len(ctx.telegram))
            assert sent["balance"] is None and not after["alerts"]
    run(ctx, scenario)


def test_figures_that_arrive_late_are_taken_when_they_do(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(A, rows=[ROW()])) as me:
            await me.poll()
            for late in range(3):
                await me.show(broker(A2, header="2-Step Phase 1 50K", balance="100000.00", rows=[ROW()]))
                sent, _ = await me.poll()
                assert sent["balance"] is None and sent["positions"] == [] and not sent["alerts"] and sent["hasPositions"] is None
            await me.show(broker(A2, header="2-Step Phase 1 50K", balance="50000.00", equity="50000.00", rows=[ROW("XAUUSD", "Sell")]))
            sent, _ = await me.poll()
            assert sent["balance"] == 50000 and not sent["closedTrades"] and sent["dailyLoss"]["used"] == 0
            assert await stored(ctx, A) == {("US30", "Buy", 42000.5): True} and await stored(ctx, A2) == {("XAUUSD", "Sell", 42000.5): True} and not ctx.telegram
    run(ctx, scenario)


# ── history ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("equal", [False, True])
@pytest.mark.parametrize("height", [480])
def test_740_rows_arrive_once_and_again_change_nothing(ctx, equal, height):      # noqa: F811
    async def scenario():
        rows = [trade(n, pnl="-2,950.00" if equal else None, closed="02.12.2026 10:00:00" if equal else f"{1 + n // 60 % 28:02d}.11.2026 10:{n % 60:02d}:00") for n in range(740)]
        async with tab(ctx) as me:
            got = await history(me, grid(rows, height=height))
            assert len(got) == 740 and await me.page.evaluate("state.historyScraped") is True
            assert not equal or {float(r["pnl"]) for r in got} == {-2950}
        async with tab(ctx) as other:                               # a second computer that knows nothing
            assert len(await history(other, grid(rows, height=height))) == 740
    run(ctx, scenario)


@pytest.mark.parametrize("mark", ["top", "aria", "transform", "nothing"])
def test_open_R3_a_trade_closing_during_the_read_adds_one_row_not_a_page(ctx, mark):      # noqa: F811
    """Newest first: a new row on top pushes every other one down while the reader scrolls."""
    async def scenario():
        rows = [trade(n) for n in range(60)][::-1]
        async with tab(ctx) as me:
            await me.show(grid(rows, height=320))
            await me.page.evaluate(RENDER.replace('style="position:absolute;top:${(f+i)*40}px;height:40px"', {
                "top": 'style="position:absolute;top:${(f+i)*40}px;height:40px"', "aria": 'aria-rowindex="${f+i+1}" style="position:absolute;top:${(f+i)*40}px;height:40px"',
                "transform": 'style="position:absolute;height:40px;transform:translateY(${(f+i)*40}px)"', "nothing": 'style="position:absolute;height:40px;margin-top:${(f+i)*40}px"'}[mark])
                .replace("const rows=JSON", "let rows=JSON").replace("draw()}", "draw();window.add=r=>{rows=[r,...rows];s.style.height=rows.length*40+'px';draw()}}"))
            await me.page.evaluate("r=>{later(()=>add(r),5000);return ext.scrapeAndSyncHistory(ext.detectAccountConfig())}", trade(99))
            got = await trades(ctx)
            twice = {k: n for k, n in Counter(float(r["pnl"]) for r in got).items() if n > 1}
            print(mark, "stored", len(got), "of 61 at most, twice:", twice)
            assert not twice
    run(ctx, scenario)


def test_open_R4_the_order_of_the_list_does_not_change_which_copy_is_which(ctx):      # noqa: F811
    async def scenario():
        rows = [trade(5), trade(5), trade(6)]
        async with tab(ctx) as me:
            await history(me, grid(rows))
            assert len(await history(me, grid(rows[::-1]))) == 3
    run(ctx, scenario)


@pytest.mark.parametrize("zone", ["UTC", "America/Los_Angeles", "Asia/Tokyo"])
def test_update_from_legacy_preserves_ids_times_and_money(ctx, zone):
    from tests import test_fp_review as base
    from datetime import datetime, timezone
    assert LEGACY

    async def scenario():
        rows = [trade(n, closed=f"25.12.2026 10:00:{n:02d}") for n in range(40)]
        new, base.CONTENT = base.CONTENT, Path(LEGACY).read_text()
        try:
            async with tab(ctx, zone=zone) as me:
                await send(ctx, me.token, beat())
                # Capture actual browser output. Seed the old schema without
                # allowing a retired client through the new endpoint.
                await me.page.evaluate("""()=>{chrome.runtime.sendMessage=async m=>{
                    sent.push(m);return {ok:true,status:200,body:{persisted:true}}}}""")
                await history(me, grid(rows))
                payloads = await me.page.evaluate("sent.filter(m=>m.op==='trade').map(m=>m.payload)")
                assert len(payloads) == 40
                assert (await ctx.http.post("/extension/trade", headers=bearer(me.token), json=payloads[0])).status_code == 409
        finally:
            base.CONTENT = new
        await old_database(ctx)
        async with ctx.db.begin() as conn:
            for p in payloads:
                assert p["accountId"] == A and p["source"] == "scraper"
                await conn.execute(text("""INSERT INTO trades(account_id,symbol,direction,pnl,closed_at,source,connector_type)
                    VALUES (:accountId,:symbol,:direction,:pnl,:at,'scraper','fundingpips_extension')"""),
                    dict(p, at=datetime.fromisoformat(p["closedAt"])))
        query = "SELECT id,account_id,symbol,direction,pnl,closed_at FROM trades ORDER BY pnl"
        before = [dict(x) for x in await ctx.q(query)]
        expected = [dict(x, closed_at=datetime(2026,12,25,10,0,i,tzinfo=timezone.utc)) for i,x in enumerate(before)]
        assert len(before) == 40 and (before == expected) == (zone == "UTC")
        await script(ctx, "BEGIN;"+ MANIFEST + f"""INSERT INTO fp_provider_closes SELECT id,account_id,TIMESTAMPTZ '2026-12-25 10:00Z' + floor(pnl)*interval '1 second' FROM trades;
            INSERT INTO fp_reviewed_closes
            SELECT id,account_id,closed_at,'{zone}',TIMESTAMPTZ '2026-12-25 10:00Z' + floor(pnl)*interval '1 second' FROM trades;
            """ + MIGRATION.read_text().replace("BEGIN;", "", 1))
        assert [dict(x) for x in await ctx.q(query)] == expected
        for browser_zone in (zone, "Europe/Paris"):
            async with tab(ctx, zone=browser_zone) as me:
                assert len(await history(me, grid(rows))) == 40
                assert any(op == "trade" for op,_,_ in me.answers)
                assert all(code == 200 and body.get("persisted") for op,code,body in me.answers if op == "trade")
                assert [dict(x) for x in await ctx.q(query)] == expected
        async with tab(ctx, zone=zone) as me:
            assert len(await history(me, grid(rows + [trade(40)]))) == 41
    run(ctx, scenario)


MANIFEST = """CREATE TEMP TABLE fp_provider_closes(trade_id integer PRIMARY KEY, account_id text NOT NULL, displayed_utc timestamptz NOT NULL) ON COMMIT DROP;
CREATE TEMP TABLE fp_reviewed_closes(trade_id integer PRIMARY KEY, account_id text NOT NULL,
 original timestamptz NOT NULL, browser_zone text NOT NULL, canonical timestamptz NOT NULL) ON COMMIT DROP;
"""

# ── warnings ────────────────────────────────────────────────────────────────
CRITICAL = dict(type="daily_loss", level="critical", message="Daily loss critical")


def test_a_warning_arrives_once_from_two_tabs_and_after_a_failure(ctx):      # noqa: F811
    async def scenario():
        token = await ctx.pair(ALICE)
        ctx.telegram_failures = 1
        for _ in range(4):
            await asyncio.sleep(0.01)
            await asyncio.gather(*(send(ctx, token, beat(alerts=[CRITICAL])) for _ in range(3)))
        main.account_data_store.clear()                             # and after a restart
        await send(ctx, token, beat(alerts=[CRITICAL]))
        print("messages", len(ctx.telegram))
        assert len(ctx.telegram) == 1
    run(ctx, scenario)


@pytest.mark.parametrize("between", ["one unreadable poll", "back to danger", "nothing"])
def test_open_R5_a_warning_that_never_ended_is_not_told_again(ctx, between):      # noqa: F811
    """The level stays critical. One poll could not read the page, or the loss moved over the line and back."""
    async def scenario():
        token = await ctx.pair(ALICE)
        for n in range(6):
            await asyncio.sleep(0.01)
            odd = n % 2 and between != "nothing"
            alerts = [CRITICAL] if not odd else [] if between == "one unreadable poll" else [dict(CRITICAL, level="danger", message="Daily loss danger")]
            await send(ctx, token, beat(alerts=alerts, **(dict(balance=None, equity=None) if alerts == [] else {})))
        print(between, "->", len(ctx.telegram), "messages in six polls")
        assert len(ctx.telegram) <= (2 if between == "back to danger" else 1)
    run(ctx, scenario)


# ── position rows ───────────────────────────────────────────────────────────
def test_a_scale_in_updates_and_closes_nothing_and_flat_still_closes(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(rows=[ROW()])) as me:
            await me.poll()
            await me.show(broker(rows=[ROW(vol="2", price="42050.5", pnl="-900.00")]))
            sent, _ = await me.poll()
            row, = await ctx.q("SELECT size, average_entry, unrealized_pnl, is_active FROM positions")
            assert (float(row["size"]), float(row["average_entry"]), float(row["unrealized_pnl"]), row["is_active"]) == (2, 42050.5, -900, True)
            assert not ctx.telegram and not sent["closedTrades"]
            seen = (await view(ctx, ALICE))["accounts"][A]
            print("view", seen["openPositionCount"], seen["positions"], seen.get("positionsReconciled"))
            await me.poll()
            await me.show(broker(rows=[], balance="99100.00"))
            await me.poll()
            assert not any((await stored(ctx, A)).values())
    run(ctx, scenario)


def test_two_legs_on_one_side_with_one_changed_entry_guess_nothing(ctx):      # noqa: F811
    async def scenario():
        token = await ctx.pair(ALICE)
        legs = [dict(POSITION), dict(POSITION, openPrice=42100.5)]
        await send(ctx, token, beat(hasPositions=True, openPositionCount=2, positions=legs))
        await asyncio.sleep(0.01)
        await send(ctx, token, beat(hasPositions=True, openPositionCount=2, positions=[legs[0], dict(legs[1], openPrice=42200.5, volume=2)]))
        rows = await ctx.q("SELECT average_entry, is_active FROM positions ORDER BY 1")
        print([(float(r["average_entry"]), r["is_active"]) for r in rows])
        assert float(rows[0]["average_entry"]) == 42000.5 and rows[0]["is_active"]
    run(ctx, scenario)


# ── the database change ─────────────────────────────────────────────────────
MIGRATION = Path(__file__).parents[1] / "migrations/fp_close_occurrence.sql"
OLD = """ALTER TABLE trades DROP CONSTRAINT IF EXISTS trades_dedup; ALTER TABLE trades DROP COLUMN IF EXISTS close_occurrence;
ALTER TABLE trades ADD CONSTRAINT trades_dedup UNIQUE (account_id, symbol, direction, closed_at, pnl)"""


async def script(c, sql):
    async with c.db.connect() as conn:
        driver = (await conn.get_raw_connection()).driver_connection
        try:
            await driver.execute(sql)
        finally:
            if driver.is_in_transaction():
                await driver.execute("ROLLBACK")


async def old_database(c):
    await script(c, OLD)
    main.account_data_store.clear()


BODY = dict(accountId=A, symbol="US30", direction="Buy", volume=1, openPrice=1.0, closePrice=2.0, pnl=-2950.0, closedAt="2026-12-02T10:00:00.000Z", source="scraper")


async def post(c, token, **more):
    try:
        res = await c.http.post("/extension/trade", headers=bearer(token), json=BODY | more)
        return res.status_code
    except Exception as exc:
        return type(exc).__name__


def test_the_database_change_keeps_rows_and_takes_equal_closes(ctx):      # noqa: F811
    async def scenario():
        token = await ctx.pair(ALICE)
        await send(ctx, token, beat())
        await old_database(ctx)
        async with ctx.db.begin() as conn:
            for n in range(500):
                await conn.execute(text("INSERT INTO trades(account_id,symbol,direction,pnl,closed_at,source) VALUES (:a,'US30','Buy',:p,'2026-12-01 10:00Z','scraper')"), dict(a=A, p=float(n)))
        before = await ctx.q("SELECT md5(string_agg(concat_ws('|',id,account_id,symbol,pnl,closed_at),',' ORDER BY id)) AS h, count(*) AS n FROM trades")
        await main.ensure_trades_table()                            # the new backend starts before the script was run
        assert not await ctx.q("SELECT 1 FROM information_schema.columns WHERE table_name='trades' AND column_name='close_occurrence'")
        print("new backend on the old table:", await post(ctx, token), await post(ctx, token, closeOccurrence=1))
        await script(ctx, "BEGIN;" + MANIFEST + """INSERT INTO fp_provider_closes SELECT id,account_id,'2026-12-01 10:00Z' FROM trades; INSERT INTO fp_reviewed_closes SELECT id,account_id,closed_at,'UTC',closed_at FROM trades;""" + MIGRATION.read_text().replace("BEGIN;", "", 1))
        assert await ctx.q("SELECT md5(string_agg(concat_ws('|',id,account_id,symbol,pnl,closed_at),',' ORDER BY id)) AS h, count(*) AS n FROM trades") == before
        assert [await post(ctx, token, closeOccurrence=n) for n in (0, 1, 0, 1, 1)] == [200] * 5
        assert (await ctx.q("SELECT count(*) AS n FROM trades WHERE pnl=-2950"))[0]["n"] == 2
        await main.ensure_trades_table()
        try:
            await script(ctx, MIGRATION.read_text())
            again = "accepted"
        except Exception as exc:
            again = type(exc).__name__
        assert again != "accepted"
        async with ctx.db.connect() as conn:                    # refused as a whole
            assert await conn.scalar(text("SELECT count(*) FROM trades")) == 502
        print("the script a second time:", again)
        # The statement the previous backend uses.
        try:
            async with ctx.db.begin() as conn:
                await conn.execute(text("INSERT INTO trades(account_id,symbol,direction,pnl,closed_at) VALUES ('x','US30','Buy',1,now()) ON CONFLICT (account_id, symbol, direction, closed_at, pnl) DO NOTHING"))
            back = "works"
        except Exception as exc:
            back = type(exc.orig).__name__
        print("the previous backend on the new table:", back)
        assert back != "works"
    run(ctx, scenario)


@pytest.mark.parametrize("bad", [-1, 10000, True, "1", 1.5])
def test_an_occurrence_is_a_small_number_of_a_dated_scraped_trade(ctx, bad):      # noqa: F811
    async def scenario():
        token = await ctx.pair(ALICE)
        await send(ctx, token, beat())
        assert await post(ctx, token, closeOccurrence=bad) == 422
        for change in (dict(source="realtime"), dict(closedAt=None), dict(symbol=None)):
            assert await post(ctx, token, closeOccurrence=1, **change) == 422
        assert not await ctx.q("SELECT 1 FROM trades")
    run(ctx, scenario)


def test_nobody_writes_into_somebody_elses_account(ctx):      # noqa: F811
    async def scenario():
        alice, bob = await ctx.pair(ALICE), await ctx.pair(BOB)
        await send(ctx, alice, beat(hasPositions=True, openPositionCount=1, positions=[POSITION]))
        await send(ctx, bob, beat(account=B))
        before = await stored(ctx, A)
        assert await post(ctx, bob, closeOccurrence=1) == 403 and (await send(ctx, bob, beat(alerts=[CRITICAL])))[0] == 403
        assert await stored(ctx, A) == before and not ctx.telegram and not await ctx.q("SELECT 1 FROM trades")
        assert A not in json.dumps(await view(ctx, BOB)) and B not in json.dumps(await view(ctx, ALICE))
        await send(ctx, bob, beat(account=B, alerts=[CRITICAL]))
        assert [str(chat) for chat, _ in ctx.telegram] == [BOB]
    run(ctx, scenario)




def test_open_R5_in_the_browser_an_unreadable_moment_does_not_repeat_the_warning(ctx):      # noqa: F811
    """The balance is a dash while the page redraws. The loss never changed."""
    async def scenario():
        low = broker(balance="90500.00", equity="90500.00", profit="0.00")
        async with tab(ctx, ALICE, low) as me:
            for _ in range(5):
                await me.show(low)
                await me.poll()
                await me.show(broker(balance="--", equity="--", profit="0.00"))
                await me.poll()
            print("ten polls, messages:", Counter(m.split("\n")[0] for _, m in ctx.telegram))
            assert len(ctx.telegram) == 1
    run(ctx, scenario)


@pytest.mark.parametrize("case", ["no_manifest", "stale", "wrong_zone", "collision", "mixed"])
def test_cutover_rollback_and_scope(ctx, case):
    from datetime import datetime, timezone
    async def scenario():
        await old_database(ctx)
        await script(ctx, """INSERT INTO trades(account_id,symbol,direction,pnl,closed_at,source,connector_type) VALUES
        ('A','DJI30','Buy',-20,'2026-07-01 17:00Z','scraper','fundingpips_extension'),
        ('B','DJI30','Buy',-20,'2026-07-01 01:00Z','scraper','fundingpips_extension'),
        ('A','DJI30','Buy',-20,'2026-07-01 10:00Z','realtime','fundingpips_extension'),
        ('C','DJI30','Buy',-20,'2026-07-01 17:00Z','scraper','other');""")
        sql = "SELECT id,account_id,source,closed_at,pnl FROM trades ORDER BY id"
        before = [dict(r) for r in await ctx.q(sql)]
        evidence = MANIFEST + """INSERT INTO fp_provider_closes SELECT id,account_id,\'2026-07-01 10:00Z\' FROM trades WHERE connector_type=\'fundingpips_extension\' AND source=\'scraper\'; INSERT INTO fp_reviewed_closes
        SELECT id,account_id,closed_at,CASE WHEN account_id='A' THEN 'America/Los_Angeles' ELSE 'Asia/Tokyo' END,
        '2026-07-01 10:00Z' FROM trades WHERE connector_type='fundingpips_extension' AND source='scraper';"""
        if case == "no_manifest":
            evidence = ""
        if case == "stale":
            evidence += "UPDATE fp_reviewed_closes SET original=original+interval '1 second';"
        if case == "wrong_zone":
            evidence += "UPDATE fp_reviewed_closes SET browser_zone='UTC';"
        if case == "mixed":
            # Remove the conflict while retaining an unrelated realtime trade.
            await script(ctx, "UPDATE trades SET pnl=5 WHERE source='realtime'")
            before = [dict(r) for r in await ctx.q(sql)]
        change = MIGRATION.read_text().replace("BEGIN;", "BEGIN;"+evidence, 1)
        if case == "mixed":
            await script(ctx, change)
            assert [dict(r) for r in await ctx.q(sql)] == [
                dict(r,closed_at=datetime(2026,7,1,10,tzinfo=timezone.utc)) if i < 2 else r
                for i,r in enumerate(before)]
        else:
            from asyncpg import PostgresError
            with pytest.raises(PostgresError) as err:
                await script(ctx, change)
            assert err.value.sqlstate == ("23505" if case == "collision" else "P0001")
            assert [dict(r) for r in await ctx.q(sql)] == before
            assert not await ctx.q("SELECT 1 FROM information_schema.columns WHERE table_name='trades' AND column_name='close_occurrence'")
            assert await ctx.q("SELECT 1 FROM pg_constraint WHERE conname='trades_dedup' AND array_length(conkey,1)=5")
    run(ctx, scenario)


def test_cutover_can_defer_undated_login_without_blocking_another(ctx):
    async def scenario():
        await old_database(ctx)
        await script(ctx, """INSERT INTO trades(account_id,symbol,direction,pnl,closed_at,source) VALUES
            ('U','DJI30','Buy',-10,NULL,'scraper'),('V','DJI30','Buy',5,'2026-07-01 17:00Z','scraper');""")
        evidence = MANIFEST + """CREATE TEMP TABLE fp_defer(account_id text PRIMARY KEY);
            INSERT INTO fp_defer VALUES ('U');
            INSERT INTO fp_provider_closes SELECT id,account_id,'2026-07-01 10:00Z' FROM trades WHERE account_id='V';
            INSERT INTO fp_reviewed_closes SELECT id,account_id,closed_at,'America/Los_Angeles','2026-07-01 10:00Z' FROM trades WHERE account_id='V';"""
        await script(ctx, MIGRATION.read_text().replace("BEGIN;", "BEGIN;"+evidence, 1))
        assert await ctx.q("SELECT 1 FROM fp_history_holds WHERE account_id='U'")
        assert await ctx.q("SELECT 1 FROM trades WHERE account_id='U' AND closed_at IS NULL")
        assert await ctx.q("SELECT 1 FROM trades WHERE account_id='V' AND closed_at='2026-07-01 10:00Z'")
    run(ctx, scenario)

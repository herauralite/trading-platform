"""Third independent round. How else a provider's page can behave, and what two open pages do to each other.

``test_open_*`` assert what a release needs. Same harness as test_fp_review.py."""
import asyncio
from collections import Counter
import json

import pytest

from app import main
from tests.test_fp_review import A, A2, ALICE, B, BOB, RENDER, ROW, beat, bearer, broker, ctx, grid, history, pytestmark, run, send, stored, tab, trade, view  # noqa: F401
from tests.test_fp_recheck import CRITICAL, trades

SMALL = dict(header="2-Step Phase 1 50K", balance="50000.00", equity="50000.00", profit="0.00")


async def write(me, html):
    """The provider keeps its elements and changes what they say, as Angular and React do."""
    await me.page.evaluate("""h=>{const n=new DOMParser().parseFromString(h,'text/html');
        for(const t of ['header','pre']) document.querySelector(t).textContent=n.querySelector(t).textContent}""", html)


def split(account, balance, rows=(), size="100K"):
    """The login is in the page header, the figures are in a panel of their own."""
    return (f"<header>2-Step Phase 1 {size}\nAccount {account}</header><section><pre>Balance {balance}\nEquity {balance}\nProfit 0.00\nOpen Positions\n{len(rows)}\n" + "\n".join(rows) + "</pre></section>")


# ── a switch that must end ──────────────────────────────────────────────────
@pytest.mark.parametrize("balance", ["50000.00", "48750.25"])
def test_open_S1_a_page_that_keeps_its_elements_is_read_after_a_switch(ctx, balance):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(A, rows=[ROW()])) as me:
            await me.poll()
            await write(me, broker(A2, **{**SMALL, "balance": balance, "equity": balance}, rows=[ROW("XAUUSD", "Sell")]))
            seen = [(await me.poll())[0] for _ in range(8)]
            print("reused elements, balances in eight polls:", [s and s["balance"] for s in seen])
            assert seen[-1]["balance"] == float(balance)
    run(ctx, scenario)


def test_open_S1_and_its_warning_comes(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(A)) as me:
            await me.poll()
            low = broker(A2, header="2-Step Master 50K", balance="45200.00", equity="45200.00", profit="0.00")
            await write(me, low)
            for _ in range(8):
                sent, _ = await me.poll()
            kept = len(ctx.telegram)
            async with tab(ctx, ALICE, low) as fresh:           # the same page after a reload: the warning does exist
                await fresh.poll(), await fresh.poll()
            print("alerts", sent["alerts"], "telegram without a reload", kept, "with one", len(ctx.telegram))
            assert len(ctx.telegram) and kept
    run(ctx, scenario)


def test_open_S1_what_the_dashboard_says_meanwhile(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(A, rows=[ROW()])) as me:
            await me.poll()
            await write(me, broker(A2, **SMALL))
            for _ in range(8):
                await me.poll()
            seen = (await view(ctx, ALICE))["accounts"]
            print("dashboard:", {k: {x: v.get(x) for x in ("balance", "connected", "fresh", "status", "stale", "last_updated", "last_attempt_at")} for k, v in seen.items()}, "requests sent", len(me.answers))
    run(ctx, scenario)


def test_open_S5_a_second_tab_or_a_reload(ctx):      # noqa: F811
    """One computer, the page reloaded after the loss."""
    async def scenario():
        async with tab(ctx, ALICE, broker()) as first:
            await first.poll()
            low = broker(balance="95200.00", equity="95200.00", profit="0.00")
            await first.show(low)
            before, _ = await first.poll()
        async with tab(ctx, ALICE, low) as again:
            after, _ = await again.poll()
            print("daily loss before the reload", before["dailyLoss"]["used"], "after it", after["dailyLoss"]["used"], "overall", after["overallLoss"]["used"])
            assert after["dailyLoss"]["used"] in (4800, None)
    run(ctx, scenario)


def test_open_S2_a_page_with_the_login_in_its_header_is_read_after_a_switch(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, split(A, "100000.00", [ROW()])) as me:
            first, _ = await me.poll()
            await me.show(split(A2, "50000.00", [ROW("XAUUSD", "Sell")], "50K"))
            seen = [(await me.poll())[0] for _ in range(8)]
            print("login in the header: first", first["balance"], "after the switch", [s and s["balance"] for s in seen])
            assert first["balance"] == 100000 and seen[-1]["balance"] == 50000
    run(ctx, scenario)


def test_going_back_to_the_first_account_is_never_a_false_close(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(A, rows=[ROW()])) as me:
            await me.poll()
            for _ in range(3):
                await me.show(broker(A2, **SMALL, rows=[ROW("XAUUSD", "Sell")]))
                await me.poll(), await me.poll()
                await me.show(broker(A, rows=[ROW()]))
                await me.poll(), await me.poll()
            assert await stored(ctx, A) == {("US30", "Buy", 42000.5): True} and await stored(ctx, A2) == {("XAUUSD", "Sell", 42000.5): True}
            assert not ctx.telegram and not await trades(ctx)
    run(ctx, scenario)


# ── the wrong figures ───────────────────────────────────────────────────────
@pytest.mark.parametrize("reuse", [False, True])
def test_open_S3_the_figures_arrive_before_the_name(ctx, reuse):      # noqa: F811
    """Everything already is the 50K account, only the login still says the 100K one."""
    async def scenario():
        async with tab(ctx, ALICE, broker(A, rows=[ROW()])) as me:
            put = (lambda h: write(me, h)) if reuse else me.show
            await me.poll()
            await put(broker(A, **SMALL, rows=[ROW("XAUUSD", "Sell")]))
            sent, _ = await me.poll()
            await put(broker(A2, **SMALL, rows=[ROW("XAUUSD", "Sell")]))
            await me.poll()
            print("for", sent["accountId"], sent["balance"], "daily", sent["dailyLoss"]["used"], [a["type"] + ":" + a["level"] for a in sent["alerts"]], "telegram", [m.split("\n")[0] for _, m in ctx.telegram], await stored(ctx, A))
            assert not sent["alerts"] and not ctx.telegram and await stored(ctx, A) == {("US30", "Buy", 42000.5): True}
    run(ctx, scenario)


@pytest.mark.parametrize("polls", [1, 2, 3])
def test_open_S4_a_new_panel_with_the_new_name_and_old_figures(ctx, polls):      # noqa: F811
    """The panel is drawn again with the new login at once and the figures of the old one until they load."""
    async def scenario():
        async with tab(ctx, ALICE, broker(A2, **SMALL)) as me:
            await me.poll()
            await me.show(broker(A, rows=[ROW()]))
            await me.poll(), await me.poll()
            await me.show(broker(A2, header=SMALL["header"], balance="99400.00", equity="99400.00", profit="0.00", rows=[ROW()]))
            seen = [(await me.poll())[0]["balance"] for _ in range(polls)]
            await me.show(broker(A2, **SMALL))
            for _ in range(3):
                after, _ = await me.poll()
            print(polls, "polls of old figures:", seen, "then", after["balance"], "daily", after["dailyLoss"]["used"], "telegram", [m.split("\n")[0] for _, m in ctx.telegram])
            assert not any(seen) and not ctx.telegram
    run(ctx, scenario)


# ── closes ──────────────────────────────────────────────────────────────────
def test_partial_closes_and_a_change_of_everything_at_once(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(rows=[ROW(vol="3")])) as me:
            await me.poll()
            for vol, balance in (("2", "99900.00"), ("1", "99700.00")):
                await me.show(broker(balance=balance, rows=[ROW(vol=vol)]))
                sent, _ = await me.poll()
                row, = await ctx.q("SELECT size, is_active FROM positions")
                assert (float(row["size"]), row["is_active"]) == (float(vol), True) and not sent["closedTrades"]
            # One closes and another opens between two polls.
            await me.show(broker(balance="99600.00", rows=[ROW("XAUUSD", "Sell")]))
            sent, _ = await me.poll()
            print("close and open:", sent["closedTrades"], await stored(ctx, A))
            assert await stored(ctx, A) == {("US30", "Buy", 42000.5): False, ("XAUUSD", "Sell", 42000.5): True}
            assert len(ctx.telegram) == len(sent["closedTrades"]) <= 1
            # Three close together: nobody can say which made what.
            three = [ROW("NAS100", "Buy", price=str(21000 + n)) for n in range(2)] + [ROW("XAUUSD", "Sell")]
            await me.show(broker(balance="99600.00", rows=three))
            await me.poll()
            before = len(ctx.telegram)
            await me.show(broker(balance="98000.00"))
            sent, _ = await me.poll()
            assert not sent["closedTrades"] and len(ctx.telegram) == before and not any((await stored(ctx, A)).values())
    run(ctx, scenario)


# ── warnings ────────────────────────────────────────────────────────────────
def test_open_S5_two_open_pages_do_not_repeat_a_warning(ctx):      # noqa: F811
    """The same account on two computers. The second was opened after the loss, so it knows no loss today."""
    async def scenario():
        async with tab(ctx, ALICE, broker()) as first:
            await first.poll()
            low = broker(balance="95200.00", equity="95200.00", profit="0.00")
            await first.show(low)
            async with tab(ctx, ALICE, low) as second:
                for _ in range(6):
                    a, _ = await first.poll()
                    b, _ = await second.poll()
            kinds = Counter(m.split("\n")[0] for _, m in ctx.telegram)
            print("daily loss known to the first", a["dailyLoss"]["used"], "to the second", b["dailyLoss"]["used"], "messages in six rounds:", dict(kinds))
            assert max(kinds.values()) == 1
    run(ctx, scenario)


def test_each_level_once_and_again_after_a_real_recovery(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(balance="100000.00", equity="100000.00", profit="0.00")) as me:
            at = lambda v: broker(balance=f"{v}.00", equity=f"{v}.00", profit="0.00")      # noqa: E731
            counts = []
            for value in (100000, 97400, 97300, 95900, 95400, 95300, 95900, 95400, "--", 95400, 97400, 100000, 97400):
                await me.show(at(value) if value != "--" else broker(balance="--", equity="--", profit="--"))
                await me.poll()
                counts.append(sum("DAILY" in m for _, m in ctx.telegram))
                if value == 95300:
                    main.account_data_store.clear()
            print("daily messages after each poll", counts)
            assert counts == [0, 1, 1, 2, 3, 3, 3, 3, 3, 3, 3, 3, 4]
    run(ctx, scenario)


def test_the_receipts_are_not_shown_to_anybody_else(ctx):      # noqa: F811
    async def scenario():
        await send(ctx, await ctx.pair(ALICE), beat(alerts=[CRITICAL]))
        print("own view carries the internal field:", "_warningEpisodes" in json.dumps(await view(ctx, ALICE)))
        assert A not in json.dumps(await view(ctx, BOB))
    run(ctx, scenario)


# ── lists ───────────────────────────────────────────────────────────────────
def test_open_S6_a_list_that_loads_more_while_scrolling_is_read(ctx):      # noqa: F811
    """The provider asks for the next rows when the end comes near. The list gets longer, nothing moves."""
    async def scenario():
        rows = [trade(n) for n in range(60)]
        async with tab(ctx) as me:
            await me.show(grid(rows))
            await me.page.evaluate(RENDER.replace("const rows=JSON.parse(document.getElementById('rows').textContent)", "const all=JSON.parse(document.getElementById('rows').textContent)")
                                   .replace(",late=", ";let rows=all.slice(0,20);const late=", 1)
                                   .replace("v.addEventListener('scroll',()=>{", "v.addEventListener('scroll',()=>{if(rows.length<all.length&&v.scrollTop+v.clientHeight>rows.length*40-120){rows=all.slice(0,rows.length+20);s.style.height=rows.length*40+'px'}"))
            for n in range(3):
                await me.page.evaluate("()=>ext.scrapeAndSyncHistory(ext.detectAccountConfig())")
                print("read", n + 1, "stored", len(await trades(ctx)), "complete", await me.page.evaluate("state.historyScraped"))
            assert len(await trades(ctx)) == 60
    run(ctx, scenario)


@pytest.mark.parametrize("mark", ["top", "aria", "nothing"])
@pytest.mark.parametrize("moves", [1, 2, 9])
def test_trades_closing_during_the_read_are_never_stored_twice(ctx, mark, moves):      # noqa: F811
    async def scenario():
        rows = [trade(n) for n in range(60)][::-1]
        async with tab(ctx) as me:
            await me.show(grid(rows, height=320))
            await me.page.evaluate(RENDER.replace('style="position:absolute;top:${(f+i)*40}px;height:40px"', {
                "top": 'style="position:absolute;top:${(f+i)*40}px;height:40px"', "aria": 'aria-rowindex="${f+i+1}" style="position:absolute;margin-top:${(f+i)*40}px;height:40px"',
                "nothing": 'style="position:absolute;height:40px;margin-top:${(f+i)*40}px"'}[mark])
                .replace("const rows=JSON", "let rows=JSON").replace("draw()}", "draw();window.add=r=>{rows=[r,...rows];s.style.height=rows.length*40+'px';draw()}}"))
            await me.page.evaluate("([r,n])=>{let i=0;const go=()=>{if(i<n){add({...r,v:[...r.v.slice(0,4),String(900+i)+'.25']});i++;later(go,5200)}};later(go,4000);return ext.scrapeAndSyncHistory(ext.detectAccountConfig())}", [trade(99), moves])
            got = Counter(float(r["pnl"]) for r in await trades(ctx))
            print(mark, moves, "stored", sum(got.values()), "twice", [k for k, v in got.items() if v > 1], "complete", await me.page.evaluate("state.historyScraped"))
            assert not [k for k, v in got.items() if v > 1]
            if moves < 9:           # quiet again: the next read brings everything
                await me.page.evaluate("()=>ext.scrapeAndSyncHistory(ext.detectAccountConfig())")
                got = Counter(float(r["pnl"]) for r in await trades(ctx))
                assert len(got) == sum(got.values()) == 60 + moves
    run(ctx, scenario)


def test_nobody_reaches_another_persons_account_by_a_switch(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(A, rows=[ROW()])) as alice, tab(ctx, BOB, broker(B, **SMALL)) as bob:
            await alice.poll(), await bob.poll()
            for _ in range(2):
                await bob.show(broker(A, balance="1.00", equity="1.00", rows=[]))
                await bob.poll(), await bob.poll()
            seen = await view(ctx, ALICE)
            assert seen["accounts"][A]["balance"] == 100000 and await stored(ctx, A) == {("US30", "Buy", 42000.5): True} and not ctx.telegram
            assert A not in json.dumps(await view(ctx, BOB)) and {s for o, s, _ in bob.answers if o == "data"} <= {200, 403}
    run(ctx, scenario)


assert asyncio and bearer and history

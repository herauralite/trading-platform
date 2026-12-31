"""Fourth independent round on #372 and #374. The page changes in ways the earlier probes did not try.

ENGINE=webkit runs every page in WebKitGTK through WebDriver, otherwise Chromium. ``test_open_*`` assert what a release needs."""
import asyncio
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

import pytest
from sqlalchemy import text

from app import main
from tests import test_fp_review as base
from tests.test_fp_review import A, A2, ALICE, B, BOB, RENDER, ROW, beat, bearer, broker, ctx, grid, history, pytestmark, run, send, stored, tab, trade, view  # noqa: F401
from tests.test_fp_recheck import trades
from tests.test_fp_third import split, write

LEGACY = Path(os.environ["LEGACY_CONTENT_JS"]).read_text()
P100, P50 = "2-Step Phase 1 100K", "2-Step Phase 1 50K"
GOLD, DOW, NAS = ROW("XAUUSD", "Sell"), ROW(), ROW("NAS100", "Buy", price="21000.25")


def acc(who, balance, *rows, header=P100):
    v = f"{balance:.2f}"
    return broker(who, header=header, balance=v, equity=v, profit="0.00", rows=list(rows))


def title(c):
    return [m.split("\n")[0] for _, m in c.telegram]


async def put(me, html, reuse):
    await (write(me, html) if reuse else me.show(html))


async def nothing_false(c, *accounts):
    """No message, no closed position, no trade."""
    got = {a: await stored(c, a) for a in accounts}
    closed = {a: [k[0] for k, on in v.items() if not on] for a, v in got.items()}
    assert not c.telegram and not any(closed.values()), (title(c), closed)
    assert not await trades(c)


both = pytest.mark.parametrize("reuse", [False, True], ids=["redrawn", "reused"])


# ── the figures first, the whole header late ────────────────────────────────
@both
@pytest.mark.parametrize("polls", [1, 3])
def test_open_T1_other_size_whole_header_late(ctx, reuse, polls):      # noqa: F811
    """100K to 50K. Login and size are one line, so both are late together. Earlier rounds only tried a late login under a new size."""
    async def scenario():
        async with tab(ctx, ALICE, acc(A, 100000, DOW)) as me:
            await me.poll()
            await put(me, acc(A, 50000, GOLD), reuse)
            seen = [(await me.poll())[0] for _ in range(polls)]
            await put(me, acc(A2, 50000, GOLD, header=P50), reuse)
            for _ in range(3):
                last, _ = await me.poll()
            print("under the old name:", [s and s["balance"] for s in seen], "then", last["accountId"], last["balance"], "| telegram", title(ctx), "| stored", await stored(ctx, A))
            assert last["balance"] == 50000
            await nothing_false(ctx, A, A2)
    run(ctx, scenario)


@both
@pytest.mark.parametrize("other", [94000, 99995])
def test_open_T2_same_size_figures_first(ctx, reuse, other):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, acc(A, 100000, DOW)) as me:
            await me.poll()
            await put(me, acc(A, other, GOLD), reuse)
            await me.poll()
            await put(me, acc(A2, other, GOLD), reuse)
            for _ in range(3):
                last, _ = await me.poll()
            print("telegram", title(ctx), "stored", await stored(ctx, A), "last", last["accountId"], last["balance"])
            assert last["balance"] == other
            if other == 94000:          # corrected: 6,000 below its size, the second account deserves this one message
                assert len(ctx.telegram) == 1 and "OVERALL LOSS 50%" in ctx.telegram[0][1] and f"Account: {A2}" in ctx.telegram[0][1] and A not in ctx.telegram[0][1]
                ctx.telegram.clear()
            await nothing_false(ctx, A, A2)
    run(ctx, scenario)


# ── the name first, old figures for a while ─────────────────────────────────
@both
@pytest.mark.parametrize("polls", [1, 2, 3, 6])
def test_open_T3_same_size_old_figures_stay(ctx, reuse, polls):      # noqa: F811
    """Two 100K accounts. The second was at 103,000 this morning, the first is at 97,000."""
    async def scenario():
        async with tab(ctx, ALICE, acc(A2, 103000, GOLD)) as me:
            await me.poll()
            await me.show(acc(A, 97000, DOW))
            await me.poll(), await me.poll()
            ctx.telegram.clear()
            await put(me, acc(A2, 97000, DOW), reuse)
            seen = [(await me.poll())[0] for _ in range(polls)]
            await put(me, acc(A2, 103000, GOLD), reuse)
            for _ in range(3):
                last, _ = await me.poll()
            print(polls, "old:", [s and s["balance"] for s in seen], "| then", last["balance"], "daily", last["dailyLoss"]["used"], "| telegram", title(ctx), "| stored", await stored(ctx, A2))
            assert last["balance"] == 103000
            await nothing_false(ctx, A, A2)
    run(ctx, scenario)


@both
@pytest.mark.parametrize("polls", [3, 6])
def test_other_size_old_figures_stay(ctx, reuse, polls):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, acc(A2, 50000, GOLD, header=P50)) as me:
            await me.poll()
            await me.show(acc(A, 99400, DOW))
            await me.poll(), await me.poll()
            await put(me, acc(A2, 99400, DOW, header=P50), reuse)
            seen = [(await me.poll())[0] for _ in range(polls)]
            await put(me, acc(A2, 50000, GOLD, header=P50), reuse)
            for _ in range(3):
                last, _ = await me.poll()
            assert not any(s and s["balance"] for s in seen) and last["balance"] == 50000
            await nothing_false(ctx, A, A2)
    run(ctx, scenario)


@both
@pytest.mark.parametrize("last_in", ["login", "size"])
def test_open_T4_login_and_size_arrive_apart(ctx, reuse, last_in):      # noqa: F811
    """The selector says the new login, the size label is still the old one with the old figures, or the other way round."""
    async def scenario():
        async with tab(ctx, ALICE, acc(A2, 50000, GOLD, header=P50)) as me:
            await me.poll()
            await me.show(acc(A, 97000, DOW))
            await me.poll(), await me.poll()
            ctx.telegram.clear()
            await put(me, acc(A2, 97000, DOW) if last_in == "size" else acc(A, 97000, DOW, header=P50), reuse)
            seen = [(await me.poll())[0] for _ in range(3)]
            await put(me, acc(A2, 50000, GOLD, header=P50), reuse)
            for _ in range(4):
                last, _ = await me.poll()
            print(last_in, "late:", [s and s["balance"] for s in seen], "then", last["accountId"], last["balance"], "| telegram", title(ctx), await stored(ctx, A2))
            assert last["balance"] == 50000
            await nothing_false(ctx, A, A2)
    run(ctx, scenario)


@both
def test_open_T5_the_first_figure_of_the_day_is_the_wrong_one(ctx, reuse):      # noqa: F811
    """The second account is opened for the first time today. Its opening balance is kept by the server for the whole day."""
    async def scenario():
        async with tab(ctx, ALICE, acc(A, 106000, DOW)) as me:
            await me.poll()
            await put(me, acc(A2, 106000, DOW), reuse)
            await me.poll(), await me.poll()
            await put(me, acc(A2, 100000, GOLD), reuse)
            for _ in range(3):
                last, _ = await me.poll()
        main.account_data_store.clear()
        async with tab(ctx, ALICE, acc(A2, 100000, GOLD)) as me:           # a reload and a restart later
            for _ in range(2):
                again, _ = await me.poll()
        shown = (await view(ctx, ALICE))["accounts"][A2]["dailyLoss"]
        print("daily loss", last["dailyLoss"]["used"], "after a reload", again["dailyLoss"]["used"], "on the dashboard", shown["used"], "| telegram", title(ctx))
        assert not ctx.telegram and not shown["used"]
    run(ctx, scenario)


# ── balances that are equal or nearly equal ─────────────────────────────────
@both
@pytest.mark.parametrize("one,two,header", [(100000, 100000, P100), (100000, 100000.01, P100), (100000, 99999.99, P100), (100000, 100000, P50), (99400, 99400, P100), (49000, 49000.5, P50)])
def test_equal_and_nearly_equal_balances(ctx, reuse, one, two, header):      # noqa: F811
    async def scenario():
        start = P100 if one > 50000 else P50
        async with tab(ctx, ALICE, acc(A, one, DOW, header=start)) as me:
            await me.poll()
            await put(me, acc(A2, two, GOLD, header=header), reuse)
            seen = [(await me.poll())[0] for _ in range(6)]
            ok = start == header
            print(one, two, header, [s and s["balance"] for s in seen])
            assert (seen[-1]["balance"] == two) is ok           # a 50K account that shows exactly the other's 100,000 is not believed
            await nothing_false(ctx, A, *([A2] if ok else []))
    run(ctx, scenario)


# ── A to B to A ─────────────────────────────────────────────────────────────
@both
@pytest.mark.parametrize("same", [True, False], ids=["same size", "other size"])
def test_rapid_there_and_back(ctx, reuse, same):      # noqa: F811
    async def scenario():
        a = acc(A, 99400, DOW, NAS)
        b = acc(A2, 98700, GOLD) if same else acc(A2, 49800, GOLD, header=P50)
        async with tab(ctx, ALICE, a) as me:
            await me.poll()
            for polls in (0, 1, 1, 2, 0, 3, 1):
                await put(me, b, reuse)
                for _ in range(polls):
                    await me.poll()
                await put(me, a, reuse)
                await me.poll()
            for _ in range(2):
                last, _ = await me.poll()
            assert (last["accountId"], last["balance"], last["openPositionCount"]) == (A, 99400, 2)
            await nothing_false(ctx, A, A2)
            # A switch during the half second in which the extension looks twice.
            await me.page.evaluate("([h])=>{later(()=>{document.body.innerHTML=h},250)}", [a])
            await put(me, b, reuse)
            await me.poll(), await me.poll()
            await nothing_false(ctx, A, A2)
    run(ctx, scenario)


def test_a_real_close_while_away(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, acc(A, 100000, DOW, NAS)) as me:
            await me.poll()
            await me.show(acc(A2, 98700, GOLD))
            await me.poll(), await me.poll()
            await me.show(acc(A, 99900, NAS))
            for _ in range(3):
                await me.poll()
            got = await stored(ctx, A)
            print(got, title(ctx))
            assert {k[0]: v for k, v in got.items()} == {"US30": False, "NAS100": True}
            assert not ctx.telegram         # nobody watched it, so no result is made up
    run(ctx, scenario)


# ── what was seen on the real page ──────────────────────────────────────────
def shell(html, disabled, screen="none"):
    return f"<button id=sel {'disabled aria-disabled=true' if disabled else ''}>Accounts</button><div id=load style='display:{screen};position:fixed;inset:0;background:#000'>Loading account</div>" + html


@pytest.mark.parametrize("same", [True, False], ids=["same size", "other size"])
@pytest.mark.parametrize("how", ["page removed", "page covered", "page hidden", "empty figures", "straight", "selector released early"])
def test_open_T6_disabled_selector_and_loading_screen(ctx, how, same):      # noqa: F811
    async def scenario():
        b = acc(A2, 103000, GOLD) if same else acc(A2, 50000, GOLD, header=P50)
        head = P100 if same else P50
        async with tab(ctx, ALICE, shell(b, False)) as me:
            await me.poll()
            a = acc(A, 97000, DOW)
            await me.show(shell(a, False))
            await me.poll(), await me.poll()
            ctx.telegram.clear()
            old_figures = acc(A2, 97000, DOW, header=head)
            steps = {"page removed": ["<div>Loading account</div>"],
                     "page covered": [shell(a, True, "block"), shell(old_figures, True, "block")],
                     "page hidden": [shell(a, True), shell(old_figures, True, "block").replace("<header>", "<div hidden><header>") + "</div>"],
                     "empty figures": [shell(broker(A2, header=head, balance="--", equity="--", profit="--", count=""), True)],
                     "straight": [],
                     "selector released early": [shell(a, True, "block"), shell(old_figures, False)]}[how]
            seen = []
            for html in steps:
                await me.show(html)
                seen += [(await me.poll())[0] for _ in range(3)]
            await me.show(shell(b, False))
            for _ in range(3):
                last, _ = await me.poll()
            print(how, [s and (s["accountId"][-1], s["balance"]) for s in seen], "then", last["balance"], "| telegram", title(ctx), "|", await stored(ctx, A2))
            assert last["accountId"] == A2 and last["balance"] == (103000 if same else 50000)
            await nothing_false(ctx, A, A2)
    run(ctx, scenario)


# ── a switch that must end ──────────────────────────────────────────────────
NOSIZE = "2-Step Master"
@pytest.mark.parametrize("name,first,then,want", [
    ("no size in the name", acc(A, 100000, DOW), acc(A2, 48000, GOLD, header=NOSIZE), 48000),
    ("a 5K account grown to 10,500", acc(A, 10000, DOW, header="2-Step Phase 1 10K"), acc(A2, 10500, GOLD, header="2-Step Master 5K"), 10500),
    ("a 50K account grown to 76,000", acc(A, 100000, DOW), acc(A2, 76000, GOLD, header="2-Step Master 50K"), 76000),
    ("twelve positions, eight drawn", acc(A, 100000, DOW), broker(A2, balance="98000.00", equity="98000.00", profit="0.00", count=12, rows=[ROW("XAUUSD", "Sell", price=str(2000 + n)) for n in range(8)]), 98000),
    ("ordinary", acc(A, 100000, DOW), acc(A2, 98000, GOLD), 98000)])
def test_open_T7_the_second_account_is_read_in_the_end(ctx, name, first, then, want):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, first) as me:
            await me.poll()
            await me.show(then)
            seen = [(await me.poll())[0] for _ in range(8)]
        async with tab(ctx, ALICE, then) as fresh:
            again, _ = await fresh.poll()
        print(f"{name}: eight polls {[s and s['balance'] for s in seen]}, after a reload {again['balance']}")
        assert seen[-1]["balance"] == want
    run(ctx, scenario)


@pytest.mark.parametrize("name,then", [("scaled from 100K to 120K", acc(A, 120000, DOW, header="2-Step Master 120K")), ("size label corrected", acc(A, 100000, DOW, header="2-Step Phase 2 200K"))])
def test_open_T7_the_same_login_gets_another_size(ctx, name, then):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, acc(A, 100000, DOW)) as me:
            await me.poll()
            await me.show(then)
            seen = [(await me.poll())[0] for _ in range(8)]
        print(name, [s and s["balance"] for s in seen])
        assert seen[-1]["balance"]
    run(ctx, scenario)


# ── warnings ────────────────────────────────────────────────────────────────
def test_two_tabs_every_level_once_recovery_and_restart(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, acc(A, 100000)) as one:
            await one.poll()
            async with tab(ctx, ALICE, acc(A, 97400)) as two:
                counts = []
                for v in (97400, 97300, 95900, 95400, 95300, 95400, 100000, 97400):
                    for me in (one, two):
                        await me.show(acc(A, v))
                    for _ in range(2):
                        await asyncio.gather(one.poll(), two.poll())
                    main.account_data_store.clear()
                    counts.append(sum("DAILY" in t for t in title(ctx)))
                print(counts, dict(Counter(title(ctx))))
                assert counts == [1, 1, 2, 3, 3, 3, 3, 4]
    run(ctx, scenario)


def test_open_T8_an_old_and_a_new_extension_side_by_side(ctx):      # noqa: F811
    """1.2 can no longer import history, but its heartbeat is still taken. One computer was not updated."""
    async def scenario():
        async with tab(ctx, ALICE, acc(A, 100000)) as new:
            await new.poll()
            await new.show(acc(A, 95200))
            await new.poll()
            mine, base.CONTENT = base.CONTENT, LEGACY
            try:
                async with tab(ctx, ALICE, acc(A, 95200)) as old:
                    for _ in range(6):
                        (_, took), _ = await old.poll(), await new.poll()
                    print("the old one was accepted:", took["stateAccepted"], took.get("stateDisposition"))
            finally:
                base.CONTENT = mine
            shown = (await view(ctx, ALICE))["accounts"][A]["dailyLoss"]
            print("messages in six rounds:", dict(Counter(title(ctx))), "| dashboard", shown)
            assert max(Counter(title(ctx)).values()) == 1
    run(ctx, scenario)


def test_twenty_heartbeats_at_once(ctx):      # noqa: F811
    async def scenario():
        token = await ctx.pair(ALICE)
        daily = {"used": 0, "limit": 5000, "basis": "first_observed_utc"}
        await send(ctx, token, beat(balance=100000, equity=100000, dailyLoss=daily))
        got = await asyncio.gather(*[send(ctx, token, beat(balance=95200, equity=95200, dailyLoss=daily)) for _ in range(20)])
        print(Counter(s for s, _ in got), title(ctx))
        assert {s for s, _ in got} == {200} and len(ctx.telegram) == 1 and {r["dailyBasis"]["balance"] for _, r in got if r.get("dailyBasis")} == {100000}
    run(ctx, scenario)


async def set_day(c, account, back):
    """The stored reference becomes an earlier day's."""
    main.account_data_store.clear()
    async with c.db.begin() as conn:
        n = (await conn.execute(text("SELECT metadata FROM trading_accounts WHERE external_account_id=:a"), {"a": account})).scalar()
        raw = json.dumps(n)
        today = datetime.now(timezone.utc).date()
        assert '"_dailyBasis"' in raw
        raw = raw.replace(f'"day": "{today}"', f'"day": "{today - timedelta(days=back)}"')
        await conn.execute(text("UPDATE trading_accounts SET metadata=CAST(:m AS jsonb) WHERE external_account_id=:a"), {"m": raw, "a": account})


def test_a_new_day_starts_a_new_reference(ctx):      # noqa: F811
    async def scenario():
        token = await ctx.pair(ALICE)
        daily = {"used": 0, "limit": 5000, "basis": "first_observed_utc"}
        beats = lambda v: send(ctx, token, beat(balance=v, equity=v, dailyLoss=daily))      # noqa: E731
        await beats(100000), await beats(95200)
        assert len(ctx.telegram) == 1
        await set_day(ctx, A, 1)
        _, r = await beats(95200)
        assert r["dailyBasis"]["balance"] == 95200 and len(ctx.telegram) == 1
        _, r = await beats(90400)
        assert len(ctx.telegram) == 2 and r["dailyBasis"]["balance"] == 95200
    run(ctx, scenario)


def test_nobody_sets_another_persons_reference(ctx):      # noqa: F811
    async def scenario():
        mine, his = await ctx.pair(ALICE), await ctx.pair(BOB)
        daily = {"used": 0, "limit": 5000, "basis": "first_observed_utc"}
        await send(ctx, mine, beat(balance=100000, equity=100000, dailyLoss=daily))
        code, _ = await send(ctx, his, beat(balance=200000, equity=200000, dailyLoss=daily))
        forged = beat(balance=99000, equity=99000, dailyLoss=daily) | {"_dailyBasis": {"day": str(datetime.now(timezone.utc).date()), "balance": 500000}, "_warningEpisodes": {"daily_loss": {}}}
        _, r = await send(ctx, mine, forged)
        assert code == 403 and r["dailyBasis"]["balance"] == 100000 and not ctx.telegram
        shown = json.dumps(await view(ctx, ALICE))
        assert "_dailyBasis" not in shown and "_warningEpisodes" not in shown and A not in json.dumps(await view(ctx, BOB))
        for bad in (float("1e13"), 0, -5, "x", None, True):
            s, r = await send(ctx, mine, beat(balance=95200, equity=95200, dailyLoss={**daily, "limit": bad}))
            assert s in (200, 422) and not ctx.telegram, (bad, s)
    run(ctx, scenario)


# ── long lists ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("what", ["trades close", "account switched"])
def test_760_rows_while_something_moves(ctx, what):      # noqa: F811
    async def scenario():
        rows = [trade(n) for n in range(760)][::-1]
        async with tab(ctx) as me:
            await me.show(grid(rows, height=480))
            await me.page.evaluate(RENDER.replace("const rows=JSON", "let rows=JSON").replace("draw()}", "draw();window.add=r=>{rows=[r,...rows];s.style.height=rows.length*40+'px';draw()}}"))
            if what == "trades close":
                await me.page.evaluate("r=>{let i=0;const go=()=>{if(i<3){add({...r,v:[...r.v.slice(0,4),String(9000+i)+'.25']});i++;later(go,1500)}};later(go,3500);return ext.scrapeAndSyncHistory(ext.detectAccountConfig())}", trade(799))
                after = await trades(ctx)
                assert max(Counter(float(r["pnl"]) for r in after).values(), default=0) <= 1
                await me.page.evaluate("()=>ext.scrapeAndSyncHistory(ext.detectAccountConfig())")
                got = Counter(float(r["pnl"]) for r in await trades(ctx))
                print("during", len(after), "afterwards", sum(got.values()), "distinct", len(got))
                assert sum(got.values()) == len(got) == 763
            else:
                await me.page.evaluate("id=>{later(()=>{document.querySelector('pre').textContent='Account '+id+'\\nBalance 1.00'},6000);return ext.scrapeAndSyncHistory(ext.detectAccountConfig())}", A2)
                got = await trades(ctx)
                print("stored after a switch in the middle", len(got))
                assert {str(r["account_id"]) for r in await ctx.q("SELECT account_id FROM trades")} <= {A}
    run(ctx, scenario)


@pytest.mark.parametrize("below", [0, 900])
def test_open_T10_a_page_that_scrolls_itself(ctx, below):      # noqa: F811
    """The window is smaller than the page, so the page has a scroll bar of its own beside the one of the list."""
    async def scenario():
        async with tab(ctx) as me:
            got = await history(me, grid([trade(n) for n in range(60)]) + f"<div style='height:{below}px'></div>")
            print("page longer by", below, "stored", len(got), "of 60, called complete:", await me.page.evaluate("state.historyScraped"))
            assert len(got) == 60
    run(ctx, scenario)


def test_open_T9_an_account_on_hold_does_not_send_its_history_for_ever(ctx):      # noqa: F811
    async def scenario():
        async with ctx.db.begin() as conn:
            await conn.execute(text("CREATE TABLE IF NOT EXISTS fp_history_holds(account_id text PRIMARY KEY, reason text NOT NULL)"))
            for s in guard():
                await conn.execute(text(s))
            await conn.execute(text(f"INSERT INTO fp_history_holds VALUES ('{A}','duplicate')"))
        try:
            async with tab(ctx) as me:
                for _ in range(3):
                    await history(me, grid([trade(n) for n in range(40)]))
                got = Counter(s for o, s, _ in me.answers if o == "trade")
                print("three reads of 40 rows on a held account:", dict(got))
                assert not await trades(ctx) and set(got) == {409}
                shown = await view(ctx, ALICE)
                print("the dashboard mentions the hold:", "hold" in json.dumps(shown).lower() or "reconcil" in json.dumps(shown).lower())
                assert sum(got.values()) <= 40
        finally:
            async with ctx.db.begin() as conn:
                await conn.execute(text("DROP TRIGGER fp_guard_history ON trades"))
                await conn.execute(text("DROP TABLE fp_history_holds"))
    run(ctx, scenario)


def guard():
    """The function and the trigger, exactly as the script makes them."""
    sql = (Path(__file__).parents[1] / "migrations/fp_close_occurrence.sql").read_text()
    a = sql.index("CREATE OR REPLACE FUNCTION")
    b = sql.index("CREATE TRIGGER")
    return [sql[a:b].strip().rstrip(";"), sql[b:sql.index("COMMIT;", b)].strip().rstrip(";")]


@pytest.mark.parametrize("sizes", [(P100, P50)])
def test_login_in_the_header_of_the_page(ctx, sizes):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, split(A, "100000.00", [DOW])) as me:
            await me.poll()
            for _ in range(2):
                await me.show(split(A2, "49500.00", [GOLD], "50K"))
                for _ in range(3):
                    last, _ = await me.poll()
                assert (last["accountId"], last["balance"]) == (A2, 49500)
                await me.show(split(A, "100000.00", [DOW]))
                for _ in range(3):
                    last, _ = await me.poll()
                assert (last["accountId"], last["balance"]) == (A, 100000)
            await nothing_false(ctx, A, A2)
    run(ctx, scenario)


# ── WebKit ──────────────────────────────────────────────────────────────────
class Page:
    """The few calls the probes need, answered by WebKitGTK. ``relay`` waits in the page until this process has the answer."""
    def __init__(self, driver):
        self.d, self.relay, self.busy = driver, None, asyncio.Lock()

    async def js(self, source, *a):
        return await asyncio.to_thread(self.d.execute_script, source, *a)

    async def evaluate(self, source, arg=None):
        async with self.busy:
            await self.js("""window.outbox??=[];window.answers??={};window.relay??=(op,payload)=>new Promise(r=>{const id=String(Math.random());answers[id]=r;outbox.push({id,op,payload:JSON.parse(JSON.stringify(payload??null))})});
              window.done=null;(async()=>{try{let v=(0,eval)('('+arguments[0]+')');if(typeof v==='function')v=v(arguments[1]);v=await v;window.done={v:v===undefined||v instanceof Node?null:JSON.parse(JSON.stringify(v??null))}}catch(e){window.done={e:String(e)+' '+(e&&e.stack)}}})()""", source, arg)
            while True:
                got = await self.js("const r={out:outbox.splice(0),done:window.done};return r")
                for m in got["out"]:
                    answer = await self.relay(m["op"], m["payload"])
                    await self.js("answers[arguments[0]](arguments[1]);delete answers[arguments[0]]", m["id"], answer)
                if got["done"] and not got["out"]:
                    if "e" in got["done"]:
                        raise RuntimeError(got["done"]["e"])
                    return got["done"].get("v")
                await asyncio.sleep(0.005)

    async def add_script_tag(self, content):
        await self.js("const s=document.createElement('script');s.textContent=arguments[0];document.head.append(s)", content)

    async def wait_for_timeout(self, ms):
        await asyncio.sleep(ms / 1000)


@asynccontextmanager
async def webkit(c, user=ALICE, html="", zone="America/Los_Angeles"):
    import sys
    sys.path.append(os.getenv("SELENIUM_PATH", "/tmp/sel"))
    from selenium import webdriver
    from selenium.webdriver.webkitgtk.options import Options
    from selenium.webdriver.webkitgtk.service import Service

    def start():
        o = Options()
        o.binary_location = "/usr/lib/x86_64-linux-gnu/webkit2gtk-4.1/MiniBrowser"
        o.add_argument("--automation")
        dead = "http://127.0.0.1:9"         # the browser has no way out
        env = {**os.environ, "TZ": zone, "WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS": "1", "WEBKIT_DISABLE_COMPOSITING_MODE": "1", **{k: dead for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY")}, "no_proxy": "127.0.0.1", "NO_PROXY": "127.0.0.1"}
        d = webdriver.WebKitGTK(options=o, service=Service("/usr/bin/WebKitWebDriver", env=env))
        d.set_script_timeout(60)
        return d
    page = Page(await asyncio.to_thread(start))
    me = base.Browser(c, page, user, await c.pair(user))
    page.relay = me.relay
    try:
        await page.evaluate("u=>{window.uid=u}", user)
        await page.js(base.STUB + ";Object.assign(window,{chrome})")
        await me.show(html)
        await page.add_script_tag(content=base.CONTENT + "\n;window.ext={detectAccountConfig,extractData,scrapeClosedPositionRows,scrapeAndSyncHistory};")
        await page.wait_for_timeout(50)
        yield me
    finally:
        await asyncio.to_thread(page.d.quit)


if os.getenv("ENGINE") == "webkit":
    import tests.test_fp_recheck as _r
    import tests.test_fp_third as _t
    for module in (base, _r, _t):
        module.tab = webkit
    tab = webkit


def test_the_engine_is_the_one_asked_for(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, acc(A, 100000, DOW), zone="Asia/Tokyo") as me:
            agent = await me.page.evaluate("navigator.userAgent")
            offset = await me.page.evaluate("new Date().getTimezoneOffset()")
            sent, _ = await me.poll()
            print(agent, offset, sent["balance"], sent["openPositionCount"])
            assert ("Chrome" not in agent) == (os.getenv("ENGINE") == "webkit") and offset == -540 and sent["balance"] == 100000
    run(ctx, scenario)


assert B and bearer and datetime

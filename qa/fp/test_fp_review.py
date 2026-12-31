"""Independent review of #372 and #374 together: content.js in real Chromium, its own payloads through the real routes into PostgreSQL.

Synthetic broker page, accounts and users. Nothing leaves the machine: every page request is blocked.
``test_finding_*`` assert what a release needs, so they FAIL on the reviewed candidates. The rest pass.
"""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

import pytest

from app import main
from tests.test_fundingpips_e2e import ALICE, BOB, bearer, ctx, pytestmark, run, session  # noqa: F401

CONTENT = Path(os.getenv("CONTENT_JS", Path(__file__).parents[2] / "extension/content.js")).read_text()
A, A2, B = "1000001", "1000003", "2000002"
STUB = """
window.sent=[]; window.reply=null; chrome=window.chrome||{};
chrome.storage={local:{get:async()=>({tali_telegram_uid:window.uid})},onChanged:{addListener(){}}};
chrome.runtime={sendMessage:async m=>{sent.push(structuredClone({op:m.op,payload:m.payload}));return await relay(m.op,m.payload)}};
window.setInterval=()=>0;                              // polls and history reads happen when a test asks for them
window.later=window.setTimeout.bind(window); window.setTimeout=(f,ms,...a)=>ms===8000?0:later(f,ms,...a);
"""
ROW = lambda s="US30", side="Buy", vol="1", price="42000.5", pnl="-12.50": f"{s}\n{side}\n{vol}\n{price}\n{pnl}"      # noqa: E731


def broker(account=A, header="2-Step Phase 1 100K", balance="100000.00", equity="99987.50", profit="-12.50", rows=(), count=None, tail=""):
    count = len(rows) if count is None else count
    return f"<header>{header}</header><pre id=p>Account {account}\nBalance {balance}\nEquity {equity}\nProfit {profit}\nOpen Positions\n{count}\n" + "\n".join(rows) + f"\n{tail}</pre>"


class Browser:
    """One tab of one signed-in person."""
    def __init__(self, c, page, user, token):
        self.c, self.page, self.user, self.token, self.answers = c, page, user, token, []

    async def relay(self, op, payload):
        path = {"data": "/extension/data", "trade": "/extension/trade", "link": "/auth/link-account"}[op]
        res = await self.c.http.post(path, headers=bearer(self.token), json=payload)
        self.answers.append((op, res.status_code, res.json()))
        return dict(ok=res.is_success, status=res.status_code, body=res.json())

    async def show(self, html):
        await self.page.evaluate("h=>{document.body.innerHTML=h}", html)

    async def poll(self):
        """One poll of the extension itself. Returns what it sent and how the server took it."""
        await self.page.evaluate("async()=>{sent.length=0; const idle=()=>typeof pollInFlight==='undefined'||!pollInFlight; while(!idle()) await new Promise(r=>setTimeout(r,5)); await new Promise(r=>setTimeout(r,3)); await poll()}")
        sent = [m["payload"] for m in await self.page.evaluate("sent") if m["op"] == "data"]
        return (sent[-1], next(a for a in reversed(self.answers) if a[0] == "data")[2]) if sent else (None, None)


@asynccontextmanager
async def tab(c, user=ALICE, html="", zone="America/Los_Angeles"):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        chrome = await p.chromium.launch(args=["--no-sandbox"])
        page = await (await chrome.new_context(timezone_id=zone)).new_page()
        await page.route("**/*", lambda route: route.abort())
        me = Browser(c, page, user, await c.pair(user))
        await page.expose_function("relay", me.relay)
        await page.evaluate("u=>{window.uid=u}", user)
        await page.evaluate(STUB)
        await me.show(html)
        await page.add_script_tag(content=CONTENT + "\n;window.ext={detectAccountConfig,extractData,scrapeClosedPositionRows,scrapeAndSyncHistory};")
        await page.wait_for_timeout(50)
        try:
            yield me
        finally:
            await chrome.close()


async def stored(c, account):
    return {(r["symbol"], r["side"], float(r["average_entry"] or 0)): r["is_active"] for r in await c.q(
        """SELECT p.symbol,p.side,p.average_entry,p.is_active FROM positions p JOIN trading_accounts t ON t.id=p.trading_account_id
           WHERE t.external_account_id=:a""", a=account)}


async def view(c, user):
    return (await c.http.get("/extension/status", headers=session(user))).json()


# ── the ordinary way, and two people ────────────────────────────────────────
def test_two_people_in_two_browsers_stay_apart(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(A, rows=[ROW()])) as alice, tab(ctx, BOB, broker(B, balance="50000.00", header="2-Step Master 50K", rows=[ROW("NAS100", "Sell", pnl="7.00")])) as bob:
            for _ in range(2):
                (a, ra), (b, rb) = await alice.poll(), await bob.poll()
            assert ra["stateAccepted"] and rb["stateAccepted"]
            assert (a["accountId"], a["balance"], a["accountType"], a["accountSize"]) == (A, 100000, "2_step_phase1", 100000)
            va, vb = await view(ctx, ALICE), await view(ctx, BOB)
            assert set(va["accounts"]) == {A} and set(vb["accounts"]) == {B}
            assert B not in json.dumps(va) and A not in json.dumps(vb)
            # Bob's browser shows Alice's account: refused, nothing changes.
            await bob.show(broker(A, balance="1.00"))
            await bob.poll()
            assert bob.answers[-1][1] == 403 or any(s == 403 for _, s, _ in bob.answers[-2:])
            assert (await view(ctx, ALICE))["accounts"][A]["balance"] == 100000
            assert await stored(ctx, A) == {("US30", "Buy", 42000.5): True}
    run(ctx, scenario)


def test_a_restart_and_an_old_message_change_nothing(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(rows=[ROW()])) as me:
            old, _ = await me.poll()
            await me.show(broker(balance="99000.00", equity="99000.00", profit="0.00"))
            new, _ = await me.poll()
            main.account_data_store.clear()
            code, answer = [(r.status_code, r.json()) for r in [await ctx.http.post("/extension/data", headers=bearer(me.token), json=old)]][0]
            assert code == 200 and not answer["stateAccepted"] and answer["stateDisposition"] == "out_of_order"
            seen = (await view(ctx, ALICE))["accounts"][A]
            assert seen["balance"] == 99000 and seen["openPositionCount"] == 0 and await stored(ctx, A) == {("US30", "Buy", 42000.5): False}
    run(ctx, scenario)


# ── reading the account ─────────────────────────────────────────────────────
@pytest.mark.parametrize("html,account,kind,size", [
    (broker(), A, "2_step_phase1", 100000),
    (broker(header="2-Step Pro Phase 2 50K"), A, "2_step_pro_phase2", 50000),
    (broker(header="Evaluation 100K upgrade to 200K"), A, None, None),
    (broker(header="Welcome"), A, None, None),
    (broker(tail=f"Demo {B}"), None, None, None),                                    # two accounts named: neither
    (broker(tail="Ticket 7654321\n7654322"), A, "2_step_phase1", 100000),
    (broker(account="123456"), None, None, None), (broker(account="12345678"), None, None, None)])
def test_only_an_unambiguous_account_is_read(ctx, html, account, kind, size):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, html) as me:
            got = await me.page.evaluate("ext.detectAccountConfig()")
            assert got["accountId"] == account
            if account:
                assert (got["accountType"], got["accountSize"]) == (kind, size)
                sent, answer = await me.poll()
                row, = await ctx.q("SELECT account_type, account_size FROM trading_accounts")
                assert answer["stateAccepted"] and (row["account_type"], row["account_size"]) == (kind, size)
                if size is None:
                    assert sent["dailyLoss"]["limit"] is None and sent["alerts"] == []
            else:
                assert await me.poll() == (None, None)
    run(ctx, scenario)


@pytest.mark.parametrize("header", ["1-Step 2-Step Master 100K", "2-Step Master Phase 1 100K"])
def test_finding_E5_contradictory_labels_are_not_a_type(ctx, header):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(header=header)) as me:
            assert (await me.page.evaluate("ext.detectAccountConfig()"))["accountType"] is None
    run(ctx, scenario)


@pytest.mark.parametrize("shown,value", [
    ("100,000.00", 100000), ("100 000.00", 100000), ("100\u202f000.00", 100000), ("$100,000.00", 100000), ("1,00,000.00", None), ("100.000,00", None),
    ("--", None), ("1e5", None), ("100000.00 USD", None), ("", None)])
def test_grouped_account_amounts(ctx, shown, value):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(balance=shown)) as me:
            sent, answer = await me.poll()
            assert sent["balance"] == value and answer["balance"] == value
    run(ctx, scenario)


@pytest.mark.parametrize("count", ["", "--", "1.0", "+1", "-1", "1,0", "one", "99999999999999999999", "2"])
def test_a_malformed_or_other_count_closes_nothing(ctx, count):      # noqa: F811
    async def scenario():
        rows = [ROW(), ROW("NAS100", "Sell", price="21000.25")]
        async with tab(ctx, ALICE, broker(rows=rows)) as me:
            await me.poll()
            await me.show(broker(rows=rows[:1], count=count))
            sent, answer = await me.poll()
            assert sent["hasPositions"] is None and answer["stateAccepted"]
            assert all((await stored(ctx, A)).values()) and len(await stored(ctx, A)) == 2
            assert not [m for m in ctx.telegram if "Closed" in m[1]]
    run(ctx, scenario)


@pytest.mark.parametrize("pnl,value", [("-1,234.56", -1234.56), ("-1 234.56", -1234.56), ("+2,500.00", 2500)])
def test_finding_E1_a_grouped_position_result_is_read_whole_or_not_at_all(ctx, pnl, value):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(header="2-Step Master 100K", rows=[ROW(pnl=pnl)])) as me:
            sent, _ = await me.poll()
            saved = await ctx.q("SELECT unrealized_pnl FROM positions WHERE is_active")
            print("sent", sent["positions"], "count", sent["openPositionCount"], "risk", sent["riskPerTradeIdea"], "stored", [float(r["unrealized_pnl"]) for r in saved])
            assert not sent["positions"] or sent["positions"][0]["profit"] == value
    run(ctx, scenario)


def test_finding_E1_the_trade_risk_alert_still_comes(ctx):      # noqa: F811
    """2-Step Master 100K: the limit for one trade idea is a few thousand. A loss of 2,950 is close to it."""
    async def scenario():
        async with tab(ctx, ALICE, broker(header="2-Step Master 100K", rows=[ROW(pnl="-2950.00")])) as me:
            plain, _ = await me.poll()
            await me.show(broker(header="2-Step Master 100K", rows=[ROW(pnl="-2,950.00")]))
            grouped, _ = await me.poll()
            print("plain", plain["riskPerTradeIdea"], "grouped", grouped["riskPerTradeIdea"])
            assert plain["alerts"] and (grouped["riskPerTradeIdea"] is None or grouped["riskPerTradeIdea"]["floatingLoss"] == 2950)
    run(ctx, scenario)


@pytest.mark.parametrize("symbol", ["US30.cash", "EUR/USD", "NAS100.c", "BRK-B"])
def test_finding_E2_a_symbol_is_read_whole_or_not_at_all(ctx, symbol):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(rows=[ROW(symbol)])) as me:
            sent, _ = await me.poll()
            print(symbol, "->", [p["symbol"] for p in sent["positions"]], "count", sent["openPositionCount"], "hasPositions", sent["hasPositions"])
            assert all(p["symbol"] == symbol for p in sent["positions"])
    run(ctx, scenario)


# ── switching accounts ──────────────────────────────────────────────────────
def test_switching_whole_pages_keeps_both_accounts(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(A, rows=[ROW()])) as me:
            await me.poll()
            for account, balance in ((A2, "50000.00"), (A, "100000.00"), (A2, "50000.00")):
                await me.show(broker(account, header="2-Step Phase 1 50K" if account == A2 else "2-Step Phase 1 100K", balance=balance, rows=[ROW()] if account == A else [ROW("XAUUSD", "Sell")]))
                sent, answer = await me.poll()
                assert (sent["accountId"], sent["balance"]) == (account, float(balance)) and answer["stateAccepted"]
                assert sent["dailyLoss"]["used"] == 0 and not sent["closedTrades"]
            assert await stored(ctx, A) == {("US30", "Buy", 42000.5): True} and await stored(ctx, A2) == {("XAUUSD", "Sell", 42000.5): True}
            assert not ctx.telegram
    run(ctx, scenario)


def test_finding_E3_the_new_name_over_the_old_figures_is_not_believed(ctx):      # noqa: F811
    """A single-page app changes the selector first and the figures when they arrive."""
    async def scenario():
        async with tab(ctx, ALICE, broker(A2, header="2-Step Phase 1 50K", balance="50000.00", equity="50000.00", profit="0.00", rows=[ROW("XAUUSD", "Sell")])) as me:
            await me.poll()
            await me.show(broker(A, balance="100000.00", rows=[ROW()]))
            await me.poll()
            # The selector says A2 again. Everything else is still A's.
            await me.show(broker(A2, header="2-Step Phase 1 50K", balance="100000.00", rows=[ROW()]))
            sent, answer = await me.poll()
            print("sent for", sent["accountId"], "balance", sent["balance"], [p["symbol"] for p in sent["positions"]], "->", answer["stateDisposition"], await stored(ctx, A2))
            await me.show(broker(A2, header="2-Step Phase 1 50K", balance="50000.00", equity="50000.00", profit="0.00", rows=[ROW("XAUUSD", "Sell")]))
            after, _ = await me.poll()
            print("next poll: daily loss", after["dailyLoss"], "alerts", [a["type"] + ":" + a["level"] for a in after["alerts"]], "closed", after["closedTrades"], "telegram", len(ctx.telegram))
            assert sent is None or sent["balance"] != 100000
    run(ctx, scenario)


# ── closes ──────────────────────────────────────────────────────────────────
def test_one_close_is_told_once_and_several_at_once_are_not_guessed(ctx):      # noqa: F811
    async def scenario():
        two = [ROW(), ROW("NAS100", "Sell", price="21000.25")]
        async with tab(ctx, ALICE, broker(rows=two)) as me:
            await me.poll()
            await me.show(broker(rows=two[1:], balance="99900.00"))
            sent, answer = await me.poll()
            assert [(t["symbol"], t["pnl"]) for t in sent["closedTrades"]] == [("US30", -100)] and answer["closedTradesDelivered"] == 1
            assert (await me.poll())[0]["closedTrades"] == []
            await me.show(broker(rows=[], balance="99900.00"))
            await me.poll()
            before = len(ctx.telegram)
            await me.show(broker(rows=two, balance="99900.00"))
            await me.poll()
            await me.show(broker(rows=[], balance="99000.00"))
            sent, _ = await me.poll()
            assert sent["closedTrades"] == [] and len(ctx.telegram) == before and not any((await stored(ctx, A)).values())
    run(ctx, scenario)


def test_a_failed_telegram_send_is_repeated_and_not_doubled(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(rows=[ROW()])) as me:
            await me.poll()
            ctx.telegram_failures = 2
            await me.show(broker(balance="99900.00"))
            codes = []
            for _ in range(5):
                await me.poll()
                codes.append(next(a for a in reversed(me.answers) if a[0] == "data")[1])
            assert codes == [503, 503, 200, 200, 200] and len(ctx.telegram) == 1
    run(ctx, scenario)


def test_finding_E4_one_of_two_equal_legs_closing_is_not_silent(ctx):      # noqa: F811
    """Two US30 buys, one closes at a loss. The ten minute risk window must know it, or say it does not know."""
    async def scenario():
        legs = [ROW(price="42000.5", pnl="-10.00"), ROW(price="42100.5", pnl="-20.00")]
        async with tab(ctx, ALICE, broker(header="2-Step Master 100K", rows=legs)) as me:
            await me.poll()
            await me.show(broker(header="2-Step Master 100K", balance="97500.00", rows=legs[:1]))
            sent, _ = await me.poll()
            print("risk", sent["riskPerTradeIdea"], "closed", sent["closedTrades"], "stored", await stored(ctx, A))
            assert sent["riskPerTradeIdea"] is None or sent["riskPerTradeIdea"]["recentClosed"] == 2500
    run(ctx, scenario)


# ── history ─────────────────────────────────────────────────────────────────
def grid(rows, *, late=0, height=320):
    """A virtual list that keeps only what is in view, like the broker's."""
    return f"""<header>2-Step Phase 1 100K</header><pre>Account {A}\nBalance 100000.00\nOpen Positions\n0\n</pre><button tabid="closed">Closed Positions</button>
    <trade-closed-positions-desktop><div class="cdk-virtual-scroll-viewport" style="height:{height}px;overflow-y:auto"><div id="space" style="position:relative"></div></div></trade-closed-positions-desktop>
    <script type="application/json" id="rows">{json.dumps(rows)}</script><i id=late data-ms={late}></i>"""


RENDER = """()=>{const rows=JSON.parse(document.getElementById('rows').textContent),late=+document.getElementById('late').dataset.ms,
 v=document.querySelector('.cdk-virtual-scroll-viewport'),s=document.getElementById('space');s.style.height=rows.length*40+'px';
 const draw=()=>{const top=v.scrollTop,f=Math.floor(top/40),n=Math.ceil(v.clientHeight/40)+1;s.innerHTML=rows.slice(f,f+n).map((r,i)=>`<div role="row" style="position:absolute;top:${(f+i)*40}px;height:40px">
 <span class="symbol">${r.s}</span> <span>${r.d}</span> <span>${r.o||''}</span> <span>${r.t||''}</span> ${r.v.map(x=>`<span data-testid="ui-suffix">${x}</span>`).join(' ')}</div>`).join('')};
 let t;v.addEventListener('scroll',()=>{if(late){s.innerHTML='';clearTimeout(t);t=setTimeout(draw,late)}else draw()});draw()}"""


def trade(n, *, pnl=None, closed=None, opened="01.12.2026 09:00:00", cells=None):
    pnl = pnl or f"{n + 0.25:.2f}"
    return dict(s="US30", d="Buy", o=opened, t=closed or f"02.12.2026 10:{n // 60:02d}:{n % 60:02d}", v=cells or ["1", "42000.5", "42010.5", "0.00", pnl])


async def history(me, html):
    await me.show(html)
    await me.page.evaluate(RENDER)
    await me.page.evaluate("async()=>{await ext.scrapeAndSyncHistory(ext.detectAccountConfig())}")
    return [dict(r) for r in await me.c.q("SELECT symbol, pnl, closed_at, closed_at IS NULL AS undated FROM trades ORDER BY pnl")]


def test_a_virtual_list_is_read_to_its_end_and_once(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx) as me:
            rows = await history(me, grid([trade(n) for n in range(40)]))
            assert [float(r["pnl"]) for r in rows] == [n + 0.25 for n in range(40)] and not any(r["undated"] for r in rows)
            assert len(await history(me, grid([trade(n) for n in range(40)]))) == 40
    run(ctx, scenario)


@pytest.mark.parametrize("cells", [["1", "42000.5", "42010.5", "-3.20"], ["1", "42000.5", "42010.5", "0.00", "--"], ["1", "42000.5", "--", "0.00", "5.00"], ["1", "42000.5", "42010.5"]])
def test_a_row_without_a_clear_result_is_withheld(ctx, cells):      # noqa: F811
    async def scenario():
        async with tab(ctx) as me:
            rows = await history(me, grid([trade(1), trade(2, cells=cells)]))
            assert [float(r["pnl"]) for r in rows] == [1.25]
    run(ctx, scenario)


def test_finding_E6_a_slow_list_is_not_taken_for_complete(ctx):      # noqa: F811
    """Rows that need two seconds after each scroll. The reader gives up after three quiet rounds."""
    async def scenario():
        async with tab(ctx) as me:
            rows = await history(me, grid([trade(n) for n in range(40)], late=700))
            done = await me.page.evaluate("state.historyScraped")
            print("stored", len(rows), "of 40, marked complete:", done)
            assert len(rows) == 40 or not done
    run(ctx, scenario)


def test_finding_E12_a_low_window_does_not_skip_rows(ctx):      # noqa: F811
    """The reader moves at least 240 pixels a step. Below that height the rows in between are never drawn."""
    async def scenario():
        async with tab(ctx) as me:
            rows = await history(me, grid([trade(n) for n in range(40)], height=120))
            print("stored", len(rows), "of 40, marked complete:", await me.page.evaluate("state.historyScraped"))
            assert len(rows) == 40
    run(ctx, scenario)


def test_finding_E7_a_close_without_its_own_time_is_not_dated_by_the_opening(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx) as me:
            half = trade(5, closed=" ")
            rows = await history(me, grid([half]))
            print("while rendering:", [(float(r["pnl"]), str(r["closed_at"])) for r in rows])
            rows = await history(me, grid([trade(5)]))
            print("afterwards:", [(float(r["pnl"]), str(r["closed_at"])) for r in rows])
            assert len(rows) == 1
    run(ctx, scenario)


@pytest.mark.parametrize("closed", ["02-12-2026 10:00:05", "02/12/2026 10:00:05", "25.12.2026, 10:00:05"])
def test_finding_E8_a_date_the_reader_accepts_keeps_its_day(ctx, closed):      # noqa: F811
    async def scenario():
        async with tab(ctx) as me:
            row, = await history(me, grid([trade(5, closed=closed)]))
            print(closed, "->", row["closed_at"])
            assert row["closed_at"] is None or (row["closed_at"].day, row["closed_at"].month) == (int(closed[:2]), 12)
    run(ctx, scenario)


def test_finding_E9_two_equal_closes_in_one_second_are_two_trades(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx) as me:
            rows = await history(me, grid([trade(5), trade(5)]))
            print("stored", len(rows), "of 2")
            assert len(rows) == 2
    run(ctx, scenario)


def test_finding_E10_a_long_history_is_not_cancelled_by_the_next_round(ctx):      # noqa: F811
    """SCRAPE_MS starts a round whether or not the last one is still scrolling. Here a round starts every 3 s and needs about 10."""
    async def scenario():
        async with tab(ctx) as me:
            await me.show(grid([trade(n) for n in range(40)]))
            await me.page.evaluate(RENDER)
            await me.page.evaluate("async()=>{const all=[];for(let i=0;i<5;i++){all.push(ext.scrapeAndSyncHistory(ext.detectAccountConfig()));await new Promise(r=>later(r,3000))}window.rounds=all}")
            rows = await ctx.q("SELECT 1 FROM trades")
            print("stored after 15 seconds and five rounds:", len(rows), "of 40")
            assert len(rows) == 40
    run(ctx, scenario)


def test_finding_E11_two_browsers_in_two_time_zones_do_not_double_a_trade(ctx):      # noqa: F811
    async def scenario():
        for zone in ("America/Los_Angeles", "Asia/Tokyo"):
            async with tab(ctx, zone=zone) as me:
                rows = await history(me, grid([trade(5)]))
        print([(float(r["pnl"]), str(r["closed_at"])) for r in rows])
        assert len(rows) == 1
    run(ctx, scenario)


def test_switching_during_the_history_read_stores_nothing_for_the_other_account(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx) as me:
            await me.show(grid([trade(n) for n in range(40)]))
            await me.page.evaluate(RENDER)
            # Synchronize to page traversal, not elapsed time. Keep the zero-write assertion.
            await me.page.evaluate("""id=>{
                document.querySelector('.cdk-virtual-scroll-viewport').addEventListener('scroll',()=>{
                    document.querySelector('pre').textContent='Account '+id+'\\nBalance 1.00'
                },{once:true})
                return ext.scrapeAndSyncHistory(ext.detectAccountConfig())
            }""", A2)
            assert await me.page.evaluate("ext.detectAccountConfig().accountId") == A2
            assert not await ctx.q("SELECT 1 FROM trades")
    run(ctx, scenario)


# ── the backend alone ───────────────────────────────────────────────────────
def beat(account=A, at=None, **more):
    return {"accountId": account, "accountType": "2_step_phase1", "accountTypeSource": "reported", "accountSize": 100000, "accountSizeSource": "reported",
            "balance": 100000.0, "equity": 100000.0, "profit": 0.0, "timestamp": (at or datetime.now(timezone.utc)).isoformat(),
            "hasPositions": False, "openPositionCount": 0, "positions": []} | more


POSITION = dict(symbol="US30", direction="Buy", volume=1, openPrice=42000.5, profit=-5.0)


async def send(c, token, body):
    res = await c.http.post("/extension/data", headers=bearer(token), json=body)
    return res.status_code, res.json()


@pytest.mark.parametrize("change", [
    dict(hasPositions=False, openPositionCount=1), dict(hasPositions=True, openPositionCount=0), dict(hasPositions=False, openPositionCount=0, positions=[POSITION]),
    dict(hasPositions=None, openPositionCount=None), dict(hasPositions=True, openPositionCount=2, positions=[POSITION]), dict(hasPositions=None, openPositionCount=0)])
def test_contradictory_and_unknown_counts_close_nothing(ctx, change):      # noqa: F811
    async def scenario():
        token = await ctx.pair(ALICE)
        await send(ctx, token, beat(hasPositions=True, openPositionCount=1, positions=[POSITION]))
        code, answer = await send(ctx, token, beat(**change))
        assert code == 200 and answer["stateAccepted"] and all((await stored(ctx, A)).values())
        assert (await view(ctx, ALICE))["accounts"][A]["positionsReconciled"] is False
    run(ctx, scenario)


@pytest.mark.parametrize("bad", [dict(openPositionCount=True), dict(openPositionCount="1"), dict(openPositionCount=-1), dict(openPositionCount=1.5), dict(hasPositions="false"), dict(accountSize=True)])
def test_wrong_types_are_refused(ctx, bad):      # noqa: F811
    async def scenario():
        token = await ctx.pair(ALICE)
        assert (await send(ctx, token, beat(**bad)))[0] == 422
    run(ctx, scenario)


def test_order_age_and_clock(ctx):      # noqa: F811
    async def scenario():
        token, now = await ctx.pair(ALICE), datetime.now(timezone.utc)
        assert (await send(ctx, token, beat(at=now, balance=1000.0)))[1]["stateDisposition"] == "accepted"
        for at, why in ((now, "out_of_order"), (now - timedelta(seconds=5), "out_of_order"), (now + timedelta(minutes=5), "clock_window"), (now - timedelta(days=1), "out_of_order")):
            main.account_data_store.clear()
            assert (await send(ctx, token, beat(at=at, balance=5.0)))[1]["stateDisposition"] == why
        await asyncio.gather(*(send(ctx, token, beat(at=now + timedelta(milliseconds=n), balance=1000.0 + n)) for n in range(20, 0, -1)))
        main.account_data_store.clear()
        status = await view(ctx, ALICE)
        assert (status["accounts"] or status["stale_accounts"])[A]["balance"] == 1020
    run(ctx, scenario)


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
        assert float(row["average_entry"]) == 42050.5 or not row["is_active"]
    run(ctx, scenario)


def test_finding_B2_a_close_without_a_result_is_not_reported_as_zero(ctx):      # noqa: F811
    async def scenario():
        token = await ctx.pair(ALICE)
        await send(ctx, token, beat(closedTrades=[dict(symbol="US30", direction="Buy", pnl=None, balanceAfter=None)]))
        print(ctx.telegram)
        assert not any("0.00" in m for _, m in ctx.telegram)
    run(ctx, scenario)


def test_the_published_version_loses_its_figures_until_it_is_updated(ctx):      # noqa: F811
    """v1.2 as installed today. By design, but it decides the order of the rollout."""
    async def scenario():
        token = await ctx.pair(ALICE)
        body = beat(hasPositions=True, openPositionCount=1, positions=[POSITION], accountType="2step_eval", riskPerTradeIdea=dict(applicable=False),
                    alerts=[dict(type="daily", level="danger", message="Daily loss 80%")])
        for key in ("accountTypeSource", "accountSizeSource"):
            del body[key]
        code, answer = await send(ctx, token, body)
        assert code == 200 and answer["balance"] is None and answer["alerts_fired"] == 0
        assert (await view(ctx, ALICE))["accounts"][A]["extensionUpgradeRequired"] is True
    run(ctx, scenario)


def test_after_everything_closed_a_frozen_position_is_released(ctx):      # noqa: F811
    async def scenario():
        token = await ctx.pair(ALICE)
        for body in (beat(hasPositions=True, openPositionCount=1, positions=[POSITION]), beat(hasPositions=True, openPositionCount=1, positions=[dict(POSITION, openPrice=42050.5)]), beat(),
                     beat(hasPositions=True, openPositionCount=1, positions=[dict(POSITION, openPrice=42050.5)])):
            await asyncio.sleep(0.01)
            await send(ctx, token, dict(body, timestamp=datetime.now(timezone.utc).isoformat()))
        assert (await stored(ctx, A)) == {("US30", "Buy", 42050.5): True}
    run(ctx, scenario)


def test_two_browsers_on_one_account_at_once(ctx):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, broker(rows=[ROW()])) as one, tab(ctx, ALICE, broker(rows=[ROW()])) as two:
            for _ in range(5):
                await asyncio.gather(one.poll(), two.poll())
            assert await stored(ctx, A) == {("US30", "Buy", 42000.5): True} and not ctx.telegram
            assert all(status == 200 for op, status, _ in one.answers + two.answers if op == "data")
    run(ctx, scenario)


def test_finding_B3_a_warning_that_could_not_be_sent_is_sent_later(ctx, monkeypatch):      # noqa: F811
    """The heartbeat that carries the level is stored first, so the next one sees no change."""
    async def scenario():
        real, calls = main.send_telegram, []

        async def flaky(message, chat_id=None):
            calls.append(message)
            if len(calls) == 1:
                return                                              # main.send_telegram logs a failure and goes on
            await real(message, chat_id)

        monkeypatch.setattr(main, "send_telegram", flaky)
        token, alert = await ctx.pair(ALICE), dict(type="daily_loss", level="critical", message="Daily loss critical")
        codes = []
        for _ in range(3):
            await asyncio.sleep(0.01)
            codes.append((await send(ctx, token, beat(alerts=[alert])))[0])
        print("answers", codes, "attempts", len(calls), "arrived", len(ctx.telegram))
        assert len(ctx.telegram) == 1
    run(ctx, scenario)


def test_without_a_subscription_nothing_is_sent_and_nothing_is_kept_back(ctx, monkeypatch):      # noqa: F811
    from app.services import telegram_limits

    async def no(*_):
        return False

    async def scenario():
        monkeypatch.setattr(telegram_limits, "connector_allowed", no)
        async with tab(ctx, ALICE, broker(rows=[ROW()])) as me:
            await me.poll()
            await me.show(broker(balance="99900.00"))
            sent, answer = await me.poll()
            assert len(sent["closedTrades"]) == 1 and answer["closedTradesDisabled"] == 1 and answer["closedTradesDelivered"] == 0 and not ctx.telegram
            assert (await me.poll())[0]["closedTrades"] == []
    run(ctx, scenario)


def test_switch_after_first_accepted_row_keeps_only_original_owner(ctx):
    async def scenario():
        async with tab(ctx) as me:
            await me.show(grid([trade(n) for n in range(40)]))
            await me.page.evaluate(RENDER)
            await me.page.evaluate("""id=>{
                const send = chrome.runtime.sendMessage
                chrome.runtime.sendMessage = async m=>{
                    const answer = await send(m)
                    if(m.op==='trade') document.querySelector('pre').textContent='Account '+id+'\\nBalance 1.00'
                    return answer
                }
                return ext.scrapeAndSyncHistory(ext.detectAccountConfig())
            }""", A2)
            assert await me.page.evaluate("ext.detectAccountConfig().accountId") == A2
            assert [str(r["account_id"]) for r in await ctx.q("SELECT account_id FROM trades")] == [A]
    run(ctx, scenario)

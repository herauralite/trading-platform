"""Fifth independent round on #374. The corrected rules look at the size and at the symbols of the two books, and the
earlier probes always used two books without a common symbol. Here the books are flat, equal or alike, and one account
really does change everything between two polls. ENGINE=webkit as in test_fp_fourth.py.

``test_open_*`` assert what a release needs."""
import asyncio
import os

import pytest

from app import main
from tests import test_fp_fourth as fourth
from tests.test_fp_fourth import A, A2, ALICE, DOW, GOLD, NAS, P100, P50, ROW, acc, both, ctx, nothing_false, put, pytestmark, run, shell, stored, title, trades, view  # noqa: F401

tab = fourth.webkit if os.getenv("ENGINE") == "webkit" else fourth.tab
DOW2 = ROW(price="42010.5")
# (what the first account holds, what the second one holds)
BOOKS = {"no common symbol": ([DOW], [GOLD]), "both flat": ([], []), "flat, then positions": ([], [GOLD]), "positions, then flat": ([DOW], []),
         "same symbol, other price": ([DOW], [DOW2]), "copied trades": ([DOW], [DOW]), "one of two in common": ([DOW, NAS], [DOW2, GOLD])}
books = pytest.mark.parametrize("book", list(BOOKS))


async def polls(me, n):
    return [(await me.poll())[0] for _ in range(n)]


def balances(seen):
    return [s and s["balance"] for s in seen]


# ── a switch between two accounts of one size, nobody deserves a message ────
@books
def test_open_W1_a_clean_switch_is_read(ctx, book):      # noqa: F811
    async def scenario():
        one, two = BOOKS[book]
        async with tab(ctx, ALICE, acc(A, 103000, *one)) as me:
            await polls(me, 1)
            await me.show(acc(A2, 97500, *two))
            seen = await polls(me, 8)
            print(f"{book}: {balances(seen)}")
            await nothing_false(ctx, A, A2)
            assert seen[-1]["balance"] == 97500
    run(ctx, scenario)


@both
@books
def test_open_W2_the_figures_come_first(ctx, book, reuse):      # noqa: F811
    async def scenario():
        one, two = BOOKS[book]
        async with tab(ctx, ALICE, acc(A, 103000, *one)) as me:
            await polls(me, 1)
            await put(me, acc(A, 97500, *two), reuse)
            early = await polls(me, 1)
            await put(me, acc(A2, 97500, *two), reuse)
            seen = await polls(me, 4)
            print(f"{book}: under the old login {balances(early)}, then {balances(seen)} | {title(ctx)} | {await stored(ctx, A)}")
            await nothing_false(ctx, A, A2)
    run(ctx, scenario)


@both
@books
@pytest.mark.parametrize("n", [1, 3])
def test_open_W3_the_login_comes_first(ctx, book, reuse, n):      # noqa: F811
    """The second account was at 103,000 this morning and still is. The first is at 97,500."""
    async def scenario():
        one, two = BOOKS[book]
        async with tab(ctx, ALICE, acc(A2, 103000, *two)) as me:
            await polls(me, 1)
            await me.show(acc(A, 97500, *one))
            await polls(me, 3)
            settled = title(ctx)
            await put(me, acc(A2, 97500, *one), reuse)
            early = await polls(me, n)
            await put(me, acc(A2, 103000, *two), reuse)
            seen = await polls(me, 4)
            print(f"{book}: old figures {balances(early)}, then {balances(seen)} | {settled} {title(ctx)} | {await stored(ctx, A2)}")
            await nothing_false(ctx, A, A2)
    run(ctx, scenario)


# ── one account that really changes everything between two polls ────────────
TURNS = {"stop and reverse": ([DOW], [ROW("US30", "Sell", price="41990.5")]), "into another symbol": ([DOW], [GOLD]), "two into one": ([DOW, NAS], [GOLD]),
         "closed, still flat": ([DOW], []), "scale in": ([DOW], [DOW, DOW2])}


@pytest.mark.parametrize("turn", list(TURNS))
def test_open_X1_a_true_turnover_keeps_being_watched(ctx, turn):      # noqa: F811
    """The login never changes. The old position closed with a loss of 5,200 and the next one is already open."""
    async def scenario():
        before, after = TURNS[turn]
        async with tab(ctx, ALICE, acc(A, 100000, *before)) as me:
            await polls(me, 2)
            await me.show(acc(A, 94800, *after))
            seen = await polls(me, 8)
            waited = title(ctx)
            await me.show(acc(A, 92000, *after))            # and it goes on
            later = await polls(me, 4)
            during = title(ctx)
            shown = (await view(ctx, ALICE))["accounts"][A]
        async with tab(ctx, ALICE, acc(A, 92000, *after)) as again:
            await polls(again, 2)
        print(f"{turn}: {balances(seen)} {balances(later)} | sent before a reload {waited} / {during} | after it {title(ctx)} | dashboard {shown['balance']} {shown.get('status')}")
        assert seen[-1]["balance"] == 94800 and any("DAILY" in t for t in waited)
    run(ctx, scenario)


def test_open_X2_what_the_first_quiet_moment_reports(ctx):      # noqa: F811
    """US30 lost 400, gold then won 900, and the account is flat. Two results, one close is seen."""
    async def scenario():
        async with tab(ctx, ALICE, acc(A, 100000, DOW)) as me:
            await polls(me, 2)
            await me.show(acc(A, 99600, GOLD))
            await polls(me, 3)
            await me.show(acc(A, 100500))
            last = (await polls(me, 3))[-1]
            print("telegram:", [m.replace("\n", " / ") for _, m in ctx.telegram], "| last", last["balance"], "|", await stored(ctx, A))
            assert last["balance"] == 100500
            assert not any("US30" in m and "500.00" in m.split("Balance")[0] for _, m in ctx.telegram)
    run(ctx, scenario)


def test_a_bound_panel_reports_a_turnover(ctx):      # noqa: F811
    async def scenario():
        bind = lambda h: h.replace("<pre", f"<pre data-account-id={A}", 1)      # noqa: E731
        async with tab(ctx, ALICE, bind(acc(A, 100000, DOW))) as me:
            await polls(me, 2)
            await me.show(bind(acc(A, 94800, GOLD)))
            seen = await polls(me, 2)
            print(balances(seen), title(ctx))
            assert seen[-1]["balance"] == 94800 and any("DAILY" in t for t in title(ctx))
    run(ctx, scenario)


# ── messages the second account deserves ────────────────────────────────────
@both
@pytest.mark.parametrize("how", ["clean", "figures first", "login first"])
def test_the_second_account_gets_its_own_warnings_once(ctx, how, reuse):      # noqa: F811
    """T2 with 94,000: 6,000 below its size. A fresh page says what the right messages are."""
    async def scenario():
        there = acc(A2, 94000, GOLD)
        async with tab(ctx, ALICE, acc(A, 100000, DOW)) as me:
            await polls(me, 1)
            if how != "clean":
                await put(me, acc(A, 94000, GOLD) if how == "figures first" else acc(A2, 100000, DOW), reuse)
                await polls(me, 3)
            await put(me, there, reuse)
            await polls(me, 5)
            got = list(ctx.telegram)
        main.account_data_store.clear()
        async with ctx.db.begin() as conn:
            from sqlalchemy import text
            await conn.execute(text("UPDATE trading_accounts SET metadata='{}'::jsonb WHERE external_account_id=:a"), {"a": A2})
        ctx.telegram.clear()
        async with tab(ctx, ALICE, there) as fresh:
            await polls(fresh, 3)
        print(how, "switch:", [m.replace("\n", " / ") for _, m in got], "| fresh page:", title(ctx))
        assert sorted(got) == sorted(ctx.telegram) and len(got) == 1
        assert all(f"Account: {A2}" in m and A not in m for _, m in got)
        assert (await view(ctx, ALICE))["accounts"][A]["balance"] in (100000, None)
        assert not await trades(ctx)
    run(ctx, scenario)


# ── how the page says that it is loading ────────────────────────────────────
def page(html, button, screen):
    return f"{button}<div style='position:fixed;inset:0;background:#000'>{screen}</div>{html}"


LOADING = {"the words of the earlier probe": ("<button disabled>Accounts</button>", "Loading account"), "login only": (f"<button disabled>{A2}</button>", ""), "login with a sign": (f"<button disabled>#{A2}</button>", ""),
           "size first": (f"<button disabled>100K {A2}</button>", ""), "name first": (f"<button disabled>2-Step Phase 1 100K {A2}</button>", ""),
           "Loading...": ("", "Loading..."), "Please wait": ("", "Please wait"), "a spinner without words": ("", "<div class=spinner></div>"),
           "class, not attribute": ("<div class='select select--disabled'>Accounts</div>", ""), "Switching account": ("", "Switching account")}


@pytest.mark.parametrize("how", list(LOADING))
def test_open_Y1_other_ways_to_say_loading(ctx, how):      # noqa: F811
    """Two flat 100K accounts, so nothing but the loading state can tell. Old figures under the new login for three polls."""
    async def scenario():
        button, screen = LOADING[how]
        async with tab(ctx, ALICE, acc(A2, 103000)) as me:
            await polls(me, 1)
            await me.show(acc(A, 97500))
            await polls(me, 3)
            await me.show(page(acc(A2, 97500), button, screen))
            early = await polls(me, 3)
            await me.show(acc(A2, 103000))
            seen = await polls(me, 3)
            print(f"{how}: {balances(early)} then {balances(seen)} | {title(ctx)}")
            assert seen[-1]["balance"] == 103000
            await nothing_false(ctx, A, A2)
    run(ctx, scenario)


@pytest.mark.parametrize("extra", ["<button disabled>Live chat</button>", "<button disabled>Account settings</button>", "<button disabled>Demo</button>", "<div>Loading portfolio analytics</div>", "<button disabled>Buy</button>"])
def test_open_Y2_something_else_on_the_page_is_disabled(ctx, extra):      # noqa: F811
    async def scenario():
        async with tab(ctx, ALICE, acc(A, 100000, DOW) + extra) as me:
            seen = await polls(me, 4)
            print(extra, balances(seen))
            assert seen[-1] and seen[-1]["balance"] == 100000
    run(ctx, scenario)


# ── sizes, again without the help of two different books ────────────────────
SIZES = {"scaled 100K to 120K, flat": (acc(A, 108000), acc(A, 120000, header="2-Step Master 120K"), 120000),
         "scaled, then a trade": (acc(A, 108000), acc(A, 120000, GOLD, header="2-Step Master 120K"), 120000),
         "5K grown to 10,500, both flat": (acc(A, 10000, header="2-Step Phase 1 10K"), acc(A2, 10500, header="2-Step Master 5K"), 10500),
         "50K grown to 76,000, same symbol": (acc(A, 100000, DOW), acc(A2, 76000, DOW2, header="2-Step Master 50K"), 76000),
         "ordinary 100K to 50K, flat": (acc(A, 101000), acc(A2, 49000, header=P50), 49000)}


@pytest.mark.parametrize("name", list(SIZES))
def test_open_Z1_sizes_without_different_books(ctx, name):      # noqa: F811
    async def scenario():
        first, then, want = SIZES[name]
        async with tab(ctx, ALICE, first) as me:
            await polls(me, 2)
            await me.show(then)
            seen = await polls(me, 8)
            print(f"{name}: {balances(seen)} | {title(ctx)}")
            assert seen[-1]["balance"] == want
    run(ctx, scenario)


assert asyncio and shell and P100

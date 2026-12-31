"""Fifth round on the database change: what a hold needs to end, and what the new checks refuse that is true.
The register of displayed times is the one of test_fp_migration_fourth.py. ``test_open_*`` assert what a release needs."""
import asyncio
from datetime import datetime, timedelta, timezone
import os
from zoneinfo import ZoneInfo

import pytest

from tests.test_fp_migration_adapted import DAYS, SQL, migrate, old_rows, psql, rows_of, with_new
from tests.test_fp_migration_fourth import Register
from tests.test_fp_recheck import post, script
from tests.test_fp_review import A, A2, ALICE, B, BOB, ctx, pytestmark, run, trade  # noqa: F401

LA = "America/Los_Angeles"


def zone(r):
    return "UTC" if r["account_id"] == B else LA


def fits(book):
    """Imported twice, from two zones: the zone is the one in which the stored time shows what the register says."""
    return lambda r: next(z for z in ("UTC",) * (r["account_id"] == B) + (LA, "Asia/Tokyo") if r["closed_at"].astimezone(ZoneInfo(z)).replace(tzinfo=timezone.utc) == book.time(r))


async def holds(c):
    return {r["account_id"]: r["reason"] for r in await c.q("SELECT account_id,reason FROM fp_history_holds")}


async def cut_over(c, monkeypatch, defer=(A,), twice=False):
    """The first run. A stays on hold, B is moved."""
    book = Register()
    mine, his = book.deals(A, 0, DAYS[:4]), book.deals(B, 20, DAYS[:4])
    jobs = [(mine, LA, ALICE, A), (his, "UTC", BOB, B)] + ([(mine, "Asia/Tokyo", ALICE, A)] if twice else [])
    await old_rows(c, monkeypatch, *jobs)
    before = await rows_of(c)
    assert await migrate(c, book.files(before, fits(book), defer=defer)) == "done"
    return book, mine, his, before


def of(rows, who):
    return [r for r in rows if r["account_id"] == who]


def test_a_release_with_full_evidence(ctx, monkeypatch):      # noqa: F811
    async def scenario():
        book, mine, his, before = await cut_over(ctx, monkeypatch)
        assert await holds(ctx) == {A: "unverified"}
        await with_new(ctx, his + [trade(29, closed=DAYS[4])], "Asia/Tokyo", BOB, B)      # the other one goes on meanwhile
        others = of(await rows_of(ctx), B)
        assert await migrate(ctx, book.files(of(before, A), zone)) == "done"
        after = await rows_of(ctx)
        assert not await holds(ctx) and of(after, B) == others
        assert [{**r, "closed_at": 0} for r in of(after, A)] == [{**r, "closed_at": 0} for r in of(before, A)]
        assert all(r["closed_at"] == book.time(r) for r in of(after, A))
        for z in ("UTC", "Asia/Tokyo"):
            await with_new(ctx, mine, z)
        assert await rows_of(ctx) == after
        await with_new(ctx, mine + [mine[0], trade(9, closed=DAYS[5])], "UTC")           # equal closes and new ones are taken again
        assert len(of(await rows_of(ctx), A)) == 6
        assert (await migrate(ctx, book.files(of(before, A), zone))) != "done"            # and not twice
    run(ctx, scenario)


@pytest.mark.parametrize("wrong", ["nothing", "one row missing", "one provider row missing", "wrong zone", "the other login", "both logins", "deferred as well", "guard dropped", "guard disabled", "hold table gone", "later than stored"])
def test_a_release_that_must_not_happen(ctx, monkeypatch, wrong):      # noqa: F811
    async def scenario():
        book, _, _, before = await cut_over(ctx, monkeypatch)
        good, now = book.files(of(before, A), zone), await rows_of(ctx)
        one = "WHERE trade_id=(SELECT min(trade_id) FROM fp_reviewed_closes);"
        files = {"nothing": "", "one row missing": good + f"DELETE FROM fp_provider_closes {one} DELETE FROM fp_reviewed_closes {one}", "one provider row missing": good + f"DELETE FROM fp_provider_closes {one}",
                 "wrong zone": book.files(of(before, A), "Asia/Tokyo"), "the other login": book.files(of(now, B), zone), "both logins": book.files(of(before, A) + of(now, B), zone),
                 "deferred as well": good + f"INSERT INTO fp_defer VALUES ('{A}');",
                 "later than stored": good}.get(wrong, good)
        if wrong == "later than stored":
            await script(ctx, f"UPDATE trades SET logged_at='2026-01-01Z' WHERE id=(SELECT min(id) FROM trades WHERE account_id='{A}')")
        if wrong.startswith("guard"):
            await script(ctx, "DROP TRIGGER fp_guard_history ON trades" if wrong == "guard dropped" else "ALTER TABLE trades DISABLE TRIGGER fp_guard_history")
        if wrong == "hold table gone":
            await script(ctx, "DROP TRIGGER fp_guard_history ON trades; DROP TABLE fp_history_holds")
        got = await migrate(ctx, files)
        print(wrong, "->", got)
        assert got != "done" and await rows_of(ctx) == now
        if wrong != "hold table gone":
            assert await holds(ctx) == {A: "unverified"}
        if not wrong.startswith(("guard", "hold", "later")):
            assert await post(ctx, await ctx.pair(ALICE), closeOccurrence=0) == 409
            assert await migrate(ctx, good) == "done"
    run(ctx, scenario)


@pytest.mark.parametrize("how", ["killed", "two at once"])
def test_a_release_that_is_disturbed(ctx, monkeypatch, how):      # noqa: F811
    async def scenario():
        book, _, _, before = await cut_over(ctx, monkeypatch)
        url, schema = os.environ["TALITRADE_TEST_DATABASE_URL"], (await ctx.q("SELECT current_schema() AS s"))[0]["s"]
        good, now = f"SET search_path={schema};" + book.files(of(before, A), zone), await rows_of(ctx)
        if how == "killed":
            assert (await asyncio.to_thread(psql, url, good + SQL.replace("COMMIT;", "SELECT pg_terminate_backend(pg_backend_pid());"))).returncode
            assert await rows_of(ctx) == now and await holds(ctx) == {A: "unverified"}
            assert not (await asyncio.to_thread(psql, url, good + SQL)).returncode
        else:
            got = await asyncio.gather(*[asyncio.to_thread(psql, url, good + SQL) for _ in range(2)])
            print([g.returncode for g in got], [g.stderr.strip()[:110] for g in got])
            assert sorted(bool(g.returncode) for g in got) == [False, True]
        assert not await holds(ctx) and all(r["closed_at"] == book.time(r) for r in of(await rows_of(ctx), A))
    run(ctx, scenario)


def test_open_P1_a_login_imported_from_two_zones_gets_out_of_its_hold(ctx, monkeypatch):      # noqa: F811
    """The commonest reason for a hold. The evidence is complete and true for all eight rows of the four closes."""
    async def scenario():
        book, _, _, before = await cut_over(ctx, monkeypatch, defer=(), twice=True)
        now = await rows_of(ctx)
        got = await migrate(ctx, book.files(of(now, A), fits(book)))
        print(await holds(ctx), "| release with true evidence:", got, "| rows", len(of(now, A)), "for 4 closes")
        assert got == "done"
    run(ctx, scenario)


def test_open_P2_a_login_with_a_row_without_a_time(ctx, monkeypatch):      # noqa: F811
    async def scenario():
        book = Register()
        await old_rows(ctx, monkeypatch, (book.deals(A, 0, DAYS[:3]), LA, ALICE, A), (book.deals(B, 20, DAYS[:3]), "UTC", BOB, B))
        await script(ctx, f"INSERT INTO trades(account_id,symbol,direction,pnl,source) VALUES ('{A}','US30','Buy',5,'scraper')")
        before = await rows_of(ctx)
        assert await migrate(ctx, book.files(before, zone, defer=(A,))) == "done"
        got = await migrate(ctx, book.files([r for r in of(before, A) if r["closed_at"]], zone))
        print("release:", got, "| new history while held:", await post(ctx, await ctx.pair(ALICE), closeOccurrence=0))
        assert got == "done"
    run(ctx, scenario)


@pytest.mark.parametrize("told,real", [("America/New_York", LA), ("Europe/London", "Asia/Tokyo"), ("Asia/Tokyo", LA)])
def test_open_P3_one_mistake_in_both_files(ctx, monkeypatch, told, real):      # noqa: F811
    """Not detectable in general. For the record: which direction the new check against the time of storing finds."""
    async def scenario():
        book, now = Register(), datetime.now(timezone.utc).replace(microsecond=0)
        times = [f"{now - timedelta(hours=h):%d.%m.%Y %H:%M:%S}" for h in (90, 60, 40, 30)]
        await old_rows(ctx, monkeypatch, (book.deals(A, 0, times), real, ALICE, A))
        before = await rows_of(ctx)
        false = lambda r: r["closed_at"].astimezone(ZoneInfo(told)).replace(tzinfo=timezone.utc)      # noqa: E731
        got = await migrate(ctx, book.files(before, told, reviewed=false, provider=false))
        print(f"written in {real}, both files say {told}: {got}")
        assert got != "done"
    run(ctx, scenario)


def test_open_P4_a_broker_clock_two_seconds_ahead(ctx, monkeypatch):      # noqa: F811
    """A close stored at once. The broker's clock is a little ahead, the evidence is true, and one such row stops all logins."""
    async def scenario():
        book = Register()
        await old_rows(ctx, monkeypatch, (book.deals(A, 0, DAYS[:2]), LA, ALICE, A), (book.deals(B, 20, DAYS[:2]), "UTC", BOB, B))
        before = await rows_of(ctx)
        await script(ctx, f"UPDATE trades SET logged_at='{(book.time(before[0]) - timedelta(seconds=2)).isoformat()}' WHERE id={before[0]['id']}")
        got = await migrate(ctx, book.files(before, zone))
        names = before[0]["account_id"] in got
        print(got, "| the message names the login:", names)
        assert await rows_of(ctx) == before
        assert got == "done"
    run(ctx, scenario)


assert A2

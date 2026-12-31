"""Fourth round on the database change. The register below is what the broker displayed. Only the test knows it, and nothing in it is worked out from the database.

test_fp_migration_adapted.py is #379's version of my third round: this file only borrows its harness (the published 1.2 in Chromium, psql)."""
import asyncio
from datetime import datetime, timedelta, timezone
import os
import subprocess
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from app import main
from tests.test_fp_migration_adapted import DAYS, SQL, migrate, old_rows, psql, rows_of, shown, utc, with_new
from tests.test_fp_recheck import OLD, post, script
from tests.test_fp_review import A, A2, ALICE, B, BOB, ctx, pytestmark, run, trade  # noqa: F401

FILES = """CREATE TEMP TABLE fp_reviewed_closes(trade_id integer PRIMARY KEY, account_id text NOT NULL, original timestamptz NOT NULL, browser_zone text NOT NULL, canonical timestamptz NOT NULL);
CREATE TEMP TABLE fp_provider_closes(trade_id integer PRIMARY KEY, account_id text NOT NULL, displayed_utc timestamptz NOT NULL);
CREATE TEMP TABLE fp_defer(account_id text PRIMARY KEY);"""


class Register:
    """Trades with the time the broker showed for them, found again by account and result."""
    def __init__(self):
        self.shown = {}

    def deals(self, who, start, times):
        rows = [trade(start + n, closed=t) for n, t in enumerate(times)]
        for r, t in zip(rows, times):
            self.shown[(who, float(r["v"][4]))] = t
        return rows

    def time(self, r):
        return utc(self.shown[(r["account_id"], float(r["pnl"]))])

    def files(self, rows, zone, *, defer=(), reviewed=None, provider=None):
        rows = [r for r in rows if r["source"] == "scraper" and r["connector_type"] in (None, "fundingpips_extension") and r["account_id"] not in defer]
        reviewed, provider = reviewed or self.time, provider or self.time
        z = zone if callable(zone) else lambda r: zone
        sql = FILES + "".join(f"INSERT INTO fp_defer VALUES ('{a}');" for a in defer)
        if rows:
            sql += "INSERT INTO fp_reviewed_closes VALUES " + ",".join(f"({r['id']},'{r['account_id']}','{r['closed_at'].isoformat()}','{z(r)}','{reviewed(r).isoformat()}')" for r in rows) + ";"
            sql += "INSERT INTO fp_provider_closes VALUES " + ",".join(f"({r['id']},'{r['account_id']}','{provider(r).isoformat()}')" for r in rows) + ";"
        return sql


async def column(c):
    return bool(await c.q("SELECT 1 FROM information_schema.columns WHERE table_name='trades' AND column_name='close_occurrence' AND table_schema=current_schema()"))


CLOCKS = {"America/Los_Angeles": (("08.03", "01:59:59 02:00:00 02:30:00 02:59:59 03:00:00 03:30:00"), ("01.11", "00:59:59 01:00:00 01:30:00 01:59:59 02:00:00")),
          "Europe/London": (("29.03", "00:59:59 01:00:00 01:30:00 01:59:59 02:00:00 02:30:00"), ("25.10", "00:59:59 01:00:00 01:30:00 01:59:59 02:00:00")),
          "America/St_Johns": (("08.03", "01:59:59 02:00:00 02:30:00 03:00:00 03:30:00"), ("01.11", "00:59:59 01:00:00 01:30:00 02:00:00")),
          "Australia/Lord_Howe": (("04.10", "01:59:59 02:00:00 02:15:00 02:29:59 02:30:00 02:45:00"), ("05.04", "01:29:59 01:30:00 01:45:00 01:59:59 02:00:00")),
          "Pacific/Chatham": (("27.09", "02:44:59 02:45:00 03:15:00 03:44:59 03:45:00 04:15:00"), ("05.04", "02:44:59 02:45:00 03:15:00 03:44:59 03:45:00"))}


@pytest.mark.parametrize("which", [0, 1], ids=["spring", "autumn"])
@pytest.mark.parametrize("zone", list(CLOCKS))
def test_both_changes_of_the_clock(ctx, monkeypatch, zone, which):      # noqa: F811
    async def scenario():
        date, times = CLOCKS[zone][which]
        book = Register()
        deals = book.deals(A, 0, [shown(date, t) for t in times.split()])
        await old_rows(ctx, monkeypatch, (deals, zone, ALICE, A))
        before = await rows_of(ctx)
        # Did 1.2 really meet the change? In spring a time that does not exist is moved, in autumn one exists twice.
        odd = 0
        for r in before:
            local = datetime.strptime(book.shown[(A, float(r["pnl"]))], "%d.%m.%Y %H:%M:%S")
            odd += (r["closed_at"].astimezone(ZoneInfo(zone)).replace(tzinfo=None) != local) if not which else len({local.replace(tzinfo=ZoneInfo(zone), fold=f).utcoffset() for f in (0, 1)}) == 2
        got = await migrate(ctx, book.files(before, zone))
        after = await rows_of(ctx)
        right = sum(r["closed_at"] == book.time(r) for r in after)
        await with_new(ctx, deals, "Asia/Tokyo")
        print(f"{zone} {date}: {odd} special times of {len(before)}, {got}, right {right}, after a reread {len(await rows_of(ctx))}")
        assert odd and got == "done" and right == len(before) == len(await rows_of(ctx))
    run(ctx, scenario)


def test_open_V1_the_same_mistake_in_both_files(ctx, monkeypatch):      # noqa: F811
    """What stays with the people: nothing in the database contradicts them. A close after its own import could."""
    async def scenario():
        book = Register()
        now = datetime.now(timezone.utc).replace(microsecond=0)
        times = [f"{now - timedelta(hours=h):%d.%m.%Y %H:%M:%S}" for h in (30, 20, 6, 1)]
        await old_rows(ctx, monkeypatch, (book.deals(A, 0, times), "America/Los_Angeles", ALICE, A))
        before = await rows_of(ctx)
        wrong = lambda r: r["closed_at"].astimezone(ZoneInfo("Asia/Tokyo")).replace(tzinfo=timezone.utc)      # noqa: E731
        got = await migrate(ctx, book.files(before, "Asia/Tokyo", reviewed=wrong, provider=wrong))
        late = await ctx.q("SELECT count(*) AS n FROM trades WHERE closed_at > logged_at")
        print("both files wrong:", got, "| closes that now lie after the moment they were stored:", late[0]["n"], "of 4")
        assert got != "done"
    run(ctx, scenario)


@pytest.mark.parametrize("wrong", ["reviewed", "provider"])
def test_a_mistake_in_one_file_changes_nothing(ctx, monkeypatch, wrong):      # noqa: F811
    async def scenario():
        book = Register()
        await old_rows(ctx, monkeypatch, (book.deals(A, 0, DAYS[:4]), "America/Los_Angeles", ALICE, A))
        before = await rows_of(ctx)
        got = await migrate(ctx, book.files(before, "Asia/Tokyo", **{wrong: lambda r: r["closed_at"].astimezone(ZoneInfo("Asia/Tokyo")).replace(tzinfo=timezone.utc)}))
        assert got != "done" and await rows_of(ctx) == before and not await column(ctx)
        assert await migrate(ctx, book.files(before, "America/Los_Angeles")) == "done"
    run(ctx, scenario)


def test_open_V2_one_doubled_login_does_not_stop_the_others(ctx, monkeypatch):      # noqa: F811
    """Three people. One history was imported from two zones, one login has a row without a time."""
    async def scenario():
        book = Register()
        twice, fine = book.deals(A, 0, DAYS[:4]), book.deals(B, 20, DAYS[:4])
        await old_rows(ctx, monkeypatch, (twice, "America/Los_Angeles", ALICE, A), (twice, "Asia/Tokyo", ALICE, A), (fine, "Europe/London", BOB, B))
        await script(ctx, f"INSERT INTO trades(account_id,symbol,direction,pnl,source) VALUES ('{A2}','US30','Buy',5,'scraper')")
        before = await rows_of(ctx)
        first = {r["id"] for r in before if r["account_id"] == A}
        first = set(sorted(first)[:4])
        zone = lambda r: "Europe/London" if r["account_id"] == B else "America/Los_Angeles" if r["id"] in first else "Asia/Tokyo"      # noqa: E731
        got = await migrate(ctx, book.files(before, zone, defer=(A2,)))
        after = await rows_of(ctx)
        holds = {r["account_id"]: r["reason"] for r in await ctx.q("SELECT account_id,reason FROM fp_history_holds")}
        print(got, holds)
        assert got == "done" and holds == {A: "duplicate", A2: "unverified"}
        assert [r for r in after if r["account_id"] != B] == [r for r in before if r["account_id"] != B]
        assert all(r["closed_at"] == book.time(r) for r in after if r["account_id"] == B)
        await with_new(ctx, twice, "UTC"), await with_new(ctx, fine, "Asia/Tokyo", BOB, B)
        assert await rows_of(ctx) == after
        assert await post(ctx, await ctx.pair(BOB), accountId=A, closeOccurrence=0) == 403
    run(ctx, scenario)


@pytest.mark.parametrize("other", ["realtime", "manual", "other connector"])
def test_open_V3_a_row_outside_the_review_with_the_same_key(ctx, monkeypatch, other):      # noqa: F811
    """A second record of one close that the script does not look at. One login must not stop everybody."""
    async def scenario():
        book = Register()
        await old_rows(ctx, monkeypatch, (book.deals(A, 0, DAYS[:2]), "America/Los_Angeles", ALICE, A), (book.deals(B, 20, DAYS[:2]), "UTC", BOB, B))
        before = await rows_of(ctx)
        source, connector = {"realtime": ("realtime", "fundingpips_extension"), "manual": ("manual", "fundingpips_extension"), "other connector": ("scraper", "other")}[other]
        await script(ctx, f"INSERT INTO trades(account_id,symbol,direction,pnl,closed_at,source,connector_type) SELECT account_id,symbol,direction,pnl,'{book.time(before[0]).isoformat()}','{source}','{connector}' FROM trades WHERE id={before[0]['id']}")
        before = await rows_of(ctx)
        got = await migrate(ctx, book.files(before, lambda r: "UTC" if r["account_id"] == B else "America/Los_Angeles"))
        print(other, "->", got)
        assert got == "done" or await rows_of(ctx) == before
        assert got == "done"
    run(ctx, scenario)


def test_open_V4_a_login_on_hold_can_be_released(ctx, monkeypatch):      # noqa: F811
    """After the reconciliation its evidence is complete. Is there a way that is written down?"""
    async def scenario():
        book = Register()
        await old_rows(ctx, monkeypatch, (book.deals(A, 0, DAYS[:3]), "America/Los_Angeles", ALICE, A), (book.deals(B, 20, DAYS[:3]), "UTC", BOB, B))
        before = await rows_of(ctx)
        zone = lambda r: "UTC" if r["account_id"] == B else "America/Los_Angeles"      # noqa: E731
        assert await migrate(ctx, book.files(before, zone, defer=(A,))) == "done"
        again = await migrate(ctx, book.files([r for r in before if r["account_id"] == A], zone))
        print("second run for the deferred login:", again)
        assert await rows_of(ctx) != before and again == "done"
    run(ctx, scenario)


def test_an_old_writer_that_waits_for_the_lock(ctx, monkeypatch):      # noqa: F811
    """Somebody forgot to stop the old backend. Its insert arrives while the script runs."""
    async def scenario():
        book = Register()
        await old_rows(ctx, monkeypatch, (book.deals(A, 0, DAYS[:3]), "America/Los_Angeles", ALICE, A))
        before = await rows_of(ctx)
        url = os.environ["TALITRADE_TEST_DATABASE_URL"]
        schema = (await ctx.q("SELECT current_schema() AS s"))[0]["s"]
        slow = f"SET search_path={schema};" + book.files(before, "America/Los_Angeles") + SQL.replace("DO $check$", "SELECT pg_sleep(2);\nDO $check$", 1)
        job = asyncio.create_task(asyncio.to_thread(psql, url, slow))
        await asyncio.sleep(1)
        r = before[0]
        old = f"SET search_path={schema}; INSERT INTO trades(account_id,symbol,direction,pnl,closed_at,source,connector_type) VALUES ('{A}','{r['symbol']}','{r['direction']}',{r['pnl']},'{r['closed_at'].isoformat()}','scraper','fundingpips_extension') ON CONFLICT (account_id,symbol,direction,closed_at,pnl) DO NOTHING;"
        late = await asyncio.to_thread(psql, url, old)
        done = await job
        print("script", done.returncode, "| old writer:", late.stderr.strip()[:150])
        assert not done.returncode and late.returncode
        assert [x["closed_at"] for x in await rows_of(ctx)] == [book.time(x) for x in before]
    run(ctx, scenario)


def dump(url, *a, stdin=None):
    return subprocess.run([*a, url.replace("+asyncpg", "")], input=stdin, capture_output=True, text=True)


def test_the_way_back_with_a_real_backup(ctx, monkeypatch):      # noqa: F811
    """pg_dump of the table before. The restore before and after new writes, and then the script once more."""
    async def scenario():
        book, url = Register(), os.environ["TALITRADE_TEST_DATABASE_URL"]
        if ":5518" in url:
            pytest.skip("pg_dump 18 is not here")
        deals = book.deals(A, 0, DAYS[:4])
        await old_rows(ctx, monkeypatch, (deals, "America/Los_Angeles", ALICE, A))
        before = await rows_of(ctx)
        schema = (await ctx.q("SELECT current_schema() AS s"))[0]["s"]
        saved = await asyncio.to_thread(dump, url, "pg_dump", "-t", f"{schema}.trades", "--clean", "--if-exists")
        assert not saved.returncode, saved.stderr
        good = book.files(before, "America/Los_Angeles")
        assert await migrate(ctx, good) == "done"
        await with_new(ctx, deals + [deals[0], trade(9, closed=DAYS[4])], "UTC")
        assert len(await rows_of(ctx)) == 6
        # Only undoing the constraint is not possible any more: there are two equal closes.
        try:
            await script(ctx, "BEGIN; ALTER TABLE trades DROP CONSTRAINT trades_dedup; ALTER TABLE trades ADD CONSTRAINT trades_dedup UNIQUE(account_id,symbol,direction,closed_at,pnl); COMMIT;")
            narrow = "possible"
        except Exception as exc:
            narrow = type(exc).__name__
        back = await asyncio.to_thread(psql, url, saved.stdout)
        lost = 6 - len(await rows_of(ctx))
        assert not back.returncode and await rows_of(ctx) == before and not await column(ctx)
        left = await ctx.q("SELECT 1 FROM information_schema.tables WHERE table_name='fp_history_holds'")
        again = await migrate(ctx, good)
        print("narrow constraint after new writes:", narrow, "| rows lost by the restore:", lost, "| fp_history_holds left behind:", bool(left), "| script again:", again)
        assert narrow != "possible" and lost == 2
        if again != "done":
            await script(ctx, "DROP TABLE fp_history_holds")
            assert await migrate(ctx, good) == "done"
        assert [x["closed_at"] for x in await rows_of(ctx)] == [book.time(x) for x in before]
    run(ctx, scenario)


def test_what_a_hold_covers(ctx, monkeypatch):      # noqa: F811
    async def scenario():
        book = Register()
        await old_rows(ctx, monkeypatch, (book.deals(A, 0, DAYS[:2]), "America/Los_Angeles", ALICE, A), (book.deals(B, 20, DAYS[:2]), "UTC", BOB, B))
        before = await rows_of(ctx)
        assert await migrate(ctx, book.files(before, "UTC", defer=(A,))) == "done"
        mine, his = await ctx.pair(ALICE), await ctx.pair(BOB)
        got = dict(scraper=await post(ctx, mine, closeOccurrence=0), scraper_again=await post(ctx, mine, closeOccurrence=0),
                   realtime=await post(ctx, mine, source="realtime", closedAt="2026-12-05T10:00:00Z"), other_person=await post(ctx, his, accountId=B, closeOccurrence=0),
                   his_key_on_mine=await post(ctx, his, closeOccurrence=0))
        print(got)
        assert got == dict(scraper=409, scraper_again=409, realtime=200, other_person=200, his_key_on_mine=403)
        assert OLD and main and text
    run(ctx, scenario)

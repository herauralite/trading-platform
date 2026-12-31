"""Third round, the database change. The published 1.2 writes the old history in Chromium, the real script moves it, the real 1.3 reads it again.

The manifest is made from what the broker displayed, which only the test knows. ``test_open_*`` assert what a release needs."""
import asyncio
from collections import Counter
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess

import pytest
from sqlalchemy import text

from app import main
from tests import test_fp_review as base
from tests.test_fp_recheck import MIGRATION, OLD, post, script
from tests.test_fp_review import A, A2, ALICE, B, BOB, beat, broker, ctx, grid, history, pytestmark, run, send, tab, trade  # noqa: F401

OLD_EXTENSION = Path(os.environ["LEGACY_CONTENT_JS"]).read_text()
SQL = MIGRATION.read_text()
TABLE = "CREATE TEMP TABLE fp_reviewed_closes(trade_id integer PRIMARY KEY, account_id text NOT NULL, original timestamptz NOT NULL, browser_zone text NOT NULL, canonical timestamptz NOT NULL);"


def shown(day, clock):
    return f"{day}.2026 {clock}"


def utc(display):
    return datetime.strptime(display, "%d.%m.%Y %H:%M:%S").replace(tzinfo=timezone.utc)


def account(who):
    return broker(who).split("<pre")[1]


def page(rows, who=A):
    return grid(rows).replace(f"Account {A}", f"Account {who}") if who != A else grid(rows)


async def with_old(c, rows, zone, user=ALICE, who=A):
    new, base.CONTENT = base.CONTENT, OLD_EXTENSION
    try:
        async with tab(c, user=user, zone=zone) as me:
            await history(me, page(rows, who))
            return Counter(s for o, s, _ in me.answers if o == "trade")
    finally:
        base.CONTENT = new


async def with_new(c, rows, zone, user=ALICE, who=A):
    async with tab(c, user=user, zone=zone) as me:
        await history(me, page(rows, who))


async def rows_of(c):
    return [dict(r) for r in await c.q("SELECT id,account_id,symbol,direction,pnl,closed_at,connector_type,source FROM trades ORDER BY id")]


async def released_before(c):
    """The table as main leaves it: five columns, and the rows come in through a request the old server took."""
    await script(c, "ALTER TABLE trades DROP CONSTRAINT trades_dedup; DELETE FROM trades; ALTER TABLE trades ADD CONSTRAINT trades_dedup UNIQUE (account_id,symbol,direction,closed_at,pnl,close_occurrence)")


async def old_rows(c, monkeypatch, *imports):
    """1.2 sends through the previous server's rule: no occurrence, the five columns decide."""
    model = main.TradeData
    real = main.log_trade

    async def previous(self, path, *a, **k):
        if path == "/extension/trade" and "closeOccurrence" not in (k.get("json") or {}):
            k["json"] = {**k["json"], "closeOccurrence": 0}
        return await send_real(self, path, *a, **k)
    kind = type(c.http)
    send_real = kind.post
    monkeypatch.setattr(kind, "post", previous)
    for rows, zone, user, who in imports:
        got = await with_old(c, rows, zone, user, who)
        assert set(got) == {200}, got
    monkeypatch.setattr(kind, "post", send_real)
    await script(c, OLD)
    main.account_data_store.clear()
    assert model and real


def manifest(rows, truth, zone_of, canonical=None):
    lines = []
    for r in rows:
        if r["source"] != "scraper" or r["connector_type"] not in (None, "fundingpips_extension"):
            continue
        z = zone_of(r)
        to = canonical(r) if canonical else truth[(r["account_id"], float(r["pnl"]))]
        lines.append(f"({r['id']},'{r['account_id']}','{r['closed_at'].isoformat()}','{z}','{to.isoformat()}')")
    # Independent synthetic provider register, never inferred from the zone.
    proof = [f"({r['id']},'{r['account_id']}','{truth[(r['account_id'], float(r['pnl']))].isoformat()}')" for r in rows
             if r["source"] == "scraper" and r["connector_type"] in (None, "fundingpips_extension")]
    return (TABLE + "INSERT INTO fp_reviewed_closes VALUES " + ",".join(lines) + ";"
            "CREATE TEMP TABLE fp_provider_closes(trade_id integer PRIMARY KEY,account_id text NOT NULL, displayed_utc timestamptz NOT NULL);"
            "INSERT INTO fp_provider_closes VALUES " + ",".join(proof) + ";")


async def migrate(c, prefix=""):
    try:
        await script(c, prefix + SQL)
        return "done"
    except Exception as exc:
        return f"{type(exc).__name__}: {str(exc).splitlines()[0]}"


ZONES = ["UTC", "America/Los_Angeles", "Asia/Tokyo", "Europe/London", "Asia/Kolkata", "Asia/Kathmandu", "America/St_Johns", "Pacific/Chatham", "Australia/Lord_Howe"]
DAYS = [shown("15.07", "23:59:59"), shown("16.07", "00:00:00"), shown("01.12", "00:30:00"), shown("01.12", "23:30:15"), shown("31.10", "12:00:00"), shown("01.11", "12:00:00"), shown("29.03", "12:00:00")]


@pytest.mark.parametrize("zone", ZONES)
def test_every_zone_from_1_2_to_1_3(ctx, monkeypatch, zone):      # noqa: F811
    async def scenario():
        rows = [trade(n, closed=DAYS[n % len(DAYS)]) for n in range(21)]
        truth = {(A, float(r["v"][4])): utc(DAYS[n % len(DAYS)]) for n, r in enumerate(rows)}
        await old_rows(ctx, monkeypatch, (rows, zone, ALICE, A))
        before = await rows_of(ctx)
        moved = sum(r["closed_at"] != truth[(A, float(r["pnl"]))] for r in before)
        assert await migrate(ctx, manifest(before, truth, lambda r: zone)) == "done"
        after = await rows_of(ctx)
        assert [{**r, "closed_at": 0} for r in after] == [{**r, "closed_at": 0} for r in before] and len(after) == 21
        assert all(r["closed_at"] == truth[(A, float(r["pnl"]))] for r in after)
        for other in (zone, "Asia/Tokyo", "America/New_York"):
            await with_new(ctx, rows, other)
        assert await rows_of(ctx) == after
        print(zone, "rows that had to move:", moved, "of", len(before))
    run(ctx, scenario)


def test_two_people_two_zones_in_one_account_and_other_connectors(ctx, monkeypatch):      # noqa: F811
    async def scenario():
        first = [trade(n, closed=DAYS[n % 4]) for n in range(10)]
        travel = [trade(n, closed=DAYS[n % 4]) for n in range(10, 20)]
        his = [trade(n, closed=DAYS[n % 4]) for n in range(20, 30)]
        truth = {(who, float(r["v"][4])): utc(r["v"][6] if len(r["v"]) > 6 else DAYS[n % 4]) for who, rows, start in ((A, first, 0), (A, travel, 10), (B, his, 20)) for n, r in enumerate(rows, start)}
        truth = {k: utc(DAYS[int(i) % 4]) for i, k in enumerate(truth)} if False else {**{(A, float(r["v"][4])): utc(DAYS[n % 4]) for n, r in enumerate(first)}, **{(A, float(r["v"][4])): utc(DAYS[n % 4]) for n, r in enumerate(travel, 10)}, **{(B, float(r["v"][4])): utc(DAYS[n % 4]) for n, r in enumerate(his, 20)}}
        await old_rows(ctx, monkeypatch, (first, "America/Los_Angeles", ALICE, A), (travel, "Asia/Tokyo", ALICE, A), (his, "Asia/Kolkata", BOB, B))
        async with ctx.db.begin() as conn:
            for extra in ("'realtime','fundingpips_extension'", "'scraper','ctrader'", "'manual','manual'"):
                await conn.execute(text(f"INSERT INTO trades(account_id,symbol,direction,pnl,closed_at,source,connector_type) VALUES ('{A}','US30','Buy',77.77,'2026-12-01 10:00Z',{extra}) ON CONFLICT DO NOTHING"))
                await conn.execute(text("UPDATE trades SET pnl=pnl+1 WHERE pnl>=77 AND pnl<90"))
        before = await rows_of(ctx)
        assert len(before) == 33
        zone = lambda r: "Asia/Kolkata" if r["account_id"] == B else "America/Los_Angeles" if float(r["pnl"]) in {float(x["v"][4]) for x in first} else "Asia/Tokyo"      # noqa: E731
        assert await migrate(ctx, manifest(before, truth, zone)) == "done"
        after = await rows_of(ctx)
        assert [{**r, "closed_at": 0} for r in after] == [{**r, "closed_at": 0} for r in before]
        assert [r for r in after if (r["source"], r["connector_type"]) != ("scraper", "fundingpips_extension")] == [r for r in before if (r["source"], r["connector_type"]) != ("scraper", "fundingpips_extension")]
        await with_new(ctx, first + travel, "Europe/London"), await with_new(ctx, his, "UTC", BOB, B)
        assert await rows_of(ctx) == after
    run(ctx, scenario)


def test_equal_closes_that_1_2_lost_come_back_once(ctx, monkeypatch):      # noqa: F811
    async def scenario():
        rows = [trade(1, closed=DAYS[2])] * 3 + [trade(2, closed=DAYS[3])]
        await old_rows(ctx, monkeypatch, (rows, "America/Los_Angeles", ALICE, A))
        before = await rows_of(ctx)
        truth = {(A, float(rows[0]["v"][4])): utc(DAYS[2]), (A, float(rows[3]["v"][4])): utc(DAYS[3])}
        assert await migrate(ctx, manifest(before, truth, lambda r: "America/Los_Angeles")) == "done"
        for _ in range(2):
            await with_new(ctx, rows, "Asia/Tokyo")
        print("equal closes: 1.2 kept", len(before), "after 1.3", len(await rows_of(ctx)))
        assert len(before) == 2 and len(await rows_of(ctx)) == 4
    run(ctx, scenario)


# ── clocks that change ──────────────────────────────────────────────────────
def test_the_hour_that_comes_twice(ctx, monkeypatch):      # noqa: F811
    async def scenario():
        times = [shown("01.11", t) for t in ("00:30:00", "01:30:00", "02:30:00")]
        rows = [trade(n, closed=t) for n, t in enumerate(times)]
        truth = {(A, float(r["v"][4])): utc(t) for r, t in zip(rows, times)}
        await old_rows(ctx, monkeypatch, (rows, "America/Los_Angeles", ALICE, A))
        assert await migrate(ctx, manifest(await rows_of(ctx), truth, lambda r: "America/Los_Angeles")) == "done"
        await with_new(ctx, rows, "UTC")
        got = await rows_of(ctx)
        assert len(got) == 3 and all(r["closed_at"] == truth[(A, float(r["pnl"]))] for r in got)
    run(ctx, scenario)


def test_the_hour_that_does_not_exist(ctx, monkeypatch):      # noqa: F811
    """Displayed 02:30, stored as 03:30 local. Only the independently observed 02:30 is acceptable."""
    async def scenario():
        rows = [trade(1, closed=shown("08.03", "02:30:00"))]
        value = (A, float(rows[0]["v"][4]))
        await old_rows(ctx, monkeypatch, (rows, "America/Los_Angeles", ALICE, A))
        before = await rows_of(ctx)
        proof = {value: utc(shown("08.03", "02:30:00"))}
        false = await migrate(ctx, manifest(before, proof, lambda r: "America/Los_Angeles", lambda r: utc(shown("08.03", "03:30:00"))))
        assert false.startswith("Raise") and await rows_of(ctx) == before
        assert await migrate(ctx, manifest(before, proof, lambda r: "America/Los_Angeles")) == "done"
        await with_new(ctx, rows, "UTC")
        got = await rows_of(ctx)
        assert len(got) == 1 and got[0]["closed_at"] == proof[value]
    run(ctx, scenario)


# ── evidence that is wrong ──────────────────────────────────────────────────
@pytest.mark.parametrize("told,real", [("Asia/Tokyo", "America/Los_Angeles"), ("America/Los_Angeles", "Asia/Tokyo"), ("UTC", "Europe/London"), ("America/New_York", "America/Los_Angeles")])
def test_open_M1_evidence_that_agrees_with_itself_but_is_wrong(ctx, monkeypatch, told, real):      # noqa: F811
    """One wrong zone, and the canonical time worked out from it. Is the history then changed without a word?"""
    from zoneinfo import ZoneInfo

    async def scenario():
        rows = [trade(n, closed=shown("15.07", f"{h:02d}:30:00")) for n, h in enumerate((1, 9, 17, 23))]
        await old_rows(ctx, monkeypatch, (rows, real, ALICE, A))
        before = await rows_of(ctx)
        derived = lambda r: r["closed_at"].astimezone(ZoneInfo(told)).replace(tzinfo=timezone.utc)      # noqa: E731
        got = await migrate(ctx, manifest(before, {(A, float(r["v"][4])): utc(shown("15.07", f"{h:02d}:30:00")) for r,h in zip(rows,(1,9,17,23))}, lambda r: told, derived))
        after = await rows_of(ctx)
        days = sum(a["closed_at"].date() != utc(shown("15.07", "00:00:00")).date() for a in after)
        await with_new(ctx, rows, real)
        print(f"written in {real}, told {told}: {got}; on a wrong day {days} of 4; after one reread {len(await rows_of(ctx))} rows for 4 closes")
        assert got != "done" and before == after
    run(ctx, scenario)


@pytest.mark.parametrize("wrong", ["none", "one missing", "one too many", "other account", "moved original", "undated row", "bad zone", "infinite", "two rows one time"])
def test_bad_evidence_changes_nothing(ctx, monkeypatch, wrong):      # noqa: F811
    async def scenario():
        rows = [trade(n, closed=DAYS[n]) for n in range(5)]
        truth = {(A, float(r["v"][4])): utc(DAYS[n]) for n, r in enumerate(rows)}
        await old_rows(ctx, monkeypatch, (rows, "Asia/Kolkata", ALICE, A))
        if wrong == "undated row":
            await script(ctx, f"INSERT INTO trades(account_id,symbol,direction,pnl,source) VALUES ('{A}','US30','Buy',5,'scraper')")
        before = await rows_of(ctx)
        good = manifest([r for r in before if r["closed_at"]], truth, lambda r: "Asia/Kolkata")
        one = "fp_reviewed_closes WHERE trade_id=(SELECT min(trade_id) FROM fp_reviewed_closes);"
        bad = {"none": "", "one missing": good + "DELETE FROM " + one, "one too many": good + f"INSERT INTO fp_reviewed_closes SELECT 999999,account_id,original,browser_zone,canonical FROM fp_reviewed_closes LIMIT 1;",
               "other account": good + f"UPDATE fp_reviewed_closes SET account_id='{B}' WHERE trade_id=(SELECT min(trade_id) FROM fp_reviewed_closes);",
               "moved original": good + "UPDATE fp_reviewed_closes SET original=original+interval '1 s',canonical=canonical+interval '1 s';", "undated row": good,
               "bad zone": good + "UPDATE fp_reviewed_closes SET browser_zone='Mars/Base';", "infinite": good + "UPDATE fp_reviewed_closes SET canonical='infinity';",
               "two rows one time": good + "UPDATE fp_reviewed_closes SET canonical=canonical+interval '1 day';"}[wrong]
        got = await migrate(ctx, bad)
        print(wrong, "->", got)
        assert got != "done" and await rows_of(ctx) == before
        assert not await ctx.q("SELECT 1 FROM information_schema.columns WHERE table_name='trades' AND column_name='close_occurrence'")
        if wrong != "undated row":
            assert await migrate(ctx, good) == "done"       # the right evidence then works
            assert (await migrate(ctx, good)) != "done"     # and not twice
            assert {r["closed_at"] for r in await rows_of(ctx)} == set(truth.values())
    run(ctx, scenario)


def test_open_M2_one_history_imported_from_two_zones(ctx, monkeypatch):      # noqa: F811
    """1.2 on a laptop that travelled. Every close is stored twice, so the truthful evidence collides and blocks everybody."""
    async def scenario():
        rows = [trade(n, closed=DAYS[n]) for n in range(4)]
        await old_rows(ctx, monkeypatch, (rows, "America/Los_Angeles", ALICE, A), (rows, "Asia/Tokyo", ALICE, A), ([trade(9, closed=DAYS[1])], "UTC", BOB, B))
        before = await rows_of(ctx)
        truth = {(A, float(r["v"][4])): utc(DAYS[n]) for n, r in enumerate(rows)} | {(B, float(trade(9)["v"][4])): utc(DAYS[1])}
        ids = [r["id"] for r in before if r["account_id"] == A]
        got = await migrate(ctx, manifest(before, truth, lambda r: "UTC" if r["account_id"] == B else "America/Los_Angeles" if r["id"] in ids[:4] else "Asia/Tokyo"))
        print("rows for 4 closes:", len(ids), "|", got)
        assert await rows_of(ctx) == before and got == "done"
        assert [r["account_id"] for r in await ctx.q("SELECT account_id FROM fp_history_holds")] == [A]
        assert await post(ctx, await ctx.pair(ALICE), closeOccurrence=0) == 409
        assert await post(ctx, await ctx.pair(BOB), accountId=B, closeOccurrence=0) == 200
        assert len(await rows_of(ctx)) == len(before)+1
    run(ctx, scenario)


# ── interruptions ───────────────────────────────────────────────────────────
def psql(url, sql, *more):
    url = url.replace("+asyncpg", "")
    return subprocess.run(["psql", url, "-X", "-q", "-v", "ON_ERROR_STOP=1", *more], input=sql, capture_output=True, text=True)


@pytest.mark.parametrize("how", ["killed", "reader in the way", "psql without stop"])
def test_interrupted(ctx, monkeypatch, how):      # noqa: F811
    async def scenario():
        rows = [trade(n, closed=DAYS[n]) for n in range(5)]
        truth = {(A, float(r["v"][4])): utc(DAYS[n]) for n, r in enumerate(rows)}
        await old_rows(ctx, monkeypatch, (rows, "Asia/Tokyo", ALICE, A))
        before, url = await rows_of(ctx), os.environ["TALITRADE_TEST_DATABASE_URL"]
        schema = (await ctx.q("SELECT current_schema() AS s"))[0]["s"]
        good = f"SET search_path={schema};" + manifest(before, truth, lambda r: "Asia/Tokyo")
        if how == "killed":
            got = await asyncio.to_thread(psql, url, good + SQL.replace("COMMIT;", "SELECT pg_terminate_backend(pg_backend_pid());"))
            assert got.returncode
        elif how == "reader in the way":
            async with ctx.db.begin() as conn:
                await conn.execute(text("SELECT count(*) FROM trades"))
                got = await asyncio.to_thread(psql, url, good + SQL)
            assert got.returncode and "lock timeout" in got.stderr
        else:
            got = await asyncio.to_thread(psql, url, f"SET search_path={schema};" + TABLE + SQL, "-v", "ON_ERROR_STOP=0")
            assert "Missing, stale" in got.stderr
        assert await rows_of(ctx) == before
        assert not await ctx.q("SELECT 1 FROM information_schema.columns WHERE table_name='trades' AND column_name='close_occurrence' AND table_schema=current_schema()")
        done = await asyncio.to_thread(psql, url, good + SQL)
        assert not done.returncode, done.stderr
        assert {r["closed_at"] for r in await rows_of(ctx)} == set(truth.values())
        print(how, "-> nothing changed, then done:", got.stderr.strip().splitlines()[:1])
    run(ctx, scenario)


def test_old_programs_after_it_and_the_way_back(ctx, monkeypatch):      # noqa: F811
    async def scenario():
        rows = [trade(n, closed=DAYS[n]) for n in range(4)]
        truth = {(A, float(r["v"][4])): utc(DAYS[n]) for n, r in enumerate(rows)}
        await old_rows(ctx, monkeypatch, (rows, "America/Los_Angeles", ALICE, A))
        before = await rows_of(ctx)
        await script(ctx, "CREATE TABLE backup_trades AS TABLE trades")
        assert await migrate(ctx, manifest(before, truth, lambda r: "America/Los_Angeles")) == "done"
        after = await rows_of(ctx)
        print("1.2 after it:", dict(await with_old(ctx, rows, "America/Los_Angeles")))
        assert await rows_of(ctx) == after
        token = await ctx.pair(ALICE)
        codes = {str(s): await post(ctx, token, source=s, closedAt="2026-12-02T18:00:00.000Z") for s in ("scraper", None, "Scraper", "history", "realtime")}
        kept = [(r["source"], float(r["pnl"])) for r in (await rows_of(ctx))[4:]]
        print("without an occurrence, by source:", codes, "stored", kept)
        await script(ctx, f"DELETE FROM trades WHERE id>{after[-1]['id']}")
        # Back: the whole table from the backup.
        await with_new(ctx, rows + [trade(1, closed=DAYS[1])], "UTC")
        assert len(await rows_of(ctx)) == 5
        await script(ctx, "BEGIN; ALTER TABLE trades DROP CONSTRAINT trades_dedup; ALTER TABLE trades DROP COLUMN close_occurrence; DELETE FROM trades; INSERT INTO trades SELECT * FROM backup_trades; ALTER TABLE trades ADD CONSTRAINT trades_dedup UNIQUE (account_id,symbol,direction,closed_at,pnl); COMMIT")
        assert await rows_of(ctx) == before
        # Dropping only the column is not a way back once there are equal closes.
        assert all(codes[s] == 409 for s in ("scraper","None","Scraper","history"))
    run(ctx, scenario)


assert A2 and beat and send and account and released_before

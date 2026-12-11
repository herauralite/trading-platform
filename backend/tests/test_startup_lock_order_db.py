"""Startup schema steps must not deadlock with live requests, against a real PostgreSQL.

During a deploy or restart the old instance keeps serving while the new one runs `_run_schema_steps`. DDL
takes strong table locks (ALTER TABLE: ACCESS EXCLUSIVE; CREATE INDEX: SHARE) even when there is nothing to
change, and keeps them until its transaction ends. A step that held one table while waiting for the next
deadlocked with requests that lock the same tables in another order (GET /auth/me, the workspaces, disconnect,
removal, a Match-Trader history request).

The rule tested here: a startup transaction that takes a strong lock touches only that one existing table, so
startup never holds a table lock while it waits for another.

Synthetic identities only. Runs only when TALITRADE_TEST_DATABASE_URL names a disposable test database.
"""
import asyncio
from contextlib import asynccontextmanager

import httpx
import pytest
from sqlalchemy import event, text

from test_fundingpips_lifecycle_integrity_db import ALICE, BOB, FP, bearer, ctx, heartbeat, run, session  # noqa: F401
from test_fundingpips_lifecycle_integrity_db import pytestmark as pytestmark
from app import main
from app.core import health, schema_lock
from app.services.matchtrader_api import store as mt_store

STRONG = ("ShareLock", "ShareRowExclusiveLock", "ExclusiveLock", "AccessExclusiveLock")
UNIQUE_POSITION_INDEX = "positions_account_position_key_uq"


@pytest.fixture
def full(ctx, monkeypatch):  # noqa: F811
    """Every optional startup step on, as in production."""
    monkeypatch.setattr(main.mt_api_config, "api_enabled", lambda: True)
    monkeypatch.setattr(main.mt_api_config, "market_data_enabled", lambda: True)
    monkeypatch.setattr(main.setup_config, "enabled", lambda: True)
    return ctx


async def startup():
    async with schema_lock.startup_schema_lock():
        await main._run_schema_steps(health.run_startup_step)


@asynccontextmanager
async def committed_transactions(c):
    """Every transaction the engine commits inside: {existing table: lock modes it holds at commit}."""
    tables = {r["oid"]: r["relname"] for r in await c.q(
        "SELECT oid, relname FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace")}
    seen = []

    def on_commit(conn):
        held = {}
        for oid, mode in conn.exec_driver_sql(
                "SELECT relation, mode FROM pg_locks WHERE pid = pg_backend_pid() AND locktype = 'relation' AND granted").all():
            if oid in tables:
                held.setdefault(tables[oid], set()).add(mode)
        unique = conn.exec_driver_sql(f"SELECT to_regclass('{UNIQUE_POSITION_INDEX}') IS NOT NULL").scalar()
        seen.append((held, unique))
    event.listen(c.db.sync_engine, "commit", on_commit)
    try:
        yield seen
    finally:
        event.remove(c.db.sync_engine, "commit", on_commit)


def violations(seen):
    return [held for held, _ in seen if len(held) > 1 and any(m in STRONG for modes in held.values() for m in modes)]


def test_a_startup_transaction_with_a_strong_lock_touches_one_existing_table(full):
    async def scenario():
        await startup()
        async with committed_transactions(full) as seen:
            await startup()                                   # an ordinary restart
        assert any(m in STRONG for held, _ in seen for modes in held.values() for m in modes), "the check saw no DDL"
        assert violations(seen) == []
        # The index ON CONFLICT relies on is replaced atomically: no committed state is without it.
        assert all(unique for _, unique in seen)
    run(full, scenario)


def test_the_rule_also_holds_when_a_column_is_really_added(full):
    async def scenario():
        await startup()
        await full.exec("ALTER TABLE connector_lifecycle DROP COLUMN user_disconnected_at")
        await full.exec("ALTER TABLE trading_accounts DROP COLUMN user_removed_at")
        async with committed_transactions(full) as seen:
            await startup()
        assert violations(seen) == []
        assert await full.q("SELECT user_disconnected_at FROM connector_lifecycle") == []
        assert await full.q("SELECT user_removed_at FROM trading_accounts") == []
    run(full, scenario)


async def waiting_for(c, table):
    """Wait until some backend is blocked waiting for a lock on `table`."""
    for _ in range(400):
        if await c.q("""SELECT 1 FROM pg_locks l JOIN pg_class r ON r.oid = l.relation
                        WHERE r.relname = :t AND NOT l.granted
                          AND l.database = (SELECT oid FROM pg_database WHERE datname = current_database())""", t=table):
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"startup never waited for {table}")


async def waiting_backends(c):
    return (await c.q("""SELECT count(DISTINCT pid) AS n FROM pg_locks WHERE NOT granted
                         AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"""))[0]["n"]


async def while_startup_is_stalled(c, *, at, mode, request):
    """Hold a lock that stalls startup at `at`, run `request`, then let startup continue.

    Both must succeed, and the request must not have had to wait for the stalled startup."""
    async with c.db.connect() as blocker:
        hold = await blocker.begin()
        await blocker.execute(text(f"LOCK TABLE {at} IN {mode} MODE"))
        start = asyncio.create_task(startup())
        await waiting_for(c, at)
        task = asyncio.create_task(request())
        while not task.done() and await waiting_backends(c) < 2:
            await asyncio.sleep(0.02)
        waited = not task.done()                              # blocked by a lock the stalled startup holds
        await hold.rollback()
    results = await asyncio.wait_for(asyncio.gather(start, task, return_exceptions=True), 30)
    errors = [f"{type(r).__name__}: {r}" for r in results if isinstance(r, BaseException)]
    assert errors == []
    assert not waited, "the request waited for a lock held by the stalled startup"


REQUESTS = {
    "auth_me": ("GET", "/auth/me"),
    "workspaces": ("GET", "/accounts/workspaces"),
    "connectors_overview": ("GET", "/connectors/overview"),
    "disconnect": ("POST", f"/connectors/{FP}/disconnect"),
    "add_account_form": ("POST", "/auth/link-account?account_id=FP-LOCK&label=x&reconnect=true"),
    "automatic_link": ("POST", "/auth/link-account?account_id=FP-LOCK&label=x"),
    "remove_account": ("POST", "/auth/accounts/FP-LOCK/deactivate"),
    "sign_in": ("POST", "/auth/telegram"),
    "heartbeat": ("POST", "/extension/data"),
}


@pytest.mark.parametrize("name", list(REQUESTS))
def test_requests_neither_deadlock_with_nor_wait_for_a_stalled_startup(full, name):
    method, path = REQUESTS[name]

    async def scenario():
        await startup()
        token = await full.pair(ALICE)
        await main.db_link_account(ALICE, "FP-LOCK", "2_step_phase1", 100000, "x")

        async def request():
            body, headers = None, session(ALICE)
            if name == "sign_in":
                body = {"id": int(ALICE), "first_name": "QA", "auth_date": 1765180800, "hash": "synthetic"}
            elif name == "heartbeat":
                body, headers = heartbeat("FP-LOCK"), bearer(token)
            res = await full.http.request(method, path, json=body, headers=headers)
            assert res.status_code == 200, (res.status_code, res.text)

        # connector_configs comes after connector_lifecycle and before trading_accounts in the migration. The
        # overview reads connector_configs itself (it would queue there legitimately), so it uses a later table.
        at = "mt5_pairing_tokens" if name == "connectors_overview" else "connector_configs"
        await while_startup_is_stalled(full, at=at, mode="ACCESS SHARE", request=request)
    run(full, scenario)


def test_a_history_request_neither_deadlocks_with_nor_waits_for_a_stalled_match_trader_step(full):
    async def scenario():
        await startup()
        await full.exec("DELETE FROM mtapi_connections WHERE user_id = :u", u=BOB)
        await full.exec("""INSERT INTO mtapi_connections (user_id, platform_host, external_login)
                           VALUES (:u, 'synthetic.invalid', 'lock-order')""", u=BOB)
        cid = (await full.q("SELECT id FROM mtapi_connections WHERE user_id = :u", u=BOB))[0]["id"]
        store = mt_store.SqlStore(lambda: full.db)
        # The index on mtapi_closed_positions comes after the mtapi_connections DDL.
        await while_startup_is_stalled(
            full, at="mtapi_closed_positions", mode="ROW EXCLUSIVE",
            request=lambda: store.enqueue_backfill(cid, "closed_positions", 1, 2))
        await full.exec("DELETE FROM mtapi_connections WHERE user_id = :u", u=BOB)
    run(full, scenario)


def test_a_startup_that_fails_midway_is_completed_by_the_next_one_and_keeps_the_disconnect(full):
    async def scenario():
        await startup()
        await full.pair(ALICE)
        await main.db_link_account(ALICE, "FP-LOCK", "2_step_phase1", 100000, "x")
        assert (await full.http.post(f"/connectors/{FP}/disconnect", headers=session(ALICE))).status_code == 200
        # As before #226: no marker columns yet, the connector disconnected by the user.
        await full.exec("ALTER TABLE connector_lifecycle DROP COLUMN user_disconnected_at")
        await full.exec("ALTER TABLE trading_accounts DROP COLUMN user_removed_at")

        def fail(conn, cursor, statement, parameters, context, executemany):
            if "CREATE TABLE IF NOT EXISTS positions" in statement:
                raise RuntimeError("synthetic failure")
        event.listen(full.db.sync_engine, "before_cursor_execute", fail)
        try:
            with pytest.raises(health.StartupStepFailed):
                await startup()
        finally:
            event.remove(full.db.sync_engine, "before_cursor_execute", fail)
        await startup()
        assert await full.lifecycle(ALICE) == ("disconnected", False, True)
        assert await full.canonical(ALICE) == {"FP-LOCK": (False, False)}
        assert await full.listed(ALICE) == []
    run(full, scenario)


def test_repeated_startups_under_traffic_have_no_deadlock_and_keep_a_disconnect(full):
    async def scenario():
        await startup()
        await full.legacy_account(BOB, "FP-GONE")
        assert (await full.http.post(f"/connectors/{FP}/disconnect", headers=session(BOB))).status_code == 200
        await full.pair(ALICE)
        await main.db_link_account(ALICE, "FP-LOCK", "2_step_phase1", 100000, "x")
        done = asyncio.Event()

        async def traffic(method, path):
            while not done.is_set():
                res = await full.http.request(method, path, headers=session(ALICE))
                assert res.status_code == 200, (path, res.status_code, res.text)

        async def toggle():
            while not done.is_set():
                for path in (f"/connectors/{FP}/disconnect", "/auth/link-account?account_id=FP-LOCK&label=x&reconnect=true"):
                    res = await full.http.post(path, headers=session(ALICE))
                    assert res.status_code in (200, 429), (path, res.status_code, res.text)   # 429: link rate limit
                await asyncio.sleep(0.05)

        async def restarts():
            try:
                for _ in range(4):
                    await startup()
            finally:
                done.set()
        await asyncio.wait_for(asyncio.gather(restarts(), toggle(), traffic("GET", "/auth/me"),
                                              traffic("GET", "/accounts/workspaces")), 120)
        assert await full.listed(BOB) == []
        assert (await full.lifecycle(BOB))[2] is True
    run(full, scenario)

"""Restore rehearsal for Guardian's saved caps, locks and history. Disposable loopback databases only.

Never point this at a real service. It proves the procedure and the application's behaviour after a
restore, not Railway's own backups, retention or restore permissions.
"""
import os
import shutil
import subprocess
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core import health
from app.services.guardian_pro import entry_fundingpips as pips, entry_guard, store
from app.services.matchtrader_api.store import SqlStore
from tests.test_entry_engine import db_only, demo, put, read  # noqa: F401
from tests.test_pro_live_postgres import DB, linked  # noqa: F401
from tests.test_pro_service import enabled  # noqa: F401


def tool(name, major):
    """A client at least as new as the server, or the matching official image on a hosted runner."""
    path = shutil.which(name)
    if path:
        version = subprocess.run([path, "--version"], capture_output=True, text=True, check=True).stdout
        if int(version.split()[2].split(".")[0]) >= major:
            return [path]
    if os.getenv("GITHUB_ACTIONS") == "true":
        return ["docker", "run", "--rm", "-i", "--network=host", "-e", "PGPASSWORD", f"postgres:{major}", name]
    pytest.skip(f"needs {name} {major} or newer")


async def fingerprint(db):
    """Row count and content hash of every table, so a partial restore cannot pass."""
    async with db.connect() as conn:
        tables = [r[0] for r in await conn.execute(text(
            "SELECT quote_ident(tablename) FROM pg_tables WHERE schemaname=current_schema() ORDER BY 1"))]
        return {t: tuple((await conn.execute(text(
            f"SELECT count(*), md5(coalesce(string_agg(x::text, '|' ORDER BY x::text), '')) FROM {t} x"))).one())
            for t in tables}


@pytest.mark.asyncio
@db_only
async def test_restored_database_keeps_locks_through_migration_restart_and_rollback(demo, monkeypatch):  # noqa: F811
    await read(change=put())
    now, reset = demo.f.now, demo.day[0]
    demo.f.firm_day["entries"] = 1
    await demo.close("loss", now-timedelta(minutes=20), now-timedelta(minutes=10), -150)
    await demo.sql("""UPDATE mtapi_balance_samples SET equity=49850,balance=49850
        WHERE observed_at=(SELECT max(observed_at) FROM mtapi_balance_samples)""")
    demo.f.balance = demo.f.equity = pips.Decimal(49850)
    locked = await read()
    assert locked["state"] == "daily_cap" and locked["reset"] == reset+timedelta(days=1)
    async with demo.db.connect() as conn:
        source = await conn.scalar(text("SELECT current_database()"))
        schema = await conn.scalar(text("SELECT current_schema()"))       # the fixture isolates each test in one
        major = await conn.scalar(text("SELECT current_setting('server_version_num')::int/10000"))
    before = await fingerprint(demo.db)
    assert before["guardian_protection_rules"][0] == before["mtapi_closed_positions"][0] == 1

    url = make_url(DB)
    args = ["-h", url.host.replace("localhost", "127.0.0.1"), "-p", str(url.port or 5432), "-U", url.username]
    env = {**os.environ, "PGPASSWORD": url.password or ""}
    run = lambda cmd, **kw: subprocess.run(cmd, env=env, capture_output=True, timeout=120, **kw)  # noqa: E731
    dumped = run([*tool("pg_dump", major), *args, "-Fc", "--no-owner", "-n", schema, source])
    assert dumped.returncode == 0, dumped.stderr.decode()[-500:]

    target = f"restore_{uuid4().hex[:10]}_test"
    admin = create_async_engine(url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    restored = create_async_engine(url.set(database=target), poolclass=NullPool,
                                   connect_args={"server_settings": {"search_path": schema}})
    restore = [*tool("pg_restore", major), *args, "--exit-on-error", "--single-transaction", "--no-owner", "-d", target]
    try:
        async with admin.connect() as conn:
            await conn.execute(text(f"CREATE DATABASE {target}"))
        # A truncated backup must be refused and leave nothing behind.
        assert run(restore, input=dumped.stdout[:len(dumped.stdout)//2]).returncode != 0
        assert await fingerprint(restored) == {}
        done = run(restore, input=dumped.stdout)
        assert done.returncode == 0, done.stderr.decode()[-500:]
        assert await fingerprint(restored) == before

        # The application starts on it: migrations run twice without changing saved data.
        monkeypatch.setattr(store, "engine", lambda: restored)
        for _ in range(2):
            await SqlStore(lambda: restored).ensure_schema()
            await store.ensure_schema()
        after = await fingerprint(restored)
        assert {t: after[t] for t in before} == before
        monkeypatch.setattr(health.startup_state, "complete", True)
        assert (await health.readiness(restored))[0] == 200
        assert await read() == locked

        # Turning the guard off, as a rollback does, keeps the rule. Turning it on again finds the lock.
        monkeypatch.delenv(pips.FLAG)
        await store.ensure_schema()
        assert (await fingerprint(restored))["guardian_protection_rules"] == before["guardian_protection_rules"]
        assert await entry_guard.provider("1001", 1) is None
        monkeypatch.setenv(pips.FLAG, "true")
        assert await read() == locked
    finally:
        await restored.dispose()
        async with admin.connect() as conn:
            await conn.execute(text(f"DROP DATABASE IF EXISTS {target} WITH (FORCE)"))
        await admin.dispose()

"""OIDC sign-in attempts on a real PostgreSQL: the SQL (UPDATE ... RETURNING, TIMESTAMPTZ binds) and
concurrent submissions of the same attempt. The SQLite tests in test_oidc_nonce.py cannot show either.

Runs only when TALITRADE_TEST_DATABASE_URL names a disposable database; skipped otherwise."""
import asyncio
import os
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

from app.core import oidc_replay  # noqa: E402

URL = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
_db_name = URL.rsplit("/", 1)[-1].split("?")[0].lower()
pytestmark = pytest.mark.skipif(not URL or not ("test" in _db_name or "disposable" in _db_name),
                                reason="set TALITRADE_TEST_DATABASE_URL to a disposable test database")


async def _consume(engine, attempt, nonce, now=None):
    try:
        await oidc_replay.consume_attempt(attempt, nonce, engine=engine, now=now)
        return "accepted"
    except ValueError as exc:
        return str(exc)


def _run(scenario, monkeypatch):
    monkeypatch.setattr(oidc_replay, "_table_ready", False)

    async def _main():
        engine = create_async_engine(URL, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("DROP TABLE IF EXISTS oidc_auth_attempts"))
            await scenario(engine)
        finally:
            await engine.dispose()
    asyncio.run(_main())


def test_concurrent_submissions_of_one_attempt_accept_exactly_one(monkeypatch):
    # Fresh table and a cold process: the first starts also race on CREATE TABLE IF NOT EXISTS.
    async def scenario(engine):
        issued = await asyncio.gather(*(oidc_replay.issue_attempt(engine) for _ in range(3)))
        one = issued[0]
        results = await asyncio.gather(*(_consume(engine, one["attempt"], one["nonce"]) for _ in range(6)))
        assert results.count("accepted") == 1, results
        assert set(results) == {"accepted", "oidc_attempt_used"}, results
        assert await _consume(engine, one["attempt"], one["nonce"]) == "oidc_attempt_used"   # and later, too
        # The other attempts are unaffected.
        for other in issued[1:]:
            assert await _consume(engine, other["attempt"], other["nonce"]) == "accepted"
    _run(scenario, monkeypatch)


def test_attempt_rejects_a_nonce_it_was_not_issued_for(monkeypatch):
    async def scenario(engine):
        a = await oidc_replay.issue_attempt(engine)
        b = await oidc_replay.issue_attempt(engine)
        assert await _consume(engine, a["attempt"], b["nonce"]) == "oidc_attempt_nonce_mismatch"
        assert await _consume(engine, a["attempt"], a["nonce"]) == "oidc_attempt_used"   # burned by the mismatch
        assert await _consume(engine, b["attempt"], b["nonce"]) == "accepted"
    _run(scenario, monkeypatch)


def test_expiry_and_purge_and_only_hashes_stored(monkeypatch):
    async def scenario(engine):
        a = await oidc_replay.issue_attempt(engine)
        later = oidc_replay._now() + oidc_replay.ATTEMPT_TTL + timedelta(seconds=1)
        assert await _consume(engine, a["attempt"], a["nonce"], now=later) == "oidc_attempt_expired"
        async with engine.connect() as conn:
            rows = (await conn.execute(text("SELECT attempt_hash, nonce_hash FROM oidc_auth_attempts"))).all()
        assert len(rows) == 1 and a["attempt"] not in rows[0][0] and a["nonce"] not in rows[0][1]
        # A start two TTLs later purges the dead row.
        await oidc_replay.issue_attempt(engine, now=oidc_replay._now() + 2 * oidc_replay.ATTEMPT_TTL + timedelta(seconds=1))
        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT COUNT(*) FROM oidc_auth_attempts"))).scalar() == 1
        assert await _consume(engine, a["attempt"], a["nonce"]) == "oidc_attempt_unknown"
    _run(scenario, monkeypatch)

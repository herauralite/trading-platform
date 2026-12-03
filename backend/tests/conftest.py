"""Session guards for the PostgreSQL-backed tests.

* TALITRADE_TEST_DATABASE_URL must name a local database whose name contains "test". Anything else
  (a Railway/Neon/any remote host) stops the run before a single test touches it. A disposable remote
  host can be allowed explicitly with TALITRADE_TEST_DATABASE_ALLOW_HOST=<that exact host>.
* One run at a time per database: many tests create and drop shared tables, so two concurrent runs
  against the same database corrupt each other (seen 2026-12-03: 41 false failures). The run holds a
  PostgreSQL advisory lock for its whole duration; a second run exits immediately with an explanation.
"""
import asyncio
import os
import re
from urllib.parse import urlsplit

import pytest

from app.core import auth_rate_limit

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
SUITE_LOCK_KEY = 0x7A117E57
_suite_lock: dict = {}


def _check_target(url: str) -> str | None:
    parts = urlsplit(url)
    name = parts.path.lstrip("/")
    host = (parts.hostname or "").lower()
    if "test" not in name:
        return f"the test database name must contain 'test' (got {name!r})"
    if host not in LOCAL_HOSTS and host != os.getenv("TALITRADE_TEST_DATABASE_ALLOW_HOST", "").strip().lower():
        return f"the test database must be local (got host {host!r}); see tests/conftest.py"
    return None


def pytest_sessionstart(session):
    url = os.getenv("TALITRADE_TEST_DATABASE_URL", "").strip()
    if not url:
        return
    problem = _check_target(url)
    if problem:
        pytest.exit("Refusing to run: " + problem, returncode=4)
    try:
        import asyncpg
        loop = asyncio.new_event_loop()
        conn = loop.run_until_complete(asyncpg.connect(re.sub(r"^postgresql\+asyncpg://", "postgresql://", url), timeout=15))
    except Exception:
        return  # database unreachable: the database tests report that themselves
    if not loop.run_until_complete(conn.fetchval("SELECT pg_try_advisory_lock($1)", SUITE_LOCK_KEY)):
        loop.run_until_complete(conn.close())
        loop.close()
        pytest.exit("Another test run is using this test database right now. Run the suites one at a time, "
                    "or point this run at a different database.", returncode=4)
    _suite_lock.update(loop=loop, conn=conn)


def pytest_sessionfinish(session, exitstatus):
    if _suite_lock:
        loop, conn = _suite_lock.pop("loop"), _suite_lock.pop("conn")
        loop.run_until_complete(conn.close())   # closing the session releases the lock
        loop.close()


@pytest.fixture(autouse=True)
def _isolated_rate_limits(monkeypatch):
    """Each test starts with empty, in-process rate-limit counters (no database round trip).
    Tests that exercise the PostgreSQL store build their own Limiter."""
    memory = auth_rate_limit.MemoryBackend()
    monkeypatch.setattr(auth_rate_limit, "limiter", auth_rate_limit.Limiter(primary=memory, fallback=memory))
    yield

"""Key replacements that go on after the browser is gone.

Verifying a new key beside uninterrupted monitoring takes up to two minutes. The request that brought it is answered at
once and the work runs here, in the process that took it. ``mtapi_key_rotations`` says how it is going, to every process.

The new key is an argument of one task and nothing else: not in the table, in a queue, a log or an error. So nobody can
take over the work of a process that died. Its replacement ends as ``deferred`` and the current key simply stays.

  pending     one per connection (partial unique index). Its runner renews a short lease
  succeeded   written by the transaction that swaps the key, or not at all
  deferred    nothing wrong with the key: no room, the provider did not answer, a restart. Trying again may work
  failed      the key was rejected, lacks access or belongs to another account
  cancelled   the owner paused, resumed or disconnected. Written by that very transaction

Fencing: whoever ends a replacement updates its row while it is ``pending``. To succeed a runner needs its own unexpired
lease, and to give up somebody else's work an expired one. Lease ends are read with clock_timestamp() under the row lock, and an expired
lease is never renewed, so once somebody was told "deferred" no late swap can commit.

Lock order: the connection first, then its replacement.
"""
from __future__ import annotations

import asyncio
import logging
import re
import uuid

from sqlalchemy import text

logger = logging.getLogger("app.matchtrader_api")

LEASE_SECONDS = 45.0        # a dead process is noticed after this
RENEW_SECONDS = 10.0
LONGEST_SECONDS = 140.0     # the page looks for 150
KEEP = "1 day"              # how long an id is remembered. The contract asks for ten minutes
MAX_RUNNING = 16            # per process
STATES = ("pending", "succeeded", "deferred", "failed", "cancelled")

DDL = ["""CREATE TABLE IF NOT EXISTS mtapi_key_rotations (
        connection_id INTEGER NOT NULL REFERENCES mtapi_connections(id) ON DELETE CASCADE,
        rotation_id TEXT NOT NULL,
        user_id TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'succeeded', 'deferred', 'failed', 'cancelled')),
        reason TEXT,
        connection_status TEXT,
        runner TEXT NOT NULL,
        lease_expires_at TIMESTAMPTZ NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        finished_at TIMESTAMPTZ,
        PRIMARY KEY (connection_id, rotation_id)
    )""",
       "CREATE UNIQUE INDEX IF NOT EXISTS idx_mtapi_key_rotations_pending ON mtapi_key_rotations (connection_id) WHERE status = 'pending'"]

_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")

_EXPIRE = """UPDATE mtapi_key_rotations SET status = 'deferred', reason = 'interrupted', finished_at = clock_timestamp()
    WHERE connection_id = :id AND status = 'pending' AND lease_expires_at <= clock_timestamp()"""
# In the transaction that swaps the key, pauses or disconnects.
SUCCEED = """UPDATE mtapi_key_rotations SET status = 'succeeded', connection_status = :state, finished_at = clock_timestamp()
    WHERE connection_id = :id AND rotation_id = :rotation AND runner = :runner AND status = 'pending'
      AND lease_expires_at > clock_timestamp()"""
CANCEL = """UPDATE mtapi_key_rotations SET status = 'cancelled', reason = 'connection_changed', finished_at = clock_timestamp()
    WHERE connection_id = :id AND status = 'pending'"""


class Pending(Exception):
    """Another replacement of this connection's key is under way."""


class Gone(Exception):
    """The connection is no longer what the caller saw."""


class Stopped(Exception):
    """The operation was ended by somebody else while it ran."""


class Full(Exception):
    """This process already runs as many as it may."""


def valid_id(value) -> bool:
    """A version 4 UUID as browsers write it."""
    return isinstance(value, str) and bool(_ID.fullmatch(value))


def public(row: dict) -> dict:
    out = {"rotation_id": row["rotation_id"], "connection_id": row["connection_id"], "status": row["status"]}
    if row["status"] == "succeeded":
        # Paused or resumed since: say what it is now. Anything else that happened later is not this operation's result.
        now = row["now_status"]
        out["connection"] = {"id": row["connection_id"], "status": now if now in ("active", "paused") else row["connection_status"]}
    return out


async def find(engine, connection_id: int, rotation_id: str, user_id: str) -> dict | None:
    """The owner's operation, also of a connection that has been disconnected since."""
    params = {"id": connection_id, "rotation": rotation_id, "user": user_id}
    async with engine.begin() as conn:
        # Waits for a swap that is committing right now, and then finds it done.
        await conn.execute(text(_EXPIRE + " AND rotation_id = :rotation AND user_id = :user"), params)
        row = (await conn.execute(text("""SELECT r.rotation_id, r.connection_id, r.status, r.reason, r.connection_status, c.status AS now_status
            FROM mtapi_key_rotations r JOIN mtapi_connections c ON c.id = r.connection_id AND c.user_id = r.user_id
            WHERE r.connection_id = :id AND r.rotation_id = :rotation AND r.user_id = :user"""), params)).mappings().first()
    return dict(row) if row else None


async def pending(engine, user_id: str) -> dict[int, str]:
    async with engine.connect() as conn:
        rows = await conn.execute(text("""SELECT r.connection_id, r.rotation_id FROM mtapi_key_rotations r JOIN mtapi_connections c ON c.id = r.connection_id
            WHERE c.user_id = :user AND r.status = 'pending' AND r.lease_expires_at > clock_timestamp()"""), {"user": user_id})
        return {row.connection_id: row.rotation_id for row in rows}


async def _publish(engine, connection: dict, rotation_id: str, runner: str) -> bool:
    """Record it as pending. False if this id is known already, whatever became of it."""
    params = {"id": connection["id"], "rotation": rotation_id, "user": connection["user_id"], "runner": runner,
              "generation": connection["generation"], "lease": LEASE_SECONDS}
    async with engine.begin() as conn:
        # Pausing, disconnecting and swapping take the same lock, so none of them can miss this row.
        current = (await conn.execute(text("SELECT generation, status FROM mtapi_connections WHERE id = :id AND user_id = :user FOR UPDATE"), params)).first()
        if await conn.scalar(text("SELECT 1 FROM mtapi_key_rotations WHERE connection_id = :id AND rotation_id = :rotation"), params):
            return False
        if current is None or current.status == "disconnected" or current.generation != connection["generation"]:
            raise Gone()
        await conn.execute(text(_EXPIRE), params)
        await conn.execute(text(f"DELETE FROM mtapi_key_rotations WHERE connection_id = :id AND finished_at < clock_timestamp() - interval '{KEEP}'"), params)
        if await conn.scalar(text("SELECT 1 FROM mtapi_key_rotations WHERE connection_id = :id AND status = 'pending'"), params):
            raise Pending()
        await conn.execute(text("""INSERT INTO mtapi_key_rotations (connection_id, rotation_id, user_id, runner, lease_expires_at)
            VALUES (:id, :rotation, :user, :runner, clock_timestamp() + make_interval(secs => CAST(:lease AS double precision)))"""), params)
    return True


class Rotation:
    """What the verification needs to end its own operation, and nothing more."""
    def __init__(self, engine_getter, connection_id: int, rotation_id: str, runner: str):
        self._engine, self.connection_id, self.rotation_id, self.runner = engine_getter, connection_id, rotation_id, runner

    async def _change(self, sql, **more) -> bool:
        async with self._engine().begin() as conn:
            result = await conn.execute(text(sql), {"id": self.connection_id, "rotation": self.rotation_id, "runner": self.runner, **more})
        return bool(result.rowcount)

    async def renew(self) -> bool:
        return await self._change("""UPDATE mtapi_key_rotations
            SET lease_expires_at = clock_timestamp() + make_interval(secs => CAST(:lease AS double precision))
            WHERE connection_id = :id AND rotation_id = :rotation AND runner = :runner AND status = 'pending'
              AND lease_expires_at > clock_timestamp()""", lease=LEASE_SECONDS)

    async def finish(self, status: str, reason: str) -> bool:
        """Any end but success. Changes nothing if it has ended already, also by a commit whose reply was lost."""
        return await self._change("""UPDATE mtapi_key_rotations SET status = :status, reason = :reason, finished_at = clock_timestamp()
            WHERE connection_id = :id AND rotation_id = :rotation AND runner = :runner AND status = 'pending'""", status=status, reason=reason)


_running: set[asyncio.Task] = set()


async def begin(engine_getter, connection: dict, rotation_id: str, work, outcome) -> asyncio.Task | None:
    """Publish an operation and start it. None if it was started before: then there is nothing to do but to look.

    ``work(rotation)`` verifies and swaps. ``outcome(exception)`` says what a failure means: (status, reason).
    The task returns what ``work`` returns, or raises what it raises."""
    if len(_running) >= MAX_RUNNING:
        raise Full()
    rotation = Rotation(engine_getter, connection["id"], rotation_id, uuid.uuid4().hex)
    # Its own task from here on: a caller that goes away after the commit must not leave an operation nobody runs.
    published = asyncio.get_running_loop().create_future()
    task = asyncio.create_task(_run(engine_getter, connection, rotation, work, outcome, published))
    _running.add(task)
    task.add_done_callback(_done)
    return task if await asyncio.shield(published) else None


def _done(task) -> None:
    _running.discard(task)
    if not task.cancelled():
        task.exception()        # an answered request has nobody left to raise it to


async def _run(engine_getter, connection, rotation, work, outcome, published):
    try:
        new = await _publish(engine_getter(), connection, rotation.rotation_id, rotation.runner)
    except BaseException as exc:
        if not published.done():
            published.set_exception(exc if isinstance(exc, Exception) else Gone())
            published.exception()
        return None
    published.set_result(new)
    if not new:
        return None
    started = asyncio.get_running_loop().time()
    working = asyncio.create_task(work(rotation))
    del work                    # it holds the new key
    beat = asyncio.create_task(_keep(rotation, working))
    status, reason = "succeeded", None
    try:
        async with asyncio.timeout(LONGEST_SECONDS):
            await asyncio.wait({working})
        if working.cancelled():
            raise Stopped()
        return working.result()
    except BaseException as exc:
        status, reason = outcome(exc)
        raise
    finally:
        beat.cancel()
        working.cancel()        # nothing to do unless we were stopped ourselves
        await asyncio.gather(beat, working, return_exceptions=True)
        if status != "succeeded":
            await _record(rotation, status, reason)
        logger.info("matchtrader key replacement ended connection=%s status=%s reason=%s seconds=%s", rotation.connection_id, status, reason,
                    round(asyncio.get_running_loop().time() - started, 1))


async def _record(rotation, status, reason) -> None:
    """If this fails the lease runs out, which says ``deferred``."""
    try:
        async with asyncio.timeout(5):
            await rotation.finish(status, reason)
    except Exception as exc:
        logger.warning("matchtrader key replacement outcome not recorded connection=%s error_type=%s", rotation.connection_id, type(exc).__name__)


async def _keep(rotation, working) -> None:
    """Renew the lease, and stop asking the provider as soon as the operation is no longer ours."""
    while True:
        await asyncio.sleep(RENEW_SECONDS)
        try:
            if not await rotation.renew():
                working.cancel()
                return
        except Exception as exc:
            logger.warning("matchtrader key replacement lease not renewed connection=%s error_type=%s", rotation.connection_id, type(exc).__name__)


async def stop() -> None:
    """Before the process exits. What is cut off here ends as deferred at once instead of when its lease does."""
    tasks = list(_running)
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.wait(tasks, timeout=8)

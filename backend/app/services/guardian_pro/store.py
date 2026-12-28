"""Per-connection, revocable paper consent. Never stores credentials or broker responses."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import re

from sqlalchemy import text

from app.services.account_setup import config as setup
from app.services.matchtrader_api import config, read_models
from app.services.guardian_pro import community, membership, policy

log = logging.getLogger(__name__)
MAX_IDLE = timedelta(seconds=60)
MAX_EVENTS = 40


def enabled():
    return (os.getenv("TALITRADE_GUARDIAN_PRO_PAPER_ENABLED", "").strip().lower() == "true"
            and setup.enabled() and config.worker_enabled())


def fresh_history_enabled():
    return enabled() and os.getenv("TALITRADE_GUARDIAN_PRO_FRESH_HISTORY_ENABLED", "").strip().lower() == "true"


async def _advance_history(conn, params, generation, until, rules, result, previous, now):
    """Request one earlier ordinary pass. Only call after rechecking the grant and account.

    Keep the retry clock across ticks even if no broker response arrives. Do not
    fabricate a successful sync, bypass a lease or reset a failed resource.
    """
    if (result["status"] != "watching" or not (rules["buffer"] or rules["profit"])
            or not fresh_history_enabled() or not until or until <= now):
        return False
    state = result["state"]
    last = (previous or {}).get("history_request")
    if last:
        state["history_request"] = last
        if now - datetime.fromisoformat(last) < timedelta(seconds=30):
            return False
    if result["summary"]["sources"]["history_age_seconds"] < 30:
        return False
    # SKIP LOCKED also covers a writer acquiring a lease between snapshot and decision.
    advanced = await conn.scalar(text("""
        WITH due AS (
            SELECT c.id FROM mtapi_connections c
            JOIN mtapi_sync_state h ON h.connection_id=c.id AND h.resource='closed_positions'
            JOIN mtapi_sync_state l ON l.connection_id=c.id AND l.resource='ledgers'
            WHERE c.id=:id AND c.user_id=:u AND c.generation=:gen AND c.status='active'
              AND CAST(:expiry AS timestamptz) > clock_timestamp()
              AND c.next_history_sync_at > NOW()
              AND (c.lease_owner IS NULL OR c.lease_expires_at < NOW())
              AND h.last_success_at <= NOW() - interval '30 seconds'
              AND l.last_success_at IS NOT NULL
              AND h.consecutive_failures=0 AND l.consecutive_failures=0
              AND h.last_error_code IS NULL AND l.last_error_code IS NULL
              AND (h.last_attempt_at IS NULL OR h.last_attempt_at <= h.last_success_at)
              AND (l.last_attempt_at IS NULL OR l.last_attempt_at <= l.last_success_at)
            FOR UPDATE OF c SKIP LOCKED
        )
        UPDATE mtapi_connections c SET next_history_sync_at=NOW()
        FROM due WHERE c.id=due.id RETURNING c.id
    """), dict(**params, gen=generation, expiry=until))
    if advanced is None:
        return False
    state["history_request"] = now.isoformat()
    return True


def beta_expiry(user):
    """Explicit, time-limited grants for isolated beta identities only."""
    try:
        grants = json.loads(os.getenv("TALITRADE_GUARDIAN_PRO_GRANTS", "{}"))
        if not isinstance(grants, dict) or not re.fullmatch(r"[1-9][0-9]*", user):
            return None
        stamp = datetime.fromisoformat(grants[user].replace("Z", "+00:00"))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return None


class Conflict(Exception):
    """A concurrent edit or a change in the connection superseded this request."""


class NoGrant(Exception):
    """Arming needs an active server grant."""


async def ensure_schema():
    async with engine().begin() as conn:
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS guardian_pro_paper (
            user_id TEXT NOT NULL, connection_id INTEGER NOT NULL REFERENCES mtapi_connections(id) ON DELETE CASCADE,
            revision BIGINT NOT NULL, generation INTEGER NOT NULL, setup_version INTEGER NOT NULL,
            consent_until TIMESTAMPTZ, checked_at TIMESTAMPTZ NOT NULL, status TEXT NOT NULL,
            rules JSONB NOT NULL, memory JSONB, summary JSONB, reason TEXT NOT NULL, events JSONB NOT NULL,
            PRIMARY KEY (user_id, connection_id)
        )"""))
        await conn.execute(text("""CREATE INDEX IF NOT EXISTS guardian_pro_due
            ON guardian_pro_paper(checked_at) WHERE status = 'watching'"""))

        from app.services.guardian_pro import entry_guard
        if entry_guard.enabled():
            await entry_guard.ensure_schema(conn)


def engine():
    from app.core.database import engine as db
    return db


async def _context(conn, params):
    row = (await conn.execute(text("""
        SELECT c.generation, COALESCE(s.version, 0) AS setup_version
        FROM mtapi_connections c
        LEFT JOIN account_setup_profiles s ON s.user_id=c.user_id AND s.provider='matchtrader_api'
            AND s.platform_host=c.platform_host AND s.external_login=c.external_login
        WHERE c.id=:id AND c.user_id=:u AND c.status='active' AND NOT EXISTS (
            SELECT 1 FROM account_workspace_archive a WHERE a.user_id=c.user_id AND a.provider='matchtrader_api'
            AND a.platform_host=c.platform_host AND a.external_login=c.external_login AND a.archived_at>=c.created_at)
    """), params)).first()
    return tuple(row) if row else None


async def _grant(conn, user, now):
    until = beta_expiry(user)
    # A listed member's paper watch should survive a separate subscription ending.
    if (not until or until <= now) and community.enabled():
        until = await community.grant_expiry(conn, user, now)
    if not until or until <= now:
        until = await membership.grant_expiry(conn, user, now) if membership.enabled() else None
    return until if until and until > now else None


def _interruption(row, ctx, until, now):
    if not until or until != row["consent_until"]:
        return "Pro access changed. Review your paper rules before resuming."
    if ctx != (row["generation"], row["setup_version"]):
        return "Account or risk settings changed. Review your paper rules."
    if not timedelta(0) <= now - row["checked_at"] < MAX_IDLE:
        return "Checks were interrupted. Review your paper rules before resuming."
    return None


def _pause(reason):
    return dict(status="paused", reason=reason, state=None, summary=None,
                events=[dict(kind="pause", message=reason)])


async def _save(conn, params, row, rules, result, ctx, now, until, *, tick):
    events = [dict(e, at=now.isoformat()) for e in reversed(result["events"])]
    revision = row["revision"] + int(not tick or result["status"] != "watching")
    values = dict(**params, revision=revision, generation=ctx[0], version=ctx[1],
                  until=until if result["status"] == "watching" else None,
                  stamp=now, reason=result["reason"], status=result["status"],
                  rules=json.dumps(rules), memory=json.dumps(result["state"], allow_nan=False),
                  summary=json.dumps(result["summary"], allow_nan=False),
                  events=json.dumps((events + row["events"])[:MAX_EVENTS]))
    return (await conn.execute(text("""
        INSERT INTO guardian_pro_paper(user_id,connection_id,revision,generation,setup_version,
            consent_until,checked_at,status,rules,memory,summary,reason,events)
        VALUES (:u,:id,:revision,:generation,:version,:until,:stamp,:status,
            CAST(:rules AS JSONB),CAST(:memory AS JSONB),CAST(:summary AS JSONB),:reason,CAST(:events AS JSONB))
        ON CONFLICT (user_id,connection_id) DO UPDATE SET
            revision=EXCLUDED.revision, generation=EXCLUDED.generation, setup_version=EXCLUDED.setup_version,
            consent_until=EXCLUDED.consent_until, checked_at=EXCLUDED.checked_at, status=EXCLUDED.status,
            rules=EXCLUDED.rules, memory=EXCLUDED.memory, summary=EXCLUDED.summary,
            reason=EXCLUDED.reason, events=EXCLUDED.events RETURNING *
    """), values)).mappings().one()


def _public(row, until):
    return dict(mode="paper", entitled=bool(until), expires_at=until, fresh_history=fresh_history_enabled(), **{
        k: row[k] for k in ("revision", "status", "reason", "rules", "events", "summary", "checked_at")
    })


async def account(user, cid, action="read", *, revision=None, rules=None, checked_at=None):
    """A snapshot uses its own repeatable read. Never hold the owner lock or another
    pool connection while fetching it. Recheck authority and version before committing.
    """
    params = {"u": user, "id": cid}
    tick = action == "tick"
    snapshot = before = None
    if action in ("arm", "tick"):
        async with engine().connect() as conn:
            before = await _context(conn, params)
            if before and not await _grant(conn, user, await conn.scalar(text("SELECT clock_timestamp()"))):
                if not tick:
                    raise NoGrant()
                before = None
        if before:
            try:
                snapshot = await read_models.ReadModels(engine).read_owned_snapshot(
                    cid, user, guardian_tz="UTC", setup_enabled=True)
            except read_models.NotFound:
                before = None

    async with engine().begin() as conn:
        # Same per-owner lock as archive/restore. Optional history scheduling skips busy rows.
        await conn.execute(text("SELECT pg_advisory_xact_lock(26001, hashtext(:u))"), params)
        if not enabled():
            raise read_models.NotFound()
        ctx = await _context(conn, params)
        if not ctx and not tick:
            raise read_models.NotFound()
        row = (await conn.execute(text("""SELECT * FROM guardian_pro_paper
            WHERE user_id=:u AND connection_id=:id"""), params)).mappings().first()
        if not row:
            row = dict(status="off", revision=0, reason="Paper rules are off.", rules=policy.DEFAULTS,
                       events=[], summary=None, checked_at=None)
        now = await conn.scalar(text("SELECT clock_timestamp()"))
        until = await _grant(conn, user, now)
        watching = row["status"] == "watching"
        stopped = _interruption(row, ctx, until, now) if watching else None
        if action == "read":
            if stopped:
                # Invalidate expired consent even if access recovers before the next sweep.
                row = await _save(conn, params, row, row["rules"], _pause(stopped), ctx, now, None, tick=True)
            return _public(row, until)
        if revision != row["revision"] or (tick and (not watching or row["checked_at"] != checked_at)):
            raise Conflict()
        if action == "pause":
            if not watching:
                raise Conflict()
            result = _pause("You paused paper monitoring.")
        elif tick and (stopped or before != ctx or not ctx):
            result = _pause(stopped or "Account data changed. Review your rules.")
        else:
            if not until:
                raise NoGrant()
            if before != ctx or (not tick and watching and not stopped):
                raise Conflict()
            result = policy.evaluate(snapshot, cid, now, rules if not tick else row["rules"],
                                     row["memory"] if tick else None)
            if not tick:
                result["events"].insert(0, dict(kind="arm", message="You approved paper monitoring."))
        if action == "arm":
            from app.services.guardian_pro import live
            await live.no_live_watch(conn, params)
        effective = rules if action == "arm" else row["rules"]
        advanced = await _advance_history(conn, params, ctx[0] if ctx else None, until, effective,
                                          result, row.get("memory") if tick else None, now)
        saved = await _save(conn, params, row, effective, result,
                            ctx or (row["generation"], row["setup_version"]), now, until, tick=tick)
    if advanced:
        # The durable schedule is visible before the worker wakes.
        from app.services.matchtrader_api import worker
        worker.nudge()
    return _public(saved, until)


async def pause_archived(conn, user, cid):
    """Called under the workspace lock. An immediate undo must not restore consent."""
    params = {"u": user, "id": cid}
    from app.services.guardian_pro import live
    await live.archive(conn, params)
    row = (await conn.execute(text("""SELECT * FROM guardian_pro_paper
        WHERE user_id=:u AND connection_id=:id AND status='watching'"""), params)).mappings().first()
    if row:
        now = await conn.scalar(text("SELECT clock_timestamp()"))
        await _save(conn, params, row, row["rules"], _pause("Archived account. Paper monitoring paused."),
                    (row["generation"], row["setup_version"]), now, None, tick=False)


async def check_due():
    """Independent, bounded sweep. One failing account never delays Match-Trader polling."""
    if not enabled():
        return
    async with engine().connect() as conn:
        due = (await conn.execute(text("""
            SELECT user_id,connection_id,revision,checked_at FROM guardian_pro_paper
            WHERE status='watching' AND checked_at <= now() - interval '4 seconds'
            ORDER BY checked_at LIMIT 50
        """))).all()
    for user, cid, revision, checked_at in due:
        try:
            await asyncio.wait_for(account(user, cid, "tick", revision=revision, checked_at=checked_at), timeout=4)
        except (Conflict, read_models.NotFound):
            continue
        except Exception as exc:
            log.warning("Paper check unavailable (%s)", type(exc).__name__)


async def run():
    while True:
        try:
            await check_due()
        except Exception as exc:
            log.warning("Paper worker unavailable (%s)", type(exc).__name__)
        await asyncio.sleep(5)

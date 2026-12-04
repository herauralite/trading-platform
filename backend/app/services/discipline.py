"""Discipline Phase 1: the Daily Discipline Loop (prepare, plan, learn, reflect).

What this records, and what it does not
* Everything here is SELF-REPORTED routine information: a check-in, a personal plan, a reflection.
  It is never evidence of how the trader actually traded, and nothing here reads or judges account
  data, computes risk, or awards a "verified" anything. Guardian (account monitoring) is untouched.
* A personal plan is informational. A personal daily stop, risk per trade or trade cap does not
  change broker settings, block an order, or replace a prop firm's rules.
* No XP is awarded here. The learning step reads the existing Challenges daily quiz (answered right
  or wrong) and records it once; Challenges stays the only source of learning XP.

Day boundary
* The discipline day is the trader's local calendar date in their LEARNING time zone, the zone the
  Challenges quizzes already store (adopted from the browser, changeable at most once a week). One
  zone for both keeps "today's lesson" and "today's routine" on the same date. It is unrelated to
  any prop firm's trading-day reset or the broker's server day.
* Days only move forward: if a zone change would put "today" before the latest recorded day, the
  latest recorded day stays today. Combined with one row per (user, date) and the weekly zone limit,
  changing time zones cannot create extra completed days.
* Only today is writable, with ONE exception: the late-reflection grace. During today, the trader
  may save (or correct) the reflection for the immediately preceding day, if that day exists and
  had at least one required step done on it. It is stored on that day with its real timestamp and,
  when it completes the step, activity source "user_late" (shown as "Reflected late"). Preparation,
  plan and learning are never accepted late, so no pre-trade commitment can be made after the fact;
  a late reflection can complete yesterday only if its other three steps were done on the day.
  Anything else for a date that is not today gets 409 day_changed and the fresh state.

Completion and consistency
* Required: prepare, plan (a trading plan OR an intentional rest / no-trade / observation day),
  learn, reflect. Guardian review is optional and never required (no account needed).
* Each activity is recorded once per day (primary key day+activity); the first completion time is
  kept. Edits append a new revision of the entry and never re-complete anything.
* A day is complete when all required activities are recorded. Routine consistency counts
  consecutive complete days; a rest-day routine counts exactly like a trading-day routine.
* History starts at the first recorded day. Nothing is backfilled.

Privacy: check-ins, plans and reflections are returned only to their owner and never logged.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

from app.services import challenge_companion

logger = logging.getLogger("talitrade.discipline")

ENV_FLAG = "TALITRADE_DISCIPLINE"
REQUIRED = ("prepare", "plan", "learn", "reflect")
ACTIVITIES = REQUIRED + ("guardian_review",)
REST_TYPES = ("rest", "no_trade", "observation")
DAY_TYPES = ("trading",) + REST_TYPES
MAX_REVISIONS = 40            # per entry per day: corrections are fine, an edit loop is not
HISTORY_DAYS = 28

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS discipline_days (
        id BIGSERIAL PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(telegram_user_id) ON DELETE CASCADE,
        local_date DATE NOT NULL,
        timezone TEXT NOT NULL,
        day_type TEXT CHECK (day_type IN ('trading','observation','rest','no_trade')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        UNIQUE (user_id, local_date))""",
    """CREATE TABLE IF NOT EXISTS discipline_entries (
        id BIGSERIAL PRIMARY KEY,
        day_id BIGINT NOT NULL REFERENCES discipline_days(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK (kind IN ('prepare','plan','reflect')),
        revision INTEGER NOT NULL CHECK (revision >= 1),
        data JSONB NOT NULL,
        account_ref TEXT,
        request_id TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        UNIQUE (day_id, kind, revision),
        UNIQUE (day_id, kind, request_id))""",
    """CREATE TABLE IF NOT EXISTS discipline_activities (
        day_id BIGINT NOT NULL REFERENCES discipline_days(id) ON DELETE CASCADE,
        activity TEXT NOT NULL CHECK (activity IN ('prepare','plan','learn','reflect','guardian_review')),
        completed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        source TEXT NOT NULL,
        reference TEXT,
        PRIMARY KEY (day_id, activity))""",
)


# ── rollout ──────────────────────────────────────────────────────────────────
def enabled_for(user_id: str) -> bool:
    """TALITRADE_DISCIPLINE: unset/off = nobody (routes answer 404; saved data is kept),
    "all" = every signed-in user, otherwise a comma-separated list of Telegram user ids."""
    raw = str(os.getenv(ENV_FLAG, "")).strip()
    if not raw or raw.lower() in {"0", "off", "false", "no"}:
        return False
    if raw.lower() in {"all", "on", "true", "1", "yes"}:
        return True
    return str(user_id) in {part.strip() for part in raw.split(",") if part.strip()}


# ── request models (every field optional except what makes the step meaningful) ─
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean(value):
    if value is None:
        return None
    value = _CONTROL.sub("", str(value)).strip()
    return value or None


class _Write(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    request_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    expected_revision: int | None = Field(default=None, ge=0)


EMOTIONS = ("focused", "calm", "confident", "tired", "distracted", "stressed", "frustrated", "overexcited")


class PrepareIn(_Write):
    emotion: Literal[EMOTIONS] | None = None
    intention: str | None = Field(default=None, max_length=200)
    clean_text = field_validator("intention", mode="before")(_clean)


class PlanIn(_Write):
    day_type: Literal[DAY_TYPES]
    account_ref: str | None = Field(default=None, max_length=64)
    risk_per_trade_pct: float | None = Field(default=None, gt=0, le=100)
    daily_stop_value: float | None = Field(default=None, gt=0, le=1_000_000_000)
    daily_stop_unit: Literal["percent", "amount"] | None = None
    max_trades: int | None = Field(default=None, ge=0, le=100)
    session: str | None = Field(default=None, max_length=60)
    instruments: str | None = Field(default=None, max_length=120)
    setups: str | None = Field(default=None, max_length=300)
    stop_conditions: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=500)
    clean_text = field_validator("account_ref", "session", "instruments", "setups", "stop_conditions", "notes", mode="before")(_clean)


ANSWERS = ("yes", "partly", "no", "not_applicable")


class ReflectIn(_Write):
    followed_plan: Literal[ANSWERS] | None = None
    respected_boundaries: Literal[ANSWERS] | None = None
    impulsive: Literal["no", "some", "yes"] | None = None
    feeling: Literal["proud", "calm", "neutral", "uncertain", "frustrated", "disappointed"] | None = None
    went_well: str | None = Field(default=None, max_length=300)
    improve: str | None = Field(default=None, max_length=300)
    lesson: str | None = Field(default=None, max_length=300)
    clean_text = field_validator("went_well", "improve", "lesson", mode="before")(_clean)


class ActivityIn(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    activity: Literal["guardian_review"]


_TRADING_FIELDS = ("account_ref", "risk_per_trade_pct", "daily_stop_value", "daily_stop_unit", "max_trades",
                   "session", "instruments", "setups", "stop_conditions")


def entry_data(kind: str, body: BaseModel) -> tuple[dict, str | None]:
    """The stored payload (no bookkeeping fields) and the optional account reference."""
    data = body.model_dump(exclude={"date", "request_id", "expected_revision"}, exclude_none=True)
    account_ref = None
    if kind == "plan":
        if data["day_type"] in ("rest", "no_trade"):
            # A rest or no-trade day has no trading boundaries; anything sent for them is dropped.
            data = {k: v for k, v in data.items() if k not in _TRADING_FIELDS}
        if ("daily_stop_value" in data) != ("daily_stop_unit" in data):
            raise HTTPException(422, "A personal daily stop needs both a value and a unit")
        if data.get("daily_stop_unit") == "percent" and data.get("daily_stop_value", 0) > 100:
            raise HTTPException(422, "A percentage daily stop cannot exceed 100")
        account_ref = data.pop("account_ref", None)
    if kind == "reflect" and not data:
        raise HTTPException(422, "Answer at least one question to finish your reflection")
    return data, account_ref


# ── day resolution ───────────────────────────────────────────────────────────
async def ensure_schema(conn) -> None:
    for statement in SCHEMA:
        await conn.execute(text(statement))


async def _resolve_today(conn, user_id: str, tz: str | None, now: datetime) -> tuple[date, str, dict]:
    zone, companion = await challenge_companion.learning_zone(conn, user_id, tz, now)
    today = challenge_companion.learning_day(now, zone)
    latest = (await conn.execute(text("SELECT MAX(local_date) FROM discipline_days WHERE user_id=:u"),
                                 {"u": user_id})).scalar()
    if latest and latest > today:
        today = latest              # periods only move forward (a zone moved back a day)
    return today, zone, companion


async def _day_row(conn, user_id: str, local_date: date, zone: str, lock: bool):
    inserted = (await conn.execute(text("""INSERT INTO discipline_days(user_id, local_date, timezone)
        VALUES (:u, :d, :tz) ON CONFLICT (user_id, local_date) DO NOTHING RETURNING id"""),
        {"u": user_id, "d": local_date, "tz": zone})).scalar()
    row = (await conn.execute(text("SELECT id, local_date, timezone, day_type, created_at FROM discipline_days "
                                   "WHERE user_id=:u AND local_date=:d" + (" FOR UPDATE" if lock else "")),
                              {"u": user_id, "d": local_date})).mappings().one()
    if inserted:
        previous = (await conn.execute(text("""SELECT 1 FROM discipline_days d JOIN discipline_activities a ON a.day_id=d.id
            WHERE d.user_id=:u AND d.local_date=:d LIMIT 1"""), {"u": user_id, "d": local_date - timedelta(days=1)})).scalar()
        if previous:
            event("returned_next_day", user_id)
    return dict(row)


async def _sync_learning(conn, day: dict, companion: dict) -> None:
    """Mirror today's Challenges daily quiz into the routine (no XP: Challenges already handled it)."""
    period = day["local_date"].isoformat()
    if challenge_companion.daily_answered_on(companion, period):
        done = (await conn.execute(text("""INSERT INTO discipline_activities(day_id, activity, source, reference)
            VALUES (:day, 'learn', 'challenges', :ref) ON CONFLICT DO NOTHING RETURNING 1"""),
            {"day": day["id"], "ref": "daily:" + period})).scalar()
        if done:
            event("learning_completed", None)


# ── ownership ────────────────────────────────────────────────────────────────
async def account_owned(conn, user_id: str, account_ref: str) -> bool:
    """An optional plan account must be one of this user's own linked accounts."""
    match = re.fullmatch(r"mtapi:(\d{1,12})", account_ref)
    if match:
        if not (await conn.execute(text("SELECT to_regclass('mtapi_connections') IS NOT NULL"))).scalar():
            return False
        return bool((await conn.execute(text("SELECT 1 FROM mtapi_connections WHERE id=:id AND user_id=:u"),
                                        {"id": int(match.group(1)), "u": user_id})).scalar())
    for table, owner_col, id_col in (("trading_accounts", "user_id", "external_account_id"),
                                     ("prop_accounts", "telegram_user_id", "account_id")):
        if not (await conn.execute(text(f"SELECT to_regclass('{table}') IS NOT NULL"))).scalar():
            continue
        if (await conn.execute(text(f"SELECT 1 FROM {table} WHERE {owner_col}=:u AND {id_col}=:a AND is_active"),
                               {"u": user_id, "a": account_ref})).scalar():
            return True
    return False


# ── reads ────────────────────────────────────────────────────────────────────
async def _entries(conn, day_id: int) -> dict:
    rows = (await conn.execute(text("""SELECT kind, revision, data, account_ref, created_at,
            MIN(created_at) OVER (PARTITION BY kind) AS first_at, COUNT(*) OVER (PARTITION BY kind) AS revisions
        FROM discipline_entries WHERE day_id=:d ORDER BY kind, revision DESC"""), {"d": day_id})).mappings().all()
    out: dict = {}
    for r in rows:
        if r["kind"] in out:
            continue
        data = r["data"] if isinstance(r["data"], dict) else json.loads(r["data"])
        item = {"revision": r["revision"], "data": data, "saved_at": r["created_at"].isoformat(),
                "first_saved_at": r["first_at"].isoformat(), "edited": r["revisions"] > 1}
        if r["kind"] == "plan":
            item["account_ref"] = r["account_ref"]
        out[r["kind"]] = item
    return out


async def _activities(conn, day_id: int) -> dict:
    rows = (await conn.execute(text("SELECT activity, completed_at, source FROM discipline_activities WHERE day_id=:d"),
                               {"d": day_id})).mappings().all()
    return {r["activity"]: {"at": r["completed_at"].isoformat(), "source": r["source"]} for r in rows}


def day_status(done: set) -> str:
    required = done & set(REQUIRED)
    return "complete" if len(required) == len(REQUIRED) else "partial" if required else "not_started"


def consistency(days: list[tuple[date, set, str | None]], today: date) -> dict:
    """Routine consistency from recorded days only (date, completed activities, day type).
    Current: consecutive complete days ending today, or yesterday while today is still open."""
    complete = {d for d, done, _ in days if day_status(done) == "complete"}
    current, cursor = 0, today if today in complete else today - timedelta(days=1)
    while cursor in complete:
        current += 1
        cursor -= timedelta(days=1)
    longest = run = 0
    previous = None
    for d in sorted(complete):
        run = run + 1 if previous and d - previous == timedelta(days=1) else 1
        longest, previous = max(longest, run), d
    by_date = {d: (done, kind) for d, done, kind in days}
    first = min(by_date) if by_date else today
    history = []
    for offset in range(HISTORY_DAYS - 1, -1, -1):
        d = today - timedelta(days=offset)
        done, kind = by_date.get(d, (set(), None))
        status = day_status(done)
        if d == today:
            label = "today"
        elif d < first:
            label = "before_start"           # before the trader started: nothing invented
        elif status == "complete":
            label = "rest_complete" if kind in REST_TYPES else "complete"
        elif status == "partial":
            label = "partial"
        else:
            label = "no_routine"             # shown neutrally, never as a failure
        history.append({"date": d.isoformat(), "state": label, "status": status, "day_type": kind})
    last_active = max((d for d, done, _ in days if done & set(REQUIRED) and d < today), default=None)
    return {"current": current, "longest": longest, "completed_days": len(complete), "history": history,
            "days_since_last_routine": (today - last_active).days if last_active else None}


async def _consistency(conn, user_id: str, today: date) -> dict:
    rows = (await conn.execute(text("""SELECT d.local_date, d.day_type, COALESCE(array_agg(a.activity) FILTER (WHERE a.activity IS NOT NULL), '{}') AS done
        FROM discipline_days d LEFT JOIN discipline_activities a ON a.day_id=d.id
        WHERE d.user_id=:u AND d.local_date <= :t GROUP BY d.id"""), {"u": user_id, "t": today})).mappings().all()
    return consistency([(r["local_date"], set(r["done"]), r["day_type"]) for r in rows], today)


async def _previous_day(conn, user_id: str, today: date, lock: bool = False):
    """The immediately preceding discipline day, only if it exists AND the trader did at least one
    required step on it. Never created here: a late reflection cannot invent a past day."""
    row = (await conn.execute(text("""SELECT id, local_date, timezone, day_type FROM discipline_days
        WHERE user_id=:u AND local_date=:d""" + (" FOR UPDATE" if lock else "")),
        {"u": user_id, "d": today - timedelta(days=1)})).mappings().first()
    if not row:
        return None
    acts = await _activities(conn, row["id"])
    if not set(acts) & set(REQUIRED):
        return None
    return dict(row), acts


async def _previous_summary(conn, user_id: str, today: date):
    found = await _previous_day(conn, user_id, today)
    if not found:
        return None
    row, acts = found
    reflect = (await _entries(conn, row["id"])).get("reflect")
    return {"date": row["local_date"].isoformat(), "day_type": row["day_type"], "status": day_status(set(acts)),
            "activities": {a: acts.get(a) for a in REQUIRED}, "reflect": reflect,
            "reflected_late": (acts.get("reflect") or {}).get("source") == "user_late",
            # Grace: yesterday's reflection stays open for the whole of today, then the day is read-only.
            "reflect_open_until": today.isoformat()}


async def _state(conn, user_id: str, day: dict, companion: dict, zone: str) -> dict:
    activities = await _activities(conn, day["id"])
    done = set(activities)
    entries = await _entries(conn, day["id"])
    return {
        "enabled": True,
        "date": day["local_date"].isoformat(),
        "timezone": zone,
        "day_type": day["day_type"],
        "status": day_status(done),
        "required": list(REQUIRED),
        "activities": {a: activities.get(a) for a in ACTIVITIES},
        "prepare": entries.get("prepare"),
        "plan": entries.get("plan"),
        "reflect": entries.get("reflect"),
        "learning": {"daily_answered": "learn" in done, "period": day["local_date"].isoformat()},
        "consistency": await _consistency(conn, user_id, day["local_date"]),
        "previous_day": await _previous_summary(conn, user_id, day["local_date"]),
        "companion": {"turtle": companion.get("turtle"), "skin": companion.get("skin") or "moss",
                      "hidden": bool(companion.get("hide"))},
        "self_reported": True,
    }


async def today_state(conn, user_id: str, tz: str | None, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    today, zone, companion = await _resolve_today(conn, user_id, tz, now)
    day = await _day_row(conn, user_id, today, zone, lock=True)
    await _sync_learning(conn, day, companion)
    return await _state(conn, user_id, day, companion, zone)


# ── writes ───────────────────────────────────────────────────────────────────
async def _open_today(conn, user_id: str, requested: str, now: datetime):
    today, zone, companion = await _resolve_today(conn, user_id, None, now)
    if requested != today.isoformat():
        raise HTTPException(409, {"code": "day_changed", "message": "Your discipline day has changed. "
                                  "Your view has been refreshed; review it and save again.", "date": today.isoformat()})
    day = await _day_row(conn, user_id, today, zone, lock=True)    # serializes writers for this day
    await _sync_learning(conn, day, companion)
    return day, zone, companion


async def _open_for_write(conn, user_id: str, kind: str, requested: str, now: datetime):
    """Today, or (reflection only) the immediately preceding day: the late-reflection grace.
    Returns (day to write, today's day, zone, companion, late)."""
    today, zone, companion = await _resolve_today(conn, user_id, None, now)
    if kind == "reflect" and requested == (today - timedelta(days=1)).isoformat():
        found = await _previous_day(conn, user_id, today, lock=True)
        if found:
            current = await _day_row(conn, user_id, today, zone, lock=False)
            await _sync_learning(conn, current, companion)
            return found[0], current, zone, companion, True
    day, zone, companion = await _open_today(conn, user_id, requested, now)
    return day, day, zone, companion, False


async def save_entry(conn, user_id: str, kind: str, body: _Write, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    data, account_ref = entry_data(kind, body)
    day, current, zone, companion, late = await _open_for_write(conn, user_id, kind, body.date, now)
    replay = (await conn.execute(text("SELECT 1 FROM discipline_entries WHERE day_id=:d AND kind=:k AND request_id=:r"),
                                 {"d": day["id"], "k": kind, "r": body.request_id})).scalar()
    if not replay:
        latest = (await conn.execute(text("SELECT COALESCE(MAX(revision), 0) FROM discipline_entries WHERE day_id=:d AND kind=:k"),
                                     {"d": day["id"], "k": kind})).scalar()
        if body.expected_revision is not None and body.expected_revision != latest:
            raise HTTPException(409, {"code": "revision_conflict", "message": "This was changed elsewhere. "
                                      "Your view has been refreshed; review it and save again.", "date": body.date})
        if latest >= MAX_REVISIONS:
            raise HTTPException(429, "That is a lot of edits for one day. This entry can no longer be changed today.")
        if account_ref and not await account_owned(conn, user_id, account_ref):
            raise HTTPException(422, "That account is not one of your connected accounts")
        await conn.execute(text("""INSERT INTO discipline_entries(day_id, kind, revision, data, account_ref, request_id, created_at)
            VALUES (:d, :k, :rev, CAST(:data AS jsonb), :acct, :r, :now)"""),
            {"d": day["id"], "k": kind, "rev": latest + 1, "data": json.dumps(data), "acct": account_ref,
             "r": body.request_id, "now": now})
        if kind == "plan":
            await conn.execute(text("UPDATE discipline_days SET day_type=:t, updated_at=:now WHERE id=:d"),
                               {"t": data["day_type"], "now": now, "d": day["id"]})
            day["day_type"] = data["day_type"]
        else:
            await conn.execute(text("UPDATE discipline_days SET updated_at=:now WHERE id=:d"), {"now": now, "d": day["id"]})
        first = (await conn.execute(text("""INSERT INTO discipline_activities(day_id, activity, completed_at, source)
            VALUES (:d, :k, :now, :src) ON CONFLICT DO NOTHING RETURNING 1"""),
            {"d": day["id"], "k": kind, "now": now, "src": "user_late" if late else "user"})).scalar()
        event({"prepare": "preparation_saved", "plan": "plan_saved", "reflect": "reflection_saved"}[kind], user_id,
              first=bool(first), revision=latest + 1, late=late)
        if kind == "plan" and data["day_type"] in REST_TYPES:
            event("rest_intention_selected", user_id, day_type=data["day_type"])
        completed_now = bool(first)
    else:
        completed_now = False
    state = await _state(conn, user_id, current, companion, zone)
    done_day = state["previous_day"] if late else state
    if completed_now and done_day and done_day["status"] == "complete":
        event("routine_completed", user_id, day_type=done_day["day_type"], late=late)
    return state


async def record_activity(conn, user_id: str, body: ActivityIn, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    day, zone, companion = await _open_today(conn, user_id, body.date, now)
    if (await conn.execute(text("""INSERT INTO discipline_activities(day_id, activity, completed_at, source)
            VALUES (:d, :a, :now, 'user') ON CONFLICT DO NOTHING RETURNING 1"""),
            {"d": day["id"], "a": body.activity, "now": now})).scalar():
        event("guardian_reviewed", user_id)
    return await _state(conn, user_id, day, companion, zone)


# ── product events: names and counts only, never notes, emotions, balances or who ─
def event(name: str, user_id: str | None, **fields) -> None:
    # user_id is accepted for the call sites' readability but never logged: the roadmap allows no personal
    # identifiers (a Telegram user id is one) in logs.
    safe = " ".join(f"{k}={v}" for k, v in fields.items() if isinstance(v, (bool, int)) or k == "day_type" or k == "status")
    logger.info("discipline_event event=%s %s", name, safe)

"""Profile-owned Challenges state. The server derives awards and serializes purchases.

Quizzes are server-authoritative:
* The question payload never contains the correct answer or its explanation until the trader has
  answered that period's question.
* Each daily/weekly question accepts ONE answer per period. A correct answer earns XP once; a wrong
  answer earns nothing for that period but still shows the correct answer and why (learning without
  being able to guess through the options for XP).
* The learning day follows the trader's own time zone (an IANA name the browser reports and the
  server stores). Without one it falls back to UTC. Rewards are keyed by the period date, so a time
  zone change can never pay the same day twice, and the zone can change at most once a week.
  This learning day is unrelated to any prop firm's trading-day reset.

XP and these quizzes measure learning practice only. They are not evidence that a trader follows
their risk rules in live trading.
"""
import hashlib
import json
import secrets
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

BANK = json.loads(Path(__file__).with_name("challenge_questions.json").read_text(encoding="utf-8"))
COLORS = "moss lagoon clay lilac honey slate ink chestnut blue".split()
PATTERNS = ["stripe", "dot", "plain"]
LOOKS = {"moss": 0, "tide": 100, "cap": 250, "graffiti": 500, "chain": 750,
         "azure": 900, "violet": 900, "scarlet": 900, "citrus": 900, "amber": 1500, "spike": 1600}
SCHEMA = """CREATE TABLE IF NOT EXISTS challenge_companions (
    owner_id TEXT PRIMARY KEY REFERENCES users(telegram_user_id) ON DELETE CASCADE,
    revision BIGINT NOT NULL DEFAULT 0, profile JSONB NOT NULL)"""
DEFAULT_TIMEZONE = "UTC"
TIMEZONE_CHANGE_INTERVAL = timedelta(days=7)
QUIZ_REWARD = {"daily": 20, "weekly": 60}
PRACTICE_BONUS = 75
RISK_REVIEWED = "reviewed"   # sent with "risk" only by the trader's own "View risk limits" flow


class Action(BaseModel):
    kind: Literal["shuffle", "equip", "hide", "goal", "risk", "review", "daily", "weekly"]
    revision: int = Field(ge=0)
    value: str = Field(default="", max_length=400)
    question: str = Field(default="", max_length=32)
    period: str = Field(default="", max_length=10)


def colorway(previous=None):
    while True:
        new = {"body": secrets.choice(COLORS), "shell": secrets.choice(COLORS), "pattern": secrets.choice(PATTERNS)}
        if new != previous:
            return new


def starting_colorway(owner) -> dict:
    """The look a new companion starts with: chosen from the owner id, so it is the same on every read
    before anything is stored, and the same once the trader's first action stores it."""
    h = hashlib.sha256(f"companion:{owner}".encode()).digest()
    return {"body": COLORS[h[0] % len(COLORS)], "shell": COLORS[h[1] % len(COLORS)], "pattern": PATTERNS[h[2] % len(PATTERNS)]}


def valid_timezone(name: str | None) -> str | None:
    """The IANA zone name if it is a real zone, else None."""
    name = str(name or "").strip()
    if not name or len(name) > 64 or ".." in name or name.startswith("/"):
        return None
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    return name


def learning_day(now: datetime, tz_name: str | None) -> date:
    return now.astimezone(ZoneInfo(valid_timezone(tz_name) or DEFAULT_TIMEZONE)).date()


def adopt_timezone(s: dict, requested: str | None, now: datetime) -> None:
    """Store the browser's zone the first time, then allow a change at most once a week."""
    tz = valid_timezone(requested)
    if not tz or tz == s.get("tz"):
        return
    changed = s.get("tzChangedAt")
    if s.get("tz") and changed:
        try:
            if now - datetime.fromisoformat(changed) < TIMEZONE_CHANGE_INTERVAL:
                return
        except ValueError:
            pass
    s["tz"], s["tzChangedAt"] = tz, now.isoformat()


def periods(day):
    monday = day - timedelta(days=day.weekday())
    epoch = day.fromisoformat("1970-01-01")
    return {k: {"period": d.isoformat(), "item": BANK[k][n % len(BANK[k])]}
            for k, d, n in [("daily", day, (day - epoch).days), ("weekly", monday, (monday - epoch).days // 7)]}


def latest_answered(s: dict, kind: str) -> str:
    """The latest period (ISO date) this kind was answered for, or "" (ISO dates compare as strings)."""
    attempt = s.get(kind + "Attempt") or {}
    return max(str(s.get(kind) or ""), str(attempt.get("period") or ""))


def public_quizzes(quizzes: dict, s: dict) -> dict:
    """What the browser may see: the question and choices, and the answer only once this period's
    question has been answered."""
    out = {}
    for kind, quiz in quizzes.items():
        qid, prompt, choices, correct, why = quiz["item"]
        entry = {"period": quiz["period"], "item": [qid, prompt, choices], "reward": QUIZ_REWARD[kind]}
        attempt = s.get(kind + "Attempt") or {}
        legacy_win = s.get(kind) == quiz["period"] and s.get(kind + "Question") == qid
        if attempt.get("period") == quiz["period"] and attempt.get("question") == qid:
            entry["result"] = {"choice": attempt.get("choice"), "correct": bool(attempt.get("correct")),
                               "answer": correct, "why": why, "xp": attempt.get("xp", 0)}
        elif legacy_win:  # answered correctly before attempts were recorded
            entry["result"] = {"choice": correct, "correct": True, "answer": correct, "why": why,
                               "xp": s.get(kind + "Reward") or 0}
        elif s.get(kind) == quiz["period"] or quiz["period"] < latest_answered(s, kind):
            entry["result"] = {"completed": True}
        out[kind] = entry
    return out


def apply(s, action, quizzes, day):
    k, v = action.kind, action.value
    if k == "shuffle":
        if s["xp"] - 25 * s["shuffleCount"] < 25:
            raise HTTPException(409, "More XP needed")
        s["turtle"] = colorway(s["turtle"])
        s["shuffleCount"] += 1
    elif k == "equip" and v in LOOKS and LOOKS[v] <= s["xp"]:
        s["skin"] = v
    elif k == "hide" and v in ("true", "false"):
        s["hide"] = v == "true"
    elif k == "goal" and v in ("evaluation", "risk", "payout"):
        s["goal"] = v
    elif k == "risk" and s.get("goal") == "risk":
        s["riskDay"] = day.isoformat()
    elif k == "review" and v.strip() and s.get("imported") and not s.get("note"):
        s["note"] = v.strip()
        s["xp"] += 50
    elif k in quizzes:
        quiz = quizzes[k]
        if action.period != quiz["period"] or action.question != quiz["item"][0]:
            raise HTTPException(409, "Challenge period changed")
        if v not in ("0", "1", "2"):
            raise HTTPException(422, "Invalid answer")
        # Periods only move forward: a time zone moved back a day (after moving it ahead) would otherwise
        # reopen a date that was already answered under the other zone and pay it again.
        if action.period <= latest_answered(s, k):
            raise HTTPException(409, "Already answered for this period")
        correct = int(v) == quiz["item"][3]
        reward = 0
        if correct:
            reward = QUIZ_REWARD[k]
            if k == "daily":
                week = quizzes["weekly"]["period"]
                if s.get("practiceWeek") != week:
                    s.update(practiceWeek=week, practiceDays=0)
                s["practiceDays"] += 1
                if s["practiceDays"] == 3:
                    reward += PRACTICE_BONUS
            s[k + "Question"] = action.question
            s[k] = action.period
            s[k + "Reward"] = reward
            s["xp"] += reward
        s[k + "Attempt"] = {"period": action.period, "question": action.question, "choice": int(v),
                            "correct": correct, "xp": reward}
    else:
        raise HTTPException(422, "Challenge action unavailable")


def daily_answered_on(s: dict, period: str) -> bool:
    """True when this period's daily question was answered (right or wrong). Read-only: no XP here."""
    attempt = s.get("dailyAttempt") or {}
    return attempt.get("period") == period or s.get("daily") == period


async def learning_zone(conn, owner, tz: str | None, now: datetime) -> tuple[str, dict]:
    """The trader's learning time zone (adopting the browser's zone under the same once-a-week rule as
    the quizzes) and the profile, without touching XP. Shared with Discipline so both use one day."""
    params = {"owner": owner}
    await conn.execute(text("""INSERT INTO challenge_companions(owner_id, profile)
        VALUES (:owner, CAST(:data AS jsonb)) ON CONFLICT DO NOTHING"""), {**params, "data": json.dumps(_initial(owner))})
    revision, s = (await conn.execute(text("""SELECT revision, profile FROM challenge_companions
        WHERE owner_id=:owner FOR UPDATE"""), params)).one()
    before = s.get("tz"), s.get("tzChangedAt")
    adopt_timezone(s, tz, now)
    if (s.get("tz"), s.get("tzChangedAt")) != before:
        await conn.execute(text("""UPDATE challenge_companions SET profile=CAST(:data AS jsonb), revision=:revision
            WHERE owner_id=:owner"""), {**params, "revision": revision + 1, "data": json.dumps(s)})
    return s.get("tz") or DEFAULT_TIMEZONE, s


def _initial(owner) -> dict:
    return {"turtle": starting_colorway(owner), "xp": 0, "shuffleCount": 0, "skin": "moss"}


async def profile(conn, owner, action=None, tz: str | None = None, now: datetime | None = None):
    """The companion as the trader sees it. Without an action this only reads: nothing is inserted or
    updated, so opening the app, viewing the dashboard or monitoring it never changes learning progress.
    What the stored state would become (a first profile, the linked/imported milestones, the browser's
    time zone) is shown as it would be, and stored by the trader's next action, which applies the same
    steps under a row lock before the action itself."""
    if action and action.kind == "risk" and action.value != RISK_REVIEWED:
        # The risk-limits review counts only when the trader asked for it: the "View risk limits" flow sends
        # RISK_REVIEWED. Pages still running the earlier script post "risk" whenever the dashboard meters scroll
        # into view; such a post only reads, so a tab left open across the deploy can't record a review or store
        # anything else (milestones, time zone) on the trader's behalf.
        action = None
    now = now or datetime.now(timezone.utc)
    params = {"owner": owner}
    initial = _initial(owner)
    if action:
        await conn.execute(text("""INSERT INTO challenge_companions(owner_id, profile)
            VALUES (:owner, CAST(:data AS jsonb)) ON CONFLICT DO NOTHING"""), {**params, "data": json.dumps(initial)})
    row = (await conn.execute(text("SELECT revision, profile FROM challenge_companions WHERE owner_id=:owner"
                                   + (" FOR UPDATE" if action else "")), params)).first()
    revision, s = (row[0], row[1]) if row else (0, json.loads(json.dumps(initial)))
    before = json.loads(json.dumps(s))
    if not s.get("imported") or not s.get("linked"):
        linked, imported = (await conn.execute(text("""SELECT
            EXISTS(SELECT 1 FROM mtapi_connections WHERE user_id=:owner)
            OR EXISTS(SELECT 1 FROM trading_accounts WHERE user_id=:owner AND is_active),
            EXISTS(SELECT 1 FROM mtapi_closed_positions p JOIN mtapi_connections c ON c.id=p.connection_id
                   WHERE c.user_id=:owner)"""), params)).one()
        for key, observed in (("linked", linked), ("imported", imported)):
            if observed and not s.get(key):
                s[key] = True
                s["xp"] += 25
    adopt_timezone(s, tz, now)
    today = learning_day(now, s.get("tz"))
    quizzes = periods(today)
    if action:
        if action.revision != revision:
            raise HTTPException(409, "Profile changed. Refresh and try again.")
        apply(s, action, quizzes, today)
        if before != s:
            revision += 1
            await conn.execute(text("""UPDATE challenge_companions SET profile=CAST(:data AS jsonb), revision=:revision
                WHERE owner_id=:owner"""), {**params, "revision": revision, "data": json.dumps(s)})
    return {**s, "revision": revision, "quizzes": public_quizzes(quizzes, s), "timezone": s.get("tz") or DEFAULT_TIMEZONE}

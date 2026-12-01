"""Profile-owned Challenges state. The server derives awards and serializes purchases."""
import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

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


def periods(day):
    monday = day - timedelta(days=day.weekday())
    epoch = day.fromisoformat("1970-01-01")
    return {k: {"period": d.isoformat(), "item": BANK[k][n % len(BANK[k])]}
            for k, d, n in [("daily", day, (day - epoch).days), ("weekly", monday, (monday - epoch).days // 7)]}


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
        if int(v) == quiz["item"][3] and s.get(k) != action.period:
            reward = 20 if k == "daily" else 60
            if k == "daily":
                week = quizzes["weekly"]["period"]
                if s.get("practiceWeek") != week:
                    s.update(practiceWeek=week, practiceDays=0)
                s["practiceDays"] += 1
                if s["practiceDays"] == 3:
                    reward += 75
            s[k + "Question"] = action.question
            s[k] = action.period
            s[k + "Reward"] = reward
            s["xp"] += reward
    else:
        raise HTTPException(422, "Challenge action unavailable")


async def profile(conn, owner, action=None):
    initial = {"turtle": colorway(), "xp": 0, "shuffleCount": 0, "skin": "moss"}
    params = {"owner": owner}
    await conn.execute(text("""INSERT INTO challenge_companions(owner_id, profile)
        VALUES (:owner, CAST(:data AS jsonb)) ON CONFLICT DO NOTHING"""), {**params, "data": json.dumps(initial)})
    revision, s = (await conn.execute(text("""SELECT revision, profile FROM challenge_companions
        WHERE owner_id=:owner FOR UPDATE"""), params)).one()
    before = s.copy()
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
    today = datetime.now(timezone.utc).date()
    quizzes = periods(today)
    if action:
        if action.revision != revision:
            raise HTTPException(409, "Profile changed. Refresh and try again.")
        apply(s, action, quizzes, today)
    if before != s:
        revision += 1
        await conn.execute(text("""UPDATE challenge_companions SET profile=CAST(:data AS jsonb), revision=:revision
            WHERE owner_id=:owner"""), {**params, "revision": revision, "data": json.dumps(s)})
    return {**s, "revision": revision, "quizzes": quizzes}

"""Discipline Phase 1: the daily routine (prepare, plan, learn, reflect).

Unit tests cover the pure rules (consistency, rollout flag, plan normalisation, log privacy).
The PostgreSQL tests drive the real routes and service against a throwaway schema: ownership,
idempotent retries, concurrent submissions, day boundaries, time-zone changes, learning
integration without extra XP, and user deletion.
"""
import asyncio
import json
import logging
import os
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.services import challenge_companion as companion
from app.services import discipline

D = date(2026, 12, 3)


def day(offset):
    return D + timedelta(days=offset)


ALL = set(discipline.REQUIRED)


# ── unit: consistency ────────────────────────────────────────────────────────
def test_new_user_has_no_invented_history():
    c = discipline.consistency([], D)
    assert c["current"] == 0 and c["longest"] == 0 and c["completed_days"] == 0
    assert c["history"][-1] == {"date": D.isoformat(), "state": "today", "status": "not_started", "day_type": None}
    assert {h["state"] for h in c["history"][:-1]} == {"before_start"}
    assert c["days_since_last_routine"] is None


def test_rest_day_routine_counts_and_needs_no_trade():
    c = discipline.consistency([(day(-2), ALL, "trading"), (day(-1), ALL, "rest"), (D, ALL, "no_trade")], D)
    assert c["current"] == 3 and c["longest"] == 3
    states = {h["date"]: h["state"] for h in c["history"]}
    assert states[day(-1).isoformat()] == "rest_complete" and states[day(-2).isoformat()] == "complete"


def test_open_today_does_not_break_the_run():
    c = discipline.consistency([(day(-2), ALL, "trading"), (day(-1), ALL, "rest"), (D, {"prepare"}, None)], D)
    assert c["current"] == 2
    assert c["history"][-1]["status"] == "partial"


def test_missed_days_are_neutral_and_reset_current_only():
    c = discipline.consistency([(day(-10), ALL, "trading"), (day(-9), ALL, "trading"), (day(-8), ALL, "rest"),
                                (day(-5), {"prepare", "plan"}, "trading"), (day(-1), ALL, "trading")], D)
    assert c["current"] == 1 and c["longest"] == 3 and c["completed_days"] == 4
    states = {h["date"]: h["state"] for h in c["history"]}
    assert states[day(-7).isoformat()] == "no_routine"            # neutral wording, not "failed"/"missed"
    assert states[day(-5).isoformat()] == "partial"
    assert states[day(-11).isoformat()] == "before_start"
    assert c["days_since_last_routine"] == 1


def test_returning_after_several_days():
    c = discipline.consistency([(day(-6), ALL, "trading")], D)
    assert c["current"] == 0 and c["longest"] == 1 and c["days_since_last_routine"] == 6


def test_optional_guardian_review_is_not_required():
    assert discipline.day_status({"prepare", "plan", "learn", "reflect"}) == "complete"
    assert discipline.day_status({"guardian_review"}) == "not_started"
    assert discipline.day_status({"guardian_review", "prepare"}) == "partial"


def test_dst_days_are_distinct_calendar_dates():
    # New York springs forward on 2026-03-08 (a 23-hour local day): each local date is its own day.
    ny = "America/New_York"
    assert companion.learning_day(datetime(2026, 3, 8, 4, 30, tzinfo=timezone.utc), ny) == date(2026, 3, 7)
    assert companion.learning_day(datetime(2026, 3, 8, 5, 30, tzinfo=timezone.utc), ny) == date(2026, 3, 8)
    assert companion.learning_day(datetime(2026, 3, 9, 3, 30, tzinfo=timezone.utc), ny) == date(2026, 3, 8)
    assert companion.learning_day(datetime(2026, 3, 9, 4, 30, tzinfo=timezone.utc), ny) == date(2026, 3, 9)
    c = discipline.consistency([(date(2026, 3, 7), ALL, "trading"), (date(2026, 3, 8), ALL, "trading"),
                                (date(2026, 3, 9), ALL, "rest")], date(2026, 3, 9))
    assert c["current"] == 3


# ── unit: rollout ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("value,user,expected", [
    (None, "1", False), ("", "1", False), ("off", "1", False), ("all", "1", True), ("on", "9", True),
    ("101, 202", "202", True), ("101,202", "303", False), ("1010", "101", False),
])
def test_rollout_flag(monkeypatch, value, user, expected):
    if value is None:
        monkeypatch.delenv(discipline.ENV_FLAG, raising=False)
    else:
        monkeypatch.setenv(discipline.ENV_FLAG, value)
    assert discipline.enabled_for(user) is expected


# ── unit: plan normalisation ─────────────────────────────────────────────────
def _plan(**kw):
    return discipline.PlanIn(date="2026-12-03", request_id="req-12345", **kw)


def test_rest_day_plan_drops_trading_boundaries():
    data, acct = discipline.entry_data("plan", _plan(day_type="rest", max_trades=3, account_ref="mtapi:1", notes="walk"))
    assert data == {"day_type": "rest", "notes": "walk"} and acct is None


def test_observation_day_keeps_its_fields():
    data, acct = discipline.entry_data("plan", _plan(day_type="observation", instruments="EURUSD", account_ref="mtapi:1"))
    assert data == {"day_type": "observation", "instruments": "EURUSD"} and acct == "mtapi:1"


def test_daily_stop_needs_value_and_unit():
    with pytest.raises(HTTPException) as e:
        discipline.entry_data("plan", _plan(day_type="trading", daily_stop_value=200))
    assert e.value.status_code == 422
    with pytest.raises(HTTPException):
        discipline.entry_data("plan", _plan(day_type="trading", daily_stop_value=150, daily_stop_unit="percent"))
    data, _ = discipline.entry_data("plan", _plan(day_type="trading", daily_stop_value=2, daily_stop_unit="percent", max_trades=0))
    assert data["max_trades"] == 0           # "no trades today" is a valid personal cap


def test_reflection_needs_one_answer():
    with pytest.raises(HTTPException) as e:
        discipline.entry_data("reflect", discipline.ReflectIn(date="2026-12-03", request_id="req-12345", lesson="   "))
    assert e.value.status_code == 422
    data, _ = discipline.entry_data("reflect", discipline.ReflectIn(date="2026-12-03", request_id="req-12345", followed_plan="not_applicable"))
    assert data == {"followed_plan": "not_applicable"}


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        discipline.PrepareIn(date="2026-12-03", request_id="req-12345", emotion="euphoric")
    with pytest.raises(ValueError):
        discipline.PrepareIn(date="2026-12-03", request_id="bad id!", emotion="calm")
    with pytest.raises(ValueError):
        _plan(day_type="trading", risk_per_trade_pct=0)
    with pytest.raises(ValueError):
        _plan(day_type="yolo")


def test_events_never_log_personal_text(caplog):
    with caplog.at_level(logging.INFO, logger="talitrade.discipline"):
        discipline.event("reflection_saved", "900000777", first=True, revision=2, note="I panicked", emotion="stressed")
    line = caplog.records[-1].getMessage()
    assert "reflection_saved" in line and "first=True" in line and "revision=2" in line
    assert "panicked" not in line and "stressed" not in line
    assert "900000777" not in line and "user=" not in line        # no personal identifier either


# ── PostgreSQL ───────────────────────────────────────────────────────────────
def _pg_url():
    url = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
    if "test" not in url.rsplit("/", 1)[-1]:
        pytest.skip("requires disposable PostgreSQL (TALITRADE_TEST_DATABASE_URL)")
    return url


async def _schema(url):
    schema = "discipline_test_" + uuid4().hex
    admin = create_async_engine(url)
    db = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    async with admin.begin() as c:
        await c.execute(text(f"CREATE SCHEMA {schema}"))
    async with db.begin() as c:
        for sql in [
            "CREATE TABLE users (telegram_user_id TEXT PRIMARY KEY)",
            "CREATE TABLE mtapi_connections (id INT PRIMARY KEY, user_id TEXT NOT NULL)",
            "CREATE TABLE trading_accounts (user_id TEXT, external_account_id TEXT, is_active BOOLEAN)",
            companion.SCHEMA,
            "INSERT INTO users VALUES ('101'), ('202'), ('303')",
            "INSERT INTO mtapi_connections VALUES (7, '101'), (8, '202')",
            "INSERT INTO trading_accounts VALUES ('101', 'FP-900', TRUE), ('202', 'FP-901', TRUE), ('101', 'FP-OLD', FALSE)",
        ]:
            await c.execute(text(sql))
        await discipline.ensure_schema(c)
        await discipline.ensure_schema(c)       # idempotent: safe on every startup and every instance
    return admin, db, schema


async def _drop(admin, db, schema):
    await db.dispose()
    async with admin.begin() as c:
        await c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
    await admin.dispose()


def test_routes_end_to_end(monkeypatch, caplog):
    url = _pg_url()
    from app.core import database
    from app.core.auth_session import create_session_token
    from app.main import app
    monkeypatch.setenv(discipline.ENV_FLAG, "101,202")

    async def scenario():
        admin, db, schema = await _schema(url)
        monkeypatch.setattr(database, "engine", db)
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
                alice = {"Authorization": "Bearer " + create_session_token("101")}
                bob = {"Authorization": "Bearer " + create_session_token("202")}
                carol = {"Authorization": "Bearer " + create_session_token("303")}

                # Authentication and rollout.
                assert (await http.get("/discipline/today")).status_code == 401
                assert (await http.get("/discipline/today", headers={"Authorization": "Bearer tti_not-a-session"})).status_code == 401
                assert (await http.get("/discipline/today", headers=carol)).status_code == 404     # not in rollout
                assert (await http.put("/discipline/today/prepare", headers=carol, json={})).status_code == 404

                # Founder route requires exactly one verified owner, even if Discipline is global.
                assert (await http.get("/discipline/founder-access")).status_code == 401
                assert (await http.get("/discipline/founder-access", headers={"Authorization": "Bearer tti_not-a-session"})).status_code == 401
                for value in ("", "off", "all", "101,202"):
                    monkeypatch.setenv(discipline.ENV_FLAG, value)
                    assert (await http.get("/discipline/founder-access", headers=alice)).status_code == 404
                monkeypatch.setenv(discipline.ENV_FLAG, "101")
                founder = await http.get("/discipline/founder-access", headers=alice)
                assert founder.status_code == 200 and founder.json() == {"allowed": True}
                assert founder.headers["cache-control"] == "private, no-store"
                assert (await http.get("/discipline/founder-access", headers=bob)).status_code == 404
                async with db.begin() as c:
                    assert (await c.execute(text("SELECT COUNT(*) FROM discipline_days"))).scalar() == 0
                monkeypatch.setenv(discipline.ENV_FLAG, "101,202")

                # New user: nothing done, nothing invented.
                res = await http.get("/discipline/today?tz=UTC", headers=alice)
                assert res.status_code == 200 and res.headers["cache-control"] == "private, no-store"
                s = res.json()
                today = s["date"]
                assert s["status"] == "not_started" and s["day_type"] is None and s["self_reported"] is True
                assert all(v is None for v in s["activities"].values())
                assert s["consistency"]["current"] == 0 and s["consistency"]["history"][-1]["state"] == "today"
                assert '"xp"' not in json.dumps(s)          # Discipline does not show or award XP

                async def put(kind, body, headers=alice):
                    return await http.put(f"/discipline/today/{kind}", headers=headers, json={"date": today, **body})

                # Preparation (emotional check-in skipped), then a network retry with the same request id.
                prep = {"request_id": "prep-req-0001", "intention": "Wait for my A+ setup"}
                r1, r2 = await put("prepare", prep), await put("prepare", prep)
                assert r1.status_code == r2.status_code == 200
                s = r2.json()
                assert s["prepare"]["revision"] == 1 and s["prepare"]["data"] == {"intention": "Wait for my A+ setup"}
                assert s["status"] == "partial" and s["activities"]["prepare"]["source"] == "user"
                first_completion = s["activities"]["prepare"]["at"]

                # A correction is a new revision; the first completion time is kept.
                s = (await put("prepare", {"request_id": "prep-req-0002", "emotion": "tired", "expected_revision": 1})).json()
                assert s["prepare"]["revision"] == 2 and s["prepare"]["edited"] is True
                assert s["activities"]["prepare"]["at"] == first_completion
                stale = await put("prepare", {"request_id": "prep-req-0003", "emotion": "calm", "expected_revision": 1})
                assert stale.status_code == 409 and stale.json()["detail"]["code"] == "revision_conflict"

                # Concurrent submissions: each saved once, revisions unique, one completion row.
                outcomes = await asyncio.gather(*[put("prepare", {"request_id": f"prep-par-{i:04d}", "emotion": "focused"}) for i in range(6)])
                assert all(o.status_code == 200 for o in outcomes)
                async with db.begin() as c:
                    revs = (await c.execute(text("SELECT revision FROM discipline_entries WHERE kind='prepare' ORDER BY revision"))).scalars().all()
                    acts = (await c.execute(text("SELECT COUNT(*) FROM discipline_activities WHERE activity='prepare'"))).scalar()
                assert revs == list(range(1, 9)) and acts == 1

                # Plan: account ownership enforced (another user's, inactive, unknown).
                for ref in ("mtapi:8", "FP-901", "FP-OLD", "mtapi:999"):
                    bad = await put("plan", {"request_id": "plan-bad-" + ref.replace(":", ""), "day_type": "trading", "account_ref": ref})
                    assert bad.status_code == 422, ref
                plan = {"request_id": "plan-req-0001", "day_type": "trading", "account_ref": "mtapi:7", "risk_per_trade_pct": 0.5,
                        "daily_stop_value": 1, "daily_stop_unit": "percent", "max_trades": 2, "setups": "London breakout retest"}
                res = await put("plan", plan); assert res.status_code == 200, res.text; s = res.json()
                assert s["plan"]["account_ref"] == "mtapi:7" and s["day_type"] == "trading"
                assert s["plan"]["data"]["max_trades"] == 2 and s["activities"]["plan"]
                # Switching to a rest day keeps the plan step done and clears trading boundaries.
                s = (await put("plan", {"request_id": "plan-req-0002", "day_type": "rest", "max_trades": 5, "account_ref": "mtapi:7"})).json()
                assert s["day_type"] == "rest" and s["plan"]["data"] == {"day_type": "rest"} and s["plan"]["account_ref"] is None
                assert s["plan"]["revision"] == 2 and s["plan"]["first_saved_at"] <= s["plan"]["saved_at"]

                # Learning: the Challenges daily quiz answered (even wrongly) completes the step, no XP moves.
                async with db.begin() as c:
                    xp_before = json.loads(json.dumps((await c.execute(text("SELECT profile FROM challenge_companions WHERE owner_id='101'"))).scalar()))["xp"]
                    await c.execute(text("""UPDATE challenge_companions SET profile = profile || CAST(:p AS jsonb) WHERE owner_id='101'"""),
                                    {"p": json.dumps({"dailyAttempt": {"period": today, "question": "q", "choice": 0, "correct": False, "xp": 0}})})
                s = (await http.get("/discipline/today", headers=alice)).json()
                s2 = (await http.get("/discipline/today", headers=alice)).json()
                assert s["activities"]["learn"]["source"] == "challenges" and s["learning"]["daily_answered"]
                assert s2["activities"]["learn"]["at"] == s["activities"]["learn"]["at"]
                async with db.begin() as c:
                    xp_after = (await c.execute(text("SELECT profile FROM challenge_companions WHERE owner_id='101'"))).scalar()["xp"]
                    learn_rows = (await c.execute(text("SELECT COUNT(*) FROM discipline_activities WHERE activity='learn'"))).scalar()
                assert xp_after == xp_before and learn_rows == 1

                # Reflection completes the routine; a rest day counts.
                assert (await put("reflect", {"request_id": "refl-empty-01"})).status_code == 422
                with caplog.at_level(logging.INFO, logger="talitrade.discipline"):
                    s = (await put("reflect", {"request_id": "refl-req-0001", "followed_plan": "yes", "lesson": "Rest felt like a SECRET-LESSON"})).json()
                assert s["status"] == "complete" and s["consistency"]["current"] == 1
                assert s["consistency"]["history"][-1]["status"] == "complete"
                assert "SECRET-LESSON" not in caplog.text and "Wait for my A+" not in caplog.text
                assert "routine_completed" in caplog.text

                # Optional Guardian review; unknown activities refused.
                s = (await http.post("/discipline/today/activity", headers=alice, json={"date": today, "activity": "guardian_review"})).json()
                assert s["activities"]["guardian_review"] and s["status"] == "complete"
                assert (await http.post("/discipline/today/activity", headers=alice, json={"date": today, "activity": "learn"})).status_code == 422

                # A stale day (form opened before midnight) is refused, not written to today.
                old = await http.put("/discipline/today/reflect", headers=alice, json={"date": "2001-01-01", "request_id": "refl-old-0001", "lesson": "x"})
                assert old.status_code == 409 and old.json()["detail"]["code"] == "day_changed"

                # Isolation: Bob sees none of Alice's routine and cannot reach it.
                b = (await http.get("/discipline/today?tz=UTC", headers=bob)).json()
                assert b["status"] == "not_started" and b["prepare"] is None and b["reflect"] is None
                assert "Wait for my A+" not in json.dumps(b) and "SECRET-LESSON" not in json.dumps(b)
                assert (await put("prepare", {"request_id": "prep-bob-001", "owner_id": "101", "user_id": "101"}, headers=bob)).status_code == 200
                async with db.begin() as c:
                    owners = (await c.execute(text("SELECT user_id, COUNT(*) FROM discipline_days GROUP BY user_id ORDER BY user_id"))).all()
                assert [o[0] for o in owners] == ["101", "202"]

                # Rollout off: routes disappear, saved data stays.
                monkeypatch.setenv(discipline.ENV_FLAG, "off")
                assert (await http.get("/discipline/today", headers=alice)).status_code == 404
                async with db.begin() as c:
                    assert (await c.execute(text("SELECT COUNT(*) FROM discipline_entries"))).scalar() > 0
                monkeypatch.setenv(discipline.ENV_FLAG, "all")
                assert (await http.get("/discipline/today", headers=alice)).json()["status"] == "complete"

                # Deleting a user removes their routine (and only theirs).
                async with db.begin() as c:
                    await c.execute(text("DELETE FROM users WHERE telegram_user_id='101'"))
                    left = (await c.execute(text("SELECT DISTINCT user_id FROM discipline_days"))).scalars().all()
                    orphans = (await c.execute(text("SELECT COUNT(*) FROM discipline_entries e LEFT JOIN discipline_days d ON d.id=e.day_id WHERE d.id IS NULL"))).scalar()
                assert left == ["202"] and orphans == 0
        finally:
            await _drop(admin, db, schema)

    asyncio.run(scenario())


def test_day_boundaries_and_timezone_changes(monkeypatch):
    url = _pg_url()

    async def scenario():
        admin, db, schema = await _schema(url)
        uid = "101"
        try:
            async def state(now, tz=None):
                async with db.begin() as c:
                    return await discipline.today_state(c, uid, tz, now)

            async def save(kind, now, d, rid, **body):
                model = {"prepare": discipline.PrepareIn, "plan": discipline.PlanIn, "reflect": discipline.ReflectIn}[kind]
                async with db.begin() as c:
                    return await discipline.save_entry(c, uid, kind, model(date=d, request_id=rid, **body), now)

            async def complete(now, d, tag, day_type="trading"):
                await save("prepare", now, d, f"prep-{tag}-xx")
                await save("plan", now, d, f"plan-{tag}-xx", day_type=day_type)
                async with db.begin() as c:
                    await c.execute(text("""UPDATE challenge_companions SET profile = profile || CAST(:p AS jsonb) WHERE owner_id=:u"""),
                                    {"u": uid, "p": json.dumps({"dailyAttempt": {"period": d, "question": "q", "choice": 1, "correct": True, "xp": 20}})})
                return await save("reflect", now, d, f"refl-{tag}-xx", followed_plan="yes")

            # Day 1 in New York (the browser zone is adopted the first time).
            t1 = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)                  # 10:00 New York
            s = await state(t1, "America/New_York")
            assert s["date"] == "2026-12-01" and s["timezone"] == "America/New_York"
            s = await complete(t1, "2026-12-01", "d1")
            assert s["status"] == "complete" and s["consistency"]["current"] == 1

            # 23:59 vs 00:01 local: a check-in carrying the old date after midnight is refused...
            late = datetime(2026, 12, 2, 5, 1, tzinfo=timezone.utc)                  # 00:01 New York, Dec 2
            with pytest.raises(HTTPException) as e:
                await save("prepare", late, "2026-12-01", "prep-late-xxx", emotion="tired")
            assert e.value.status_code == 409
            # ...while a reflection for that day lands on that day (grace), never on the new one.
            s = await save("reflect", late, "2026-12-01", "refl-late-xxx", lesson="late")
            assert s["date"] == "2026-12-02" and s["reflect"] is None and s["previous_day"]["reflect"]["revision"] == 2
            s = await state(late)
            assert s["date"] == "2026-12-02" and s["status"] == "not_started"
            assert s["consistency"]["current"] == 1                                 # today still open

            # Travel: a different zone within the week is ignored (no extra day by switching zones).
            s = await state(datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc), "Pacific/Kiritimati")   # UTC+14 = Dec 3 there
            assert s["timezone"] == "America/New_York" and s["date"] == "2026-12-02"
            await complete(datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc), "2026-12-02", "d2", day_type="rest")

            # A week later the zone may change; moving east skips ahead, it never re-opens a date.
            t3 = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
            s = await state(t3, "Pacific/Kiritimati")
            assert s["timezone"] == "Pacific/Kiritimati" and s["date"] == "2026-12-10"
            await complete(t3, "2026-12-10", "d3")

            # A further week on, moving far west would make "today" Dec 16 local while Dec 17 is recorded?
            # Simulate: record Dec 17 (east), then the zone changes west where it is still Dec 16.
            t4 = datetime(2026, 12, 16, 11, 0, tzinfo=timezone.utc)                  # Dec 17 01:00 in Kiritimati
            s = await state(t4)
            assert s["date"] == "2026-12-17"
            async with db.begin() as c:
                await c.execute(text("""UPDATE challenge_companions SET profile = profile || CAST(:p AS jsonb) WHERE owner_id=:u"""),
                                {"u": uid, "p": json.dumps({"tzChangedAt": "2026-12-01T00:00:00+00:00"})})
            s = await state(t4, "Pacific/Pago_Pago")                                 # UTC-11: still Dec 16 there
            assert s["timezone"] == "Pacific/Pago_Pago" and s["date"] == "2026-12-17"   # periods only move forward

            async with db.begin() as c:
                dates = (await c.execute(text("SELECT local_date, timezone FROM discipline_days WHERE user_id=:u ORDER BY local_date"), {"u": uid})).all()
            assert [d.isoformat() for d, _ in dates] == ["2026-12-01", "2026-12-02", "2026-12-10", "2026-12-17"]
            assert dict((d.isoformat(), tz) for d, tz in dates)["2026-12-01"] == "America/New_York"   # reproducible history

            # Consistency: Dec 1 + Dec 2 (rest) is the longest run; the gap is neutral; nothing was backfilled.
            c = s["consistency"]
            assert c["longest"] == 2 and c["completed_days"] == 3 and c["current"] == 0
            states = {h["date"]: h["state"] for h in c["history"]}
            assert states["2026-12-02"] == "rest_complete" and states["2026-12-05"] == "no_routine"
            assert states["2026-11-30"] == "before_start"
        finally:
            await _drop(admin, db, schema)

    asyncio.run(scenario())


def test_concurrent_first_visit_creates_one_day(monkeypatch):
    url = _pg_url()

    async def scenario():
        admin, db, schema = await _schema(url)
        try:
            now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)

            async def visit():
                async with db.begin() as c:
                    return await discipline.today_state(c, "202", "Europe/London", now)
            results = await asyncio.gather(*[visit() for _ in range(8)])
            assert {r["date"] for r in results} == {"2026-12-03"}
            async with db.begin() as c:
                assert (await c.execute(text("SELECT COUNT(*) FROM discipline_days WHERE user_id='202'"))).scalar() == 1
        finally:
            await _drop(admin, db, schema)

    asyncio.run(scenario())


def test_late_reflection_grace_for_the_previous_day_only(monkeypatch):
    url = _pg_url()

    async def scenario():
        admin, db, schema = await _schema(url)
        uid = "101"
        try:
            async def state(now, tz=None):
                async with db.begin() as c:
                    return await discipline.today_state(c, uid, tz, now)

            async def save(kind, now, d, rid, **body):
                model = {"prepare": discipline.PrepareIn, "plan": discipline.PlanIn, "reflect": discipline.ReflectIn}[kind]
                async with db.begin() as c:
                    return await discipline.save_entry(c, uid, kind, model(date=d, request_id=rid, **body), now)

            day1 = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)               # 10:00 New York, Dec 1
            await state(day1, "America/New_York")
            await save("prepare", day1, "2026-12-01", "prep-late-01")
            await save("plan", day1, "2026-12-01", "plan-late-01", day_type="trading", max_trades=2)
            async with db.begin() as c:
                await c.execute(text("""UPDATE challenge_companions SET profile = profile || CAST(:p AS jsonb) WHERE owner_id=:u"""),
                                {"u": uid, "p": json.dumps({"dailyAttempt": {"period": "2026-12-01", "question": "q", "choice": 0, "correct": False, "xp": 0}})})
            s = await state(day1)
            assert s["status"] == "partial" and s["activities"]["learn"]

            # 00:30 the next morning: yesterday's reflection is still open, clearly as yesterday's.
            next_morning = datetime(2026, 12, 2, 5, 30, tzinfo=timezone.utc)
            s = await state(next_morning)
            assert s["date"] == "2026-12-02" and s["status"] == "not_started"
            prev = s["previous_day"]
            assert prev["date"] == "2026-12-01" and prev["reflect"] is None and prev["status"] == "partial"
            assert prev["reflect_open_until"] == "2026-12-02"

            # Nothing but the reflection is accepted for yesterday (no late plan or check-in).
            for kind, body in (("prepare", {}), ("plan", {"day_type": "rest"})):
                with pytest.raises(HTTPException) as e:
                    await save(kind, next_morning, "2026-12-01", f"{kind}-late-02", **body)
                assert e.value.status_code == 409 and e.value.detail["code"] == "day_changed"

            s = await save("reflect", next_morning, "2026-12-01", "refl-late-01", followed_plan="yes", lesson="Stopped after two trades")
            assert s["date"] == "2026-12-02"                                         # still today's view
            assert s["status"] == "not_started"                                     # nothing moved into the new day
            prev = s["previous_day"]
            assert prev["reflected_late"] is True and prev["status"] == "complete"
            assert prev["reflect"]["saved_at"].startswith("2026-12-02T05:30")       # the real submission time
            assert s["consistency"]["current"] == 1 and s["consistency"]["history"][-2]["status"] == "complete"
            # Retried request: applied once.
            s = await save("reflect", next_morning, "2026-12-01", "refl-late-01", followed_plan="yes")
            assert s["previous_day"]["reflect"]["revision"] == 1

            async with db.begin() as c:
                src = (await c.execute(text("""SELECT a.source FROM discipline_activities a JOIN discipline_days d ON d.id=a.day_id
                    WHERE d.local_date='2026-12-01' AND a.activity='reflect'"""))).scalar()
                plan_revs = (await c.execute(text("""SELECT COUNT(*) FROM discipline_entries e JOIN discipline_days d ON d.id=e.day_id
                    WHERE d.local_date='2026-12-01' AND e.kind='plan'"""))).scalar()
                dec2 = (await c.execute(text("""SELECT COUNT(*) FROM discipline_entries e JOIN discipline_days d ON d.id=e.day_id
                    WHERE d.local_date='2026-12-02'"""))).scalar()
            assert src == "user_late" and plan_revs == 1 and dec2 == 0

            # The grace ends with the following day: two days later yesterday-but-one is read-only.
            later = datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc)
            with pytest.raises(HTTPException) as e:
                await save("reflect", later, "2026-12-01", "refl-late-03", lesson="too late")
            assert e.value.status_code == 409
            # Dec 2 was only opened (no step done), so it offers no late reflection and cannot be created by one.
            s = await state(later)
            assert s["previous_day"] is None
            with pytest.raises(HTTPException):
                await save("reflect", later, "2026-12-02", "refl-late-04", lesson="x")
            # A day the trader never opened is never created by a late reflection.
            async with db.begin() as c:
                await c.execute(text("DELETE FROM discipline_days WHERE local_date='2026-12-02'"))
            with pytest.raises(HTTPException):
                await save("reflect", later, "2026-12-02", "refl-late-05", lesson="x")
            async with db.begin() as c:
                assert (await c.execute(text("SELECT COUNT(*) FROM discipline_days WHERE local_date='2026-12-02'"))).scalar() == 0
        finally:
            await _drop(admin, db, schema)

    asyncio.run(scenario())

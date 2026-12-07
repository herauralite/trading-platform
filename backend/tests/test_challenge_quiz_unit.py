"""Server-authoritative quiz rules and the trader's learning day (no database)."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app.services import challenge_companion as c

UTC = timezone.utc


def state():
    return {"xp": 0, "shuffleCount": 0, "skin": "moss", "turtle": {}}


def action(kind, value, quiz):
    return c.Action(kind=kind, revision=0, value=str(value), question=quiz["item"][0], period=quiz["period"])


def test_public_payload_never_contains_the_answer_before_answering():
    quizzes = c.periods(datetime(2026, 12, 2).date())
    pub = c.public_quizzes(quizzes, state())
    for kind in ("daily", "weekly"):
        assert len(pub[kind]["item"]) == 3 and "result" not in pub[kind]
        answer, why = quizzes[kind]["item"][3], quizzes[kind]["item"][4]
        assert why not in json.dumps(pub)


def test_wrong_answer_reveals_feedback_pays_nothing_and_locks_the_period():
    day = datetime(2026, 12, 2).date()
    quizzes = c.periods(day)
    s = state()
    right = quizzes["daily"]["item"][3]
    c.apply(s, action("daily", (right + 1) % 3, quizzes["daily"]), quizzes, day)
    assert s["xp"] == 0
    res = c.public_quizzes(quizzes, s)["daily"]["result"]
    assert res == {"choice": (right + 1) % 3, "correct": False, "answer": right, "why": quizzes["daily"]["item"][4], "xp": 0}
    with pytest.raises(HTTPException) as err:
        c.apply(s, action("daily", right, quizzes["daily"]), quizzes, day)
    assert err.value.status_code == 409 and s["xp"] == 0


def test_correct_answer_pays_once_and_the_three_day_bonus_once():
    s = state()
    start = datetime(2026, 11, 30).date()  # Monday
    for i in range(4):
        day = start + timedelta(days=i)
        q = c.periods(day)
        c.apply(s, action("daily", q["daily"]["item"][3], q["daily"]), q, day)
        with pytest.raises(HTTPException):
            c.apply(s, action("daily", q["daily"]["item"][3], q["daily"]), q, day)
    assert s["xp"] == 4 * 20 + 75


def test_legacy_completion_still_counts_as_answered():
    day = datetime(2026, 12, 2).date()
    q = c.periods(day)
    s = {**state(), "daily": q["daily"]["period"], "dailyQuestion": q["daily"]["item"][0], "dailyReward": 20}
    assert c.public_quizzes(q, s)["daily"]["result"]["correct"] is True
    with pytest.raises(HTTPException):
        c.apply(s, action("daily", q["daily"]["item"][3], q["daily"]), q, day)


@pytest.mark.parametrize("tz,expected", [
    ("UTC", "2026-01-16"),
    # 00:30 UTC on 16 Jan is still 15 Jan in Los Angeles (standard time, UTC-8)...
    ("America/Los_Angeles", "2026-01-15"),
    ("Asia/Tokyo", "2026-01-16"),
    (None, "2026-01-16"),          # documented fallback: UTC
    ("Not/AZone", "2026-01-16"),
])
def test_learning_day_follows_the_trader_time_zone(tz, expected):
    assert c.learning_day(datetime(2026, 1, 16, 0, 30, tzinfo=UTC), tz).isoformat() == expected


def test_pacific_day_no_longer_flips_at_4pm():
    # 16:30 Pacific standard time = 00:30 UTC next day: the learning day must not change yet.
    before = datetime(2026, 1, 15, 23, 59, tzinfo=UTC)
    after = datetime(2026, 1, 16, 0, 30, tzinfo=UTC)
    assert c.learning_day(before, "America/Los_Angeles") == c.learning_day(after, "America/Los_Angeles")
    # ...and across the DST change it still splits at local midnight (PDT, UTC-7).
    assert c.learning_day(datetime(2026, 7, 1, 6, 59, tzinfo=UTC), "America/Los_Angeles").isoformat() == "2026-06-30"
    assert c.learning_day(datetime(2026, 7, 1, 7, 0, tzinfo=UTC), "America/Los_Angeles").isoformat() == "2026-07-01"


def test_time_zone_is_adopted_once_and_changes_at_most_weekly():
    now = datetime(2026, 12, 2, 12, tzinfo=UTC)
    s = state()
    c.adopt_timezone(s, "America/Los_Angeles", now)
    assert s["tz"] == "America/Los_Angeles"
    c.adopt_timezone(s, "Pacific/Kiritimati", now + timedelta(days=1))
    assert s["tz"] == "America/Los_Angeles"  # too soon
    c.adopt_timezone(s, "../../etc/passwd", now + timedelta(days=30))
    assert s["tz"] == "America/Los_Angeles"  # invalid
    c.adopt_timezone(s, "Europe/London", now + timedelta(days=8))
    assert s["tz"] == "Europe/London"


def test_a_time_zone_change_cannot_pay_the_same_day_twice():
    s = state()
    day = datetime(2026, 12, 2).date()
    q = c.periods(day)
    c.apply(s, action("daily", q["daily"]["item"][3], q["daily"]), q, day)
    # Same calendar date reached again through a different zone: same period, refused.
    with pytest.raises(HTTPException):
        c.apply(s, action("daily", q["daily"]["item"][3], q["daily"]), q, day)
    assert s["xp"] == 20


def test_question_bank_is_well_formed_and_practical():
    for kind in ("daily", "weekly"):
        ids = [q[0] for q in c.BANK[kind]]
        assert len(ids) == len(set(ids))
        for qid, prompt, choices, answer, why in c.BANK[kind]:
            assert prompt and why and len(choices) == 3 and answer in (0, 1, 2)
    daily = {q[0] for q in c.BANK["daily"]}
    assert {"daily-room", "balance-equity", "floating-loss", "static-floor", "trailing-floor", "reset-boundary",
            "risk-percent", "overtrading", "revenge"} <= daily
    assert not {"candle", "inside-bar"} & daily  # low-value chart trivia removed
    # No firm-specific rule is asserted as fact: firm names do not appear in the bank.
    assert "fundingpips" not in json.dumps(c.BANK).lower()


def test_moving_the_time_zone_ahead_then_back_cannot_reopen_an_answered_day():
    """Answer 2 Dec, move the zone ahead and answer 3 Dec early, then (a week later in the scenario,
    when a change is allowed again) move back so the learning day is 2 Dec again: it stays answered."""
    s = state()
    d2, d3 = datetime(2026, 12, 2).date(), datetime(2026, 12, 3).date()
    for day in (d2, d3):
        q = c.periods(day)
        c.apply(s, action("daily", q["daily"]["item"][3], q["daily"]), q, day)
    assert s["xp"] == 40
    back = c.periods(d2)
    assert c.public_quizzes(back, s)["daily"]["result"] == {"completed": True}
    with pytest.raises(HTTPException) as err:
        c.apply(s, action("daily", back["daily"]["item"][3], back["daily"]), back, d2)
    assert err.value.status_code == 409 and s["xp"] == 40


def test_moving_back_across_a_monday_cannot_reopen_an_answered_week():
    s = state()
    mon, sun = datetime(2026, 12, 7).date(), datetime(2026, 12, 6).date()
    q = c.periods(sun)
    c.apply(s, action("weekly", q["weekly"]["item"][3], q["weekly"]), q, sun)      # week of 30 Nov
    q = c.periods(mon)
    c.apply(s, action("weekly", q["weekly"]["item"][3], q["weekly"]), q, mon)      # week of 7 Dec
    back = c.periods(sun)
    with pytest.raises(HTTPException):
        c.apply(s, action("weekly", back["weekly"]["item"][3], back["weekly"]), back, sun)
    assert s["xp"] == 120

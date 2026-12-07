"""Firm-day reset instants across daylight-saving transitions and UTC date boundaries (pure functions).

2026 transitions: US spring forward 8 Mar, fall back 1 Nov; EU spring forward 29 Mar, fall back 25 Oct.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.services.matchtrader_api import progress as pg

UTC = timezone.utc
NY = ZoneInfo("America/New_York")
ATHENS = ZoneInfo("Europe/Athens")


def utc(*a):
    return datetime(*a, tzinfo=UTC)


@pytest.mark.parametrize("now,expected_last,expected_next", [
    # Standard time: 17:00 New York = 22:00 UTC.
    (utc(2026, 1, 15, 12), utc(2026, 1, 14, 22), utc(2026, 1, 15, 22)),
    # Daylight time: 17:00 New York = 21:00 UTC.
    (utc(2026, 7, 15, 12), utc(2026, 7, 14, 21), utc(2026, 7, 15, 21)),
    # Spring-forward day (8 Mar): the reset before is in standard time, the one after in daylight time.
    (utc(2026, 3, 8, 12), utc(2026, 3, 7, 22), utc(2026, 3, 8, 21)),
    # Fall-back day (1 Nov): reverse.
    (utc(2026, 11, 1, 12), utc(2026, 10, 31, 21), utc(2026, 11, 1, 22)),
    # Exactly at the reset instant counts as the new day.
    (utc(2026, 1, 15, 22), utc(2026, 1, 15, 22), utc(2026, 1, 16, 22)),
    # One second before it is still the previous day.
    (utc(2026, 1, 15, 21, 59, 59), utc(2026, 1, 14, 22), utc(2026, 1, 15, 22)),
])
def test_new_york_1700_reset_across_dst(now, expected_last, expected_next):
    assert pg.last_reset(now, NY, "17:00") == (expected_last, expected_next)


@pytest.mark.parametrize("now,expected_last", [
    # Winter (UTC+2): 00:00 Athens = 22:00 UTC the previous UTC date.
    (utc(2026, 1, 15, 23), utc(2026, 1, 15, 22)),
    # Summer (UTC+3): 00:00 Athens = 21:00 UTC.
    (utc(2026, 7, 15, 21, 30), utc(2026, 7, 15, 21)),
    # The UTC date and the firm date differ for the two hours after the reset.
    (utc(2026, 1, 15, 22, 30), utc(2026, 1, 15, 22)),
])
def test_athens_midnight_reset_crosses_the_utc_date(now, expected_last):
    last, nxt = pg.last_reset(now, ATHENS, "00:00")
    assert last == expected_last
    assert last.astimezone(ATHENS).hour == 0 and nxt.astimezone(ATHENS).hour == 0


def test_dst_firm_days_have_their_true_length():
    # The trading day that contains the US spring-forward is 23 hours long; the fall-back day is 25.
    last, nxt = pg.last_reset(utc(2026, 3, 8, 12), NY, "17:00")
    assert nxt - last == timedelta(hours=23)
    last, nxt = pg.last_reset(utc(2026, 11, 1, 12), NY, "17:00")
    assert nxt - last == timedelta(hours=25)


def test_a_reset_inside_the_skipped_hour_is_not_lost():
    # 02:30 does not exist on 8 Mar in New York; the reset still happens once that day (no double, no gap).
    last, nxt = pg.last_reset(utc(2026, 3, 8, 12), NY, "02:30")
    assert last.date() == datetime(2026, 3, 8).date() and nxt > last
    assert timedelta(hours=22) <= nxt - last <= timedelta(hours=25)


def test_firm_day_label_for_evening_and_midnight_resets():
    assert pg.firm_day(utc(2026, 1, 14, 22), NY).isoformat() == "2026-01-15"       # 17:00 NY opens tomorrow
    assert pg.firm_day(utc(2026, 1, 14, 22), ATHENS).isoformat() == "2026-01-15"   # 00:00 Athens opens today


@pytest.mark.parametrize("day,uncertain", [
    (utc(2026, 3, 1, 12), False),    # both in winter time
    (utc(2026, 3, 12, 12), True),    # US switched, EU not yet
    (utc(2026, 3, 30, 12), False),   # both in summer time
    (utc(2026, 10, 27, 12), True),   # EU switched back, US not yet
    (utc(2026, 11, 3, 12), False),   # both in winter time
])
def test_fundingpips_candidate_conventions_disagree_only_in_switch_windows(day, uncertain):
    instants = {pg.last_reset(day, pg.zone(z), h)[0] for h, z in pg.FUNDINGPIPS_RESET_CANDIDATES}
    assert (len(instants) > 1) is uncertain


def test_unknown_or_hostile_zone_names_are_rejected():
    assert pg.zone(None) is None and pg.zone("") is None
    assert pg.zone("Not/AZone") is None and pg.zone("../../etc/passwd") is None and pg.zone("x" * 65) is None

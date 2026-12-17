import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from app import main


@pytest.mark.parametrize("age,available", [(None, False), (86401, False), (30, True)])
def test_feed_availability(monkeypatch, age, available):
    now = datetime.now(timezone.utc)
    fetched = None if age is None else now - timedelta(seconds=age)
    monkeypatch.setattr(main, "news_last_fetch", fetched)
    monkeypatch.setattr(main, "fetch_news_calendar", AsyncMock(return_value=[]))
    data = asyncio.run(main.get_news())
    assert data["available"] is available
    assert data["events"] == []
    assert data["firm_restrictions_verified"] is False


@pytest.mark.parametrize("day,expected", [("2026-03-01", "08:30 AM ET"), ("2026-11-10", "08:30 AM ET"),
                                          ("2026-07-01", "09:30 AM ET")])
def test_calendar_uses_new_york_timezone(monkeypatch, day, expected):
    instant = datetime.fromisoformat(day + "T13:30:00+00:00")

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant

    events = [{"country": "USD", "title": "Synthetic release", "date": instant.isoformat(), "impact": "High"}]
    monkeypatch.setattr(main, "datetime", Clock)
    monkeypatch.setattr(main, "news_last_fetch", instant)
    monkeypatch.setattr(main, "fetch_news_calendar", AsyncMock(return_value=events))
    data = asyncio.run(main.get_news())
    assert data["events"][0]["time_et"] == expected
    assert data["firm_restrictions_verified"] is False

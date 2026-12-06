"""The economic calendar must say "unavailable", never "no events", when the feed has not been read."""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import httpx

from app import main


def _get(path="/extension/news"):
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
            return await client.get(path)
    return asyncio.run(run())


def test_never_fetched_is_unavailable_not_empty(monkeypatch):
    monkeypatch.setattr(main, "news_last_fetch", None)
    monkeypatch.setattr(main, "fetch_news_calendar", AsyncMock(return_value=[]))
    response = _get()
    assert response.status_code == 503
    assert response.json()["detail"] == "Economic calendar unavailable"


def test_a_calendar_older_than_a_day_is_unavailable(monkeypatch):
    monkeypatch.setattr(main, "news_last_fetch", datetime.now(timezone.utc) - timedelta(hours=25))
    monkeypatch.setattr(main, "fetch_news_calendar", AsyncMock(return_value=[]))
    assert _get().status_code == 503


def test_a_fresh_empty_calendar_means_no_events(monkeypatch):
    monkeypatch.setattr(main, "news_last_fetch", datetime.now(timezone.utc) - timedelta(minutes=5))
    monkeypatch.setattr(main, "fetch_news_calendar", AsyncMock(return_value=[]))
    response = _get()
    assert response.status_code == 200 and response.json() == {"events": []}


def test_a_day_old_cache_is_refetched(monkeypatch):
    # timedelta.seconds ignores days: a cache 1 day and 10 minutes old used to count as 10 minutes old.
    stale = [{"title": "old"}]
    monkeypatch.setattr(main, "news_cache", stale)
    monkeypatch.setattr(main, "news_last_fetch", datetime.now(timezone.utc) - timedelta(days=1, minutes=10))

    class Response:
        status_code = 200
        def json(self):
            return [{"title": "fresh"}]

    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *exc): return False
        async def get(self, *a, **k): return Response()

    monkeypatch.setattr(main.httpx, "AsyncClient", Client)
    assert asyncio.run(main.fetch_news_calendar()) == [{"title": "fresh"}]

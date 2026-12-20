"""Isolated web login and notification contract checks."""
import asyncio
import hashlib
import hmac
import logging
import time
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app import main
from app.services import guardian_alerts as guardian


def test_widget_expiry_one_time_use_and_private_logs(monkeypatch, caplog):
    token = "test-only-telegram-key"
    now = int(time.time())
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", token)
    saves = AsyncMock()
    monkeypatch.setattr(main, "db_upsert_user", saves)
    monkeypatch.setattr(main, "db_get_user_accounts", AsyncMock(return_value=[]))
    monkeypatch.setattr(main, "hydrate_fundingpips_canonical_state", AsyncMock())
    claims = AsyncMock(side_effect=[True, False])
    monkeypatch.setattr(main.telegram_webapp_auth, "claim_digest", claims)
    caplog.set_level(logging.INFO)

    def login(ts):
        fields = {"id": 900000127, "username": "private_fixture", "auth_date": ts}
        raw = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
        signature = hmac.new(hashlib.sha256(token.encode()).digest(), raw.encode(), hashlib.sha256).hexdigest()
        return main.TelegramAuthData(**fields, hash=signature)

    for stamp in (now - 620, now + 120):
        assert asyncio.run(main.telegram_login(login(stamp))).status_code == 401
    claims.assert_not_awaited()
    fresh = login(now)
    assert asyncio.run(main.telegram_login(fresh))["ok"]
    assert asyncio.run(main.telegram_login(fresh)).status_code == 401
    saves.assert_awaited_once()
    first, second = claims.await_args_list
    assert first == second and first.args[0] != fresh.hash and first.args[1] > now + 599
    assert all(value not in caplog.text for value in (str(fresh.id), fresh.hash, fresh.username, token))


@pytest.mark.parametrize("error", [httpx.ConnectError("private"), httpx.ReadTimeout("private"),
                                    guardian.bot.TelegramApiError("sendMessage", 503), ValueError("private"),
                                    PermissionError("private")])
def test_failed_delivery_does_not_skip_another_notification(monkeypatch, error, caplog):
    send = AsyncMock(side_effect=[error, 9])
    monkeypatch.setattr(guardian, "_send", send)
    assert asyncio.run(guardian._deliver("123", "first")) is None
    assert asyncio.run(guardian._deliver("123", "second")) == 9
    assert send.await_count == 2 and "private" not in caplog.text


def test_failed_probe_does_not_block_profit_checks(monkeypatch):
    stamp = datetime.now(timezone.utc)
    row = dict(probe_at=stamp, snapshot_at=stamp, fast_since=stamp, id=1, generation=2)
    engine = MagicMock()
    engine.connect.return_value.__aenter__.return_value.execute = AsyncMock(return_value=MagicMock())
    engine.connect.return_value.__aenter__.return_value.execute.return_value.mappings.return_value.all.return_value = [row]
    engine.begin.return_value.__aenter__.return_value.scalar = AsyncMock(return_value=stamp)
    monkeypatch.setattr(guardian.bot, "engine", engine)
    monkeypatch.setattr(guardian, "observe_gap", lambda _: None)
    monkeypatch.setattr(guardian, "_send", AsyncMock(side_effect=httpx.ConnectError("offline")))
    monkeypatch.setattr(guardian, "_profit", AsyncMock())
    asyncio.run(guardian.monitor_open("123"))
    guardian._profit.assert_awaited_once_with("123", row)
    guardian._send.assert_awaited_once()


@pytest.mark.parametrize("result", [None, True, {"chat": None}, {"chat": []}])
def test_bad_telegram_acknowledgment_is_isolated(monkeypatch, result):
    monkeypatch.setattr(guardian, "owner", lambda: "123")
    api = AsyncMock(side_effect=[result, {"chat": {"id": 123, "type": "private"}}])
    monkeypatch.setattr(guardian.bot, "api", api)
    assert asyncio.run(guardian._deliver("123", "first")) is None
    assert isinstance(asyncio.run(guardian._deliver("123", "second")), int)
    assert api.await_count == 2

"""Offline Telegram transport checks. All events and addresses are synthetic."""
from decimal import Decimal
from io import BytesIO
import json
from types import SimpleNamespace

from PIL import Image
import pytest

from app.services.guardian_advisory_card import Advisory
from app.services.guardian_cards import send


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,details,metric", [
    ("cooldown", {"losses": 2}, "−$150.00"),
    ("personal_cap", {"cap_cents": 20000}, "−$150.00"),
    ("recovery_giveback", {"given_back": "60", "recovery": "120"}, "$60.00"),
    ("recovery_giveback", {"given_back": "30", "recovery": "60"}, "$30.00"),
    ("rapid_reversal", {}, "Within 90s"),
])
async def test_advisory_transport(kind, details, metric):
    calls = []

    async def api(client, method, **kwargs):
        calls.append((method, kwargs))

    event = SimpleNamespace(kind=kind, details=details)
    card = Advisory("Guardian\nAdvisory & estimate", [event], "1234", Decimal("-150"),
                    "22:00:00 UTC", test=True)
    assert card.metric == metric
    await send(SimpleNamespace(api=api), None, 42, card)
    (method, payload), = calls
    assert method == "sendPhoto"
    with Image.open(BytesIO(payload["files"]["photo"][1])) as image:
        assert image.size == (1080, 600)
        image.verify()
    data = payload["data"]
    assert "TEST ONLY" in data["caption"] and "&amp;" in data["caption"]
    assert json.loads(data["reply_markup"]) == {"inline_keyboard": [[{
        "text": "Open Guardian", "url": "https://talitrade.com/founder-beta#guardian-review"
    }]]}


@pytest.mark.asyncio
async def test_delivery_uncertainty_and_fallback(monkeypatch):
    calls = []

    async def api(client, method, **kwargs):
        calls.append(method)
        assert kwargs["data"]["reply_markup"] == card.markup
        if method == "sendPhoto":
            raise TimeoutError

    bot = SimpleNamespace(api=api, TelegramApiError=ValueError)
    card = Advisory("Guardian\nReversal and cap", [
        SimpleNamespace(kind="rapid_reversal", details={}),
        SimpleNamespace(kind="personal_cap", details={"cap_cents": 20000}),
    ], "1234", Decimal("-200"), "22:00:00 UTC")
    assert card.kind == "personal_cap" and "TEST ONLY" not in card.caption
    with pytest.raises(TimeoutError):
        await send(bot, None, 42, card)
    assert calls == ["sendPhoto"]
    monkeypatch.setattr(card, "image", lambda: 1 / 0)
    await send(bot, None, 42, card)
    assert calls == ["sendPhoto", "sendMessage"]

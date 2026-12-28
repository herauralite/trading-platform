import asyncio
import json
from decimal import Decimal
from datetime import datetime, timezone
from io import BytesIO

import pytest
from PIL import Image

from app.services import guardian_cards as cards, guardian_shadow as shadow


def proposal(mark):
    row = dict(side="BUY", symbol="US30", open_price=Decimal("42000"),
               sl_price=Decimal("41900.00"), current_price=Decimal(mark),
               volume=Decimal(1), trailing_distance=None)
    return shadow.propose(row, {})[1]


def notice(*marks):
    return cards.ShadowNotice([proposal(mark) for mark in marks], "1234",
                              datetime.now(timezone.utc))


@pytest.mark.parametrize("marks", [(42100,), (42150,), (42100,42150)])
def test_simulated_images(marks):
    item = notice(*marks)
    assert "SIMULATION" in item and "No trade changed" in item
    for line, mark in zip(item.lines, marks):
        assert line.actual == "41,900"
        assert line.trail == (mark == 42150)
        assert line.proposed == ("42,100" if line.trail else "42,000")
    with Image.open(BytesIO(cards.render(item))) as png:
        assert png.size == (1080, 540 * len(marks))
        png.verify()


@pytest.mark.parametrize("reject", [False, True])
def test_button_and_media_fallback(reject):
    calls = []
    class Bot:
        class TelegramApiError(Exception):
            error_code = 400

        async def api(self, client, method, data, **kwargs):
            calls.append(method)
            assert json.loads(data["reply_markup"])["inline_keyboard"] == [[{
                "text": "Open Guardian", "url": "https://www.talitrade.com/founder-beta#guardian-review"
            }]]
            if method == "sendPhoto":
                assert "caption" not in data
                if reject:
                    raise self.TelegramApiError()
            else:
                assert "SIMULATION" in data["text"] and "42000" in data["text"]
    asyncio.run(cards.send(Bot(), None, "test", notice(42100), shadow.SHADOW_BUTTON))
    assert calls == (["sendPhoto", "sendMessage"] if reject else ["sendPhoto"])

"""Synthetic private notifications. Never contact a chat or trading provider."""
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from app.services import community_bot as bot, guardian_cards as cards, telegram_limits as limits

NOW = datetime(2026, 12, 22, 16, tzinfo=timezone.utc)


def report(used=1350):
    row = dict(id="daily_loss", stale=False, measurable=True, counted_from="sod_higher",
               measured_on="equity", equity_at=NOW.isoformat(), alert_eligible=False,
               reference=dict(kind="dashboard", source="entered_threshold", status="confirmed_manual",
                              amount="50000.00", at=NOW.isoformat()),
               expires_at="2026-12-22T20:00:00Z", dashboard_day="2026-12-22",
               limit="1500.00", floor="48500.00", used=str(used), remaining=str(1500-used),
               status=limits.progress._status_limit(Decimal(used), Decimal(1500))[0])
    return dict(connection_id=9, setup="saved", server_time=NOW.isoformat(), rows=[row],
                features={"firm_reset":False}, currency="USD")


@pytest.mark.parametrize("used,level", [(1049,0),(1050,1),(1349,1),(1350,2),(1500,3),(1550,3)])
def test_entered_floor(used,level):
    w = limits.watch(report(used),9,NOW)
    assert w.level == level and w.source == "personal"
    assert w.expires == NOW+timedelta(seconds=60)
    assert "Your floor" in w.notice("…0000","USD")


def test_verified_requires_current_history():
    data=report()
    data["features"]["firm_reset"]=True
    r=data["rows"][0]
    start="2026-12-22T00:00:00Z"
    r.update(reference=dict(status="verified",amount="50000",reset_at=start,reset_uncertain=False,reset_conflict=False),
             alert_eligible=True,reset="00:00",reset_zone="UTC",day_start=start,trades_synced_at=NOW.isoformat())
    w=limits.watch(data,9,NOW)
    assert w.source=="verified" and w.level==2
    r["trades_synced_at"]=start
    assert limits.watch(data,9,NOW) is None


@pytest.mark.parametrize("change", [dict(stale=True),dict(measurable=False),dict(floor="45000"),
    dict(alert_eligible=True),dict(measurement_issue="ledger"),dict(status="within"),
    dict(remaining="42"),dict(expires_at="2026-12-21T20:00:00Z"),dict(equity_at="2026-12-22T16:00:01Z")])
def test_invalid_evidence(change):
    data=report()
    data["rows"][0].update(change)
    assert limits.watch(data,9,NOW) is None


def test_wrong_account_duplicate_and_stale():
    data=report()
    assert limits.watch(data,8,NOW) is None
    assert limits.watch(data,9,NOW+timedelta(seconds=60)) is None
    data["rows"]*=2
    assert limits.watch(data,9,NOW) is None


@pytest.mark.parametrize("kind",cards.STYLES)
def test_card(kind):
    n=cards.Notice(kind,"USD 120.00 left","<INDEX> · …0000",recent_loss=kind=="loss")
    assert Image.open(BytesIO(cards.render(n))).size==(1080,442 if kind in ("test","linked") else 504)
    assert "&lt;INDEX&gt;" in n.caption and n.caption.startswith("<b>")
    assert len(n.caption)<200 and cards.STYLES[kind][2] in str(n).splitlines()[0]


def test_rejection_only_fallback(monkeypatch):
    error=bot.TelegramApiError("sendPhoto",400,400)
    api=AsyncMock(side_effect=[error,{"message_id":1},TimeoutError()])
    monkeypatch.setattr(bot,"api",api)
    n=cards.Notice("stop","3 losses","INDEX")
    assert asyncio.run(cards.send(bot,None,"51",n,"buttons"))=={"message_id":1}
    assert [call.args[1] for call in api.call_args_list]==["sendPhoto","sendMessage"]
    assert api.call_args.kwargs["data"]["reply_markup"]=="buttons"
    with pytest.raises(TimeoutError):
        asyncio.run(cards.send(bot,None,"51",n))
    assert api.await_count==3


def test_extension_cannot_inject_alert_copy(monkeypatch):
    api=AsyncMock()
    monkeypatch.setattr(bot,"api",api)
    from unittest.mock import MagicMock
    monkeypatch.setenv(limits.FLAG,"71")
    monkeypatch.setattr(limits,"connector_allowed",AsyncMock(return_value=True))
    monkeypatch.setattr(bot,"claim_once",AsyncMock(return_value=True))
    engine=MagicMock()
    engine.connect.return_value.__aenter__.return_value.scalar=AsyncMock(return_value=NOW)
    monkeypatch.setattr(bot,"engine",engine)
    alert=dict(type="overall_loss",level="critical",message="arbitrary text")
    asyncio.run(limits._extension_warning("71","123456789",dict(alert,level="recovered")))
    assert not api.called
    async def run():
        await limits.extension_warning("71","123456789",alert)
        await asyncio.gather(*limits._pending)
    asyncio.run(run())
    caption=api.call_args.kwargs["data"]["caption"]
    assert "STOP TRADING" in caption and "Overall loss" in caption and "…6789" in caption
    assert "arbitrary" not in caption and "123456789" not in caption


def test_extension_loss_without_verified_time_is_neutral():
    n=cards.Notice("loss","Net -33.00","TEST","Extension close. No orders blocked.")
    assert n.kind=="closed" and "TAKE A BREAK" not in n.caption
    assert cards.Notice("loss","Net -33.00","TEST",recent_loss=True).kind=="loss"


def test_floor_versions_and_image_time():
    w=limits.watch(report(),9,NOW)
    assert w.notice("…0000","USD").stamp=="16:00 UTC"
    changed=report()
    changed["rows"][0].update(floor="49470",limit="1530",used="1377",remaining="153")
    changed["rows"][0]["reference"]["amount"]="51000"
    assert w.prefix(9)!=limits.watch(changed,9,NOW).prefix(9)

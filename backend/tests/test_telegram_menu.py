"""Synthetic webhook tests only. No Telegram, database, or broker connection."""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from app import main
from app.services import bot_reports, community_bot as bot, guardian_alerts, guardian_review, telegram_menu as menu


_alerts_enabled = menu.alerts_enabled
_guardian_enabled = menu.guardian_enabled
_subscribe = bot.subscribe


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "unit")
    monkeypatch.setattr(main, "TELEGRAM_BOT_USERNAME", "TaliTradeBot")
    monkeypatch.setattr(main, "db_upsert_user", AsyncMock())
    monkeypatch.setattr(bot, "api", AsyncMock(return_value=True))
    monkeypatch.setattr(bot, "accounts", AsyncMock(return_value="Linked"))
    monkeypatch.setattr(bot, "subscribe", AsyncMock())
    monkeypatch.setattr(menu, "alerts_enabled", AsyncMock(return_value=False))
    monkeypatch.setattr(menu, "guardian_enabled", AsyncMock(return_value=False))
    monkeypatch.setattr(bot_reports, "api_report", AsyncMock(return_value="Private report"))
    monkeypatch.setenv(guardian_alerts.discipline.ENV_FLAG, "1234")
    monkeypatch.setattr(guardian_alerts, "command", AsyncMock(return_value="Pilot status"))


def tap(data):
    return {"id": "tap", "message": {"message_id": 7, "chat": {"type": "private", "id": 1234},
            "from": {"is_bot": True, "username": "TaliTradeBot"}},
            "from": {"id": 1234, "is_bot": False}, "data": data}


def webhook(update, secret=True):
    class Request:
        headers = {"X-Telegram-Bot-Api-Secret-Token": bot.webhook_secret("unit")} if secret else {}

        async def json(self):
            return update

    return asyncio.run(main.telegram_webhook(Request()))


def command(text):
    return webhook({"message": {"chat": {"type": "private", "id": 1234},
                                "from": {"id": 1234}, "message_id": 6, "text": text}})


def buttons(reply):
    return [b for row in reply["reply_markup"]["inline_keyboard"] for b in row]


def keys(reply):
    return [b["text"] for row in reply["reply_markup"]["keyboard"] for b in row]


@pytest.mark.parametrize("text", ["/start", "/help", "/menu@TaliTradeBot", "menu", "Menu"])
def test_home(text):
    reply = command(text)
    kb = reply["reply_markup"]
    assert [len(row) for row in kb["keyboard"]] == [3, 2, 1]
    assert keys(reply) == ["🗂️ Accounts", "📈 Reports", "🛎️ Alerts", "🛡️ Guardian", "🧭 Guide", "🔷 Open TaliTrade"]
    assert kb["keyboard"][-1][0]["style"] == "primary"
    assert kb["is_persistent"] and kb["resize_keyboard"] and not kb["one_time_keyboard"]
    assert "inline_keyboard" not in kb
    assert "/" not in reply["text"]
    assert main.db_upsert_user.await_count == int(text == "/start")
    bot.subscribe.assert_not_awaited()


@pytest.mark.parametrize("key", sorted(menu.ACTIONS))
def test_all_buttons(key, monkeypatch):
    from app.services import bot_releases
    monkeypatch.setattr(bot_releases, "published", AsyncMock(return_value=[]))
    monkeypatch.setattr(main, "upcoming_news", AsyncMock(return_value="Calendar"))
    reply = webhook({"callback_query": tap("menu:" + key)})
    assert reply["chat_id"] == "1234"
    assert reply["method"] == ("editMessageText" if key in menu.VIEWS else "sendMessage")
    assert bot.api.await_args_list[0].args[1] == "answerCallbackQuery"
    assert bot.api.await_args_list[0].kwargs["data"] == {"callback_query_id": "tap"}
    if key == "accounts":
        bot.accounts.assert_awaited_once_with("1234")
    if key in menu.REPORTS and key != "news":
        bot_reports.api_report.assert_awaited_once_with("1234", key)
    if key != "back":
        assert buttons(reply)[-1]["callback_data"] == "menu:back"
    for button in buttons(reply):
        if "callback_data" in button:
            assert button["callback_data"] in {"menu:" + k for k in menu.ACTIONS}
    if key == "guardian":
        guardian_alerts.command.assert_awaited_once_with("1234", "/guardian_status", 7)
    else:
        guardian_alerts.command.assert_not_awaited()
    bot.subscribe.assert_not_awaited()


@pytest.mark.parametrize("case", ["other", "bot", "group", "inline", "foreign", "forward", "expired", "write", "extra"])
def test_refused_taps_never_read_or_change_accounts(case):
    q = tap("menu:accounts")
    if case == "other":
        q["from"]["id"] = 9876
    elif case == "bot":
        q["from"]["is_bot"] = True
    elif case == "group":
        q["message"]["chat"]["type"] = "group"
    elif case == "inline":
        q["inline_message_id"] = "inline"
    elif case == "foreign":
        q["message"]["from"]["username"] = "Elsewhere"
    elif case == "forward":
        q["message"]["forward_origin"] = {}
    elif case == "expired":
        q["message"]["date"] = 0
    elif case == "write":
        q["data"] = "menu:guardian_on"
    else:
        q["data"] += ":9876"
    assert webhook({"callback_query": q})["method"] == "answerCallbackQuery"
    bot.api.assert_not_awaited()
    bot.accounts.assert_not_awaited()
    bot.subscribe.assert_not_awaited()
    guardian_alerts.command.assert_not_awaited()


def test_webhook_auth_and_existing_review(monkeypatch):
    q = tap("gr:review:old")
    monkeypatch.setattr(guardian_review, "callback", AsyncMock(return_value={"ok": True}))
    with pytest.raises(main.HTTPException) as exc:
        webhook({"callback_query": q}, False)
    assert exc.value.status_code == 403
    assert webhook({"callback_query": q})["method"] == "answerCallbackQuery"
    guardian_review.callback.assert_awaited_once_with(q)
    guardian_review.callback.return_value = {"method": "answerCallbackQuery", "text": "Already reviewed"}
    assert webhook({"callback_query": q}) == guardian_review.callback.return_value


def test_guardian_status_and_explicit_stop(monkeypatch):
    monkeypatch.setattr(guardian_alerts, "owner", lambda: "1234")
    assert webhook({"callback_query": tap("menu:guardian")})["text"] == "Pilot status"
    guardian_alerts.command.assert_awaited_once_with("1234", "/guardian_status", 7)
    command("/stop")
    guardian_alerts.command.assert_awaited_with("1234", "/stop", 6)
    bot.subscribe.assert_awaited_once_with("1234", False, message_id=6)


@pytest.mark.parametrize("owner", ["", "9999", "1234,9999", "true"])
def test_all_chats_get_keyboard_but_no_founder_access(monkeypatch, owner):
    monkeypatch.setenv(guardian_alerts.discipline.ENV_FLAG, owner)
    assert keys(command("menu")) == keys(command("/help")) == keys(command("/start"))
    assert "reply_markup" in command("/status")
    assert buttons(press("dashboard")) == [{"url": "https://www.talitrade.com/app",
                                            "style": "primary", "text": "Open Dashboard ↗"}]
    assert webhook({"callback_query": tap("menu:accounts")})["method"] == "answerCallbackQuery"
    bot.accounts.assert_not_awaited()
    assert bot.api.await_count == 1 and bot.api.await_args.args[1] == "sendPhoto"
    for key in ("checkins", "guardian_on", "guardian_off"):
        assert press(key) == {"ok": True}
    guardian_alerts.command.assert_not_awaited()
    bot.subscribe.assert_not_awaited()


@pytest.mark.parametrize("command_text", ["/stop\tnow", "/stop\nnow", "/stop@TaliTradeBot all"])
def test_founder_stop(command_text):
    command(command_text)
    guardian_alerts.command.assert_awaited_once_with("1234", "/stop", 6)
    bot.subscribe.assert_awaited_once_with("1234", False, message_id=6)


@pytest.mark.parametrize("action", ["/guardian_off", "/guardian_slow"])
def test_qualified_opt_out(action):
    command(action + "@TaliTradeBot now")
    guardian_alerts.command.assert_awaited_once_with("1234", action, 6)


@pytest.mark.parametrize("action", ["/alerts off", "/alerts@TaliTradeBot\tno", "/guardian_on no",
                                    "/guardian_test no", "/stop@otherbot"])
def test_no_unintended_consent_or_send(action):
    command(action)
    guardian_alerts.command.assert_not_awaited()
    bot.subscribe.assert_not_awaited()


@pytest.mark.parametrize("current", ["commands", "default", "web_app", "unknown"])
def test_only_a_confirmed_founder_tap_can_replace_the_native_button(current):
    command("menu")
    bot.api.assert_not_awaited()
    bot.api.side_effect = [True, {"type": current}, True]
    webhook({"callback_query": tap("menu:reports")})
    calls = bot.api.await_args_list
    assert calls[0].args[1] == "answerCallbackQuery" and calls[1].args[1] == "getChatMenuButton"
    assert calls[1].kwargs["data"] == {"chat_id": "1234"}
    if current in {"commands", "default"}:
        assert calls[2].args[1] == "setChatMenuButton"
        data = calls[2].kwargs["data"]
        assert data["chat_id"] == "1234" and json.loads(data["menu_button"]) == menu.DASHBOARD
    else:
        assert len(calls) == 2


@pytest.mark.parametrize("stage", [0, 1, 2])
def test_callback_and_shortcut_outage_keep_navigation(stage):
    import httpx
    bot.api.side_effect = [True, {"type": "commands"}][:stage] + [httpx.ConnectError("offline")]
    reply = webhook({"callback_query": tap("menu:reports")})
    assert reply["method"] == "editMessageText" and buttons(reply)[-1]["callback_data"] == "menu:back"
    assert bot.api.await_count == stage + 1
    assert "reply_markup" in command("menu")


def press(key):
    return command(menu.LABELS[key])


def test_keyboard_navigation_and_signed_launch():
    assert press("accounts")["text"].endswith("Linked")
    bot.accounts.assert_awaited_once_with("1234")
    assert keys(press("back")) == keys(command("menu"))
    assert keys(press("help")) == [menu.LABELS[k] for k in ("dashboard", "accounts", "guardian", "reports", "alerts", "channel", "hide", "back")]
    assert bot.CHANNEL in press("channel")["text"]
    assert press("hide")["reply_markup"] == {"remove_keyboard": True}
    assert len(keys(command("menu"))) == 6
    assert buttons(press("dashboard")) == [{"text": "Open Dashboard ↗", "style": "primary",
                                          "web_app": {"url": "https://www.talitrade.com/app"}}]
    assert not any("web_app" in b for row in command("menu")["reply_markup"]["keyboard"] for b in row)


def test_real_report_routes(monkeypatch):
    from app.services import bot_releases
    monkeypatch.setattr(bot_releases, "published", AsyncMock(return_value=[]))
    monkeypatch.setattr(main, "upcoming_news", AsyncMock(return_value="Calendar"))
    panel = press("reports")
    assert set(keys(panel)) == {menu.LABELS[k] for k in (*set(menu.REPORTS).difference({"summary"}), "review", "back")}
    for key in menu.REPORTS:
        reply = command("📈 Recap") if key == "summary" else press(key)
        assert keys(reply) == keys(panel)
        if key == "news":
            assert reply["text"].endswith("Calendar")
        else:
            bot_reports.api_report.assert_awaited_with("1234", key)
            assert reply["text"].endswith("Private report")
    bot.subscribe.assert_not_awaited()


def test_alerts_are_explicit_and_separate():
    assert menu.LABELS["alerts_on"] in keys(press("alerts"))
    bot.subscribe.assert_not_awaited()
    menu.alerts_enabled.return_value = True
    assert menu.LABELS["alerts_off"] in keys(press("alerts_on"))
    bot.subscribe.assert_awaited_once_with("1234", True, message_id=6)
    menu.alerts_enabled.return_value = False
    assert menu.LABELS["alerts_on"] in keys(press("alerts_off"))
    bot.subscribe.assert_awaited_with("1234", False, message_id=6)
    assert bot.subscribe.await_count == 2
    guardian_alerts.command.assert_not_awaited()


def test_guardian_keyboard():
    assert menu.LABELS["guardian_on"] in keys(press("checkins"))
    guardian_alerts.command.assert_awaited_once_with("1234", "/guardian_status", 6)
    menu.guardian_enabled.return_value = True
    assert menu.LABELS["guardian_off"] in keys(press("guardian_on"))
    guardian_alerts.command.assert_awaited_with("1234", "/guardian_on", 6)
    menu.guardian_enabled.return_value = False
    assert menu.LABELS["guardian_on"] in keys(press("guardian_off"))
    guardian_alerts.command.assert_awaited_with("1234", "/guardian_off", 6)
    bot.subscribe.assert_not_awaited()


@pytest.mark.parametrize("field", ["forward_origin", "via_bot", "group", "bot", "business_connection_id", "sender_chat", "forward_date", "mismatch", "trailing"])
def test_no_keyboard_actions_outside_original_private_message(field):
    for label in menu.LABELS.values():
        m = {"from": {"id": 1234, "is_bot": False}, "chat": {"type": "private", "id": 1234},
             "message_id": 6, "text": label}
        if field == "group":
            m["chat"]["type"] = "group"
        elif field == "bot":
            m["from"]["is_bot"] = True
        elif field == "mismatch":
            m["from"]["id"] = 777
        elif field == "trailing":
            m["text"] += " no"
        else:
            m[field] = {}
        assert webhook({"message": m}) == {"ok": True}
    bot.subscribe.assert_not_awaited()
    bot.accounts.assert_not_awaited()
    bot_reports.api_report.assert_not_awaited()
    guardian_alerts.command.assert_not_awaited()


def test_recovery_keyboard_never_resends_or_exposes_exception():
    bot.accounts.side_effect = RuntimeError("do not publish these details")
    result = press("accounts")
    assert "Could not verify" in result["text"] and "publish" not in result["text"]
    assert keys(result) == keys(command("menu"))
    bot.accounts.assert_awaited_once()


def test_keyboard_preferences_in_isolated_database(monkeypatch):
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy import text

    async def scenario():
        db = create_async_engine("sqlite+aiosqlite:///:memory:")
        monkeypatch.setattr(bot, "engine", db)
        monkeypatch.setattr(menu, "alerts_enabled", _alerts_enabled)
        monkeypatch.setattr(menu, "guardian_enabled", _guardian_enabled)
        monkeypatch.setattr(bot, "subscribe", _subscribe)
        try:
            async with db.begin() as conn:
                await conn.execute(text("CREATE TABLE telegram_alert_preferences (user_id TEXT PRIMARY KEY)"))
                await conn.execute(text("CREATE TABLE telegram_alert_receipts (user_id TEXT,event_key TEXT,PRIMARY KEY(user_id,event_key))"))
                await conn.execute(text("CREATE TABLE telegram_guardian_pilot (user_id TEXT PRIMARY KEY,enabled_since TEXT)"))
                await conn.execute(text("INSERT INTO telegram_guardian_pilot VALUES ('1234','2026-01-01')"))
                await conn.execute(text("INSERT INTO telegram_alert_preferences VALUES ('9876')"))
            assert not await menu.alerts_enabled("1234")
            assert await menu.guardian_enabled("1234")
            await menu.settings("1234", "alerts_on", 11)
            assert await menu.alerts_enabled("1234")
            await menu.settings("1234", "alerts_off", 12)
            await menu.settings("1234", "alerts_on", 11)
            await menu.settings("1234", "alerts_on", 10)  # unseen delayed enable
            assert not await menu.alerts_enabled("1234")
            assert await menu.guardian_enabled("1234")
            assert await menu.alerts_enabled("9876")
            assert await bot.subscribe("1234", True, message_id=13)
            assert not await bot.subscribe("1234", False, message_id=12)
            assert await menu.alerts_enabled("1234")
        finally:
            await db.dispose()

    asyncio.run(scenario())


def ordinary(label, number=23):
    return webhook({"message": {"from": {"id": 777, "is_bot": False}, "chat": {"type": "private", "id": 777},
                                "message_id": number, "text": label}})


def test_welcome_card_and_fallback():
    bot.api.return_value = {"message_id": 9}
    assert ordinary("/start") == {"ok": True}
    call = bot.api.await_args
    assert call.args[1] == "sendPhoto" and call.kwargs["data"]["chat_id"] == "777"
    assert call.kwargs["files"]["photo"][1].startswith(b"\x89PNG")
    assert json.loads(call.kwargs["data"]["reply_markup"]) == menu.reply_keyboard()
    bot.api.side_effect = RuntimeError("private")
    assert keys(ordinary("/start")) == keys(ordinary("menu"))
    bot.subscribe.assert_not_awaited()


def test_ordinary_consent_and_previous_keyboard():
    ordinary("💼 Accounts")
    bot.accounts.assert_awaited_once_with("777")
    ordinary("🔔 Alerts")
    ordinary("/alerts@TaliTradeBot\toff")
    ordinary(menu.LABELS["alerts_on"], 0)
    bot.subscribe.assert_not_awaited()
    ordinary(menu.LABELS["alerts_on"])
    bot.subscribe.assert_awaited_once_with("777", True, message_id=23)
    ordinary("/stop@TaliTradeBot\nnow", 24)
    bot.subscribe.assert_awaited_with("777", False, message_id=24)
    guardian_alerts.command.assert_not_awaited()


def test_review_pages_and_pilot_gate(monkeypatch):
    from app.services import tris_review
    read = AsyncMock(return_value=("Private check", True))
    monkeypatch.setattr(tris_review, "review", read)
    for name, title in (("review", "Day review"), ("guardian", "Guardian")):
        first = ordinary(menu.LABELS[name])
        assert "Private check" in first["text"] and first["chat_id"] == "777"
        assert menu.LABELS["checkins"] not in keys(first)
        assert f"› {title} · 2" in keys(first)
        assert f"‹ {title} · 1" in keys(ordinary(f"› {title} · 2"))
        read.assert_awaited_with("777", name, 2)
        assert menu.route(f"› {title} · 20000") == (None, 1)
    assert menu.LABELS["checkins"] in keys(press("guardian"))
    bot.subscribe.assert_not_awaited()
    guardian_alerts.command.assert_not_awaited()


@pytest.mark.parametrize("owner", ["1234", ""])
def test_current_dashboard_and_paper_guide(monkeypatch, owner):
    from app.services import tris_review
    monkeypatch.setenv(guardian_alerts.discipline.ENV_FLAG, owner)
    monkeypatch.setattr(tris_review, "review", AsyncMock(return_value=("Read only", False)))
    launch = buttons(press("dashboard"))[0]
    assert launch.get("web_app", launch)["url"] == "https://www.talitrade.com/app"
    assert ("web_app" in launch) == bool(owner)
    for view in ("help", "guardian"):
        reply = press(view)
        assert "Guardian Pro" in reply["text"] and "paper replay" in reply["text"]
        assert menu.LABELS["back"] in keys(reply)
    assert keys(press("back")) == keys(command("menu"))
    bot.subscribe.assert_not_awaited()
    guardian_alerts.command.assert_not_awaited()


@pytest.mark.parametrize("url,replace", [("https://www.talitrade.com/founder-beta", True),
                                         ("https://www.talitrade.com/custom", False)])
def test_only_the_previous_talitrade_shortcut_is_migrated(url, replace):
    bot.api.side_effect = [True, {"type": "web_app", "text": "Dashboard", "web_app": {"url": url}}, True]
    webhook({"callback_query": tap("menu:reports")})
    assert bot.api.await_count == (3 if replace else 2)
    if replace:
        call = bot.api.await_args
        assert call.args[1] == "setChatMenuButton"
        assert call.kwargs["data"]["chat_id"] == "1234"
        assert json.loads(call.kwargs["data"]["menu_button"])["web_app"]["url"] == "https://www.talitrade.com/app"



def test_account_blocks_use_telegram_utf16_offsets():
    message = menu.message("1234", "TaliTrade · Accounts\n\n🟢 Test · ••0001\nEquity: 12.50 USD\n◷  12:00 UTC")
    raw = message["text"].encode("utf-16-le")
    spans = [(item["type"], raw[item["offset"]*2:(item["offset"]+item["length"])*2].decode("utf-16-le"))
             for item in message["entities"]]
    assert spans == [("bold", "TaliTrade · Accounts"), ("bold", "🟢 Test · ••0001"),
                     ("code", "Equity: 12.50 USD"), ("italic", "◷  12:00 UTC")]
    assert "Never paste" in menu.GUIDE


def test_pause_drill_private_reply_never_rearms_account(monkeypatch):
    from types import SimpleNamespace
    from app.services import guardian_pause_drill as drill
    clock = [1000.5]
    monkeypatch.setattr(drill, "time", SimpleNamespace(time=lambda: clock[0]))
    monkeypatch.setattr(drill, "_pending", None)
    monkeypatch.setattr(drill.shadow, "session", lambda: ("9999", 950))
    monkeypatch.setattr(guardian_alerts, "rearm", AsyncMock(return_value="normal rearm"))
    base = {"chat": {"type": "private", "id": 1234}, "from": {"id": 1234},
            "message_id": 20, "date": 1000, "text": "/guardian_pause_test"}
    assert webhook({"message": dict(base, chat={"type": "group", "id": 1234})}) == {"ok": True}
    assert drill._pending is None
    alert = webhook({"message": base})
    assert alert["method"] == "sendMessage" and "TEST ONLY" in alert["text"]
    clock[0] += 2
    request = dict(base, message_id=22, date=1002, text="/guardian_rearm")
    assert "No change" in webhook({"message": request})["text"]
    request["reply_to_message"] = {"from": {"is_bot": True}, "message_id": 21, "text": alert["text"]}
    assert "Simulated 110" in webhook({"message": request})["text"]
    assert "No matching" in webhook({"message": request})["text"]
    guardian_alerts.rearm.assert_not_awaited()
    command("/guardian_rearm")
    guardian_alerts.rearm.assert_awaited_once()

"""Synthetic webhook tests only. No Telegram, database, or broker connection."""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from app import main
from app.services import bot_reports, community_bot as bot, guardian_alerts, guardian_review, telegram_menu as menu


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "unit")
    monkeypatch.setattr(main, "TELEGRAM_BOT_USERNAME", "TaliTradeBot")
    monkeypatch.setattr(main, "db_upsert_user", AsyncMock())
    monkeypatch.setattr(bot, "api", AsyncMock(return_value=True))
    monkeypatch.setattr(bot, "accounts", AsyncMock(return_value="Linked"))
    monkeypatch.setattr(bot, "subscribe", AsyncMock())
    monkeypatch.setattr(bot_reports, "api_report", AsyncMock(return_value="Private report"))
    monkeypatch.setattr(guardian_alerts, "owner", lambda: "9999")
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


@pytest.mark.parametrize("text", ["/start", "/help", "/menu@TaliTradeBot"])
def test_home(text):
    reply = command(text)
    assert [b["text"] for b in buttons(reply)] == ["Dashboard", "Accounts", "Reports", "Alerts", "Guardian", "Help"]
    assert buttons(reply)[0]["url"] == "https://www.talitrade.com/app"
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
    assert bot.api.await_args.args[1] == "answerCallbackQuery"
    assert bot.api.await_args.kwargs["data"] == {"callback_query_id": "tap"}
    if key == "accounts":
        bot.accounts.assert_awaited_once_with("1234")
    if key in menu.REPORTS and key != "news":
        bot_reports.api_report.assert_awaited_once_with("1234", key)
    if key != "back":
        assert buttons(reply)[-1]["callback_data"] == "menu:back"
    for button in buttons(reply):
        if "callback_data" in button:
            assert button["callback_data"] in {"menu:" + k for k in menu.ACTIONS}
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
    bot.subscribe.assert_awaited_once_with("1234", False)


def test_only_owned_private_lists_retired(monkeypatch):
    old = [{"command": k, "description": v} for k, v in bot_reports.COMMANDS.items()]
    lists = {"": old, "en": old}
    deleted = []

    async def api(client, method, *, data):
        scope, lang = json.loads(data["scope"])["type"], data["language_code"]
        if method == "getMyCommands":
            return old if scope == "default" else lists[lang]
        assert method == "deleteMyCommands" and scope == "all_private_chats"
        deleted.append(lang)
        lists[lang] = []

    monkeypatch.setattr(bot, "api", api)
    asyncio.run(bot.retire_private_commands(None))
    lists["en"] = [{"command": "custom"}]
    asyncio.run(bot.retire_private_commands(None))
    assert deleted == ["", "en"] and lists["en"] == [{"command": "custom"}]


@pytest.mark.parametrize("existing", [None, [], ["message", "channel_post"], ["message", "callback_query"], "error"])
def test_webhook_preserves_existing_updates(existing, monkeypatch):
    from types import SimpleNamespace
    import httpx
    post = AsyncMock(return_value=SimpleNamespace(is_success=True, status_code=200))
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    if existing == "error":
        bot.api.side_effect = httpx.ConnectError("offline")
    else:
        bot.api.return_value = {"allowed_updates": existing}
    asyncio.run(main.setup_telegram_webhook())
    bot.api.assert_awaited_once()
    assert bot.api.await_args.args[1] == "getWebhookInfo"
    params = post.await_args.kwargs["json"]
    if existing == ["message", "channel_post"]:
        assert params["allowed_updates"] == ["message", "channel_post", "callback_query"]
    else:
        assert "allowed_updates" not in params

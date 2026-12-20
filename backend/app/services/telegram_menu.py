"""Private Telegram navigation. Callback data names views, never accounts or consent changes."""
import json
import logging

import httpx

from app.services import community_bot

log = logging.getLogger(__name__)
DASHBOARD = {"type": "web_app", "text": "Dashboard", "web_app": {"url": "https://www.talitrade.com/founder-beta"}}
HOME = "Welcome to TaliTrade\nChoose where to go. Send menu any time to reopen these buttons."
REPORTS = {"status": "Status", "today": "Today", "journal": "Journal", "summary": "Daily recap",
           "week": "Week", "payout": "Payout", "news": "News"}
VIEWS = {
    "back": HOME,
    "reports": "Reports\nChoose a view. Reports use linked API accounts first.",
    "help": ("Link an account in Dashboard, then check Accounts or Reports. "
             "For older accounts, send /status legacy or add legacy to a report command. "
             "Send /stop to stop subscribed alerts. Your trading accounts stay connected."),
    "alerts": ("Account and market alerts\nSend /alerts to opt in or /stop to stop subscribed alerts. "
               "Guardian check-ins have a separate opt-in."),
    "guardian": "Guardian check-ins are currently available in the private pilot only.",
}
ACTIONS = set(VIEWS) | set(REPORTS) | {"accounts"}


def button(label, key):
    return {"text": label, "callback_data": "menu:" + key}


def keyboard(view="back"):
    if view == "back":
        rows = [
            [{"text": "Dashboard", "web_app": DASHBOARD["web_app"]}, button("Accounts", "accounts")],
            [button("Reports", "reports"), button("Alerts", "alerts")],
            [button("Guardian", "guardian"), button("Help", "help")],
        ]
    else:
        rows = []
        if view == "reports":
            items = [button(label, key) for key, label in REPORTS.items()]
            rows = [items[i:i + 2] for i in range(0, len(items), 2)]
        elif view == "help":
            rows.append([{"text": "Join the TaliTrade channel", "url": community_bot.CHANNEL}])
        elif view in REPORTS:
            rows.append([button("Reports", "reports")])
        rows.append([button("Back", "back")])
    return {"inline_keyboard": rows}


def private_origin(query, bot_username):
    if not isinstance(query, dict) or not isinstance(query.get("id"), str) or not query["id"]:
        return None
    msg, sender = query.get("message"), query.get("from")
    if not isinstance(msg, dict) or not isinstance(sender, dict) or "inline_message_id" in query:
        return None
    chat, author = msg.get("chat"), msg.get("from")
    if not isinstance(chat, dict) or not isinstance(author, dict):
        return None
    uid, number = sender.get("id"), msg.get("message_id")
    if (type(uid) is not int or uid <= 0 or sender.get("is_bot") is not False
            or chat.get("type") != "private" or type(chat.get("id")) is not int or chat["id"] != uid
            or type(number) is not int or number <= 0 or msg.get("date") == 0
            or author.get("is_bot") is not True or "forward_origin" in msg or "via_bot" in msg
            or str(author.get("username", "")).lower() != bot_username.lstrip("@").lower()):
        return None
    return str(uid), number


def private_tap(query, bot_username):
    origin = private_origin(query, bot_username)
    if origin is None:
        return None
    data = query.get("data")
    if not isinstance(data, str) or not data.startswith("menu:") or data[5:] not in ACTIONS:
        return None
    return (*origin, data[5:])


def unavailable(query):
    if isinstance(query, dict) and isinstance(query.get("id"), str) and query["id"]:
        return {"method": "answerCallbackQuery", "callback_query_id": query["id"],
                "text": "This button is no longer available."}
    return {"ok": True}


async def acknowledge(query_id, uid):
    # The webhook response carries the page. Acknowledge first, before loading reports.
    try:
        async with httpx.AsyncClient(timeout=2) as client:
            await community_bot.api(client, "answerCallbackQuery", data={"callback_query_id": query_id})
    except (httpx.HTTPError, community_bot.TelegramApiError):
        log.warning("Telegram menu acknowledgement unavailable")
        return

    # Only a verified founder tap proves button delivery. Never edit bot-wide
    # command lists, the webhook filter or an existing custom Web App.
    from app.services import guardian_alerts
    if uid != guardian_alerts.owner() or not uid:
        return
    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            current = await community_bot.api(client, "getChatMenuButton", data={"chat_id": uid})
            if isinstance(current, dict) and current.get("type") in {"commands", "default"}:
                await community_bot.api(client, "setChatMenuButton",
                                        data={"chat_id": uid, "menu_button": json.dumps(DASHBOARD)})
    except (httpx.HTTPError, community_bot.TelegramApiError):
        log.warning("Private Telegram dashboard shortcut unavailable")

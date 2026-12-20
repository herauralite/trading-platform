"""Private Telegram navigation. Callback data names views, never accounts or consent changes."""
import json
import logging

import httpx

from app.services import community_bot

log = logging.getLogger(__name__)
DASHBOARD = {"type": "web_app", "text": "Dashboard", "web_app": {"url": "https://www.talitrade.com/founder-beta"}}
HOME = "💠 TaliTrade\nChoose a tool below. Send menu to bring the keyboard back."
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


# Native reply keyboard. Telegram sends the exact label as a normal message.
LABELS = {
    "accounts": "💼 Accounts", "reports": "📊 Reports", "alerts": "🔔 Alerts",
    "guardian": "🛡 Guardian", "help": "💬 Help", "dashboard": "↗ Open TaliTrade",
    "status": "💠 Equity", "today": "☀️ Today", "week": "📅 Week", "journal": "📓 Journal",
    "summary": "📈 Recap", "news": "📰 News", "payout": "💵 Payout",
    "alerts_on": "✅ Enable Alerts", "alerts_off": "🔕 Disable Alerts",
    "guardian_on": "✅ Enable Guardian", "guardian_off": "⏸ Disable Guardian",
    "back": "‹ Main menu", "hide": "⌨ Hide menu", "channel": "📢 Channel",
}
ROUTES = {label: key for key, label in LABELS.items()}
HOME_ROWS = (("accounts", "reports", "alerts"), ("guardian", "help"), ("dashboard",))
REPORT_ROWS = (("status", "today", "week"), ("journal", "summary"), ("news", "payout"), ("back",))
HELP_ROWS = (("channel", "hide"), ("back",))


def reply_keyboard(view="home", *, enabled=None):
    if view == "hide":
        return {"remove_keyboard": True}
    if view == "reports":
        rows = REPORT_ROWS
    elif view == "help":
        rows = HELP_ROWS
    elif view in ("alerts", "guardian"):
        rows = ((view + ("_off" if enabled else "_on"),), ("back",)) if enabled is not None else (("back",),)
    else:
        rows = HOME_ROWS

    def key(action):
        button = {"text": LABELS[action]}
        if action in ("dashboard", "back"):
            button["style"] = "primary"
        elif action.endswith("_on"):
            button["style"] = "success"
        elif action.endswith("_off"):
            button["style"] = "danger"
        return button

    return {"keyboard": [[key(action) for action in row] for row in rows],
            "is_persistent": True, "resize_keyboard": True, "one_time_keyboard": False,
            "input_field_placeholder": "TaliTrade · Choose an action"}


def message(uid, text, view="home", *, enabled=None):
    return {"method": "sendMessage", "chat_id": uid, "text": text[:4050],
            "reply_markup": reply_keyboard(view, enabled=enabled)}


def launch(uid):
    # Reply-keyboard Web Apps receive no signed initData. An inline Web App
    # launch preserves Telegram authentication and leaves the bottom grid in place.
    return {"method": "sendMessage", "chat_id": uid, "text": "TaliTrade · Your trading dashboard",
            "reply_markup": {"inline_keyboard": [[{"web_app": DASHBOARD["web_app"], "style": "primary",
                                                    "text": "Open Dashboard ↗"}]]}}


async def alerts_enabled(uid):
    from sqlalchemy import text
    async with community_bot.engine.connect() as conn:
        return bool(await conn.scalar(text(
            "SELECT EXISTS (SELECT 1 FROM telegram_alert_preferences WHERE user_id=:u)"), {"u": uid}))


async def guardian_enabled(uid):
    from sqlalchemy import text
    async with community_bot.engine.connect() as conn:
        return bool(await conn.scalar(text(
            "SELECT enabled_since IS NOT NULL FROM telegram_guardian_pilot WHERE user_id=:u"), {"u": uid}))


async def settings(uid, action, number):
    """Opening a settings page never opts in. Separate explicit labels control each service."""
    from app.services import guardian_alerts
    if not uid or uid != guardian_alerts.owner() or type(number) is not int or number <= 0:
        return {"ok": True}
    if action in {"alerts", "alerts_on", "alerts_off"}:
        if action != "alerts":
            if action == "alerts_off" or await community_bot.claim_once(uid, f"keyboard-alerts-on:{number}"):
                await community_bot.subscribe(uid, action == "alerts_on")
        enabled = await alerts_enabled(uid)
        return message(uid, "TaliTrade · Alerts " + ("on" if enabled else "off") +
                       "\nAccount and market updates. Guardian is controlled separately.",
                       "alerts", enabled=enabled)
    if action in {"guardian", "guardian_on", "guardian_off"}:
        command = "/guardian_status" if action == "guardian" else "/" + action
        result = await guardian_alerts.command(uid, command, number)
        enabled = await guardian_enabled(uid)
        note = result or "No change."
        if not enabled and command == "/guardian_status":
            note = "Check-ins are off. Enable them for future trading activity."
        return message(uid, "TaliTrade · Guardian\n" + note + "\nAccount and market alerts are separate.",
                       "guardian", enabled=enabled)
    return {"ok": True}

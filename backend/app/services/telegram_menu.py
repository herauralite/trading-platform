"""Private Telegram navigation. Callback data names views, never accounts or consent changes."""
import asyncio
from functools import lru_cache
import re
import json
import logging

import httpx

from app.services import community_bot

log = logging.getLogger(__name__)
DASHBOARD = {"type": "web_app", "text": "Dashboard", "web_app": {"url": "https://www.talitrade.com/app"}}
PRO_GUIDE = "🎯 Practice in Guardian Pro\nHome → Guardian Pro opens a paper replay. Your real positions stay unchanged."
GUIDE = ("TaliTrade · Getting started\n\n"
         "①  Connect your account\nDashboard → Profile → Add account. Link a read-only key in the app. Never paste it here.\n\n"
         "②  Check your sync\nTap Accounts. Match the last four digits and check the equity timestamp.\n\n"
         "③  Review your limits\nTap Guardian before trading. If a limit is unconfirmed, compare it with your firm’s dashboard.\n\n"
         "④  Wrap up the day\nReports → Day review shows your closed trades in UTC.\n\n"
         + PRO_GUIDE + "\n\n/stop mutes alerts · /status legacy checks older accounts.")
HOME = "TaliTrade · Trading desk\nCheck your accounts, review today’s trades or open Guardian.\n\nSend menu anytime to bring the buttons back."
REPORTS = {"status": "Status", "today": "Today", "journal": "Journal", "summary": "Daily recap",
           "week": "Week", "payout": "Payout", "news": "News"}
VIEWS = {
    "back": HOME,
    "reports": "Reports\nChoose a view. Reports use linked API accounts first.",
    "help": ("Open TaliTrade → Profile → Add account. Check Accounts or Reports.\n\n" + PRO_GUIDE + "\n\n"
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
    # command lists, the webhook filter or a user-defined shortcut.
    from app.services import guardian_alerts
    if uid != guardian_alerts.owner() or not uid:
        return
    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            current = await community_bot.api(client, "getChatMenuButton", data={"chat_id": uid})
            old_dashboard = {"type": "web_app", "text": "Dashboard",
                             "web_app": {"url": "https://www.talitrade.com/founder-beta"}}
            if isinstance(current, dict) and (current.get("type") in {"commands", "default"}
                                              or current == old_dashboard):
                await community_bot.api(client, "setChatMenuButton",
                                        data={"chat_id": uid, "menu_button": json.dumps(DASHBOARD)})
    except (httpx.HTTPError, community_bot.TelegramApiError):
        log.warning("Private Telegram dashboard shortcut unavailable")


# Native reply keyboard. Telegram sends the exact label as a normal message.
_PREVIOUS = {
    "accounts": "💼 Accounts", "reports": "📊 Reports", "alerts": "🔔 Alerts",
    "guardian": "🛡 Guardian", "help": "💬 Help", "dashboard": "↗ Open TaliTrade",
    "status": "💠 Equity", "today": "☀️ Today", "week": "📅 Week", "journal": "📓 Journal",
    "summary": "📈 Recap", "news": "📰 News", "payout": "💵 Payout",
    "alerts_on": "✅ Enable Alerts", "alerts_off": "🔕 Disable Alerts",
    "guardian_on": "✅ Enable Guardian", "guardian_off": "⏸ Disable Guardian",
    "back": "‹ Main menu", "hide": "⌨ Hide menu", "channel": "📢 Channel",
}
LABELS = {
    "accounts": "🗂️ Accounts", "reports": "📈 Reports", "alerts": "🛎️ Alerts",
    "guardian": "🛡️ Guardian", "help": "🧭 Guide", "dashboard": "🔷 Open TaliTrade",
    "status": "💳 Equity", "today": "🌤️ Today", "week": "🗓️ 7 days", "journal": "📘 Journal",
    "review": "🔎 Day review", "news": "🌐 News", "payout": "🏦 Payout info",
    "alerts_on": "🔔 Turn alerts on", "alerts_off": "🔕 Turn alerts off",
    "checkins": "⏱️ Check-ins", "guardian_on": "🔔 Enable check-ins", "guardian_off": "🔕 Pause check-ins",
    "back": "‹ Main menu", "hide": "⌨️ Hide menu", "channel": "📡 Channel",
}
ROUTES = {v: k for labels in (_PREVIOUS, LABELS) for k, v in labels.items()}
HOME_ROWS = (("accounts", "reports", "alerts"), ("guardian", "help"), ("dashboard",))
REPORT_ROWS = (("status", "today", "week"), ("journal", "review"), ("news", "payout"), ("back",))
HELP_ROWS = (("dashboard",), ("accounts", "guardian"), ("reports", "alerts"), ("channel", "hide"), ("back",))


def route(label):
    if label in ROUTES:
        return ROUTES[label], 1
    match = re.fullmatch(r"[‹›↻] (Guardian|Day review) · ([1-9][0-9]{0,3})", label)
    if match:
        return ("guardian" if match[1] == "Guardian" else "review"), int(match[2])
    return None, 1


def reply_keyboard(view="home", *, enabled=None, page=1, more=False, pilot=False):
    if view == "hide":
        return {"remove_keyboard": True}
    if view == "reports":
        rows = REPORT_ROWS
    elif view == "help":
        rows = HELP_ROWS
    elif view in ("alerts", "checkins"):
        service = "alerts" if view == "alerts" else "guardian"
        rows = ((service + ("_off" if enabled else "_on"),), ("back",)) if enabled is not None else (("back",),)
    elif view in ("guardian", "review"):
        name = "Guardian" if view == "guardian" else "Day review"
        nav = [f"↻ {name} · {page}"]
        if page > 1:
            nav.insert(0, f"‹ {name} · {page - 1}")
        if more and page < 9999:
            nav.append(f"› {name} · {page + 1}")
        rows = [nav, ("review", "accounts") if view == "guardian" else ("guardian", "reports")]
        if pilot and view == "guardian":
            rows.append(("checkins",))
        rows.append(("back",))
    else:
        rows = HOME_ROWS

    def key(action):
        button = {"text": LABELS.get(action, action)}
        if action in ("dashboard", "back", "review"):
            button["style"] = "primary"
        elif action.endswith("_on"):
            button["style"] = "success"
        elif action.endswith("_off"):
            button["style"] = "danger"
        return button

    return {"keyboard": [[key(action) for action in row] for row in rows],
            "is_persistent": True, "resize_keyboard": True, "one_time_keyboard": False,
            "input_field_placeholder": "TaliTrade · Choose a tool"}


def message(uid, text, view="home", **options):
    if len(text) > 4050:
        text = text[:3980].rpartition("\n")[0] + "\nOpen TaliTrade for the full report."
    header = text.split("\n", 1)[0]
    def units(value):
        return len(value.encode("utf-16-le")) // 2

    entities = [{"type": "bold", "offset": 0, "length": units(header)}]
    offset = 0
    for line in text.split("\n"):
        if offset and line.startswith(("🟢 ", "🟠 ", "⚪ ", "🛡 ", "① ", "② ", "③ ", "④ ", "🎯 ")):
            entities.append({"type": "bold", "offset": offset, "length": units(line)})
        elif line.startswith(("Equity: ", "Last recorded equity: ")):
            entities.append({"type": "code", "offset": offset, "length": units(line)})
        elif line.startswith("◷ "):
            entities.append({"type": "italic", "offset": offset, "length": units(line)})
        offset += units(line) + 1
    return {"method": "sendMessage", "chat_id": uid, "text": text,
            "entities": entities[:90],
            "reply_markup": reply_keyboard(view, **options)}


@lru_cache(maxsize=1)
def _welcome_card():
    from app.services.bot_banner import banner
    return banner("Trading desk", "Welcome to TaliTrade", "Accounts   /   Reports   /   Guardian")


async def welcome(uid):
    # Only in response to Start. The card is static and contains no account data.
    try:
        photo = await asyncio.to_thread(_welcome_card)
        async with httpx.AsyncClient(timeout=3) as client:
            result = await asyncio.wait_for(community_bot.api(client, "sendPhoto",
                data={"chat_id": uid, "caption": HOME.split("\n", 1)[1],
                      "reply_markup": json.dumps(reply_keyboard())},
                files={"photo": ("talitrade.png", photo, "image/png")}), timeout=4)
        if isinstance(result, dict) and result.get("message_id"):
            return {"ok": True}
    except Exception as exc:
        log.warning("Telegram welcome card unavailable (%s)", type(exc).__name__)
    return message(uid, HOME)


def launch(uid, *, founder=False):
    # Signed launch remains restricted to the existing Mini App pilot.
    target = {"web_app": DASHBOARD["web_app"]} if founder else {"url": DASHBOARD["web_app"]["url"]}
    result = message(uid, "TaliTrade · Dashboard\n" + (
        "Open your workspace in Telegram." if founder else
        "Sign in with this Telegram account. If prompted, open the link in your browser."))
    result["reply_markup"] = {"inline_keyboard": [[{**target, "style": "primary", "text": "Open Dashboard ↗"}]]}
    return result


async def alerts_enabled(uid):
    from sqlalchemy import text
    from app.services import telegram_limits as limits
    async with community_bot.engine.connect() as conn:
        if limits.released(uid) and await conn.scalar(text("SELECT to_regclass('trading_accounts') IS NOT NULL")):
            if await conn.scalar(text(f'''SELECT EXISTS(SELECT 1 FROM trading_accounts c
                WHERE c.user_id=:u AND c.is_active AND {limits.CONNECTOR_SUBSCRIBED})'''), {"u":uid}):
                return True
        if limits.released(uid) and await conn.scalar(text("SELECT to_regclass('mtapi_connections') IS NOT NULL")):
            if await conn.scalar(text(f"""SELECT EXISTS(SELECT 1 FROM mtapi_connections c
                WHERE c.user_id=:u AND c.status='active' AND c.disconnected_at IS NULL
                AND {limits.SUBSCRIBED})"""), {"u":uid}):
                return True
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
    if not uid or type(number) is not int or number <= 0:
        return {"ok": True}
    if action in {"alerts", "alerts_on", "alerts_off"}:
        if action != "alerts":
            await community_bot.subscribe(uid, action == "alerts_on", message_id=number)
        enabled = await alerts_enabled(uid)
        return message(uid, "TaliTrade · Alerts " + ("on" if enabled else "off") +
                       "\nAccount updates start on link where available. Turning alerts off also mutes market updates. Your accounts stay linked.",
                       "alerts", enabled=enabled)
    if uid == guardian_alerts.owner() and action in {"checkins", "guardian_on", "guardian_off"}:
        command = "/guardian_status" if action == "checkins" else "/" + action
        result = await guardian_alerts.command(uid, command, number)
        enabled = await guardian_enabled(uid)
        note = result or "No change."
        if command == "/guardian_status":
            if not enabled:
                note = "⚪ Check-ins are off\nEnable them for future trading activity."
            elif (result or "").startswith("Guardian · on\n"):
                note = ("🟢 Check-ins are on\n" +
                        ("Fast monitoring selected." if "\nFast ·" in result else "Standard monitoring selected.") +
                        "\n\nWatch for alerts after a close. Check-ins cannot block trades.\n/guardian_status for timing details.")
            else:
                note = "🟠 Check-ins enabled · Monitoring unavailable\nCheck /guardian_status before relying on alerts."
        return message(uid, "TaliTrade · Guardian\n\n" + note + "\n\nAccount and market alerts are separate.",
                       "checkins", enabled=enabled)
    return {"ok": True}

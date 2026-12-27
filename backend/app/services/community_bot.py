import asyncio
import hashlib
import hmac
import json
import logging
from pathlib import Path
from io import BytesIO
from PIL import Image, ImageChops, ImageStat
import os
from app.services.bot_banner import banner
from app.services.bot_reports import COMMANDS
from app.services.bot_releases import published
from datetime import date, timedelta, timezone

import httpx
from sqlalchemy import text

from app.core.database import engine

log = logging.getLogger(__name__)
# Telegram request URLs contain the bot credential.
logging.getLogger("httpx").setLevel(logging.WARNING)
CHANNEL = "https://t.me/talitrade"
PROFILE_TEXT = "Automated trading alerts and account tools from TaliTrade."
profile_verified = False


def webhook_secret(token):
    return hmac.new(token.encode(), b"talitrade-webhook-v1", hashlib.sha256).hexdigest()


# Bot API error_code values that reject one specific message/chat for good (bot blocked or kicked, user
# deactivated, chat not found, unparsable message). Retrying the same alert cannot succeed. Everything else
# (429 rate limit, 5xx, 401/404 bot misconfiguration, non-JSON replies) may succeed later.
PERMANENT_ERROR_CODES = frozenset({400, 403})


class TelegramApiError(RuntimeError):
    """A non-OK Bot API reply, reduced to structured fields.

    Carries no response text and no URL (the URL contains the bot token), so it is safe to log. The
    message keeps the historical format "Telegram <method> returned <status>"."""

    def __init__(self, method, status_code, error_code=None, retry_after=None):
        super().__init__(f"Telegram {method} returned {status_code}")
        self.method = method
        self.status_code = status_code
        self.error_code = error_code
        self.retry_after = retry_after

    @property
    def permanent(self) -> bool:
        return self.error_code in PERMANENT_ERROR_CODES


class TelegramDeliveryRejected(Exception):
    """deliver(settle_permanent_failures=True): Telegram permanently rejected this alert. The receipt was
    kept, so later attempts for the same key are suppressed instead of failing again."""

    def __init__(self, error: TelegramApiError):
        super().__init__(f"Telegram rejected {error.method} permanently (error_code={error.error_code})")
        self.error_code = error.error_code
        self.status_code = error.status_code


async def api(client, method, *, data=None, files=None):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    res = await client.post(f"https://api.telegram.org/bot{token}/{method}", data=data, files=files)
    try:
        body = res.json()
    except ValueError:
        body = None
    if not res.is_success or not isinstance(body, dict) or not body.get("ok"):
        error_code = retry_after = None
        if isinstance(body, dict):
            error_code = body.get("error_code") if isinstance(body.get("error_code"), int) else None
            params = body.get("parameters") if isinstance(body.get("parameters"), dict) else {}
            retry_after = params.get("retry_after") if isinstance(params.get("retry_after"), int) else None
        raise TelegramApiError(method, res.status_code, error_code, retry_after)
    return body["result"]


async def matches_avatar(client, user_id, target):
    photos = await api(client, "getUserProfilePhotos", data={"user_id":user_id,"limit":1})
    if not photos["photos"]:
        return False
    largest = max(photos["photos"][0], key=lambda p: p["width"])
    file = await api(client, "getFile", data={"file_id":largest["file_id"]})
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    response = await client.get(f"https://api.telegram.org/file/bot{token}/{file['file_path']}")
    response.raise_for_status()
    with Image.open(BytesIO(response.content)) as remote, Image.open(BytesIO(target)) as local:
        def thumbnail(img):
            return img.convert("RGB").resize((64,64), Image.Resampling.LANCZOS)
        difference = ImageChops.difference(thumbnail(remote), thumbnail(local))
        return max(ImageStat.Stat(difference).rms) < 8


async def restore_profile():
    global profile_verified
    async with httpx.AsyncClient(timeout=10) as client:
        me = await api(client, "getMe")
        if me["username"].lower() != "talitradebot":
            return
        for lang in ("", "en"):
            for method, field, value in (
                ("Description", "description", PROFILE_TEXT),
                ("ShortDescription", "short_description", PROFILE_TEXT),
            ):
                args = {"language_code": lang}
                current = await api(client, "getMy" + method, data=args)
                if current[field] != value:
                    await api(client, "setMy" + method, data={**args, field: value})
                    verified = await api(client, "getMy" + method, data=args)
                    if verified[field] != value:
                        raise RuntimeError("Profile verification failed")
        commands = [{"command": name, "description": desc} for name, desc in COMMANDS.items()]
        for language in ("", "en"):
            args = {"language_code": language, "scope": json.dumps({"type":"all_private_chats"})}
            if await api(client, "getMyCommands", data=args) != commands:
                await api(client, "setMyCommands", data={**args, "commands":json.dumps(commands)})
                if await api(client, "getMyCommands", data=args) != commands:
                    raise RuntimeError("Private menu verification failed")
        target = Path(__file__).with_name("midnight-avatar.jpg").read_bytes()
        if not await matches_avatar(client, me["id"], target):
            await api(client, "setMyProfilePhoto",
                      data={"photo":json.dumps({"type":"static","photo":"attach://avatar"})},
                      files={"avatar":("midnight.jpg",target,"image/jpeg")})
            if not await matches_avatar(client, me["id"], target):
                raise RuntimeError("Avatar verification pending")
        profile_verified = True


async def setup():
    from app.services import guardian_alerts
    async with engine.begin() as conn:
        await guardian_alerts.setup(conn)
        from app.services import guardian_review
        if guardian_review.enabled():
            await guardian_review.setup(conn)
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS telegram_alert_preferences (
            user_id TEXT PRIMARY KEY, enabled_since TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS telegram_alert_receipts (
            user_id TEXT NOT NULL, event_key TEXT NOT NULL, PRIMARY KEY(user_id,event_key))"""))


async def subscribe(user_id, enabled, *, message_id=None):
    async with engine.begin() as conn:
        if message_id is not None:
            if type(message_id) is not int or message_id <= 0:
                return False
            # A fixed row locks this chat until commit. Keep the ordering marker
            # even when the subscription itself is deleted. Telegram may deliver
            # messages out of order or concurrently to different workers.
            await conn.execute(text("""
                INSERT INTO telegram_alert_receipts(user_id,event_key)
                VALUES (:u,'alert-pref-lock')
                ON CONFLICT (user_id,event_key) DO UPDATE SET event_key=excluded.event_key
            """), {"u": user_id})
            previous = await conn.scalar(text("""
                SELECT event_key FROM telegram_alert_receipts
                WHERE user_id=:u AND event_key LIKE 'alert-pref-order:%'
            """), {"u": user_id})
            if previous is not None:
                if message_id <= int(previous.split(":", 1)[1]):
                    return False
                await conn.execute(text("""DELETE FROM telegram_alert_receipts
                    WHERE user_id=:u AND event_key=:previous"""), {"u": user_id, "previous": previous})
            await conn.execute(text("""INSERT INTO telegram_alert_receipts(user_id,event_key)
                VALUES (:u,:marker)"""), {"u": user_id, "marker": f"alert-pref-order:{message_id}"})
        if not enabled and message_id is None:
            await conn.execute(text("""INSERT INTO telegram_alert_receipts(user_id,event_key)
                VALUES (:u,'account-muted') ON CONFLICT DO NOTHING"""), {"u": user_id})
        sql = ("INSERT INTO telegram_alert_preferences(user_id) VALUES (:u) ON CONFLICT DO NOTHING"
               if enabled else "DELETE FROM telegram_alert_preferences WHERE user_id=:u")
        await conn.execute(text(sql), {"u": user_id})
        return True


async def claim_once(user_id, key) -> bool:
    """Record (user, key) as delivered; True only for the first caller across all instances.

    At-most-once: use for messages sent outside deliver(), where a missed message is better than a repeat."""
    async with engine.begin() as conn:
        claimed = await conn.scalar(text("""INSERT INTO telegram_alert_receipts(user_id,event_key) VALUES (:u,:key)
            ON CONFLICT DO NOTHING RETURNING 1"""), {"u": str(user_id), "key": key})
    return bool(claimed)


async def deliver(user_id, key, message, photo=None, *, require_subscription=True, parse_mode=None,
                  settle_permanent_failures=False):
    """Send `message` to `user_id`; after one successful send, later attempts for (user_id, key) do nothing.

    The receipt is inserted and the message sent inside ONE transaction:
    * a failed send raises (api() raises on any non-OK Telegram response, httpx raises on transport errors),
      the transaction rolls back and no receipt remains, so the same event can be delivered later;
    * a concurrent attempt for the same key, in any process, blocks on the receipt's primary key until the
      first attempt finishes: after its commit the second inserts nothing and does not send; after its
      rollback the second sends.
    Remaining ambiguity (at-least-once, not exactly-once): if Telegram accepts the message but the response
    is lost (timeout), or the process dies after Telegram accepted it and before the commit, no receipt is
    recorded and a retry sends the message again. The Bot API offers no idempotency key that would let us
    detect that. The transaction stays open for at most the HTTP timeout (8 s).

    require_subscription=True (default) delivers only to users in telegram_alert_preferences.
    settle_permanent_failures=True (opt-in): when Telegram rejects the alert permanently
    (TelegramApiError.permanent), the receipt is COMMITTED instead of rolled back and
    TelegramDeliveryRejected is raised, so replays of that alert are suppressed rather than failing forever.
    Transient failures still roll back and re-raise. With the default (False) every failure rolls back.
    Returns True if this call sent the message, False if it was already settled or not subscribed."""
    rejected = None
    async with engine.begin() as conn:
        if require_subscription:
            claimed = await conn.scalar(text("""INSERT INTO telegram_alert_receipts(user_id,event_key)
                SELECT user_id,:key FROM telegram_alert_preferences WHERE user_id=:u
                ON CONFLICT DO NOTHING RETURNING 1"""), {"u": user_id, "key": key})
        else:
            claimed = await conn.scalar(text("""INSERT INTO telegram_alert_receipts(user_id,event_key)
                VALUES (:u,:key) ON CONFLICT DO NOTHING RETURNING 1"""), {"u": user_id, "key": key})
        if not claimed:
            return False
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                from app.services import guardian_cards as cards
                if isinstance(message,cards.Notice):
                    from app.services import community_bot as bot
                    await cards.send(bot,client,user_id,message)
                elif photo:
                    data = {"chat_id": user_id, "caption": message}
                    if parse_mode:
                        data["parse_mode"] = parse_mode
                    await api(client, "sendPhoto", data=data, files={"photo": ("talitrade.png", photo, "image/png")})
                else:
                    data = {"chat_id": user_id, "text": message}
                    if parse_mode:
                        data["parse_mode"] = parse_mode
                    await api(client, "sendMessage", data=data)
        except TelegramApiError as exc:
            if not (settle_permanent_failures and exc.permanent):
                raise                      # rolls the receipt back: the alert stays retryable
            rejected = exc                 # leave the block normally: the receipt is committed
    if rejected is not None:
        raise TelegramDeliveryRejected(rejected)
    return True


async def alert_image(section, title, detail):
    try:
        return await asyncio.to_thread(banner, section, title, detail)
    except Exception:
        log.warning("Banner unavailable; delivering text")
        return None


async def account_pass(*, losses_only=False):
    from app.services import telegram_limits as limits
    scope = limits.cohort()
    queries = ["""SELECT a.user_id, 'account:' || a.id AS key, 'Connected account: ' ||
        COALESCE(a.display_label,a.broker_name,'Trading account') AS message, NULL::text AS fill_detail
        FROM trading_accounts a JOIN telegram_alert_preferences p ON p.user_id=a.user_id
        WHERE a.is_active AND a.created_at >= p.enabled_since"""]
    async with engine.connect() as conn:
        if await conn.scalar(text("SELECT to_regclass('mtapi_connections') IS NOT NULL")):
            queries.append("""SELECT c.user_id, 'mt:' || c.id AS key, 'Connected Match-Trader account: ' ||
                COALESCE(c.broker_name,'Match-Trader') || ' · ' || right(c.external_login,4) AS message, NULL::text AS fill_detail
                FROM mtapi_connections c JOIN telegram_alert_preferences p ON p.user_id=c.user_id
                WHERE c.disconnected_at IS NULL AND c.created_at>=p.enabled_since""")
            queries.append("""SELECT c.user_id, 'close:' || c.id || ':' || t.uid AS key,
                'Trade closed · ' || t.symbol || ' · Account ending ' || right(c.external_login,4) ||
                COALESCE(' · Net ' || t.net_profit || ' ' || c.account_currency,'') AS message, concat_ws(' · ', 'Closed ' || to_char(t.close_time AT TIME ZONE 'UTC','HH24:MI') || ' UTC',
                    'Entry ' || t.open_price, 'Exit ' || t.close_price) AS fill_detail
                FROM mtapi_closed_positions t JOIN mtapi_connections c ON c.id=t.connection_id
                JOIN telegram_alert_preferences p ON p.user_id=c.user_id
                WHERE c.disconnected_at IS NULL AND t.close_time>=p.enabled_since
                  -- Only closes after THIS connection was linked. A relink creates a new connection row and
                  -- backfills past closes under it (new keys); without this they were all alerted again.
                  AND t.close_time>=c.created_at""")
        if scope and not losses_only:
            queries[0] = f"""SELECT c.user_id,'account:' || c.id AS key,'Account connected' AS message,
                NULL::text AS fill_detail FROM trading_accounts c
                WHERE c.is_active AND (:scope='all' OR c.user_id=:scope)
                  AND EXISTS (SELECT 1 FROM telegram_alert_receipts r WHERE r.user_id=c.user_id
                      AND r.event_key='connector-default:' || c.id)
                  AND {limits.CONNECTOR_SUBSCRIBED}
                UNION ALL """ + queries[0]
        if losses_only and (not scope or len(queries)<3):
            return
        if scope and len(queries)==3:
            # A link default covers this account only. Explicit subscriptions keep
            # their original start time, including after an off/on cycle.
            audience = f"""JOIN LATERAL (
                SELECT COALESCE((SELECT enabled_since FROM telegram_alert_preferences
                                  WHERE user_id=c.user_id),c.created_at) AS enabled_since
                WHERE EXISTS (SELECT 1 FROM telegram_alert_preferences WHERE user_id=c.user_id)
                   OR ((:scope='all' OR c.user_id=:scope) AND c.status='active' AND {limits.SUBSCRIBED})
                ) p ON true"""
            queries[1:] = [sql.replace("JOIN telegram_alert_preferences p ON p.user_id=c.user_id", audience)
                           for sql in queries[1:]]
            if losses_only:
                queries = [queries[2]+""" AND (:scope='all' OR c.user_id=:scope)
                    AND t.net_profit<0 AND t.close_time BETWEEN now()-interval '3 minutes' AND now()"""]
        rows = (await conn.execute(text("SELECT e.* FROM (" + " UNION ALL ".join(queries) +
            ") e WHERE NOT EXISTS (SELECT 1 FROM telegram_alert_receipts r WHERE r.user_id=e.user_id AND r.event_key=e.key) LIMIT 100"), {"scope":scope})).all()
    for uid, key, message, fill_detail in rows:
        try:
            if key.startswith("account:") and limits.released(uid):
                await limits.send_link(uid,key)
                continue
            if key.startswith(("mt:","close:")) and limits.released(uid):
                await limits.send_event(uid, key)
                continue
            parts = message.split(" · ")
            if key.startswith("close:"):
                image = await alert_image("Trade closed", " · ".join(parts[1:2] + parts[3:]), parts[2] if len(parts)>2 else "Trading account")
            else:
                image = await alert_image("Account connected", message.split(": ",1)[-1], "Telegram account alerts")
            await deliver(uid, key, fill_detail if image and fill_detail else message, image)
        except Exception:
            log.warning("Account alert delivery deferred")


async def accounts(user_id):
    async with engine.connect() as conn:
        rows = (await conn.execute(text("""SELECT COALESCE(display_label,broker_name,connector_type)
            FROM trading_accounts WHERE user_id=:u AND is_active ORDER BY id"""), {"u":user_id})).scalars().all()
        if await conn.scalar(text("SELECT to_regclass('mtapi_connections') IS NOT NULL")):
            summaries = await conn.scalar(text("SELECT to_regclass('mtapi_account_summary') IS NOT NULL"))
            query = """SELECT COALESCE(c.broker_name,'Match-Trader') || ' · ••' ||
                CASE WHEN length(c.external_login)>4 THEN right(c.external_login,4) ELSE '' END AS label, c.account_currency AS currency, """
            query += ("s.equity, s.fetched_at, NOW() - s.fetched_at AS age FROM mtapi_connections c "
                      "LEFT JOIN mtapi_account_summary s ON s.connection_id=c.id " if summaries else
                      "NULL AS equity, NULL AS fetched_at, NULL AS age FROM mtapi_connections c ")
            query += "WHERE c.user_id=:u AND c.disconnected_at IS NULL ORDER BY c.id"
            for row in (await conn.execute(text(query), {"u":user_id})).mappings():
                label = row["label"]
                if row["equity"] is None or not row["fetched_at"] or not row["currency"]:
                    rows.append("⚪ " + label + "\nWaiting for the first sync")
                    continue
                fresh = 0 <= row["age"].total_seconds() <= 90
                stamp = row["fetched_at"].astimezone(timezone.utc).strftime("%d %b %H:%M UTC")
                prefix = "Equity" if fresh else "Last recorded equity"
                badge = "🟢" if fresh else "🟠"
                rows.append(f"{badge} {label}\n{prefix}: {row['equity']:,.2f} {row['currency']}\n◷  {stamp}")
    return (f"Your connected accounts · {len(rows)}\n\n" + "\n\n".join(rows)) if rows else "Connect an account on talitrade.com/app using this Telegram login."


async def market_alert(key, title, detail, caption=None, section="Market update"):
    async with engine.connect() as conn:
        users = (await conn.execute(text("SELECT user_id FROM telegram_alert_preferences"))).scalars().all()
    if users:
        photo = await alert_image(section, title, detail)
        for uid in users:
            try:
                await deliver(uid, key, caption or f"{title}\n{detail}", photo)
            except Exception:
                log.warning("Market alert delivery failed")


async def run():
    next_release_check = 0
    next_gold_check = 0
    while True:
        jobs = [account_pass]
        if not profile_verified:
            jobs.append(restore_profile)
        now = asyncio.get_running_loop().time()
        if now >= next_release_check:
            jobs.append(release_pass)
            next_release_check = now + 600
        if now >= next_gold_check:
            jobs.append(gold_pass)
            next_gold_check = now + 3600
        for job in jobs:
            try:
                await job()
            except Exception as exc:
                log.warning("Community bot %s failed (%s)", job.__name__, type(exc).__name__)
        await asyncio.sleep(60)


async def gold_pass():
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get("https://api.nbp.pl/api/cenyzlota/last/2/?format=json")
        response.raise_for_status()
        older, latest = sorted(response.json(), key=lambda row: row["data"])
    if date.fromisoformat(latest["data"]) < date.today() - timedelta(days=1):
        return
    change = (latest["cena"] / older["cena"] - 1) * 100
    if abs(change) >= 1:
        await market_alert("nbp-gold:" + latest["data"], f"Gold fixing {change:+.2f}%",
            f"NBP | {latest['cena']:.2f} PLN/g | {older['data']} to {latest['data']}")


async def release_pass():
    for url, title, period, summary in await published():
        await market_alert("official:" + url, title, period + " · Statistics Canada",
                           summary, "Economic release")

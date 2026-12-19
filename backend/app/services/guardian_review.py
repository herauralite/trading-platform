"""Optional private Guardian pause. No broker reads, trading actions or routine writes."""
import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import time

import httpx
from sqlalchemy import text

from app.services import community_bot as bot, guardian_alerts as alerts
from app.services.matchtrader_api.read_models import account_key, review_fill

FLAG = "TALITRADE_GUARDIAN_REVIEW_ENABLED"
REVIEW = "https://www.talitrade.com/founder-beta#guardian-review"
log = logging.getLogger(__name__)


def enabled():
    return (os.getenv(FLAG, "").lower() in ("true", "rehearsal") and alerts.config.worker_enabled()
            and bool(alerts.owner()))


def live():
    return enabled() and os.getenv(FLAG, "").lower() == "true"


async def setup(conn):
    await conn.execute(text("""CREATE TABLE IF NOT EXISTS telegram_guardian_reviews (
        user_id TEXT NOT NULL, event_key TEXT NOT NULL, token TEXT UNIQUE NOT NULL,
        connection_id BIGINT NOT NULL, generation TEXT NOT NULL, consent TIMESTAMPTZ NOT NULL,
        offered TIMESTAMPTZ NOT NULL DEFAULT now(), due TIMESTAMPTZ, finished BOOLEAN NOT NULL DEFAULT FALSE,
        PRIMARY KEY(user_id, event_key))"""))
    await conn.execute(text("""ALTER TABLE telegram_guardian_reviews
        ADD COLUMN IF NOT EXISTS review_ref TEXT,
        ADD COLUMN IF NOT EXISTS trigger_at TIMESTAMPTZ,
        ADD COLUMN IF NOT EXISTS evidence_tag TEXT"""))
    await conn.execute(text("""CREATE UNIQUE INDEX IF NOT EXISTS guardian_review_ref
        ON telegram_guardian_reviews(review_ref) WHERE review_ref IS NOT NULL"""))
    await conn.execute(text("""CREATE INDEX IF NOT EXISTS guardian_due
        ON telegram_guardian_reviews(user_id, due) WHERE NOT finished AND due IS NOT NULL"""))


def keyboard(token, actions):
    return json.dumps({"inline_keyboard": [[
        {"text": label, "callback_data": f"gr:{action}:{token}"} for label, action in actions
    ]]})


def offer():
    token = secrets.token_urlsafe(18)
    return token, keyboard(token, [("Pause 5 min", "pause"), ("Review", "review")])


async def rehearse(uid, number):
    """Private, user-requested timer rehearsal. Never create trades or alert receipts."""
    if not enabled() or uid != alerts.owner() or type(number) is not int or number <= 0:
        return {"ok": True}
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            info = await bot.api(client, "getWebhookInfo")
        updates = info.get("allowed_updates")
        if not info.get("url") or (updates and "callback_query" not in updates):
            raise ValueError("Button updates unavailable")
    except Exception:
        return {"method": "sendMessage", "chat_id": uid,
                "text": "Guardian test unavailable. Could not verify Telegram buttons."}

    token, markup = offer()
    async with bot.engine.begin() as conn:
        inserted = await conn.scalar(text("""
            INSERT INTO telegram_guardian_reviews
                (user_id,event_key,token,connection_id,generation,consent)
            SELECT p.user_id,:key,:token,c.id,c.generation::text,p.enabled_since
            FROM telegram_guardian_pilot p JOIN mtapi_connections c ON c.user_id=p.user_id
            WHERE p.user_id=:u AND p.enabled_since IS NOT NULL AND p.last_command<:n
              AND c.status='active' AND c.disconnected_at IS NULL
            ORDER BY c.id LIMIT 1 ON CONFLICT DO NOTHING RETURNING 1
        """), dict(u=uid, n=number, key=f"test:{number}", token=token))
    if not inserted:
        return {"ok": True}
    return {"method": "sendMessage", "chat_id": uid, "reply_markup": json.loads(markup),
            "text": "Guardian · Cooldown test only\nNo trade triggered this. Tap Pause 5 min within three minutes."}


def evidence_tag(legs):
    """Bind every original fill and its interval without copying a ledger into the bot table."""
    fields = ("uid", "position_id", "symbol", "side", "open_time", "close_time", "volume", "net_profit")
    values = [[[str(fill[k]) for k in fields] for fill in leg] for leg in legs]
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


async def remember(conn, params, token):
    # Only after the alert has been accepted. Bind the offer to the claimed receipt,
    # the subscription at the time of the warning and the same connection generation.
    await conn.execute(text("""INSERT INTO telegram_guardian_reviews
        (user_id,event_key,token,connection_id,generation,consent,review_ref,trigger_at,evidence_tag)
        SELECT :u,:key,:token,:id,:gen,:enabled,:ref,:end,:tag FROM telegram_alert_receipts
        WHERE user_id=:u AND event_key=:key ON CONFLICT DO NOTHING"""),
        {**params, "gen": str(params["gen"]), "token": token,
         "ref": secrets.token_urlsafe(18), "tag": evidence_tag(params["legs"])})


_pending = {}


async def resolve(uid, ref):
    """Read an issued review through its original owner, consent and live connection."""
    if not live() or uid != alerts.owner() or not isinstance(ref, str) or not re.fullmatch(r"[\w-]{24}", ref, re.ASCII):
        return None
    async with bot.engine.connect() as conn:
        await conn.execution_options(isolation_level="REPEATABLE READ")
        row = (await conn.execute(text("""
            SELECT r.connection_id, r.trigger_at, r.evidence_tag,
                   greatest(r.consent,c.created_at) AS since,
                   r.offered + interval '24 hours' AS expires
            FROM telegram_guardian_reviews r
            JOIN telegram_guardian_pilot p ON p.user_id=r.user_id AND p.enabled_since=r.consent
            JOIN mtapi_connections c ON c.user_id=r.user_id AND c.id=r.connection_id
            WHERE r.user_id=:u AND r.review_ref=:ref AND r.finished AND r.event_key LIKE 'guardian:%'
              AND r.offered > now()-interval '24 hours' AND r.trigger_at IS NOT NULL
              AND c.generation::text=r.generation AND c.status='active' AND c.disconnected_at IS NULL
              AND NOT EXISTS (SELECT 1 FROM account_workspace_archive a WHERE a.user_id=c.user_id
                  AND a.provider='matchtrader_api' AND a.platform_host=c.platform_host
                  AND a.external_login=c.external_login AND a.archived_at>=c.created_at)
        """), {"u": uid, "ref": ref})).mappings().first()
        if not row:
            return None
        # Replay at the alert boundary. A later streak cannot replace this one.
        end, cid = row["trigger_at"], row["connection_id"]
        fills = (await conn.execute(text("""
            SELECT uid,position_id,symbol,side,volume,open_time,close_time,net_profit
            FROM mtapi_closed_positions WHERE connection_id=:id
              AND close_time BETWEEN CAST(:at AS timestamptz)-interval '30 days' AND :at
            LIMIT 101
        """), {"id": cid, "at": end})).mappings().all()
        sequences = {}
        alerts.detect(fills, end, row["since"], sequences=sequences)
        for (symbol, at), legs in sequences.items():
            if at == end and evidence_tag(legs) == row["evidence_tag"]:
                # A later import may show that the instrument was never flat at
                # the last exit. This invalidates the sequence even if every
                # original fill is still present.
                if await conn.scalar(text("""
                    SELECT 1 FROM mtapi_closed_positions WHERE connection_id=:id
                        AND symbol=:symbol AND open_time<=:at AND close_time>:at LIMIT 1
                """), {"id": cid, "symbol": symbol, "at": end}):
                    return None
                return {"account": account_key(cid), "expires": row["expires"].isoformat(),
                        "legs": [[review_fill(cid, fill) for fill in leg] for leg in legs]}
    return None


async def _register(params, token):
    try:
        async with asyncio.timeout(3):
            async with bot.engine.begin() as conn:
                await remember(conn, params, token)
    except Exception as exc:
        log.warning("Guardian action registration unavailable (%s)", type(exc).__name__)


def schedule(params, token):
    # Registration never holds the immediate worker or its timing transaction.
    if len(_pending) >= 32:
        log.warning("Guardian action registration full")
        return
    task = asyncio.create_task(_register(params, token))
    _pending[token] = task
    task.add_done_callback(lambda _: _pending.pop(token, None))


async def _claim(uid, token=None, action="expire"):
    if not enabled() or uid != alerts.owner():
        return None
    async with bot.engine.begin() as conn:
        # Serialize double taps, opt-out and two accounts offering a pause together.
        if action == "expire":
            if not await conn.scalar(text("""SELECT 1 FROM telegram_guardian_reviews
                    WHERE user_id=:u AND NOT finished AND due<=now() LIMIT 1"""), {"u":uid}):
                return None
        consent = await conn.scalar(text("""SELECT enabled_since FROM telegram_guardian_pilot
            WHERE user_id=:u FOR UPDATE"""), {"u": uid})
        if not consent:
            return None
        args = dict(u=uid, consent=consent, token=token, live=live())
        if action == "pause":
            change = "due=now()+interval '5 minutes'"
            condition = """r.token=:token AND r.due IS NULL AND r.offered>now()-interval '3 minutes'
                AND NOT EXISTS (SELECT 1 FROM telegram_guardian_reviews a
                    JOIN mtapi_connections b ON b.id=a.connection_id AND b.user_id=a.user_id
                    WHERE a.user_id=:u AND a.consent=:consent AND NOT a.finished AND a.due IS NOT NULL
                      AND (a.event_key LIKE 'test:%') = (r.event_key LIKE 'test:%')
                      AND b.generation::text=a.generation AND b.status='active' AND b.disconnected_at IS NULL
                      AND a.due>now()-interval '2 minutes')"""
        elif action == "review":
            change = "finished=TRUE"
            condition = "r.token=:token AND r.due IS NULL AND r.offered>now()-interval '15 minutes'"
        elif action == "end":
            change = "finished=TRUE"
            condition = "r.token=:token AND r.due IS NOT NULL AND r.due>now()"
        elif action == "expire":
            change = "finished=TRUE"
            condition = """r.token=(SELECT a.token FROM telegram_guardian_reviews a
                JOIN mtapi_connections b ON b.id=a.connection_id AND b.user_id=a.user_id
                WHERE a.user_id=:u AND a.consent=:consent AND NOT a.finished
                  AND (:live OR a.event_key LIKE 'test:%')
                  AND a.due<=now() AND a.due>now()-interval '2 minutes'
                  AND b.generation::text=a.generation AND b.status='active' AND b.disconnected_at IS NULL
                ORDER BY (a.event_key LIKE 'test:%'), a.due, a.token LIMIT 1)"""
        else:
            return None
        # Connection replacement and opt-out invalidate old buttons, even after restart.
        row = (await conn.execute(text(f"""UPDATE telegram_guardian_reviews r SET {change}
            FROM mtapi_connections c
            WHERE r.user_id=:u AND r.consent=:consent AND NOT r.finished
              AND (:live OR r.event_key LIKE 'test:%')
              AND c.user_id=r.user_id AND c.id=r.connection_id AND c.generation::text=r.generation
              AND c.status='active' AND c.disconnected_at IS NULL AND {condition}
            RETURNING r.token"""), args)).first()
        return row[0] if row else None


async def _authorized(uid, token, action):
    # Recheck after claim commit. Do not hold any locks across Telegram I/O.
    async with bot.engine.connect() as conn:
        return (await conn.execute(text("""SELECT r.event_key,r.review_ref FROM telegram_guardian_reviews r
            JOIN telegram_guardian_pilot p ON p.user_id=r.user_id AND p.enabled_since=r.consent
            JOIN mtapi_connections c ON c.id=r.connection_id AND c.user_id=r.user_id
            WHERE r.token=:token AND r.user_id=:u AND r.generation=c.generation::text
              AND c.status='active' AND c.disconnected_at IS NULL
              AND ((:pause AND NOT r.finished AND r.due>now()) OR
                   (NOT :pause AND r.finished AND NOT EXISTS (
                       SELECT 1 FROM telegram_guardian_reviews a
                       WHERE a.user_id=r.user_id AND a.consent=r.consent
                         AND NOT a.finished AND a.due>now() AND a.token<>r.token
                         AND (a.event_key LIKE 'test:%') = (r.event_key LIKE 'test:%')
                         AND :expired)))"""),
            dict(u=uid,token=token,pause=action=="pause",expired=action=="expire"))).first()


async def _message(uid, token, action):
    if not enabled() or uid != alerts.owner():
        return
    if action == "pause":
        body = "Five-minute break started. Trading stays available and Guardian alerts stay on."
        markup = keyboard(token, [("End break early", "end")])
    else:
        body = {"expire": "Five minutes are up.", "end": "Break ended.",
                "review": "Ready to look back?"}[action]
        body += " What changed between entries?"
    async with httpx.AsyncClient(timeout=3) as client:
        receipt = await _authorized(uid, token, action)
        if not receipt or (not live() and not receipt.event_key.startswith("test:")):
            return False
        test = receipt.event_key.startswith("test:")
        if action != "pause":
            # A pre-upgrade live offer has no verified binding. Never guess a trade.
            if not test and not receipt.review_ref:
                body += " The original sequence is unavailable for this older alert."
                markup = None
            else:
                url = REVIEW if test else f"{REVIEW}={receipt.review_ref}"
                markup = json.dumps({"inline_keyboard": [[{"text": "Review trades", "url": url}]]})
        if test:
            body = "Guardian · Cooldown test only\n" + body
        data = {"chat_id": uid, "text": body}
        if markup:
            data["reply_markup"] = markup
        await bot.api(client, "sendMessage", data=data)
    return True


async def callback(query):
    if not enabled() or not isinstance(query, dict):
        return {"ok": True}
    if not isinstance(query.get("message"), dict) or not isinstance(query.get("from"), dict):
        return {"ok": True}
    chat = query["message"].get("chat")
    if not isinstance(chat, dict) or not isinstance(query.get("id"), str):
        return {"ok": True}
    uid = alerts.owner()
    data = query.get("data")
    if (not query.get("id") or chat.get("type") != "private" or str(chat.get("id")) != uid
            or str((query.get("from") or {}).get("id")) != uid or not isinstance(data, str)):
        return {"ok": True}
    match = re.fullmatch(r"gr:(pause|end|review):([\w-]{24})", data, re.ASCII)
    if not match:
        return {"ok": True}
    action, token = match.groups()
    # A quick tap can race registration. Wait only on this callback, never on the alert.
    pending = _pending.get(token)
    if pending is not None:
        done, _ = await asyncio.wait({pending}, timeout=0.75)
        if not done:
            return {"method": "answerCallbackQuery", "callback_query_id": query["id"],
                    "text": "Still setting up. Tap again in a moment."}
    answer = "This action is no longer available. Open TaliTrade to review."
    if await _claim(uid, token, action):
        try:
            if await _message(uid, token, action):
                answer = {"pause": "Break started", "end": "Break ended", "review": "Review ready"}[action]
        except Exception as exc:
            log.warning("Guardian action response unavailable (%s)", type(exc).__name__)
            answer = "Action recorded. Open TaliTrade if the message is missing."
    return {"method": "answerCallbackQuery", "callback_query_id": query["id"], "text": answer}


async def expire():
    uid = alerts.owner()
    token = await _claim(uid)
    if token:
        await _message(uid, token, "expire")


async def prune():
    async with bot.engine.begin() as conn:
        await conn.execute(text("""DELETE FROM telegram_guardian_reviews
            WHERE offered<now()-interval '1 day'"""))


async def run():
    # Separate from the loss detector, including all Telegram network I/O.
    cleanup = 0
    while enabled():
        try:
            if time.monotonic() >= cleanup:
                cleanup = time.monotonic() + 3600
                await prune()
            await expire()
        except Exception as exc:
            log.warning("Guardian break reminder unavailable (%s)", type(exc).__name__)
        await asyncio.sleep(5)

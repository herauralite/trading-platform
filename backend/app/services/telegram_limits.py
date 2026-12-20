"""Owner-scoped Telegram delivery for verified daily loss events. Disabled by default."""
import logging
import os
from datetime import datetime, timezone

import httpx
from sqlalchemy import text

from app.services import tris_guardian
from app.services.account_setup import config as setup_config
from app.services.matchtrader_api import config
from app.services.matchtrader_api.read_models import ReadModels

log = logging.getLogger(__name__)


def active():
    return os.getenv("TALITRADE_TELEGRAM_DAILY_LIMIT_PILOT") == "1" and setup_config.enabled()


async def dispatch(bot, uid, generation, decision):
    # Persist before I/O. As in Guardian, an ambiguous timeout can lose a nudge
    # but cannot cause a second attempt for the same account, reset and severity.
    if not active() or not config.firm_reset_enabled(decision.connection, uid):
        return False
    async with bot.engine.begin() as conn:
        claimed = await conn.scalar(text("""
          INSERT INTO telegram_alert_receipts(user_id,event_key)
          SELECT c.user_id,:key FROM mtapi_connections c
          JOIN telegram_alert_preferences t ON t.user_id=c.user_id
          WHERE c.id=:id AND c.user_id=:uid AND c.status='active'
            AND c.disconnected_at IS NULL AND c.generation=:generation
          ON CONFLICT DO NOTHING RETURNING 1
        """), dict(uid=uid, id=decision.connection, generation=generation, key=decision.key))
    if not claimed or datetime.now(timezone.utc) >= decision.expires:
        return False
    async with httpx.AsyncClient(timeout=8) as client:
        result = await bot.api(client, "sendMessage", data={"chat_id": uid, "text": decision.message})
    if (not isinstance(result, dict) or str(result.get("chat", {}).get("id")) != uid
            or result["chat"].get("type") != "private" or not result.get("message_id")):
        raise ValueError("Unexpected Telegram acknowledgement")
    return True


async def check():
    if not active():
        return
    from app.services import community_bot as bot
    reader = ReadModels(lambda: bot.engine)
    for cid, uid in sorted(config.firm_reset_pilot_entries()):
        if not uid.isascii() or not uid.isdecimal() or uid.startswith("0"):
            continue
        try:
            async with bot.engine.connect() as conn:
                generation = await conn.scalar(text("""
                    SELECT c.generation FROM mtapi_connections c
                    JOIN telegram_alert_preferences t ON t.user_id=c.user_id
                    WHERE c.id=:id AND c.user_id=:uid AND c.status='active' AND c.disconnected_at IS NULL
                """), {"id": cid, "uid": uid})
            if generation is None:
                continue
            report = await reader.read_owned_progress(cid, uid, tz="UTC", setup_enabled=True)
            decision = tris_guardian.evaluate(report, cid, datetime.now(timezone.utc))
            if decision:
                await dispatch(bot, uid, generation, decision)
        except Exception as exc:
            log.warning("Daily limit check failed (%s)", type(exc).__name__)

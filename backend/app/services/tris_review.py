"""Read-only account reviews using TRIS and the dashboard's stored progress snapshots."""
import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.services import community_bot, tris_guardian as tris
from app.services.account_setup import config as setup
from app.services.matchtrader_api import config, progress
from app.services.matchtrader_api.read_models import ReadModels

log = logging.getLogger(__name__)
UTC = timezone.utc
PAGE = 3
WAIT = "No current reading. Refresh after the next sync."


def day(report, now):
    d = report["daily_pnl"]
    if d["status"] == "not_permitted":
        return "Closed trades are unavailable. Check read access in Accounts."
    if d["status"] == "delayed":
        return "Trade sync delayed. Refresh after the next sync."
    if (d["status"] != "verified" or d["coverage"] != "verified" or d["entries_without_result"] != 0
            or d["basis"] != "realized_net" or d["time_zone"] != "UTC" or d["date"] != now.date().isoformat()):
        return "Trade history incomplete. Net result pending."
    cut = tris._at(d["checked_through"]).astimezone(UTC)
    if cut.date() != now.date() or not timedelta(0) <= now - cut < timedelta(seconds=max(90, config.history_interval_seconds() + 30)):
        return WAIT
    n, positions = d["closed_entries"], d["positions"]
    if type(n) is not int or type(positions) is not int or not 0 <= positions <= n:
        return WAIT
    if not n:
        return f"No closes through {cut:%H:%M} UTC."
    fills = "close" if n == 1 else "closes"
    count = f"{positions} position" + ("" if positions == 1 else "s") if positions else "position count unknown"
    net, currency = tris._cash(d["value"]), report["currency"]
    if not re.fullmatch(r"[A-Z]{3,6}", currency or ""):
        return WAIT
    return f"{net:+,.2f} {currency} · {cut:%H:%M} UTC\n{n} {fills} · {count}"


def guardian(report, cid, now):
    decision = tris.evaluate(report, cid, now)
    if decision:
        return "⚠️ " + tris.LABELS[decision.status] + ". Check your firm portal."
    if report["setup"] != "saved":
        return "Daily limit unavailable. Check account setup in TaliTrade."
    rows = [r for r in report["rows"] if r["id"] == "daily_loss"]
    if not rows:
        return "No daily loss rule on file."
    row, = rows
    if row.get("status") == "estimated":
        return "Only an estimate is available. Check your firm portal."
    if row.get("stale") or not row.get("measurable"):
        return "Daily limit unconfirmed. Check sync and reset details in TaliTrade."
    # Read the dashboard's measured status for balance/equity rules. Never
    # promote these rows into TRIS alert decisions or infer a higher-of result.
    if row["counted_from"] == "sod_higher":
        return "No verified warning to show. Check your firm portal for the current limit."
    if (row["counted_from"] not in ("sod_balance", "sod_equity") or row["stale"] is not False
            or row["measurable"] is not True or row["measured_on"] != "equity"
            or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", row["reset"])):
        return WAIT
    zone = progress.zone(row["reset_zone"])
    if zone is None:
        return WAIT
    start, _ = progress.last_reset(now, zone, row["reset"])
    synced = tris._at(row["trades_synced_at"])
    balance_at = tris._at(report["reconciliation"]["balance_at"])
    limit, used = tris._cash(row["limit"]), tris._cash(row["used"])
    if (start != tris._at(row["day_start"]) or not start <= synced <= now
            or not start <= balance_at <= now or now - balance_at >= timedelta(seconds=90)
            or now - synced >= timedelta(seconds=max(90, config.history_interval_seconds() + 30)) or limit <= 0
            or progress._status_limit(used, limit)[0] != row["status"]):
        return WAIT
    label = "Within daily loss limit" if row["status"] == "within" else "⚠️ " + tris.LABELS[row["status"]]
    return f"{label} · {balance_at.astimezone(UTC):%H:%M} UTC\nReset {row['reset']} · {zone.key}"


async def _accounts(uid, page):
    async with community_bot.engine.connect() as conn:
        return (await conn.execute(text("""
            SELECT id, generation, broker_name,
                   CASE WHEN length(external_login)>4 THEN right(external_login,4) END AS ending
            FROM mtapi_connections
            WHERE user_id=:u AND status='active' AND disconnected_at IS NULL
            ORDER BY id LIMIT :size OFFSET :skip
        """), {"u": uid, "size": PAGE + 1, "skip": (page - 1) * PAGE})).mappings().all()


async def review(uid, view, page=1):
    if not config.api_enabled():
        return "Match-Trader reviews are temporarily unavailable.", False
    rows = await _accounts(uid, page)
    if not rows:
        if page > 1:
            return "Account list changed. Reopen this review.", False
        return "No active Match-Trader accounts. Open TaliTrade to link or reconnect an account.", False
    reader = ReadModels(lambda: community_bot.engine)
    reports = []
    for row in rows[:PAGE]:
        try:
            reports.append(await reader.read_owned_progress(row["id"], uid, tz="UTC", setup_enabled=setup.enabled()))
        except Exception as exc:
            log.warning("Telegram progress unavailable (%s)", type(exc).__name__)
            reports.append(None)
    # Discard the entire page if ownership or credential generation changed mid-read.
    if rows != await _accounts(uid, page):
        return "Account list changed. Reopen this review.", False
    now = datetime.now(UTC)
    lines = [f"{now:%d %b} UTC · Realized net only" if view == "review" else
             f"{now:%H:%M} UTC · Daily loss checks by firm"]
    for row, report in zip(rows, reports):
        broker = re.sub(r"[^\w &-]", "", row["broker_name"] or "")[:32].strip() or "Match-Trader"
        ending = re.sub(r"[^\w]", "", row["ending"] or "")[-4:]
        result = WAIT
        try:
            if (report and type(report["connection_id"]) is int and report["connection_id"] == row["id"]
                    and timedelta(0) <= now - tris._at(report["server_time"]) < timedelta(seconds=60)):
                result = day(report, now) if view == "review" else guardian(report, row["id"], now)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError, ArithmeticError):
            pass
        if view == "guardian":
            badge = "🟢" if result.startswith("Within daily loss limit") else "⚠️" if result.startswith("⚠️") else "🟠"
            lines.append(f"{badge} {broker} · ••{ending}\n{result}")
        else:
            lines.append(f"{broker} · ••{ending}\n{result}")
    lines.append("Partial closes count separately." if view == "review" else
                 "Snapshot only. Check firm rules before trading.")
    return "\n\n".join(lines), len(rows) > PAGE

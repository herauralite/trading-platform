"""Account-only notices. No trading, bot registration or market subscription changes."""
import asyncio
import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

import httpx
from httpx import ConnectError, ConnectTimeout, PoolTimeout
from sqlalchemy import text

from app.services import guardian_cards as cards, tris_guardian as tris
from app.services.account_setup import config as setup
from app.services.matchtrader_api import config, progress
from app.services.matchtrader_api.read_models import ReadModels

log = logging.getLogger(__name__)
FLAG = "TALITRADE_ACCOUNT_ALERTS_ROLLOUT"


def cohort():
    # Deployment switch, independent of each trader's setting. No implicit global launch.
    value = os.getenv(FLAG, "")
    return value if re.fullmatch(r"[1-9][0-9]{1,18}|all", value) else ""


def released(uid):
    return bool(re.fullmatch(r"[1-9][0-9]{1,18}", str(uid))) and cohort() in (str(uid), "all")


# Link-specific defaults never create general marketing consent. The ordered
# opt-out receipt survives disconnect, relink and older command replays.
SUBSCRIBED = """(
    EXISTS (SELECT 1 FROM telegram_alert_preferences p WHERE p.user_id=c.user_id)
    OR (EXISTS (SELECT 1 FROM telegram_alert_receipts d WHERE d.user_id=c.user_id
                AND d.event_key='account-default:' || c.id)
        AND NOT EXISTS (SELECT 1 FROM telegram_alert_receipts m WHERE m.user_id=c.user_id
            AND (m.event_key='account-muted' OR m.event_key LIKE 'alert-pref-order:%')))
)"""


CONNECTOR_SUBSCRIBED = SUBSCRIBED.replace("account-default:", "connector-default:")


async def on_link(conn, uid, cid, *, connector=False):
    if not released(uid):
        return
    try:
        async with conn.begin_nested():
            # An existing user without an ordered preference could have muted
            # before markers existed. Never infer their consent from a relink.
            for table,kind in (("trading_accounts","connector"),("mtapi_connections","account")):
                if not await conn.scalar(text("SELECT to_regclass(CAST(:table AS text)) IS NOT NULL"),{"table":table}):
                    continue
                exclude=cid if connector==(kind=="connector") else -1
                if await conn.scalar(text(f"""SELECT 1 FROM {table} c WHERE c.user_id=:uid AND c.id<>:id
                    AND NOT EXISTS (SELECT 1 FROM telegram_alert_receipts r WHERE r.user_id=c.user_id
                    AND r.event_key='{kind}-default:' || c.id) LIMIT 1"""),dict(uid=uid,id=exclude)):
                    return
            if connector and await conn.scalar(text("""SELECT 1 FROM trading_accounts
                WHERE id=:cid AND user_id=:uid AND created_at<now()"""),dict(uid=uid,cid=cid)):
                return
            await _default(conn,uid,cid,connector)
    except Exception as exc:
        log.warning("Account alert default unavailable (%s)",type(exc).__name__)


async def _default(conn,uid,cid,connector):
    prefix="connector-default:" if connector else "account-default:"
    if released(uid):
        await conn.execute(text("""
            INSERT INTO telegram_alert_receipts(user_id,event_key)
            SELECT :uid,:key WHERE NOT EXISTS (
              SELECT 1 FROM telegram_alert_receipts WHERE user_id=:uid
              AND (event_key='account-muted' OR event_key LIKE 'alert-pref-order:%'))
            ON CONFLICT DO NOTHING"""), {"uid":uid,"key":f"{prefix}{cid}"})


async def subscribed(conn, uid, cid):
    return bool(await conn.scalar(text(f"""SELECT {SUBSCRIBED} FROM mtapi_connections c
        WHERE c.user_id=:uid AND c.id=:cid AND c.status='active' AND c.disconnected_at IS NULL"""),
        {"uid":uid,"cid":cid}))


def masked(login):
    return "…" + login[-4:] if isinstance(login,str) and re.fullmatch(r"[0-9]{5,}",login) else "Account"


@dataclass(frozen=True)
class Watch:
    source: str
    start: datetime
    expires: datetime
    level: int
    remaining: Decimal
    equity_at: datetime
    reference: Decimal
    limit: Decimal

    def prefix(self,cid):
        terms=f"{self.source}:{self.reference:.2f}:{self.limit:.2f}"
        tag=hashlib.sha256(terms.encode()).hexdigest()[:24]
        return f"risk:{cid}:{int(self.start.timestamp())}:{tag}:"

    def notice(self, suffix, currency):
        amount = f"{currency} {abs(self.remaining):,.2f}"
        edge = "your floor" if self.source == "personal" else "daily limit"
        reason = (f"{amount} left" if self.remaining>0 else
                  f"{amount} past {edge}" if self.remaining<0 else f"At {edge}")
        if self.source == "advisory":
            return cards.Notice(("near","near","critical","limit")[self.level], reason,
                f"Estimate · {suffix}",
                f"{self.equity_at:%H:%M UTC} · Estimated daily loss. Check FundingPips. No orders blocked.")
        return cards.Notice(("near","near","critical","limit")[self.level], reason,
            f"{edge.capitalize()} · {suffix}",
            f"{self.equity_at:%H:%M UTC} · Check your account. No orders blocked.")


def watch(report, cid, now):
    """Manual comparisons can only describe a personal floor, never certify a firm breach."""
    try:
        if (type(cid) is not int or cid<=0 or type(report["connection_id"]) is not int or cid!=report["connection_id"]
                or report["setup"]!="saved" or not re.fullmatch(r"[A-Z]{3}",report["currency"])):
            return None
        row, = [x for x in report["rows"] if x["id"]=="daily_loss"]
        ref = row["reference"]
        if (row.get("measurement_issue") or row.get("unconfirmed_reason") or row["stale"] is not False
                or row["measurable"] is not True or row["counted_from"]!="sod_higher"
                or ref.get("reset_conflict") or ref.get("reset_uncertain")):
            return None
        account_at = tris._at(row["equity_at"]).astimezone(timezone.utc)
        server = tris._at(report["server_time"])
        limit, used, left = [tris._cash(row[k]) for k in ("limit","used","remaining")]
        status = progress._status_limit(used,limit)[0]
        if (limit<=0 or used<0 or row["status"]!=status
                or not account_at<=server<=now or now-account_at>=timedelta(seconds=60)):
            return None
        if ref.get("kind")=="dashboard":
            # progress.dashboard_daily has already checked ownership, capital changes,
            # eligibility, common winter window and the stored dashboard entry.
            if (ref["source"]!="entered_threshold" or ref["status"]!="confirmed_manual"
                    or report["features"]["firm_reset"] is not False or report["currency"]!="USD"
                    or row["alert_eligible"] is not False or row["measured_on"]!="equity"):
                return None
            end=tris._at(row["expires_at"]).astimezone(timezone.utc)
            start=end-timedelta(hours=22)
            opening, floor = tris._cash(ref["amount"]), tris._cash(row["floor"])
            if (end.strftime("%Y-%m-%d")!=row["dashboard_day"] or end.time().isoformat()!="20:00:00"
                    or not start<=tris._at(ref["at"])<=server or not start<=account_at<=now<end
                    or floor<=0 or progress.dashboard_floor(opening)!=floor or opening-floor!=limit
                    or used!=max(Decimal(0),limit-left)):
                return None
            source="personal"
        else:
            # Reuse the reviewed verified-reference policy, including its history
            # freshness and clock checks. Never promote an estimate to an alert.
            if report["features"]["firm_reset"] is not True or row["alert_eligible"] is not True:
                return None
            if status=="within":
                if ref["status"]!="verified" or left!=limit-used:
                    return None
                start=tris._at(ref["reset_at"])
                zone=progress.zone(row["reset_zone"])
                if not zone or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",row["reset"]):
                    return None
                current,end=progress.last_reset(now,zone,row["reset"])
                trades=tris._at(row["trades_synced_at"])
                if (not zone or start!=current or start!=tris._at(row["day_start"])
                        or ref["reset_conflict"] is not False or ref["reset_uncertain"] is not False
                        or min(account_at,trades)<start or not trades<=now<trades+timedelta(seconds=60)):
                    return None
                end=min(end,trades+timedelta(seconds=60))
            else:
                decision=tris.evaluate(report,cid,now)
                if not decision:
                    return None
                start,end=decision.reset,decision.expires
            opening=tris._cash(ref["amount"])
            if opening<=0:
                return None
            source="verified"
        level = 3 if left<=0 else 2 if left<=limit*Decimal("0.10") else 1 if status=="near" else 0
        return Watch(source,start,min(end,account_at+timedelta(seconds=60)),level,left,account_at,opening,limit)
    except (TypeError, KeyError, ValueError, AttributeError, InvalidOperation, OverflowError):
        return None


DAILY_MEMBERS = "TALITRADE_DAILY_ALERT_USER_IDS"


def daily_members():
    """Independent of account events, personal floors and estimate pilots."""
    value = os.getenv(DAILY_MEMBERS, "").strip()
    if not value:
        return set()
    ids = {part.strip() for part in value.split(",")}
    if not all(re.fullmatch(r"[1-9][0-9]{1,18}", item) for item in ids):
        if not getattr(daily_members, "_warned", False):
            log.warning("Invalid daily member roster; named access disabled")
            daily_members._warned = True
        return set()
    return ids


def running(uid):
    return bool((released(uid) or str(uid) in daily_members()) and config.worker_enabled() and setup.enabled()
                and os.getenv("TELEGRAM_BOT_TOKEN","").strip())


async def daily_watch(conn, uid, cid, report, now, facts):
    """Prefer existing verified/personal watches. Never consume client display values."""
    if report.get("evaluation_hold") or getattr(facts, "evaluation_hold", None):
        return None
    w = watch(report, cid, now)
    if (w or facts is None or cohort() != str(uid) or not released(uid)
            or report.get("connection_id") != cid or report.get("currency") != "USD"
            or report.get("setup") != "saved" or report.get("server_time") != progress.iso(facts.now)
            or facts.firm_reset_enabled or facts.dashboard_entry or not facts.setup_enabled):
        return w
    from app.services.matchtrader_api import risk_snapshot as risk
    f = facts
    profile = f.profile or {}
    rules = profile.get("firmRules") or {}
    daily, overall = rules.get("dailyLoss") or {}, rules.get("overall") or {}
    size = profile.get("size") or {}
    initial = progress.D(size.get("amount"))
    if (profile.get("status") != "saved" or f.currency != "USD" or size.get("currency") != "USD"
            or not initial or not initial.is_finite() or initial <= 0
            or risk.firm(f.broker_name) != "fundingpips" or not progress._observed_program(f)
            or profile["evaluation"].get("currentPhase") != 1
            or any(choice and (choice.get("firm"), choice.get("program")) != ("fundingpips","2step_pro")
                   for choice in (profile.get("programChoice"), profile.get("preset")))
            or daily.get("unit") != "percent" or daily.get("base") != "sod_higher"
            or progress.D(daily.get("value")) != 3 or progress.D(overall.get("value")) != 6
            or overall.get("unit") != "percent" or overall.get("base") != "starting"
            or rules.get("overallMode") != "static" or not f.floor_inputs_fresh
            or f.summary_stale or not f.summary_at or f.balance is None or f.equity is None
            or not f.balance.is_finite() or not f.equity.is_finite() or f.positions is None):
        return None

    # Require agreement on both edges of the day. Only winter has been observed.
    start, end = progress.last_reset(now, timezone.utc, "22:00")
    if (set(risk.clocks(f, "fundingpips", rules)) != {(start,end)}
            or any(progress.last_reset(now, progress.zone(z), at) != (start,end)
                   for at,z in progress.FUNDINGPIPS_RESET_CANDIDATES)
            or not start <= f.summary_at <= f.now <= now < f.summary_at + timedelta(seconds=60)
            or any(not pos.get("open_time") or pos["open_time"] < start for pos in f.positions)):
        return None

    # Require the full account to balance independently. A nearby equity
    # sample cannot establish an overnight high, so skip carried positions.
    cash = progress.cash_of(f, initial)
    deposit = cash.ambiguous_opening or cash.funding
    if (not deposit or not deposit.get("at") or deposit["at"] >= start or f.cash_truncated
            or any(c["type"] in progress.CHARGES and c["amount"] and c["at"] >= start for c in f.cash)):
        return None
    if not risk.reconciled_deposit(f, initial, cash, deposit):
        return None
    expires = min(end, f.summary_at + timedelta(seconds=60),
                  *(cov.synced_at + timedelta(seconds=f.history_interval + progress.HISTORY_LAG_GRACE)
                    for cov in (f.closed, f.ledgers)))
    if expires <= now or any(cov.synced_at < start for cov in (f.closed, f.ledgers)):
        return None
    row = (await conn.execute(text("""
        SELECT COALESCE(SUM(net_profit),0) AS net, COUNT(*) FILTER (
            WHERE open_time IS NULL OR open_time < :start OR net_profit IS NULL
        ) AS carried FROM mtapi_closed_positions
        WHERE connection_id=:cid AND close_time >= :start AND close_time <= :cut
    """), dict(cid=cid, start=start, cut=f.summary_at))).mappings().one()
    opening = f.balance - progress.D(row["net"])
    if row["carried"] or opening <= 0:
        return None
    floor = progress.dashboard_floor(opening)
    limit = opening - floor
    if limit <= 0:
        return None
    left = min(f.balance, f.equity) - floor
    level = (3 if left <= 0 else 2 if left <= limit * Decimal("0.10")
             else 1 if left <= limit * (1-progress.NEAR_LIMIT) else 0)
    return Watch("advisory", start, expires, level, left, f.summary_at, opening, limit)


async def coverage(conn, uid, cid, report, now, facts=None):
    if not running(uid):
        return None
    try:
        async with conn.begin_nested():
            return await _coverage(conn,uid,cid,report,now,facts)
    except Exception as exc:
        log.warning("Coverage unavailable (%s)",type(exc).__name__)
        return {"state":"waiting"}


async def _coverage(conn,uid,cid,report,now,facts=None):
    if not await subscribed(conn,uid,cid):
        return {"state":"off"}
    w=await daily_watch(conn,uid,cid,report,now,facts)
    if not w or (w.source=="verified" and not config.firm_reset_enabled(cid,uid)):
        return {"state":"waiting"}
    if not released(uid) and str(uid) in daily_members() and w.source != "verified":
        return {"state":"waiting"}
    state=await _last(conn,uid,w.prefix(cid))
    if state and state[1]!="sent":
        return {"state":"waiting"}
    return {"state":w.source,"expires":w.expires.isoformat()}


async def _last(conn,uid,prefix):
    key=await conn.scalar(text("""SELECT event_key FROM telegram_alert_receipts
        WHERE user_id=:uid AND event_key LIKE :pattern ORDER BY event_key DESC LIMIT 1"""),
        dict(uid=uid,pattern=prefix+"%"))
    if key:
        level,status,retry=key[len(prefix):].split(":")
        return int(level),status,int(retry)


async def _finish(bot,uid,key,outcome):
    async with bot.engine.begin() as conn:
        await conn.execute(text("""UPDATE telegram_alert_receipts SET event_key=:outcome
            WHERE user_id=:uid AND event_key=:key"""),dict(uid=uid,key=key,outcome=outcome))



async def dispatch(bot, uid, cid, generation, w, currency):
    if not w or not w.level or not running(uid):
        return False
    if str(uid) in daily_members() and not released(uid) and w.source != "verified":
        return False
    if w.source=="advisory" and cohort()!=str(uid):
        return False
    if w.source=="verified" and not config.firm_reset_enabled(cid,uid):
        return False
    # Highest level wins per exact rule. Claim uncertainty before network I/O.
    prefix=w.prefix(cid)
    level_key=prefix+str(w.level)+":"
    async with bot.engine.begin() as conn:
        login=await conn.scalar(text(f"""SELECT c.external_login FROM mtapi_connections c
           JOIN mtapi_account_summary s ON s.connection_id=c.id
           WHERE c.id=:cid AND c.user_id=:uid AND c.generation=:gen AND c.account_currency=:currency
             AND c.status='active' AND c.disconnected_at IS NULL AND s.fetched_at=:sample
             AND clock_timestamp()<:expires AND {SUBSCRIBED} FOR UPDATE OF c"""),
           dict(uid=uid,cid=cid,gen=generation,currency=currency,sample=w.equity_at,expires=w.expires))
        if not login:
            return False
        state=await _last(conn,uid,prefix)
        now=await conn.scalar(text("SELECT clock_timestamp()"))
        if now>=w.expires or not running(uid) or (w.source=="advisory" and cohort()!=str(uid)):
            return False
        if state and (state[0]>w.level or (state[0]==w.level and
                (state[1]!="retry" or now.timestamp()<state[2]))):
            return False
        retry=bool(state and state[0]==w.level)
        key=level_key+"uncertain:0"
        if retry:
            await conn.execute(text("""DELETE FROM telegram_alert_receipts
                WHERE user_id=:uid AND event_key=:old"""),dict(uid=uid,old=level_key+"retry:"+str(state[2])))
        await conn.execute(text("""INSERT INTO telegram_alert_receipts(user_id,event_key)
            VALUES(:uid,:key)"""),dict(uid=uid,key=key))
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            result=await cards.send(bot,client,uid,w.notice(masked(login),currency))
    except bot.TelegramApiError as exc:
        # Only affirmative Telegram rejections are retryable, at most once.
        # Re-enter through check() to re-evaluate consent and current data.
        if exc.error_code in (400,401,403,429):
            status="rejected:0"
            if not retry and exc.error_code in (400,429):
                status="retry:"+str(int(now.timestamp())+max(10,exc.retry_after or 0)+1)
            await _finish(bot,uid,key,level_key+status)
        raise
    if (not isinstance(result,dict) or not isinstance(result.get("chat"),dict) or not result.get("message_id")
            or str(result["chat"].get("id"))!=uid or result["chat"].get("type")!="private"):
        raise ValueError("Unexpected Telegram acknowledgement")
    await _finish(bot,uid,key,level_key+"sent:0")
    return True


_pending=set()


async def extension_warning(uid, account, alert):
    if not released(uid) or len(_pending)>=32:
        return
    task=asyncio.create_task(_extension_warning(uid,account,alert))
    _pending.add(task)
    task.add_done_callback(_pending.discard)


async def _extension_warning(uid, account, alert):
    from app.services import community_bot as bot
    labels = {"daily_loss":"Daily loss", "overall_loss":"Overall loss", "risk_per_trade_idea":"Trade risk"}
    level=alert.get("level")
    if level not in ("warn","danger","critical") or alert.get("type") not in tuple(labels):
        return
    try:
        if not released(uid) or not await connector_allowed(uid,account):
            return
        kind="halt" if level=="critical" else "risk"
        reason=labels[alert["type"]]
        async with bot.engine.connect() as conn:
            stamp=await conn.scalar(text("SELECT clock_timestamp()"))
        tag=hashlib.sha256(f"{account}:{reason}:{level}".encode()).hexdigest()[:24]
        if not await bot.claim_once(uid,f"ext-risk:{tag}:{int(stamp.timestamp())//60}"):
            return
        notice=cards.Notice(kind,reason,masked(account),
            f"{stamp:%H:%M UTC} · Extension estimate. No orders blocked.")
        async with httpx.AsyncClient(timeout=5) as client:
            await cards.send(bot,client,uid,notice)
    except Exception as exc:
        log.warning("Extension warning unavailable (%s)",type(exc).__name__)


async def connector_allowed(uid,account=None):
    if not released(uid):
        return True
    from app.services import community_bot as bot
    try:
        async with bot.engine.connect() as conn:
            # The legacy close queue is chat scoped. Require coverage on every
            # active extension link if the caller has no account identifier.
            return bool(await conn.scalar(text(f"""SELECT bool_and({CONNECTOR_SUBSCRIBED})
                FROM trading_accounts c WHERE c.user_id=:uid AND c.is_active
                AND (CAST(:account AS text) IS NULL OR c.external_account_id=:account)
                AND c.connector_type='fundingpips_extension'"""),
                dict(uid=uid,account=account)))
    except Exception as exc:
        log.warning("Connector subscription unavailable (%s)",type(exc).__name__)
        return False


async def send_link(uid,key):
    from app.services import community_bot as bot
    async with bot.engine.begin() as conn:
        claimed=await conn.scalar(text(f"""INSERT INTO telegram_alert_receipts(user_id,event_key)
            SELECT c.user_id,:key FROM trading_accounts c WHERE c.user_id=:uid AND c.id=:id
              AND c.is_active AND {CONNECTOR_SUBSCRIBED} ON CONFLICT DO NOTHING RETURNING 1"""),
            dict(uid=uid,key=key,id=int(key.split(":")[1])))
    if claimed:
        async with httpx.AsyncClient(timeout=5) as client:
            await cards.send(bot,client,uid,cards.Notice("linked","Account connected","Workspace",
                "Coverage depends on your connector. /stop to mute."))


async def send_event(uid, key):
    """Re-read the event and claim before sending, including across both polling loops."""
    from app.services import community_bot as bot
    kind, raw_cid, *rest = key.split(":", 2)
    cid = int(raw_cid)
    if not released(uid):
        return
    async with bot.engine.begin() as conn:
        row = (await conn.execute(text(f"""SELECT c.external_login,c.account_currency,
              t.symbol,t.net_profit,t.close_time,now() AS stamp
            FROM mtapi_connections c
            LEFT JOIN mtapi_closed_positions t ON t.connection_id=c.id AND t.uid=:trade
            LEFT JOIN telegram_alert_preferences p ON p.user_id=c.user_id
            WHERE c.id=:cid AND c.user_id=:uid AND c.status='active' AND c.disconnected_at IS NULL
              AND {SUBSCRIBED}
              AND ((:linked AND c.created_at>=COALESCE(p.enabled_since,c.created_at))
                OR (NOT :linked AND t.close_time BETWEEN greatest(c.created_at,p.enabled_since) AND now()))
            FOR UPDATE OF c"""),dict(uid=uid,cid=cid,linked=kind=="mt",trade=rest[0] if rest else None))).mappings().first()
        if not row or not await conn.scalar(text("""INSERT INTO telegram_alert_receipts(user_id,event_key)
            VALUES (:uid,:key) ON CONFLICT DO NOTHING RETURNING 1"""),dict(uid=uid,key=key)):
            return
    suffix=masked(row["external_login"])
    if kind=="mt":
        notice=cards.Notice("linked","Match-Trader",suffix,"Check daily coverage in Guardian. /stop to mute.")
    else:
        symbol=row["symbol"] or ""
        symbol=symbol if re.fullmatch(r"[A-Za-z0-9._-]{1,24}",symbol) else "Position"
        cur=row["account_currency"] or ""
        cur=cur if re.fullmatch(r"[A-Z]{3}",cur) else ""
        net=row["net_profit"]
        known=net is not None and net.is_finite()
        recent=known and net<0 and row["stamp"]-row["close_time"]<=timedelta(minutes=3)
        stamp=row["close_time"].astimezone(timezone.utc)
        notice=cards.Notice("loss" if recent else "closed",
            f"{cur} {net:,.2f}" if known else "Net unavailable",f"{symbol} · {suffix}",
            ("Pause for 30 minutes. " if recent else "")+f"Closed {stamp:%b %d %H:%M UTC}. No orders blocked.",recent_loss=recent)
    async with httpx.AsyncClient(timeout=5) as client:
        await cards.send(bot,client,uid,notice)


# Bound possible duplicate pause deliveries. A refusal consumes no ambiguous
# delivery. Old receipts with replayed=True have already used one extra send.
PAUSE_RETRIES = 4
PAUSE_DELAY = 95


def _coverage_key(prefix, state):
    return prefix + json.dumps(state, sort_keys=True, separators=(",", ":"))


def _lasting_gap(state, observed, sample, trades, ledger, grace):
    """One scan cannot distinguish a loss of coverage from a normal close.
    Require a subsequent balance and both history reads, or a sustained
    data outage. Re-reading the same snapshot is not another sync.
    """
    since = state.setdefault("since", observed)
    # A timestamp can already prove a long outage when a worker restarts.
    # Missing timestamps have no age, so those still need the local grace.
    readings = (sample, trades, ledger)
    if observed - since >= grace or any(t and observed - t.timestamp() >= grace for t in readings):
        return True
    # A new trade may have closed just as history caught up. The first
    # aligned disagreement starts confirmation, never finishes it.
    if not all(t and t.timestamp() <= observed for t in readings) or min(trades, ledger) < sample:
        return False
    aligned = state.setdefault("aligned", observed)
    return all(t.timestamp() > aligned for t in readings)


async def coverage_notice(bot, uid, cid, generation, report, sample, w, *, status="active"):
    if status not in ("active", "needs_reauth") or (status != "active" and w):
        return
    if (not running(uid) or not config.firm_reset_enabled(cid, uid)
            or report.get("connection_id") != cid or report.get("setup") != "saved"
            or report.get("features", {}).get("firm_reset") is not True):
        return
    row = next((r for r in report["rows"] if r["id"] == "daily_loss"), None)
    if not row:
        return
    # A missing reset exits daily_loss_row before counted_from is set.
    # The saved rule still identifies the pilot. It can justify a pause
    # only, never a recovery or a monetary warning.
    missing_reset = row.get("measurement_issue") == "reset_missing"
    if missing_reset:
        if w is not None or (row.get("entered") or {}).get("base") != "sod_higher":
            return
    elif row.get("counted_from") != "sod_higher":
        return
    if w and (w.source != "verified" or w.equity_at != sample):
        return
    seen, trades, ledger, interval = report["_coverage_clock"]
    observed = seen.timestamp()
    paused = w is None
    # One bounded record per subscription and connection. Generation still
    # fences every claim, but rotating a credential is not a new subscription.
    prefix = f"risk:coverage:v2:{cid}:"
    args = dict(uid=uid, cid=cid, gen=generation, status=status, pattern=prefix+"%")
    async with bot.engine.begin() as conn:
        login = await conn.scalar(text(f"""
            SELECT c.external_login FROM mtapi_connections c
            WHERE c.id=:cid AND c.user_id=:uid AND c.generation=:gen
              AND c.status=:status AND c.disconnected_at IS NULL
              AND {SUBSCRIBED} FOR UPDATE OF c"""), args)
        if not login:
            return
        now = await conn.scalar(text("SELECT clock_timestamp()"))
        if (not seen <= now < seen + timedelta(seconds=60)
                or (w and now >= w.expires) or not running(uid)
                or not config.firm_reset_enabled(cid, uid)):
            return
        current = (await conn.execute(text("""
            SELECT (SELECT fetched_at FROM mtapi_account_summary WHERE connection_id=:cid),
                   (SELECT last_success_at FROM mtapi_sync_state WHERE connection_id=:cid AND resource='closed_positions'),
                   (SELECT last_success_at FROM mtapi_sync_state WHERE connection_id=:cid AND resource='ledgers')
        """), args)).one()
        if tuple(current) != (sample, trades, ledger):
            return
        old = await conn.scalar(text("""SELECT event_key FROM telegram_alert_receipts
            WHERE user_id=:uid AND event_key LIKE :pattern FOR UPDATE"""), args)
        state = json.loads(old[len(prefix):]) if old else {}
        # The command order advances even on repeated /alerts. Only a new
        # subscription changes enabled_since. Keep the global ordering fence.
        subscription = await conn.scalar(text("""SELECT extract(epoch FROM enabled_since)::text
            FROM telegram_alert_preferences WHERE user_id=:uid"""), args)
        if state.get("subscription") != subscription:
            # A default subscriber's first explicit opt-in can keep a confirmed
            # pause. Never inherit an in-flight request or another explicit epoch.
            was_default = (subscription is not None and state.get("subscription") is None
                           and state.get("told") is True and not state.get("unknown"))
            state = {"subscription":subscription}
            if was_default and await conn.scalar(text("""SELECT 1 FROM telegram_alert_receipts
                    WHERE user_id=:uid AND event_key='account-default:' || CAST(:cid AS text)"""),
                    dict(uid=uid,cid=str(cid))):
                state["told"] = True
        stamp = now.timestamp()
        if observed < state.get("seen", 0) or stamp < state.get("busy", 0):
            return
        state["seen"] = observed
        if not paused:
            state.pop("since", None)
            state.pop("aligned", None)
        ready = not paused or status == "needs_reauth" or _lasting_gap(state, observed, sample, trades, ledger, max(300, 2*interval+60))
        send = False
        if paused == state.get("told", False):
            for field in ("retry", "busy", "unknown", "attempt", "uncertain_until", "replayed", "pending_replay"):
                state.pop(field, None)
        elif ready and stamp >= state.get("retry", 0):
            if state.get("unknown"):
                # Retry only a still-current pause after ambiguous delivery.
                # Never replay a resume or an old ambiguous receipt without a deadline.
                if (not paused or int(state.get("replayed", 0)) >= PAUSE_RETRIES or not state.get("uncertain_until")
                        or stamp < state["uncertain_until"]):
                    return
                state["pending_replay"] = True
                state.pop("unknown", None)
            state["busy"] = stamp + 45
            state["attempt"] = state.get("attempt", 0) + 1
            send = True
        key = _coverage_key(prefix, state)
        if old:
            await conn.execute(text("""DELETE FROM telegram_alert_receipts
                WHERE user_id=:uid AND event_key=:old"""), dict(uid=uid, old=old))
        await conn.execute(text("""INSERT INTO telegram_alert_receipts(user_id,event_key)
            VALUES (:uid,:key)"""),dict(uid=uid,key=key))
        if not send:
            return

    notice = cards.Notice(
        "coverage_pause" if paused else "coverage_resume",
        "Daily limit unverified" if paused else "Daily reference verified",
        "Daily loss · " + masked(login),
        f"{seen:%H:%M UTC} · Daily warnings paused. Check your firm dashboard. No orders blocked."
        if paused else f"{seen:%H:%M UTC} · Daily warnings resumed. Check your firm dashboard. No orders blocked.")

    # A dead worker before HTTP can be replaced after its lease. Once a
    # request may have left, persist uncertainty before allowing network I/O.
    started = False

    async def before_send(request):
        nonlocal started, key
        if started:
            return
        if state.pop("pending_replay", False):
            state["replayed"] = int(state.get("replayed", 0)) + 1
        state["unknown"] = True
        state["uncertain_until"] = stamp + PAUSE_DELAY
        claimed = _coverage_key(prefix, state)
        async with bot.engine.begin() as conn:
            ok = await conn.scalar(text(f"""UPDATE telegram_alert_receipts r SET event_key=:claimed
                FROM mtapi_connections c WHERE r.user_id=:uid AND r.event_key=:key
                AND c.id=:cid AND c.user_id=r.user_id AND c.generation=:gen
                AND c.status=:status AND c.disconnected_at IS NULL AND {SUBSCRIBED}
                AND (SELECT extract(epoch FROM enabled_since)::text FROM telegram_alert_preferences
                     WHERE user_id=:uid) IS NOT DISTINCT FROM CAST(:subscription AS text)
                AND clock_timestamp()<to_timestamp(:until) RETURNING 1"""),
                dict(args,key=key,claimed=claimed,until=state["busy"],subscription=subscription))
            if not ok or not running(uid) or not config.firm_reset_enabled(cid, uid):
                raise RuntimeError("Coverage claim expired")
        started, key = True, claimed

    try:
        async with httpx.AsyncClient(timeout=5, event_hooks={"request":[before_send]}) as client:
            result = await cards.send(bot, client, uid, notice)
        if (not isinstance(result, dict) or not result.get("message_id")
                or not isinstance(result.get("chat"), dict) or result["chat"].get("type") != "private"
                or str(result["chat"].get("id")) != uid):
            raise ValueError("Unexpected Telegram acknowledgement")
    except asyncio.CancelledError:
        if not started:
            state.pop("busy", None)
            await _finish(bot,uid,key,_coverage_key(prefix,state))
        raise
    except (bot.TelegramApiError, ConnectError, ConnectTimeout, PoolTimeout) as exc:
        retry = not isinstance(exc, bot.TelegramApiError) or (
            exc.error_code in (400,401,403,429,500,502,503,504)
            or (exc.error_code is None and exc.status_code in (502,503,504)))
        # A refused retry consumes no additional ambiguous delivery.
        if retry:
            if state.get("replayed"):
                state["replayed"] -= 1
                state["pending_replay"] = True
            state.pop("unknown", None)
            state.pop("busy", None)
            # Compare deadlines on the same database clock on every worker.
            async with bot.engine.connect() as conn:
                refused = await conn.scalar(text("SELECT clock_timestamp()"))
            state["retry"] = refused.timestamp() + max(
                min(300, 2**min(state["attempt"], 9)), getattr(exc,"retry_after",None) or 0)
            await _finish(bot,uid,key,_coverage_key(prefix,state))
        raise
    else:
        clean = dict(seen=observed, told=paused, subscription=subscription)
        if paused:
            clean["since"] = state.get("since", observed)
        await _finish(bot,uid,key,_coverage_key(prefix,clean))


async def check():
    from app.services import community_bot as bot
    scope=cohort()
    members = daily_members()
    if not (scope or members) or not config.worker_enabled() or not os.getenv("TELEGRAM_BOT_TOKEN","").strip():
        return
    try:
        if scope:
            await bot.account_pass(losses_only=True)
    except Exception as exc:
        log.warning("Loss notices unavailable (%s)",type(exc).__name__)
    if not setup.enabled():
        return
    async with bot.engine.connect() as conn:
        rows=(await conn.execute(text(f"""SELECT c.id,c.user_id,c.generation,c.status FROM mtapi_connections c
            WHERE c.status IN ('active','needs_reauth') AND c.disconnected_at IS NULL AND
              (:scope='all' OR c.user_id=:scope OR c.user_id=ANY(CAST(:members AS text[])))
            AND {SUBSCRIBED} ORDER BY c.id"""),{"scope":scope,"members":sorted(members)})).all()
    reader=ReadModels(lambda:bot.engine)
    for cid,uid,generation,status in rows:
        if not running(uid):
            continue
        if uid in members and not released(uid) and not config.firm_reset_enabled(cid, uid):
            continue
        try:
            advisory = sample = None

            async def inspect_snapshot(conn, facts, report):
                nonlocal advisory, sample
                sample = facts.summary_at
                report["_coverage_clock"] = (facts.now, facts.closed.synced_at, facts.ledgers.synced_at, facts.history_interval)
                if status != "active":
                    return
                candidate = await daily_watch(conn, uid, cid, report, facts.now, facts)
                if candidate and candidate.source == "advisory":
                    advisory = candidate

            report=await reader.read_owned_progress(cid,uid,tz="UTC",setup_enabled=True,
                                                    on_snapshot=inspect_snapshot)
            if status == "needs_reauth":
                # No money dispatch, even if the last snapshot is still fresh.
                await coverage_notice(bot, uid, cid, generation, report, sample, None, status=status)
                continue
            async with bot.engine.connect() as conn:
                now=await conn.scalar(text("SELECT clock_timestamp()"))
            w=watch(report,cid,now)
            if not w and advisory and advisory.equity_at <= now < advisory.expires:
                w=advisory
            if w and w.level:
                try:
                    await dispatch(bot,uid,cid,generation,w,report["currency"])
                except Exception as exc:
                    log.warning("Money alert unavailable (%s)", type(exc).__name__)
            await coverage_notice(bot, uid, cid, generation, report, sample, w)
        except Exception as exc:
            log.warning("Account alert unavailable (%s)",type(exc).__name__)


async def run():
    while True:
        try:
            await check()
        except Exception as exc:
            log.warning("Account alert scan unavailable (%s)",type(exc).__name__)
        await asyncio.sleep(5)

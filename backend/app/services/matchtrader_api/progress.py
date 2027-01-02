"""Overview progress for one Match-Trader connection.

What the dashboard shows above Recent trades and in the Daily P&L / Challenge-payout tiles:

* ``daily_pnl``  - realized net result of the entries closed during the current calendar day in
  the dashboard's time zone;
* ``overview``   - the one target the Challenge / payout tile shows;
* ``rows``       - one progress row per target, firm rule and personal limit the trader entered;
* ``labels``     - categorical answers (trading style) shown as short labels.

Every figure is computed here, on the server, from the stored broker data and the saved setup
profile, in one repeatable-read transaction and a fixed number of queries (never one per trade
or per row). Nothing is inferred: a threshold, starting balance, reset time, cycle start or
reference the trader did not give - or that the broker does not report - makes that row
"unavailable" with the reason and the setup action that would supply it.

Cash rule used throughout: deposits and withdrawals change the balance but are never trading
results. Progress and loss figures take them back out, and when the cash history needed to do
that is not imported, the figure is "unconfirmed" rather than presented as settled.
``DEFINITIONS`` below is returned with the figures and is the contract the tests check.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import os
import re

from sqlalchemy import text

from app.services.matchtrader_api import config

CENT = Decimal("0.01")
TOLERANCE = Decimal("0.01")          # reconstruction check: history must add up to the cent
NEAR_LIMIT = Decimal("0.70")         # a limit 70 % used or more reads "Close to limit"
MAX_CASH_ROWS = 200
# Ledger rows that are not cash. CLOSE_POSITION is a closed position's settlement. COMMISSION and SWAP rows
# can restate fees already inside each closed position's netProfit (observed on a linked account: balance =
# opening credit + sum of netProfit, with the fee rows repeating the trades' swap), but a fee row may also be
# a standalone charge that no trade carries. The fee rows are therefore never read one by one as cash: their
# total is compared with the fees the closed trades report (see fee_check), and only what the trades don't
# account for is kept, as an unrecognised entry.
FEE_LEDGER_TYPES = ("COMMISSION", "SWAP")
TRADE_LEDGER_TYPES = ("CLOSE_POSITION",) + FEE_LEDGER_TYPES
FUNDING_WINDOW = timedelta(days=2)   # the funding deposit is the first deposit within 2 days of the account opening
MIN_MOVE = Decimal("0.0002")         # risk valuation needs the price at least 0.02 % away from entry
MIN_PNL = Decimal("2")               # ...and at least 2.00 of P&L, so cent rounding stays under 0.25 %
HISTORY_LAG_GRACE = 60               # seconds of history-sync delay tolerated on top of the history interval
ESTIMATE_WINDOW = timedelta(minutes=15)   # a balance/equity reading this close to the reset can stand in for it, as an estimate
SAMPLE_LOOKBACK = timedelta(hours=24)     # readings further back than this are not looked at
# FundingPips documents its daily reset as 00:00 "Platform Time", UTC+3 in summer and UTC+2 in winter
# (2 Step Standard help page, read 2026-11-29), without saying on which dates it switches. Two
# conventions fit that description and disagree for a few weeks each spring and autumn: the EU
# switch (Europe/Athens midnight) and the US switch (17:00 New York). On a day they disagree the
# reset instant is uncertain, and nothing measured from it is verified.
FUNDINGPIPS_RESET_CANDIDATES = (("00:00", "Europe/Athens"), ("17:00", "America/New_York"))
FUNDINGPIPS_SCHEDULE_SOURCE = "https://help.fundingpips.com/hc/en-us/articles/34501809112081-2-Step-Standard#violations"
# The firm's own dashboard ("Resets In" countdown) contradicts that page: on Match-Trader 2-Step Standard
# (read 2026-11-30) and 2-Step Pro Phase 1 and Phase 2 accounts (read 2026-12-03 13:10 UTC) the next reset
# was 20:00:00 UTC, two hours before 00:00 UTC+2. Which instant the firm's daily-loss figures actually use
# is unconfirmed, so a FundingPips account whose saved reset falls anywhere else on such a day is not
# verified. Only winter readings exist: the check applies only while both the EU and US clocks are on
# standard time, and must be re-read after the March 2027 switches before it is extended.
FUNDINGPIPS_DASHBOARD_RESET_UTC = "20:00"
FUNDINGPIPS_DASHBOARD_READ_ON = ("2026-11-30", "2026-12-03")
# Only 2-phase evaluations (2-Step Standard, 2-Step Pro) on Match-Trader were observed. Any other FundingPips
# program in winter has no observation at all: no saved reset can be verified for it, 20:00 UTC included.

FEE_DEFINITION = "COMMISSION and SWAP ledger rows are compared with the commission and swap the imported closed trades report inside their net result. When the two totals agree to the cent (and every trade's net result equals its profit plus commission plus swap), the rows restate costs already counted and are left out. An extra verified debit stays in the balance as an unrecognised entry. If the fee breakdown is incomplete, the ledger amount remains a warning and is excluded from the reconstruction. Affected figures stay Unconfirmed."

DEFINITIONS = {
    "daily_pnl": "Sum of the broker's net result (commission and swap already included, never subtracted again) of every closing entry whose close time falls on the current calendar day in the dashboard time zone. A position closed in parts counts each part once; entries are stored once per broker uid, so a re-sent trade is not counted twice. Open positions and deposits/withdrawals are not included.",
    "phase_target": "Balance minus the phase starting balance, minus deposits and plus withdrawals made after that start. Phase 1 (or a one-phase evaluation) starts at the starting size the trader entered; later phases need the starting balance the trader confirmed for that phase. Open trades are not counted. Confirmed only when deposits and withdrawals are imported back to the start.",
    "payout_target": "Gross profit: balance minus the starting size - or minus the cycle start the trader confirmed after the latest withdrawal - with deposits after that point taken out. It is profit before the firm's split; with a split entered, the trader's share is shown separately. Reaching it does not establish payout eligibility.",
    "daily_loss": "Today's trading loss = -(net results closed since the reset + open P&L now). It equals start-of-day balance minus current equity with deposits and withdrawals taken out, so cash never counts as a gain or a loss. The day starts at the trader's reset time in the reset time zone. At a flat reset, opening equity equals the opening balance reconstructed from history.",
    "static_drawdown": "Starting size minus the current balance or equity (as the rule says) with deposits and withdrawals after funding taken out. Floor = starting size minus the limit. For a first-phase FundingPips evaluation a single late deposit can support this floor only if it matches the starting size, predates trading and reconciles exactly with complete trade history. This check does not verify the daily limit or enable alerts.",
    "trailing_drawdown": "Highest balance minus current balance, both with deposits and withdrawals taken out. The highest balance is rebuilt from closed trades in time order, and only when trade and cash history are imported back to the account opening and add back exactly to the funding amount. Equity peaks cannot be rebuilt, so equity-trailing rules are not measured.",
    "risk_per_trade": "Loss if an open position hits its stop, before commission and swap. Value per price unit = the broker's current profit / (current price - open price). Exact when the instrument is priced in the account currency; otherwise an estimate at today's conversion rate. Not valued without a stop or within 0.02 % of entry.",
    "session_budget": "Not measured: TaliTrade does not know when a trading session starts and ends.",
    "daily_loss_higher": "Daily loss room = current equity - (opening reference - limit), with deposits and withdrawals since the reset taken out. Opening reference = the higher of the balance and the equity at the firm's reset. The limit is a percent of that reference (or a fixed amount). The opening balance is rebuilt from history (balance now - trades closed since the reset - cash since the reset). With no position open at the reset, opening equity equals opening balance and the reference is verified. With a position open, the equity at the reset is taken from the nearest balance/equity reading within 15 minutes (an estimate, never used for alerts) unless the trader has entered the firm's own opening figures for that day, which are then used and the reference is verified. A reading further away makes the reference stale; none at all makes it missing.",
    "opening_credit": "The opening credit is counted once, as the starting point, and never again as a deposit. It is the first DEPOSIT within 2 days of the account opening, or - for a broker that books the opening balance under another type - the earliest ledger entry, when it is positive, within 2 days of the opening, exactly the starting size the trader saved, and the ledger history is imported back to the opening.",
    "unexplained_entry": "A ledger entry of a type TaliTrade doesn't recognise is not treated as a deposit or withdrawal: it stays in the balance. Every figure it touches is Unconfirmed, with no percentage and no limit status, and the figure it would be if the entry were cash is shown beside it.",
    "reconciliation": "Broker balance compared with opening credit + deposits + withdrawals + unrecognised entries + the net result of every imported closed trade, each ledger id counted once. Reconciled only when trade and ledger history are both imported back to the account opening, every trade has a net result, the opening credit is identified, no entry is unrecognised, and the two agree to the cent. The broker reports no total trade count, so the imported count is shown but can't be checked.",
}
ROW_DEFINITION = {"phase_target": "phase_target", "payout_target": "payout_target", "firm_min": "payout_target", "growth_target": "payout_target",
                  "daily_loss": "daily_loss", "overall_drawdown": None, "risk_per_trade": "risk_per_trade", "session_budget": "session_budget"}


# ───────────────────────────── small helpers ─────────────────────────────
def D(value) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def money(value: Decimal | None) -> str | None:
    return None if value is None else format(value.quantize(CENT, rounding=ROUND_HALF_EVEN), "f")


def pct(value: Decimal | None) -> str | None:
    return None if value is None else format(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_EVEN), "f")


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def zone(name: str | None) -> ZoneInfo | None:
    if not name or len(name) > 64:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def local_day(now: datetime, tz: ZoneInfo) -> tuple[date, datetime, datetime]:
    """The calendar day containing ``now`` in ``tz`` and its [start, end) in UTC. Uses wall-clock
    midnights, so a 23- or 25-hour day around a daylight-saving change has its true length."""
    day = now.astimezone(tz).date()
    start = datetime.combine(day, time(0), tzinfo=tz)
    end = datetime.combine(day + timedelta(days=1), time(0), tzinfo=tz)
    return day, start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def last_reset(now: datetime, tz: ZoneInfo, hhmm: str) -> tuple[datetime, datetime]:
    """Most recent wall-clock ``hhmm`` in ``tz`` at or before ``now`` and the next one (UTC)."""
    h, m = (int(x) for x in hhmm.split(":"))
    local = now.astimezone(tz)

    def at(d: date) -> datetime:
        # fold=0: a time that happens twice (fall back) means its first occurrence; a time skipped
        # by spring forward falls the length of the gap later (02:30 -> 03:30).
        return datetime.combine(d, time(h, m), tzinfo=tz).astimezone(timezone.utc)

    today = at(local.date())
    if today > now:
        return at(local.date() - timedelta(days=1)), today
    return today, at(local.date() + timedelta(days=1))


def ms(value: datetime) -> int:
    return int(value.timestamp() * 1000)


# ───────────────────────────── facts (SQL) ─────────────────────────────
@dataclass
class Coverage:
    """What the stored history can vouch for, per resource."""
    permitted: bool = True
    synced_at: datetime | None = None          # last successful sync of the resource
    stale: bool = False
    earliest_ms: int | None = None             # earliest requested history (any interval)
    gaps: list[tuple[int, int]] = field(default_factory=list)
    queued: list[tuple[int, int]] = field(default_factory=list)   # requested import still running

    def covers(self, start: datetime, end: datetime) -> str:
        """``verified`` | ``importing`` | ``gaps`` | ``not_imported`` | ``pending`` | ``not_permitted``."""
        if not self.permitted:
            return "not_permitted"
        if self.synced_at is None:
            return "pending"
        a, b = ms(start), ms(end)
        if any(f < b and t > a for f, t in self.queued):
            return "importing"
        if any(f < b and t > a for f, t in self.gaps):
            return "gaps"
        if self.earliest_ms is None or self.earliest_ms > a:
            return "not_imported"
        return "verified"


@dataclass
class Facts:
    now: datetime
    currency: str | None
    account_created_at: datetime | None
    balance: Decimal | None = None
    equity: Decimal | None = None
    floating: Decimal | None = None
    summary_at: datetime | None = None
    summary_stale: bool = False
    positions: list[dict] | None = None
    quotes: dict[str, str] = field(default_factory=dict)      # symbol -> quote currency, when the broker listed it
    closed: Coverage = field(default_factory=Coverage)
    ledgers: Coverage = field(default_factory=Coverage)
    day: dict = field(default_factory=dict)          # aggregates for the dashboard day
    firm_day: dict | None = None                     # aggregates since the firm reset (to summary time)
    all_trades: dict = field(default_factory=dict)
    cash: list[dict] = field(default_factory=list)   # non-trade ledger rows, oldest first
    fees: dict | None = None                         # COMMISSION/SWAP ledger totals vs the closed trades' own fees
    cash_truncated: bool = False
    peak: dict | None = None                         # trade-only running totals, when asked for
    reset: dict | None = None                        # readings and positions around the firm reset
    firm_reset_enabled: bool = False                 # limited rollout: this connection is the listed pilot
    broker_name: str | None = None
    profile: dict | None = None
    setup_enabled: bool = False
    history_interval: int = 120
    # Additional evidence for the static floor only. Missing evidence fails closed.
    floor_inputs_fresh: bool = False
    first_trade_open: datetime | None = None
    floor_charges: list[dict] = field(default_factory=list)
    charge_totals: dict | None = None
    dashboard_owner: bool = False
    dashboard_entry: dict | None = None
    member_reset: bool = False
    reviewed_reset: str | None = None
    evaluation_hold: str | None = None


def _trade_agg(row) -> dict:
    return {"net": D(row["net"]) or Decimal(0), "entries": int(row["entries"] or 0), "positions": int(row["positions"] or 0),
            "unvalued": int(row["unvalued"] or 0), "last": row.get("last")}


async def gather(conn, read_model, connection_id: int, user_id: str, *, tz: ZoneInfo, setup_enabled: bool) -> Facts | None:
    """Every stored fact the rows need. Returns None when the connection is not owned by the user."""
    params: dict[str, Any] = {"id": connection_id, "user": user_id}
    c = (await conn.execute(text("""
        SELECT c.id, c.account_currency, c.account_created_at, c.capabilities, c.platform_host, c.external_login, c.broker_name
        FROM mtapi_connections c WHERE c.id = :id AND c.user_id = :user AND c.status <> 'disconnected'"""), params)).mappings().first()
    if not c:
        return None
    from app.services.matchtrader_api import config
    from app.services.matchtrader_api.read_models import _freshness
    now = (await conn.execute(text("SELECT NOW()"))).scalar()
    fresh = _freshness(await read_model._states(conn, connection_id, user_id), c["capabilities"] or {}, now)
    f = Facts(now=now, currency=c["account_currency"], account_created_at=c["account_created_at"], setup_enabled=setup_enabled,
              history_interval=config.history_interval_seconds(), broker_name=c["broker_name"],
              firm_reset_enabled=config.firm_reset_enabled(c["id"], user_id))

    if fresh["summary"]["last_success_at"]:
        s = (await conn.execute(text("SELECT balance, equity, profit, fetched_at FROM mtapi_account_summary WHERE connection_id = :id"), params)).mappings().first()
        if s:
            f.balance, f.equity, f.floating, f.summary_at = D(s["balance"]), D(s["equity"]), D(s["profit"]), s["fetched_at"]
            f.summary_stale = bool(fresh["summary"].get("is_stale"))
    if fresh["positions"]["last_success_at"]:
        rows = (await conn.execute(text("""SELECT external_id, symbol, alias, side, volume, open_price, current_price, sl_price, profit, open_time, net_profit, commission, swap
                                            FROM mtapi_positions WHERE connection_id = :id ORDER BY open_time NULLS LAST, external_id"""), params)).mappings().all()
        f.positions = [dict(r) for r in rows]
        if f.positions and (await conn.execute(text("SELECT to_regclass('mtapi_market_symbols') IS NOT NULL"))).scalar():
            q = (await conn.execute(text("""SELECT symbol, quote_currency FROM mtapi_market_symbols
                                             WHERE connection_id = :id AND quote_currency IS NOT NULL"""), params)).all()
            f.quotes = {r[0]: r[1].upper() for r in q}

    for name, cov in (("closed_positions", f.closed), ("ledgers", f.ledgers)):
        st = fresh[name]
        cov.permitted = st.get("status") != "not_permitted"
        cov.synced_at = _parse_dt(st.get("last_success_at"))
        cov.stale = bool(st.get("is_stale"))
    ivs = (await conn.execute(text("""
        SELECT resource, status, kind, range_from, range_to FROM mtapi_history_intervals
        WHERE connection_id = :id AND resource IN ('closed_positions', 'ledgers')
          AND (status = 'gap' OR (status = 'queued' AND kind = 'backfill'))
        UNION ALL
        SELECT resource, 'earliest', NULL, MIN(range_from), NULL FROM mtapi_history_intervals
        WHERE connection_id = :id AND resource IN ('closed_positions', 'ledgers') AND status <> 'cancelled' GROUP BY resource
        LIMIT 1000"""), params)).mappings().all()
    f.floor_inputs_fresh = len(ivs) < 1000 and all(
        fresh[name]["status"] == "fresh" and not fresh[name].get("last_error")
        and (stamp := _parse_dt(fresh[name]["last_success_at"])) is not None and stamp <= now
        for name in ("summary", "positions", "closed_positions", "ledgers")
    )
    for r in ivs:
        cov = f.closed if r["resource"] == "closed_positions" else f.ledgers
        if r["status"] == "earliest":
            cov.earliest_ms = int(r["range_from"]) if r["range_from"] is not None else None
        elif r["status"] == "gap":
            cov.gaps.append((int(r["range_from"]), int(r["range_to"])))
        else:
            cov.queued.append((int(r["range_from"]), int(r["range_to"])))

    profile = None
    if setup_enabled:
        row = (await conn.execute(text("""SELECT data FROM account_setup_profiles WHERE user_id = :user AND provider = 'matchtrader_api'
                                           AND platform_host = :h AND external_login = :l"""),
                                  {**params, "h": c["platform_host"], "l": c["external_login"]})).mappings().first()
        profile = dict(row["data"]) if row and row["data"] else None
    f.profile = profile
    bind_member_reset(f, connection_id, user_id)
    if profile and not f.firm_reset_enabled and (profile.get("firmRules") or {}).get("overallRef") == "lower":
        from app.routers.discipline import is_single_founder
        f.dashboard_owner = is_single_founder(user_id)
        window = dashboard_window(f)
        if window:
            saved = (await conn.execute(text("""
                SELECT firm_opening_equity, firm_entered_at FROM mtapi_firm_day_references
                WHERE connection_id=:id AND firm_day=:day AND firm_shown_at=:source
                AND firm_opening_balance IS NULL"""),
                {**params, "day": window[1].date(), "source": DASHBOARD_SOURCE})).mappings().first()
            if saved:
                f.dashboard_entry = dict(saved)

    _, d0, d1 = local_day(now, tz)
    fr = (profile or {}).get("firmRules") or {}
    f0 = None
    rz = zone(fr.get("dailyResetZone"))
    if fr.get("dailyLoss") and fr.get("dailyReset") and rz:
        f0, _ = last_reset(now, rz, fr["dailyReset"])
    cut = f.summary_at or now
    agg = (await conn.execute(text("""
        SELECT COUNT(*) FILTER (WHERE close_time >= :d0 AND close_time < :d1) AS d_entries,
               COUNT(DISTINCT position_id) FILTER (WHERE close_time >= :d0 AND close_time < :d1) AS d_positions,
               COALESCE(SUM(net_profit) FILTER (WHERE close_time >= :d0 AND close_time < :d1), 0) AS d_net,
               COUNT(*) FILTER (WHERE close_time >= :d0 AND close_time < :d1 AND net_profit IS NULL) AS d_unvalued,
               MAX(close_time) FILTER (WHERE close_time >= :d0 AND close_time < :d1) AS d_last,
               COUNT(*) FILTER (WHERE close_time >= :f0 AND close_time <= :cut) AS f_entries,
               COUNT(DISTINCT position_id) FILTER (WHERE close_time >= :f0 AND close_time <= :cut) AS f_positions,
               COALESCE(SUM(net_profit) FILTER (WHERE close_time >= :f0 AND close_time <= :cut), 0) AS f_net,
               COUNT(*) FILTER (WHERE close_time >= :f0 AND close_time <= :cut AND net_profit IS NULL) AS f_unvalued,
               COALESCE(SUM(LEAST(COALESCE(commission, 0), 0) + LEAST(COALESCE(swap, 0), 0))
                        FILTER (WHERE close_time >= :f0 AND close_time <= :cut), 0) AS f_fee_debits,
               COALESCE(SUM(GREATEST(COALESCE(commission, 0), 0) + GREATEST(COALESCE(swap, 0), 0))
                        FILTER (WHERE close_time >= :f0 AND close_time <= :cut), 0) AS f_fee_credits,
               COUNT(*) AS a_entries, COUNT(DISTINCT position_id) AS a_positions, COALESCE(SUM(net_profit), 0) AS a_net,
               COUNT(*) FILTER (WHERE net_profit IS NULL) AS a_unvalued, MAX(close_time) AS a_last,
               COALESCE(SUM(COALESCE(commission, 0) + COALESCE(swap, 0)), 0) AS a_fees,
               COALESCE(SUM(LEAST(COALESCE(commission, 0), 0) + LEAST(COALESCE(swap, 0), 0)), 0) AS a_fee_debits,
               COALESCE(SUM(GREATEST(COALESCE(commission, 0), 0) + GREATEST(COALESCE(swap, 0), 0)), 0) AS a_fee_credits,
               COUNT(*) FILTER (WHERE net_profit IS NOT NULL AND (profit IS NULL OR commission IS NULL OR swap IS NULL OR
                   net_profit <> profit + commission + swap)) AS a_fees_unproven,
               CASE WHEN COUNT(*) FILTER (WHERE open_time IS NULL OR open_time > close_time) = 0
                    THEN MIN(open_time) END AS first_trade_open
        FROM mtapi_closed_positions WHERE connection_id = :id"""),
        {**params, "d0": d0, "d1": d1, "f0": f0 or datetime.max.replace(tzinfo=timezone.utc), "cut": cut})).mappings().first()
    pick = lambda p: _trade_agg({"net": agg[p + "_net"], "entries": agg[p + "_entries"], "positions": agg[p + "_positions"],
                                  "unvalued": agg[p + "_unvalued"], "last": agg.get(p + "_last")})
    f.day = {**pick("d"), "date": local_day(now, tz)[0], "start": d0, "end": d1}
    f.all_trades = pick("a")
    f.first_trade_open = agg.get("first_trade_open")
    if f0:
        f.firm_day = {**pick("f"), "start": f0, "cut": cut,
                      "trade_fee_debits": D(agg["f_fee_debits"]) or Decimal(0), "trade_fee_credits": D(agg["f_fee_credits"]) or Decimal(0)}

    rows = (await conn.execute(text(f"""SELECT external_id, entry_type, amount, entry_time FROM mtapi_ledgers
                                         WHERE connection_id = :id AND (entry_type IS NULL OR UPPER(entry_type) NOT IN ('CLOSE_POSITION', 'COMMISSION', 'SWAP'))
                                         ORDER BY entry_time, external_id LIMIT {MAX_CASH_ROWS + 1}"""), params)).mappings().all()
    f.cash = [{"id": r["external_id"], "type": (r["entry_type"] or "").upper(), "amount": D(r["amount"]), "at": r["entry_time"]} for r in rows[:MAX_CASH_ROWS]]
    f.cash_truncated = len(rows) > MAX_CASH_ROWS
    # Fee rows as one total (no row cap): however many there are, they never crowd real cash out of the list above.
    fee = (await conn.execute(text("""SELECT COUNT(*) AS n, COALESCE(SUM(amount), 0) AS total, MIN(entry_time) AS first, MAX(entry_time) AS last,
                                              COALESCE(SUM(amount) FILTER (WHERE amount < 0), 0) AS debits,
                                              COALESCE(SUM(amount) FILTER (WHERE amount > 0), 0) AS credits,
                                              COUNT(*) FILTER (WHERE entry_time >= :f0 AND entry_time <= :cut) AS f_n,
                                              COALESCE(SUM(amount) FILTER (WHERE amount < 0 AND entry_time >= :f0 AND entry_time <= :cut), 0) AS f_debits,
                                              COALESCE(SUM(amount) FILTER (WHERE amount > 0 AND entry_time >= :f0 AND entry_time <= :cut), 0) AS f_credits
                                       FROM mtapi_ledgers WHERE connection_id = :id AND UPPER(entry_type) IN ('COMMISSION', 'SWAP')"""),
                             {**params, "f0": f0 or datetime.max.replace(tzinfo=timezone.utc), "cut": cut})).mappings().first()
    f.fees = {"rows": int(fee["n"] or 0), "ledger": D(fee["total"]) or Decimal(0), "first": fee["first"], "last": fee["last"],
              "trades": D(agg["a_fees"]) or Decimal(0), "unproven": int(agg["a_fees_unproven"] or 0),
              "ledger_debits": D(fee["debits"]) or Decimal(0), "ledger_credits": D(fee["credits"]) or Decimal(0),
              "trade_debits": D(agg["a_fee_debits"]) or Decimal(0), "trade_credits": D(agg["a_fee_credits"]) or Decimal(0)}
    if f.firm_day is not None:
        f.firm_day.update(fee_rows=int(fee["f_n"] or 0), fee_row_debits=D(fee["f_debits"]) or Decimal(0),
                          fee_row_credits=D(fee["f_credits"]) or Decimal(0))
    if fr.get("overallRef") == "lower" and f.fees["rows"]:
        postings = (await conn.execute(text("""SELECT external_id, entry_type, amount, entry_time FROM mtapi_ledgers
            WHERE connection_id = :id AND UPPER(entry_type) IN ('COMMISSION','SWAP')
            ORDER BY entry_time, external_id LIMIT :cap"""), {**params, "cap": MAX_CASH_ROWS + 1})).mappings().all()
        f.floor_charges = [{"id": r["external_id"], "type": r["entry_type"].upper(),
                            "amount": D(r["amount"]), "at": r["entry_time"]} for r in postings]
    if (fr.get("overallRef") == "lower" and not f.cash_truncated
            and any(c["amount"] for c in f.floor_charges)):
        # Group by exact signed value and kind. A missing or inconsistent fill
        # component cannot corroborate a separately booked fee.
        totals = (await conn.execute(text("""
            SELECT kind, fee, COUNT(*) AS n,
                   BOOL_AND(COALESCE(net_profit = profit + commission + swap, FALSE)) AS valid
            FROM mtapi_closed_positions
            CROSS JOIN LATERAL (VALUES ('COMMISSION', commission), ('SWAP', swap)) fees(kind, fee)
            WHERE connection_id=:id GROUP BY kind, fee LIMIT :cap"""),
            {**params, "cap": MAX_CASH_ROWS + 3})).mappings().all()
        if len(totals) <= MAX_CASH_ROWS + 2 and all(r["valid"] for r in totals):
            f.charge_totals = {(r["kind"], r["fee"]): r["n"] for r in totals if r["fee"]}

    daily_base = (fr.get("dailyLoss") or {}).get("base")
    uses_opening_equity = daily_base == "sod_equity" or (daily_base == "starting" and fr.get("dailyFrom") == "sod_equity")
    if f0 and (uses_opening_equity or (daily_base == "sod_higher" and f.firm_reset_enabled)):
        f.reset = await reset_facts(conn, params, f0, cut, firm_day(f0, rz))
        if uses_opening_equity:
            # The historical cash list is capped. Read this session directly, including
            # the short pre-reset window used to adjust a nearby equity observation.
            moves = (await conn.execute(text("""SELECT entry_type, amount, entry_time FROM mtapi_ledgers
                WHERE connection_id=:id AND entry_time BETWEEN :lo AND :cut
                AND COALESCE(UPPER(entry_type), '') <> 'CLOSE_POSITION'
                ORDER BY entry_time"""), {**params, "lo": f0 - ESTIMATE_WINDOW, "cut": cut})).mappings()
            f.reset["session_moves"] = [{"type": (r["entry_type"] or "").upper(), "amount": D(r["amount"]),
                                         "at": r["entry_time"]} for r in moves]
        if uses_opening_equity and fresh["positions"].get("is_stale"):
            f.reset["open_unknown"] = True

    if (fr.get("overall") and fr.get("overallMode") == "trailing" and fr.get("overallRef") == "balance") and f.balance is not None:
        # Trade results only, in close-time order (uid breaks ties): cash is taken out in Python.
        p = (await conn.execute(text("""
            WITH run AS (
                SELECT close_time AS t, net_profit AS a,
                       SUM(net_profit) OVER (ORDER BY close_time, uid ROWS UNBOUNDED PRECEDING) AS cum
                FROM mtapi_closed_positions WHERE connection_id = :id AND close_time <= :cut)
            SELECT COALESCE(SUM(a), 0) AS total, COUNT(*) FILTER (WHERE a IS NULL) AS nulls, COUNT(*) AS events, MAX(cum) AS max_cum,
                   (SELECT t FROM run ORDER BY cum DESC, t LIMIT 1) AS peak_at FROM run"""), {**params, "cut": cut})).mappings().first()
        f.peak = {"total": D(p["total"]) or Decimal(0), "nulls": int(p["nulls"] or 0), "events": int(p["events"] or 0),
                  "max_cum": D(p["max_cum"]), "peak_at": p["peak_at"]}
    f.evaluation_hold = await fundingpips_hold(conn, f, connection_id, user_id)
    return f


def firm_day(reset_at: datetime, tz: ZoneInfo) -> date:
    """The firm day a reset opens. A reset at or after noon local time (e.g. 17:00 New York) opens the
    next calendar day's session; an earlier one (e.g. 00:00) opens the same day."""
    local = reset_at.astimezone(tz)
    return local.date() + timedelta(days=1) if local.hour >= 12 else local.date()


async def reset_facts(conn, params: dict, reset_at: datetime, cut: datetime, day: date) -> dict:
    """The nearest balance/equity readings on each side of the reset, how many positions were open
    across it, and any opening figures the trader entered from the firm's dashboard. One statement."""
    r = (await conn.execute(text("""
        SELECT
          (SELECT row_to_json(b) FROM (SELECT observed_at, balance, equity, open_positions FROM mtapi_balance_samples
             WHERE connection_id = :id AND observed_at <= :r AND observed_at > :lb ORDER BY observed_at DESC LIMIT 1) b) AS before,
          (SELECT row_to_json(a) FROM (SELECT observed_at, balance, equity, open_positions FROM mtapi_balance_samples
             WHERE connection_id = :id AND observed_at > :r AND observed_at <= :cut ORDER BY observed_at ASC LIMIT 1) a) AS after,
          (SELECT COUNT(*) FROM mtapi_positions WHERE connection_id = :id AND open_time < :r) AS open_now,
          (SELECT COUNT(*) FROM mtapi_positions WHERE connection_id = :id AND open_time IS NULL) AS open_now_unknown,
          (SELECT COUNT(DISTINCT position_id) FROM mtapi_closed_positions WHERE connection_id = :id AND close_time > :r AND open_time < :r) AS closed_across,
          (SELECT COUNT(*) FROM mtapi_closed_positions WHERE connection_id = :id AND close_time > :r AND open_time IS NULL) AS closed_unknown,
          (SELECT row_to_json(e) FROM (SELECT status, source, reference_at, gap_seconds, opening_balance, opening_equity, baseline,
                  positions_open_at_reset, computed_at, firm_opening_balance, firm_opening_equity, firm_shown_at, firm_entered_at
             FROM mtapi_firm_day_references WHERE connection_id = :id AND firm_day = :day) e) AS stored"""),
        {**params, "r": reset_at, "lb": reset_at - SAMPLE_LOOKBACK, "cut": cut, "day": day})).mappings().first()

    def sample(js):
        if not js:
            return None
        return {"at": _parse_dt(js["observed_at"]), "balance": D(js["balance"]), "equity": D(js["equity"]), "open_positions": js.get("open_positions")}
    st = r["stored"] or {}
    # A manually checked dashboard floor never becomes an automatic reset record.
    firm = st if st.get("firm_entered_at") and st.get("firm_shown_at") != DASHBOARD_SOURCE else None
    return {"reset_at": reset_at, "firm_day": day, "before": sample(r["before"]), "after": sample(r["after"]),
            "open_across": int(r["open_now"] or 0) + int(r["closed_across"] or 0),
            "open_unknown": int(r["open_now_unknown"] or 0) + int(r["closed_unknown"] or 0),
            "firm": ({"balance": D(firm.get("firm_opening_balance")), "equity": D(firm.get("firm_opening_equity")),
                      "shown_at": firm.get("firm_shown_at"), "entered_at": _parse_dt(firm.get("firm_entered_at"))} if firm else None),
            # What the sync worker last recorded for this firm day (None before its first record).
            "stored": ({"status": st["status"], "source": st.get("source"), "at": _parse_dt(st.get("reference_at")), "gap_seconds": st.get("gap_seconds"),
                        "opening_balance": D(st.get("opening_balance")), "opening_equity": D(st.get("opening_equity")), "amount": D(st.get("baseline")),
                        "positions_open_at_reset": st.get("positions_open_at_reset"), "recorded_at": _parse_dt(st.get("computed_at"))}
                       if st.get("status") else None)}


def _parse_dt(value) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


# ───────────────────────────── cash ─────────────────────────────
def is_cash_entry_type(entry_type: str | None) -> bool:
    return (entry_type or "").upper() not in TRADE_LEDGER_TYPES


FEE_RESIDUAL_TYPE = "COMMISSION/SWAP (not in trade results)"


def fee_check(f: Facts) -> tuple[dict | None, dict | None]:
    """(summary, unrecognised entry or None) for the COMMISSION/SWAP ledger rows.

    The rows carry no position id, so a single row can't be tied to a trade. Their total can, when the
    trades are evidence: every closed trade has a net result, and each net result is its profit plus
    commission plus swap. Both totals are compared in whole cents (Decimal, half-up), separately from
    the balance tolerance, so a one-cent difference is never absorbed. Outcomes:

    * ``in_trade_results`` - the rows' charges equal the trades' charges and the rows' credits equal the
      trades' credits, each in whole cents: the rows restate fees already inside the trade results; left
      out. The net totals must agree too: equal nets alone, or equal rounded charges and credits alone, are
      not a match.
    * ``unmatched`` - the rows' debits (charges) exceed the trades' debits and the credits agree exactly:
      the extra charge is in the ledger rows themselves (a standalone fee, or a fee on a position still
      open). It can't be tied to a row, so it stays in the balance as one unrecognised entry dated at
      the latest fee row, and every figure measured across it is Unconfirmed.
    * ``unresolved`` - any other difference: the trades carry fees or credits the rows don't list, or
      both sides are off. Debits and credits are compared separately, so a shortfall of credits is never
      read as a charge (nor a shortfall of charges as a credit). No entry is created, the reconstructed
      balance is not adjusted, and the reconciliation reports it as a gap.
    * ``insufficient_evidence`` - some trade has no net result or no fee breakdown, so the trades prove
      nothing about the rows. Keep their amount visible for warnings only. The net result may already
      include it, so reconciliation must never book the amount again."""
    fees = f.fees
    if not fees or not fees.get("rows"):
        return None, None
    ledger = fees["ledger"].quantize(CENT, rounding=ROUND_HALF_UP)
    trades = fees["trades"].quantize(CENT, rounding=ROUND_HALF_UP)
    unproven = int(fees.get("unproven") or 0)
    no_result = int((f.all_trades or {}).get("unvalued") or 0)
    summary = {"rows": fees["rows"], "ledger_amount": money(ledger), "in_trade_results": money(trades)}
    if unproven or no_result:
        summary.update(status="insufficient_evidence", unmatched_amount=money(ledger))
        if unproven:
            summary["trades_without_fee_breakdown"] = unproven
        if no_result:
            summary["trades_without_result"] = no_result
        left = ledger
    else:
        left = ledger - trades
        # The net, the charges and the credits must each agree in whole cents. Equal nets alone never match (-7/+7 against -2/+2),
        # and neither do equal rounded charges and credits alone (-1.004/+0.006 against -0.996/+0.014 round alike, but net -1.00 vs -0.98).
        cents = lambda key, fallback: (fees.get(key, fallback) or Decimal(0)).quantize(CENT, rounding=ROUND_HALF_UP)
        debits = cents("ledger_debits", min(fees["ledger"], Decimal(0))) - cents("trade_debits", min(fees["trades"], Decimal(0)))
        credits = cents("ledger_credits", max(fees["ledger"], Decimal(0))) - cents("trade_credits", max(fees["trades"], Decimal(0)))
        if left == 0 and debits == 0 and credits == 0:
            status = "in_trade_results"
        else:
            status = "unmatched" if debits < 0 and credits == 0 and debits == left else "unresolved"
            summary["by_sign"] = {"debits_unmatched": money(debits), "credits_unmatched": money(credits)}
        summary.update(status=status, unmatched_amount=money(left))
        if status != "unmatched":
            return summary, None
    return summary, {"id": None, "type": FEE_RESIDUAL_TYPE, "amount": left, "at": fees["last"], "first_at": fees["first"], "fee_residual": True,
                     "warning_only": summary["status"] == "insufficient_evidence"}


def fee_attribution(f: Facts) -> dict | None:
    """Whether the fees booked since today's reset can be attributed to today, for the figures rebuilt from
    today's trade results (the start-of-day balance is the broker balance less today's trade results and
    cash). None when they can; otherwise what is known, for the row to show.

    The COMMISSION/SWAP rows carry no position id. The broker may book a trade's fee as a row before the
    trade closes (an overnight swap on the day it accrues) and then report the trade's net result, fee
    included, on the day it closes; or the rows may only restate the fee at close. Matching totals over
    the account's whole history don't say which: they agree either way. The two readings give the same
    start of day only when the rows booked since the reset equal the fees inside the trades closed since
    the reset, charges and credits each in whole cents. Otherwise the opening balance, and the loss counted
    from today's trade results, could be off by the difference, so neither is confirmed. With no fee rows at
    all there is nothing to attribute. When the trades carry no fee breakdown (``insufficient_evidence``) any
    fee row or closed trade since the reset leaves it open."""
    fees, fd = f.fees, f.firm_day
    if not fees or not fees.get("rows") or not fd:
        return None
    raw = lambda key: fd.get(key) or Decimal(0)
    cent = lambda value: value.quantize(CENT, rounding=ROUND_HALF_UP)
    rows = int(fd.get("fee_rows") or 0)
    # As in fee_check: the charges, the credits and the net must each agree in whole cents, every one rounded from the
    # stored (unrounded) amounts. Charges and credits that round alike can still net to a different cent
    # (-1.004/+0.006 against -0.996/+0.014: -1.00/+0.01 both ways, but net -1.00 against -0.98).
    rows_net = cent(raw("fee_row_debits") + raw("fee_row_credits"))
    trades_net = cent(raw("trade_fee_debits") + raw("trade_fee_credits"))
    summary, _ = fee_check(f)
    evidence = (summary or {}).get("status") != "insufficient_evidence"
    if (evidence and cent(raw("fee_row_debits")) == cent(raw("trade_fee_debits"))
            and cent(raw("fee_row_credits")) == cent(raw("trade_fee_credits")) and rows_net == trades_net):
        return None
    if not evidence and not rows and not fd.get("entries"):
        return None
    return {"rows_since_reset": rows, "rows_amount_since_reset": money(rows_net),
            "in_trade_results_since_reset": money(trades_net) if evidence else None,
            "difference": money(rows_net - trades_net) if evidence else None,
            # The difference before rounding, as stored (sub-cent amounts are kept), so a cent-level mismatch shows its source.
            "unrounded_difference": str((raw("fee_row_debits") + raw("fee_row_credits")) - (raw("trade_fee_debits") + raw("trade_fee_credits"))) if evidence else None,
            "fee_status": (summary or {}).get("status")}


FEE_ATTRIBUTION_WHY = ("Commission or swap entries booked since today's reset don't match the fees inside the trades closed since "
                       "the reset, so TaliTrade can't tell which day they belong to. Today's opening balance and the loss counted "
                       "from today's trade results can't be confirmed.")


def _kind(entry: dict) -> str:
    t = entry["type"]
    if "DEPOSIT" in t:
        return "deposit"
    if "WITHDRAW" in t:
        return "withdrawal"
    return "other"


@dataclass
class Cash:
    """The account's non-trade balance changes: the opening credit (funding), later deposits and
    withdrawals (``flows``), and entries whose meaning is unknown (``unknown``).

    Unknown entries are never treated as cash: TaliTrade can't tell whether they are a deposit, a
    fee or a correction, so they stay in the balance and every figure they touch is unconfirmed,
    with the amount reported so the trader can see what is unexplained. A ledger id seen twice is
    counted once."""
    funding: dict | None
    flows: list[dict]
    truncated: bool
    unknown: list[dict] = field(default_factory=list)
    funding_basis: str | None = None     # "deposit_type" | "starting_size_match"
    duplicates: int = 0
    opened: datetime | None = None       # the opening credit's time, else the account opening
    ambiguous_opening: dict | None = None  # a deposit that may be the opening credit; counted neither way (also in ``unknown``)
    fees: dict | None = None             # fee_check summary of the COMMISSION/SWAP rows

    def after(self, since: datetime | None) -> list[dict]:
        return [c for c in self.flows if since is None or c["at"] > since]

    def unknown_after(self, since: datetime | None) -> list[dict]:
        """Unknown entries a figure measured from ``since`` depends on. Measured from the opening,
        that is every one of them, including any booked at or before the opening itself."""
        if since is None or (self.opened is not None and since <= self.opened):
            return list(self.unknown)
        return [c for c in self.unknown if c["at"] > since]


def cash_of(f: Facts, size: Decimal | None = None) -> Cash:
    """Split the ledger. The opening credit is the first positive DEPOSIT within FUNDING_WINDOW of
    the account opening. A Match-Trader account may report its opening balance under another type;
    such an entry is the opening credit only when its meaning is verified: it is the earliest
    ledger entry, positive, within the funding window, its amount is exactly the starting size the
    trader saved, and the ledger history is imported back to the opening (so nothing came before)."""
    seen: set = set()
    rows: list[dict] = []
    dupes = 0
    for c in f.cash:
        if not is_cash_entry_type(c["type"]):
            continue                       # a trade's settlement or fee, already in its netProfit
        if c["id"] is not None and c["id"] in seen:
            dupes += 1
            continue
        seen.add(c["id"])
        rows.append(c)
    created = f.account_created_at
    funding, basis = None, None
    if created is not None:
        in_window = [c for c in rows if (c["amount"] or 0) > 0 and c["at"] <= created + FUNDING_WINDOW]
        funding = next((c for c in in_window if _kind(c) == "deposit"), None)
        if funding is not None:
            basis = "deposit_type"
        elif (config.ledger_opening_match_enabled() and size is not None and rows and in_window and rows[0] is in_window[0] and _kind(rows[0]) == "other"
              and rows[0]["amount"] == size and f.ledgers.covers(created, f.summary_at or f.now) == "verified"):
            funding, basis = rows[0], "starting_size_match"
    # No opening credit identified, yet the very first entry of complete history is a deposit: it may
    # be the opening credit booked outside the funding window, or the account's opening time may be
    # unknown. Its type and timing don't settle it (and a matching amount alone never would), so it is
    # counted neither way: not subtracted as later cash, not taken as the opening. Every figure it
    # touches stays Unconfirmed, with no percentage and no breach.
    ambiguous = None
    if (funding is None and rows and _kind(rows[0]) == "deposit" and (rows[0]["amount"] or 0) > 0
            and (created is None or f.ledgers.covers(created, f.summary_at or f.now) == "verified")):
        ambiguous = {**rows[0], "ambiguous_opening": True}
        rows = [ambiguous] + rows[1:]
    rest = [c for c in rows if c is not funding]
    unknown = [c for c in rest if _kind(c) == "other" or c is ambiguous]
    fee_summary, residual = fee_check(f)
    if residual is not None:
        unknown = sorted(unknown + [residual], key=lambda c: c["at"])
    return Cash(funding, [c for c in rest if _kind(c) != "other" and c is not ambiguous], f.cash_truncated,
                unknown=unknown, funding_basis=basis, duplicates=dupes,
                opened=funding["at"] if funding else created, ambiguous_opening=ambiguous, fees=fee_summary)


def _current_history(f: Facts, resource: Coverage, *, since: datetime | None = None) -> bool:
    """Coverage describes imported ranges. Require recent successful reads separately."""
    stamp = resource.synced_at
    return bool(stamp and not resource.stale and stamp <= f.now
                and (since is None or stamp >= since)
                and ((f.summary_at or f.now) - stamp).total_seconds() <= f.history_interval + HISTORY_LAG_GRACE)


def cash_confirmed(f: Facts, cash: Cash, since: datetime | None) -> tuple[bool, str | None]:
    """Whether every deposit/withdrawal after ``since`` is known: ledger history imported from
    ``since`` (or the account opening) to the balance time, nothing truncated, no unknown types."""
    start = since or f.account_created_at
    if start is None:
        return False, "opening_unknown"
    state = f.ledgers.covers(start, f.summary_at or f.now)
    if state != "verified":
        return False, state
    if not _current_history(f, f.ledgers, since=start):
        return False, "ledger_delayed"
    if cash.truncated:
        return False, "too_many"
    pending = cash.unknown_after(since)
    if cash.ambiguous_opening is not None and any(c is cash.ambiguous_opening for c in pending):
        return False, "opening_unidentified"
    if pending:
        return False, "unknown_type"
    return True, None


def flow_sum(entries: list[dict]) -> Decimal:
    return sum((c["amount"] or Decimal(0) for c in entries), Decimal(0))


# ───────────────────────────── building the view ─────────────────────────────
def action(label: str, kind: str = "flow", flow: str | None = None, step: str | None = None) -> dict:
    out = {"id": kind, "label": label}
    if flow:
        out["flow"] = flow
    if step:
        out["step"] = step
    return out


ACT_SIZE = lambda: action("Add starting size", flow="basics", step="size")
ACT_IMPORT = lambda: action("Import trade history", kind="import")


def entered(e: dict | None) -> dict | None:
    if not e:
        return None
    return {"value": str(e.get("value")), "unit": e.get("unit"), "base": e.get("base")}


def resolve(e: dict, bases: dict[str, Decimal | None]) -> tuple[Decimal | None, Decimal | None, str | None]:
    """(amount, percent of its base, missing base id). The entry itself is never rewritten."""
    value, base_id = D(e.get("value")), e.get("base")
    base = bases.get(base_id) if base_id else None
    if e.get("unit") == "amount":
        return value, (value / base * 100 if base else None), None
    if base is None:
        return None, value, base_id or "unknown"
    return value * base / 100, value, None


def _status_limit(used: Decimal, limit: Decimal) -> tuple[str, str, str]:
    if used > limit:
        return "breached", "Limit breached", "red"
    if used == limit:
        return "limit_reached", "Limit reached", "red"
    if limit and used / limit >= NEAR_LIMIT:
        return "near", "Close to limit", "amber"
    return "within", "Within limit", "green"


def _fraction(part: Decimal, whole: Decimal) -> tuple[float, str | None]:
    if not whole:
        return 0.0, None
    ratio = part / whole
    return float(min(max(ratio, Decimal(0)), Decimal(1))), pct(ratio * 100)


def unavailable(row: dict, reason: str, act: dict | None = None, status: str = "unavailable", label: str = "Not measured") -> dict:
    row.update({"measurable": False, "status": status, "status_label": label, "tone": "neutral", "reason": reason})
    if act:
        row["action"] = act
    return row


UNCONFIRMED_WHY = {
    "ledger_delayed": "Waiting for current deposit and withdrawal history.",
    "importing": "Deposit and withdrawal history is still importing.",
    "not_imported": "Deposit and withdrawal history isn't imported back to this baseline yet.",
    "gaps": "Part of the deposit and withdrawal history could not be checked.",
    "pending": "Deposit and withdrawal history hasn't synced yet.",
    "not_permitted": "This token can't read deposits and withdrawals.",
    "too_many": "There are too many deposit and withdrawal entries to check here.",
    "unknown_type": "A balance entry of a type TaliTrade doesn't recognise was found.",
    "opening_unknown": "The broker didn't report when the account opened.",
    "opening_unidentified": "TaliTrade can't tell which ledger entry opened this account, so it isn't counted either way.",
    "phase_cash": "Cash moved during the evaluation; TaliTrade can't tell whether it was before this phase started.",
}


def unconfirm(row: dict, why: str) -> dict:
    """Figures are shown, but no settled status: the cash history behind them isn't complete."""
    row.update({"status": "unconfirmed", "status_label": "Unconfirmed", "tone": "neutral", "unconfirmed_reason": UNCONFIRMED_WHY.get(why, why)})
    if row.get("id") == "overall_drawdown" and why in UNCONFIRMED_WHY:
        row["measurement_issue"] = why
    if why == "not_imported" and "action" not in row:
        row["action"] = ACT_IMPORT()
    return row


def opening_note(row: dict, cash: Cash, start_note: str | None) -> dict:
    """Says which ledger entry was taken as the opening credit, so it is visibly counted once: it
    is the starting point the figure is measured from, never also a deposit taken out of it."""
    if start_note == "starting_size" and cash.funding is not None:
        row["opening"] = {"amount": money(cash.funding["amount"]), "at": iso(cash.funding["at"]), "basis": cash.funding_basis}
    return row


def unexplained(row: dict, entries: list[dict], f: Facts) -> dict:
    """An entry of unknown meaning touches this figure. The figure stays computed with the entry
    left in the balance, but it is never presented as settled: no status beyond Unconfirmed, no
    progress or usage percentage, and the amount is reported with what the figure would be if the
    entry were a deposit or withdrawal instead."""
    if not entries:
        return row
    amt = flow_sum(entries)
    info = {"count": len(entries), "amount": money(amt), "first_at": iso(entries[0]["at"]), "last_at": iso(entries[-1]["at"])}
    created = f.account_created_at
    opening = next((c for c in entries if c.get("ambiguous_opening")
                    or (created is not None and (c["amount"] or 0) > 0 and c["at"] <= created + FUNDING_WINDOW)), None)
    if opening is not None:
        # Booked when the account opened: possibly its opening balance. Until its type is confirmed it
        # is counted neither way, and no "if it were cash" figure is offered (that figure would subtract
        # the opening balance a second time, the very error this guards against).
        info["possible_opening"] = {"amount": money(opening["amount"]), "at": iso(opening["at"])}
    if row.get("measurable") and opening is None and not any(c.get("warning_only") for c in entries):
        if row.get("kind") == "target" and row.get("current") is not None:
            info["if_cash"] = {"current": money(D(row["current"]) - amt)}
        elif row.get("id") == "overall_drawdown" and row.get("remaining") is not None:
            info["if_cash"] = {"remaining": money(D(row["remaining"]) - amt), "used": money(max(D(row["used"]) + amt, Decimal(0)))}
    if row.get("measurable"):
        row.update({"fraction": None, "ratio_percent": None})
        if "current_percent" in row:
            row["current_percent"] = None
        row.pop("over_by", None)
    row["unexplained"] = info
    if row.get("status") != "unconfirmed":
        unconfirm(row, "unknown_type")
    return row


def reconcile(f: Facts, cash: Cash) -> dict:
    """The broker's balance against what the imported history adds up to. Every ledger id counts
    once; open positions are not in the balance and not counted. Gaps are listed, never assumed away."""
    created, end = f.account_created_at, f.summary_at or f.now
    deposits = [c for c in cash.flows if _kind(c) == "deposit"]
    withdrawals = [c for c in cash.flows if _kind(c) == "withdrawal"]
    t = f.all_trades or {}
    trades_net = t.get("net") or Decimal(0)
    gaps: list[str] = []
    if f.balance is None:
        gaps.append("no_balance")
    if created is None:
        gaps.append("opening_unknown")
    else:
        for name, cov in (("trades", f.closed), ("ledger", f.ledgers)):
            state = cov.covers(created, end)
            if state != "verified":
                gaps.append(f"{name}_{state}")
        if f.summary_at and f.closed.synced_at and f.ledgers.synced_at:
            if not all(_current_history(f, resource) for resource in (f.closed, f.ledgers)):
                gaps.append("history_behind_balance")
    if cash.truncated:
        gaps.append("ledger_truncated")
    if t.get("unvalued"):
        gaps.append("trades_without_result")
    if cash.funding is None:
        gaps.append("opening_credit_unverified")
    others = [c for c in cash.unknown if c is not cash.ambiguous_opening]     # an ambiguous opening deposit is "opening_credit_unverified"
    if others:
        gaps.append("unknown_entries")
    if cash.fees and cash.fees["status"] in ("unresolved", "insufficient_evidence"):
        gaps.append("fee_entries_unresolved")
    opening = cash.funding["amount"] if cash.funding else Decimal(0)
    # An incomplete trade breakdown cannot establish an additional debit or credit.
    booked = [c for c in cash.unknown if not c.get("warning_only")]
    # A single proven open swap is already reflected in live equity.
    # Charging it to closed history would manufacture a balance mismatch.
    # Keep the ledger unconfirmed until the opening credit is verified.
    if cash.ambiguous_opening and any(c.get("fee_residual") for c in booked):
        size = D((((f.profile or {}).get("size") or {}).get("amount")))
        if size and _static_funding_check(f, cash, size) == "matched_open_swap":
            booked = [c for c in booked if not (c.get("fee_residual") and c["amount"] == f.positions[0]["swap"])]
    rebuilt = opening + flow_sum(deposits) + flow_sum(withdrawals) + flow_sum(booked) + trades_net
    diff = (f.balance - rebuilt) if f.balance is not None else None
    adds_up = None if diff is None else abs(diff) < TOLERANCE
    coverage_gap = any(g for g in gaps if g not in ("unknown_entries", "opening_credit_unverified", "fee_entries_unresolved"))
    coverage_gap = coverage_gap or len(booked) != len(cash.unknown)
    status = "reconciled" if adds_up and not gaps else "mismatch" if adds_up is False and not coverage_gap else "incomplete"
    return {
        "status": status, "adds_up": adds_up, "gaps": gaps,
        "broker_balance": money(f.balance), "balance_at": iso(f.summary_at),
        "opening_credit": ({"amount": money(cash.funding["amount"]), "at": iso(cash.funding["at"]), "basis": cash.funding_basis} if cash.funding else None),
        "deposits": {"count": len(deposits), "amount": money(flow_sum(deposits))},
        "withdrawals": {"count": len(withdrawals), "amount": money(flow_sum(withdrawals))},
        "unknown": {"count": len(others), "amount": money(flow_sum(others)), "types": sorted({c["type"] or "" for c in others})[:5]},

        **({"fee_entries": cash.fees} if cash.fees else {}),
        "duplicates_ignored": cash.duplicates,
        "trades_net": money(trades_net), "reconstructed_balance": money(rebuilt), "difference": money(diff),
        # Match-Trader's account summary has no trade count, so the imported count can't be checked against the broker.
        "trade_count": {"closed_entries": int(t.get("entries") or 0), "positions": int(t.get("positions") or 0),
                        "without_result": int(t.get("unvalued") or 0), "broker_reported": None, "check": "not_available"},
    }


def _day_reconciles(f: Facts, row: dict) -> bool:
    """An old import gap must not veto an independently balanced firm day."""
    fd, rs = f.firm_day, f.reset
    ref = row.get("reference") or {}
    if (row["id"] != "daily_loss" or not fd or not rs or ref.get("status") != "verified"
            or not row.get("alert_eligible") or ref.get("reset_uncertain") or ref.get("reset_conflict")
            or fee_attribution(f) is not None or rs["reset_at"] != fd["start"]):
        return False
    reset = fd["start"]
    if not all(r.covers(reset, fd["cut"]) == "verified" and _current_history(f, r, since=reset)
               for r in (f.closed, f.ledgers)):
        return False
    # Do not use a stored reconstruction to prove itself. Require the
    # original broker observation or two equal readings straddling reset.
    opening = f.balance - fd["net"] - (D(row.get("cash_since_reset")) or Decimal(0))
    if ref.get("source") == "firm_record":
        firm = rs.get("firm") or {}
        return firm.get("balance") == opening and firm.get("equity") is not None
    if ref.get("source") != "history_no_open_positions" or rs.get("closed_unknown"):
        return False
    def matches(sample):
        return (sample and sample.get("open_positions") == 0 and
                sample["balance"] == sample["equity"] == opening and
                abs(sample["at"] - reset) <= timedelta(seconds=60))
    before, after = rs.get("before"), rs.get("after")
    return bool(matches(before) and (before["at"] == reset or matches(after)))


def build(f: Facts, tz_name: str) -> dict:
    out = {"currency": f.currency, "server_time": iso(f.now), "time_zone": tz_name, "definitions": DEFINITIONS,
           "features": {"firm_reset": bool(f.firm_reset_enabled)},
           "daily_pnl": daily_pnl(f, tz_name), "rows": [], "labels": [], "overview": None, "setup": "disabled"}
    p = (f.profile or {}) if f.setup_enabled else {}
    out["reconciliation"] = reconcile(f, cash_of(f, D((p.get("size") or {}).get("amount"))))
    if out["reconciliation"].get("fee_entries"):
        out["definitions"] = {**DEFINITIONS, "fee_entries": FEE_DEFINITION}
    rec = out["reconciliation"]
    # Coverage explains uncertainty, never a known balance difference.
    unsafe_balance = rec["adds_up"] is False
    if unsafe_balance:
        out["daily_pnl"].update(status="partial", coverage="gaps")
    if not f.setup_enabled:
        return out
    out["setup"] = "saved" if p.get("status") == "saved" else (p.get("status") or "new")
    if p.get("type") == "trial":
        out["overview"] = {"state": "no_target", "label": "E8 free trial"}
        return out
    rows, labels = rows_for(f, p)
    if f.evaluation_hold:
        out["evaluation_hold"] = f.evaluation_hold
        for i, row in enumerate(rows):
            if row["id"] == "daily_loss" or (f.evaluation_hold != "weekend" and
                    row["id"] in ("overall_drawdown", "phase_target")):
                safe = {k: row[k] for k in ("id", "group", "kind", "title", "source", "entered", "counted_from") if k in row}
                safe["measurement_issue"] = f.evaluation_hold
                rows[i] = unavailable(safe, FP_HOLDS[f.evaluation_hold])
    for r in rows:
        key = ROW_DEFINITION.get(r["id"])
        if r["id"] == "overall_drawdown":
            key = "trailing_drawdown" if r.get("mode") == "trailing" else "static_drawdown"
        if r.pop("definition_key", None):
            key = "daily_loss_higher"
        # Explicit on every row: only a verified, fresh daily reference can ever feed an alert.
        r.setdefault("alert_eligible", False)
        if unsafe_balance and not _day_reconciles(f, r) and (
            r["id"] in ("daily_loss", "overall_drawdown") or r.get("kind") == "target"
        ) and r.get("status") not in ("unavailable", "unconfirmed") and not r.get("measurement_issue"):
            unconfirm(r, "Daily warnings paused. The opening balance could not be verified independently."
                      if r["id"] == "daily_loss" else "Imported history does not match the broker balance. Check missing or duplicate entries.")
            r["alert_eligible"] = False
            r.update(measurement_issue="balance_mismatch", fraction=None, ratio_percent=None)
        if r.get("dashboard_day"):
            out["definitions"] = {**out["definitions"], "dashboard_daily": "Current broker equity minus the daily threshold entered from FundingPips. Monitoring only. Expires at the earlier winter cutoff."}
            key = "dashboard_daily"
        if key:
            r["definition"] = key
    out["rows"], out["labels"] = rows, labels
    out["overview"] = overview(p, rows)
    return out


# ── Daily P&L ──
def daily_pnl(f: Facts, tz_name: str) -> dict:
    d = f.day
    cov = f.closed.covers(d["start"], min(d["end"], f.now))
    out = {"basis": "realized_net", "date": d["date"].isoformat(), "time_zone": tz_name, "day_start": iso(d["start"]), "day_end": iso(d["end"]),
           "closed_entries": d["entries"], "positions": d["positions"], "entries_without_result": d["unvalued"],
           "checked_through": iso(f.closed.synced_at), "open_pnl": money(f.floating), "coverage": cov}
    if cov in ("not_permitted", "pending"):
        out.update(value=None, status=cov)
        return out
    out["value"] = money(d["net"])
    if cov == "verified" and f.closed.stale:
        out["status"] = "delayed"
    elif cov == "verified":
        out["status"] = "verified" if not d["unvalued"] else "partial"
    else:
        out["status"] = cov            # importing | gaps | not_imported: value shown with this status
    return out


# ── rows ──
def rows_for(f: Facts, p: dict) -> tuple[list[dict], list[dict]]:
    size = D((p.get("size") or {}).get("amount"))
    kind = p.get("type")
    rows: list[dict] = []
    cash = cash_of(f, size)
    opened = cash.funding["at"] if cash.funding else f.account_created_at

    # ── Evaluation profit target ──
    if kind == "evaluation":
        ev = p.get("evaluation") or {}
        phase = 1 if ev.get("phaseCount") == 1 else ev.get("currentPhase")
        title = f"Phase {phase} profit target" if phase and ev.get("phaseCount", 1) != 1 else "Profit target"
        target = ev.get("phaseTarget")
        if target:
            row = {"id": "phase_target", "group": "target", "kind": "target", "title": title, "source": "Firm target", "entered": entered(target)}
            start, start_note = None, None
            ps = ev.get("phaseStart") or {}
            if phase == 1:
                start, start_note = size, "starting_size"
            elif phase and ps.get("phase") == phase and D(ps.get("amount")):
                start, start_note = D(ps["amount"]), "confirmed_phase_start"
            amount, percent, _ = resolve(target, {"starting": size})
            if not ev.get("phaseCount") or (ev.get("phaseCount", 0) > 1 and not phase):
                rows.append(unavailable(row, "Which phase you are in is not saved, so TaliTrade can't tell where this phase started.", action("Choose current phase", flow="phase", step="phaseCount")))
            elif phase == 1 and size is None:
                rows.append(unavailable(row, "Needs the starting size your firm issued. Phase 1 starts there.", ACT_SIZE()))
            elif start is None:
                rows.append(unavailable(row, f"Needs the balance Phase {phase} started from. Your starting size may not apply to this phase.",
                                        action(f"Confirm Phase {phase} starting balance", flow="phaseStart", step="phaseStart")))
            elif amount is None:
                rows.append(unavailable(row, "This target is a percent of your starting size, which is not saved.", ACT_SIZE()))
            elif f.balance is None:
                rows.append(unavailable(row, "Waiting for the first balance from your broker.", None, status="pending", label="Waiting for data"))
            else:
                flows = cash.after(opened)
                r = target_row(row, f.balance - start - flow_sum(flows), amount, percent, start, start_note, flows, f)
                opening_note(r, cash, start_note)
                ok, why = cash_confirmed(f, cash, opened)
                if not ok:
                    unconfirm(r, why)
                elif start_note == "confirmed_phase_start" and flows:
                    unconfirm(r, "phase_cash")
                unexplained(r, cash.unknown_after(opened), f)
                rows.append(r)
    # ── Master: payout target, firm minimum, growth target ──
    if kind == "master":
        msr = p.get("master") or {}
        withdrawals = [c for c in cash.flows if _kind(c) == "withdrawal"]
        last_w = withdrawals[-1] if withdrawals else None
        cyc = msr.get("cycleStart") or {}
        start, start_note, since = size, "starting_size", opened
        cycle_needed = False
        if last_w is not None:
            after = _parse_dt(cyc.get("after"))
            if D(cyc.get("amount")) and after is not None and abs((after - last_w["at"]).total_seconds()) < 1:
                start, start_note, since = D(cyc["amount"]), "confirmed_cycle_start", last_w["at"]
            else:
                cycle_needed = True
        split = D(msr.get("profitSplit"))
        defs = [("payoutTarget", "payout_target", "Your payout target", "Your target"),
                ("firmMin", "firm_min", "Firm minimum profit for payout", "Firm rule"),
                ("growthTarget", "growth_target", "Growth target", "Your target")]
        made: list[dict] = []
        for key, rid, title, source in defs:
            e = msr.get(key)
            if not e:
                continue
            row = {"id": rid, "group": "target", "kind": "target", "title": title, "source": source, "entered": entered(e),
                   "eligibility_note": key != "growthTarget", "basis": "gross_profit"}
            amount, percent, _ = resolve(e, {"starting": size})
            if size is None and start_note == "starting_size":
                made.append(unavailable(row, "Needs the starting size your firm issued: profit is measured from it.", ACT_SIZE()))
            elif amount is None:
                made.append(unavailable(row, "This target is a percent of your starting size, which is not saved.", ACT_SIZE()))
            elif cycle_needed:
                made.append(unavailable(row, f"A withdrawal of {money(abs(last_w['amount'] or 0))} on {last_w['at'].date().isoformat()} is in this account's history. TaliTrade can't tell where the current payout cycle started.",
                                        {**action("Confirm cycle start", flow="cycle", step="cycleStart"), "after": iso(last_w["at"]), "withdrawal": money(abs(last_w["amount"] or 0))}))
            elif f.balance is None:
                made.append(unavailable(row, "Waiting for the first balance from your broker.", None, status="pending", label="Waiting for data"))
            else:
                flows = cash.after(since)
                r = target_row(row, f.balance - start - flow_sum(flows), amount, percent, start, start_note, flows, f)
                if split and key == "payoutTarget":
                    gross = D(r["current"])
                    r["profit_split"] = pct(split)
                    r["your_share"] = money(max(gross, Decimal(0)) * split / 100)
                    r["target_share"] = money(amount * split / 100)
                opening_note(r, cash, start_note)
                ok, why = cash_confirmed(f, cash, since if start_note == "confirmed_cycle_start" else None)
                if not ok:
                    unconfirm(r, why)
                unexplained(r, cash.unknown_after(since if start_note == "confirmed_cycle_start" else None), f)
                made.append(r)
        rows.extend(combine(made))

    rows.extend(firm_rows(f, p, size, cash, opened))
    rows.extend(personal_rows(f, p, size))
    labels = []
    pr = p.get("personal") or {}
    if pr.get("style"):
        labels.append({"title": "Trading style", "value": pr["style"]})
    return rows, labels


def target_row(row: dict, progress: Decimal, target: Decimal, target_pct: Decimal | None, start: Decimal, start_note: str,
               flows: list[dict], f: Facts) -> dict:
    frac, ratio = _fraction(progress, target)
    if progress >= target:
        status, label, tone = "reached", "Target reached", "green"
    elif progress < 0:
        status, label, tone = "below_start", "Below starting point", "amber"
    else:
        status, label, tone = "in_progress", "In progress", "cyan"
    row.update({"measurable": True, "status": status, "status_label": label, "tone": tone,
                "target": money(target), "target_percent": pct(target_pct), "current": money(progress),
                "current_percent": pct(progress / start * 100) if start else None,
                "remaining": money(max(target - progress, Decimal(0))), "over_by": money(progress - target) if progress > target else None,
                "fraction": frac, "ratio_percent": ratio, "baseline": {"kind": start_note, "amount": money(start)},
                "measured_on": "balance", "open_pnl_excluded": money(f.floating), "notes": [],
                "balance_at": iso(f.summary_at), "stale": f.summary_stale})
    if flows:
        row["notes"].append("cash_excluded")
        row["cash_excluded"] = money(flow_sum(flows))
    return row


def combine(rows: list[dict]) -> list[dict]:
    """Rows measuring the same thing to the same amount become one row that keeps every meaning."""
    out: list[dict] = []
    for r in rows:
        twin = next((o for o in out if (o.get("measurable") and r.get("measurable") and o["target"] == r["target"] and o["baseline"] == r["baseline"])
                     or (not o.get("measurable") and not r.get("measurable") and o.get("reason") == r.get("reason")
                         and (o.get("action") or {}).get("flow") == (r.get("action") or {}).get("flow"))), None)
        if twin:
            twin.setdefault("also", []).append({"id": r["id"], "title": r["title"], "source": r["source"], "entered": r["entered"]})
            twin["eligibility_note"] = twin.get("eligibility_note") or r.get("eligibility_note")
        else:
            out.append(r)
    return out


# ── firm rules ──
def firm_rows(f: Facts, p: dict, size: Decimal | None, cash: Cash, opened: datetime | None) -> list[dict]:
    fr = p.get("firmRules") or {}
    rows = []
    if fr.get("dailyLoss"):
        rows.append(daily_loss_row(f, fr, size, cash))
    if fr.get("overall"):
        rows.append(overall_row(f, fr, size, cash, opened))
    return rows


ACT_DAILY = lambda label="Finish daily loss rule": action(label, flow="firm", step="firmDaily")
ACT_OVERALL = lambda label="Finish drawdown rule": action(label, flow="firm", step="firmOverall")
COVER_WHY = {"importing": "Trade history since the reset is still importing.", "gaps": "Part of today's trade history could not be checked.",
             "not_imported": "Trade history doesn't reach back to the reset yet.", "pending": "Waiting for the first trade sync.",
             "not_permitted": "This token can't read closed trades."}


DASHBOARD_SOURCE = "fundingpips-dashboard-v1"


def dashboard_window(f: Facts) -> tuple[datetime, datetime] | None:
    """Founder-only manual comparison during the common part of both winter days.
    No reset time is assigned to the account. Never extend this through a clock change.
    """
    p = f.profile or {}
    fr = p.get("firmRules") or {}
    d, o = fr.get("dailyLoss") or {}, fr.get("overall") or {}
    preset = p.get("preset") or {}
    if (not f.dashboard_owner or f.firm_reset_enabled or not f.setup_enabled or p.get("status") != "saved"
            or not re.fullmatch(r"funding[ -]?pips", (f.broker_name or "").strip(), re.I)
            or not _observed_program(f) or p["evaluation"].get("currentPhase") != 1
            or f.currency != "USD" or (p.get("size") or {}).get("currency") != "USD"
            or (preset and (preset.get("firm"), preset.get("program")) != ("fundingpips", "2step_pro"))
            or fr.get("dailyReset") or fr.get("dailyResetZone")
            or (d.get("unit"), d.get("base"), D(d.get("value"))) != ("percent", "sod_higher", Decimal(3))
            or (o.get("unit"), o.get("base"), D(o.get("value"))) != ("percent", "starting", Decimal(6))
            or fr.get("overallMode") != "static" or fr.get("overallRef") != "lower"):
        return None
    start, _ = last_reset(f.now, timezone.utc, "22:00")
    end = start + timedelta(hours=22)
    if f.now >= end or any(t.astimezone(ZoneInfo(z)).dst() for t in (start, end)
                            for z in ("Europe/Athens", "America/New_York")):
        return None
    return start, end


def dashboard_floor(equity: Decimal) -> Decimal:
    return equity - (equity * Decimal("0.03")).quantize(CENT, rounding=ROUND_HALF_EVEN)


def dashboard_daily(f: Facts, row: dict, window: tuple[datetime, datetime]) -> dict:
    """Compare live equity to a trader-confirmed daily threshold. No automated eligibility."""
    start, end = window
    row.update(counted_from="sod_higher", alert_eligible=False, dashboard_day=end.date().isoformat(),
               expires_at=iso(end), measured_on="equity")
    if (not f.floor_inputs_fresh or f.summary_stale or f.equity is None or f.balance is None
            or not f.summary_at or not start <= f.summary_at <= f.now):
        return unavailable(row, "Waiting for current broker data.", status="pending")
    saved = f.dashboard_entry or {}
    opening = D(saved.get("firm_opening_equity"))
    stamp = saved.get("firm_entered_at")
    # The dashboard amount is authoritative only for this window. Reject
    # unclassified capital changes rather than assuming a fixed threshold.
    if (f.cash_truncated or f.ledgers.covers(start, f.summary_at) != "verified"
            or not _current_history(f, f.ledgers, since=start)
            or any(c["at"] >= start and c["type"] not in CHARGES for c in f.cash)):
        row["measurement_issue"] = "dashboard_cash"
        return unavailable(row, "Check ledger movements since the dashboard reset.")
    if not opening or opening <= 0 or not stamp or not start <= stamp <= f.now:
        return unavailable(row, "Confirm the daily threshold from Trading Objectives.")
    floor = dashboard_floor(opening)
    limit, used = opening - floor, max(opening - f.equity, Decimal(0))
    status, label, tone = _status_limit(used, limit)
    frac, ratio = _fraction(used, limit)
    row.update(measurable=True, status=status, status_label=label, tone=tone, stale=False,
               reference={"kind": "dashboard", "amount": money(opening), "source": "entered_threshold",
                          "status": "confirmed_manual", "at": iso(stamp)},
               floor=money(floor), limit=money(limit), used=money(used), remaining=money(f.equity - floor),
               fraction=frac, ratio_percent=ratio, equity_at=iso(f.summary_at))
    return row


def daily_loss_row(f: Facts, fr: dict, size: Decimal | None, cash: Cash | None = None) -> dict:
    e = fr["dailyLoss"]
    row = {"id": "daily_loss", "group": "firm", "kind": "limit", "title": "Daily loss limit", "source": "Firm rule", "entered": entered(e),
           "reset": fr.get("dailyReset"), "reset_zone": fr.get("dailyResetZone"), "counted_from": None}
    base = e.get("base")
    counted_from = base if base in ("sod_balance", "sod_equity") else fr.get("dailyFrom")
    row["counted_from"] = counted_from
    window = dashboard_window(f)
    if window:
        return dashboard_daily(f, row, window)
    if not fr.get("dailyReset") or not zone(fr.get("dailyResetZone")):
        row["measurement_issue"] = "reset_missing"
        return unavailable(row, "Needs the time your firm's trading day resets and its time zone.", ACT_DAILY("Add reset time"))
    # E8 publishes midnight UTC+2/+3 but not an exact transition calendar.
    # Athens is a seasonal proxy. Withhold only this row across uncertain switches.
    if (fr["dailyReset"], fr["dailyResetZone"]) == ("00:00", "Europe/Athens") and (
        ((f.profile or {}).get("programChoice") or {}).get("firm") == "e8"
        or re.fullmatch(r"e8[ -]?markets", (f.broker_name or "").strip(), re.I)
    ):
        for cut in (f.summary_at or f.now, f.now):
            date = cut.astimezone(timezone.utc)
            if date.month == 3 or (date.month == 10 and date.day >= 24) or (date.month == 11 and date.day <= 10):
                return unavailable(row, "Confirm the E8 server offset during the seasonal clock change.",
                                   ACT_DAILY("Check reset"), label="Check reset")
    if base != "sod_higher" and (reset_uncertain(f, fr) or reset_conflict(f, fr)):
        return unavailable(row, "The firm's daily reset could not be confirmed.", label="Check reset")
    if counted_from not in ("sod_balance", "sod_equity") and base != "sod_higher":
        return unavailable(row, "Needs what each day's loss is counted from: start-of-day balance or equity.", ACT_DAILY())
    if base == "sod_higher":
        row["counted_from"] = "sod_higher"
        if not f.firm_reset_enabled:
            row["measurement_issue"] = "daily_disabled"
            return unavailable(row, "This daily limit is in a limited pilot and isn't turned on for this account.", None, label="Not available yet")
    fd = f.firm_day
    # Freshness alone cannot tell whether a balance belongs to the new trading day.
    if fd is not None and (f.summary_at is None or f.summary_at < fd["start"]):
        row.update(day_start=iso(fd["start"]), alert_eligible=False)
        return unavailable(row, "Waiting for the first balance update since today's reset.", None,
                           status="pending", label="Waiting for data")
    if fd is not None:
        # A recent success before the reset does not establish this day's opening.
        resources = [f.closed]
        if base == "sod_higher" or counted_from == "sod_equity" or (base == "sod_balance" and e["unit"] == "percent"):
            resources.append(f.ledgers)
        if any(cov.covers(fd["start"], fd["cut"]) == "verified" and not _current_history(f, cov, since=fd["start"])
               for cov in resources):
            return unavailable(row, "Waiting for current history since the daily reset.", None,
                               status="pending", label="Updating")
    if base == "sod_higher":
        return daily_loss_higher(f, fr, size, row, cash)
    if f.balance is None or f.floating is None or fd is None:
        return unavailable(row, "Waiting for the balance and open P&L from your broker.", None, status="pending", label="Waiting for data")
    row["day_start"] = iso(fd["start"])
    cut = fd["cut"]
    closed = f.closed.covers(fd["start"], cut)
    if closed != "verified":
        return unavailable(row, COVER_WHY[closed], ACT_IMPORT() if closed == "not_imported" else None,
                           status="pending" if closed in ("importing", "pending") else "unavailable",
                           label="Updating" if closed in ("importing", "pending") else "Not measured")
    if fd["unvalued"]:
        return unavailable(row, "A trade closed since the reset has no net result from the broker.")
    used = max(-(fd["net"] + f.floating), Decimal(0))
    # The start-of-day balance itself needs every deposit/withdrawal since the reset.
    cash = cash or cash_of(f, size)
    known = ([cash.funding] if cash.funding else []) + cash.flows
    cash_today = [c for c in known if fd["start"] <= c["at"] <= cut]
    unknown_today = [c for c in cash.unknown if fd["start"] <= c["at"] <= cut]
    ledg = f.ledgers.covers(fd["start"], cut)
    if ledg == "verified" and not _current_history(f, f.ledgers, since=fd["start"]):
        ledg = "pending"
    sod = None
    attribution = fee_attribution(f)
    if ledg == "verified" and not f.cash_truncated and not unknown_today and attribution is None:
        sod = f.balance - fd["net"] - flow_sum(cash_today)
    opening = sod
    estimate = None
    if counted_from == "sod_equity":
        if not f.reset:
            return unavailable(row, "The firm's daily reset could not be confirmed.", label="Check reset")
        rs = f.reset
        unknown = cash.unknown
        if "session_moves" in rs:
            moves = rs["session_moves"]
            known = [c for c in moves if _kind(c) != "other"]
            cash_today = [c for c in known if fd["start"] <= c["at"] <= cut]
            # Charges already affect observed broker equity. They are not transfers.
            unknown = [c for c in moves if _kind(c) == "other" and c["type"] not in ("SWAP", "COMMISSION")]
            unknown_today = [c for c in unknown if fd["start"] <= c["at"] <= cut]
            if ledg == "verified" and attribution is None and not any(_kind(c) == "other" for c in moves if c["at"] >= fd["start"]):
                sod = f.balance - fd["net"] - flow_sum(cash_today)
                opening = sod
        if ledg != "verified" or unknown_today or ("session_moves" not in rs and f.cash_truncated):
            return unavailable(row, "Transfers since the reset aren't confirmed.", label="Check cash history")
        firm = rs.get("firm") or {}
        firm_equity = firm.get("equity")
        if firm_equity is not None:
            opening = firm_equity
        elif sod is None or f.positions is None or rs["open_unknown"] or rs["open_across"]:
            reset = fd["start"]
            samples = [sample for key in ("before", "after") if (sample := f.reset.get(key))
                       and sample["equity"] is not None and abs(sample["at"] - reset) <= ESTIMATE_WINDOW]
            if not samples:
                day = rs.get("firm_day")
                act = None
                if day:
                    row["reference"] = {"kind": "sod_equity", "firm_day": day.isoformat(), "status": "missing",
                                        "reset_at": iso(reset), "opening_balance": money(sod)}
                    act = {"id": "opening-equity", "label": "Enter starting equity"}
                return unavailable(row, "Use today’s starting equity from Trading Objectives.", act, label="Needs opening equity")
            sample = min(samples, key=lambda sample: abs(sample["at"] - reset))
            lo, hi = sorted((sample["at"], reset))
            if any(lo < c["at"] <= hi for c in unknown) or f.ledgers.covers(lo, hi) != "verified":
                return unavailable(row, "Cash movements around the reset need to be confirmed.")
            transfers = flow_sum([c for c in known if lo < c["at"] <= hi])
            opening = sample["equity"] + (transfers if sample["at"] < reset else -transfers)
            estimate = sample["at"] if sample["at"] != reset else None
        current_equity = f.equity if f.equity is not None else f.balance + f.floating
        room_delta = current_equity - flow_sum(cash_today) - opening
        used = max(-room_delta, Decimal(0))

    limit, limit_pct, missing = resolve(e, {"starting": size, "sod_balance": sod, "sod_equity": opening})
    if limit is None:
        if missing == "starting":
            return unavailable(row, "This limit is a percent of your starting size, which is not saved.", ACT_SIZE())
        if unknown_today:
            return unavailable(row, "A balance entry TaliTrade doesn't recognise was booked since the reset, so today's start-of-day balance can't be confirmed.")
        if attribution is not None and missing == "sod_balance":
            row["fee_attribution"] = attribution
            return unavailable(row, FEE_ATTRIBUTION_WHY, label="Unconfirmed")
        return unavailable(row, "This limit is a percent of today's start-of-day balance, which needs today's deposits and withdrawals imported.",
                           ACT_IMPORT() if ledg == "not_imported" else None)
    remaining = limit + room_delta if counted_from == "sod_equity" else limit - used
    status, label, tone = _status_limit(used, limit)
    frac, ratio = _fraction(used, limit)
    row.update({"measurable": True, "status": status, "status_label": label, "tone": tone, "limit": money(limit), "limit_percent": pct(limit_pct),
                "used": money(used), "remaining": money(remaining), "fraction": frac, "ratio_percent": ratio,
                "reference": {"kind": counted_from, "amount": money(opening)} if opening is not None else None,
                "floor": money(opening - limit) if opening is not None else None, "measured_on": "equity",
                "realized_since_reset": money(fd["net"]), "open_pnl": money(f.floating),
                "cash_since_reset": money(flow_sum(cash_today)) if cash_today else None,
                "closed_entries": fd["entries"], "trades_synced_at": iso(f.closed.synced_at), "stale": f.summary_stale or f.closed.stale})
    if counted_from == "sod_equity" and firm_equity is not None:
        row["reference"].update(source="firm_record", status="verified", firm_day=rs["firm_day"].isoformat(),
                                reset_at=iso(fd["start"]), opening_equity=money(opening), opening_balance=money(sod),
                                firm_entered={"equity": money(opening), "balance": money(firm.get("balance")),
                                              "shown_at": firm.get("shown_at")})
    if estimate is not None:
        if rs.get("firm_day"):
            row["reference"].update(status="estimated", source="near_reset_equity", firm_day=rs["firm_day"].isoformat(),
                                    reset_at=iso(fd["start"]), opening_equity=money(opening), opening_balance=money(sod))
        row.update(status="estimated", status_label="Estimated", tone="neutral", alert_eligible=False,
                   sample_at=iso(estimate), estimate_reason="near_reset_equity")
    if unknown_today:
        # The loss itself is trade results only, but the entry may be a fee charged against today's limit.
        unconfirm(row, "unknown_type")
        unexplained(row, unknown_today, f)
    elif attribution is not None and counted_from != "sod_equity":
        # Counted from today's trade results: whether the fees booked since the reset belong in them is open.
        row["fee_attribution"] = attribution
        unconfirm(row, FEE_ATTRIBUTION_WHY)
    elif attribution is not None:
        # Equity-based: the loss is current equity against the opening equity (the firm's figure or a reading),
        # independent of today's trade results. Only the rebuilt opening balance is withheld (above).
        row["fee_attribution"] = attribution
    return row


REF_WHY = {
    "stale": "The nearest balance reading is too far from today's reset to stand in for the opening figures.",
    "missing": "TaliTrade has no balance or equity reading from around today's reset.",
}


def _fundingpips(f: Facts) -> bool:
    # Match the hyphenated spelling accepted by setup as well as existing broker labels.
    return bool(re.search(r"funding[\s-]*pips", f.broker_name or "", re.I))


def reset_uncertain(f: Facts, fr: dict) -> bool:
    """For a FundingPips account set to one of the two conventions that fit its documented platform
    time, whether the two put today's reset at different instants (a seasonal switch window)."""
    if not _fundingpips(f):
        return False
    if (fr.get("dailyReset"), fr.get("dailyResetZone")) not in FUNDINGPIPS_RESET_CANDIDATES:
        return False
    cut = f.now
    return len({last_reset(cut, zone(z), h)[0] for h, z in FUNDINGPIPS_RESET_CANDIDATES}) > 1


def _observed_program(f: Facts) -> bool:
    p = f.profile or {}
    ev = p.get("evaluation") or {}
    return p.get("type") == "evaluation" and ev.get("phaseCount") == 2


FP_HOLDS = {
    "not_passed": "FundingPips marked this evaluation Not Passed. History remains available.",
    "review": "Check the evaluation status in FundingPips. The last session may have reached a loss limit.",
    "weekend": "Daily warnings paused. The FundingPips weekend reset is unverified. Check the firm dashboard.",
}


def disputed_weekend(now: datetime) -> bool:
    # Hold the weekend and the session that opens on Sunday. Even after the
    # countdown rolls, the opening equity for that session is not corroborated.
    # Require both candidate calendars to have moved past Monday's reset.
    # Both conventions place the boundary on the same UTC date in winter.
    return any(last_reset(now, zone(z), clock)[0].weekday() in (4, 5, 6)
               for clock, z in FUNDINGPIPS_RESET_CANDIDATES)


async def fundingpips_hold(conn, f: Facts, cid: int, uid: str) -> str | None:
    """Called inside the owned snapshot. A successful sync is not evidence of a live challenge."""
    if not _fundingpips(f):
        return None
    # Private, operator-reviewed provider verdicts. No wildcard or client override.
    if (type(cid) is int and cid > 0 and re.fullmatch(r"[1-9][0-9]*", str(uid))
            and f"{cid}:{uid}" in {s.strip() for s in os.getenv("TALITRADE_FP_NOT_PASSED", "").split(",")}):
        return "not_passed"
    if not _observed_program(f):
        return None

    fallback = "weekend" if disputed_weekend(f.now) else None
    profile = f.profile or {}
    rules = profile.get("firmRules") or {}
    daily, overall = rules.get("dailyLoss") or {}, rules.get("overall") or {}
    size = profile.get("size") or {}
    initial = D(size.get("amount"))
    if (not initial or not initial.is_finite() or initial <= 0 or size.get("currency") != f.currency
            or daily.get("unit") != "percent" or D(daily.get("value")) != 3
            or overall.get("unit") != "percent" or D(overall.get("value")) != 6
            or f.balance is None or f.positions != [] or not f.summary_at):
        return fallback
    last = f.all_trades.get("last")
    if not last or last > f.summary_at:
        return fallback
    start, end = last_reset(last, zone("Europe/Athens"), "00:00")
    if end > min(f.summary_at, f.now):
        return fallback  # Never silence an in-session breach on the basis of a closed fill.
    # Screen the last completed loss day, never certify failure from reconstructed P&L.
    # An overnight winner at reset can raise the floor above the balance-only estimate.
    row = (await conn.execute(text("""
        SELECT SUM(net_profit) AS net, BOOL_OR(open_time < :start) AS carried,
               BOOL_OR(net_profit IS NULL) AS incomplete
        FROM mtapi_closed_positions
        WHERE connection_id = :cid AND close_time >= :start AND close_time < :end
    """), {"cid": cid, "start": start, "end": end})).mappings().one()
    net = D(row["net"])
    if f.balance <= initial * Decimal("0.94"):
        return "review"
    if net is not None and net < 0 and not row["incomplete"]:
        limit = (f.balance - net) * Decimal("0.03")
        if -net >= limit or (row["carried"] and -net >= NEAR_LIMIT * limit):
            return "review"
    return fallback


WINTER_RECORDS = "TALITRADE_FP_WINTER_ROLLOVERS"


def bind_member_reset(f: Facts, cid: int, uid: str) -> None:
    """Only a reviewed provider rollover can corroborate the member picker.
    The receipt is private operator configuration, never a browser field.
    The date is the UTC date on which the observed 22:00 boundary started.
    """
    f.reviewed_reset = None
    f.member_reset = _fundingpips(f) and str(uid) in {
        item.strip() for item in os.getenv("TALITRADE_DAILY_ALERT_USER_IDS", "").split(",")
    }
    if not f.member_reset or not f.firm_reset_enabled or not _observed_program(f):
        return
    profile = f.profile or {}
    phase = profile["evaluation"].get("currentPhase")
    choices = [profile[k] for k in ("programChoice", "preset") if profile.get(k)]
    if (phase not in (1, 2) or not choices or any(
            (x.get("firm"), x.get("program")) != ("fundingpips", "2step_pro") for x in choices)):
        return
    records = {}
    for raw in os.getenv(WINTER_RECORDS, "").split(","):
        record = re.fullmatch(r"([1-9][0-9]*):([1-9][0-9]*):([12]):(\d{4}-\d{2}-\d{2})", raw.strip())
        if not record or record[1] in records:
            return
        try:
            day = date.fromisoformat(record[4])
        except ValueError:
            return
        records[record[1]] = (record[2], record[3], day)
    owner, stage, day = records.get(str(cid), (None, None, None))
    if owner != str(uid) or stage != str(phase):
        return
    start, end = last_reset(f.now, timezone.utc, "22:00")
    if (date(2026, 12, 27) <= day <= start.date() < day + timedelta(days=30)
            and end.date() <= date(2027, 3, 1)
            and all(last_reset(f.now, zone(z), clock) == (start, end)
                    for clock, z in FUNDINGPIPS_RESET_CANDIDATES)):
        f.reviewed_reset = "22:00"


def reset_conflict(f: Facts, fr: dict) -> str | None:
    """For a FundingPips account, why today's reset cannot be verified: "season_not_observed" while either
    the EU or US clocks are on summer time (only winter was observed), "program_not_observed" in winter for
    anything but a 2-phase evaluation, "differs_from_dashboard" in winter when a 2-phase evaluation's saved
    reset is not the instant the firm's dashboard counts down to. None when it matches what was observed."""
    if not _fundingpips(f) or not fr.get("dailyReset"):
        return None
    tz = zone(fr.get("dailyResetZone")) or timezone.utc
    cut = f.now
    if any(cut.astimezone(ZoneInfo(z)).dst() for z in ("Europe/Athens", "America/New_York")):
        # Summer was never observed, and the help page it would otherwise rest on is the source the winter
        # dashboard contradicts: unconfirmed until someone reads the countdown after the March switches.
        return "season_not_observed"
    if not _observed_program(f):
        return "program_not_observed"
    if f.member_reset:
        if not f.reviewed_reset:
            return "rollover_unconfirmed"
        if (not zone(fr.get("dailyResetZone")) or
                not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", fr["dailyReset"]) or
                last_reset(cut, tz, fr["dailyReset"]) != last_reset(cut, timezone.utc, f.reviewed_reset)):
            return "differs_from_dashboard"
        return None
    try:
        saved = last_reset(cut, tz, fr["dailyReset"])[0]
    except (TypeError, ValueError):
        return "differs_from_dashboard"
    return "differs_from_dashboard" if saved != last_reset(cut, timezone.utc, FUNDINGPIPS_DASHBOARD_RESET_UTC)[0] else None


REF_RANK = {"missing": 0, "stale": 1, "estimated": 2, "verified": 3}


def opening_reference(f: Facts, fr: dict, opening_balance: Decimal, cash_list: list[dict]) -> dict:
    """The reference shown: what the sync worker recorded for this firm day, unless the stored data
    now supports a stronger one (firm figures entered since, say). Firm figures always win."""
    ref = compute_reference(f, fr, opening_balance, cash_list)
    attribution = fee_attribution(f)
    # The firm's own opening balance stands on its own; anything else here rests on the rebuilt opening balance.
    firm_balance = ref["source"] == "firm_record" and (ref.get("firm_entered") or {}).get("balance") is not None
    ceiling = "estimated" if attribution is not None and not firm_balance else "verified"
    st = (f.reset or {}).get("stored")
    if st:
        ref["recorded_at"] = iso(st["recorded_at"])
        if (ref["source"] != "firm_record" and REF_RANK.get(st["status"], 0) > REF_RANK[ref["status"]]
                and REF_RANK.get(st["status"], 0) <= REF_RANK[ceiling]):
            ref.update(status=st["status"], source=st["source"], at=iso(st["at"]), gap_seconds=st["gap_seconds"],
                       opening_balance=money(st["opening_balance"]), opening_equity=money(st["opening_equity"]), amount=money(st["amount"]),
                       positions_open_at_reset=st["positions_open_at_reset"], from_record=True)
    if attribution is not None:
        ref["fee_attribution"] = attribution
        if ceiling == "estimated" and ref["status"] == "verified":
            # Rebuilt from today's trade results, whose fees can't be attributed to today: an estimate.
            ref.update(status="estimated", estimate_reason="fee_attribution")
    if ref["reset_uncertain"] and ref["status"] == "verified":
        # The firm's reset instant itself is uncertain today: whatever the reference rests on, it's an estimate.
        ref.update(status="estimated", estimate_reason="reset_uncertain")
    elif ref.get("reset_conflict") and ref["status"] == "verified":
        # The saved reset disagrees with the firm's own dashboard: measured from a different instant.
        ref.update(status="estimated", estimate_reason="reset_conflict")
    return ref


def compute_reference(f: Facts, fr: dict, opening_balance: Decimal, cash_list: list[dict]) -> dict:
    """The day's opening reference: the higher of the opening balance and the opening equity, with
    its status (verified | estimated | stale | missing), source and timestamp. Never invented."""
    rs = f.reset
    reset_at = rs["reset_at"]
    ref = {"kind": "sod_higher", "firm_day": rs["firm_day"].isoformat(), "reset_at": iso(reset_at), "opening_balance": money(opening_balance),
           "opening_equity": None, "amount": None, "status": "missing", "source": None, "at": None, "gap_seconds": None,
           "positions_open_at_reset": None if (rs["open_unknown"] or f.positions is None) else rs["open_across"],
           "reset_uncertain": reset_uncertain(f, fr), "reset_conflict": bool(reset_conflict(f, fr)),
           "reset_conflict_reason": reset_conflict(f, fr),
           "dashboard_reset_utc": (f.reviewed_reset if f.member_reset else FUNDINGPIPS_DASHBOARD_RESET_UTC) if _fundingpips(f) else None,
           "schedule_source": FUNDINGPIPS_SCHEDULE_SOURCE if _fundingpips(f) else None}
    firm = rs.get("firm")
    if firm and (firm["balance"] is not None or firm["equity"] is not None):
        # The firm's own figures for the day, copied by the trader: the reference itself.
        ob = firm["balance"] if firm["balance"] is not None else opening_balance
        oe = firm["equity"] if firm["equity"] is not None else ob
        ref.update(status="verified", source="firm_record", at=iso(firm["entered_at"]), opening_equity=money(oe), amount=money(max(ob, oe)),
                   firm_shown_at=firm["shown_at"], rebuilt_opening_balance=money(opening_balance),
                   firm_entered={"balance": money(firm["balance"]), "equity": money(firm["equity"]), "shown_at": firm["shown_at"], "entered_at": iso(firm["entered_at"])})
        if ob != opening_balance:
            ref["firm_balance_differs_by"] = money(ob - opening_balance)
        if firm["balance"] is not None:
            ref["opening_balance"] = money(ob)
        return ref
    if ref["positions_open_at_reset"] == 0:
        # Nothing open across the reset: equity was the balance, which history rebuilds exactly.
        ref.update(status="verified", source="history_no_open_positions", at=iso(reset_at), opening_equity=money(opening_balance), amount=money(opening_balance))
        return ref
    # A position was open (or that is unknown): the equity at the reset comes from the nearest reading.
    near = [s for s in (rs["before"], rs["after"]) if s and s["equity"] is not None]
    if not near:
        return ref
    s = min(near, key=lambda x: abs((x["at"] - reset_at).total_seconds()))
    gap = int(abs((s["at"] - reset_at).total_seconds()))
    ref.update(at=iso(s["at"]), gap_seconds=gap, source="poll_after_reset" if s["at"] > reset_at else "poll_before_reset")
    if gap > ESTIMATE_WINDOW.total_seconds():
        ref["status"] = "stale"
        return ref
    # Closing a trade moves profit from equity into balance, so equity only moves with prices and cash:
    # cash booked between the reading and the reset is taken back out.
    lo, hi = sorted((s["at"], reset_at))
    between = flow_sum([c for c in cash_list if lo < c["at"] <= hi])
    oe = s["equity"] - between if s["at"] > reset_at else s["equity"] + between
    ref.update(status="estimated", opening_equity=money(oe), amount=money(max(opening_balance, oe)))
    return ref


def daily_loss_higher(f: Facts, fr: dict, size: Decimal | None, row: dict, cash: Cash | None) -> dict:
    """Daily loss room against the higher of the opening balance and opening equity (FundingPips 2 Step)."""
    e = fr["dailyLoss"]
    fd = f.firm_day
    row["definition_key"] = "daily_loss_higher"
    if f.balance is None or f.equity is None or fd is None or f.reset is None:
        return unavailable(row, "Waiting for the balance and equity from your broker.", None, status="pending", label="Waiting for data")
    row["day_start"] = iso(fd["start"])
    cut = fd["cut"]
    closed = f.closed.covers(fd["start"], cut)
    if closed != "verified":
        return unavailable(row, COVER_WHY[closed], ACT_IMPORT() if closed == "not_imported" else None,
                           status="pending" if closed in ("importing", "pending") else "unavailable",
                           label="Updating" if closed in ("importing", "pending") else "Not measured")
    ledg = f.ledgers.covers(fd["start"], cut)
    if ledg != "verified" or f.cash_truncated:
        return unavailable(row, "Today's deposits and withdrawals aren't fully imported, so the opening balance can't be rebuilt.",
                           ACT_IMPORT() if ledg == "not_imported" else None)
    if fd["unvalued"]:
        return unavailable(row, "A trade closed since the reset has no net result from the broker.")
    cash = cash or cash_of(f, size)
    known = ([cash.funding] if cash.funding else []) + cash.flows
    if [c for c in cash.unknown if fd["start"] <= c["at"] <= cut]:
        return unavailable(row, "A balance entry TaliTrade doesn't recognise was booked since the reset, so the opening balance can't be confirmed.")
    cash_today = [c for c in known if fd["start"] <= c["at"] <= cut]
    opening_balance = f.balance - fd["net"] - flow_sum(cash_today)
    ref = opening_reference(f, fr, opening_balance, known)
    row["reference"] = ref
    if ref["status"] in ("missing", "stale"):
        unavailable(row, REF_WHY[ref["status"]], None, status=ref["status"],
                    label="No opening reference" if ref["status"] == "missing" else "Reference stale")
        row["alert_eligible"] = False
        return row
    baseline = D(ref["amount"])
    limit, limit_pct, missing = resolve(e, {"starting": size, "sod_higher": baseline})
    if limit is None:
        return unavailable(row, "This limit is a percent of your starting size, which is not saved.", ACT_SIZE())
    adj_equity = f.equity - flow_sum(cash_today)
    floor = baseline - limit
    used = max(baseline - adj_equity, Decimal(0))
    # Keep displayed debits and room additive in cents for the alert
    # integrity check. Preserve excess equity when usage is clamped to zero.
    remaining = (D(money(limit)) - D(money(used)) if used > 0 else adj_equity - floor)
    row.update({"measurable": True, "limit": money(limit), "limit_percent": pct(limit_pct), "used": money(used), "remaining": money(remaining),
                "floor": money(floor), "measured_on": "equity", "equity_now": money(f.equity), "equity_at": iso(f.summary_at),
                "realized_since_reset": money(fd["net"]), "open_pnl": money(f.floating),
                "cash_since_reset": money(flow_sum(cash_today)) if cash_today else None,
                "closed_entries": fd["entries"], "trades_synced_at": iso(f.closed.synced_at), "stale": f.summary_stale or f.closed.stale})
    verified = ref["status"] == "verified"
    if verified:
        status, label, tone = _status_limit(used, limit)
        frac, ratio = _fraction(used, limit)
        row.update({"status": status, "status_label": label, "tone": tone, "fraction": frac, "ratio_percent": ratio})
    else:
        # An estimate: room is shown, but no limit status, no percentage, never a breach.
        row.update({"status": "estimated", "status_label": "Estimated", "tone": "neutral", "fraction": None, "ratio_percent": None,
                    "estimate_reason": ref.get("estimate_reason") or ref["source"]})
    row["alert_eligible"] = bool(verified and not row["stale"])
    return row


CHARGES = ("COMMISSION", "SWAP")


def _check_charges(f: Facts, cash: Cash, deposit: dict) -> str | None:
    """A trade cost already in net results is not a second movement of capital."""
    from collections import Counter
    # The aggregate report cannot replace position-level evidence for a static floor.
    if cash.truncated or cash.duplicates or cash.flows or len(f.cash) + len(f.floor_charges) > MAX_CASH_ROWS:
        return "cash_entries"
    if f.fees and f.fees["rows"] != len(f.floor_charges):
        return "charge_record"
    extras = [c for c in f.cash if c["id"] != deposit["id"]] + f.floor_charges
    if len({c.get("id") for c in extras} | {deposit["id"]}) != len(extras) + 1:
        return "charge_record"
    if not extras:
        return None if len(f.cash) == 1 else "cash_entries"
    if any(c["type"] not in CHARGES for c in extras):
        return "cash_entries"
    if any(not c.get("id") or c["amount"] is None or not c.get("at")
           or not deposit["at"] < c["at"] <= f.summary_at for c in extras):
        return "charge_record"
    # Zero-value postings have no effect on capital. Nonzero entries must
    # reproduce the complete multiset for each ledger-reported fee type.
    booked = Counter((c["type"], c["amount"]) for c in extras if c["amount"])
    if booked:
        if f.charge_totals is None:
            return "charge_record"
        kinds = {k for k, _ in booked}
        closed = Counter({key: n for key, n in f.charge_totals.items() if key[0] in kinds})
        if booked != closed:
            # Only one remaining debit on one position, never inferred from
            # a balance difference. Require the position and ledger to agree.
            if not f.dashboard_owner or not f.positions or len(f.positions) != 1:
                return "charge_mismatch"
            pos = f.positions[0]
            swap = pos.get("swap")
            if (swap is None or swap >= 0 or swap != swap.quantize(CENT)
                    or booked != closed + Counter({("SWAP", swap): 1})
                    or not pos.get("open_time") or not pos.get("external_id")
                    or pos.get("profit") is None or pos.get("commission") != 0
                    or pos["profit"] + swap != pos.get("net_profit")):
                return "charge_mismatch"
            # Without a trade key an identical closed swap would be ambiguous.
            if closed[("SWAP", swap)] or not any(
                c["type"] == "SWAP" and c["amount"] == swap and pos["open_time"] <= c["at"]
                for c in extras
            ):
                return "charge_mismatch"
            return "open_swap"
    return None


def _static_funding_check(f: Facts, cash: Cash, size: Decimal) -> str:
    """Corroborate a late deposit for the static lower-of floor only.

    Broker account provisioning can precede funding. Never promote an amount
    match alone, change the ledger classification, or grant execution eligibility.
    """
    p, t, deposit = f.profile or {}, f.all_trades, cash.ambiguous_opening
    created, cut = f.account_created_at, f.summary_at
    if not f.floor_inputs_fresh or f.summary_stale:
        return "feeds"
    if (not f.setup_enabled or not re.fullmatch(r"funding[ -]?pips", (f.broker_name or "").strip(), re.I)
            or not _observed_program(f) or p.get("status") != "saved"
            or p["evaluation"].get("currentPhase") != 1 or f.currency != "USD"
            or (p.get("size") or {}).get("currency") != f.currency):
        return "profile"
    if not created or not cut or cut > f.now or f.balance is None or f.equity is None:
        return "summary"
    if not deposit or not deposit.get("id") or deposit["type"] != "DEPOSIT":
        return "deposit_type"
    if size <= 0 or deposit["amount"] != size:
        return "deposit_size"
    issue = _check_charges(f, cash, deposit)
    if issue not in (None, "open_swap"):
        return issue
    at = deposit["at"]
    if not f.first_trade_open or not t.get("last") or not t.get("entries"):
        return "trade_times"
    if not (created + FUNDING_WINDOW < at < f.first_trade_open <= t["last"] <= cut):
        return "chronology"
    if t.get("unvalued") != 0 or t.get("net") is None:
        return "trade_results"
    if size + t["net"] != f.balance:
        return "balance"
    for name, cov in (("trades", f.closed), ("ledger", f.ledgers)):
        if (cov.covers(created, cut) != "verified" or not _current_history(f, cov)
                or cov.synced_at < t["last"] or cov.gaps or cov.queued):
            return name
    if f.positions is None:
        return "positions"
    net = Decimal(0)
    for pos in f.positions:
        if not pos.get("open_time") or not at < pos["open_time"] <= cut:
            return "position_time"
        if pos.get("net_profit") is None:
            return "position_result"
        net += pos["net_profit"]
    # Summary equity and the live position feed must identify the same lower value.
    if min(f.balance, f.equity) != min(f.balance, f.balance + net):
        return "equity"
    return "matched_open_swap" if issue == "open_swap" else "matched"


def overall_row(f: Facts, fr: dict, size: Decimal | None, cash: Cash, opened: datetime | None) -> dict:
    e = fr["overall"]
    mode, ref = fr.get("overallMode"), fr.get("overallRef")
    row = {"id": "overall_drawdown", "group": "firm", "kind": "limit", "title": ("Trailing" if mode == "trailing" else "Static" if mode == "static" else "Overall") + " drawdown limit",
           "source": "Firm rule", "entered": entered(e), "mode": mode, "measured_on": ref}
    if mode not in ("static", "trailing"):
        return unavailable(row, "Needs whether the drawdown is static or trailing.", ACT_OVERALL())
    if ref not in ("balance", "equity") and not (mode == "static" and ref == "lower"):
        return unavailable(row, "Needs whether your firm measures this on balance or equity.", ACT_OVERALL("Choose balance or equity"))
    if f.balance is None or f.equity is None:
        return unavailable(row, "Waiting for the balance and equity from your broker.", None, status="pending", label="Waiting for data")
    flows = cash.after(opened)
    # Either observation touching a fixed floor counts, including floating losses.
    observed = min(f.balance, f.equity) if ref == "lower" else (f.balance if ref == "balance" else f.equity)
    current = observed - flow_sum(flows)       # cash taken out
    confirmed, why = cash_confirmed(f, cash, None)
    if mode == "static":
        if size is None:
            return unavailable(row, "Needs the starting size your firm issued: a static drawdown is measured from it.", ACT_SIZE())
        limit, limit_pct, _ = resolve(e, {"starting": size})
        if limit is None:
            return unavailable(row, "This limit is a percent of your starting size, which is not saved.", ACT_SIZE())
        peak, peak_kind, peak_at = size, "starting_size", None
    else:
        if ref == "equity":
            return unavailable(row, "Trails the highest equity. The broker doesn't report it and open-trade highs can't be rebuilt from history, so this can't be measured yet.", ACT_OVERALL("Review drawdown rule"))
        peak, why_peak = reconstructed_peak(f, size, cash)
        if peak is None:
            return unavailable(row, why_peak[0], why_peak[1])
        peak_kind, peak_at = "highest_balance", f.peak["peak_at"] if f.peak else None
        limit, limit_pct, _ = resolve(e, {"high_water": peak, "starting": size})
        if limit is None:
            return unavailable(row, "This limit's percent has no known reference.", ACT_OVERALL())
    check = None
    if mode == "static" and ref == "lower" and not confirmed and why == "opening_unidentified":
        check = _static_funding_check(f, cash, size)
        if check == "matched_open_swap":
            # Closed net reconstructs the unadjusted balance exactly. Charge
            # the debit to the balance side only. Equity already includes it.
            current = min(f.balance + f.positions[0]["swap"], f.equity)
            row["open_swap_in_balance"] = True
    used = max(peak - current, Decimal(0))
    status, label, tone = _status_limit(used, limit)
    frac, ratio = _fraction(used, limit)
    row.update({"measurable": True, "status": status, "status_label": label, "tone": tone, "limit": money(limit), "limit_percent": pct(limit_pct),
                "used": money(used), "remaining": money(current - (peak - limit)), "fraction": frac, "ratio_percent": ratio,
                "reference": {"kind": peak_kind, "amount": money(peak), "at": iso(peak_at)},
                "floor": money(peak - limit), "current": money(current), "stale": f.summary_stale, "notes": []})
    if flows:
        row["notes"].append("cash_excluded")
        row["cash_excluded"] = money(flow_sum(flows))
    if peak_kind == "starting_size":
        opening_note(row, cash, "starting_size")
    if check is not None:
        if check in ("matched", "matched_open_swap"):
            row["opening"] = {"amount": money(size), "at": iso(cash.ambiguous_opening["at"]),
                              "basis": "static_balance_reconciliation"}
            row["alert_eligible"] = False
            return row
        row["funding_issue"] = check
        if check == "cash_entries":
            row["extra_entries"] = sorted({c["type"] if c["type"] in
                (*CHARGES, "DEPOSIT", "WITHDRAWAL", "CREDIT_IN", "CREDIT_OUT", "AGENT_COMMISSION")
                else "OTHER" for c in f.cash[1:]})
    if not confirmed:
        unconfirm(row, why)
    unexplained(row, cash.unknown, f)
    return row


def reconstructed_peak(f: Facts, size: Decimal | None, cash: Cash) -> tuple[Decimal | None, tuple[str, dict | None]]:
    """Highest cash-adjusted balance since the account opened, rebuilt from closed trades in time
    order. Coverage is checked first and separately: totals that happen to add up never stand in
    for imported history. Then the history must add back to the funding amount (or, with no
    funding entry, to the starting size) to the cent."""
    created = f.account_created_at
    if created is None:
        return None, ("The broker didn't report when this account opened, so the highest balance since then can't be confirmed.", None)
    end = f.summary_at or f.now
    for cov in (f.closed, f.ledgers):
        state = cov.covers(created, end)
        if state != "verified":
            return None, ({"importing": "Trade history is still importing; the highest balance is known once it finishes.",
                           "not_imported": "Needs trade and cash history back to when the account opened to find the highest balance.",
                           "gaps": "Part of the history could not be checked, so the highest balance can't be confirmed.",
                           "pending": "Waiting for the first history sync.",
                           "not_permitted": "This token can't read the history needed to find the highest balance."}[state],
                          ACT_IMPORT() if state == "not_imported" else None)
    lag = (f.summary_at - min(f.closed.synced_at, f.ledgers.synced_at)).total_seconds() if f.summary_at else 0
    if lag > f.history_interval + HISTORY_LAG_GRACE:
        return None, ("Trade history is syncing behind the balance; the highest balance is shown once it catches up.", None)
    pk = f.peak
    if not pk or pk["nulls"] or cash.truncated or cash.unknown:
        return None, ("Some history entries have no amount or an unrecognised type, so the highest balance can't be rebuilt.", None)
    if cash.fees and cash.fees.get("status") == "unresolved":
        # The ledger's COMMISSION/SWAP rows and the closed trades' own fees disagree (by amount, or by charges and credits
        # with equal nets). The rebuilt path walks the trades only, so it can't show when the balance actually rose or fell
        # between them: the history adding back to the funding amount proves the total, not the highest point.
        return None, ("The broker's fee and swap entries don't match the fees inside the closed trades, so the balance between "
                      "trades can't be rebuilt and the highest balance can't be confirmed.", None)
    start = f.balance - flow_sum(cash.flows) - pk["total"]            # balance before the first trade, cash taken out
    expected = D(cash.funding["amount"]) if cash.funding else size
    if expected is None or abs(start - expected) > TOLERANCE:
        return None, (f"Imported history doesn't add back to this account's {'funding deposit' if cash.funding else 'starting size'} "
                      f"({money(start)} vs {money(expected)}), so the highest balance isn't reliable.", ACT_SIZE() if expected is None else None)
    peak = max(start, start + (pk["max_cum"] if pk["max_cum"] is not None else Decimal(0)))
    return peak, ("", None)


# ── personal limits ──
def personal_rows(f: Facts, p: dict, size: Decimal | None) -> list[dict]:
    pr = p.get("personal") or {}
    rows = []
    if pr.get("sessionBudget"):
        rows.append(unavailable({"id": "session_budget", "group": "personal", "kind": "limit", "title": "Session loss budget", "source": "Your limit",
                                 "entered": entered(pr["sessionBudget"])},
                                "TaliTrade doesn't know when your trading sessions start and end, so session losses aren't measured.",
                                action("Edit personal limits", flow="personal", step="personal")))
    if pr.get("riskPerTrade"):
        rows.append(risk_row(f, pr["riskPerTrade"], size))
    return rows


RISK_WHY = {"no_stop": "no stop loss", "near_entry": "too close to entry to value", "no_pnl": "no P&L from the broker yet",
            "no_side": "the broker didn't report long or short"}


def risk_row(f: Facts, e: dict, size: Decimal | None) -> dict:
    row = {"id": "risk_per_trade", "group": "personal", "kind": "limit", "title": "Risk per trade", "source": "Your limit", "entered": entered(e)}
    limit, limit_pct, _ = resolve(e, {"starting": size})
    if limit is None:
        return unavailable(row, "This limit is a percent of your starting size, which is not saved.", ACT_SIZE())
    row.update({"limit": money(limit), "limit_percent": pct(limit_pct)})
    if f.positions is None:
        return unavailable(row, "Waiting for open positions from your broker.", None, status="pending", label="Waiting for data")
    if not f.positions:
        row.update({"measurable": False, "status": "idle", "status_label": "No open trades", "tone": "neutral",
                    "reason": "Checked on open trades with a stop loss. None are open now."})
        return row
    measured, unmeasured = [], []
    for pos in f.positions:
        risk, why, exact = position_risk(pos, f.currency, f.quotes)
        label = pos.get("alias") or pos.get("symbol")
        if risk is None:
            unmeasured.append({"symbol": label, "reason": why, "reason_text": RISK_WHY[why]})
        else:
            measured.append({"symbol": label, "risk": risk, "exact": exact, "note": why})
    row["positions"] = [{"symbol": m["symbol"], "risk": money(m["risk"]), "exact": m["exact"], "stop_in_profit": m["note"] == "stop_in_profit"} for m in measured][:8]
    row["unmeasured"] = unmeasured[:8]
    row["unmeasured_count"] = len(unmeasured)
    if not measured:
        reasons = sorted({u["reason_text"] for u in unmeasured})
        return unavailable(row, "Risk unavailable: " + "; ".join(reasons) + ".", None, label="Risk unavailable")
    worst = max(measured, key=lambda m: m["risk"])
    frac, ratio = _fraction(worst["risk"], limit)
    over = [m for m in measured if m["risk"] > limit]
    exact_over = [m for m in over if m["exact"]]
    if exact_over:
        status, label, tone = _status_limit(max(m["risk"] for m in exact_over), limit)
    elif over:
        status, label, tone = "estimate_over", "Estimate over limit", "amber"
    elif any(not m["exact"] and m["risk"] == limit for m in measured):
        status, label, tone = "estimate_at", "Estimate at limit", "amber"
    elif all(m["exact"] for m in measured) and not unmeasured:
        status, label, tone = _status_limit(worst["risk"], limit)
    elif not all(m["exact"] for m in measured):
        status, label, tone = "estimate", "Estimate only", "neutral"
    else:
        status, label, tone = "partial", "Partly measured", "neutral"
    row.update({"measurable": True, "status": status, "status_label": label, "tone": tone, "used": money(worst["risk"]),
                "remaining": money(limit - worst["risk"]), "fraction": frac, "ratio_percent": ratio, "worst_symbol": worst["symbol"],
                "measured_count": len(measured), "estimate": not worst["exact"], "trades_over": len(over)})
    return row


def position_risk(pos: dict, account_ccy: str | None, quotes: dict[str, str]) -> tuple[Decimal | None, str | None, bool]:
    """(loss at the stop before commission and swap, reason or note, exact?)."""
    o, c, sl, pnl = D(pos.get("open_price")), D(pos.get("current_price")), D(pos.get("sl_price")), D(pos.get("profit"))
    side = (pos.get("side") or "").upper()
    if sl is None or sl == 0:
        return None, "no_stop", False
    if side in ("BUY", "SELL") and o is not None:
        if (side == "BUY" and sl >= o) or (side == "SELL" and sl <= o):
            return Decimal("0.00"), "stop_in_profit", True                # the stop locks in breakeven or better
    elif side not in ("BUY", "SELL"):
        return None, "no_side", False
    if o is None or c is None or pnl is None:
        return None, "no_pnl", False
    if c == o or abs(c - o) / o < MIN_MOVE or abs(pnl) < MIN_PNL:
        return None, "near_entry", False
    per_unit = pnl / (c - o)                                              # money per price unit; the sign carries long/short
    if per_unit == 0 or (side == "BUY" and per_unit < 0) or (side == "SELL" and per_unit > 0):
        return None, "no_pnl", False                                      # P&L disagrees with the price move: don't value it
    at_stop = per_unit * (sl - o)
    quote = quotes.get(pos.get("symbol") or "")
    exact = bool(quote and account_ccy and quote == account_ccy.upper())
    return max(-at_stop, Decimal(0)).quantize(CENT, rounding=ROUND_HALF_EVEN), None, exact


# ── Challenge / payout tile ──
def overview(p: dict, rows: list[dict]) -> dict:
    if p.get("status") != "saved" and not p.get("type"):
        return {"state": "setup", "action": action("Set up account", flow="basics")}
    by = {r["id"]: r for r in rows}
    for r in rows:
        for a in r.get("also", []):
            by.setdefault(a["id"], r)
    kind = p.get("type")
    if kind == "evaluation":
        r = by.get("phase_target")
        if not r:
            return {"state": "no_target", "label": "Evaluation", "action": action("Set phase target", flow="phase")}
        return _tile(r, r["title"])
    if kind == "master":
        msr = p.get("master") or {}
        for rid, label in (("payout_target", "Your payout target"), ("firm_min", "Firm minimum for payout"), ("growth_target", "Growth target")):
            if rid in by:
                return _tile(by[rid], label)
        goal = (msr.get("goal") or {}).get("id")
        if goal == "grow":
            return {"state": "no_target", "label": "Grow the account", "action": action("Set growth amount", flow="growth", step="growthTarget")}
        if goal == "payout":
            return {"state": "no_target", "label": "Earn a payout", "action": action("Set payout target", flow="payout", step="payoutTarget")}
        return {"state": "no_target", "label": "Master / funded", "action": action("Set a target", flow="payout", step="payoutTarget")}
    return {"state": "no_type", "action": action("Choose account type", flow="basics", step="type")}


def _tile(r: dict, label: str) -> dict:
    out = {"state": r["status"] if r.get("measurable") else "unavailable", "label": label, "row": r["id"], "status_label": r["status_label"], "tone": r["tone"]}
    if r.get("measurable"):
        out.update(target=r["target"], current=r["current"], ratio_percent=r["ratio_percent"], fraction=r["fraction"],
                   baseline=r["baseline"], remaining=r["remaining"])
        if r.get("action"):
            out["action"] = r["action"]
    else:
        out.update(reason=r.get("reason"), action=r.get("action"))
    return out

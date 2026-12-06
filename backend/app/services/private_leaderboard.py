"""Private, consent-based, pseudonymous leaderboard (founder-review draft; off unless TALITRADE_PRIVATE_LEADERBOARD).

Identity
* Ownership is the signed-in Telegram user id. It never leaves the server.
* Taking part needs explicit consent (PUT /leaderboard/participation). Nobody takes part by default.
* A participant gets a random TaliTrade Trader ID (``TT-XXXXXX``). It is not derived from the Telegram id,
  so it cannot be reversed. Withdrawing deletes the participant row; rejoining issues a new ID.
* Other participants are shown only as Trader ID + return percent + rank. Never a name, photo, account
  number, balance, size or dollar amount. The viewer's own name and photo are added by the app, from the
  viewer's own session, never from this API.

Methodology (see docs/PRIVATE_LEADERBOARD.md)
* Period: the current calendar month in UTC. Every participant is measured over the same window.
* Cohorts: evaluation and funded ("master" in the setup profile) accounts are ranked separately.
* Eligible accounts: Match-Trader API connections that are active (syncing), owned by the participant,
  with a saved setup profile in which the trader confirmed the account type and starting size, in the
  account's own currency. Anything unconfirmed is left out, not guessed.
* Per account: net closed P&L in the period / confirmed starting size. Per participant: the plain mean
  of those returns across every eligible account of that cohort that closed a trade in the period
  (no picking the best account).
* Activity floor: closed trades on at least MIN_TRADING_DAYS different UTC days. More trades never help.
* Ranked by return percent, rounded to 0.1; equal values share a rank.
* The board is shown only when at least MIN_COHORT participants are eligible in that cohort; below that,
  a viewer sees only their own figures, so a small group cannot be identified.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import text

ENV_FLAG = "TALITRADE_PRIVATE_LEADERBOARD"
CONSENT_VERSION = "2026-12-v1"
MIN_TRADING_DAYS = 3
MIN_COHORT = 5
TOP = 10
COHORTS = {"evaluation": "evaluation", "funded": "master"}       # API name -> setup-profile type
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"                     # no 0/O, 1/I/L


def enabled_for(user_id: str) -> bool:
    """Unset/off = nobody (routes answer 404). "all" = every signed-in user. Otherwise a comma list of ids."""
    raw = str(os.getenv(ENV_FLAG, "")).strip()
    if not raw or raw.lower() in {"0", "off", "false", "no"}:
        return False
    if raw.lower() in {"all", "on", "true", "1", "yes"}:
        return True
    return str(user_id) in {p.strip() for p in raw.split(",") if p.strip()}


def configured() -> bool:
    """True when the flag enables anyone at all (the schema is created only then)."""
    raw = str(os.getenv(ENV_FLAG, "")).strip().lower()
    return bool(raw) and raw not in {"0", "off", "false", "no"}


def new_trader_id() -> str:
    return "TT-" + "".join(secrets.choice(_ALPHABET) for _ in range(6))


SCHEMA = (
    """CREATE TABLE IF NOT EXISTS leaderboard_participants (
        user_id TEXT PRIMARY KEY REFERENCES users(telegram_user_id) ON DELETE CASCADE,
        trader_id TEXT NOT NULL UNIQUE,
        consent_version TEXT NOT NULL,
        joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""",
)


def month_window(now: datetime) -> tuple[datetime, datetime]:
    start = now.astimezone(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)
    return start, end


@dataclass(frozen=True)
class AccountPeriod:
    """One owned, confirmed account's figures for the period (internal: user_id never leaves the server)."""
    user_id: str
    trader_id: str
    size: float
    pnl: float
    days: frozenset          # UTC dates with at least one closed trade


def rank(accounts: list[AccountPeriod], viewer_id: str) -> dict:
    """Pure ranking: accounts already filtered to one cohort, one period, owned and confirmed."""
    per_user: dict[str, dict] = {}
    for a in accounts:
        if a.size <= 0 or not a.days:
            continue
        u = per_user.setdefault(a.user_id, {"trader_id": a.trader_id, "returns": [], "days": set()})
        u["returns"].append(a.pnl / a.size * 100)
        u["days"] |= set(a.days)
    eligible = []
    for user_id, u in per_user.items():
        if len(u["days"]) >= MIN_TRADING_DAYS:
            eligible.append((user_id, u["trader_id"], round(sum(u["returns"]) / len(u["returns"]), 1)))
    eligible.sort(key=lambda e: (-e[2], e[1]))
    ranked, previous, position = [], None, 0
    for i, (user_id, trader_id, pct) in enumerate(eligible):
        if pct != previous:
            position, previous = i + 1, pct
        ranked.append({"rank": position, "traderId": trader_id, "returnPct": pct, "isYou": user_id == viewer_id})
    mine = per_user.get(viewer_id)
    you = next((r for r in ranked if r["isYou"]), None)
    if you:
        you_out = {"eligible": True, "rank": you["rank"], "returnPct": you["returnPct"], "tradingDays": len(mine["days"])}
    elif mine:
        you_out = {"eligible": False, "reason": "fewer_trading_days", "tradingDays": len(mine["days"]),
                   "requiredTradingDays": MIN_TRADING_DAYS}
    else:
        you_out = {"eligible": False, "reason": "no_confirmed_activity"}
    if len(ranked) < MIN_COHORT:
        return {"status": "collecting", "minParticipants": MIN_COHORT, "rows": [], "you": you_out}
    rows = ranked[:TOP]
    if you and you not in rows:
        rows = rows + [you]
    return {"status": "ok", "minParticipants": MIN_COHORT, "rows": rows, "you": you_out}


_PERIOD_ACCOUNTS = """
SELECT p.user_id, p.trader_id, c.id AS connection_id,
       CAST(sp.data->'size'->>'amount' AS NUMERIC) AS size,
       SUM(COALESCE(cp.net_profit, cp.profit + COALESCE(cp.commission, 0) + COALESCE(cp.swap, 0))) AS pnl,
       COUNT(*) FILTER (WHERE cp.net_profit IS NULL AND cp.profit IS NULL) AS unknown_pnl,
       ARRAY_AGG(DISTINCT (cp.close_time AT TIME ZONE 'UTC')::date) AS days
FROM leaderboard_participants p
JOIN mtapi_connections c ON c.user_id = p.user_id AND c.status = 'active'
JOIN account_setup_profiles sp
  ON sp.user_id = c.user_id AND sp.provider = 'matchtrader_api'
 AND sp.platform_host = c.platform_host AND sp.external_login = c.external_login
JOIN mtapi_closed_positions cp
  ON cp.connection_id = c.id AND cp.close_time >= :start AND cp.close_time < :end
WHERE sp.data->>'status' = 'saved'
  AND sp.data->>'type' = :kind
  AND sp.data->'size'->>'amount' IS NOT NULL
  AND (c.account_currency IS NULL OR c.account_currency = sp.data->'size'->>'currency')
GROUP BY p.user_id, p.trader_id, c.id, sp.data
"""


def _engine():
    from app.core.database import engine
    return engine


class Store:
    def __init__(self, engine=None):
        self._engine = engine

    @property
    def engine(self):
        return self._engine or _engine()

    async def ensure_schema(self):
        async with self.engine.begin() as conn:
            for ddl in SCHEMA:
                await conn.execute(text(ddl))

    async def participation(self, user_id: str) -> dict:
        async with self.engine.connect() as conn:
            row = (await conn.execute(text("SELECT trader_id, joined_at FROM leaderboard_participants WHERE user_id = :u"),
                                      {"u": user_id})).mappings().first()
        if not row:
            return {"participating": False, "consentVersion": CONSENT_VERSION}
        return {"participating": True, "traderId": row["trader_id"], "joinedAt": row["joined_at"].isoformat(),
                "consentVersion": CONSENT_VERSION}

    async def join(self, user_id: str) -> dict:
        """Idempotent. Keeps an existing Trader ID; a new one only on first join (or after withdrawing)."""
        async with self.engine.begin() as conn:
            if not (await conn.execute(text("SELECT 1 FROM users WHERE telegram_user_id = :u"), {"u": user_id})).first():
                raise LookupError("no stored profile")
            for _ in range(5):      # ON CONFLICT covers both "already joined" and a (very unlikely) ID collision
                await conn.execute(text("""
                    INSERT INTO leaderboard_participants (user_id, trader_id, consent_version)
                    VALUES (:u, :t, :v) ON CONFLICT DO NOTHING"""), {"u": user_id, "t": new_trader_id(), "v": CONSENT_VERSION})
                if (await conn.execute(text("SELECT 1 FROM leaderboard_participants WHERE user_id = :u"), {"u": user_id})).first():
                    break
            else:
                raise RuntimeError("could not allocate a Trader ID")
        return await self.participation(user_id)

    async def withdraw(self, user_id: str) -> dict:
        async with self.engine.begin() as conn:
            await conn.execute(text("DELETE FROM leaderboard_participants WHERE user_id = :u"), {"u": user_id})
        return {"participating": False, "consentVersion": CONSENT_VERSION}

    async def period_accounts(self, kind: str, start: datetime, end: datetime) -> list[AccountPeriod]:
        async with self.engine.connect() as conn:
            for table in ("mtapi_connections", "mtapi_closed_positions", "account_setup_profiles"):
                if not await conn.scalar(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": table}):
                    return []
            rows = (await conn.execute(text(_PERIOD_ACCOUNTS), {"kind": kind, "start": start, "end": end})).mappings().all()
        out = []
        for r in rows:
            if r["unknown_pnl"] or r["pnl"] is None or r["size"] is None:
                continue          # unconfirmed figures are excluded, never treated as zero
            out.append(AccountPeriod(str(r["user_id"]), r["trader_id"], float(r["size"]), float(r["pnl"]),
                                     frozenset(d for d in (r["days"] or []) if d is not None)))
        return out

    async def board(self, viewer_id: str, cohort: str, now: datetime | None = None) -> dict:
        start, end = month_window(now or datetime.now(timezone.utc))
        me = await self.participation(viewer_id)
        period = {"start": start.isoformat(), "end": end.isoformat(), "label": start.strftime("%B %Y") + " (UTC)"}
        base = {"cohort": cohort, "period": period, "minParticipants": MIN_COHORT,
                "requiredTradingDays": MIN_TRADING_DAYS, "participation": me}
        if not me["participating"]:
            # Seeing others requires taking part: only participants see participants.
            return {**base, "status": "not_participating", "rows": []}
        ranked = rank(await self.period_accounts(COHORTS[cohort], start, end), viewer_id)
        return {**base, **ranked}

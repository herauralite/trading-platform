"""Personalized rankings: My Rankings + Community Rankings (founder-review draft; off unless TALITRADE_PRIVATE_LEADERBOARD).

Specification: docs/RANKINGS.md. Privacy assessment and disclosure drafts: docs/RANKINGS_PRIVACY.md.

Identity
* Ownership is the signed-in Telegram user id. It never leaves the server.
* My Rankings is automatic: every signed-in user (with the flag) sees their own statistics.
* Community Rankings stays opt-in (PUT /leaderboard/participation) until the privacy review and founder approval.
  A participant gets a random Trader ID (``TT-XXXXXX``), not derived from the Telegram id. Withdrawing deletes
  the participant row; rejoining issues a new ID. Participants see their exact rank; users who have not joined
  get a private percentile band against participants (never an exact rank), and nobody sees them.
* Other participants appear only as Trader ID + rank + the selected statistic. Never a name, photo, account
  number, balance, size, trade count or dollar amount. The viewer's own name and photo come from the app.

Data
* Match-Trader API accounts only: active connection, owned by the user, with a saved setup profile in which the
  trader confirmed account type and starting size in the account currency. Evaluation and funded are separate.
* An account is used for a period only when its closed-trade history is complete for that window (see
  ``history_complete``) and every closing entry in the window has a known P&L. Nothing is estimated or zero-filled.
"""
from __future__ import annotations

import math
import os
import secrets
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

ENV_FLAG = "TALITRADE_PRIVATE_LEADERBOARD"
CONSENT_VERSION = "2026-12-v2"
# Qualified participants needed before any community row, rank or percentile band is shown. 5 for the controlled
# beta (the default and the floor); 10 prepared for public community rankings via TALITRADE_RANKINGS_MIN_COHORT=10.
MIN_COHORT = 5
PUBLIC_MIN_COHORT = 10
MIN_COHORT_ENV = "TALITRADE_RANKINGS_MIN_COHORT"
# Private comparison for users who have not joined: a coarse band, never an exact rank (see RANKINGS_PRIVACY.md §2).
BANDS = ((10, "top_10"), (25, "top_25"), (50, "top_50"), (101, "lower_50"))
TOP = 10
COHORTS = {"evaluation": "evaluation", "funded": "master"}       # API name -> setup-profile type
PERIODS = {"7d": 7, "30d": 30, "365d": 365}
HISTORY_FRESH = timedelta(hours=6)       # closed-trade sync must reach this close to "now"
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"                     # no 0/O, 1/I/L

# key -> label, unit, direction. Order is the display order.
METRICS = {
    "return": {"label": "Return", "unit": "pct", "higher_is_better": True},
    "win_rate": {"label": "Win rate", "unit": "pct", "higher_is_better": True},
    "win_streak": {"label": "Longest winning streak", "unit": "trades", "higher_is_better": True},
    "consistency": {"label": "Best-day share", "unit": "pct", "higher_is_better": False},
}
# Proposed categories that existing data cannot support reliably. Shown as "not available yet", never as zero.
UNSUPPORTED = {
    "largest_payout": {"label": "Largest confirmed payout",
                       "reason": "TaliTrade has no verified payout records yet. Payout eligibility is not a payout."},
    "risk_adjusted": {"label": "Risk-adjusted return",
                      "reason": "Needs a complete equity history including open-trade drawdown, which is not kept long enough yet."},
}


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


def min_cohort() -> int:
    """The configured minimum, never below the beta floor of 5 (an invalid value falls back to 5)."""
    try:
        n = int(str(os.getenv(MIN_COHORT_ENV, "")).strip() or MIN_COHORT)
    except ValueError:
        n = MIN_COHORT
    return max(MIN_COHORT, n)


def percentile_band(per_user: dict[str, dict], metric: str, viewer_id: str) -> str:
    """Where the viewer sits among per_user (viewer included), as a band: share of the group ranked ahead."""
    ranked = rank_metric(per_user, metric)
    rank = next(r for uid, r, _ in ranked if uid == viewer_id)
    ahead = (rank - 1) / len(ranked) * 100
    return next(name for limit, name in BANDS if ahead < limit)


def new_trader_id() -> str:
    return "TT-" + "".join(secrets.choice(_ALPHABET) for _ in range(6))


SCHEMA = (
    """CREATE TABLE IF NOT EXISTS leaderboard_participants (
        user_id TEXT PRIMARY KEY REFERENCES users(telegram_user_id) ON DELETE CASCADE,
        trader_id TEXT NOT NULL UNIQUE,
        consent_version TEXT NOT NULL,
        joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""",
)


def window(period: str, now: datetime) -> tuple[datetime, datetime]:
    """Rolling window ending now; the same window for every participant in one request."""
    end = now.astimezone(timezone.utc)
    return end - timedelta(days=PERIODS[period]), end


def period_label(period: str) -> str:
    return f"Last {PERIODS[period]} days"


# ── pure statistics ───────────────────────────────────────────────────────────

@dataclass
class AccountWindow:
    """One owned, confirmed account in one window (internal: user_id never leaves the server)."""
    user_id: str
    size: float
    complete: bool                                   # closed-trade history covers the whole window
    unknown_pnl: bool                                # some closing entry in the window has no P&L
    positions: list = field(default_factory=list)    # [(close_time, net_pnl)] one per position, by last close


def wilson_lower(wins: int, n: int, z: float = 1.96) -> float:
    """Lower bound of the 95 % Wilson interval: a few lucky trades do not outrank a long record."""
    if n == 0:
        return 0.0
    p = wins / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def _unavailable(reason: str) -> dict:
    return {key: {"available": False, "reason": reason} for key in METRICS}


def _pooled(accounts: list[AccountWindow]) -> list[tuple]:
    return sorted(((t, p, a.size) for a in accounts for t, p in a.positions), key=lambda x: x[0])


def _longest_streak(pooled: list[tuple]) -> int:
    best = run = 0
    for _, p, _ in pooled:
        run = run + 1 if p > 0 else 0
        best = max(best, run)
    return best


def _daily_returns(pooled: list[tuple]) -> dict:
    daily: dict = defaultdict(float)
    for t, p, size in pooled:
        daily[t.astimezone(timezone.utc).date()] += p / size * 100
    return daily


def user_stats(accounts: list[AccountWindow]) -> dict:
    """Every statistic for one user, cohort and window. Unavailable figures carry a reason, never a zero."""
    if not accounts:
        return _unavailable("no_confirmed_account")
    usable = [a for a in accounts if a.size > 0 and a.complete and not a.unknown_pnl]
    if not usable:
        return _unavailable("history_incomplete" if any(not a.complete for a in accounts) else "unconfirmed_pnl")
    traded = [a for a in usable if a.positions]
    if not traded:
        return _unavailable("no_closed_trades")
    left_out = len(accounts) - len(usable)
    out: dict = {}

    returns = [sum(p for _, p in a.positions) / a.size * 100 for a in traded]
    ret = round(sum(returns) / len(returns), 1)
    out["return"] = {"available": True, "value": ret, "score": ret}

    pooled = _pooled(traded)
    n = len(pooled)
    wins = sum(1 for _, p, _ in pooled if p > 0)
    out["win_rate"] = {"available": True, "value": round(wins / n * 100), "trades": n,
                       "score": round(wilson_lower(wins, n) * 100, 1)}

    streak = _longest_streak(pooled)
    out["win_streak"] = {"available": True, "value": streak, "score": streak}

    daily = _daily_returns(pooled)
    gains = sum(v for v in daily.values() if v > 0)
    if sum(daily.values()) > 0:          # defined only for a period that ends with a net profit
        share = round(max(daily.values()) / gains * 100)      # of the profit made on winning days: 0-100 %
        out["consistency"] = {"available": True, "value": share, "days": len(daily), "score": share}
    else:
        out["consistency"] = {"available": False, "reason": "no_net_profit"}
    if left_out:
        for v in out.values():
            v["accountsLeftOut"] = left_out
    return out


def records(accounts: list[AccountWindow]) -> dict:
    """Personal records over the window the caller passes (the longest period)."""
    usable = [a for a in accounts if a.size > 0 and a.complete and not a.unknown_pnl and a.positions]
    if not usable:
        return {}
    pooled = _pooled(usable)
    daily = _daily_returns(pooled)
    best_day = max(daily.items(), key=lambda kv: kv[1])
    best_trade = max(pooled, key=lambda x: x[1] / x[2])
    out: dict = {"longestWinStreak": _longest_streak(pooled)}
    if best_day[1] > 0:
        out["bestDay"] = {"date": best_day[0].isoformat(), "returnPct": round(best_day[1], 1)}
    if best_trade[1] > 0:
        out["bestTrade"] = {"date": best_trade[0].astimezone(timezone.utc).date().isoformat(),
                            "returnPct": round(best_trade[1] / best_trade[2] * 100, 2)}
    return out


def rank_metric(per_user: dict[str, dict], metric: str) -> list[tuple[str, int, float]]:
    """[(user_id, rank, display value)] for users whose statistic is available; equal scores share a rank."""
    higher = METRICS[metric]["higher_is_better"]
    rows = [(uid, s[metric]["score"], s[metric]["value"]) for uid, s in per_user.items() if s[metric].get("available")]
    rows.sort(key=lambda r: (-r[1] if higher else r[1], r[0]))
    out, prev, position = [], None, 0
    for i, (uid, score, value) in enumerate(rows):
        if score != prev:
            position, prev = i + 1, score
        out.append((uid, position, value))
    return out


# ── data access ───────────────────────────────────────────────────────────────

_ACCOUNTS = """
SELECT c.id, c.user_id, c.account_created_at, CAST(sp.data->'size'->>'amount' AS NUMERIC) AS size
FROM mtapi_connections c
JOIN account_setup_profiles sp
  ON sp.user_id = c.user_id AND sp.provider = 'matchtrader_api'
 AND sp.platform_host = c.platform_host AND sp.external_login = c.external_login
WHERE c.status = 'active'
  AND sp.data->>'status' = 'saved'
  AND sp.data->>'type' = :kind
  AND sp.data->'size'->>'amount' IS NOT NULL
  AND (c.account_currency IS NULL OR c.account_currency = sp.data->'size'->>'currency')
  AND c.user_id = ANY(:users)
"""
_POSITIONS = """
SELECT connection_id, position_id, MAX(close_time) AS t,
       SUM(COALESCE(net_profit, profit + COALESCE(commission, 0) + COALESCE(swap, 0))) AS pnl,
       BOOL_OR(net_profit IS NULL AND profit IS NULL) AS unknown
FROM mtapi_closed_positions
WHERE connection_id = ANY(:ids) AND close_time >= :start AND close_time < :end
GROUP BY connection_id, position_id
"""
_COVERAGE = """
SELECT connection_id, status, kind, range_from, range_to FROM mtapi_history_intervals
WHERE connection_id = ANY(:ids) AND resource = 'closed_positions' AND status <> 'cancelled'
"""
_CURSOR = "SELECT connection_id, cursor_ms FROM mtapi_sync_state WHERE connection_id = ANY(:ids) AND resource = 'closed_positions'"


def history_complete(intervals: list[dict], cursor_ms: int | None, need_from: datetime, now: datetime) -> bool:
    """Closed-trade history is complete for [need_from, now): history was requested back to need_from, nothing in
    the window is still queued for backfill or marked as a gap, and the incremental sync reached close to now."""
    lo, hi = int(need_from.timestamp() * 1000), int(now.timestamp() * 1000)
    if cursor_ms is None or cursor_ms < int((now - HISTORY_FRESH).timestamp() * 1000):
        return False
    starts = [int(i["range_from"]) for i in intervals]
    if not starts or min(starts) > lo:
        return False
    for i in intervals:
        if (i["status"] == "gap" or (i["status"] == "queued" and i["kind"] == "backfill")) \
                and int(i["range_from"]) < hi and int(i["range_to"]) > lo:
            return False
    return True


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

    async def _participants(self) -> dict[str, str]:
        async with self.engine.connect() as conn:
            rows = (await conn.execute(text("SELECT user_id, trader_id FROM leaderboard_participants"))).all()
        return {str(u): t for u, t in rows}

    async def accounts(self, users: list[str], kind: str, start: datetime, end: datetime) -> dict[str, list[AccountWindow]]:
        """{user_id: [AccountWindow]} for the given users' confirmed accounts of one cohort, in one window."""
        if not users:
            return {}
        async with self.engine.connect() as conn:
            for table in ("mtapi_connections", "mtapi_closed_positions", "account_setup_profiles", "mtapi_history_intervals",
                          "mtapi_sync_state"):
                if not await conn.scalar(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": table}):
                    return {}
            accts = (await conn.execute(text(_ACCOUNTS), {"kind": kind, "users": users})).mappings().all()
            ids = [a["id"] for a in accts]
            if not ids:
                return {}
            pos = (await conn.execute(text(_POSITIONS), {"ids": ids, "start": start, "end": end})).mappings().all()
            cov = (await conn.execute(text(_COVERAGE), {"ids": ids})).mappings().all()
            cur = dict((await conn.execute(text(_CURSOR), {"ids": ids})).all())
        by_conn_pos: dict = defaultdict(list)
        unknown: set = set()
        for p in pos:
            if p["unknown"] or p["pnl"] is None:
                unknown.add(p["connection_id"])
            else:
                by_conn_pos[p["connection_id"]].append((p["t"], float(p["pnl"])))
        by_conn_cov: dict = defaultdict(list)
        for c in cov:
            by_conn_cov[c["connection_id"]].append(dict(c))
        out: dict[str, list[AccountWindow]] = defaultdict(list)
        for a in accts:
            created = a["account_created_at"]
            need_from = max(start, created) if created else start
            out[str(a["user_id"])].append(AccountWindow(
                user_id=str(a["user_id"]), size=float(a["size"] or 0),
                complete=history_complete(by_conn_cov[a["id"]], cur.get(a["id"]), need_from, end),
                unknown_pnl=a["id"] in unknown, positions=by_conn_pos[a["id"]]))
        return dict(out)

    async def _community_stats(self, kind: str, start: datetime, end: datetime) -> tuple[dict[str, str], dict[str, dict]]:
        participants = await self._participants()
        accounts = await self.accounts(list(participants), kind, start, end)
        return participants, {uid: user_stats(accounts.get(uid, [])) for uid in participants}

    def _base(self, cohort: str, period: str, start: datetime, end: datetime, me: dict) -> dict:
        return {"cohort": cohort, "period": {"key": period, "label": period_label(period), "start": start.isoformat(),
                                             "end": end.isoformat()},
                "minParticipants": min_cohort(), "participation": me}

    async def my_rankings(self, viewer_id: str, cohort: str, period: str, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        start, end = window(period, now)
        kind = COHORTS[cohort]
        me = await self.participation(viewer_id)
        mine = await self.accounts([viewer_id], kind, start, end)
        stats = user_stats(mine.get(viewer_id, []))
        year = await self.accounts([viewer_id], kind, *window("365d", now))
        need = min_cohort()
        _, community = await self._community_stats(kind, start, end)
        others = {uid: s for uid, s in community.items() if uid != viewer_id}
        comparisons: dict[str, dict] = {}
        for metric in METRICS:
            if not stats[metric].get("available"):
                comparisons[metric] = {"status": "unavailable"}
            elif me["participating"]:
                # Participants see their exact rank among participants (they appear on the board themselves).
                ranked = rank_metric(community, metric)
                rank = next((r for uid, r, _ in ranked if uid == viewer_id), None)
                comparisons[metric] = ({"status": "ok", "rank": rank, "of": len(ranked)} if len(ranked) >= need and rank
                                       else {"status": "collecting"})
            elif sum(1 for s in others.values() if s[metric].get("available")) >= need:
                # Not joined: a private percentile band against participants. Nothing about the viewer is shown
                # to anyone, and the band is too coarse to single out a participant.
                comparisons[metric] = {"status": "band", "band": percentile_band({**others, viewer_id: stats}, metric, viewer_id)}
            else:
                comparisons[metric] = {"status": "collecting"}
        metrics = []
        for key, meta in METRICS.items():
            s = {k: v for k, v in stats[key].items() if k != "score"}
            comparison = comparisons[key]
            metrics.append({"key": key, "label": meta["label"], "unit": meta["unit"],
                            "higherIsBetter": meta["higher_is_better"], **s, "comparison": comparison})
        return {**self._base(cohort, period, start, end, me), "metrics": metrics,
                "records": records(year.get(viewer_id, [])),
                "unsupported": [{"key": k, **v} for k, v in UNSUPPORTED.items()]}

    async def community(self, viewer_id: str, cohort: str, period: str, metric: str, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        start, end = window(period, now)
        me = await self.participation(viewer_id)
        meta = METRICS[metric]
        base = {**self._base(cohort, period, start, end, me),
                "metric": {"key": metric, "label": meta["label"], "unit": meta["unit"], "higherIsBetter": meta["higher_is_better"]}}
        if not me["participating"]:
            return {**base, "status": "not_participating", "rows": []}      # only participants see participants
        participants, community = await self._community_stats(COHORTS[cohort], start, end)
        ranked = rank_metric(community, metric)
        if len(ranked) < min_cohort():
            return {**base, "status": "collecting", "rows": []}
        rows = [{"rank": r, "traderId": participants[uid], "value": v, "isYou": uid == viewer_id} for uid, r, v in ranked]
        shown = rows[:TOP]
        you = next((r for r in rows if r["isYou"]), None)
        if you and you not in shown:
            shown.append(you)
        return {**base, "status": "ok", "rows": shown}

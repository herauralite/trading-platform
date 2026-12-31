"""FundingPips end-to-end acceptance tests against a real PostgreSQL.

Flow under test (the one the browser extension drives in production):
    session login -> POST /auth/extension-token (pairing) -> extension token
    -> POST /extension/data (account snapshot + open positions + realtime closes -> Telegram)
    -> POST /extension/trade (closed-trade history scraper)
    -> GET  /extension/journal, /extension/journal/stats, /extension/status, /accounts/workspaces (dashboard)

Every write goes through the real routes and the app's real SQL, on the schema the app itself creates at
startup. Only Telegram's HTTP API is replaced (messages are recorded). Two users, Alice and Bob.

Runs only when TALITRADE_TEST_DATABASE_URL names a disposable database ("test"/"disposable" in its name):
the app's tables are dropped and recreated for every test. Skipped otherwise.

What this does NOT prove: that the real FundingPips web page still renders the shapes the extension's
scraper expects. That needs an authorized live FundingPips account (see LAUNCH_ACCEPTANCE.md).
"""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

from app import main  # noqa: E402
from app.core import database, ingest_auth  # noqa: E402
from app.core.auth_session import create_session_token  # noqa: E402
from app.services import community_bot  # noqa: E402

REAL_TELEGRAM_API = community_bot.api  # real Bot API reply parsing, captured before any fixture replaces it

URL = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
_db_name = URL.rsplit("/", 1)[-1].split("?")[0].lower()
pytestmark = pytest.mark.skipif(not URL or not ("test" in _db_name or "disposable" in _db_name),
                                reason="set TALITRADE_TEST_DATABASE_URL to a disposable test database")

ALICE, BOB = "5550001", "5550002"
ACCT_A, ACCT_B = "FP-1000001", "FP-2000002"
APP_TABLES = ("fp_history_holds", "account_snapshots", "connector_configs", "connector_events", "connector_lifecycle", "connector_sync_runs",
              "integration_tokens", "mt5_bridge_accounts", "mt5_pairing_tokens", "mt5_trusted_bridges", "positions",
              "prop_accounts", "public_api_beta_connections", "telegram_alert_preferences", "telegram_alert_receipts",
              "trades", "trading_accounts", "tradingview_webhook_connections", "users")


def session(user):
    return {"Authorization": f"Bearer {create_session_token(user)}"}


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


class Ctx:
    def __init__(self):
        self.db = None
        self.http = None
        self.telegram: list[tuple[str, str]] = []

    async def q(self, sql, **params):
        async with self.db.connect() as conn:
            return (await conn.execute(text(sql), params)).mappings().all()

    async def pair(self, user):
        res = await self.http.post("/auth/extension-token", headers=session(user))
        assert res.status_code == 200, res.text
        return res.json()["token"]


@pytest.fixture
def ctx(monkeypatch):
    c = Ctx()
    original = database.engine
    c.db = create_async_engine(URL, poolclass=NullPool)
    # Point every module that captured the engine at import time to the disposable database.
    monkeypatch.setattr(database, "engine", c.db)
    for name, module in list(sys.modules.items()):
        if name.startswith("app.") and getattr(module, "engine", None) is original:
            monkeypatch.setattr(module, "engine", c.db)

    async def fake_send(message, chat_id=None):
        c.telegram.append((str(chat_id), message))
    monkeypatch.setattr(main, "send_telegram", fake_send)

    # Receipt-backed delivery (community_bot.deliver) talks to Telegram through community_bot.api; replace
    # only that HTTP call. `c.telegram_failures` makes the next N sends fail like a Telegram 5xx would.
    c.telegram_failures = 0
    c.telegram_attempts = 0
    c.telegram_delay = 0.0

    async def fake_api(client, method, *, data=None, files=None):
        c.telegram_attempts += 1
        if c.telegram_delay:
            await asyncio.sleep(c.telegram_delay)
        if c.telegram_failures > 0:
            c.telegram_failures -= 1
            raise RuntimeError(f"Telegram {method} returned 502")
        c.telegram.append((str(data["chat_id"]), data.get("text") or data.get("caption") or ""))
        return {"message_id": len(c.telegram)}
    monkeypatch.setattr(community_bot, "api", fake_api)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-bot-token-not-real")
    main.account_data_store.clear()
    yield c
    main.account_data_store.clear()


def run(c, scenario):
    async def _main():
        async with c.db.begin() as conn:
            for table in APP_TABLES:
                await conn.execute(text(f"DROP TABLE IF EXISTS {table} CASCADE"))
        # The schema exactly as the app creates it at startup (same order as the lifespan).
        await main.ensure_trades_table()
        await main.ensure_users_tables()
        await main.ensure_connector_tables()
        await ingest_auth.ensure_integration_tokens_table()
        await community_bot.setup()
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t") as http:
                c.http = http
                await scenario()
        finally:
            await c.db.dispose()
    asyncio.run(_main())


def heartbeat(account=ACCT_A, **overrides):
    body = {"accountId": account, "accountType": "2_step_phase1", "accountSize": 100000, "accountLabel": "FP 100K",
            "balance": 100250.0, "equity": 100180.0, "profit": -70.0, "hasPositions": True, "openPositionCount": 1,
            "positions": [{"symbol": "US30", "direction": "Buy", "volume": 1.0, "openPrice": 42000.5, "profit": -70.0}],
            "dailyLoss": {"used": 0.0, "remaining": 5000, "limit": 5000}, "overallLoss": {"used": 0.0, "remaining": 10000, "limit": 10000},
            "timestamp": datetime.now(timezone.utc).isoformat()}
    body.update(overrides)
    return body


def trade(account=ACCT_A, **overrides):
    body = {"accountId": account, "accountType": "2_step_phase1", "accountSize": 100000, "symbol": "US30",
            "direction": "Buy", "volume": 1.0, "openPrice": 42000.5, "closePrice": 42050.5, "pnl": 50.0,
            "closedAt": "2026-11-20T14:30:00.000Z", "closeOccurrence": 0, "source": "scraper"}
    body.update(overrides)
    return body


# ── 1 / 2: ownership isolation and extension pairing ─────────────────────────

def test_two_users_are_isolated_end_to_end(ctx):
    async def scenario():
        tok_a, tok_b = await ctx.pair(ALICE), await ctx.pair(BOB)
        assert (await ctx.http.post("/extension/data", headers=bearer(tok_a), json=heartbeat(ACCT_A))).status_code == 200
        assert (await ctx.http.post("/extension/data", headers=bearer(tok_b), json=heartbeat(ACCT_B))).status_code == 200
        assert (await ctx.http.post("/extension/trade", headers=bearer(tok_a), json=trade(ACCT_A))).status_code == 200

        # Bob cannot write into Alice's account, by snapshot or by trade.
        assert (await ctx.http.post("/extension/data", headers=bearer(tok_b), json=heartbeat(ACCT_A, balance=1.0))).status_code == 403
        assert (await ctx.http.post("/extension/trade", headers=bearer(tok_b), json=trade(ACCT_A, pnl=-999.0))).status_code == 403
        # Bob cannot read Alice's history, stats or live status.
        assert (await ctx.http.get("/extension/journal", params={"account_id": ACCT_A}, headers=bearer(tok_b))).status_code in (403, 404)
        assert (await ctx.http.get("/extension/journal/stats", params={"account_id": ACCT_A}, headers=bearer(tok_b))).status_code in (403, 404)
        bob_status = (await ctx.http.get("/extension/status", headers=bearer(tok_b))).json()
        assert set(bob_status["accounts"]) == {ACCT_B}
        bob_journal = (await ctx.http.get("/extension/journal", headers=bearer(tok_b))).json()
        assert bob_journal["trades"] == []

        # Nothing Bob sent reached Alice's rows.
        rows = await ctx.q("SELECT s.balance FROM account_snapshots s JOIN trading_accounts t ON t.id = s.trading_account_id "
                           "WHERE t.external_account_id = :a", a=ACCT_A)
        assert [r["balance"] for r in rows] == [100250.0]
        assert [r["pnl"] for r in await ctx.q("SELECT pnl FROM trades WHERE account_id = :a", a=ACCT_A)] == [50.0]
        owners = await ctx.q("SELECT external_account_id, user_id FROM trading_accounts ORDER BY external_account_id")
        assert [(r["external_account_id"], r["user_id"]) for r in owners] == [(ACCT_A, ALICE), (ACCT_B, BOB)]
    run(ctx, scenario)


def test_extension_token_is_hashed_scoped_and_revocable(ctx):
    async def scenario():
        token = await ctx.pair(ALICE)
        stored = await ctx.q("SELECT token_hash, scope FROM integration_tokens WHERE user_id = :u", u=ALICE)
        assert len(stored) == 1 and stored[0]["scope"] == "extension_ingest"
        assert token not in stored[0]["token_hash"] and len(stored[0]["token_hash"]) == 64
        # Ingest-only: not accepted as a user session.
        assert (await ctx.http.get("/auth/me", headers=bearer(token))).status_code == 401
        assert (await ctx.http.post("/auth/extension-token", headers=bearer(token))).status_code == 401
        assert (await ctx.http.post("/extension/data", headers=bearer(token), json=heartbeat())).status_code == 200
        # Revocation takes effect immediately.
        assert (await ctx.http.delete("/auth/extension-token", headers=session(ALICE))).json()["revoked"] == 1
        assert (await ctx.http.post("/extension/data", headers=bearer(token), json=heartbeat())).status_code == 401
        # Bob revoking his tokens does not touch Alice's.
        new_alice = await ctx.pair(ALICE)
        await ctx.http.delete("/auth/extension-token", headers=session(BOB))
        assert (await ctx.http.post("/extension/data", headers=bearer(new_alice), json=heartbeat())).status_code == 200
    run(ctx, scenario)


# ── 3 / 6: duplicate-free history and reconciliation ─────────────────────────

def test_repeated_history_ingestion_does_not_duplicate(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        history = [trade(), trade(symbol="XAUUSD", direction="Sell", pnl=-35.25, closedAt="2026-11-20T15:00:00.000Z"),
                   trade(pnl=12.5, closedAt="2026-11-21T09:00:00.000Z")]
        for _ in range(3):                                   # the scraper re-sends everything after each page reload
            for row in history:
                assert (await ctx.http.post("/extension/trade", headers=bearer(tok), json=row)).status_code == 200
        rows = await ctx.q("SELECT symbol, pnl FROM trades WHERE account_id = :a ORDER BY closed_at", a=ACCT_A)
        assert [(r["symbol"], r["pnl"]) for r in rows] == [("US30", 50.0), ("XAUUSD", -35.25), ("US30", 12.5)]

        # Dashboard reconciliation: journal and stats agree with the stored rows.
        journal = (await ctx.http.get("/extension/journal", params={"account_id": ACCT_A}, headers=bearer(tok))).json()
        assert len(journal["trades"]) == 3
        assert round(sum(t["pnl"] for t in journal["trades"]), 2) == round(sum(r["pnl"] for r in rows), 2) == 27.25
        stats = (await ctx.http.get("/extension/journal/stats", params={"account_id": ACCT_A}, headers=bearer(tok))).json()
        assert stats["total"] == 3
    run(ctx, scenario)


def test_trade_without_close_time_is_not_duplicated_on_resend(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        for _ in range(3):
            res = await ctx.http.post("/extension/trade", headers=bearer(tok), json=trade(closedAt=None))
            assert res.status_code == 200 and res.json()["persisted"] is True
        rows = await ctx.q("SELECT closed_at FROM trades WHERE account_id = :a", a=ACCT_A)
        assert len(rows) == 1 and rows[0]["closed_at"] is None
    run(ctx, scenario)


# ── 8: unknown stays unknown ─────────────────────────────────────────────────

def test_missing_pnl_is_rejected_not_stored_as_zero(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        res = await ctx.http.post("/extension/trade", headers=bearer(tok), json=trade(pnl=None))
        assert res.status_code == 200 and res.json()["persisted"] is False
        assert await ctx.q("SELECT 1 FROM trades WHERE account_id = :a", a=ACCT_A) == []
        lifecycle = await ctx.q("SELECT last_error FROM connector_lifecycle WHERE user_id = :u AND connector_type = 'fundingpips_extension'", u=ALICE)
        assert lifecycle and "pnl is missing" in (lifecycle[0]["last_error"] or "")
    run(ctx, scenario)


def test_missing_balance_and_equity_stay_null_and_are_kept_separate(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(balance=100250.0, equity=100180.0))
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(
            balance=None, equity=None, timestamp=datetime.now(timezone.utc).isoformat()))
        rows = await ctx.q("SELECT balance, equity FROM account_snapshots ORDER BY snapshot_time")
        assert [(r["balance"], r["equity"]) for r in rows] == [(100250.0, 100180.0), (None, None)]
    run(ctx, scenario)


# ── 4 / 5: open, partially closed and closed positions ───────────────────────

def test_two_same_symbol_positions_survive_and_partial_close_keeps_the_other(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        two = [{"symbol": "US30", "direction": "Buy", "volume": 1.0, "openPrice": 42000.5, "profit": -70.0},
               {"symbol": "US30", "direction": "Buy", "volume": 0.5, "openPrice": 42100.0, "profit": -85.0}]
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(positions=two, openPositionCount=2))
        active = await ctx.q("SELECT size, average_entry FROM positions WHERE is_active ORDER BY size")
        assert [(r["size"], r["average_entry"]) for r in active] == [(0.5, 42100.0), (1.0, 42000.5)]

        # One of them closes: exactly one stays active, with the remaining position's values.
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(positions=[two[0]], openPositionCount=1))
        active = await ctx.q("SELECT size FROM positions WHERE is_active")
        closed = await ctx.q("SELECT closed_at FROM positions WHERE NOT is_active")
        assert [r["size"] for r in active] == [1.0] and len(closed) == 1 and closed[0]["closed_at"] is not None
    run(ctx, scenario)


def test_guarded_partial_and_duplicate_position_rows_preserve_unseen_positions(ctx):
    async def scenario():
        token = await ctx.pair(ALICE)
        first = {"symbol": "EURUSD", "direction": "Buy", "openedAt": "2026-01-01T12:00:00Z"}
        second = {**first, "symbol": "GBPUSD"}

        async def send(rows, count, flag):
            response = await ctx.http.post("/extension/data", headers=bearer(token), json=heartbeat(
                accountSizeSource="reported", positions=rows, openPositionCount=count, hasPositions=flag))
            assert response.status_code == 200
            return {r["symbol"] for r in await ctx.q("SELECT symbol FROM positions WHERE is_active")}

        both = {"EURUSD", "GBPUSD"}
        assert await send([first, second], 2, True) == both
        assert await send([], None, None) == both
        assert await send([first], 2, None) == both
        assert await send([first, first], 2, True) == both
        assert await send([first], 1, True) == {"EURUSD"}
        assert await send([], 0, False) == set()
    run(ctx, scenario)


def test_flat_account_closes_all_positions_but_a_missing_list_does_not(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat())
        # A scrape that found no position rows but says positions exist must not close anything.
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(positions=[], hasPositions=True))
        assert len(await ctx.q("SELECT 1 FROM positions WHERE is_active")) == 1
        # A balance-only scrape with no position fields cannot close the previous position either.
        unknown = heartbeat(positions=[])
        del unknown["hasPositions"], unknown["openPositionCount"]
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=unknown)).status_code == 200
        assert len(await ctx.q("SELECT 1 FROM positions WHERE is_active")) == 1
        legacy = heartbeat(positions=[], hasPositions=False, openPositionCount=0,
                           accountSize=10000, accountType="2step_master",
                           riskPerTradeIdea={"applicable": False})
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=legacy)).status_code == 200
        assert len(await ctx.q("SELECT 1 FROM positions WHERE is_active")) == 1
        # The page says the account is flat: everything is closed.
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(positions=[], hasPositions=False, openPositionCount=0))
        assert await ctx.q("SELECT 1 FROM positions WHERE is_active") == []
    run(ctx, scenario)


# ── 9 / 10: freshness and dashboard ──────────────────────────────────────────

def test_dashboard_workspace_lists_owned_account_with_last_sync_time(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat())
        await ctx.http.post("/extension/trade", headers=bearer(tok), json=trade())
        res = await ctx.http.get("/accounts/workspaces", headers=session(ALICE))
        assert res.status_code == 200, res.text
        body = res.json()
        workspaces = body.get("workspaces") or body.get("accounts") or body
        ids = [w["external_account_id"] for w in workspaces]
        assert ids == [ACCT_A]
        assert workspaces[0]["last_sync_at"] is not None
        bob = await ctx.http.get("/accounts/workspaces", headers=session(BOB))
        assert bob.status_code == 200 and bob.json()["workspaces"] == []
        overview = await ctx.http.get("/connectors/overview", headers=session(ALICE))
        assert overview.status_code == 200, overview.text
    run(ctx, scenario)


async def _age_heartbeat(ctx, account, seconds):
    """Pretend the last heartbeat arrived `seconds` ago, in the database and in this process's cache."""
    when = datetime.now(timezone.utc) - timedelta(seconds=seconds)
    async with ctx.db.begin() as conn:
        await conn.execute(text("""UPDATE trading_accounts SET metadata = jsonb_set(metadata, '{last_heartbeat,received_at}', to_jsonb(CAST(:t AS TEXT)))
                                   WHERE external_account_id = :a"""), {"t": when.isoformat(), "a": account})
    main.account_data_store.pop(account, None)


def test_stale_account_keeps_its_last_values_and_says_how_old_they_are(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat())
        live = (await ctx.http.get("/extension/status", headers=bearer(tok))).json()
        assert live["accounts"][ACCT_A]["freshness"]["state"] == "live" and live["stale_accounts"] == {}

        await _age_heartbeat(ctx, ACCT_A, main.ACCOUNT_DATA_TTL_SECONDS + 300)
        body = (await ctx.http.get("/extension/status", headers=bearer(tok))).json()
        assert body["accounts"] == {}                       # never presented as live
        stale = body["stale_accounts"][ACCT_A]
        assert stale["balance"] == 100250.0 and stale["equity"] == 100180.0 and stale["positions"][0]["symbol"] == "US30"
        assert stale["freshness"]["state"] == "stale" and stale["freshness"]["age_seconds"] >= main.ACCOUNT_DATA_TTL_SECONDS + 290
        # Bob sees neither the live nor the stale view of Alice's account.
        bob = (await ctx.http.get("/extension/status", headers=bearer(await ctx.pair(BOB)))).json()
        assert bob["accounts"] == {} and bob["stale_accounts"] == {}
        # A new heartbeat makes it live again.
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(balance=100300.0))
        again = (await ctx.http.get("/extension/status", headers=bearer(tok))).json()
        assert again["accounts"][ACCT_A]["balance"] == 100300.0 and again["stale_accounts"] == {}
    run(ctx, scenario)


def test_live_view_survives_a_restart_and_is_shared_with_another_replica(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(url="https://app.fundingpips.com/secret-path"))
        main.account_data_store.clear()                     # process restart / request served by another replica
        body = (await ctx.http.get("/extension/status", headers=session(ALICE))).json()
        acct = body["accounts"][ACCT_A]
        assert acct["balance"] == 100250.0 and acct["equity"] == 100180.0 and acct["freshness"]["state"] == "live"
        stored = (await ctx.q("SELECT metadata->'last_heartbeat' AS hb FROM trading_accounts WHERE external_account_id = :a", a=ACCT_A))[0]["hb"]
        hb = stored if isinstance(stored, dict) else __import__("json").loads(stored)
        assert "url" not in hb and "telegramUserId" not in hb and "closedTrades" not in hb   # display fields only
        assert "url" not in acct
    run(ctx, scenario)


def test_risk_alert_does_not_fire_again_after_a_restart(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        warn = [{"type": "daily_loss", "level": "warning", "message": "Daily loss at 80%"}]
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(alerts=warn))
        assert len([m for _, m in ctx.telegram if "Daily loss" in m]) == 1
        main.account_data_store.clear()                     # restart
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(alerts=warn))
        assert len([m for _, m in ctx.telegram if "Daily loss" in m]) == 1
        crit = [{"type": "daily_loss", "level": "critical", "message": "Daily loss at 95%"}]
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(alerts=crit))
        assert len([m for _, m in ctx.telegram if "Daily loss" in m]) == 2   # a real escalation still notifies
    run(ctx, scenario)


# ── 11: disconnect / reconnect ───────────────────────────────────────────────

def test_disconnect_then_reconnect_recovers_without_losing_history(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat())
        await ctx.http.post("/extension/trade", headers=bearer(tok), json=trade())
        res = await ctx.http.post("/connectors/fundingpips_extension/disconnect", headers=session(ALICE))
        assert res.status_code == 200, res.text
        assert (await ctx.q("SELECT is_active FROM trading_accounts WHERE external_account_id = :a", a=ACCT_A))[0]["is_active"] is False
        # Bob cannot take over a disconnected account.
        tok_b = await ctx.pair(BOB)
        assert (await ctx.http.post("/extension/data", headers=bearer(tok_b), json=heartbeat())).status_code == 403
        # Alice's extension keeps running, but the disconnect was her choice: it is not undone automatically.
        res = await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat())
        assert res.status_code == 409 and res.json()["reconnect_required"] is True
        assert (await ctx.q("SELECT is_active FROM trading_accounts WHERE external_account_id = :a", a=ACCT_A))[0]["is_active"] is False
        # She reconnects explicitly ("add account" form); then the extension resumes: the same account row is
        # reactivated, history intact, no duplicate account.
        res = await ctx.http.post("/auth/link-account", params={"account_id": ACCT_A, "reconnect": "true"}, headers=session(ALICE))
        assert res.status_code == 200, res.text
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat())).status_code == 200
        accounts = await ctx.q("SELECT user_id, is_active FROM trading_accounts WHERE external_account_id = :a", a=ACCT_A)
        assert [(r["user_id"], r["is_active"]) for r in accounts] == [(ALICE, True)]
        assert len(await ctx.q("SELECT 1 FROM trades WHERE account_id = :a", a=ACCT_A)) == 1
    run(ctx, scenario)


# ── 12: Telegram notifications ───────────────────────────────────────────────

def test_closed_trade_alert_is_sent_once_to_the_owner_even_when_the_extension_retries(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        close = {"accountId": ACCT_A, "symbol": "US30", "direction": "Buy", "volume": 1.0, "openPrice": 42000.5,
                 "pnl": 50.0, "balanceAfter": 100300.0, "dailyLossLimit": 5000, "overallLossLimit": 10000}
        payload = heartbeat(positions=[], hasPositions=False, closedTrades=[close])
        for _ in range(3):                  # lost responses / second tab: the same queued close arrives again
            assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=payload)).status_code == 200
        closed_msgs = [(chat, m) for chat, m in ctx.telegram if "Trade Closed" in m]
        assert len(closed_msgs) == 1 and closed_msgs[0][0] == ALICE and "+50.00" in closed_msgs[0][1]
        # A genuinely different close is still notified.
        second = {**close, "pnl": -20.0, "balanceAfter": 100280.0}
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(positions=[], hasPositions=False, closedTrades=[second]))
        assert len([m for _, m in ctx.telegram if "Trade Closed" in m]) == 2
        # Nothing was ever addressed to anyone but the owner.
        assert {chat for chat, _ in ctx.telegram} == {ALICE}
    run(ctx, scenario)


def test_unlink_and_relink_does_not_replay_old_close_alerts_and_the_next_close_alerts_once(ctx):
    """Owner-reported: relinking an account replayed old trade alerts. After unlink + relink (new extension
    token, process restart), the extension resending closes it already reported must not alert again; the
    next normal close must alert exactly once."""
    async def scenario():
        tok = await ctx.pair(ALICE)
        old = [{"accountId": ACCT_A, "symbol": "US30", "direction": "Buy", "volume": 1.0, "openPrice": 42000.5,
                "pnl": 50.0, "balanceAfter": 100300.0, "dailyLossLimit": 5000, "overallLossLimit": 10000},
               {"accountId": ACCT_A, "symbol": "NAS100", "direction": "Sell", "volume": 2.0, "openPrice": 18000.0,
                "pnl": -30.0, "balanceAfter": 100270.0, "dailyLossLimit": 5000, "overallLossLimit": 10000}]
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(positions=[], hasPositions=False, closedTrades=old))
        assert len([m for _, m in ctx.telegram if "Trade Closed" in m]) == 2

        assert (await ctx.http.post("/connectors/fundingpips_extension/disconnect", headers=session(ALICE))).status_code == 200
        main.account_data_store.clear()                     # restart between unlink and relink
        relinked = await ctx.pair(ALICE)                    # extension paired again: a new token
        # Pairing happens automatically at sign-in, so it does not undo the disconnect; the trader relinks the
        # account explicitly ("add account" form: reconnect=true).
        assert (await ctx.http.post("/extension/data", headers=bearer(relinked),
                                    json=heartbeat(positions=[], hasPositions=False, closedTrades=old))).status_code == 409
        res = await ctx.http.post("/auth/link-account", params={"account_id": ACCT_A, "reconnect": "true"}, headers=session(ALICE))
        assert res.status_code == 200, res.text
        for _ in range(2):                                  # queue / history resent after the relink
            res = await ctx.http.post("/extension/data", headers=bearer(relinked),
                                      json=heartbeat(positions=[], hasPositions=False, closedTrades=old))
            assert res.status_code == 200, res.text
        assert len([m for _, m in ctx.telegram if "Trade Closed" in m]) == 2      # nothing replayed

        new = {**old[0], "symbol": "GER40", "pnl": 15.0, "balanceAfter": 100285.0}
        for _ in range(2):
            await ctx.http.post("/extension/data", headers=bearer(relinked),
                                json=heartbeat(positions=[], hasPositions=False, closedTrades=old + [new]))
        closed = [m for _, m in ctx.telegram if "Trade Closed" in m]
        assert len(closed) == 3 and "GER40" in closed[-1]
    run(ctx, scenario)


def test_no_telegram_for_rejected_writes(ctx):
    async def scenario():
        tok_a, tok_b = await ctx.pair(ALICE), await ctx.pair(BOB)
        await ctx.http.post("/extension/data", headers=bearer(tok_a), json=heartbeat())
        ctx.telegram.clear()
        close = {"symbol": "US30", "direction": "Buy", "pnl": 999.0, "balanceAfter": 1.0}
        res = await ctx.http.post("/extension/data", headers=bearer(tok_b), json=heartbeat(closedTrades=[close]))
        assert res.status_code == 403 and ctx.telegram == []
        res = await ctx.http.post("/extension/data", json=heartbeat(closedTrades=[close]))
        assert res.status_code == 401 and ctx.telegram == []
    run(ctx, scenario)


CLOSE = {"accountId": ACCT_A, "symbol": "NAS100", "direction": "Sell", "volume": 2.0, "openPrice": 18500.0,
         "pnl": -42.5, "balanceAfter": 100207.5, "dailyLossLimit": 5000, "overallLossLimit": 10000}


async def _receipts(ctx):
    rows = await ctx.q("SELECT event_key FROM telegram_alert_receipts WHERE user_id = :u AND event_key LIKE 'closed_trade:%'", u=ALICE)
    return [r["event_key"] for r in rows]


def test_failed_closed_trade_alert_stays_retryable_then_is_sent_once(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        payload = heartbeat(positions=[], hasPositions=False, closedTrades=[CLOSE])
        ctx.telegram_failures = 1                                   # Telegram rejects the first attempt
        first = await ctx.http.post("/extension/data", headers=bearer(tok), json=payload)
        # Non-2xx: the extension keeps the close queued and resends it on its next poll.
        assert first.status_code == 503 and first.json()["retryable"] is True and first.json()["undelivered_closed_trades"] == 1
        assert ctx.telegram == [] and await _receipts(ctx) == []    # no receipt left behind to suppress the retry
        # The snapshot was still stored on the failed attempt.
        assert len(await ctx.q("SELECT 1 FROM account_snapshots")) == 1

        retry = await ctx.http.post("/extension/data", headers=bearer(tok), json=payload)
        assert retry.status_code == 200
        assert [(chat, "Trade Closed" in m and "-42.50" in m) for chat, m in ctx.telegram] == [(ALICE, True)]
        assert len(await _receipts(ctx)) == 1

        for _ in range(3):                                          # later re-sends: suppressed, still 2xx
            assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=payload)).status_code == 200
        assert len(ctx.telegram) == 1 and ctx.telegram_attempts == 2
    run(ctx, scenario)


def test_concurrent_retries_from_several_processes_send_once(ctx):
    """Each concurrent request runs on its own database connection (NullPool), so PostgreSQL arbitrates the
    receipt exactly as it does between separate web processes sharing the database."""
    async def scenario():
        tok = await ctx.pair(ALICE)
        payload = heartbeat(positions=[], hasPositions=False, closedTrades=[CLOSE])
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat())   # account exists
        ctx.telegram_delay = 0.3                                    # keep the first send in flight
        results = await asyncio.gather(*(ctx.http.post("/extension/data", headers=bearer(tok), json=payload) for _ in range(5)))
        assert [r.status_code for r in results] == [200] * 5
        assert len([m for _, m in ctx.telegram if "Trade Closed" in m]) == 1 and len(await _receipts(ctx)) == 1
    run(ctx, scenario)


def test_concurrent_retry_after_a_failed_in_flight_send_still_delivers(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat())
        payload = heartbeat(positions=[], hasPositions=False, closedTrades=[CLOSE])
        ctx.telegram_delay, ctx.telegram_failures = 0.3, 1          # whichever attempt sends first fails
        results = await asyncio.gather(*(ctx.http.post("/extension/data", headers=bearer(tok), json=payload) for _ in range(3)))
        codes = sorted(r.status_code for r in results)
        assert codes.count(503) == 1 and codes.count(200) == 2
        assert len([m for _, m in ctx.telegram if "Trade Closed" in m]) == 1 and len(await _receipts(ctx)) == 1
    run(ctx, scenario)


def test_without_a_bot_token_closed_trades_are_not_blocked(ctx, monkeypatch):
    async def scenario():
        monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
        tok = await ctx.pair(ALICE)
        res = await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(closedTrades=[CLOSE]))
        assert res.status_code == 200 and ctx.telegram_attempts == 0 and await _receipts(ctx) == []
    run(ctx, scenario)


ACCT_A2 = "FP-1000003"


def test_disconnect_removes_the_account_from_status_and_payout_even_with_a_warm_cache(ctx, monkeypatch):
    async def scenario():
        tok = await ctx.pair(ALICE)
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat())
        warm = (await ctx.http.get("/extension/status", headers=session(ALICE))).json()
        assert ACCT_A in warm["accounts"]                                   # cache is warm and the account is live

        seen = []

        async def capture(acct_id, acct):
            seen.append((acct_id, dict(acct)))
            return {"account": acct_id}
        monkeypatch.setattr(main, "evaluate_payout_eligibility", capture)
        await ctx.http.get("/extension/payout", params={"account_id": ACCT_A}, headers=session(ALICE))
        assert seen[-1][1].get("balance") == 100250.0                      # live inputs used while active

        res = await ctx.http.post("/connectors/fundingpips_extension/disconnect", headers=session(ALICE))
        assert res.status_code == 200
        # The disconnect route does not touch this process's cache (as when another replica handles it).
        assert ACCT_A in main.account_data_store

        body = (await ctx.http.get("/extension/status", headers=session(ALICE))).json()
        assert ACCT_A not in body["accounts"] and ACCT_A not in body["stale_accounts"]
        assert body == {"accounts": {}, "count": 0, "stale_accounts": {}}
        assert ACCT_A not in main.account_data_store                       # evicted, not merely hidden

        await ctx.http.get("/extension/payout", params={"account_id": ACCT_A}, headers=session(ALICE))
        assert seen[-1] == (ACCT_A, {})                                   # no cached live values for a disconnected account
    run(ctx, scenario)


def test_deactivated_account_is_dropped_but_an_active_stale_account_keeps_its_last_values(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(ACCT_A))
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(ACCT_A2, balance=50100.0, equity=50050.0))
        both = (await ctx.http.get("/extension/status", headers=session(ALICE))).json()
        assert set(both["accounts"]) == {ACCT_A, ACCT_A2}

        res = await ctx.http.post(f"/auth/accounts/{ACCT_A2}/deactivate", headers=session(ALICE))
        assert res.status_code == 200, res.text
        await _age_heartbeat(ctx, ACCT_A, main.ACCOUNT_DATA_TTL_SECONDS + 600)   # A's feed stopped 12 min ago
        assert ACCT_A2 in main.account_data_store                                # A2 still cached here

        body = (await ctx.http.get("/extension/status", headers=session(ALICE))).json()
        assert body["accounts"] == {}
        assert set(body["stale_accounts"]) == {ACCT_A}                           # deactivated A2 is in neither field
        stale = body["stale_accounts"][ACCT_A]
        assert stale["balance"] == 100250.0 and stale["equity"] == 100180.0 and stale["freshness"]["state"] == "stale"
    run(ctx, scenario)


def test_status_governance_is_per_user(ctx):
    async def scenario():
        tok_a, tok_b = await ctx.pair(ALICE), await ctx.pair(BOB)
        await ctx.http.post("/extension/data", headers=bearer(tok_a), json=heartbeat(ACCT_A))
        await ctx.http.post("/extension/data", headers=bearer(tok_b), json=heartbeat(ACCT_B))
        await ctx.http.post("/connectors/fundingpips_extension/disconnect", headers=session(BOB))
        bob = (await ctx.http.get("/extension/status", headers=session(BOB))).json()
        assert bob == {"accounts": {}, "count": 0, "stale_accounts": {}}
        # Bob's request evicted only Bob's entry; Alice's cached account and view are untouched.
        assert ACCT_A in main.account_data_store and ACCT_B not in main.account_data_store
        alice = (await ctx.http.get("/extension/status", headers=session(ALICE))).json()
        assert set(alice["accounts"]) == {ACCT_A} and alice["stale_accounts"] == {}
    run(ctx, scenario)


# ── closed-trade alerts: permanent vs transient Telegram failures ─────────────
# These run the REAL community_bot.api (reply parsing + classification); only the HTTP transport is
# scripted. Each entry answers one sendMessage call: "ok", (status, json_body), ("raw", status, text) or an
# httpx exception instance.

BOT_TOKEN = "123456:SECRET-test-token-value"
BLOCKED = (403, {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"})
CHAT_GONE = (400, {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"})
RATE_LIMITED = (429, {"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 7",
                      "parameters": {"retry_after": 7}})
SERVER_DOWN = ("raw", 502, "<html>Bad Gateway</html>")


@pytest.fixture
def telegram_http(ctx, monkeypatch):
    import httpx
    from urllib.parse import parse_qs
    script, sent = [], []
    monkeypatch.setattr(community_bot, "api", REAL_TELEGRAM_API)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", BOT_TOKEN)

    def handler(request):
        assert request.url.path.endswith("/sendMessage")
        step = script.pop(0) if script else "ok"
        if isinstance(step, Exception):
            raise step
        if step == "ok":
            sent.append(parse_qs(request.content.decode())["chat_id"][0])
            return httpx.Response(200, json={"ok": True, "result": {"message_id": len(sent)}})
        if step[0] == "raw":
            return httpx.Response(step[1], text=step[2])
        return httpx.Response(step[0], json=step[1])

    real_client = httpx.AsyncClient
    # httpx is one module: patch only clients created without their own transport (deliver's Telegram
    # client), not the test's ASGI client.
    monkeypatch.setattr(community_bot.httpx, "AsyncClient",
                        lambda *a, **k: real_client(*a, **k) if "transport" in k
                        else real_client(*a, transport=httpx.MockTransport(handler), **k))
    return script, sent


def _close(symbol, pnl, balance):
    return {**CLOSE, "symbol": symbol, "pnl": pnl, "balanceAfter": balance}


def test_permanently_rejected_alert_is_settled_and_never_retried(ctx, telegram_http, caplog):
    script, sent = telegram_http

    async def scenario():
        tok = await ctx.pair(ALICE)
        payload = heartbeat(positions=[], hasPositions=False, closedTrades=[CLOSE])
        script.append(BLOCKED)                                       # the user blocked the bot
        with caplog.at_level("WARNING"):
            first = await ctx.http.post("/extension/data", headers=bearer(tok), json=payload)
        assert first.status_code == 200 and first.json()["rejected_closed_trades"] == 1   # 2xx: the extension drops it
        assert len(await _receipts(ctx)) == 1                         # settled, not left retryable
        assert "error_code=403" in caplog.text
        for leaked in (BOT_TOKEN, "SECRET", "blocked by the user", "api.telegram.org"):
            assert leaked not in caplog.text
        # Even if the same alert is replayed (another tab, an old queue), Telegram is not called again.
        for _ in range(3):
            res = await ctx.http.post("/extension/data", headers=bearer(tok), json=payload)
            assert res.status_code == 200 and res.json()["rejected_closed_trades"] == 0
        assert sent == [] and script == []
    run(ctx, scenario)


@pytest.mark.parametrize("failure", ["5xx", "429", "network", "timeout"])
def test_transient_failure_is_retried_then_delivered_once(ctx, telegram_http, failure, caplog):
    import httpx
    script, sent = telegram_http
    step = {"5xx": SERVER_DOWN, "429": RATE_LIMITED, "network": httpx.ConnectError("connection refused"),
            "timeout": httpx.ReadTimeout("timed out")}[failure]

    async def scenario():
        tok = await ctx.pair(ALICE)
        payload = heartbeat(positions=[], hasPositions=False, closedTrades=[CLOSE])
        script.append(step)
        with caplog.at_level("WARNING"):
            first = await ctx.http.post("/extension/data", headers=bearer(tok), json=payload)
        assert first.status_code == 503 and first.json()["undelivered_closed_trades"] == 1
        assert first.json()["rejected_closed_trades"] == 0
        assert await _receipts(ctx) == []                             # rolled back: still retryable
        for leaked in (BOT_TOKEN, "SECRET", "Bad Gateway", "Too Many Requests", "api.telegram.org"):
            assert leaked not in caplog.text
        retry = await ctx.http.post("/extension/data", headers=bearer(tok), json=payload)
        assert retry.status_code == 200 and sent == [ALICE]
        replay = await ctx.http.post("/extension/data", headers=bearer(tok), json=payload)
        assert replay.status_code == 200 and sent == [ALICE]          # delivered alert suppressed on replay
    run(ctx, scenario)


def test_mixed_batch_retries_only_the_transient_alert(ctx, telegram_http):
    script, sent = telegram_http

    async def scenario():
        tok = await ctx.pair(ALICE)
        delivered = _close("US30", 50.0, 100300.0)
        rejected = _close("XAUUSD", -20.0, 100280.0)
        transient = _close("GER40", 10.0, 100290.0)
        payload = heartbeat(positions=[], hasPositions=False, closedTrades=[delivered, rejected, transient])
        script.extend(["ok", CHAT_GONE, SERVER_DOWN])
        first = await ctx.http.post("/extension/data", headers=bearer(tok), json=payload)
        body = first.json()
        assert first.status_code == 503 and body["undelivered_closed_trades"] == 1 and body["rejected_closed_trades"] == 1
        assert sent == [ALICE] and len(await _receipts(ctx)) == 2     # delivered + rejected settled; transient open

        # The extension resends the whole batch after a 503: only the transient alert reaches Telegram.
        retry = await ctx.http.post("/extension/data", headers=bearer(tok), json=payload)
        assert retry.status_code == 200 and retry.json()["rejected_closed_trades"] == 0
        assert sent == [ALICE, ALICE] and len(await _receipts(ctx)) == 3
        again = await ctx.http.post("/extension/data", headers=bearer(tok), json=payload)
        assert again.status_code == 200 and sent == [ALICE, ALICE] and script == []
    run(ctx, scenario)


def test_repeat_heartbeats_without_or_with_naive_timestamps_do_not_fail(ctx):
    # A client that sends no timestamp (the route fills one in) or one without an offset must not hit a
    # naive/aware comparison on the next heartbeat: that answered 500 to every repeat (found in local live QA).
    async def scenario():
        tok = await ctx.pair(ALICE)
        no_ts = heartbeat(); no_ts.pop("timestamp")
        codes = [(await ctx.http.post("/extension/data", headers=bearer(tok), json=no_ts)).status_code for _ in range(3)]
        naive = heartbeat(timestamp=datetime.now(timezone.utc).replace(tzinfo=None).isoformat())
        codes.append((await ctx.http.post("/extension/data", headers=bearer(tok), json=naive)).status_code)
        codes.append((await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat())).status_code)
        assert codes == [200] * 5, codes
        rows = await ctx.q("SELECT snapshot_time FROM account_snapshots")
        assert rows and all(r["snapshot_time"].tzinfo is not None for r in rows)
    run(ctx, scenario)


def test_payout_says_when_it_has_no_live_inputs_instead_of_assuming_a_flat_account(ctx):
    # Below the starting balance while live; after the feed stops, the evaluation would otherwise fall back to
    # balance = account size ("0 %, not breached"). The response must say its inputs are unavailable.
    async def scenario():
        tok = await ctx.pair(ALICE)
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(balance=98500.0, equity=98400.0))
        live = (await ctx.http.get("/extension/payout", params={"account_id": ACCT_A}, headers=session(ALICE))).json()
        assert live["inputs_available"] is True and live["profit_pct"] == -1.5

        await _age_heartbeat(ctx, ACCT_A, main.ACCOUNT_DATA_TTL_SECONDS + 600)
        stale = (await ctx.http.get("/extension/payout", params={"account_id": ACCT_A}, headers=session(ALICE))).json()
        assert stale["inputs_available"] is False
    run(ctx, scenario)


def test_unknown_size_trade_ingest_does_not_assume_a_10000_limit(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        pending = trade(pnl=24000.0, accountSize=None, accountSizeSource="unknown")
        first = await ctx.http.post("/extension/trade", headers=bearer(tok), json=pending)
        assert first.json()["persisted"] is True
        await ctx.http.post("/extension/trade", headers=bearer(tok), json=pending)
        bounded = trade(pnl=25000.0, accountSize=10000, accountSizeSource="reported")
        assert (await ctx.http.post("/extension/trade", headers=bearer(tok), json=bounded)).json()["persisted"] is False
        assert [float(row["pnl"]) for row in await ctx.q("SELECT pnl FROM trades")] == [24000.0]
    run(ctx, scenario)

@pytest.mark.parametrize("guarded", [False, True], ids=["v12", "guarded203"])
def test_unkeyed_scraped_legs_do_not_invent_completeness(ctx, guarded):
    async def scenario():
        token = await ctx.pair(ALICE)
        first = {"symbol": "US30", "direction": "Buy", "volume": 1, "openPrice": 42000, "profit": 5}
        other = {**first, "symbol": "EURUSD", "openPrice": 1.11}
        second = {**first, "openPrice": 42100}
        async def send(rows):
            payload = heartbeat(accountType="2step_eval", positions=rows, hasPositions=True,
                                openPositionCount=len(rows), riskPerTradeIdea={"applicable": False})
            if guarded:
                payload.update(accountSizeSource="reported", accountTypeSource="reported")
            response = await ctx.http.post("/extension/data", headers=bearer(token), json=payload)
            assert response.status_code == 200, response.text
            return {r["average_entry"]: r["position_key"] for r in await ctx.q(
                "SELECT position_key, average_entry FROM positions WHERE is_active")}
        original = await send([first, other])
        assert set(original) == {42000, 1.11}
        assert await send([first, {**first, "profit": 6}]) == original
        distinct = await send([first, second, other])
        assert len(distinct) == 3
        # Distinct display legs alone do not prove that an unrelated position is gone.
        assert await send([first, second]) == distinct
        assert await send([second, first, other]) == distinct
        assert await send([second]) == ({42100: distinct[42100]} if guarded else distinct)
    run(ctx, scenario)


@pytest.mark.parametrize("concurrent", [False, True], ids=["sequential", "concurrent"])
def test_stale_observation_cannot_close_reopen_or_replace_new_state(ctx, concurrent):
    async def scenario():
        token = await ctx.pair(ALICE)
        base = datetime.now(timezone.utc) - timedelta(seconds=10)
        pos = {"symbol": "US30", "direction": "Buy", "volume": 1, "openPrice": 42000, "profit": 2}
        def sample(offset, rows, balance):
            return heartbeat(positions=rows, openPositionCount=len(rows), hasPositions=bool(rows),
                             accountSizeSource="reported", balance=balance,
                             timestamp=(base + timedelta(seconds=offset)).isoformat())
        async def post(body):
            r = await ctx.http.post("/extension/data", headers=bearer(token), json=body)
            assert r.status_code == 200, r.text
        async def deliver(newer, older):
            if concurrent:
                await asyncio.gather(post(newer), post(older))
            else:
                await post(newer)
                await post(older)
        await post(sample(0, [pos], 10000))
        await deliver(sample(3, [pos], 11000), sample(1, [], 9000))
        assert len(await ctx.q("SELECT 1 FROM positions WHERE is_active")) == 1
        await deliver(sample(6, [], 12000), sample(4, [pos], 8000))
        await post({**sample(7, [pos], 7000), "timestamp": None})
        await post(sample(600, [pos], 5000))
        await post(sample(6, [pos], 6000))
        assert await ctx.q("SELECT 1 FROM positions WHERE is_active") == []
        row = (await ctx.q("SELECT metadata->'last_heartbeat'->>'balance' AS balance FROM trading_accounts"))[0]
        assert float(row["balance"]) == 12000
        assert main.account_data_store[ACCT_A]["balance"] == 12000
    run(ctx, scenario)

def test_failed_heartbeat_transaction_keeps_previous_view_and_can_retry(ctx, monkeypatch):
    async def scenario():
        tok = await ctx.pair(ALICE)
        async def post(payload):
            return await ctx.http.post("/extension/data", headers=bearer(tok), json=payload)
        assert (await post(heartbeat())).status_code == 200
        cached = dict(main.account_data_store[ACCT_A])
        flat = heartbeat(positions=[], hasPositions=False, openPositionCount=0, balance=90000)
        async def fail_after_heartbeat(*args, **kwargs):
            raise RuntimeError("synthetic failure after persisted heartbeat")
        with monkeypatch.context() as patch:
            patch.setattr(main, "db_link_account", fail_after_heartbeat)
            with pytest.raises(RuntimeError, match="synthetic failure"):
                await post(flat)
        assert main.account_data_store[ACCT_A] == cached
        assert len(await ctx.q("SELECT 1 FROM positions WHERE is_active")) == 1
        assert not await ctx.q("SELECT 1 FROM account_snapshots WHERE balance=90000")
        assert (await ctx.q("SELECT metadata->'last_heartbeat'->>'timestamp' AS ts FROM trading_accounts"))[0]["ts"] == cached["timestamp"]
        assert (await post(flat)).status_code == 200
        assert not await ctx.q("SELECT 1 FROM positions WHERE is_active")
        assert main.account_data_store[ACCT_A]["balance"] == 90000
    run(ctx, scenario)


def test_freshness_and_unreconciled_count_survive_rehydration(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        first = {"symbol":"EURUSD", "direction":"Buy", "volume":1, "openPrice":1.1}
        prior = datetime.now(timezone.utc) - timedelta(seconds=90)
        sample = heartbeat(timestamp=prior.isoformat(), positions=[first, {**first, "openPrice":1.2}], openPositionCount=2)
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=sample)).status_code == 200
        main.account_data_store.clear()
        entry = (await ctx.http.get("/extension/status", headers=bearer(tok))).json()["accounts"][ACCT_A]
        assert entry["openPositionCount"] == 2 and entry["positionsReconciled"] is False
        fresh = entry["freshness"]
        assert fresh["received_age_seconds"] < 15
        assert fresh["client_timestamp_age_seconds"] >= 90
        assert fresh["age_seconds"] >= 90
        # A recent receipt cannot extend liveness beyond the client's timestamp window.
        main.account_data_store[ACCT_A]["timestamp"] = (prior - timedelta(seconds=60)).isoformat()
        assert not main.get_live_account(ACCT_A)
    run(ctx, scenario)


def test_clock_rejection_warning_restart_and_notification_retry(ctx):
    async def scenario():
        token = await ctx.pair(ALICE)
        bad = heartbeat(closedTrades=[CLOSE], timestamp=(datetime.now(timezone.utc) + timedelta(hours=3)).isoformat())
        ctx.telegram_failures = 1
        async def send(packet):
            return await ctx.http.post("/extension/data", headers=bearer(token), json=packet)
        first = await send(bad)
        assert first.status_code == 503 and first.json()["stateAccepted"] is False
        second = (await send(bad)).json()
        assert second["stateDisposition"] == "clock_window" and "balance" not in second
        assert second["closedTradesSettled"] == 1
        assert (await send(bad)).json()["closedTradesSettled"] == 1
        assert len(await _receipts(ctx)) == 1
        main.account_data_store.clear()
        status = (await ctx.http.get("/extension/status", headers=session(ALICE))).json()
        assert ACCT_A not in status["accounts"] and status["stale_accounts"][ACCT_A]["clockWarning"]
        assert (await send(heartbeat())).json()["stateAccepted"]
        status = (await ctx.http.get("/extension/status", headers=session(ALICE))).json()
        assert ACCT_A in status["accounts"] and ACCT_A not in status["stale_accounts"]
    run(ctx, scenario)


def test_persisted_future_clock_correction_cannot_reopen_from_replay(ctx):
    async def scenario():
        token = await ctx.pair(ALICE)
        async def send(packet):
            return (await ctx.http.post("/extension/data", headers=bearer(token), json=packet)).json()
        now = datetime.now(timezone.utc)
        future = now + timedelta(hours=3)
        poisoned = heartbeat(timestamp=future.isoformat())
        assert (await send(heartbeat()))["stateAccepted"]
        async with ctx.db.begin() as conn:
            await conn.execute(text("""UPDATE trading_accounts SET metadata = jsonb_set(
                jsonb_set(metadata, '{last_heartbeat,timestamp}', to_jsonb(CAST(:stamp AS text))),
                '{last_heartbeat,received_at}', to_jsonb(CAST(:receipt AS text)))"""),
                {"stamp": future.isoformat(), "receipt": (now - timedelta(minutes=1)).isoformat()})
        main.account_data_store.clear()
        status = (await ctx.http.get("/extension/status", headers=session(ALICE))).json()
        assert status["stale_accounts"][ACCT_A]["clockWarning"]
        delayed = heartbeat(timestamp=(now - timedelta(seconds=45)).isoformat())
        assert (await send(delayed))["stateDisposition"] == "recovery_wait"
        flat = heartbeat(timestamp=now.isoformat(), positions=[], hasPositions=False, openPositionCount=0)
        assert (await send(flat))["stateAccepted"]
        assert (await send(flat))["stateDisposition"] == "out_of_order"
        assert (await send(poisoned))["stateAccepted"] is False
        assert await ctx.q("SELECT 1 FROM positions WHERE is_active") == []
    run(ctx, scenario)


@pytest.mark.parametrize("offset,paused", [(-600, False), (600, True)])
def test_clock_attempt_keeps_accepted_history_and_freshness(ctx, offset, paused):
    async def scenario():
        token = await ctx.pair(ALICE)
        now = datetime.now(timezone.utc)
        async def send(stamp, balance, **fields):
            packet = heartbeat(timestamp=stamp.isoformat(), balance=balance, **fields)
            return (await ctx.http.post("/extension/data", headers=bearer(token), json=packet)).json()
        async def status():
            return (await ctx.http.get("/extension/status", headers=session(ALICE))).json()
        assert (await send(now, 100250, accountSizeSource="reported"))["stateAccepted"]
        original = (await status())["accounts"][ACCT_A]
        ack = await send(now + timedelta(seconds=offset), 900000, **({"accountSizeSource": "reported"} if paused else {"riskPerTradeIdea": {}}))
        for cold in (False, True):
            if cold:
                main.account_data_store.clear()
            body = await status()
            account = body["stale_accounts" if paused else "accounts"][ACCT_A]
            assert account["balance"] == original["balance"]
            assert account["last_updated"] == original["last_updated"]
            fresh = account["freshness"]
            assert fresh["accepted_observation_at"] == original["timestamp"]
            assert fresh["accepted_received_at"] == original["last_updated"]
            assert bool(fresh["clock_warning_at"]) == paused
            assert fresh["last_attempt_at"] > fresh["accepted_received_at"]
        assert ack["stateAccepted"] is False and ack["telegramLinked"] is True
    run(ctx, scenario)


def test_retired_local_time_history_cannot_reinsert_old_keys(ctx):
    async def scenario():
        token = await ctx.pair(ALICE)
        await ctx.http.post("/extension/data", headers=bearer(token), json=heartbeat())
        old = trade()
        del old["closeOccurrence"]
        for source in (None, "unknown", "Scraper"):
            assert (await ctx.http.post("/extension/trade", headers=bearer(token), json=dict(old, source=source))).status_code == 409
        del old["source"]
        for endpoint in ("/extension/trade", "/journal/trade"):
            assert (await ctx.http.post(endpoint, headers=bearer(token), json=old)).status_code == 409
        assert not await ctx.q("SELECT 1 FROM trades")
    run(ctx, scenario)

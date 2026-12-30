"""FundingPips account lifecycle integrity, against a real PostgreSQL.

An explicit disconnect (POST /connectors/{type}/disconnect) and an account removal ("Remove account",
POST /auth/accounts/{id}/deactivate) are the user's choice. Nothing automatic may undo them: page reloads and
authentication polling (GET /auth/me), Telegram legacy and OIDC sign-in, legacy-account hydration, the startup
backfill, the extension (heartbeats, trades, its automatic link call), the sign-in relink and background
ingest. Only an explicit reconnect does: POST /auth/link-account?reconnect=true (the "add account" form) or
POST /connectors/{type}/connect. Ordinary reads write nothing.

Synthetic identities only (555-01xx). Runs only when TALITRADE_TEST_DATABASE_URL names a disposable test
database; the app's tables are dropped and recreated for every test.
"""
import asyncio
import hashlib
import hmac
import os
import sys
from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

from app import main  # noqa: E402
from app.core import auth_rate_limit, database, ingest_auth  # noqa: E402
from app.core.auth_session import create_session_token  # noqa: E402
from app.core import oidc_replay  # noqa: E402
from app.services import connector_ingest, fundingpips_hydration  # noqa: E402

URL = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
_db_name = URL.rsplit("/", 1)[-1].split("?")[0].lower()
pytestmark = pytest.mark.skipif(not URL or not ("test" in _db_name or "disposable" in _db_name),
                                reason="set TALITRADE_TEST_DATABASE_URL to a disposable test database")

ALICE, BOB, CAROL = "5550101", "5550102", "5550103"
FP = "fundingpips_extension"
APP_TABLES = ("account_snapshots", "auth_rate_limits", "connector_configs", "connector_events", "connector_lifecycle",
              "connector_sync_runs", "integration_tokens", "mt5_bridge_accounts", "mt5_pairing_tokens",
              "mt5_trusted_bridges", "positions", "prop_accounts", "public_api_beta_connections", "trades",
              "trading_accounts", "tradingview_webhook_connections", "users")
SIGN_IN_TABLES = {"users", "auth_rate_limits"}   # sign-in itself records the user and counts the attempt


def session(user):
    return {"Authorization": f"Bearer {create_session_token(user)}"}


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def heartbeat(account, **overrides):
    body = {"accountId": account, "accountType": "2_step_phase1", "accountSize": 100000, "accountLabel": "FP 100K",
            "balance": 100250.0, "equity": 100180.0, "profit": -70.0, "hasPositions": False, "openPositionCount": 0,
            "positions": [], "dailyLoss": {"used": 0.0, "remaining": 5000, "limit": 5000},
            "overallLoss": {"used": 0.0, "remaining": 10000, "limit": 10000},
            "timestamp": datetime.now(timezone.utc).isoformat()}
    body.update(overrides)
    return body


def trade(account, closed_at="2026-12-08T10:00:00+00:00"):
    return {"accountId": account, "accountType": "2_step_phase1", "accountSize": 100000, "symbol": "US30", "direction": "Buy",
            "volume": 1.0, "openPrice": 42000.0, "closePrice": 42010.0, "pnl": 10.0, "closedAt": closed_at, "source": "scraper"}


class Ctx:
    def __init__(self):
        self.db = None
        self.http = None

    async def q(self, sql, **params):
        async with self.db.connect() as conn:
            return [dict(r) for r in (await conn.execute(text(sql), params)).mappings().all()]

    async def exec(self, sql, **params):
        async with self.db.begin() as conn:
            await conn.execute(text(sql), params)

    async def fingerprint(self, exclude=()):
        out = {}
        async with self.db.connect() as conn:
            for table in APP_TABLES:
                if table in exclude:
                    continue
                exists = (await conn.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": table})).scalar()
                if not exists:
                    continue
                out[table] = (await conn.execute(text(
                    f"SELECT count(*)::text || ':' || md5(coalesce(string_agg(x::text, '|' ORDER BY x::text), '')) FROM {table} x"))).scalar()
        return out

    async def pair(self, user):
        await self.exec("INSERT INTO users (telegram_user_id, first_name) VALUES (:u, 'QA') ON CONFLICT DO NOTHING", u=user)
        res = await self.http.post("/auth/extension-token", headers=session(user))
        assert res.status_code == 200, res.text
        return res.json()["token"]

    async def legacy_account(self, user, account, active=True):
        await self.exec("INSERT INTO users (telegram_user_id, first_name) VALUES (:u, 'QA') ON CONFLICT DO NOTHING", u=user)
        await self.exec("""INSERT INTO prop_accounts (telegram_user_id, account_id, broker, account_type, account_size, label, is_active)
                           VALUES (:u, :a, 'fundingpips', '2_step_phase1', 100000, 'Legacy', :act)""", u=user, a=account, act=active)

    async def canonical(self, user, account=None):
        rows = await self.q("""SELECT external_account_id, is_active, user_removed_at IS NOT NULL AS removed FROM trading_accounts
                               WHERE user_id = :u AND connector_type = :c ORDER BY 1""", u=user, c=FP)
        return {r["external_account_id"]: (r["is_active"], r["removed"]) for r in rows if account in (None, r["external_account_id"])}

    async def lifecycle(self, user):
        rows = await self.q("""SELECT status, is_connected, user_disconnected_at IS NOT NULL AS tombstone FROM connector_lifecycle
                               WHERE user_id = :u AND connector_type = :c""", u=user, c=FP)
        return (rows[0]["status"], rows[0]["is_connected"], rows[0]["tombstone"]) if rows else None

    async def prop(self, user):
        return {r["account_id"]: r["is_active"] for r in await self.q(
            "SELECT account_id, is_active FROM prop_accounts WHERE telegram_user_id = :u", u=user)}

    async def listed(self, user):
        res = await self.http.get("/auth/me", headers=session(user))
        assert res.status_code == 200, res.text
        return sorted((a["account_id"], a["source_model"]) for a in res.json()["accounts"])

    async def sign_in_legacy(self, user):
        res = await self.http.post("/auth/telegram", json={"id": int(user), "first_name": "QA", "auth_date": 1765180800, "hash": "synthetic"})
        assert res.status_code == 200, res.text
        return res.json()

    async def sign_in_oidc(self, user):
        # Same flow as the browser: the server issues the nonce and attempt, and the callback must return both.
        start = await self.http.post("/auth/telegram/oidc/start")
        assert start.status_code == 200, start.text
        issued = start.json()
        res = await self.http.post("/auth/telegram/oidc", json={"id_token": "synthetic." + user, "nonce": issued["nonce"],
                                                                "attempt": issued["attempt"]})
        assert res.status_code == 200, res.text
        return res.json()


@pytest.fixture
def ctx(monkeypatch):
    c = Ctx()
    original = database.engine
    c.db = create_async_engine(URL, poolclass=NullPool)
    monkeypatch.setattr(database, "engine", c.db)
    for name, module in list(sys.modules.items()):
        if name.startswith("app.") and getattr(module, "engine", None) is original:
            monkeypatch.setattr(module, "engine", c.db)

    async def no_telegram(*_a, **_k):
        return None
    monkeypatch.setattr(main, "send_telegram", no_telegram)
    # Sign-in: the real routes run; only the Telegram signature checks are replaced (synthetic identities).
    c.verify_widget = main.verify_telegram_auth
    monkeypatch.setattr(main, "verify_telegram_auth", lambda payload: (True, "ok"))
    monkeypatch.setattr(main, "telegram_oidc_enabled", lambda: True)
    monkeypatch.setattr(oidc_replay, "_table_ready", False)   # create oidc_auth_attempts on this test database
    monkeypatch.setattr(main, "verify_telegram_oidc_id_token",
                        lambda token, nonce: {"sub": "oidc-" + token.split(".", 1)[1], "id": int(token.split(".", 1)[1]), "given_name": "QA"})
    main.account_data_store.clear()
    yield c
    main.account_data_store.clear()


def run(c, scenario):
    async def _main():
        async with c.db.begin() as conn:
            for table in APP_TABLES:
                await conn.execute(text(f"DROP TABLE IF EXISTS {table} CASCADE"))
        await main.ensure_trades_table()
        await main.ensure_users_tables()
        await main.ensure_connector_tables()
        await ingest_auth.ensure_integration_tokens_table()
        await auth_rate_limit.ensure_schema()
        await main.telegram_webapp_auth.ensure_schema()
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t") as http:
                c.http = http
                await scenario()
        finally:
            await c.db.dispose()
    asyncio.run(_main())


DASHBOARD_READS = ("/auth/me", "/accounts/workspaces", "/connectors/overview", f"/connectors/{FP}", f"/connectors/{FP}/sync-runs",
                   "/extension/status", "/extension/journal", "/extension/journal/stats", "/extension/payout")


async def read_dashboard(c, user, rounds=3):
    for _ in range(rounds):
        for path in DASHBOARD_READS:
            res = await c.http.get(path, headers=session(user))
            assert res.status_code in (200, 404), (path, res.status_code, res.text)


# ── legacy-only accounts: still listed, created only at sign-in ─────────────

def test_legacy_only_account_is_listed_read_only_and_hydrated_only_at_sign_in(ctx):
    async def scenario():
        await ctx.legacy_account(ALICE, "FP-LEG-1")
        before = await ctx.fingerprint()
        for _ in range(5):   # page reloads and authentication polling
            assert await ctx.listed(ALICE) == [("FP-LEG-1", "prop_accounts_compat")]
        await read_dashboard(ctx, ALICE)
        assert await ctx.fingerprint() == before                       # every ordinary read wrote nothing
        assert await ctx.canonical(ALICE) == {} and await ctx.lifecycle(ALICE) is None

        await ctx.sign_in_legacy(ALICE)                                # sign-in creates the missing canonical row
        assert await ctx.canonical(ALICE) == {"FP-LEG-1": (True, False)}
        assert await ctx.lifecycle(ALICE) == ("connected", True, False)
        assert await ctx.listed(ALICE) == [("FP-LEG-1", "trading_accounts")]

        after_sign_in = await ctx.fingerprint(exclude=SIGN_IN_TABLES)
        await ctx.sign_in_oidc(ALICE)                                  # repeated sign-in: nothing more to create
        assert await ctx.fingerprint(exclude=SIGN_IN_TABLES) == after_sign_in
    run(ctx, scenario)


def test_existing_canonical_account_reads_write_nothing_and_sign_in_changes_no_account(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-CAN-1"))).status_code == 200
        before = await ctx.fingerprint()
        await read_dashboard(ctx, ALICE)
        assert await ctx.fingerprint() == before
        await ctx.sign_in_legacy(ALICE)
        await ctx.sign_in_oidc(ALICE)
        assert await ctx.fingerprint(exclude=SIGN_IN_TABLES) == {k: v for k, v in before.items() if k not in SIGN_IN_TABLES}
        assert await ctx.listed(ALICE) == [("FP-CAN-1", "trading_accounts")]
    run(ctx, scenario)


def test_hydration_never_reactivates_an_existing_inactive_canonical_row(ctx):
    async def scenario():
        await ctx.legacy_account(ALICE, "FP-LEG-2")
        await ctx.sign_in_legacy(ALICE)
        await ctx.exec("UPDATE trading_accounts SET is_active = FALSE WHERE external_account_id = 'FP-LEG-2'")   # inactive for any reason
        result = await fundingpips_hydration.hydrate_fundingpips_canonical_state(ALICE, trigger="auth_telegram")
        assert result["created_trading_accounts"] == 0
        assert await ctx.canonical(ALICE) == {"FP-LEG-2": (False, False)}
    run(ctx, scenario)


# ── explicit connector disconnect is durable ─────────────────────────────────

def test_disconnect_survives_reloads_polling_sign_in_hydration_backfill_extension_and_sync(ctx):
    async def scenario():
        await ctx.legacy_account(ALICE, "FP-LEG-3")
        tok = await ctx.pair(ALICE)
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-LEG-3"))).status_code == 200
        assert (await ctx.http.post("/extension/trade", headers=bearer(tok), json=trade("FP-LEG-3"))).status_code == 200
        res = await ctx.http.post(f"/connectors/{FP}/disconnect", headers=session(ALICE))
        assert res.status_code == 200, res.text
        assert await ctx.lifecycle(ALICE) == ("disconnected", False, True)
        assert await ctx.canonical(ALICE) == {"FP-LEG-3": (False, False)}
        assert await ctx.prop(ALICE) == {"FP-LEG-3": True}          # the legacy row is kept for history

        # Page reloads / authentication polling: not listed, nothing written.
        before = await ctx.fingerprint()
        for _ in range(5):
            assert await ctx.listed(ALICE) == []
        await read_dashboard(ctx, ALICE)
        assert await ctx.fingerprint() == before

        # Sign-in (both methods), hydration and the startup backfill: still disconnected.
        await ctx.sign_in_legacy(ALICE)
        await ctx.sign_in_oidc(ALICE)
        assert (await fundingpips_hydration.hydrate_fundingpips_canonical_state(ALICE, trigger="auth_telegram"))["skipped"] == "user_disconnected"
        await main.backfill_legacy_prop_accounts_to_trading_accounts()
        assert await ctx.fingerprint(exclude=SIGN_IN_TABLES) == {k: v for k, v in before.items() if k not in SIGN_IN_TABLES}

        # The extension (heartbeat, trade, its automatic link call) and the sign-in relink: refused, nothing written.
        for path, body in (("/extension/data", heartbeat("FP-LEG-3")), ("/extension/trade", trade("FP-LEG-3", "2026-12-08T11:00:00+00:00"))):
            res = await ctx.http.post(path, headers=bearer(tok), json=body)
            assert res.status_code == 409 and res.json()["code"] == "connector_disconnected", (path, res.text)
        res = await ctx.http.post("/auth/link-account", params={"account_id": "FP-LEG-3"}, headers=session(ALICE))
        assert res.status_code == 409 and res.json()["reconnect_required"] is True
        # A new account arriving on the disconnected connector is refused too.
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-NEW-9"))).status_code == 409

        # Background ingest and sync bookkeeping: refused / no state change.
        with pytest.raises(connector_ingest.ConnectorDisconnectedError):
            await connector_ingest.ingest_account_snapshot({"user_id": ALICE, "connector_type": FP, "external_account_id": "FP-LEG-3",
                                                            "balance": 1.0, "equity": 1.0})
        for status in ("connected", "sync_queued", "sync_running", "sync_error", "degraded"):
            row = await connector_ingest.upsert_connector_lifecycle(ALICE, FP, status=status, is_connected=True)
            assert row["status"] == "disconnected" and row["is_connected"] is False

        assert await ctx.fingerprint(exclude=SIGN_IN_TABLES) == {k: v for k, v in before.items() if k not in SIGN_IN_TABLES}
        assert await ctx.lifecycle(ALICE) == ("disconnected", False, True)
        assert await ctx.listed(ALICE) == []
    run(ctx, scenario)


def test_explicit_reconnect_restores_the_same_account_with_history(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-REC-1"))
        await ctx.http.post("/extension/trade", headers=bearer(tok), json=trade("FP-REC-1"))
        await ctx.http.post(f"/connectors/{FP}/disconnect", headers=session(ALICE))
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-REC-1"))).status_code == 409

        # The trader's own "add account" form sends reconnect=true.
        res = await ctx.http.post("/auth/link-account", params={"account_id": "FP-REC-1", "reconnect": "true"}, headers=session(ALICE))
        assert res.status_code == 200, res.text
        assert await ctx.lifecycle(ALICE) == ("connected", True, False)
        assert await ctx.canonical(ALICE) == {"FP-REC-1": (True, False)}
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-REC-1"))).status_code == 200
        assert len(await ctx.q("SELECT 1 FROM trades WHERE account_id = 'FP-REC-1'")) == 1          # history intact
        assert len(await ctx.q("SELECT 1 FROM trading_accounts WHERE external_account_id = 'FP-REC-1'")) == 1   # same row
        assert await ctx.listed(ALICE) == [("FP-REC-1", "trading_accounts")]
    run(ctx, scenario)


def test_connector_connect_route_is_an_explicit_reconnect(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-REC-2"))
        await ctx.http.post(f"/connectors/{FP}/disconnect", headers=session(ALICE))
        res = await ctx.http.post(f"/connectors/{FP}/connect", headers=session(ALICE), json={"external_account_id": "FP-REC-2"})
        assert res.status_code == 200, res.text
        assert await ctx.lifecycle(ALICE) == ("connected", True, False)
        assert await ctx.canonical(ALICE) == {"FP-REC-2": (True, False)}
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-REC-2"))).status_code == 200
    run(ctx, scenario)


# ── "Remove account" is durable ──────────────────────────────────────────────

def test_removed_account_stays_removed_until_the_trader_adds_it_again(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        assert (await ctx.http.post("/auth/link-account", params={"account_id": "FP-RM-1"}, headers=session(ALICE))).status_code == 200
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-RM-1"))
        await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-RM-2"))
        assert (await ctx.http.post("/auth/accounts/FP-RM-1/deactivate", headers=session(ALICE))).status_code == 200
        assert await ctx.canonical(ALICE, "FP-RM-1") == {"FP-RM-1": (False, True)}

        before = await ctx.fingerprint()
        assert await ctx.listed(ALICE) == [("FP-RM-2", "trading_accounts")]
        await read_dashboard(ctx, ALICE)
        assert await ctx.fingerprint() == before

        res = await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-RM-1"))
        assert res.status_code == 409 and res.json()["code"] == "account_removed"
        assert (await ctx.http.post("/auth/link-account", params={"account_id": "FP-RM-1"}, headers=session(ALICE))).status_code == 409
        await ctx.sign_in_legacy(ALICE)
        await ctx.sign_in_oidc(ALICE)
        await main.backfill_legacy_prop_accounts_to_trading_accounts()
        assert await ctx.fingerprint(exclude=SIGN_IN_TABLES) == {k: v for k, v in before.items() if k not in SIGN_IN_TABLES}
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-RM-2"))).status_code == 200  # the other account is unaffected

        res = await ctx.http.post("/auth/link-account", params={"account_id": "FP-RM-1", "reconnect": "true"}, headers=session(ALICE))
        assert res.status_code == 200, res.text
        assert await ctx.canonical(ALICE, "FP-RM-1") == {"FP-RM-1": (True, False)}
        assert (await ctx.prop(ALICE))["FP-RM-1"] is True
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-RM-1"))).status_code == 200
    run(ctx, scenario)


# ── isolation ────────────────────────────────────────────────────────────────

def test_disconnect_and_reconnect_are_per_user(ctx):
    async def scenario():
        tok_a, tok_b = await ctx.pair(ALICE), await ctx.pair(BOB)
        await ctx.http.post("/extension/data", headers=bearer(tok_a), json=heartbeat("FP-ISO-A"))
        await ctx.http.post("/extension/data", headers=bearer(tok_b), json=heartbeat("FP-ISO-B"))
        await ctx.legacy_account(CAROL, "FP-ISO-C")
        await ctx.http.post(f"/connectors/{FP}/disconnect", headers=session(ALICE))

        assert (await ctx.http.post("/extension/data", headers=bearer(tok_b), json=heartbeat("FP-ISO-B"))).status_code == 200
        assert await ctx.lifecycle(BOB) == ("connected", True, False)
        assert await ctx.listed(BOB) == [("FP-ISO-B", "trading_accounts")]
        assert await ctx.listed(CAROL) == [("FP-ISO-C", "prop_accounts_compat")]   # another user's disconnect hides nothing here

        # Bob cannot reconnect (or claim) Alice's account, even with reconnect=true.
        res = await ctx.http.post("/auth/link-account", params={"account_id": "FP-ISO-A", "reconnect": "true"}, headers=session(BOB))
        assert res.status_code == 403
        assert await ctx.canonical(ALICE) == {"FP-ISO-A": (False, False)} and await ctx.lifecycle(ALICE) == ("disconnected", False, True)

        # An explicit reconnect authorizes only its own user and connector.
        with connector_ingest.explicit_reconnect(BOB, FP):
            with pytest.raises(connector_ingest.ConnectorDisconnectedError):
                await connector_ingest.upsert_trading_account({"user_id": ALICE, "connector_type": FP, "external_account_id": "FP-ISO-A"})
        with connector_ingest.explicit_reconnect(ALICE, "mt5_bridge"):
            with pytest.raises(connector_ingest.ConnectorDisconnectedError):
                await connector_ingest.upsert_trading_account({"user_id": ALICE, "connector_type": FP, "external_account_id": "FP-ISO-A"})
        assert not connector_ingest.reconnect_authorized(ALICE, FP)                   # nothing leaks out of the block
    run(ctx, scenario)


# ── concurrency ──────────────────────────────────────────────────────────────

def test_disconnect_waits_for_an_in_flight_hydration_and_wins(ctx, monkeypatch):
    """Deterministic interleaving: hydration holds the lifecycle lock; the disconnect must wait, then win."""
    async def scenario():
        await ctx.legacy_account(ALICE, "FP-RACE-1")
        inside, release = asyncio.Event(), asyncio.Event()
        real_check = fundingpips_hydration.connector_user_disconnected

        async def paused_check(conn, user_id, connector_type):
            inside.set()
            await release.wait()                       # hydration is inside its transaction, holding the lock
            return await real_check(conn, user_id, connector_type)
        monkeypatch.setattr(fundingpips_hydration, "connector_user_disconnected", paused_check)

        hydration = asyncio.create_task(fundingpips_hydration.hydrate_fundingpips_canonical_state(ALICE, trigger="auth_telegram"))
        await inside.wait()
        disconnect = asyncio.create_task(ctx.http.post(f"/connectors/{FP}/disconnect", headers=session(ALICE)))
        await asyncio.sleep(0.5)
        assert not disconnect.done()                   # blocked on the lock, not racing past it
        release.set()
        assert (await hydration)["created_trading_accounts"] == 1
        assert (await disconnect).status_code == 200
        assert await ctx.canonical(ALICE) == {"FP-RACE-1": (False, False)}
        assert await ctx.lifecycle(ALICE) == ("disconnected", False, True)
        assert await ctx.listed(ALICE) == []
    run(ctx, scenario)


def test_concurrent_hydration_heartbeats_and_disconnect_always_end_disconnected(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        for i in range(12):
            acct = f"FP-RACE-L{i}"
            await ctx.exec("DELETE FROM connector_lifecycle WHERE user_id = :u", u=ALICE)
            await ctx.exec("DELETE FROM trading_accounts WHERE user_id = :u", u=ALICE)
            await ctx.legacy_account(ALICE, acct)
            results = await asyncio.gather(
                fundingpips_hydration.hydrate_fundingpips_canonical_state(ALICE, trigger="auth_telegram"),
                ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(acct)),
                ctx.http.post(f"/connectors/{FP}/disconnect", headers=session(ALICE)),
                fundingpips_hydration.hydrate_fundingpips_canonical_state(ALICE, trigger="auth_telegram_oidc"),
                ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(acct)),
                return_exceptions=True)
            assert not [r for r in results if isinstance(r, Exception)], results
            assert results[2].status_code == 200
            assert {r.status_code for r in (results[1], results[4])} <= {200, 409}
            # Whatever the order, the disconnect is the final word.
            assert all(not active for active, _ in (await ctx.canonical(ALICE)).values()), i
            assert await ctx.lifecycle(ALICE) == ("disconnected", False, True), i
            assert await ctx.listed(ALICE) == [], i
            await ctx.exec("DELETE FROM prop_accounts WHERE telegram_user_id = :u", u=ALICE)
    run(ctx, scenario)


def test_concurrent_heartbeats_and_removal_always_end_removed(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        for i in range(12):
            acct = f"FP-RACE-R{i}"
            assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(acct))).status_code == 200
            results = await asyncio.gather(
                ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(acct)),
                ctx.http.post(f"/auth/accounts/{acct}/deactivate", headers=session(ALICE)),
                ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(acct)),
                return_exceptions=True)
            assert not [r for r in results if isinstance(r, Exception)], results
            assert results[1].status_code == 200
            assert await ctx.canonical(ALICE, acct) == {acct: (False, True)}, i
    run(ctx, scenario)


# ── existing state when this version is deployed ─────────────────────────────

def test_schema_upgrade_keeps_existing_disconnects_and_removals(ctx):
    async def scenario():
        await ctx.legacy_account(ALICE, "FP-OLD-1")
        await ctx.legacy_account(BOB, "FP-OLD-2", active=False)
        await ctx.legacy_account(CAROL, "FP-OLD-3")
        # State as the previous version left it: Alice disconnected; Bob removed his account; Carol connected.
        await ctx.exec("""INSERT INTO trading_accounts (account_key, user_id, connector_type, external_account_id, is_active)
                          VALUES ('k1', :a, :c, 'FP-OLD-1', FALSE), ('k2', :b, :c, 'FP-OLD-2', FALSE), ('k3', :cu, :c, 'FP-OLD-3', TRUE)""",
                       a=ALICE, b=BOB, cu=CAROL, c=FP)
        await ctx.exec("""INSERT INTO connector_lifecycle (user_id, connector_type, status, is_connected, metadata)
                          VALUES (:a, :c, 'disconnected', FALSE, '{"action": "disconnect"}'), (:cu, :c, 'connected', TRUE, '{}')""",
                       a=ALICE, cu=CAROL, c=FP)
        await ctx.exec("UPDATE connector_lifecycle SET user_disconnected_at = NULL")
        await ctx.exec("UPDATE trading_accounts SET user_removed_at = NULL")

        await main.ensure_connector_tables()          # the upgrade (runs at every start; idempotent)
        await main.ensure_connector_tables()
        assert await ctx.lifecycle(ALICE) == ("disconnected", False, True)
        assert await ctx.canonical(BOB) == {"FP-OLD-2": (False, True)}
        assert await ctx.lifecycle(CAROL) == ("connected", True, False) and await ctx.canonical(CAROL) == {"FP-OLD-3": (True, False)}

        await main.backfill_legacy_prop_accounts_to_trading_accounts()
        await ctx.sign_in_legacy(ALICE)
        assert await ctx.listed(ALICE) == [] and await ctx.canonical(ALICE) == {"FP-OLD-1": (False, False)}
        assert await ctx.listed(BOB) == []
        assert await ctx.listed(CAROL) == [("FP-OLD-3", "trading_accounts")]
    run(ctx, scenario)


# ── backend restarts and deployments ─────────────────────────────────────────
# Every deployment and restart runs the startup schema steps, including the legacy backfill, with no user
# signed in. They must respect disconnects and removals, create only missing rows, never rewrite canonical
# account details from stale legacy rows, and never let one user's legacy data block startup.

async def restart(c):
    """The real startup sequence (lifespan): every schema step under the cross-instance schema lock."""
    from app.core import health, schema_lock
    health.startup_state.reset()
    async with schema_lock.startup_schema_lock():
        await main._run_schema_steps(health.run_startup_step)
    assert health.startup_state.failed_step is None


async def account_details(c, user):
    rows = await c.q("""SELECT external_account_id, user_id, broker_name, display_label, account_type, account_size::text AS size,
                               is_active, user_removed_at IS NOT NULL AS removed, metadata::text AS metadata, updated_at
                        FROM trading_accounts WHERE user_id = :u ORDER BY 1""", u=user)
    return rows


def test_repeated_startups_keep_disconnects_and_removals_and_create_only_missing_rows(ctx):
    async def scenario():
        await ctx.legacy_account(ALICE, "FP-RS-A")      # legacy-only, never signed in since the migration
        await ctx.legacy_account(BOB, "FP-RS-B")        # legacy-only; disconnected without signing in again
        assert (await ctx.http.post(f"/connectors/{FP}/disconnect", headers=session(BOB))).status_code == 200
        await ctx.legacy_account(CAROL, "FP-RS-C")      # migrated at sign-in, then removed
        await ctx.sign_in_legacy(CAROL)
        assert (await ctx.http.post("/auth/accounts/FP-RS-C/deactivate", headers=session(CAROL))).status_code == 200

        await restart(ctx)                              # deployment
        assert await ctx.canonical(ALICE) == {"FP-RS-A": (True, False)}
        assert await ctx.lifecycle(ALICE) == ("connected", True, False)
        assert await ctx.canonical(BOB) == {} and await ctx.lifecycle(BOB) == ("disconnected", False, True)
        assert await ctx.canonical(CAROL) == {"FP-RS-C": (False, True)}
        first = await ctx.fingerprint()

        for _ in range(3):                              # restarts and redeployments: nothing more is written
            await restart(ctx)
            assert await ctx.fingerprint() == first
        assert await ctx.listed(ALICE) == [("FP-RS-A", "trading_accounts")]
        assert await ctx.listed(BOB) == [] and await ctx.listed(CAROL) == []
        assert await ctx.prop(BOB) == {"FP-RS-B": True} and await ctx.prop(CAROL) == {"FP-RS-C": False}
    run(ctx, scenario)


def test_startup_sign_in_and_reads_never_overwrite_canonical_account_details_with_stale_legacy_data(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        verified = heartbeat("FP-VER-1", accountSize=200000, accountLabel="FP 200K", accountType="2_step_phase2")
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=verified)).status_code == 200
        # An older legacy row for the same account, with stale size, label and phase.
        await ctx.exec("""INSERT INTO prop_accounts (telegram_user_id, account_id, broker, account_type, account_size, label, is_active)
                          VALUES (:u, 'FP-VER-1', 'fundingpips', '2_step_phase1', 50000, 'Old label', TRUE)
                          ON CONFLICT (telegram_user_id, account_id) DO UPDATE
                          SET account_type = '2_step_phase1', account_size = 50000, label = 'Old label', is_active = TRUE""", u=ALICE)
        before = await account_details(ctx, ALICE)
        assert before[0]["size"].startswith("200000") and before[0]["display_label"] == "FP 200K"
        snapshot = (await ctx.fingerprint())["trading_accounts"]

        for _ in range(2):
            await restart(ctx)
        await ctx.sign_in_legacy(ALICE)
        await ctx.sign_in_oidc(ALICE)
        await fundingpips_hydration.hydrate_fundingpips_canonical_state(ALICE, trigger="auth_telegram")
        await read_dashboard(ctx, ALICE)

        assert await account_details(ctx, ALICE) == before
        assert (await ctx.fingerprint())["trading_accounts"] == snapshot
    run(ctx, scenario)


def test_startup_never_reassigns_an_account_owned_by_another_user_and_still_migrates_the_rest(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-OWN-1"))).status_code == 200
        alice_before = await account_details(ctx, ALICE)
        await ctx.legacy_account(BOB, "FP-OWN-1")       # the same account id in another user's legacy data
        await ctx.legacy_account(BOB, "FP-OWN-B")
        await ctx.legacy_account(CAROL, "FP-OWN-C")

        await restart(ctx)                              # completes; the conflicting row is skipped
        assert await account_details(ctx, ALICE) == alice_before
        assert await ctx.canonical(BOB) == {"FP-OWN-B": (True, False)}
        assert await ctx.canonical(CAROL) == {"FP-OWN-C": (True, False)}
        after = await ctx.fingerprint()
        await restart(ctx)
        assert await ctx.fingerprint() == after
        assert ("FP-OWN-B", "trading_accounts") in await ctx.listed(BOB)
        assert await ctx.listed(ALICE) == [("FP-OWN-1", "trading_accounts")]
    run(ctx, scenario)


def test_partial_failures_roll_back_completely_and_the_next_attempt_completes(ctx, monkeypatch):
    from app.core.health import StartupStepFailed
    real_lifecycle = connector_ingest.upsert_connector_lifecycle
    failing = {"user": None, "disconnect": False}

    async def flaky_lifecycle(user_id, connector_type, **kwargs):
        if user_id == failing["user"] or (failing["disconnect"] and kwargs.get("user_disconnect")):
            raise RuntimeError("synthetic failure after the account write")
        return await real_lifecycle(user_id, connector_type, **kwargs)
    monkeypatch.setattr(connector_ingest, "upsert_connector_lifecycle", flaky_lifecycle)

    async def scenario():
        # Disconnect: the accounts are deactivated before the lifecycle write; a failure there undoes both.
        tok = await ctx.pair(ALICE)
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-PF-A"))).status_code == 200
        before = await ctx.fingerprint()
        failing["disconnect"] = True
        with pytest.raises(RuntimeError):
            await ctx.http.post(f"/connectors/{FP}/disconnect", headers=session(ALICE))
        assert await ctx.fingerprint() == before
        assert await ctx.canonical(ALICE) == {"FP-PF-A": (True, False)} and await ctx.lifecycle(ALICE) == ("connected", True, False)
        failing["disconnect"] = False
        assert (await ctx.http.post(f"/connectors/{FP}/disconnect", headers=session(ALICE))).status_code == 200
        assert await ctx.lifecycle(ALICE) == ("disconnected", False, True)

        # Startup backfill: one account failing after its row was written leaves no half-written account,
        # startup reports the failure, and the next startup migrates it exactly once.
        await ctx.legacy_account(BOB, "FP-PF-B")
        await ctx.legacy_account(CAROL, "FP-PF-C")
        failing["user"] = CAROL
        with pytest.raises(StartupStepFailed):
            await restart(ctx)
        assert await ctx.canonical(CAROL) == {} and await ctx.lifecycle(CAROL) is None
        failing["user"] = None
        await restart(ctx)
        assert await ctx.canonical(BOB) == {"FP-PF-B": (True, False)}
        assert await ctx.canonical(CAROL) == {"FP-PF-C": (True, False)} and await ctx.lifecycle(CAROL) == ("connected", True, False)
        assert await ctx.canonical(ALICE) == {"FP-PF-A": (False, False)}   # the disconnect still holds
    run(ctx, scenario)


def test_background_sync_after_disconnect_neither_reconnects_nor_retries(ctx, monkeypatch):
    async def scenario():
        tok = await ctx.pair(ALICE)
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-BG-1"))).status_code == 200
        # A sync run queued before the disconnect, then executed by the background worker after it.
        run_row = await connector_ingest.enqueue_connector_sync_run(ALICE, FP, trigger="manual")
        assert (await ctx.http.post(f"/connectors/{FP}/disconnect", headers=session(ALICE))).status_code == 200
        before = {k: v for k, v in (await ctx.fingerprint()).items() if k != "connector_sync_runs"}
        await connector_ingest.run_connector_sync_once(worker_id="qa-worker")
        assert {k: v for k, v in (await ctx.fingerprint()).items() if k != "connector_sync_runs"} == before
        assert await ctx.lifecycle(ALICE) == ("disconnected", False, True)
        assert await ctx.canonical(ALICE) == {"FP-BG-1": (False, False)}

        # A provider sync whose account write is refused fails without retrying (TradeLocker path).
        async def refused(_run):
            raise connector_ingest.ConnectorDisconnectedError("tradelocker_api", "TL-1")
        monkeypatch.setattr(connector_ingest, "_perform_connector_sync", refused)
        queued = await connector_ingest.enqueue_connector_sync_run(ALICE, "tradelocker_api", trigger="manual")
        result = await connector_ingest.run_connector_sync_once(worker_id="qa-worker")
        assert result["status"] == "failed", result
        assert (await ctx.q("SELECT status FROM connector_sync_runs WHERE id = :i", i=queued["id"]))[0]["status"] == "failed"
        assert run_row["id"] != queued["id"]
    run(ctx, scenario)


# ── deterministic interleavings: startup selection vs. later writes; removal vs. linking ─────────────────
# Each test pauses one operation at a fixed point inside (or just before) its transaction, starts the other,
# checks whether it is blocked, then releases. Both operations must finish (no deadlock) with the user's
# choice intact.

def pause_at(monkeypatch, module, name):
    """Wrap module.name so the first call stops (after doing its work when after=True) until released."""
    inside, release = asyncio.Event(), asyncio.Event()
    real = getattr(module, name)

    async def paused(*args, **kwargs):
        if not inside.is_set():
            inside.set()
            await release.wait()
        return await real(*args, **kwargs)
    monkeypatch.setattr(module, name, paused)
    return inside, release


def pause_after(monkeypatch, module, name):
    inside, release = asyncio.Event(), asyncio.Event()
    real = getattr(module, name)

    async def paused(*args, **kwargs):
        result = await real(*args, **kwargs)
        if not inside.is_set():
            inside.set()
            await release.wait()
        return result
    monkeypatch.setattr(module, name, paused)
    return inside, release


async def blocked(task, seconds=0.5):
    await asyncio.sleep(seconds)
    return not task.done()


def test_startup_backfill_never_overwrites_a_canonical_row_created_after_its_selection(ctx, monkeypatch):
    async def scenario():
        await ctx.legacy_account(ALICE, "FP-SEL-1")          # stale legacy data: 100000, "Legacy"
        inside, release = pause_at(monkeypatch, main, "_backfill_one_legacy_account")
        backfill = asyncio.create_task(main.backfill_legacy_prop_accounts_to_trading_accounts())
        await inside.wait()                                  # FP-SEL-1 selected as a candidate; nothing written yet
        tok = await ctx.pair(ALICE)                          # meanwhile the extension creates the canonical row
        current = heartbeat("FP-SEL-1", accountSize=200000, accountLabel="FP 200K", accountType="2_step_phase2")
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=current)).status_code == 200
        created = await account_details(ctx, ALICE)
        release.set()
        await backfill
        assert await account_details(ctx, ALICE) == created  # not overwritten with the stale legacy values
        assert created[0]["display_label"] == "FP 200K" and created[0]["size"].startswith("200000")
    run(ctx, scenario)


def test_legacy_only_account_removed_after_startup_selection_stays_removed(ctx, monkeypatch):
    async def scenario():
        await ctx.legacy_account(ALICE, "FP-SEL-2")
        inside, release = pause_at(monkeypatch, main, "_backfill_one_legacy_account")
        backfill = asyncio.create_task(main.backfill_legacy_prop_accounts_to_trading_accounts())
        await inside.wait()
        assert (await ctx.http.post("/auth/accounts/FP-SEL-2/deactivate", headers=session(ALICE))).status_code == 200
        release.set()
        await backfill
        assert await ctx.canonical(ALICE) == {"FP-SEL-2": (False, True)}   # removal recorded, not migrated as active
        assert await ctx.listed(ALICE) == []
        # Nothing automatic restores it; the add-account form (explicit reconnect) does.
        tok = await ctx.pair(ALICE)
        res = await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-SEL-2"))
        assert res.status_code == 409 and res.json()["code"] == "account_removed"
        assert (await ctx.http.post("/auth/link-account", params={"account_id": "FP-SEL-2"}, headers=session(ALICE))).status_code == 409
        await ctx.sign_in_legacy(ALICE)
        await restart(ctx)
        assert await ctx.canonical(ALICE) == {"FP-SEL-2": (False, True)} and await ctx.prop(ALICE) == {"FP-SEL-2": False}
        res = await ctx.http.post("/auth/link-account", params={"account_id": "FP-SEL-2", "reconnect": "true"}, headers=session(ALICE))
        assert res.status_code == 200, res.text
        assert await ctx.canonical(ALICE) == {"FP-SEL-2": (True, False)} and await ctx.prop(ALICE) == {"FP-SEL-2": True}
    run(ctx, scenario)


def test_removal_waits_for_an_in_flight_startup_migration_and_wins(ctx, monkeypatch):
    async def scenario():
        await ctx.legacy_account(ALICE, "FP-SEL-3")
        inside, release = pause_at(monkeypatch, main, "_backfill_insert")   # holds the lock, eligibility re-checked
        backfill = asyncio.create_task(main.backfill_legacy_prop_accounts_to_trading_accounts())
        await inside.wait()
        removal = asyncio.create_task(ctx.http.post("/auth/accounts/FP-SEL-3/deactivate", headers=session(ALICE)))
        assert await blocked(removal)                        # waits on the shared lock
        release.set()
        await backfill
        assert (await removal).status_code == 200
        assert await ctx.canonical(ALICE) == {"FP-SEL-3": (False, True)} and await ctx.prop(ALICE) == {"FP-SEL-3": False}
        assert await ctx.listed(ALICE) == []
    run(ctx, scenario)


def test_link_then_removal_of_the_same_account_serialize_without_deadlock(ctx, monkeypatch):
    async def scenario():
        await ctx.pair(ALICE)
        assert (await ctx.http.post("/auth/link-account", params={"account_id": "FP-LR-1"}, headers=session(ALICE))).status_code == 200
        # The link is paused after its canonical write (row and lifecycle lock held), before its legacy write.
        inside, release = pause_after(monkeypatch, main, "upsert_trading_account")
        link = asyncio.create_task(ctx.http.post("/auth/link-account", params={"account_id": "FP-LR-1", "label": "Relinked"}, headers=session(ALICE)))
        await inside.wait()
        removal = asyncio.create_task(ctx.http.post("/auth/accounts/FP-LR-1/deactivate", headers=session(ALICE)))
        assert await blocked(removal)
        release.set()
        results = await asyncio.wait_for(asyncio.gather(link, removal, return_exceptions=True), timeout=20)
        assert [getattr(r, "status_code", r) for r in results] == [200, 200], results
        assert await ctx.canonical(ALICE) == {"FP-LR-1": (False, True)} and await ctx.prop(ALICE) == {"FP-LR-1": False}
    run(ctx, scenario)


def test_removal_then_link_of_the_same_account_serialize_without_deadlock(ctx, monkeypatch):
    async def scenario():
        await ctx.pair(ALICE)
        assert (await ctx.http.post("/auth/link-account", params={"account_id": "FP-LR-2"}, headers=session(ALICE))).status_code == 200
        # The removal is paused right after taking its lock, before any row write.
        inside, release = pause_after(monkeypatch, main, "lock_connector_lifecycle")
        removal = asyncio.create_task(ctx.http.post("/auth/accounts/FP-LR-2/deactivate", headers=session(ALICE)))
        await inside.wait()
        link = asyncio.create_task(ctx.http.post("/auth/link-account", params={"account_id": "FP-LR-2"}, headers=session(ALICE)))
        assert await blocked(link)
        release.set()
        results = await asyncio.wait_for(asyncio.gather(removal, link, return_exceptions=True), timeout=20)
        assert [getattr(r, "status_code", r) for r in results] == [200, 409], results   # the automatic relink is refused
        assert await ctx.canonical(ALICE) == {"FP-LR-2": (False, True)} and await ctx.prop(ALICE) == {"FP-LR-2": False}
    run(ctx, scenario)


def test_concurrent_link_removal_migration_and_heartbeats_never_deadlock_and_end_removed(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        for i in range(10):
            acct = f"FP-MIX-{i}"
            await ctx.legacy_account(ALICE, acct)
            results = await asyncio.wait_for(asyncio.gather(
                main.backfill_legacy_prop_accounts_to_trading_accounts(),
                ctx.http.post("/auth/link-account", params={"account_id": acct}, headers=session(ALICE)),
                ctx.http.post(f"/auth/accounts/{acct}/deactivate", headers=session(ALICE)),
                fundingpips_hydration.hydrate_fundingpips_canonical_state(ALICE, trigger="auth_telegram"),
                ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat(acct)),
                return_exceptions=True), timeout=30)
            assert not [r for r in results if isinstance(r, Exception)], (i, results)
            assert results[2].status_code == 200, i
            assert {results[1].status_code, results[4].status_code} <= {200, 409}, i
            assert await ctx.canonical(ALICE, acct) == {acct: (False, True)}, i
            assert (await ctx.prop(ALICE))[acct] is False, i
    run(ctx, scenario)


def test_sign_in_skips_a_legacy_account_id_owned_by_another_user(ctx):
    async def scenario():
        tok = await ctx.pair(ALICE)
        assert (await ctx.http.post("/extension/data", headers=bearer(tok), json=heartbeat("FP-OWN-S"))).status_code == 200
        alice = await account_details(ctx, ALICE)
        await ctx.legacy_account(BOB, "FP-OWN-S")
        await ctx.legacy_account(BOB, "FP-OWN-T")
        await ctx.sign_in_legacy(BOB)                        # completes; the conflicting id is not migrated
        await ctx.sign_in_oidc(BOB)
        assert await account_details(ctx, ALICE) == alice
        assert await ctx.canonical(BOB) == {"FP-OWN-T": (True, False)}
    run(ctx, scenario)


def test_concurrent_website_signins_consume_fresh_login_only_once(ctx, monkeypatch):
    token = "isolated-widget-" + os.urandom(16).hex()
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", token)
    monkeypatch.setattr(main, "verify_telegram_auth", ctx.verify_widget)

    async def scenario():
        stamp = int(datetime.now(timezone.utc).timestamp())
        fields = {"id": int(ALICE), "first_name": "QA", "auth_date": stamp}
        raw = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
        key = hashlib.sha256(token.encode()).digest()
        fields["hash"] = hmac.new(key, raw.encode(), hashlib.sha256).hexdigest()
        replies = await asyncio.gather(*(ctx.http.post("/auth/telegram", json=fields) for _ in range(2)))
        assert sorted(res.status_code for res in replies) == [200, 401]
        rejected = next(res for res in replies if res.status_code == 401)
        assert rejected.json()["reason"] == "replayed"
        assert next(res for res in replies if res.status_code == 200).json()["ok"]

    run(ctx, scenario)


def test_oidc_preserves_widget_names_and_requires_extension_repair(ctx, monkeypatch):
    import hashlib
    from app.core import ingest_auth

    async def scenario():
        await ctx.exec("INSERT INTO users (telegram_user_id, first_name, last_name) VALUES (:u,'Ada','Lee')", u=ALICE)
        old = "tti_old_synthetic_pairing"
        await ctx.exec("""INSERT INTO integration_tokens (user_id, scope, token_hash, expires_at)
                          VALUES (:u, 'extension_ingest', :h, NOW() + interval '1 day')""",
                       u=ALICE, h=hashlib.sha256(old.encode()).hexdigest())
        assert await ingest_auth.resolve_extension_token(old) is None
        for name in ("Ada Lee", None, " "):
            monkeypatch.setattr(main, "verify_telegram_oidc_id_token",
                                lambda token, nonce: {"id": int(ALICE), "sub": "subject", "name": name})
            body = await ctx.sign_in_oidc(ALICE)
            assert body["user"]["firstName"] == "Ada"
            names = await ctx.q("SELECT first_name, last_name FROM users WHERE telegram_user_id = :u", u=ALICE)
            assert (names[0]["first_name"], names[0]["last_name"]) == ("Ada", "Lee")
        fresh = await ctx.pair(ALICE)
        assert await ingest_auth.resolve_extension_token(fresh) == ALICE
    run(ctx, scenario)

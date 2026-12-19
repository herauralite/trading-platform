"""Account archive and remembered selection, against a real PostgreSQL.

Synthetic connections only (rows inserted directly; no broker, no network). Runs only when
TALITRADE_TEST_DATABASE_URL names a disposable database ("test"/"disposable").
"""
import asyncio
import os
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

from app.core.auth_session import create_session_token  # noqa: E402
from app.main import app  # noqa: E402
from app.services.account_workspace_prefs import routes as prefs_routes  # noqa: E402
from app.services.account_workspace_prefs.store import DROP_ORDER as PREF_TABLES, WorkspacePrefsStore  # noqa: E402
from app.services.matchtrader_api.store import DROP_ORDER as MT_TABLES, SqlStore  # noqa: E402

URL = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
_db_name = URL.split("?", 1)[0].rsplit("/", 1)[-1].lower()
db = pytest.mark.skipif(not URL or not ("test" in _db_name or "disposable" in _db_name),
                        reason="set TALITRADE_TEST_DATABASE_URL to a disposable test database")

ALICE, BOB = "1001", "2002"
W = "/account-workspace"


def auth(user):
    return {"Authorization": f"Bearer {create_session_token(user)}"}


@pytest.fixture
def ctx(monkeypatch):
    monkeypatch.setenv("TALITRADE_ACCOUNT_ARCHIVE_ENABLED", "true")
    # Exercise store isolation with both owners. The real route gate is tested separately.
    monkeypatch.setattr(prefs_routes, "is_single_founder", lambda uid: uid in (ALICE, BOB))
    c = SimpleNamespace(db=None, http=None, store=None)
    monkeypatch.setattr(prefs_routes, "get_store", lambda: c.store)
    c.monkeypatch = monkeypatch
    return c


def run_db(c, scenario, legacy=False):
    async def main():
        c.db = create_async_engine(URL, poolclass=NullPool)
        async with c.db.begin() as conn:
            for table in PREF_TABLES + MT_TABLES:
                await conn.execute(text(f"DROP TABLE IF EXISTS {table} CASCADE"))
            # Legacy ownership tables live in their own schema so other suites keep their real definitions.
            await conn.execute(text("DROP SCHEMA IF EXISTS qa_prefs CASCADE"))
            await conn.execute(text("CREATE SCHEMA qa_prefs"))
            if legacy:
                await conn.execute(text("CREATE TABLE qa_prefs.trading_accounts (user_id TEXT, external_account_id TEXT NOT NULL)"))
                await conn.execute(text("CREATE TABLE qa_prefs.prop_accounts (telegram_user_id TEXT NOT NULL, account_id TEXT NOT NULL, is_active BOOLEAN DEFAULT TRUE)"))
        await SqlStore(lambda: c.db).ensure_schema()
        c.store = WorkspacePrefsStore(lambda: c.db)
        await c.store.ensure_schema()
        await c.store.ensure_schema()   # idempotent
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as http:
                c.http = http
                await scenario()
        finally:
            async with c.db.begin() as conn:
                await conn.execute(text("DROP SCHEMA IF EXISTS qa_prefs CASCADE"))
            await c.db.dispose()
    asyncio.run(main())


async def q(c, sql, **params):
    async with c.db.begin() as conn:
        await conn.execute(text("SET LOCAL search_path TO qa_prefs, public"))
        result = await conn.execute(text(sql), params)
        return result.all() if result.returns_rows else []


async def account(c, user=ALICE, login="700001", host="mtr.broker-one.example", status="active"):
    (cid,), = await q(c, """INSERT INTO mtapi_connections (user_id, platform_host, external_login, broker_name, account_currency, account_type, status)
                            VALUES (:u, :h, :l, 'Synthetic Broker', 'USD', 'DEMO', :s) RETURNING id""", u=user, h=host, l=login, s=status)
    await q(c, "INSERT INTO mtapi_credentials (connection_id, ciphertext, key_version, generation) VALUES (:i, 'synthetic-ciphertext', 'v1', 1)", i=cid)
    return cid


async def untouched(c):
    """Everything archive must never change: connections, credentials and sync state."""
    return (await q(c, "SELECT id, status, generation, token_hint FROM mtapi_connections ORDER BY id"),
            await q(c, "SELECT connection_id, ciphertext, key_version FROM mtapi_credentials ORDER BY connection_id"),
            await q(c, "SELECT count(*) FROM mtapi_sync_state"))


async def archive(c, key, archived=True, user=ALICE):
    return await c.http.put(f"{W}/archive", headers=auth(user), json={"account": key, "archived": archived})


async def state(c, user=ALICE):
    res = await c.http.get(f"{W}/state", headers=auth(user))
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    return res.json()


@db
def test_archive_and_restore_never_touch_connections_credentials_or_sync(ctx):
    async def scenario():
        a, b = await account(ctx), await account(ctx, login="700002")
        before = await untouched(ctx)
        res = await archive(ctx, f"mtapi:{a}")
        assert res.status_code == 200 and res.json()["archived"] == [f"mtapi:{a}"]
        assert await untouched(ctx) == before
        assert (await state(ctx))["archived"] == [f"mtapi:{a}"]
        assert (await archive(ctx, f"mtapi:{a}")).json()["archived"] == [f"mtapi:{a}"]   # idempotent
        res = await archive(ctx, f"mtapi:{a}", archived=False)
        assert res.status_code == 200 and res.json()["archived"] == []
        assert await untouched(ctx) == before
        assert b
    run_db(ctx, scenario)


@db
def test_owner_isolation(ctx):
    async def scenario():
        mine, theirs = await account(ctx), await account(ctx, user=BOB, login="800001")
        for key in (f"mtapi:{theirs}", "mtapi:999999", "mtapi:0", "legacy:../x", "mtapi:1 OR 1=1", "", "x" * 79):
            assert (await archive(ctx, key)).status_code in (404, 422)
            assert (await ctx.http.put(f"{W}/selection", headers=auth(ALICE), json={"account": key})).status_code in (404, 422)
        assert (await archive(ctx, f"mtapi:{mine}")).status_code == 200
        assert (await state(ctx, BOB)) == {"archived": [], "selected": None}
        assert (await q(ctx, "SELECT count(*) FROM account_workspace_archive WHERE user_id = :u", u=BOB))[0][0] == 0
        assert (await ctx.http.get(f"{W}/state")).status_code == 401
        assert (await ctx.http.put(f"{W}/archive", json={"account": f"mtapi:{mine}", "archived": False})).status_code == 401
        assert (await archive(ctx, f"mtapi:{mine}", archived=False, user=BOB)).status_code == 404
        assert (await state(ctx))["archived"] == [f"mtapi:{mine}"]
    run_db(ctx, scenario)



@db
def test_owner_isolation_same_login_moves_between_owners(ctx):
    """Archive identity is (owner, host, login). A login can be live for one owner at a time; when it moves
    between owners, neither owner's archive or selection follows it."""
    async def scenario():
        first = await account(ctx)
        await ctx.http.put(f"{W}/selection", headers=auth(ALICE), json={"account": f"mtapi:{first}"})
        assert (await archive(ctx, f"mtapi:{first}")).json()["archived"] == [f"mtapi:{first}"]
        await q(ctx, "UPDATE mtapi_connections SET status = 'disconnected' WHERE id = :i", i=first)
        await asyncio.sleep(0.01)
        bobs = await account(ctx, user=BOB)                               # same host and login, now Bob's
        assert (await state(ctx, BOB)) == {"archived": [], "selected": None}
        assert (await archive(ctx, f"mtapi:{bobs}", user=BOB)).status_code == 200
        assert (await ctx.http.put(f"{W}/selection", headers=auth(BOB), json={"account": f"mtapi:{bobs}"})).status_code == 404, "archived is never selectable"
        await q(ctx, "UPDATE mtapi_connections SET status = 'disconnected' WHERE id = :i", i=bobs)
        await asyncio.sleep(0.01)
        again = await account(ctx)                                        # Alice links it again
        assert (await state(ctx)) == {"archived": [], "selected": None}, "neither her old nor Bob's archive applies"
        assert (await archive(ctx, f"mtapi:{again}", user=BOB)).status_code == 404
        assert sorted(r[0] for r in await q(ctx, "SELECT user_id FROM account_workspace_archive")) == [ALICE, BOB]
    run_db(ctx, scenario)


@db
def test_owner_isolation_answers_reveal_nothing(ctx):
    """Another owner's real account and a missing one get byte-identical answers; nothing is written."""
    async def scenario():
        alice = await account(ctx)
        await archive(ctx, f"mtapi:{alice}")
        await ctx.http.put(f"{W}/selection", headers=auth(ALICE), json={"account": f"mtapi:{alice}"})
        before = await q(ctx, "SELECT user_id, external_login FROM account_workspace_archive UNION ALL SELECT user_id, external_login FROM account_workspace_selection ORDER BY 1")
        for path, body in ((f"{W}/archive", {"archived": True}), (f"{W}/archive", {"archived": False}), (f"{W}/selection", {})):
            real = await ctx.http.put(path, headers=auth(BOB), json={"account": f"mtapi:{alice}", **body})
            missing = await ctx.http.put(path, headers=auth(BOB), json={"account": f"mtapi:{alice + 1000}", **body})
            assert (real.status_code, real.content) == (missing.status_code, missing.content) == (404, b'{"detail":"Account not found"}')
        assert await q(ctx, "SELECT user_id, external_login FROM account_workspace_archive UNION ALL SELECT user_id, external_login FROM account_workspace_selection ORDER BY 1") == before
        assert (await state(ctx, BOB)) == {"archived": [], "selected": None}
        # Extension (integration) tokens are refused even for the owner's own data.
        ext = {"Authorization": "Bearer tti_synthetic-not-a-real-token"}
        assert (await ctx.http.get(f"{W}/state", headers=ext)).status_code == 401
        assert (await ctx.http.put(f"{W}/archive", headers=ext, json={"account": f"mtapi:{alice}", "archived": False})).status_code == 401
        assert (await state(ctx))["archived"] == [f"mtapi:{alice}"]
    run_db(ctx, scenario)


@db
def test_owner_isolation_after_disconnect_and_relink_by_someone_else(ctx):
    """An old archive or selection row never applies to a connection someone else links later."""
    async def scenario():
        alice = await account(ctx)
        await ctx.http.put(f"{W}/selection", headers=auth(ALICE), json={"account": f"mtapi:{alice}"})
        await archive(ctx, f"mtapi:{alice}")
        await q(ctx, "UPDATE mtapi_connections SET status = 'disconnected' WHERE id = :i", i=alice)
        bob = await account(ctx, user=BOB)
        assert (await state(ctx, BOB)) == {"archived": [], "selected": None}
        assert (await state(ctx)) == {"archived": [], "selected": None}
        for key in (f"mtapi:{alice}", f"mtapi:{bob}"):
            assert (await archive(ctx, key)).status_code == 404, "a disconnected or foreign connection is not Alice's to archive"
    run_db(ctx, scenario)


@db
def test_archive_follows_token_rotation_but_not_a_later_new_link(ctx):
    async def scenario():
        cid = await account(ctx)
        await archive(ctx, f"mtapi:{cid}")
        await q(ctx, "UPDATE mtapi_connections SET generation = generation + 1, token_hint = '…new' WHERE id = :i", i=cid)   # rotation
        assert (await state(ctx))["archived"] == [f"mtapi:{cid}"]
        await q(ctx, "UPDATE mtapi_connections SET status = 'disconnected' WHERE id = :i", i=cid)
        assert (await state(ctx))["archived"] == []
        await asyncio.sleep(0.01)
        again = await account(ctx)                       # same host + login linked again later
        assert (await state(ctx))["archived"] == [], "a fresh link is shown, not silently hidden"
        assert (await archive(ctx, f"mtapi:{again}")).json()["archived"] == [f"mtapi:{again}"]
    run_db(ctx, scenario)


@db
def test_selection_is_remembered_per_owner_and_never_archived(ctx):
    async def scenario():
        a, b = await account(ctx), await account(ctx, login="700002")
        bob = await account(ctx, user=BOB, login="800001")
        res = await ctx.http.put(f"{W}/selection", headers=auth(ALICE), json={"account": f"mtapi:{b}"})
        assert res.status_code == 200 and res.json()["selected"] == f"mtapi:{b}"
        assert (await ctx.http.put(f"{W}/selection", headers=auth(BOB), json={"account": f"mtapi:{bob}"})).status_code == 200
        assert (await state(ctx))["selected"] == f"mtapi:{b}" and (await state(ctx, BOB))["selected"] == f"mtapi:{bob}"
        await archive(ctx, f"mtapi:{b}")
        assert (await state(ctx))["selected"] is None
        assert (await ctx.http.put(f"{W}/selection", headers=auth(ALICE), json={"account": f"mtapi:{b}"})).status_code == 404
        assert (await ctx.http.put(f"{W}/selection", headers=auth(ALICE), json={"account": f"mtapi:{a}"})).json()["selected"] == f"mtapi:{a}"
        assert (await ctx.http.put(f"{W}/selection", headers=auth(ALICE), json={"account": None})).json()["selected"] is None
        assert (await ctx.http.put(f"{W}/selection", headers=auth(ALICE), json={"account": f"mtapi:{a}", "extra": 1})).status_code == 422
    run_db(ctx, scenario)


@db
def test_legacy_accounts_archive_only_when_owned(ctx):
    async def scenario():
        await q(ctx, "INSERT INTO trading_accounts (user_id, external_account_id) VALUES (:u, 'LEG77'), (:b, 'LEGBOB')", u=ALICE, b=BOB)
        await q(ctx, "INSERT INTO prop_accounts (telegram_user_id, account_id, is_active) VALUES (:u, 'PROP1', TRUE), (:u, 'GONE', FALSE)", u=ALICE)
        ctx.store = WorkspacePrefsStore(lambda: ctx.db)
        ctx.store._owned = _with_qa_schema(ctx.store._owned)
        assert (await archive(ctx, "legacy:LEG77")).json()["archived"] == ["legacy:LEG77"]
        assert (await archive(ctx, "legacy:PROP1")).json()["archived"] == ["legacy:LEG77", "legacy:PROP1"]
        for key in ("legacy:LEGBOB", "legacy:GONE", "legacy:NOPE"):
            assert (await archive(ctx, key)).status_code == 404
        assert (await archive(ctx, "legacy:LEG77", archived=False)).json()["archived"] == ["legacy:PROP1"]
    run_db(ctx, scenario, legacy=True)


def _with_qa_schema(owned):
    async def wrapped(conn, user_id):
        await conn.execute(text("SET LOCAL search_path TO qa_prefs, public"))
        try:
            return await owned(conn, user_id)
        finally:
            await conn.execute(text("SET LOCAL search_path TO public"))
    return wrapped


@db
def test_concurrent_archive_and_restore_converge(ctx):
    async def scenario():
        cid = await account(ctx)
        key = f"mtapi:{cid}"
        await asyncio.gather(*[archive(ctx, key, archived=bool(i % 2 == 0)) for i in range(10)])
        rows = (await q(ctx, "SELECT count(*) FROM account_workspace_archive"))[0][0]
        assert rows in (0, 1) and (await state(ctx))["archived"] in ([], [key])
        await archive(ctx, key)
        assert (await state(ctx))["archived"] == [key]
    run_db(ctx, scenario)


@db
def test_flag_off_answers_404_and_keeps_preferences(ctx):
    async def scenario():
        cid = await account(ctx)
        await archive(ctx, f"mtapi:{cid}")
        ctx.monkeypatch.setenv("TALITRADE_ACCOUNT_ARCHIVE_ENABLED", "false")
        assert (await ctx.http.get(f"{W}/state", headers=auth(ALICE))).status_code == 404
        assert (await archive(ctx, f"mtapi:{cid}", archived=False)).status_code == 404
        ctx.monkeypatch.setenv("TALITRADE_ACCOUNT_ARCHIVE_ENABLED", "true")
        assert (await state(ctx))["archived"] == [f"mtapi:{cid}"]
    run_db(ctx, scenario)


def test_archive_routes_cannot_reach_disconnect_or_credentials():
    """Static guard: the archive module never names credential, connection-write or sync tables."""
    import inspect

    from app.services.account_workspace_prefs import store
    source = inspect.getsource(store) + inspect.getsource(prefs_routes)
    for forbidden in ("mtapi_credentials", "UPDATE mtapi_connections", "DELETE FROM mtapi", "disconnect(", "mtapi_sync_state", "account_setup_profiles"):
        assert forbidden not in source, forbidden
    methods = {(m, r.path) for r in prefs_routes.router.routes for m in r.methods}
    assert methods == {("GET", "/account-workspace/state"), ("PUT", "/account-workspace/archive"), ("PUT", "/account-workspace/selection")}


def test_founder_only_default_off(monkeypatch):
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as http:
            for flag, scope in [(None, ALICE), ("true", BOB), ("true", ""), ("true", "global"),
                                ("true", ALICE + "," + BOB)]:
                if flag is None:
                    monkeypatch.delenv(prefs_routes.ENV_FLAG, raising=False)
                else:
                    monkeypatch.setenv(prefs_routes.ENV_FLAG, flag)
                monkeypatch.setenv("TALITRADE_DISCIPLINE", scope)
                assert (await http.get(W+"/state", headers=auth(ALICE))).status_code == 404
                for path, body in [("archive", {"account":"mtapi:7","archived":True}),
                                   ("selection", {"account":None})]:
                    assert (await http.put(W+"/"+path, headers=auth(ALICE), json=body)).status_code == 404
            monkeypatch.setenv("TALITRADE_DISCIPLINE", ALICE)
            assert (await http.put(W+"/selection", headers=auth(ALICE), json={})).status_code == 422
    asyncio.run(scenario())


@db
def test_racing_selection_cannot_resurrect_on_restore(ctx):
    async def scenario():
        key = f"mtapi:{await account(ctx)}"
        saved, hidden = await asyncio.gather(
            ctx.http.put(W+"/selection", headers=auth(ALICE), json={"account":key}),
            archive(ctx, key))
        assert saved.status_code in (200,404) and hidden.status_code == 200
        assert (await state(ctx))["selected"] is None
        assert (await archive(ctx, key, archived=False)).json()["selected"] is None
    run_db(ctx, scenario)

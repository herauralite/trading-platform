"""Private, pseudonymous leaderboard: ranking rules, consent, privacy of the response, ownership.

Unit and route tests always run. The ownership/exclusion test needs a disposable PostgreSQL
(TALITRADE_TEST_DATABASE_URL naming a "test" database). Synthetic users and accounts only."""
import asyncio
import json
import os
from datetime import date, datetime, timezone
from types import SimpleNamespace

import httpx
import pytest

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

from app.core.auth_session import create_session_token  # noqa: E402
from app.main import app  # noqa: E402
from app.services import private_leaderboard as plb  # noqa: E402
from app.services.private_leaderboard import AccountPeriod, rank  # noqa: E402

D = [date(2026, 12, d) for d in range(1, 10)]
ROW_KEYS = {"rank", "traderId", "returnPct", "isYou"}


def acct(user, pnl, size=10000, days=3, tid=None):
    return AccountPeriod(user, tid or f"TT-{user:0>6}"[:9], size, pnl, frozenset(D[:days]))


# ── ranking rules ──────────────────────────────────────────────────────────────
def test_percent_not_dollars_and_only_pseudonymous_fields():
    accounts = [acct("1", 1000, 100000), acct("2", 500, 10000), acct("3", 200), acct("4", 100), acct("5", -50)]
    out = rank(accounts, viewer_id="1")
    assert out["status"] == "ok"
    assert [r["returnPct"] for r in out["rows"]] == [5.0, 2.0, 1.0, 1.0, -0.5]   # $500 on 10K beats $1,000 on 100K
    assert all(set(r) == ROW_KEYS for r in out["rows"])
    assert "1000" not in json.dumps(out) and "100000" not in json.dumps(out)


def test_ties_share_a_rank():
    out = rank([acct(str(i), p) for i, p in enumerate([300, 100, 100, 50, 10])], viewer_id="x")
    assert [r["rank"] for r in out["rows"]] == [1, 2, 2, 4, 5]


def test_multiple_accounts_use_the_mean_return_not_the_best_one():
    accounts = [acct("1", 1000), acct("1", -600)] + [acct(str(i), 10) for i in range(2, 6)]
    me = next(r for r in rank(accounts, "1")["rows"] if r["isYou"])
    assert me["returnPct"] == 2.0          # (10% + -6%) / 2


def test_activity_floor_is_trading_days_not_trade_count():
    accounts = [acct("1", 900, days=2)] + [acct(str(i), 10) for i in range(2, 7)]
    out = rank(accounts, "1")
    assert all(not r["isYou"] for r in out["rows"])
    assert out["you"] == {"eligible": False, "reason": "fewer_trading_days", "tradingDays": 2, "requiredTradingDays": 3}


def test_small_cohort_shows_only_your_own_figures():
    out = rank([acct(str(i), 10 * i) for i in range(1, 5)], "2")       # 4 eligible < 5
    assert out["status"] == "collecting" and out["rows"] == []
    assert out["you"]["eligible"] is True and out["you"]["returnPct"] == 0.2


def test_viewer_outside_top_ten_is_appended_and_highlighted():
    out = rank([acct(str(i), 1000 - 50 * i) for i in range(1, 16)], "15")
    assert len(out["rows"]) == 11 and out["rows"][-1]["isYou"] and out["rows"][-1]["rank"] == 15


def test_zero_size_or_no_trading_days_are_excluded_not_zero():
    out = rank([AccountPeriod("1", "TT-AAAAAA", 0, 100, frozenset(D[:3])), AccountPeriod("2", "TT-BBBBBB", 10000, 0, frozenset())], "1")
    assert out["you"] == {"eligible": False, "reason": "no_confirmed_activity"}


def test_trader_ids_are_random_and_unambiguous():
    ids = {plb.new_trader_id() for _ in range(200)}
    assert len(ids) == 200 and all(len(i) == 9 and i.startswith("TT-") and not set(i[3:]) & set("01OIL") for i in ids)


def test_month_window_is_utc_calendar_month():
    start, end = plb.month_window(datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc))
    assert (start.isoformat(), end.isoformat()) == ("2026-12-01T00:00:00+00:00", "2027-01-01T00:00:00+00:00")


# ── routes: flag, session, consent ────────────────────────────────────────────
class FakeStore:
    def __init__(self):
        self.rows = {}

    async def participation(self, u):
        return {"participating": u in self.rows, **({"traderId": self.rows[u]} if u in self.rows else {}), "consentVersion": plb.CONSENT_VERSION}

    async def join(self, u):
        self.rows.setdefault(u, plb.new_trader_id())
        return await self.participation(u)

    async def withdraw(self, u):
        self.rows.pop(u, None)
        return await self.participation(u)

    async def board(self, u, cohort):
        return {"cohort": cohort, "status": "ok" if u in self.rows else "not_participating", "rows": []}


def call(method, path, user=None, **kw):
    async def go():
        headers = {"Authorization": f"Bearer {create_session_token(user)}"} if user else {}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as http:
            return await http.request(method, path, headers=headers, **kw)
    return asyncio.run(go())


@pytest.fixture
def store(monkeypatch):
    s = FakeStore()
    monkeypatch.setattr(plb, "Store", lambda *a, **k: s)
    return s


def test_flag_off_is_404_and_no_session_is_401(store, monkeypatch):
    monkeypatch.delenv(plb.ENV_FLAG, raising=False)
    assert call("GET", "/leaderboard/board?cohort=funded", "1001").status_code == 404
    assert call("PUT", "/leaderboard/participation", "1001", json={"participate": True}).status_code == 404
    monkeypatch.setenv(plb.ENV_FLAG, "1001")
    assert call("GET", "/leaderboard/board?cohort=funded").status_code == 401
    assert call("GET", "/leaderboard/board?cohort=funded", "2002").status_code == 404     # not in the allowlist


def test_consent_is_off_by_default_and_can_be_withdrawn(store, monkeypatch):
    monkeypatch.setenv(plb.ENV_FLAG, "all")
    first = call("GET", "/leaderboard/participation", "1001")
    assert first.json()["participating"] is False and "no-store" in first.headers["cache-control"]
    assert call("GET", "/leaderboard/board?cohort=funded", "1001").json()["status"] == "not_participating"
    joined = call("PUT", "/leaderboard/participation", "1001", json={"participate": True}).json()
    again = call("PUT", "/leaderboard/participation", "1001", json={"participate": True}).json()
    assert joined["traderId"] == again["traderId"] and "1001" not in joined["traderId"]
    assert call("PUT", "/leaderboard/participation", "1001", json={"participate": False}).json()["participating"] is False
    assert store.rows == {}


def test_bad_input_is_rejected(store, monkeypatch):
    monkeypatch.setenv(plb.ENV_FLAG, "all")
    assert call("GET", "/leaderboard/board?cohort=all", "1001").status_code == 422
    assert call("PUT", "/leaderboard/participation", "1001", json={"participate": True, "user_id": "2002"}).status_code == 422


# ── PostgreSQL: ownership, confirmation and period filters ───────────────────
URL = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
needs_db = pytest.mark.skipif("test" not in URL.rsplit("/", 1)[-1].lower(), reason="requires disposable PostgreSQL")


@needs_db
def test_board_counts_only_owned_confirmed_active_accounts_in_the_period(monkeypatch):
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool
    from app.services.account_setup.store import SetupStore
    from app.services.matchtrader_api.store import SqlStore

    async def go():
        db = create_async_engine(URL, poolclass=NullPool)
        try:
            async with db.begin() as c:
                for t in ("leaderboard_participants", "account_setup_profiles", "mtapi_closed_positions", "mtapi_connections"):
                    await c.execute(text(f"DROP TABLE IF EXISTS {t} CASCADE"))
                await c.execute(text("CREATE TABLE IF NOT EXISTS users (telegram_user_id TEXT PRIMARY KEY, telegram_username TEXT,"
                                     " first_name TEXT, last_name TEXT, photo_url TEXT)"))
                await c.execute(text("DELETE FROM users WHERE telegram_user_id LIKE 'lb%'"))
            await SqlStore(lambda: db).ensure_schema()
            await SetupStore(lambda: db).ensure_schema()
            store = plb.Store(db)
            await store.ensure_schema()

            async def q(sql, **p):
                async with db.begin() as c:
                    r = await c.execute(text(sql), p)
                    return r.all() if r.returns_rows else []

            async def account(user, login, kind="master", size="10000", status="active", profile_status="saved", owner=None, ccy="USD"):
                (cid,), = await q("INSERT INTO mtapi_connections (user_id, platform_host, external_login, broker_name, account_currency, account_type, status)"
                                  " VALUES (:u, 'mtr.example', :l, 'Firm', :ccy, 'REAL', :s) RETURNING id", u=user, l=login, s=status, ccy=ccy)
                data = {"status": profile_status, "type": kind, "size": {"amount": size, "currency": "USD"}}
                await q("INSERT INTO account_setup_profiles (user_id, provider, platform_host, external_login, data)"
                        " VALUES (:u, 'matchtrader_api', 'mtr.example', :l, CAST(:d AS JSONB))", u=owner or user, l=login, d=json.dumps(data))
                return cid

            async def trades(cid, pnls, month=12):
                for i, p in enumerate(pnls):
                    await q("INSERT INTO mtapi_closed_positions (connection_id, uid, position_id, symbol, close_time, net_profit, raw)"
                            " VALUES (:c, :u, :u, 'EURUSD', :t, :p, '{}')", c=cid, u=f"{cid}-{month}-{i}",
                            t=datetime(2026, month, 1 + i, 12, tzinfo=timezone.utc), p=p)

            users = [f"lb{i}" for i in range(1, 9)]
            for u in users:
                await q("INSERT INTO users (telegram_user_id, first_name) VALUES (:u, :n)", u=u, n="Name" + u)
            for i, u in enumerate(users[:6], 1):           # six eligible funded participants
                await trades(await account(u, f"70{i}"), [100 * i, 0, 0])
                await store.join(u)
            await store.join("lb7")
            await trades(await account("lb7", "707", status="disconnected"), [9000, 0, 0])      # not syncing: excluded
            await trades(await account("lb7", "717", profile_status="in_progress"), [9000, 0, 0])  # unconfirmed: excluded
            await trades(await account("lb7", "727", kind="evaluation"), [9000, 0, 0])          # other cohort
            await trades(await account("lb7", "737", ccy="EUR"), [9000, 0, 0])                  # size currency mismatch
            await trades(await account("lb1", "701x"), [5000, 0, 0], month=11)                   # other month: excluded
            # lb8 never consents, and owns a profile copy pointing at lb1's login: must not count anywhere
            await trades(await account("lb8", "708"), [9000, 0, 0])
            await q("INSERT INTO account_setup_profiles (user_id, provider, platform_host, external_login, data)"
                    " VALUES ('lb8', 'matchtrader_api', 'mtr.example', '701', CAST(:d AS JSONB))",
                    d=json.dumps({"status": "saved", "type": "master", "size": {"amount": "1", "currency": "USD"}}))

            now = datetime(2026, 12, 20, tzinfo=timezone.utc)
            board = await store.board("lb1", "funded", now=now)
            assert board["status"] == "ok"
            assert [r["returnPct"] for r in board["rows"]] == [6.0, 5.0, 4.0, 3.0, 2.0, 1.0]
            assert [r["isYou"] for r in board["rows"]] == [False] * 5 + [True]
            text_out = json.dumps(board)
            for leaked in ("lb1", "lb8", "Name", "701", "mtr.example", "10000", "Firm"):
                assert leaked not in text_out, leaked
            assert (await store.board("lb7", "funded", now=now))["you"] == {"eligible": False, "reason": "no_confirmed_activity"}
            assert (await store.board("lb8", "funded", now=now))["status"] == "not_participating"
            await store.withdraw("lb6")
            assert len((await store.board("lb1", "funded", now=now))["rows"]) == 5
            await store.withdraw("lb5")
            assert (await store.board("lb1", "funded", now=now))["status"] == "collecting"
        finally:
            async with db.begin() as c:
                await c.execute(text("DROP TABLE IF EXISTS leaderboard_participants CASCADE"))
                await c.execute(text("DELETE FROM users WHERE telegram_user_id LIKE 'lb%'"))
            await db.dispose()

    asyncio.run(go())


# ── synthetic participants for local acceptance (backend/scripts/qa_live_stack.py) ───────────────

def _qa_stack():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("qa_live_stack_lb", Path(__file__).resolve().parents[1] / "scripts" / "qa_live_stack.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_synthetic_participants_are_synthetic_and_fill_one_cohort_only():
    stack = _qa_stack()
    ids = [u for u, *_ in stack.LB_SYNTHETIC]
    assert all(u.startswith("9000001") for u in ids) and len(set(ids)) == len(ids)
    funded = [p for _, k, _, p in stack.LB_SYNTHETIC if k == "master" and len(p) >= plb.MIN_TRADING_DAYS]
    evaluation = [p for _, k, _, p in stack.LB_SYNTHETIC if k == "evaluation"]
    assert len(funded) >= plb.MIN_COHORT > len(evaluation)      # funded shows; evaluation stays "collecting"


@needs_db
def test_synthetic_seed_gives_a_board_and_leaves_the_qa_users_unenrolled():
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool
    from app.services.matchtrader_api.store import SqlStore
    stack = _qa_stack()

    async def go():
        db = create_async_engine(URL, poolclass=NullPool)
        try:
            async with db.begin() as c:
                for t in ("leaderboard_participants", "account_setup_profiles", "mtapi_closed_positions", "mtapi_connections"):
                    await c.execute(text(f"DROP TABLE IF EXISTS {t} CASCADE"))
                await c.execute(text("CREATE TABLE IF NOT EXISTS users (telegram_user_id TEXT PRIMARY KEY, telegram_username TEXT,"
                                     " first_name TEXT, last_name TEXT, photo_url TEXT)"))
                for who in stack.QA.values():
                    await c.execute(text("INSERT INTO users (telegram_user_id, first_name) VALUES (:u, 'QA') ON CONFLICT DO NOTHING"),
                                    {"u": who["id"]})
            await SqlStore(lambda: db).ensure_schema()
            store = plb.Store(db)
            await store.ensure_schema()
            assert await stack.seed_private_leaderboard(db) is True
            assert await stack.seed_private_leaderboard(db) is True          # idempotent
            owner, viewer = stack.QA["owner"]["id"], stack.QA["ordinary"]["id"]
            async with db.connect() as c:      # the owner's and returning user's dashboards are left alone
                assert not (await c.execute(text("SELECT 1 FROM mtapi_connections WHERE user_id IN (:a, :b)"),
                                            {"a": owner, "b": stack.QA["returning"]["id"]})).first()
            assert (await store.board(viewer, "funded"))["status"] == "not_participating"
            await store.join(viewer)
            board = await store.board(viewer, "funded")
            assert board["status"] == "ok" and board["you"]["eligible"] is True
            assert sum(r["isYou"] for r in board["rows"]) == 1 and len(board["rows"]) == 8
            assert "Synthetic" not in json.dumps(board) and "QA-SYN" not in json.dumps(board)
            assert (await store.board(viewer, "evaluation"))["status"] == "collecting"
            assert (await store.board("900000108", "funded"))["you"]["reason"] == "fewer_trading_days"
            await store.join(owner)
            assert (await store.board(owner, "funded"))["you"] == {"eligible": False, "reason": "no_confirmed_activity"}
        finally:
            async with db.begin() as c:
                for t in ("leaderboard_participants", "account_setup_profiles", "mtapi_closed_positions", "mtapi_connections"):
                    await c.execute(text(f"DROP TABLE IF EXISTS {t} CASCADE"))
                await c.execute(text("DELETE FROM users WHERE telegram_user_id LIKE '9000001%'"))
            await db.dispose()

    asyncio.run(go())


@pytest.mark.parametrize("value,expected", [(None, False), ("", False), ("off", False), ("0", False),
                                            ("all", True), ("900000001", True)])
def test_schema_is_created_only_when_the_feature_is_configured(value, expected, monkeypatch):
    if value is None:
        monkeypatch.delenv(plb.ENV_FLAG, raising=False)
    else:
        monkeypatch.setenv(plb.ENV_FLAG, value)
    assert plb.configured() is expected

"""Exercise execution fencing on disposable PostgreSQL, never on an external provider."""
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
import time
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

from app.services.account_setup.store import SetupStore
from app.services.account_workspace_prefs.store import WorkspacePrefsStore
from app.services.guardian_pro import live, policy, store
from app.services.guardian_pro.broker import BrokerError
from app.services.guardian_pro.execution import Halt
from app.services.matchtrader_api import read_models, schemas
from app.services.matchtrader_api.store import SqlStore

DB = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(not DB or make_url(DB).host not in {"localhost", "127.0.0.1", "::1"}
                       or not any(x in (make_url(DB).database or "").lower() for x in ("test", "disposable")),
                       reason="requires disposable loopback TALITRADE_TEST_DATABASE_URL"),
]
OWNER, OTHER = "1001", "2002"
TOKEN = "synthetic-test-only-key-never-sent"
STOPS = dict(policy.DEFAULTS, buffer=False, profit=False)


@pytest_asyncio.fixture
async def linked(monkeypatch):
    now = datetime.now(timezone.utc)
    opened = (now-timedelta(minutes=30)).replace(microsecond=0)
    expires = (now+timedelta(hours=2)).isoformat()
    for flag in ("TALITRADE_ACCOUNT_SETUP_ENABLED", "TALITRADE_MT_API_ENABLED", "TALITRADE_MT_API_WORKER_ENABLED",
                 "TALITRADE_GUARDIAN_PRO_PAPER_ENABLED", "TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED"):
        monkeypatch.setenv(flag, "true")
    for flag in ("GRANTS", "HALT", "STRIPE_SANDBOX"):
        monkeypatch.delenv(live.PREFIX+flag, raising=False)
    config = dict(owner=OWNER, host="example.invalid", broker="Funding-Pips", account_type="DEMO",
                  generation=1, expires_at=expires, hosted_automation_approved=True,
                  instruments={"INDEX": dict(tick="1", min_distance="1")})
    config["firm_clearance"] = dict(id=1, setup_version=1, generation=1, broker_name=config["broker"],
        account_type="DEMO", platform_host=config["host"], hosted_matchtrader=True,
        firm="fundingpips", program="evaluation", monthly_competition=False,
        reference="test-only", expires_at=expires, actions="tighten_stops_and_close")
    monkeypatch.setenv(live.PREFIX+"EXECUTION_ACCOUNTS", json.dumps({"1": config}))

    class FakeBroker:
        @staticmethod
        def supports_atomic_stop():
            return True

        broker_name, currency, created_ms = "Funding-Pips", "USD", None
        login = "12345"
        mark = 100
        writes = []
        uncertain = False

        def __init__(self, token, *, guard, **kwargs):
            assert token == TOKEN
            self.guard = guard

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

        async def identity(self):
            return "example.invalid", self.login, "DEMO", "FULL"

        async def positions(self):
            return [schemas.OpenPosition(id="A", symbol="INDEX", side="BUY", volume=1, openPrice=100,
                                         currentPrice=self.mark, openTime=schemas.datetime_to_ms(opened), slPrice=90)]

        def reserve_batch(self, count, *, closing):
            assert count == 1 and not closing

        async def tighten(self, position, stop):
            await self.guard()
            self.writes.append((position.id, stop))
            if self.uncertain:
                raise BrokerError("Action unconfirmed.")
            return stop

        async def close(self, position, key):
            pytest.fail("A stop-only rule must never close a position.")

    monkeypatch.setattr(live, "Broker", FakeBroker)
    schema = "execution_test_" + uuid4().hex
    db = create_async_engine(DB, poolclass=NullPool, connect_args={"server_settings": {"search_path": schema}})
    monkeypatch.setattr(store, "engine", lambda: db)
    async with db.begin() as conn:
        await conn.execute(text(f"CREATE SCHEMA {schema}"))
    try:
        prefs = WorkspacePrefsStore(lambda: db)
        await SqlStore(lambda: db).ensure_schema()
        await SetupStore(lambda: db).ensure_schema()
        await prefs.ensure_schema()
        await store.ensure_schema()
        await live.ensure_schema()
        async with db.begin() as conn:
            await conn.execute(text("""INSERT INTO mtapi_connections
                (user_id,platform_host,external_login,account_currency,account_type,broker_name)
                VALUES ('1001','example.invalid','12345','USD','DEMO','Funding-Pips')"""))
            await conn.execute(text("""INSERT INTO account_setup_profiles(user_id,provider,platform_host,external_login,version,data)
                VALUES ('1001','matchtrader_api','example.invalid','12345',1,'{"status":"saved","type":"evaluation"}')"""))
            await conn.execute(text("""INSERT INTO mtapi_sync_state(connection_id,resource,last_success_at)
                VALUES (1,'summary',now()), (1,'positions',now())"""))
            await conn.execute(text("""INSERT INTO mtapi_account_summary(connection_id,balance,equity,fetched_at)
                VALUES (1,50000,50000,now())"""))
            await conn.execute(text("""INSERT INTO mtapi_positions(connection_id,external_id,symbol,side,volume,
                open_price,current_price,sl_price,open_time,fetched_at)
                VALUES (1,'A','INDEX','BUY',1,100,100,90,:opened,now())"""), {"opened": opened})
        yield db, prefs, FakeBroker, expires
    finally:
        async with db.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        await db.dispose()


async def _arm(revision=0):
    state = await live.read(OWNER, 1)
    return await live.change(OWNER, 1, "arm", revision, rules=STOPS, token=TOKEN,
                             scope=state.get("review", {}).get("scope"))


async def _move(db, broker):
    broker.mark = 120
    async with db.begin() as conn:
        await conn.execute(text("UPDATE guardian_pro_live SET checked_at=now()-interval '8 seconds'"))
        await conn.execute(text("UPDATE mtapi_positions SET current_price=120, fetched_at=now()"))
        await conn.execute(text("UPDATE mtapi_account_summary SET fetched_at=now()"))
        await conn.execute(text("UPDATE mtapi_sync_state SET last_success_at=now()"))


async def _secret(db):
    async with db.connect() as conn:
        return await conn.scalar(text("SELECT secret FROM guardian_pro_live WHERE connection_id=1"))


async def _history(db):
    async with db.connect() as conn:
        return (await conn.execute(text("""SELECT revision,event_kind,details
            FROM guardian_pro_execution_audit WHERE connection_id=1 ORDER BY event_id"""))).all()


@pytest.mark.parametrize("status", ["needs_reauth", "paused", "disconnected"])
async def test_owner_can_stop_after_sync_loss(linked, status):
    db, _, broker, _ = linked
    await _arm()
    async with db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_connections SET status=:status, generation=generation+1"),
                           {"status": status})
    with pytest.raises(read_models.NotFound):
        await live.change(OTHER, 1, "stop", 0)
    assert await _secret(db)
    stopped = await live.change(OWNER, 1, "stop", 0)
    assert stopped["status"] == "stopped" and stopped["eligible"] is False
    assert not await _secret(db) and not broker.writes
    assert [r.event_kind for r in await _history(db)] == ["owner_consent", "owner_stop"]


@pytest.mark.parametrize("fresh_stop", [115, 90])
async def test_wait_for_poll_started_after_readback(linked, fresh_stop):
    db, _, broker, _ = linked
    await _arm()
    await _move(db, broker)
    before = live.now_utc()
    await live.sweep()
    assert broker.writes == [("A", Decimal("115"))]

    async def publish(started, stop):
        async with db.begin() as conn:
            await conn.execute(text("UPDATE guardian_pro_live SET checked_at=now()-interval '8 seconds'"))
            await conn.execute(text("UPDATE mtapi_positions SET sl_price=:stop, fetched_at=:at"),
                               {"stop": stop, "at": started})
            await conn.execute(text("UPDATE mtapi_sync_state SET last_success_at=now(), snapshot_at=:at"),
                               {"at": started})
        await live.sweep()
        return (await live.read(OWNER, 1))["status"]

    # A pre-PATCH poll commits late. It must neither cancel nor trigger a second write.
    assert await publish(before, 90) == "active"
    assert await publish(live.now_utc(), fresh_stop) == ("active" if fresh_stop == 115 else "stopped")
    assert len(broker.writes) == 1


async def test_failed_audit_prevents_broker_request(linked, monkeypatch):
    db, _, broker, _ = linked
    await _arm()
    audit = live._audit

    async def reject_reservation(conn, params, revision, kind, **details):
        await audit(conn, params, revision, kind, **details)
        if kind == "reserved":
            raise RuntimeError("rollback")

    monkeypatch.setattr(live, "_audit", reject_reservation)
    await _move(db, broker)
    await live.sweep()
    assert not broker.writes and await _secret(db) is None
    assert [r.event_kind for r in await _history(db)] == ["owner_consent", "interrupted"]


async def test_owner_stop_survives_database_audit_failure(linked, monkeypatch):
    db, _, broker, _ = linked
    await _arm()
    audit = live._audit

    async def broken(conn, *args, **kwargs):
        await conn.execute(text("SELECT 1/0"))

    monkeypatch.setattr(live, "_audit", broken)
    halted = await live.change(OWNER, 1, "stop", 0)
    assert halted["status"] == "review" and await _secret(db) is None
    assert "Audit incomplete" in halted["reason"]
    monkeypatch.setattr(live, "_audit", audit)
    await _move(db, broker)
    await live.sweep()
    assert not broker.writes
    assert (await live.read(OWNER, 1))["status"] == "review"
    async with db.begin() as conn:
        await conn.execute(text("UPDATE guardian_pro_live SET checked_at=now()-interval '60 seconds'"))
    ack = await live.change(OWNER, 1, "acknowledge", halted["revision"])
    assert ack["status"] == "stopped"
    history = await _history(db)
    assert [r.event_kind for r in history] == ["owner_consent", "owner_review"]
    assert history[-1].details["audit_incomplete"] is True
    assert history[-1].details["reviewed_revision"] == halted["revision"]


async def test_restart_stops_once_and_history_outlives_ui_window(linked):
    db, _, broker, _ = linked
    await _arm()
    await live.ensure_schema()
    await live.ensure_schema()
    assert not broker.writes and await _secret(db) is None
    for _ in range(40):
        await live.change(OWNER, 1, "stop", 0)
    rows = await _history(db)
    assert [r.event_kind for r in rows] == ["owner_consent", "restart"] + ["owner_stop"] * 40
    assert rows[1].details == {"status": "stopped", "unresolved": False, "reason": "Server restarted."}
    async with db.connect() as conn:
        assert len(await conn.scalar(text("SELECT events FROM guardian_pro_live"))) == 40


async def test_linked_live_no_plan_owner_only_and_single_dispatch(linked, monkeypatch):
    db, prefs, broker, expires = linked
    with pytest.raises(read_models.NotFound):
        await live.read(OTHER, 1)
    with pytest.raises(read_models.NotFound):
        await live.change(OTHER, 1, "arm", 0, rules=STOPS, token=TOKEN)
    broker.login = "wrong-account"
    with pytest.raises(Halt):
        await _arm()
    broker.login = "12345"
    assert (await live.read(OWNER, 1))["status"] == "off"
    # No plan and no paper grant. Explicit broker authorization is independent.
    armed = await _arm()
    assert armed["status"] == "active" and not broker.writes
    assert TOKEN not in str(armed) and not {"memory", "secret", "context", "pending"}.intersection(armed)
    encrypted = await _secret(db)
    assert encrypted and TOKEN.encode() not in encrypted
    monkeypatch.setenv(live.PREFIX+"GRANTS", json.dumps({OWNER: expires}))
    with pytest.raises(store.Conflict):
        await store.account(OWNER, 1, "arm", revision=0, rules=STOPS)
    await _move(db, broker)
    await asyncio.gather(live.sweep(), live.sweep())
    assert broker.writes == [("A", Decimal("115"))]
    current = await live.read(OWNER, 1)
    assert current["status"] == "active"
    with pytest.raises(read_models.NotFound):
        await live.change(OTHER, 1, "stop", current["revision"])
    stopped = await live.change(OWNER, 1, "stop", 0)
    assert stopped["status"] == "stopped" and await _secret(db) is None
    await live.sweep()
    assert len(broker.writes) == 1
    rows = await _history(db)
    assert [r.event_kind for r in rows] == [
        "owner_consent", "reserved", "broker_readback", "batch_confirmed", "owner_stop"]
    consent, reservation, confirmed, batch, _ = rows
    action = reservation.details["actions"][0]
    assert consent.details["positions"] == [action["position"]] and len(action["position"]) == 64
    assert confirmed.details["action_id"] == action["action_id"]
    assert batch.details["reserved_revision"] == confirmed.revision == reservation.revision
    assert Decimal(confirmed.details["previous_stop"]) == 90
    assert Decimal(confirmed.details["confirmed_stop"]) == Decimal(action["target_stop"]) == 115
    assert TOKEN not in str(rows) and '"12345"' not in json.dumps([r.details for r in rows])
    assert not any(key in str(rows) for key in ("external_login", "user_id", "secret", "ticket"))
    paper = await store.account(OWNER, 1, "arm", revision=0, rules=STOPS)
    assert paper["status"] == "watching"
    with pytest.raises(store.Conflict):
        await _arm(stopped["revision"])


async def test_unknown_dispatch_cannot_retry_or_rearm(linked):
    db, _, broker, _ = linked
    await _arm()
    broker.uncertain = True
    await _move(db, broker)
    await live.sweep()
    state = await live.read(OWNER, 1)
    assert state["status"] == "review" and await _secret(db) is None
    with pytest.raises(store.Conflict):
        await _arm(state["revision"])
    with pytest.raises(Halt):
        await live.change(OWNER, 1, "acknowledge", state["revision"])
    await live.ensure_schema()
    await live.sweep()
    assert broker.writes == [("A", Decimal("115"))]
    async with db.begin() as conn:
        await conn.execute(text("UPDATE guardian_pro_live SET checked_at=now()-interval '2 minutes'"))
    reviewed = await live.change(OWNER, 1, "acknowledge", state["revision"])
    assert reviewed["status"] == "stopped" and await _secret(db) is None
    rows = await _history(db)
    assert [r.event_kind for r in rows] == ["owner_consent", "reserved", "interrupted", "owner_review"]
    assert rows[2].details["unresolved"] is True


async def test_archive_undo_and_grant_revocation_do_not_restore_consent(linked, monkeypatch):
    db, prefs, broker, _ = linked
    await _arm()
    await prefs.set_archived(OWNER, "mtapi:1", True)
    assert await _secret(db) is None
    await prefs.set_archived(OWNER, "mtapi:1", False)
    current = await live.read(OWNER, 1)
    assert current["status"] == "stopped"
    await _arm(current["revision"])
    await _move(db, broker)
    monkeypatch.delenv(live.PREFIX+"EXECUTION_ACCOUNTS")
    await live.sweep()
    assert not broker.writes and await _secret(db) is None
    assert (await live.read(OWNER, 1))["status"] == "stopped"


async def test_stop_between_reservation_and_provider_call_fences_mutation(linked, monkeypatch):
    db, _, broker, _ = linked
    await _arm()
    await _move(db, broker)
    original = broker.tighten
    interrupted = []

    async def interrupt(client, position, stop):
        # The owner uses a stale browser while this batch is already reserved.
        interrupted.append(await live.change(OWNER, 1, "stop", 0))
        return await original(client, position, stop)

    monkeypatch.setattr(broker, "tighten", interrupt)
    await asyncio.wait_for(live.sweep(), timeout=10)
    assert len(interrupted) == 1 and interrupted[0]["status"] == "review"
    assert (await live.read(OWNER, 1))["status"] == "review"
    assert await _secret(db) is None and not broker.writes


@pytest.mark.parametrize("scenario", ["success", "changed_stop", "partial"])
async def test_account_exit_journal_and_no_retry_with_no_membership(linked, monkeypatch, scenario):
    """Fixed firm-day clock, isolated DB, no external I/O. Exercise the close path end-to-end."""
    from tests.test_pro_policy import NOW, snapshot, trade
    from uuid import UUID

    db, _, broker, _ = linked
    monkeypatch.setenv(live.PREFIX+"FRESH_HISTORY_ENABLED", "true")
    original_lock = live._lock
    tick = [NOW]
    equity = ["50000"]
    tickets = [dict(trade(ticket=key), symbol="INDEX") for key in ("AB" if scenario == "partial" else "A")]

    async def clock(conn, params):
        await original_lock(conn, params)
        return tick[0]

    async def feed(params):
        data = snapshot(*tickets, equity=equity[0], now=tick[0])
        data["connection"].update(id=1, account_key="mtapi:1")
        data["guardian_progress"]["connection_id"] = 1
        return data

    async def positions(self):
        return [schemas.OpenPosition(id=t["id"], symbol="INDEX", side="BUY", volume=1, openPrice=100,
                                     currentPrice=100, slPrice=t["sl_price"],
                                     openTime=schemas.datetime_to_ms(NOW-timedelta(minutes=25))) for t in tickets]

    async def summary(self):
        return schemas.AccountSummary(balance=50000, equity=equity[0])

    async def close(self, position, key):
        await self.guard()
        assert isinstance(key, UUID)
        async with db.connect() as conn:
            pending = await conn.scalar(text("SELECT pending FROM guardian_pro_live WHERE status='dispatching'"))
            action = pending[len(self.writes)]
            assert action["key"] == str(key) and action["kind"] == "buffer"
        self.writes.append((position.id, key))
        if position.id == "B":
            raise BrokerError("Unconfirmed second close.")

    monkeypatch.setattr(live, "_lock", clock)
    monkeypatch.setattr(live, "_snapshot", feed)
    monkeypatch.setattr(broker, "positions", positions)
    monkeypatch.setattr(broker, "summary", summary, raising=False)
    monkeypatch.setattr(broker, "close", close)

    def reserve(self, count, *, closing):
        assert count == len(tickets) and closing

    monkeypatch.setattr(broker, "reserve_batch", reserve)

    scope = (await live.read(OWNER, 1))["review"]["scope"]
    rules = dict(policy.DEFAULTS, trail=False, breakeven=False) if scenario == "changed_stop" else policy.DEFAULTS
    armed = await live.change(OWNER, 1, "arm", 0, rules=rules, token=TOKEN, scope=scope)
    assert armed["status"] == "active"
    if scenario == "changed_stop":
        tickets[0]["sl_price"] = "95"
    tick[0] += timedelta(seconds=10)
    equity[0] = "47580"
    async with db.connect() as conn:
        checked = await conn.scalar(text("SELECT checked_at FROM guardian_pro_live"))
    await live._check(OWNER, 1, armed["revision"], checked, "active")
    if scenario == "changed_stop":
        assert not broker.writes and await _secret(db) is None
        assert [r.event_kind for r in await _history(db)] == ["owner_consent", "interrupted"]
        return
    if scenario == "partial":
        assert (await live.read(OWNER, 1))["status"] == "review"
        assert await _secret(db) is None
        rows = await _history(db)
        assert [r.event_kind for r in rows] == ["owner_consent", "reserved", "broker_readback", "interrupted"]
        assert rows[2].details["action_id"] == str(broker.writes[0][1])
        await live._check(OWNER, 1, armed["revision"], checked, "active")
        assert [ticket for ticket, _ in broker.writes] == ["A", "B"]
        return
    assert len(broker.writes) == 1
    assert (await live.read(OWNER, 1))["status"] == "stopped"
    assert await _secret(db) is None
    rows = await _history(db)
    assert rows[2].event_kind == "broker_readback" and rows[2].details["position_absent"]
    assert rows[2].details["action_id"] == str(broker.writes[0][1])
    assert rows[2].details["confirmed_stop"] is None
    await live._check(OWNER, 1, armed["revision"], checked, "active")
    assert len(broker.writes) == 1


async def test_changed_stop_invalidates_review_before_credential_use(linked, monkeypatch):
    db, _, broker, _ = linked
    preview = (await live.read(OWNER, 1))["review"]
    assert len(preview["positions"]) == 1 and "id" not in preview["positions"][0]
    assert "external_login" not in preview and TOKEN not in str(preview)
    async with db.begin() as conn:
        await conn.execute(text("UPDATE mtapi_positions SET sl_price=91, fetched_at=now()"))
    monkeypatch.setattr(live, "_broker", lambda *a: pytest.fail("Stale consent reached broker"))
    with pytest.raises(Halt, match="positions or stops changed"):
        await live.change(OWNER, 1, "arm", 0, rules=STOPS, token=TOKEN, scope=preview["scope"])
    assert not broker.writes and await _secret(db) is None


@pytest.mark.parametrize("applied", [True, False])
async def test_stop_update_requires_matching_broker_readback(linked, monkeypatch, applied):
    """Run the complete worker and HTTP adapter against a synthetic broker, including a silent no-op."""
    import httpx
    from app.services.guardian_pro.broker import Broker
    from tests.mt_fakes import position

    db, _, broker, _ = linked
    async with db.connect() as conn:
        opened = await conn.scalar(text("SELECT open_time FROM mtapi_positions WHERE external_id='A'"))
    trade = position("A", symbol="INDEX", openPrice=100, currentPrice=100, volume=1,
                     openTime=schemas.datetime_to_ms(opened), slPrice=90)
    writes = []
    paths = []

    def handle(request):
        assert request.url.host == "trader-api.match-trader.com"
        assert request.headers["Authorization"] == "Bearer " + TOKEN
        path = request.url.path
        paths.append((request.method, path))
        if request.method == "GET":
            return httpx.Response(200, json={
                "/v1/platform-details": dict(platformUrl="https://example.invalid", brokerName="Funding-Pips"),
                "/v1/account": dict(login="12345", accessRight="FULL", accountType="DEMO", currency="USD"),
                "/v1/positions": dict(positions=[trade]),
                "/v1/symbols": dict(symbols=[dict(symbol="INDEX", pricePrecision=2, sessionOpen=True)]),
                # The broker checks whole elapsed milliseconds. Rounding up a
                # fresh mock quote can make it look 1 ms ahead of that clock.
                "/v1/quotes": dict(quotes=[dict(symbol="INDEX", timestamp=time.time_ns() // 1_000_000,
                                                bid=120, ask=121)]),
            }[path])
        assert request.method == "PATCH" and path == "/v1/positions/A"
        writes.append(json.loads(request.content))
        if applied:
            trade.update(writes[-1])
        return httpx.Response(204)

    monkeypatch.setattr(live.ratelimit, "_budgets", {})
    from tests.test_pro_broker import SimulatedBroker
    class ReadbackFixture(SimulatedBroker):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs, transport=httpx.MockTransport(handle))

        @staticmethod
        def supports_atomic_stop():
            return True

    monkeypatch.setattr(live, "Broker", ReadbackFixture)
    # Match the first linked demo. Even available history cannot expand this grant.
    config_key = live.PREFIX + "EXECUTION_ACCOUNTS"
    config = json.loads(os.environ[config_key])
    config["1"]["firm_clearance"]["actions"] = "tighten_stops"
    monkeypatch.setenv(config_key, json.dumps(config))
    monkeypatch.setenv(live.PREFIX + "FRESH_HISTORY_ENABLED", "true")
    review = (await live.read(OWNER, 1))["review"]
    assert review["allow_exits"] is False
    for denied in (dict(STOPS, buffer=True), dict(STOPS, profit=True)):
        with pytest.raises(Halt, match="tightening stops only"):
            await live.change(OWNER, 1, "arm", 0, rules=denied, token=TOKEN, scope=review["scope"])
    assert not paths and not await _secret(db)
    assert (await _arm())["status"] == "active" and not writes
    await _move(db, broker)
    trade["currentPrice"] = 120
    await live.sweep()
    state = await live.read(OWNER, 1)
    assert writes == [{"slPrice": 115}]
    assert paths[-2:] == [("PATCH", "/v1/positions/A"), ("GET", "/v1/positions")]
    assert any(r.event_kind == "broker_readback" for r in await _history(db)) is applied
    if applied:
        assert state["status"] == "active" and "Broker confirmed" in state["reason"]
    else:
        assert state["status"] == "review" and not await _secret(db)
        assert "Broker confirmed" not in state["reason"]
    await live.sweep()
    assert len(writes) == 1


@pytest.mark.parametrize("withdrawal", ["removed", "competition", "program_changed"])
async def test_scoped_firm_review_revoked_before_dispatch(linked, monkeypatch, withdrawal):
    db, _, broker, expires = linked
    key = live.PREFIX + "EXECUTION_ACCOUNTS"
    approvals = json.loads(os.environ[key])
    config = approvals["1"]
    del config["firm_clearance"]
    monkeypatch.setenv(key, json.dumps(approvals))
    assert not (await live.read(OWNER, 1))["eligible"]
    config["firm_clearance"] = dict(id=1, setup_version=1, generation=1, broker_name=config["broker"],
        account_type="DEMO", platform_host=config["host"], hosted_matchtrader=True,
        firm="fundingpips", program="evaluation", monthly_competition=False,
        reference="test-only", expires_at=expires, actions="tighten_stops")
    monkeypatch.setenv(key, json.dumps(approvals))
    review = (await live.read(OWNER, 1))["review"]
    assert not review["allow_exits"]
    with pytest.raises(Halt, match="tightening stops only"):
        await live.change(OWNER, 1, "arm", 0, rules=policy.DEFAULTS, token=TOKEN, scope=review["scope"])
    assert not await _secret(db)
    assert (await _arm())["status"] == "active"
    await _move(db, broker)
    if withdrawal == "removed":
        del config["firm_clearance"]
    elif withdrawal == "competition":
        config["firm_clearance"]["monthly_competition"] = True
    else:
        config["firm_clearance"]["program"] = "master"
    monkeypatch.setenv(key, json.dumps(approvals))
    await live.sweep()
    state = await live.read(OWNER, 1)
    assert state["status"] == "stopped"
    assert not state["eligible"]
    if withdrawal == "program_changed":
        # The record alone cannot move the account to another program. Once the saved setup agrees,
        # it can be reviewed afresh, never silently resumed.
        async with db.begin() as conn:
            await conn.execute(text("""UPDATE account_setup_profiles SET version=2,
                data=jsonb_set(data,'{type}','"master"')"""))
        config["firm_clearance"]["setup_version"] = 2
        monkeypatch.setenv(key, json.dumps(approvals))
        state = await live.read(OWNER, 1)
        assert state["eligible"] and state["status"] == "stopped"
    assert not broker.writes and not await _secret(db)


@pytest.mark.parametrize("scenario", ["buffer", "profit", "halt_after_first", "lost_response", "unchanged"])
async def test_http_exit_batch_readback_and_emergency_halt(linked, monkeypatch, scenario):
    """Exercise the worker, journal and HTTP adapter together, with no network access."""
    import httpx
    from app.services.guardian_pro.broker import Broker
    from tests.mt_fakes import position
    from tests.test_pro_policy import NOW, snapshot, trade

    db, _, _, _ = linked
    monkeypatch.setenv(live.PREFIX+"FRESH_HISTORY_ENABLED", "true")
    monkeypatch.setattr(live.ratelimit, "_budgets", {})
    original_lock = live._lock
    tick = NOW
    profit = scenario == "profit"
    equity = 50520 if profit else 50000
    tickets = [dict(trade(ticket=k), symbol="INDEX") for k in ("A", "B")]
    inventory = {k: position(k, symbol="INDEX", openPrice=100, currentPrice=100, volume=1,
                             openTime=schemas.datetime_to_ms(NOW-timedelta(minutes=25)), slPrice=90)
                 for k in ("A", "B")}
    writes = []

    async def clock(conn, params):
        await original_lock(conn, params)
        return tick

    async def feed(params):
        data = snapshot(*tickets, equity=str(equity), now=tick)
        data["connection"].update(id=1, account_key="mtapi:1")
        data["guardian_progress"]["connection_id"] = 1
        return data

    def handle(request):
        assert request.url.host == "trader-api.match-trader.com"
        assert request.headers["Authorization"] == "Bearer " + TOKEN
        path = request.url.path
        if request.method == "GET":
            return httpx.Response(200, json={
                "/v1/platform-details": dict(platformUrl="https://example.invalid", brokerName="Funding-Pips"),
                "/v1/account": dict(login="12345", accessRight="FULL", accountType="DEMO", currency="USD"),
                "/v1/account-summary": dict(balance=50000, equity=equity),
                "/v1/positions": dict(positions=list(inventory.values())),
            }[path])
        ticket = path.split("/")[-2]
        writes.append((ticket, request.headers.get("Idempotency-Key")))
        assert request.method == "POST" and path == f"/v1/positions/{ticket}/close"
        if scenario != "unchanged":
            del inventory[ticket]
        if scenario == "lost_response":
            raise httpx.ReadTimeout("Synthetic lost acknowledgement")
        if scenario == "halt_after_first":
            monkeypatch.setenv(live.PREFIX+"HALT", "true")
        return httpx.Response(204)

    monkeypatch.setattr(live, "_lock", clock)
    monkeypatch.setattr(live, "_snapshot", feed)
    monkeypatch.setattr(live, "Broker", lambda *a, **kw: Broker(*a, **kw, transport=httpx.MockTransport(handle)))
    rules = dict(policy.DEFAULTS, breakeven=False, trail=False, buffer=not profit, profit=profit)
    scope = (await live.read(OWNER, 1))["review"]["scope"]
    armed = await live.change(OWNER, 1, "arm", 0, rules=rules, token=TOKEN, scope=scope)
    assert armed["status"] == "active" and not writes
    tick += timedelta(seconds=10)
    equity = 50360 if profit else 47580
    args = (OWNER, 1, armed["revision"], armed["checked_at"], "active")
    await live._check(*args)
    await live._check(*args)  # redelivery cannot repeat either request
    state = await live.read(OWNER, 1)
    complete = scenario in ("buffer", "profit")
    assert state["status"] == ("stopped" if complete else "review")
    assert await _secret(db) is None
    events = await _history(db)
    confirmed = 2 if complete else int(scenario == "halt_after_first")
    assert [e.event_kind for e in events] == (
        ["owner_consent", "reserved"] + ["broker_readback"] * confirmed
        + ["batch_confirmed" if complete else "interrupted"])
    actions = events[1].details["actions"]
    assert len({a["action_id"] for a in actions}) == 2
    assert all(a["kind"] == ("profit" if profit else "buffer") for a in actions)
    assert writes == [(k, a["action_id"]) for k, a in zip("AB" if complete else "A", actions)]
    assert [e.details["action_id"] for e in events[2:-1]] == [key for _, key in writes[:confirmed]]
    assert TOKEN not in str(events) and TOKEN not in str(state)


async def test_demo_key_read_only_even_flat(linked, monkeypatch):
    db, _, broker, _ = linked
    assert "key_check_scope" not in await live.read(OWNER, 1)
    config = json.loads(os.environ[live.PREFIX+"EXECUTION_ACCOUNTS"])
    config["1"]["firm_clearance"]["actions"] = "tighten_stops"
    monkeypatch.setenv(live.PREFIX+"EXECUTION_ACCOUNTS", json.dumps(config))
    async with db.begin() as conn:
        await conn.execute(text("DELETE FROM mtapi_positions"))
    state = await live.read(OWNER, 1)
    assert not state["eligible"] and "review" not in state
    scope = state["key_check_scope"]
    reads = []

    async def flat(self):
        reads.append("positions")
        return []

    monkeypatch.setattr(broker, "positions", flat)
    with pytest.raises(read_models.NotFound):
        await live.check_key(OTHER, 1, 0, token=TOKEN, scope=scope)
    with pytest.raises(store.Conflict):
        await live.check_key(OWNER, 1, 0, token=TOKEN, scope="0"*64)
    with pytest.raises(Halt):
        monkeypatch.setattr(broker, "login", "56789")
        await live.check_key(OWNER, 1, 0, token=TOKEN, scope=scope)
    assert not reads
    monkeypatch.setattr(broker, "login", "12345")
    result = await live.check_key(OWNER, 1, 0, token=TOKEN, scope=scope)
    assert result == {"matched": True, "write_verified": False, "revision": 0}
    assert reads == ["positions"]
    assert not broker.writes and not await _secret(db) and not await _history(db)
    assert (await live.read(OWNER, 1))["revision"] == 0


async def test_demo_check_fences_relink_and_cannot_arm(linked, monkeypatch):
    db, _, broker, _ = linked
    config = json.loads(os.environ[live.PREFIX+"EXECUTION_ACCOUNTS"])
    config["1"]["firm_clearance"]["actions"] = "tighten_stops"
    monkeypatch.setenv(live.PREFIX+"EXECUTION_ACCOUNTS", json.dumps(config))
    state = await live.read(OWNER, 1)
    scope = state["key_check_scope"]
    with pytest.raises(Halt):
        await live.change(OWNER, 1, "arm", 0, token=TOKEN, scope=scope, rules=STOPS)
    with pytest.raises(store.Conflict):
        await live.check_key(OWNER, 1, 0, token=TOKEN, scope=state["review"]["scope"])

    async def relink(self):
        async with db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_connections SET generation=generation+1"))
        return []

    monkeypatch.setattr(broker, "positions", relink)
    with pytest.raises(Halt):
        await live.check_key(OWNER, 1, 0, token=TOKEN, scope=scope)
    assert not broker.writes and not await _secret(db) and not await _history(db)


@pytest.mark.parametrize("case", ["ok", "denied", "timeout", "rate", "stop", "arm"])
async def test_demo_check_real_adapter_only_reads(linked, monkeypatch, case):
    import httpx
    from app.services.guardian_pro.broker import Broker

    db, _, fake, _ = linked
    config = json.loads(os.environ[live.PREFIX+"EXECUTION_ACCOUNTS"])
    config["1"]["firm_clearance"]["actions"] = "tighten_stops"
    monkeypatch.setenv(live.PREFIX+"EXECUTION_ACCOUNTS", json.dumps(config))
    scope = (await live.read(OWNER, 1))["key_check_scope"]
    calls = []
    payload = {
        "/v1/platform-details": dict(platformUrl="https://example.invalid/", brokerName="Funding-Pips"),
        "/v1/account": dict(login="12345", accessRight="FULL", accountType="DEMO", currency="USD"),
        "/v1/positions": {"positions": []},
    }

    async def respond(req):
        assert req.method == "GET" and not req.url.query and not req.content
        assert req.url.host == "trader-api.match-trader.com" and req.url.scheme == "https"
        assert req.headers["Authorization"] == "Bearer " + TOKEN
        calls.append(req.url.path)
        if case == "timeout":
            raise httpx.ReadTimeout(TOKEN)
        if case in ("denied", "rate"):
            return httpx.Response(403 if case == "denied" else 429, text=TOKEN)
        if req.url.path == "/v1/positions":
            if case == "stop":
                await live.change(OWNER, 1, "stop", 0)
            if case == "arm":
                with monkeypatch.context() as nested:
                    nested.setattr(live, "Broker", fake)
                    await _arm()
        return httpx.Response(200, json=payload[req.url.path])

    def adapter(token, *, limits, budget, guard, shared, reservation, exits):
        assert guard is None and not shared and reservation is None
        return Broker(token, limits=limits, transport=httpx.MockTransport(respond))

    monkeypatch.setattr(live, "Broker", adapter)
    checking = live.check_key(OWNER, 1, 0, token=TOKEN, scope=scope)
    if case == "ok":
        assert (await checking)["matched"]
    elif case in ("stop", "arm"):
        with pytest.raises(store.Conflict):
            await checking
    else:
        with pytest.raises(BrokerError) as exc:
            await checking
        assert TOKEN not in str(exc.value)
    assert calls == (list(payload) if case in ("ok", "stop", "arm") else ["/v1/platform-details"])
    assert not fake.writes and bool(await _secret(db)) == (case == "arm")


@pytest.mark.parametrize("reason", ["real", "expired", "missing", "halt", "active", "review", "paper"])
async def test_demo_check_denies_before_opening_broker(linked, monkeypatch, reason):
    db, _, _, _ = linked
    key = live.PREFIX+"EXECUTION_ACCOUNTS"
    config = json.loads(os.environ[key])
    grant = config["1"]
    grant["firm_clearance"]["actions"] = "tighten_stops"
    monkeypatch.setenv(key, json.dumps(config))
    state = await live.read(OWNER, 1)
    scope, revision = state["key_check_scope"], 0
    if reason in ("active", "review"):
        revision = (await _arm())["revision"]
        if reason == "review":
            async with db.begin() as conn:
                await conn.execute(text("UPDATE guardian_pro_live SET status='review', secret=NULL"))
    elif reason == "paper":
        async with db.begin() as conn:
            await conn.execute(text("""INSERT INTO guardian_pro_paper
                (user_id,connection_id,revision,generation,setup_version,checked_at,status,rules,reason,events)
                VALUES (:u,1,1,1,0,now(),'watching','{}','fixture','[]')"""), {"u": OWNER})
    elif reason == "real":
        async with db.begin() as conn:
            await conn.execute(text("UPDATE mtapi_connections SET account_type='REAL'"))
        grant["account_type"] = grant["firm_clearance"]["account_type"] = "REAL"
        monkeypatch.setenv(key, json.dumps(config))
        assert "key_check_scope" not in await live.read(OWNER, 1)
    elif reason == "expired":
        grant["expires_at"] = "2001-01-01T00:00:00+00:00"
        monkeypatch.setenv(key, json.dumps(config))
    elif reason == "missing":
        monkeypatch.delenv(key)
    else:
        monkeypatch.setenv(live.PREFIX+"HALT", "true")
    monkeypatch.setattr(live, "Broker", lambda *a, **kw: pytest.fail("unexpected broker request"))
    with pytest.raises(Halt if reason in ("expired", "missing", "halt") else store.Conflict):
        await live.check_key(OWNER, 1, revision, token=TOKEN, scope=scope)


async def test_unconditional_adapter_refuses_stop_watch_before_arming(linked, monkeypatch):
    db, _, fake, _ = linked
    monkeypatch.setattr(fake, "supports_atomic_stop", staticmethod(lambda: False))
    with pytest.raises(Halt, match="manual stop change"):
        await _arm()
    assert not fake.writes and await _secret(db) is None


async def test_lost_stop_capability_disarms_before_dispatch(linked, monkeypatch):
    db, _, fake, _ = linked
    await _arm()
    monkeypatch.setattr(fake, "supports_atomic_stop", staticmethod(lambda: False))
    await _move(db, fake)
    await live.sweep()
    assert not fake.writes and await _secret(db) is None
    assert (await live.read(OWNER, 1))["status"] == "stopped"


async def test_stop_pressure_waits_then_halts_before_even_identity_reads(linked, monkeypatch):
    db, _, fake, _ = linked
    await _arm()
    await _move(db, fake)
    budget = live.ratelimit.AccountRateBudget()
    for _ in range(11):
        budget.reserve("/v1/positions")
    monkeypatch.setattr(live.ratelimit, "budget_for", lambda _: budget)
    monkeypatch.setattr(live, "_broker", lambda *a, **kw: pytest.fail("broker contacted"))
    await live.sweep()
    # No room is not evidence of a problem. The broker's stop stays, and nothing is sent or recorded.
    state = await live.read(OWNER, 1)
    assert state["status"] == "active" and not state["pending_confirmation"]
    assert [r.event_kind for r in await _history(db)] == ["owner_consent"]
    async with db.begin() as conn:
        memory = await conn.scalar(text("SELECT memory FROM guardian_pro_live"))
        assert memory["deferred"] and next(iter(memory["state"]["book"].values()))["stop"] == "90"
        await conn.execute(text("""UPDATE guardian_pro_live SET memory=jsonb_set(memory,'{deferred}',
            to_jsonb((now()-interval '91 seconds')::text))"""))
    await _move(db, fake)
    await live.sweep()
    state = await live.read(OWNER, 1)
    assert state["status"] == "stopped" and "crowd out monitoring" in state["reason"]
    assert not fake.writes and await _secret(db) is None
    assert len(budget._calls["*"]) == 11


async def test_unavailable_stop_only_watch_is_not_advertised(linked, monkeypatch):
    db, _, fake, _ = linked
    key = live.PREFIX + "EXECUTION_ACCOUNTS"
    config = json.loads(os.environ[key])
    config["1"]["firm_clearance"]["actions"] = "tighten_stops"
    monkeypatch.setenv(key, json.dumps(config))
    monkeypatch.setattr(fake, "supports_atomic_stop", staticmethod(lambda: False))
    view = await live.read(OWNER, 1)
    assert not view["eligible"] and "review" not in view
    assert "manual stop change" in view["reason"]
    assert view["key_check_scope"] and not fake.writes
    assert await _secret(db) is None

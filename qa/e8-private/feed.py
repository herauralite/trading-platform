"""One Telegram owner, one flat trial, one short observation. No order client."""
import asyncio
import base64
from decimal import Decimal
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
from sqlalchemy import text

from app.core.database import engine as db
from app.services import guardian_alerts
from app.services.account_setup.store import SetupStore
from app.services.account_workspace_prefs.store import WorkspacePrefsStore
from app.services.guardian_pro import entry_e8 as gate, entry_guard
from app.services.matchtrader_api import client, crypto, engine, progress
from app.services.matchtrader_api.store import SqlStore, plausible_creation_ms

USER = "88002"  # disposable surrogate, never a Telegram recipient
HOST = "mtr.e8markets.com"
PATHS = frozenset("/v1/" + x for x in ("platform-details", "account", "account-summary",
                  "positions", "pending-orders", "closed-positions", "ledgers"))
sql = SqlStore(lambda: db)


def check(ok):
    if not ok:
        raise ValueError("unverified")


class ReadOnly(httpx.AsyncHTTPTransport):
    async def handle_async_request(self, request):
        u = request.url
        check(request.method == "GET" and u.scheme == "https" and u.host == "trader-api.match-trader.com"
              and u.port in (None, 443) and u.path in PATHS and not u.userinfo)
        return await super().handle_async_request(request)


def reader(token, budget=None):
    return client.MatchTraderApiClient(token, budget=budget, transport=ReadOnly(trust_env=False))


# Never use request URLs, response data, provider problem types or exception
# messages as diagnostics. Only these local names reach logs or the owner.
IDENTITY_STEPS = frozenset({
    "window", "client", "platform", "platform_url", "broker", "account",
    "login", "account_type", "currency", "creation_missing", "creation_before_day",
    "creation_after_observation", "creation_invalid", "assignment", "cap",
})


def identity_failure(step, error):
    if step not in IDENTITY_STEPS:
        return "unknown"
    # The shared client suppresses the HTTP exception chain and supplies a
    # local exception class name only on transport failures without a status.
    if isinstance(error, TimeoutError) or (
        isinstance(error, client.TransientError) and error.status is None and
        error.problem_type in {"TimeoutException", "ConnectTimeout", "ReadTimeout", "WriteTimeout", "PoolTimeout"}
    ):
        return step + "_timeout"
    if step in ("platform", "account"):
        for kind, label in (
            (client.Unauthorized, "unauthorized"),
            (client.Forbidden, "forbidden"),
            (client.RateLimited, "rate_limited"),
            (client.ContractError, "invalid_response"),
            (client.RequestRejected, "request_rejected"),
            (client.TransientError, "provider_error" if getattr(error, "status", None) else "transport"),
        ):
            if isinstance(error, kind):
                return step + "_" + label
        return step + "_unavailable"
    return step


def clock():
    reset = datetime.fromisoformat(os.environ["QA_RESET"])
    observed = datetime.fromisoformat(os.environ["QA_OBSERVED"])
    now = datetime.now(timezone.utc)
    start = reset - timedelta(days=1)
    check(start <= observed <= now < reset and time.time() < int(os.environ["QA_UNTIL"]))
    return start, observed, reset


def verify_assignment(raw, start, observed, reset, size, created_ms):
    """Operator evidence from E8X, never from the browser request or the API key.

    Bracket the assignment with the last verified absence and the first
    confirmed appearance. Neither timestamp replaces broker creation.
    """
    proof = json.loads(raw)
    expected = dict(account=os.environ["QA_ACCOUNT"], owner=os.environ["QA_OWNER"],
                    observed=observed.isoformat(), reset=reset.isoformat(),
                    initial=size, entry=size, peak=size,
                    daily_floor=size*96//100, dynamic_floor=size*94//100)
    if type(proof) is dict and "verify_late_credit" in proof:
        expected["verify_late_credit"] = True
    check(type(proof) is dict and set(proof) == set(expected) | {"absent_at", "assigned_by"})
    for field, value in expected.items():
        check(type(proof[field]) is type(value) and proof[field] == value)
    absent, assigned = (datetime.fromisoformat(proof[k]) for k in ("absent_at", "assigned_by"))
    check(all(t.utcoffset() == timedelta(0) for t in (start, observed, reset, absent, assigned)))
    check(start <= absent < assigned <= observed < reset)
    check(created_ms <= assigned.timestamp()*1000)
    if proof.get("verify_late_credit"):
        check(assigned - absent <= timedelta(minutes=5))
        return absent, assigned


async def verify_history(conn, created_ms, observed, size, *, assignment=None, login=None):
    """Return a stop reason, the standard path (None), or a pinned QA-only deposit."""
    if not await gate.complete_trial_history(conn, 1, created_ms):
        return "history_incomplete"
    rows = (await conn.execute(text("""
        SELECT external_id, entry_type, amount, entry_time, revision, previous_raw IS NULL AS original
        FROM mtapi_ledgers WHERE connection_id=1 LIMIT 2
    """))).mappings().all()
    created = datetime.fromtimestamp(created_ms / 1000, timezone.utc)
    amount = Decimal(size) / 100
    if len(rows) != 1:
        return "opening_credit"
    row = rows[0]
    credit = row["entry_time"]
    if not (row["external_id"].strip() and row["entry_type"] == "DEPOSIT" and row["amount"] == amount
            and row["revision"] == 1 and row["original"] and created <= credit <= observed):
        return "opening_credit"
    if credit <= created + progress.FUNDING_WINDOW:
        return None
    if not assignment or not login:
        return "late_credit"
    absent, assigned = assignment
    if not absent < credit <= assigned:
        return "credit_outside_assignment"
    return gate.TrialCredit(USER, 1, login, created, absent, assigned, observed,
                            amount, row["external_id"], credit)


async def start():
    logging.disable(logging.CRITICAL)
    check(os.environ["QA_DB"].startswith("postgresql://guardianqa:") and db.url.host == "127.0.0.1"
          and db.url.database == "guardian_test" and db.url.port == 55432)
    clock()
    for name in ("ACCOUNT_SETUP_ENABLED", "MT_API_ENABLED", "MT_API_WORKER_ENABLED", "GUARDIAN_PRO_PAPER_ENABLED"):
        os.environ["TALITRADE_" + name] = "true"
    os.environ["TALITRADE_DISCIPLINE"] = USER
    for store in (sql, SetupStore(lambda: db), WorkspacePrefsStore(lambda: db)):
        await store.ensure_schema()
    async with db.begin() as conn:
        await guardian_alerts.setup(conn)
        await conn.execute(text("""INSERT INTO telegram_guardian_pilot(user_id,enabled_since,fast_since,last_command)
            VALUES (:user,now(),now(),1)"""), {"user": USER})


class Observation:
    def __init__(self):
        self.stage = "ready"
        self.identity_step = "window"
        self.reason = None
        self.prior_creation = None
        self.assignment = self.login = self.trial_credit = None
        self.samples = self.lookups = 0
        self.until = 0
        self.task = None
        self.lock = asyncio.Lock()
        self.paired = False

    def valid(self):
        clock()
        check(self.stage == "flat" and time.monotonic() < self.until)

    async def retire(self, reason):
        self.stage = reason
        self.assignment = self.login = self.trial_credit = None
        os.environ.pop(crypto.KEYS_ENV, None)
        os.environ.pop(gate.FLAG, None)
        async with db.begin() as conn:
            await conn.execute(text("DELETE FROM mtapi_credentials"))
            if await conn.scalar(text("SELECT to_regclass('guardian_protection_rules') IS NOT NULL")):
                await conn.execute(text("DELETE FROM guardian_protection_rules"))
        print("GUARDIAN_QA ended", reason, self.samples, self.lookups, self.reason or "-", flush=True)

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        await db.dispose()

    async def connect(self, token, cap):
        check(self.stage == "ready")
        self.stage = "identity"
        self.until = time.monotonic() + 120
        self.task = asyncio.create_task(self.run(token, cap))

    async def verify_identity(self, token, cap):
        start, observed, reset = clock()
        self.identity_step = "client"
        async with reader(token) as api:
            self.identity_step = "platform"
            platform = await api.platform_details()
            self.identity_step = "platform_url"
            url = urlsplit(platform.platformUrl or "")
            check(url.scheme == "https" and url.netloc == HOST)
            self.identity_step = "broker"
            check(re.fullmatch("e8[ -]?markets", (platform.brokerName or "").strip(), re.I))
            self.identity_step = "account"
            profile = await api.account()
        self.identity_step = "login"
        login = profile.login
        digest = hashlib.sha256((os.environ["QA_SALT"] + ":e8:" + login).encode()).hexdigest()
        check(hmac.compare_digest(digest, os.environ["QA_ACCOUNT"]))
        self.identity_step = "account_type"
        check(profile.accountType == "DEMO")
        self.identity_step = "currency"
        check(profile.currency == "USD")
        self.identity_step = "creation_missing"
        check(profile.createTime)
        self.identity_step = "creation_invalid"
        check(plausible_creation_ms(profile.createTime) is not None)
        self.identity_step = "creation_after_observation"
        check(profile.createTime <= observed.timestamp()*1000)
        self.identity_step = "cap"
        size = int(os.environ["QA_SIZE"])
        check(type(cap) is int and 0 < cap < size <= 10**10 and size % 100 == 0)
        prior = profile.createTime < start.timestamp()*1000
        proof = os.getenv("QA_ASSIGNMENT")
        if prior and not proof:
            self.identity_step = "creation_before_day"
            check(False)
        if proof:
            self.identity_step = "assignment"
            self.assignment = verify_assignment(proof, start, observed, reset, size, profile.createTime)
            self.login = login
        self.prior_creation = profile.createTime if prior else None
        return start, observed, reset, platform, profile, size

    async def link(self, token, cap):
        start, observed, reset, platform, profile, size = await self.verify_identity(token, cap)
        login = profile.login
        self.stage = "setup"
        os.environ[gate.FLAG] = json.dumps(dict(connection=1, login=login, start=start.isoformat(),
            observed=observed.isoformat(), reset=reset.isoformat(), initial=size, entry=size, peak=size,
            daily_floor=size*96//100, dynamic_floor=size*94//100))
        check(gate.offered(USER, 1))
        await gate.store.ensure_schema()
        os.environ[crypto.ACTIVE_ENV] = "v1"
        os.environ[crypto.KEYS_ENV] = json.dumps({"v1": base64.b64encode(secrets.token_bytes(32)).decode()})
        identity = dict(platform_host=HOST, external_login=login, broker_name=platform.brokerName,
                        platform_url="https://" + HOST, account_currency="USD", account_type="DEMO",
                        account_created_ms=profile.createTime)
        def encrypt(cid):
            check(cid == 1)
            return crypto.encrypt_token(token, crypto.build_associated_data(
                user_id=USER, connection_id=cid, platform_host=HOST, external_login=login))
        backfill = ((self.prior_creation - 1, int(observed.timestamp()*1000) + 1)
                    if self.prior_creation is not None else None)
        await sql.create_connection(user_id=USER, identity=identity, backfill_range=backfill, capabilities=dict(
            pending_orders=True, closed_positions=True, ledgers=True), status="active", status_detail=None,
            linked_external_account_id=None, token_hint="QA", encrypt=encrypt, key_version=crypto.key_version_of)
        setup = dict(status="saved", type="trial", size=dict(currency="USD", amount=str(size//100)),
                     trial=dict(target="6", daily="4", overall="6"))
        async with db.begin() as conn:
            await conn.execute(text("""INSERT INTO account_setup_profiles
                (user_id,provider,platform_host,external_login,version,data)
                VALUES (:user,'matchtrader_api',:host,:login,1,CAST(:data AS jsonb))"""),
                dict(user=USER, host=HOST, login=login, data=json.dumps(setup)))

    async def sample(self, cap):
        _, observed, _ = clock()
        full = self.samples % 3 == 0
        result = await engine.sync_connection(sql, 1, schedule=True, history=full, client_factory=reader)
        check(result.get("positions") == "ok" and all(v == "ok" for v in result.values()))
        if full:
            check({"summary","pending_orders","closed_positions","ledgers"} <= result.keys())
        async with db.connect() as conn:
            if full and self.prior_creation is not None:
                result = await verify_history(conn, self.prior_creation, observed, int(os.environ["QA_SIZE"]),
                                              assignment=self.assignment, login=self.login)
                if isinstance(result, str):
                    self.reason = result
                elif self.samples and result != self.trial_credit:
                    self.reason = "opening_credit"
                else:
                    self.trial_credit = result
                check(self.reason is None)
            check(await conn.scalar(text("""SELECT balance * 100 = :size AND equity = balance
                AND NOT EXISTS (SELECT 1 FROM mtapi_positions)
                AND NOT EXISTS (SELECT 1 FROM mtapi_pending_orders)
                AND NOT EXISTS (SELECT 1 FROM mtapi_closed_positions)
                FROM mtapi_account_summary WHERE connection_id=1"""), {"size": int(os.environ["QA_SIZE"])}))
        change = SimpleNamespace(cap_cents=cap, revision=0) if not self.samples else None
        result = await entry_guard.access(USER, 1, change=change, proof=self.trial_credit)
        check(result["state"] == "clear" and result["cap_cents"] == cap)
        self.samples += 1
        self.stage = "flat"

    async def run(self, token, cap):
        try:
            await asyncio.wait_for(self.link(token, cap), timeout=18)
            del token
            self.stage = "sync"
            while self.until - time.monotonic() > 8:
                stamp = time.monotonic()
                async with self.lock:
                    await asyncio.wait_for(self.sample(cap), timeout=8)
                if self.samples in (1, 5, 10):
                    print("GUARDIAN_QA flat observations", self.samples, flush=True)
                await asyncio.sleep(max(0, 8.5 - (time.monotonic() - stamp)))
            await self.retire("ended")
        except Exception as error:
            if self.stage == "identity":
                self.reason = identity_failure(self.identity_step, error)
            await self.retire("stopped_" + self.stage)

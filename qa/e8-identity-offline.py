"""Offline local regression checks. No server, database, credentials or external network."""
import asyncio
import hashlib
import io
import json
import os
import sys
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "qa/e8-private")]
if any((ROOT / folder / ".env").exists() for folder in ("backend", "backend/app")):
    raise RuntimeError("Use a clean QA workspace")
os.environ.update(DATABASE_URL="postgresql+asyncpg://test:test@127.0.0.1:55432/guardian_test",
                  SECRET_KEY="offline-only", QA_EXT="a"*32)
import feed
from fastapi.testclient import TestClient

# The container copies e8-private/ into the package named signed.
sys.modules["signed"] = type(sys)("signed")
sys.modules["signed"].feed = feed
import server

START = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=3)
OBSERVED = START + timedelta(hours=2)
CREATED = int((START + timedelta(minutes=30)).timestamp()*1000)
SENTINEL = "sensitive-provider-detail-do-not-echo"
ORIGIN = "https://synthetic-qa.up.railway.app"
PLATFORM = dict(brokerName="E8 Markets", platformUrl="https://mtr.e8markets.com/")
ACCOUNT = dict(login="12345", accountType="DEMO", currency="USD", createTime=CREATED)


class Identity(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "QA_SALT": "test", "QA_ACCOUNT": hashlib.sha256(b"test:e8:12345").hexdigest(),
            "QA_ASSIGNMENT": "", "QA_OWNER": "b"*64,
            "QA_SIZE": "5000000", "QA_UNTIL": str(int(time.time())+300),
            "QA_RESET": (START+timedelta(days=1)).isoformat(), "QA_OBSERVED": OBSERVED.isoformat()}))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network access")))
        self.database = self.enterContext(patch.object(feed, "db"))
        self.conn = self.database.begin.return_value.__aenter__.return_value
        self.conn.execute = AsyncMock()
        self.conn.scalar = AsyncMock(return_value=False)
        self.path = []
        self.platform, self.account = PLATFORM.copy(), ACCOUNT.copy()
        self.failure = None

        async def transport(_, request):
            self.path.append(request.url.path)
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.url.host, "trader-api.match-trader.com")
            if self.failure and self.failure[0] == request.url.path:
                status = self.failure[1]
                if isinstance(status, Exception):
                    raise status
                return httpx.Response(status, json={"type":SENTINEL, "detail":SENTINEL})
            body = {"/v1/platform-details": self.platform, "/v1/account": self.account}[request.url.path]
            return httpx.Response(200, json=body)
        self.enterContext(patch.object(httpx.AsyncHTTPTransport, "handle_async_request", transport))

    async def stop(self, expected, requests=2):
        self.path.clear()
        app = server.build(ORIGIN[8:], "123456789", "a"*64, "b"*64)
        obs = app.state.observation
        self.conn.execute.reset_mock()
        output = io.StringIO()
        with redirect_stdout(output):
            await obs.connect(SENTINEL, 10000)
            await obs.task
        self.assertEqual(obs.stage, "stopped_identity")
        self.assertEqual(obs.reason, expected)
        self.assertEqual(self.path, ["/v1/platform-details","/v1/account"][:requests])
        self.assertFalse(obs.paired)
        self.assertEqual((obs.samples, obs.lookups), (0, 0))
        self.assertIn("DELETE FROM mtapi_credentials", str(self.conn.execute.await_args.args[0]))
        self.assertNotIn(SENTINEL, output.getvalue())
        self.assertNotIn(ACCOUNT["login"], output.getvalue())
        self.assertIn("stopped_identity 0 0 " + expected, output.getvalue())
        with self.assertRaises(ValueError):
            await obs.connect(SENTINEL, 10000)
        with self.assertRaises(ValueError):
            obs.valid()
        return app

    async def test_accepted_boundaries(self):
        for when in (int(START.timestamp()*1000), CREATED, int(OBSERVED.timestamp()*1000)):
            self.account.update(createTime=when, login=12345)
            result = await feed.Observation().verify_identity(SENTINEL, 10000)
            self.assertEqual(result[4].login, "12345")
            self.assertEqual(result[5], 5000000)
        self.database.begin.assert_not_called()

    async def test_platform_rejections(self):
        for url in (None, "https://MTR.E8MARKETS.COM/", "https://mtr.e8markets.com:443/",
                    "http://mtr.e8markets.com", "https://example.invalid", "https://[malformed"):
            self.platform["platformUrl"] = url
            await self.stop("platform_url", 1)
        self.platform.update(PLATFORM, brokerName=SENTINEL)
        await self.stop("broker", 1)

    async def test_profile_rejections(self):
        for field, value, code in (
            ("login", "92345", "login"), ("accountType", "REAL", "account_type"),
            ("accountType", None, "account_type"), ("currency", "EUR", "currency"),
            ("createTime", None, "creation_missing"), ("createTime", 0, "creation_missing"),
            ("createTime", int(START.timestamp()*1000)-1, "creation_before_day"),
            ("createTime", int(OBSERVED.timestamp()*1000)+1, "creation_after_observation"),
            ("createTime", SENTINEL, "account_invalid_response")):
            with self.subTest(field=field, code=code):
                self.account = {**ACCOUNT, field:value}
                await self.stop(code)

    def assignment(self):
        return dict(account=os.environ["QA_ACCOUNT"], owner=os.environ["QA_OWNER"],
                    absent_at=START.isoformat(), assigned_by=(START+timedelta(hours=1)).isoformat(),
                    observed=OBSERVED.isoformat(), reset=os.environ["QA_RESET"],
                    initial=5000000, entry=5000000, peak=5000000,
                    daily_floor=4800000, dynamic_floor=4700000)

    async def test_earlier_login_preserves_real_creation(self):
        os.environ["QA_ASSIGNMENT"] = json.dumps(self.assignment())
        for age in (1, 90000000, 7*86400000):
            created = int(START.timestamp()*1000) - age
            self.account["createTime"] = created
            obs = feed.Observation()
            result = await obs.verify_identity(SENTINEL, 10000)
            self.assertEqual(result[4].createTime, created)
            self.assertEqual(obs.prior_creation, created)
            self.assertEqual(obs.samples, 0)
            self.assertFalse(obs.paired)
        self.database.begin.assert_not_called()

    async def test_operator_evidence_must_match_entire_dashboard(self):
        self.account["createTime"] = int(START.timestamp()*1000)-10000
        proof = self.assignment()
        for field in proof:
            broken = proof.copy()
            del broken[field]
            os.environ["QA_ASSIGNMENT"] = json.dumps(broken)
            await self.stop("assignment")
        for change in (dict(owner="a"*64), dict(account="f"*64), dict(initial=5000000.0),
                       dict(peak=5000001), dict(entry=4999999), dict(daily_floor=4799999),
                       dict(dynamic_floor=4699999), dict(assigned_by=proof["absent_at"]),
                       dict(absent_at=(START-timedelta(seconds=1)).isoformat()),
                       dict(assigned_by=(OBSERVED+timedelta(seconds=1)).isoformat()),
                       dict(reset=START.isoformat()), dict(observed=START.isoformat()),
                       dict(absent_at=START.replace(tzinfo=None).isoformat()), dict(extra=True)):
            os.environ["QA_ASSIGNMENT"] = json.dumps({**proof, **change})
            await self.stop("assignment")
        os.environ["QA_ASSIGNMENT"] = SENTINEL
        await self.stop("assignment")

    async def test_assignment_cannot_override_bad_creation_or_identity(self):
        os.environ["QA_ASSIGNMENT"] = json.dumps(self.assignment())
        for change, error in ((dict(createTime=int(START.timestamp())), "creation_invalid"),
                              (dict(createTime=-5), "creation_invalid"),
                              (dict(createTime=None), "creation_missing"),
                              (dict(createTime=int(OBSERVED.timestamp()*1000)+1), "creation_after_observation"),
                              (dict(createTime=int(OBSERVED.timestamp()*1000)), "assignment"),
                              (dict(accountType="REAL"), "account_type"),
                              (dict(login="54321"), "login"), (dict(currency="EUR"), "currency")):
            self.account = {**ACCOUNT, **change}
            await self.stop(error)

    async def test_broker_http_and_transport(self):
        for step, path, count in (("platform", "/v1/platform-details", 1), ("account", "/v1/account", 2)):
            for status, code in ((401,"unauthorized"), (403,"forbidden"), (429,"rate_limited"),
                                 (302,"invalid_response"), (503,"provider_error"), (400,"request_rejected"),
                                 (httpx.ConnectError(SENTINEL),"transport"), (TimeoutError(SENTINEL),"timeout"),
                                 (httpx.ReadTimeout(SENTINEL),"timeout")):
                with self.subTest(step=step, code=code):
                    self.failure = (path, status)
                    await self.stop(step+"_"+code, count)

    async def test_expired_window_and_cap(self):
        with patch.dict(os.environ, QA_UNTIL="1"):
            await self.stop("window", 0)
        with patch.dict(os.environ, QA_SIZE="10000"):
            await self.stop("cap")

    async def test_owner_only_status(self):
        self.failure = ("/v1/account",403)
        app = await self.stop("account_forbidden")
        # No lifespan or real pool. Only simulate the session lookup below.
        app.state.pool = MagicMock()
        owner = "fixture-session"
        app.state.pool.fetchval = AsyncMock(side_effect=lambda query, key: key == server.digest(owner))
        c = TestClient(app, base_url=ORIGIN, headers={"x-forwarded-proto":"https", "origin":ORIGIN})
        self.assertEqual(c.get("/status").status_code,403)
        c.cookies.set(server.SESSION, owner)
        response = c.get("/status")
        self.assertEqual(response.headers["cache-control"],"no-store")
        self.assertEqual(response.json(), dict(stage="stopped_identity", samples=0, lookups=0,
                                               reason="account_forbidden"))
        self.assertEqual(c.post("/pair", json={}).status_code // 100, 5)
        self.assertEqual(c.get("/guardian-pro/entry/browser/state").status_code,403)
        c.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)

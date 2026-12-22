"""Offline signed-login test. The key and identities exist only in this process."""
import asyncio
import httpx
import json
import os
import re
import time
from types import SimpleNamespace
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt

from datetime import datetime, timezone, timedelta
from signed import server, feed
from app.services.matchtrader_api import schemas

now = datetime.now(timezone.utc)
start = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
# Exercise both the original same-day path and a login that predates even
# the sync engine's 48-hour reconciliation window.
case = os.environ["CHECK_CASE"]
assert case in ("same-expiry","same-exposure","prior-expiry","prior-exposure","prior-late")
older = case.startswith("prior-")
created = int((start.timestamp()+(-30*86400 if older else 600))*1000)
credit = int((start.timestamp()+600)*1000) + 1000 if case=="prior-late" else created+1000
os.environ.update(QA_OBSERVED=(now-timedelta(minutes=5)).isoformat(),
                  QA_RESET=(start+timedelta(days=1)).isoformat())

class Fake:
    exposed = False
    history_calls = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def platform_details(self):
        return schemas.PlatformDetails(brokerName="E8 Markets", platformUrl="https://mtr.e8markets.com/")

    async def account(self):
        return schemas.AccountProfile(login="12345", currency="USD", accountType="DEMO", createTime=created)

    async def account_summary(self):
        if older:
            await asyncio.sleep(.2)
        return schemas.AccountSummary(balance=50000, equity=50000, profit=0)

    async def positions(self):
        if self.exposed:
            return [schemas.OpenPosition(id="1",symbol="TEST",volume=1,openPrice=1,openTime=created+9000)]
        return []

    async def pending_orders(self):
        return []

    async def closed_positions(self, *args, **kw):
        if older:
            await asyncio.sleep(.12)
        return []

    async def ledgers(self, left, right, **kw):
        self.history_calls += 1
        if older:
            await asyncio.sleep(.15)
        if left <= credit <= right:
            return [schemas.LedgerEntry(id="1", amount=50000, type="DEPOSIT", timestamp=credit)]
        return []


HOST = "qa-guardian.up.railway.app"
ORIGIN = "https://" + HOST
SALT = "a"*64
CLIENT = "123456789"
UID = 200101
private = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def signed(nonce, **changes):
    now = int(time.time())
    claims = dict(aud=CLIENT, id=UID, sub="qa", iss=server.ISSUER, iat=now, exp=now+300, nonce=nonce)
    return jwt.encode({**claims, **changes}, private, algorithm="RS256", headers={"kid":"fake"})


async def transport_check():
    origin = "https://trader-api.match-trader.com"
    async with feed.ReadOnly(trust_env=False) as transport:
        with patch.object(httpx.AsyncHTTPTransport, "handle_async_request", return_value=None) as send:
            for method, url in [("POST", origin+"/v1/positions"), ("DELETE", origin+"/v1/positions"),
                                ("GET", "https://example.invalid/v1/positions"), ("GET", origin+"/v1/orders"),
                                ("GET", origin+":8443/v1/account"), ("GET", "http://trader-api.match-trader.com/v1/account")]:
                try:
                    await transport.handle_async_request(httpx.Request(method, url))
                except ValueError:
                    continue
                raise AssertionError("Unexpected transport permission")
            send.assert_not_called()
            for path in feed.PATHS:
                await transport.handle_async_request(httpx.Request("GET", origin+path))
            assert send.await_count == 7


async def cleanup_check(app):
    await asyncio.wait_for(asyncio.shield(app.state.observation.task), timeout=5)
    assert feed.crypto.KEYS_ENV not in os.environ and feed.gate.FLAG not in os.environ
    for table in ("mtapi_credentials", "guardian_e8_trial_rules"):
        assert await app.state.pool.fetchval("SELECT count(*) FROM " + table) == 0


async def check_prior_evidence():
    observed = datetime.fromisoformat(os.environ["QA_OBSERVED"])
    async with feed.db.connect() as conn:
        async def confirm(reason=None):
            assert await feed.verify_history(conn, created, observed, 5000000) == reason
        assert int((await conn.scalar(feed.text(
            "SELECT account_created_at FROM mtapi_connections WHERE id=1"))).timestamp()*1000) == created
        await confirm()
        txn = await conn.begin_nested()
        await conn.execute(feed.text("UPDATE mtapi_ledgers SET entry_time=to_timestamp(CAST(:created AS bigint)/1000.0) + interval '48 hours'"), {"created": created})
        await confirm()
        await conn.execute(feed.text("UPDATE mtapi_ledgers SET entry_time=entry_time + interval '1 millisecond'"))
        await confirm("late_credit")
        await txn.rollback()
        # Tamper only inside rolled-back savepoints in this disposable test.
        for op in ("UPDATE mtapi_ledgers SET amount=49999",
                   "UPDATE mtapi_ledgers SET entry_type='TRANSFER'",
                   "UPDATE mtapi_ledgers SET revision=2",
                   "UPDATE mtapi_ledgers SET entry_time=now()",
                   "DELETE FROM mtapi_ledgers",
                   "INSERT INTO mtapi_ledgers(connection_id,external_id,entry_type,amount,entry_time,raw)"
                   " VALUES(1,'other','DEPOSIT',1,now(),'{}')"):
            txn = await conn.begin_nested()
            await conn.execute(feed.text(op))
            await confirm("opening_credit")
            await txn.rollback()
        for resource in ("closed_positions", "ledgers"):
            # Reproduce the engine's overlapping halves and then remove one
            # interior millisecond. Neither the first nor last endpoint moves.
            txn = await conn.begin_nested()
            params = dict(resource=resource, mid=created+7*86400000)
            await conn.execute(feed.text("""INSERT INTO mtapi_history_intervals
                (connection_id,resource,range_from,range_to,kind,status)
                SELECT connection_id,resource,:mid,range_to,kind,status
                FROM mtapi_history_intervals WHERE kind='backfill' AND resource=:resource"""), params)
            await conn.execute(feed.text("""UPDATE mtapi_history_intervals
                SET range_to=CAST(:mid AS bigint)+1
                WHERE resource=:resource AND kind='backfill' AND range_from<:mid"""), params)
            await confirm()
            await conn.execute(feed.text("""UPDATE mtapi_history_intervals SET range_to=:mid
                WHERE resource=:resource AND kind='backfill' AND range_from<:mid"""), params)
            await confirm("history_incomplete")
            await txn.rollback()
            for edit in ("status='queued'", "status='gap'", "range_from=range_from+1",
                         "range_to=range_from+100"):
                txn = await conn.begin_nested()
                await conn.execute(feed.text("UPDATE mtapi_history_intervals SET " + edit +
                    " WHERE resource=:resource AND kind='backfill'"), dict(resource=resource))
                await confirm("history_incomplete")
                await txn.rollback()
        await confirm()


def run():
    asyncio.run(transport_check())
    assert os.environ["QA_DB"].startswith("postgresql://guardianqa:")
    assert os.environ["QA_ASSIGNMENT"] == "synthetic-pass-through"
    os.environ.update(QA_SALT=SALT, QA_ACCOUNT=server.digest(SALT+":e8:12345"),
                      QA_OWNER=server.digest(SALT+":"+str(UID)), QA_ASSIGNMENT="")
    if older:
        os.environ["QA_ASSIGNMENT"] = json.dumps(dict(
            account=os.environ["QA_ACCOUNT"], owner=os.environ["QA_OWNER"], absent_at=start.isoformat(),
            assigned_by=(start+timedelta(minutes=11)).isoformat(), observed=os.environ["QA_OBSERVED"],
            reset=os.environ["QA_RESET"], initial=5000000, entry=5000000, peak=5000000,
            daily_floor=4800000, dynamic_floor=4700000))
    fake = Fake()
    feed.reader = lambda *args: fake
    app = server.build(HOST,CLIENT,SALT,server.digest(SALT+":"+str(UID)))
    with patch.object(server.KEYS, "get_signing_key_from_jwt", return_value=SimpleNamespace(key=private.public_key())), \
         TestClient(app, base_url=ORIGIN, headers={"origin":ORIGIN,"x-forwarded-proto":"https"}) as c:
        assert c.get("/app").status_code == 403
        assert c.get("/",headers={"host":"other.test"}).status_code == 403
        assert c.post("/connect",json={"event":"one","cap":10000}).status_code == 403
        def challenge():
            res = c.get("/")
            assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
            assert "HttpOnly" in res.headers["set-cookie"] and "Secure" in res.headers["set-cookie"]
            return re.search('data-nonce="([^"]+)"',res.text)[1]
        def verify(token):
            return c.post("/verify",json={"id_token": token}).status_code
        for changes in (dict(id=UID+1),dict(aud="other"),dict(iss="other"),dict(exp=1),dict(iat=1)):
            assert verify(signed(challenge(),**changes)) == 403
        challenge()
        assert verify(signed("bad")) == 403
        token = signed(challenge())
        assert verify(token) == 200
        assert verify(token) == 403
        assert c.get("/app").status_code == 200
        assert c.post("/connect",headers={"origin":"https://other.test"},json={}).status_code == 403
        data = dict(key="synthetic-only-do-not-use", cap=10000, consent=True)
        for invalid in (dict(cap=0),dict(cap=True),dict(consent=False),dict(key="short")):
            assert c.post("/connect",json=dict(data, **invalid)).status_code == 403
        assert c.post("/connect",json=data).status_code == 200
        assert c.post("/connect",json=data).status_code != 200
        def wait(when):
            for _ in range(400):
                state = c.get("/status").json()
                if when(state):
                    return
                if state["stage"].startswith("stopped"):
                    break
                time.sleep(.1)
            raise AssertionError(state)
        if case=="prior-late":
            wait(lambda s:s["stage"]=="stopped_sync")
            assert c.get("/status").json()==dict(stage="stopped_sync", reason="late_credit", samples=0, lookups=0)
            assert c.post("/pair",json={}).status_code != 200
            c.portal.call(cleanup_check, app)
            return
        wait(lambda s:s["samples"] >= (4 if older else 2))
        if older:
            assert fake.history_calls >= 4
            c.portal.call(check_prior_evidence)
        pair = c.post("/pair",json={}).json()
        assert set(pair)=={"key","label"} and pair["label"]=="2345"
        assert c.post("/pair",json={}).status_code == 403
        path = "/guardian-pro/entry/browser/state"
        auth = {"Authorization":"Guardian "+pair["key"]}
        assert c.get(path).status_code == 403
        assert c.get(path,headers={"Authorization":"Guardian "+"a"*43}).status_code != 200
        result = c.get(path,headers=auth).json()
        assert result["state"] == "clear" and 0 < result["ttl"] <= 5 and len(result["binding"]) == 64
        if case.endswith("-expiry"):
            app.state.observation.until = time.monotonic()
            wait(lambda s:s["stage"] == "ended")
        else:
            fake.exposed = True
            wait(lambda s:s["stage"] == "stopped_flat")
        c.portal.call(cleanup_check, app)
        assert c.get(path,headers=auth).status_code != 200
        c.cookies.clear()
        assert c.get("/app").status_code == 403


if __name__ == "__main__":
    run()
    print("PRIVATE_GUARDIAN_SIGNIN_OK")

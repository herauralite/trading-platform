"""Offline signed-login test. The key and identities exist only in this process."""
import asyncio
import httpx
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
created = int((start.timestamp()+600)*1000)
os.environ.update(QA_OBSERVED=(now-timedelta(minutes=5)).isoformat(),
                  QA_RESET=(start+timedelta(days=1)).isoformat())

class Fake:
    exposed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def platform_details(self):
        return schemas.PlatformDetails(brokerName="E8 Markets", platformUrl="https://mtr.e8markets.com/")

    async def account(self):
        return schemas.AccountProfile(login="12345", currency="USD", accountType="DEMO", createTime=created)

    async def account_summary(self):
        return schemas.AccountSummary(balance=50000, equity=50000, profit=0)

    async def positions(self):
        if self.exposed:
            return [schemas.OpenPosition(id="1",symbol="TEST",volume=1,openPrice=1,openTime=created+9000)]
        return []

    async def pending_orders(self):
        return []

    async def closed_positions(self, *args, **kw):
        return []

    async def ledgers(self, left, right, **kw):
        if left <= created+1000 <= right:
            return [schemas.LedgerEntry(id="1", amount=50000, type="DEPOSIT", timestamp=created+1000)]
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


def run():
    asyncio.run(transport_check())
    assert os.environ["QA_DB"].startswith("postgresql://guardianqa:")
    os.environ.update(QA_SALT=SALT, QA_ACCOUNT=server.digest(SALT+":e8:12345"))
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
            for _ in range(150):
                state = c.get("/status").json()
                if when(state):
                    return
                if state["stage"].startswith("stopped"):
                    break
                time.sleep(.1)
            raise AssertionError(state)
        wait(lambda s:s["samples"] >= 2)
        pair = c.post("/pair",json={}).json()
        assert set(pair)=={"key","label"} and pair["label"]=="2345"
        assert c.post("/pair",json={}).status_code == 403
        path = "/guardian-pro/entry/browser/state"
        auth = {"Authorization":"Guardian "+pair["key"]}
        assert c.get(path).status_code == 403
        assert c.get(path,headers={"Authorization":"Guardian "+"a"*43}).status_code != 200
        result = c.get(path,headers=auth).json()
        assert result["state"] == "clear" and 0 < result["ttl"] <= 5 and len(result["binding"]) == 64
        if os.environ.get("CHECK_EXPIRY"):
            app.state.observation.until = time.monotonic()
            wait(lambda s:s["stage"] == "ended")
        else:
            fake.exposed = True
            wait(lambda s:s["stage"] == "stopped_flat")
        c.portal.call(cleanup_check, app)
        assert c.get(path,headers=auth).status_code != 200
        c.cookies.clear()
        assert c.get("/app").status_code == 403
    print("PRIVATE_GUARDIAN_SIGNIN_OK")


if __name__ == "__main__":
    run()

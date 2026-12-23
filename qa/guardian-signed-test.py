"""Offline signed-login test. The key and identities exist only in this process."""
import os
import re
import time
from types import SimpleNamespace
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt

import server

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


def run():
    assert os.environ["QA_DB"].startswith("postgresql://guardianqa:")
    app = server.build(HOST,CLIENT,SALT,server.digest(SALT+":"+str(UID)))
    with patch.object(server.KEYS, "get_signing_key_from_jwt", return_value=SimpleNamespace(key=private.public_key())), \
         TestClient(app, base_url=ORIGIN, headers={"origin":ORIGIN,"x-forwarded-proto":"https"}) as c:
        assert c.get("/app").status_code == 403
        assert c.get("/",headers={"host":"other.test"}).status_code == 403
        assert c.post("/exercise",json={"event":"one","cap":10000}).status_code == 403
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
        assert c.post("/exercise",headers={"origin":"https://other.test"},json={}).status_code == 403
        for event, state in zip(("ready","one","two","cap"),("clear","cooldown","two_losses","daily_cap")):
            assert c.post("/exercise",json={"cap":10000,"event":event}).json()["state"] == state
        assert c.post("/exercise",json={"cap":500,"event":"one"}).json()["state"] == "daily_cap"
        assert c.post("/exercise",json={"cap":0,"event":"one"}).status_code == 403
        assert c.post("/exercise",json={"cap":True,"event":"one"}).status_code == 403
        c.cookies.clear()
        assert c.get("/app").status_code == 403
        print("PRIVATE_GUARDIAN_SIGNIN_OK")


if __name__ == "__main__":
    run()

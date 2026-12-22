"""One owner. Read-only E8 trial pairing on a disposable database."""
from contextlib import asynccontextmanager
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import time

import asyncpg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
import jwt
from starlette.concurrency import run_in_threadpool

from app.services.guardian_pro import entry_guard as guard
from signed import feed

ISSUER = "https://oauth.telegram.org"
KEYS = jwt.PyJWKClient(ISSUER + "/.well-known/jwks.json", timeout=5)
ROOT = Path(__file__).parent
SESSION = "__Host-guardian"
CHALLENGE = "__Host-check"


def require(test):
    if not test:
        raise HTTPException(403)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def validate(token, client, nonce, salt, owner):
    require(jwt.get_unverified_header(token).get("alg") == "RS256")
    key = KEYS.get_signing_key_from_jwt(token)
    data = jwt.decode(token, key.key, algorithms=["RS256"], audience=client, issuer=ISSUER,
                      options={"strict_aud": True, "require": ["exp", "iat", "iss", "sub", "aud", "nonce", "id"]})
    require(0 <= time.time() - data["iat"] < 180 and data["nonce"] == nonce)
    uid = str(data["id"])
    require(re.fullmatch("[1-9][0-9]{1,18}", uid) and hmac.compare_digest(digest(salt + ":" + uid), owner))


@asynccontextmanager
async def lifespan(app):
    app.state.pool = await asyncpg.create_pool(dsn=os.environ["QA_DB"], ssl="verify-full",
                                               min_size=1, max_size=3, command_timeout=4)
    async with app.state.pool.acquire() as db:
        await db.execute("""CREATE TABLE access_check
            (key text PRIMARY KEY,kind text NOT NULL,expiry timestamptz NOT NULL,cap integer)""")
    await feed.start()
    print("GUARDIAN_QA private sign-in ready", flush=True)
    try:
        yield
    finally:
        await app.state.observation.close()
        await app.state.pool.close()


def build(host, client, salt, owner):
    require(re.fullmatch(r"[a-z0-9-]+\.up\.railway\.app", host))
    require(re.fullmatch("[1-9][0-9]{4,15}", client))
    require(all(re.fullmatch("[a-f0-9]{64}", x) for x in (salt, owner)))
    origin = "https://" + host
    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.router.redirect_slashes = False
    observation = app.state.observation = feed.Observation()
    extension = os.environ["QA_EXT"]
    require(re.fullmatch("[a-p]{32}", extension))
    remaining = 1600

    @app.middleware("http")
    async def protect(req, call_next):
        nonlocal remaining
        remaining -= 1
        if (remaining < 0 or time.time() >= int(os.environ["QA_UNTIL"]) or req.headers.get("host") != host or req.url.query or
                req.headers.get("x-forwarded-proto") != "https" or
                (req.method == "POST" and (req.headers.get("origin") != origin or
                 req.headers.get("content-type") != "application/json" or
                 not re.fullmatch("[1-9][0-9]{0,3}", req.headers.get("content-length", ""))))):
            return Response(status_code=403)
        try:
            res = await call_next(req)
        except Exception:
            res = Response(status_code=503)
        res.headers.update({"Cache-Control":"no-store", "Referrer-Policy":"no-referrer",
            "X-Content-Type-Options":"nosniff", "X-Frame-Options":"DENY",
            "Cross-Origin-Opener-Policy":"same-origin-allow-popups",
            "Content-Security-Policy":"default-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'none'; style-src 'self' 'unsafe-inline'; script-src 'self' https://oauth.telegram.org; "
            "img-src 'self' data:; connect-src 'self' https://oauth.telegram.org; frame-src https://oauth.telegram.org"})
        if req.url.path != "/":
            res.headers["Content-Security-Policy"] = ("default-src 'none'; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'none'; style-src 'unsafe-inline'; script-src 'self'; connect-src 'self'")
        return res

    @app.get("/")
    async def sign_in(req: Request):
        db = req.app.state.pool
        await db.execute("DELETE FROM access_check WHERE expiry<=now()")
        if await db.fetchval("SELECT count(*) FROM access_check") >= 100:
            return Response(status_code=429)
        nonce = secrets.token_urlsafe(32)
        await db.execute("INSERT INTO access_check VALUES ($1,'nonce',now()+interval '5 minutes',NULL)", digest(nonce))
        html = (ROOT / "login.html").read_text().replace("CLIENT_ID", client).replace("NONCE_VALUE", nonce)
        res = HTMLResponse(html)
        res.set_cookie(CHALLENGE, nonce, secure=True, httponly=True, samesite="strict", max_age=300)
        return res

    @app.get("/check.js")
    async def script():
        return Response((ROOT / "check.js").read_text(), media_type="application/javascript")

    @app.post("/verify")
    async def verify(req: Request):
        db = req.app.state.pool
        nonce = req.cookies.get(CHALLENGE,"")
        require(re.fullmatch("[A-Za-z0-9_-]{43}", nonce))
        require(await db.fetchval("""DELETE FROM access_check WHERE key=$1 AND kind='nonce'
            AND expiry>now() RETURNING true""", digest(nonce)))
        try:
            payload = await req.json()
            require(set(payload)=={"id_token"} and isinstance(payload["id_token"],str))
            await run_in_threadpool(validate, payload["id_token"], client, nonce, salt, owner)
        except Exception:
            return Response(status_code=403)
        sid = secrets.token_urlsafe(32)
        await db.execute("INSERT INTO access_check VALUES ($1,'owner',now()+interval '15 minutes',NULL)", digest(sid))
        res = JSONResponse({"ok":True})
        res.delete_cookie(CHALLENGE, secure=True, httponly=True, samesite="strict")
        res.set_cookie(SESSION, sid, secure=True, httponly=True, samesite="strict", max_age=900)
        print("GUARDIAN_QA owner verified", flush=True)
        return res

    async def session(req):
        key = digest(req.cookies.get(SESSION,""))
        require(await req.app.state.pool.fetchval("""SELECT true FROM access_check WHERE key=$1
            AND kind='owner' AND expiry>now()""",key))
        return key

    @app.get("/app")
    async def view(req: Request):
        await session(req)
        return HTMLResponse((ROOT / "check.html").read_text().replace("EXTENSION_ID", extension))

    @app.post("/connect")
    async def connect(req: Request):
        await session(req)
        data = await req.json()
        require(isinstance(data, dict) and set(data) == {"consent", "key", "cap"}
                and data["consent"] is True and type(data["cap"]) is int
                and 0 < data["cap"] < int(os.environ["QA_SIZE"])
                and isinstance(data["key"], str) and re.fullmatch("[!-~]{16,4096}", data["key"]))
        await observation.connect(data.pop("key"), data["cap"])
        return {"ok": True}

    @app.get("/status")
    async def status(req: Request):
        await session(req)
        return dict(stage=observation.stage, samples=observation.samples,
                    lookups=observation.lookups, reason=observation.reason)

    @app.post("/pair")
    async def pair(req: Request):
        await session(req)
        async with observation.lock:
            observation.valid()
            require(not observation.paired and observation.samples >= 2)
            result = await guard.access(feed.USER, 1, pairing=True, trial_credit=observation.trial_credit)
            require(result["state"] == "clear")
            observation.paired = True
            return dict(key=result["pairing_key"], label=result["pairing_label"])

    @app.get("/guardian-pro/entry/browser/state")
    async def browser(req: Request):
        header = req.headers.get("authorization", "")
        require(observation.paired and re.fullmatch("Guardian [A-Za-z0-9_-]{43}", header))
        async with observation.lock:
            observation.valid()
            result = await guard.browser(header.split()[1], trial_credit=observation.trial_credit)
            observation.valid()
            if result["state"] == "clear":
                observation.lookups += 1
            return result

    return app


def create():
    return build(*(os.environ[k] for k in ("QA_HOST","QA_CLIENT","QA_SALT","QA_OWNER")))

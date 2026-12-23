"""CORS allowlist, security headers and authentication rate limits."""
import asyncio
import os
from uuid import uuid4

import httpx
import pytest
from starlette.requests import Request

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

from app.core import auth_rate_limit, http_security  # noqa: E402
from app.core.auth_rate_limit import Limiter, MemoryBackend, Policy, RateLimited  # noqa: E402
from app.main import app  # noqa: E402

EXT_A = "a" * 32
EXT_B = "abcdefghijklmnopabcdefghijklmnop"


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def run(coro):
    return asyncio.run(coro)


# ── CORS ──────────────────────────────────────────────────────────────────────

def test_unknown_extension_origin_gets_no_cors_grant():
    async def go():
        async with client() as http:
            res = await http.get("/health", headers={"Origin": "chrome-extension://" + EXT_B})
            assert res.status_code == 200
            assert "access-control-allow-origin" not in res.headers
            pre = await http.options("/auth/me", headers={"Origin": "chrome-extension://" + EXT_B,
                                                          "Access-Control-Request-Method": "GET",
                                                          "Access-Control-Request-Headers": "authorization"})
            assert pre.status_code == 400
            assert "access-control-allow-origin" not in pre.headers
    run(go())


def test_disallowed_web_origin_gets_no_cors_grant():
    async def go():
        async with client() as http:
            res = await http.get("/health", headers={"Origin": "https://evil.example"})
            assert "access-control-allow-origin" not in res.headers
    run(go())


def test_production_frontend_origin_keeps_credentialed_cors():
    async def go():
        async with client() as http:
            pre = await http.options("/auth/me", headers={"Origin": "https://www.talitrade.com",
                                                          "Access-Control-Request-Method": "GET",
                                                          "Access-Control-Request-Headers": "authorization,content-type"})
            assert pre.status_code == 200
            assert pre.headers["access-control-allow-origin"] == "https://www.talitrade.com"
            assert pre.headers["access-control-allow-credentials"] == "true"
    run(go())


def test_extension_origin_regex_only_matches_configured_ids():
    assert http_security.extension_origin_regex("") is None
    assert http_security.extension_origin_regex("not-an-id, ../../") is None
    import re
    rx = re.compile(http_security.extension_origin_regex(f"{EXT_A}, {EXT_A.upper()}"))
    assert rx.match("chrome-extension://" + EXT_A)
    assert not rx.match("chrome-extension://" + EXT_B)
    assert not rx.match("chrome-extension://" + EXT_A + ".evil")


# ── security headers ─────────────────────────────────────────────────────────

def test_security_headers_on_every_response():
    async def go():
        async with client() as http:
            for path in ("/health", "/does-not-exist", "/auth/me"):
                res = await http.get(path)
                assert res.headers["x-content-type-options"] == "nosniff"
                assert res.headers["x-frame-options"] == "DENY"
                assert "max-age=" in res.headers["strict-transport-security"]
                assert "frame-ancestors 'none'" in res.headers["content-security-policy"]
                # Never cacheable, including 401s and 404s, whatever the CDN in front is configured to do.
                assert res.headers["cache-control"] == "no-store, private"
    run(go())


def test_handler_cache_control_is_kept_and_not_duplicated():
    async def go():
        async with client() as http:
            res = await http.get("/demo/leaderboard")
            return res
    from app.core import database

    class _Result:
        def mappings(self):
            return self

        def all(self):
            return []

    class _Conn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def execute(self, *a, **k):
            return _Result()

    class _Engine:
        def connect(self):
            return _Conn()

    original = database.engine
    database.engine = _Engine()
    try:
        res = run(go())
    finally:
        database.engine = original
    assert res.status_code == 200
    assert res.headers.get_list("cache-control") == ["no-store, private"]


def test_api_documentation_stays_unpublished():
    async def go():
        async with client() as http:
            for path in ("/docs", "/redoc", "/openapi.json"):
                assert (await http.get(path)).status_code == 404
    run(go())


# ── rate limiting: unit ──────────────────────────────────────────────────────

class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def test_limit_allows_normal_use_then_429_then_recovers():
    clock = Clock(1_000_020.0)
    lim = Limiter(primary=MemoryBackend(), clock=clock)
    pol = Policy("t", limit=3, window_seconds=60)

    async def go():
        for _ in range(3):
            await lim.check(pol, "1.2.3.4")
        with pytest.raises(RateLimited) as err:
            await lim.check(pol, "1.2.3.4")
        assert err.value.status_code == 429
        assert 1 <= err.value.retry_after <= 60
        assert err.value.headers["Retry-After"] == str(err.value.retry_after)
        await lim.check(pol, "5.6.7.8")  # other callers are unaffected
        clock.t += err.value.retry_after  # next window: no lingering lockout
        await lim.check(pol, "1.2.3.4")
    run(go())


def test_store_failure_falls_back_to_per_process_limit_not_open():
    class Broken:
        async def hit(self, bucket, window_start):
            raise ConnectionError("db down")

    lim = Limiter(primary=Broken(), clock=Clock())
    pol = Policy("t", limit=2, window_seconds=60)

    async def go():
        await lim.check(pol, "k")
        await lim.check(pol, "k")
        with pytest.raises(RateLimited):
            await lim.check(pol, "k")
    run(go())


def _request(xff=None, peer="10.0.0.9", **extra):
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    headers += [(k.replace("_", "-").encode(), v.encode()) for k, v in extra.items()]
    return Request({"type": "http", "headers": headers, "client": (peer, 1234), "method": "GET", "path": "/"})


@pytest.fixture
def source(monkeypatch):
    monkeypatch.delenv(auth_rate_limit.TRUSTED_PROXY_HOPS_ENV, raising=False)
    monkeypatch.delenv(auth_rate_limit.CLIENT_IP_SOURCE_ENV, raising=False)
    return lambda value: monkeypatch.setenv(auth_rate_limit.CLIENT_IP_SOURCE_ENV, value)


def test_forwarded_for_mode_ignores_spoofed_left_entries(source, monkeypatch):
    source("forwarded-for")
    # The client prepends a fake address; the edge proxy appends the real one.
    assert auth_rate_limit.client_address(_request("6.6.6.6, 203.0.113.7")) == "203.0.113.7"
    assert auth_rate_limit.client_address(_request(None)) == "10.0.0.9"
    monkeypatch.setenv(auth_rate_limit.TRUSTED_PROXY_HOPS_ENV, "0")
    assert auth_rate_limit.client_address(_request("6.6.6.6, 203.0.113.7")) == "10.0.0.9"
    monkeypatch.setenv(auth_rate_limit.TRUSTED_PROXY_HOPS_ENV, "2")
    assert auth_rate_limit.client_address(_request("6.6.6.6, 203.0.113.7, 10.1.1.1")) == "203.0.113.7"
    # A malformed entry never becomes a bucket of its own.
    monkeypatch.setenv(auth_rate_limit.TRUSTED_PROXY_HOPS_ENV, "1")
    assert auth_rate_limit.client_address(_request("not-an-ip")) == "10.0.0.9"


def test_railway_mode_uses_the_edge_set_real_ip(source):
    # Direct to the Railway domain: X-Real-IP is the caller; a forged X-Forwarded-For is irrelevant.
    r = auth_rate_limit.resolve_client(_request("6.6.6.6", x_real_ip="203.0.113.7"))
    assert (r.key, r.source, r.via_cloudflare) == ("203.0.113.7", "x-real-ip", False)


def test_railway_mode_unwraps_cloudflare_only_from_cloudflare_peers(source):
    # Through Cloudflare: Railway sees a Cloudflare edge address; the visitor is CF-Connecting-IP.
    r = auth_rate_limit.resolve_client(_request(x_real_ip="162.158.10.20", cf_connecting_ip="198.51.100.4"))
    assert (r.key, r.source, r.via_cloudflare) == ("198.51.100.4", "cf-connecting-ip", True)
    # Bypassing Cloudflare with a forged CF-Connecting-IP does not pick the bucket.
    r = auth_rate_limit.resolve_client(_request(x_real_ip="203.0.113.7", cf_connecting_ip="198.51.100.4"))
    assert r.key == "203.0.113.7"
    # Cloudflare peer without the header (unexpected): stay on the edge address rather than fail open.
    r = auth_rate_limit.resolve_client(_request(x_real_ip="2606:4700::1"))
    assert r.via_cloudflare and r.source == "x-real-ip"


def test_distinct_networks_get_distinct_buckets_and_ipv6_is_grouped_per_64(source):
    keys = {auth_rate_limit.client_address(_request(x_real_ip="162.158.1.1", cf_connecting_ip=v))
            for v in ("198.51.100.4", "203.0.113.9", "2001:db8:1:2::5")}
    assert len(keys) == 3
    a = auth_rate_limit.client_address(_request(x_real_ip="162.158.1.1", cf_connecting_ip="2001:db8:1:2::5"))
    b = auth_rate_limit.client_address(_request(x_real_ip="162.158.1.1", cf_connecting_ip="2001:db8:1:2:ffff::9"))
    assert a == b == "2001:db8:1:2::/64"
    assert auth_rate_limit.client_address(_request(x_real_ip="::ffff:203.0.113.7")) == "203.0.113.7"
    assert auth_rate_limit.client_address(_request(x_real_ip="203.0.113.7:4431")) == "203.0.113.7"
    assert auth_rate_limit.client_address(_request(x_real_ip="[2001:db8::1]:443")) == "2001:db8::/64"


def test_railway_mode_falls_back_when_real_ip_missing_or_malformed(source):
    assert auth_rate_limit.client_address(_request("203.0.113.7")) == "203.0.113.7"
    assert auth_rate_limit.client_address(_request("203.0.113.7", x_real_ip="garbage")) == "203.0.113.7"
    assert auth_rate_limit.client_address(_request(None, x_real_ip="x" * 200)) == "10.0.0.9"


def test_peer_mode_and_unknown_mode(source):
    source("peer")
    assert auth_rate_limit.client_address(_request("203.0.113.7", x_real_ip="198.51.100.4")) == "10.0.0.9"
    source("bogus")
    assert auth_rate_limit.client_ip_source() == "railway"


def test_client_address_endpoint_reports_resolution_without_hop_addresses(source):
    async def go():
        async with client() as http:
            res = await http.get("/health/client-address",
                                 headers={"X-Real-IP": "162.158.3.3", "CF-Connecting-IP": "198.51.100.77",
                                          "X-Forwarded-For": "10.9.9.9, 162.158.3.3"})
            assert res.status_code == 200
            body = res.json()
            assert body["client_address"] == "198.51.100.77"
            assert body["source"] == "cf-connecting-ip" and body["via_cloudflare"] is True
            assert set(body) == {"client_address", "source", "via_cloudflare", "forwarding_headers", "forwarded_for_shape", "shared_edge_bucket"}
            assert body["forwarded_for_shape"] == ["private", "x-real-ip"]
            assert body["forwarding_headers"] == ["cf-connecting-ip", "x-forwarded-for", "x-real-ip"]
            assert "162.158.3.3" not in res.text and "10.9.9.9" not in res.text
            assert res.headers["cache-control"] == "no-store"
    run(go())


def test_client_address_endpoint_never_counts_against_or_reveals_limits(monkeypatch):
    async def must_not_be_called(*a, **k):
        raise AssertionError("the diagnostic endpoint must not touch limiter state")
    monkeypatch.setattr(auth_rate_limit.limiter, "check", must_not_be_called)

    async def go():
        async with client() as http:
            for _ in range(auth_rate_limit.AUTH_LOGIN.limit * 3):
                res = await http.get("/health/client-address", headers={"X-Real-IP": "203.0.113.70"})
                assert res.status_code == 200
            assert "hits" not in res.text and "retry" not in res.text.lower()
    run(go())


# ── rate limiting: endpoints ─────────────────────────────────────────────────

def test_telegram_login_is_rate_limited_per_client_address():
    body = {"id": 42, "auth_date": 1, "hash": "00"}

    async def go():
        async with client() as http:
            statuses = []
            for _ in range(auth_rate_limit.AUTH_LOGIN.limit + 1):
                res = await http.post("/auth/telegram", json=body, headers={"X-Forwarded-For": "198.51.100.1"})
                statuses.append(res.status_code)
            assert set(statuses[:-1]) == {401}  # invalid signature, but counted
            assert statuses[-1] == 429
            assert int(res.headers["retry-after"]) >= 1
            assert "Too many attempts" in res.json()["detail"]
            # Spoofing a different left-hand address does not reset the budget.
            res = await http.post("/auth/telegram", json=body, headers={"X-Forwarded-For": "1.1.1.1, 198.51.100.1"})
            assert res.status_code == 429
            # Another client is unaffected.
            res = await http.post("/auth/telegram", json=body, headers={"X-Forwarded-For": "198.51.100.2"})
            assert res.status_code == 401
            # Production shape: two traders behind the same Cloudflare edge keep separate budgets, and a
            # forged CF-Connecting-IP sent straight to the Railway domain cannot escape the caller's own.
            cf = {"X-Real-IP": "162.158.1.1", "X-Forwarded-For": "100.64.0.2"}
            for _ in range(auth_rate_limit.AUTH_LOGIN.limit):
                await http.post("/auth/telegram", json=body, headers={**cf, "CF-Connecting-IP": "203.0.113.50"})
            res = await http.post("/auth/telegram", json=body, headers={**cf, "CF-Connecting-IP": "203.0.113.50"})
            assert res.status_code == 429
            res = await http.post("/auth/telegram", json=body, headers={**cf, "CF-Connecting-IP": "203.0.113.51"})
            assert res.status_code == 401
            res = await http.post("/auth/telegram", json=body,
                                  headers={"X-Real-IP": "203.0.113.50", "CF-Connecting-IP": "203.0.113.99"})
            assert res.status_code == 429
    run(go())


def test_extension_token_minting_is_rate_limited_per_user(monkeypatch):
    from app.core import ingest_auth
    from app.core.auth_session import create_session_token

    async def mint(user_id):
        return {"token": "t", "expires_at": "2030-01-01T00:00:00Z"}
    monkeypatch.setattr(ingest_auth, "mint_extension_token", mint)
    headers = {"Authorization": "Bearer " + create_session_token("777")}

    async def go():
        async with client() as http:
            codes = [(await http.post("/auth/extension-token", headers=headers)).status_code
                     for _ in range(auth_rate_limit.EXTENSION_TOKEN.limit + 1)]
            assert codes[:-1] == [200] * auth_rate_limit.EXTENSION_TOKEN.limit and codes[-1] == 429
            other = {"Authorization": "Bearer " + create_session_token("778")}
            assert (await http.post("/auth/extension-token", headers=other)).status_code == 200
    run(go())


# ── rate limiting: shared PostgreSQL store (two instances, one budget) ───────

def test_postgres_store_enforces_one_budget_across_instances():
    url = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
    if "test" not in url.rsplit("/", 1)[-1]:
        pytest.skip("requires disposable PostgreSQL")
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    async def go():
        schema = "rl_test_" + uuid4().hex
        admin = create_async_engine(url)
        db = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
        async with admin.begin() as c:
            await c.execute(text(f"CREATE SCHEMA {schema}"))
        try:
            async with db.begin() as c:
                await c.execute(text(auth_rate_limit.SCHEMA))
            clock = Clock(2_000_010.0)
            pol = Policy("pg", limit=5, window_seconds=60)
            # Two "instances": separate limiters (and separate memory) over the same table.
            a = Limiter(primary=auth_rate_limit.PostgresBackend(db), clock=clock)
            b = Limiter(primary=auth_rate_limit.PostgresBackend(db), clock=clock)
            results = await asyncio.gather(*[(a if i % 2 else b).check(pol, "203.0.113.9") for i in range(8)],
                                           return_exceptions=True)
            limited = [r for r in results if isinstance(r, RateLimited)]
            assert len(limited) == 3, results
            clock.t += 60
            await a.check(pol, "203.0.113.9")  # new window
            async with db.connect() as c:
                buckets = (await c.execute(text("SELECT bucket FROM auth_rate_limits"))).scalars().all()
            assert buckets and all("203.0.113.9" not in bkt for bkt in buckets)  # addresses stored hashed
        finally:
            await db.dispose()
            async with admin.begin() as c:
                await c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
            await admin.dispose()
    run(go())


# ── authorization: demo scores are written only for the signed-in user ─────

class _FakeConn:
    def __init__(self, log):
        self.log = log

    async def execute(self, stmt, params=None):
        self.log.append((str(stmt), dict(params or {})))

        class R:
            rowcount = 1

            def mappings(self):
                class M:
                    def all(self):
                        return [{"telegram_username": "alice", "photo_url": None, "best_pnl": 12.0}]
                return M()
        return R()


class _FakeEngine:
    def __init__(self):
        self.log = []

    def begin(self):
        return self._ctx()

    connect = begin

    def _ctx(self):
        engine = self

        class Ctx:
            async def __aenter__(self):
                return _FakeConn(engine.log)

            async def __aexit__(self, *exc):
                return False
        return Ctx()


def test_demo_score_requires_session_and_ignores_client_user_id(monkeypatch):
    from app.core import database
    from app.core.auth_session import create_session_token
    fake = _FakeEngine()
    monkeypatch.setattr(database, "engine", fake)
    body = {"telegram_user_id": "999", "telegram_username": "@mallory", "photo_url": "javascript:alert(1)", "pnl": 50}

    async def go():
        async with client() as http:
            assert (await http.post("/demo/score", json=body)).status_code == 401
            assert not fake.log
            res = await http.post("/demo/score", json=body, headers={"Authorization": "Bearer " + create_session_token("123")})
            assert res.status_code == 200, res.text
            sql, params = fake.log[-1]
            assert params == {"uid": "123", "pnl": 50}  # nothing client-chosen besides the score
            assert "FROM users u" in sql and "mallory" not in str(params)
            bad = await http.post("/demo/score", json={**body, "pnl": 1e30},
                                  headers={"Authorization": "Bearer " + create_session_token("123")})
            assert bad.status_code == 422
            board = (await http.get("/demo/leaderboard")).json()["leaderboard"]
            # Containment: rank, score and isYou only. No Telegram id, username or photo leaves the endpoint.
            assert board and all(set(row) == {"rank", "best_pnl", "isYou"} for row in board)
            assert "telegram_username" not in fake.log[-1][0] and "photo_url" not in fake.log[-1][0]
    run(go())


def test_demo_score_sql_uses_stored_profile_on_postgres(monkeypatch):
    url = os.getenv("TALITRADE_TEST_DATABASE_URL", "")
    if "test" not in url.rsplit("/", 1)[-1]:
        pytest.skip("requires disposable PostgreSQL")
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from app.core import database
    from app.core.auth_session import create_session_token

    async def go():
        schema = "demo_test_" + uuid4().hex
        admin = create_async_engine(url)
        db = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
        async with admin.begin() as c:
            await c.execute(text(f"CREATE SCHEMA {schema}"))
        monkeypatch.setattr(database, "engine", db)
        try:
            async with db.begin() as c:
                await c.execute(text("CREATE TABLE users (telegram_user_id TEXT PRIMARY KEY, telegram_username TEXT,"
                                     " first_name TEXT, last_name TEXT, photo_url TEXT)"))
                await c.execute(text("CREATE TABLE demo_scores (telegram_user_id TEXT PRIMARY KEY, telegram_username"
                                     " TEXT NOT NULL, photo_url TEXT, best_pnl FLOAT NOT NULL DEFAULT 0,"
                                     " updated_at TIMESTAMPTZ DEFAULT NOW())"))
                await c.execute(text("INSERT INTO users VALUES ('123','alice','Alice',NULL,'https://t.me/a.jpg'),"
                                     " ('124',NULL,'Bob',NULL,'http://insecure/b.jpg')"))
            body = {"telegram_username": "victim", "photo_url": "https://evil/x.png"}
            async with client() as http:
                for uid, pnl in (("123", 50), ("123", 20), ("124", 70)):
                    res = await http.post("/demo/score", json={**body, "pnl": pnl},
                                          headers={"Authorization": "Bearer " + create_session_token(uid)})
                    assert res.status_code == 200, res.text
                res = await http.post("/demo/score", json={**body, "pnl": 1},
                                      headers={"Authorization": "Bearer " + create_session_token("999")})
                assert res.status_code == 404  # no stored profile, nothing written
                board = (await http.get("/demo/leaderboard")).json()["leaderboard"]
                mine = (await http.get("/demo/leaderboard", headers={"Authorization": "Bearer " + create_session_token("123")})).json()["leaderboard"]
            assert board == [
                {"rank": 1, "best_pnl": 70.0, "isYou": False},
                {"rank": 2, "best_pnl": 50.0, "isYou": False},
            ]
            assert [r["isYou"] for r in mine] == [False, True]
        finally:
            await db.dispose()
            async with admin.begin() as c:
                await c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
            await admin.dispose()
    run(go())


# ── HTTPS enforcement behind Cloudflare ──────────────────────────────────────

CF_EDGE = {"Host": "api.talitrade.com", "X-Real-IP": "162.158.10.20", "CF-Connecting-IP": "198.51.100.4"}


def test_plain_http_visitor_through_cloudflare_is_redirected_with_path_and_query():
    async def go():
        async with client() as http:
            res = await http.get("/auth/me?x=1&y=two", headers={**CF_EDGE, "CF-Visitor": '{"scheme":"http"}'})
            assert res.status_code == 308
            assert res.headers["location"] == "https://api.talitrade.com/auth/me?x=1&y=two"
            post = await http.post("/auth/telegram", json={}, headers={**CF_EDGE, "CF-Visitor": '{"scheme":"http"}'})
            assert post.status_code == 308   # method and body kept by the client on 308
            # Railway presents its own domain in Host and the public one in X-Forwarded-Host.
            res = await http.get("/health", headers={**CF_EDGE, "Host": "trading-platform-production-0614.up.railway.app",
                                                     "X-Forwarded-Host": "api.talitrade.com", "CF-Visitor": '{"scheme":"http"}'})
            assert res.status_code == 308 and res.headers["location"] == "https://api.talitrade.com/health"
    run(go())


def test_https_and_untrusted_or_foreign_requests_are_not_redirected():
    async def go():
        async with client() as http:
            # HTTPS visitor (SSE, extension, Telegram webhook all use HTTPS): untouched.
            assert (await http.get("/health", headers={**CF_EDGE, "CF-Visitor": '{"scheme":"https"}'})).status_code == 200
            # CF-Visitor from a peer that is not Cloudflare is not believed.
            res = await http.get("/health", headers={"Host": "api.talitrade.com", "X-Real-IP": "203.0.113.7",
                                                     "CF-Visitor": '{"scheme":"http"}'})
            assert res.status_code == 200
            # Unknown host: never used as a redirect target.
            res = await http.get("/health", headers={**CF_EDGE, "Host": "evil.example", "CF-Visitor": '{"scheme":"http"}'})
            assert res.status_code == 200
            # Malformed header: ignored.
            assert (await http.get("/health", headers={**CF_EDGE, "CF-Visitor": "{not json"})).status_code == 200
    run(go())


def test_behind_cloudflare_without_cf_connecting_ip_the_visitor_is_left_of_the_cloudflare_edge(source):
    """Production shape (2026-12-03): Railway sets X-Real-IP to the Cloudflare edge, drops CF-Connecting-IP,
    and the chain is "<visitor>, <Cloudflare edge>, <Railway edge (public DataPacket address)>"."""
    edge, railway = "172.68.27.186", "89.222.103.193"
    r = auth_rate_limit.resolve_client(_request(f"93.184.216.34, {edge}, {railway}", x_real_ip=edge))
    assert (r.key, r.source, r.via_cloudflare) == ("93.184.216.34", "x-forwarded-for", True)
    # The Railway edge (public, not Cloudflare) is never taken for the visitor.
    assert railway not in {auth_rate_limit.client_address(_request(f"45.33.32.156, {edge}, {railway}", x_real_ip=edge))}
    # Client-written entries are left of the one Cloudflare appended and are never reached.
    assert auth_rate_limit.client_address(_request(f"6.6.6.6, {edge}, 93.184.216.34, {edge}, {railway}", x_real_ip=edge)) == "93.184.216.34"
    # Two visitors behind the same Cloudflare edge get different buckets; IPv6 is grouped per /64.
    assert auth_rate_limit.client_address(_request(f"45.33.32.156, {edge}, {railway}", x_real_ip=edge)) == "45.33.32.156"
    v6edge = "2606:4700::1"
    assert auth_rate_limit.client_address(_request(f"2a00:1450:4001:81a::200e, {v6edge}, {railway}", x_real_ip=v6edge)) == "2a00:1450:4001:81a::/64"


def test_unexpected_chains_keep_the_cloudflare_edge_and_never_guess(source):
    edge, railway = "172.68.27.186", "89.222.103.193"
    for chain in (f"93.184.216.34, {railway}",          # edge missing from the chain
                  f"{edge}, {railway}",                  # nothing left of the edge
                  f"10.0.0.5, {edge}, {railway}",        # private address where the visitor should be
                  f"104.16.0.9, {edge}, {railway}",      # another Cloudflare address there
                  f"93.184.216.34, garbage, {edge}"):    # malformed chain
        r = auth_rate_limit.resolve_client(_request(chain, x_real_ip=edge))
        assert (r.key, r.source) == (edge, "x-real-ip"), chain


def test_chain_shape_reveals_no_addresses():
    import hashlib
    edge = "172.68.27.186"
    shape = auth_rate_limit.chain_shape(_request(f"93.184.216.34, 10.0.0.1, 104.16.0.9, {edge}, x", x_real_ip=edge))
    assert shape == [hashlib.sha256(b"93.184.216.34").hexdigest()[:8], "private", "cloudflare", "x-real-ip", "malformed"]


def test_xff_is_never_used_when_the_peer_is_not_cloudflare(source):
    # Direct to Railway with a forged chain: X-Real-IP (overwritten by Railway) wins.
    r = auth_rate_limit.resolve_client(_request("93.184.216.34", x_real_ip="99.88.73.192"))
    assert (r.key, r.source, r.via_cloudflare) == ("99.88.73.192", "x-real-ip", False)


SECRET = "s" * 40


def test_edge_header_visitor_needs_cloudflare_peer_and_the_secret(source, monkeypatch):
    monkeypatch.setenv(auth_rate_limit.EDGE_SECRET_ENV, SECRET)
    edge, railway = "172.68.27.186", "89.222.103.193"
    ok = {"x_real_ip": edge, "x_talitrade_visitor_ip": "93.184.216.34", "x_talitrade_edge_secret": SECRET}
    r = auth_rate_limit.resolve_client(_request(f"{edge}, {railway}", **ok))
    assert (r.key, r.source, r.via_cloudflare, r.shared) == ("93.184.216.34", "edge-header", True, False)
    # Wrong or missing secret: ignored (someone else's Cloudflare zone cannot set it).
    r = auth_rate_limit.resolve_client(_request(f"{edge}, {railway}", **{**ok, "x_talitrade_edge_secret": "nope"}))
    assert (r.key, r.shared) == (edge, True)
    # Direct to Railway with the right secret but no Cloudflare peer: X-Real-IP wins.
    r = auth_rate_limit.resolve_client(_request(railway, **{**ok, "x_real_ip": "99.88.73.192"}))
    assert r.key == "99.88.73.192"
    # A short secret is not accepted as configuration at all.
    monkeypatch.setenv(auth_rate_limit.EDGE_SECRET_ENV, "short")
    assert auth_rate_limit.resolve_client(_request(f"{edge}, {railway}", **{**ok, "x_talitrade_edge_secret": "short"})).key == edge


def test_only_shared_cloudflare_edge_buckets_get_the_larger_budget(source, monkeypatch):
    monkeypatch.delenv(auth_rate_limit.EDGE_SECRET_ENV, raising=False)
    body = {"id": 42, "auth_date": 1, "hash": "00"}
    shared = {"X-Real-IP": "172.68.27.186", "X-Forwarded-For": "172.68.27.186, 89.222.103.193"}
    direct = {"X-Real-IP": "93.184.216.34", "X-Forwarded-For": "93.184.216.34, 89.222.103.193"}

    async def go():
        async with client() as http:
            limit = auth_rate_limit.AUTH_LOGIN.limit
            codes = [(await http.post("/auth/telegram", json=body, headers=direct)).status_code for _ in range(limit + 1)]
            assert codes[-1] == 429 and set(codes[:-1]) == {401}
            factor = auth_rate_limit.SHARED_EDGE_FACTOR
            codes = [(await http.post("/auth/telegram", json=body, headers=shared)).status_code for _ in range(limit * factor + 1)]
            assert codes[-1] == 429 and set(codes[:-1]) == {401}
    run(go())

"""Telegram OIDC: server-issued nonce bound to one attempt, single use, and the standard token checks
(signature, exp, aud, iss).

Tokens are signed with a throwaway RSA key; the JWKS client is replaced so nothing leaves the machine.
Attempts are stored in a real (SQLite) database through the same SQL used in production; the PostgreSQL
behaviour (concurrency, TIMESTAMPTZ) is covered by test_oidc_replay_db.py."""
import asyncio
import os
import time
from datetime import timedelta

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

from app import main  # noqa: E402
from app.core import database, oidc_replay  # noqa: E402

ISSUER = "https://oauth.telegram.example"
AUDIENCE = "talitrade-client"
NONCE = "n0nce-abcdefghijklmnop"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class _SigningKey:
    key = KEY.public_key()


class _FakeJWKClient:
    def __init__(self, url):
        self.url = url

    def get_signing_key_from_jwt(self, token):
        return _SigningKey()


def make_token(key=KEY, **overrides):
    now = int(time.time())
    claims = {"iss": ISSUER, "aud": AUDIENCE, "sub": "provider-subject", "id": 424242, "iat": now, "exp": now + 300, "nonce": NONCE,
              "preferred_username": "alice"}
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not ...}
    return jwt.encode(claims, key, algorithm="RS256")


@pytest.fixture
def oidc(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "telegram_oidc_enabled", lambda: True)
    monkeypatch.setattr(main, "PyJWKClient", _FakeJWKClient)
    monkeypatch.setattr(main, "TELEGRAM_OIDC_ISSUER", ISSUER)
    monkeypatch.setattr(main, "TELEGRAM_OIDC_AUDIENCE", AUDIENCE)
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'oidc.db'}")
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(oidc_replay, "_table_ready", False)
    calls = []

    async def upsert(profile):
        calls.append(profile["id"])

    async def noop(*a, **k):
        return None

    async def accounts(_uid):
        return []
    monkeypatch.setattr(main, "db_upsert_user", upsert)
    monkeypatch.setattr(main, "hydrate_fundingpips_canonical_state", noop)
    monkeypatch.setattr(main, "db_get_user_accounts", accounts)
    yield calls
    asyncio.run(engine.dispose())


def _client_call(method, path, body=None):
    async def _run():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.request(method, path, json=body)
    return asyncio.run(_run())


def post(body):
    return _client_call("POST", "/auth/telegram/oidc", body)


def start():
    response = _client_call("POST", "/auth/telegram/oidc/start")
    assert response.status_code == 200, response.text
    data = response.json()
    assert response.headers.get("cache-control") == "no-store"
    return data["nonce"], data["attempt"]


def sign_in(**token_overrides):
    nonce, attempt = start()
    return post({"id_token": make_token(nonce=nonce, **token_overrides), "nonce": nonce, "attempt": attempt})


def reason(response):
    return response.json().get("reason")


# ── unit: nonce rules ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("expected,claims,code", [
    (None, {"nonce": NONCE}, "oidc_nonce_required"),
    ("", {"nonce": NONCE}, "oidc_nonce_required"),
    ("short", {"nonce": "short"}, "oidc_nonce_malformed"),
    ("bad nonce with spaces!!", {"nonce": "bad nonce with spaces!!"}, "oidc_nonce_malformed"),
    (NONCE, {}, "oidc_nonce_missing"),
    (NONCE, {"nonce": ""}, "oidc_nonce_missing"),
    (NONCE, {"nonce": 12345}, "oidc_nonce_malformed"),
    (NONCE, {"nonce": [NONCE]}, "oidc_nonce_malformed"),
    (NONCE, {"nonce": NONCE + "x"}, "oidc_nonce_mismatch"),
])
def test_nonce_rules(expected, claims, code):
    with pytest.raises(ValueError) as err:
        oidc_replay.validate_nonce_claim(expected, claims)
    assert str(err.value) == code


def test_matching_nonce_passes():
    oidc_replay.validate_nonce_claim(NONCE, {"nonce": NONCE})


# ── start ─────────────────────────────────────────────────────────────────────

def test_start_issues_distinct_nonces_and_stores_only_hashes(oidc):
    first, second = start(), start()
    assert first[0] != second[0] and first[1] != second[1] and first[0] != first[1]
    assert oidc_replay.NONCE_PATTERN.fullmatch(first[0]) and oidc_replay.ATTEMPT_PATTERN.fullmatch(first[1])

    async def stored():
        async with database.engine.connect() as conn:
            return (await conn.execute(text("SELECT attempt_hash, nonce_hash FROM oidc_auth_attempts"))).all()
    rows = asyncio.run(stored())
    assert len(rows) == 2
    flat = " ".join(" ".join(r) for r in rows)
    assert all(secret not in flat for secret in (*first, *second))


def test_start_is_refused_when_oidc_is_disabled(oidc, monkeypatch):
    monkeypatch.setattr(main, "telegram_oidc_enabled", lambda: False)
    response = _client_call("POST", "/auth/telegram/oidc/start")
    assert response.status_code == 400 and reason(response) == "oidc_not_enabled"


# ── endpoint ──────────────────────────────────────────────────────────────────

def test_valid_token_with_issued_nonce_and_attempt_logs_in(oidc):
    response = sign_in()
    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True and oidc == ["424242"]


def test_missing_nonce_claim_is_rejected(oidc):
    nonce, attempt = start()
    response = post({"id_token": make_token(nonce=...), "nonce": nonce, "attempt": attempt})
    assert response.status_code == 401 and reason(response) == "oidc_nonce_missing"
    assert oidc == []


def test_request_without_nonce_is_rejected(oidc):
    nonce, attempt = start()
    response = post({"id_token": make_token(nonce=nonce), "attempt": attempt})
    assert response.status_code == 401 and reason(response) == "oidc_nonce_required"
    response = post({"id_token": make_token(nonce=...), "attempt": attempt})
    assert response.status_code == 401 and reason(response) == "oidc_nonce_required"
    assert oidc == []


def test_incorrect_nonce_is_rejected(oidc):
    nonce, attempt = start()
    response = post({"id_token": make_token(nonce="other-nonce-0123456789"), "nonce": nonce, "attempt": attempt})
    assert response.status_code == 401 and reason(response) == "oidc_nonce_mismatch"


def test_malformed_nonce_is_rejected(oidc):
    _, attempt = start()
    response = post({"id_token": make_token(nonce="x y"), "nonce": "x y", "attempt": attempt})
    assert response.status_code == 401 and reason(response) == "oidc_nonce_malformed"


def test_client_chosen_nonce_is_rejected_without_an_issued_attempt(oidc):
    # The pre-fix flow: the browser picks the nonce. A valid token for it no longer signs anyone in.
    response = post({"id_token": make_token(), "nonce": NONCE})
    assert response.status_code == 401 and reason(response) == "oidc_attempt_required"
    response = post({"id_token": make_token(), "nonce": NONCE, "attempt": "A" * 43})
    assert response.status_code == 401 and reason(response) == "oidc_attempt_unknown"
    assert oidc == []


def test_stolen_token_without_the_attempt_secret_cannot_sign_in(oidc):
    nonce, attempt = start()
    token = make_token(nonce=nonce)
    # Whoever holds the token also sees the nonce inside it, but not the browser's attempt secret.
    _, other_attempt = start()
    response = post({"id_token": token, "nonce": nonce, "attempt": other_attempt})
    assert response.status_code == 401 and reason(response) == "oidc_attempt_nonce_mismatch"
    assert oidc == []
    # The rightful browser still signs in with its own attempt.
    assert post({"id_token": token, "nonce": nonce, "attempt": attempt}).status_code == 200
    assert oidc == ["424242"]


def test_malformed_attempt_is_rejected(oidc):
    nonce, _ = start()
    response = post({"id_token": make_token(nonce=nonce), "nonce": nonce, "attempt": "not a secret!"})
    assert response.status_code == 401 and reason(response) == "oidc_attempt_malformed"


def test_replayed_token_is_rejected(oidc):
    nonce, attempt = start()
    body = {"id_token": make_token(nonce=nonce), "nonce": nonce, "attempt": attempt}
    assert post(body).status_code == 200
    replay = post(body)
    assert replay.status_code == 401 and reason(replay) == "oidc_attempt_used"
    assert oidc == ["424242"]


def test_expired_attempt_is_rejected(oidc, monkeypatch):
    nonce, attempt = start()
    real_now = oidc_replay._now
    monkeypatch.setattr(oidc_replay, "_now", lambda: real_now() + oidc_replay.ATTEMPT_TTL + timedelta(seconds=1))
    response = post({"id_token": make_token(nonce=nonce), "nonce": nonce, "attempt": attempt})
    assert response.status_code == 401 and reason(response) == "oidc_attempt_expired"
    assert oidc == []


def test_invalid_token_does_not_burn_the_attempt(oidc):
    nonce, attempt = start()
    bad = post({"id_token": make_token(key=OTHER_KEY, nonce=nonce), "nonce": nonce, "attempt": attempt})
    assert bad.status_code == 401 and reason(bad) == "oidc_invalid_token"
    assert post({"id_token": make_token(nonce=nonce), "nonce": nonce, "attempt": attempt}).status_code == 200


def test_two_concurrent_sign_ins_each_use_their_own_attempt(oidc):
    a, b = start(), start()
    ra = post({"id_token": make_token(nonce=a[0]), "nonce": a[0], "attempt": a[1]})
    rb = post({"id_token": make_token(nonce=b[0], sub="another-subject", id=777), "nonce": b[0], "attempt": b[1]})
    assert ra.status_code == 200 and rb.status_code == 200
    assert oidc == ["424242", "777"]


def test_expired_token_is_rejected(oidc):
    now = int(time.time())
    response = sign_in(iat=now - 3600, exp=now - 60)
    assert response.status_code == 401 and reason(response) == "oidc_invalid_token"


def test_invalid_signature_is_rejected(oidc):
    response = sign_in(key=OTHER_KEY)
    assert response.status_code == 401 and reason(response) == "oidc_invalid_token"


def test_wrong_audience_is_rejected(oidc):
    response = sign_in(aud="someone-else")
    assert response.status_code == 401 and reason(response) == "oidc_invalid_token"


def test_wrong_issuer_is_rejected(oidc):
    response = sign_in(iss="https://evil.example")
    assert response.status_code == 401 and reason(response) == "oidc_invalid_token"


def test_unsigned_token_is_rejected(oidc):
    nonce, attempt = start()
    now = int(time.time())
    unsigned = jwt.encode({"iss": ISSUER, "aud": AUDIENCE, "sub": "1", "iat": now, "exp": now + 300, "nonce": nonce},
                          None, algorithm="none")
    response = post({"id_token": unsigned, "nonce": nonce, "attempt": attempt})
    assert response.status_code == 401 and reason(response) == "oidc_invalid_token"


def test_telegram_profile_id_selects_workspace_across_sign_ins(oidc, monkeypatch):
    from app.core.auth_session import decode_session_token
    reads = []

    async def accounts(uid):
        reads.append(uid)
        return [{"account_id": "workspace-" + uid, "broker": "fixture",
                 "account_type": "DEMO", "account_size": 10000, "label": "fixture"}]

    monkeypatch.setattr(main, "db_get_user_accounts", accounts)
    for chosen, subject in [(101, "202"), (202, "101"), (101, "202")]:
        result = sign_in(id=chosen, sub=subject, preferred_username="same_handle")
        assert result.status_code == 200
        body = result.json()
        assert body["user"]["telegramUserId"] == str(chosen)
        assert decode_session_token(body["access_token"])["sub"] == str(chosen)
        assert [a["accountId"] for a in body["accounts"]] == ["workspace-" + str(chosen)]
    assert reads == oidc == ["101", "202", "101"]


@pytest.mark.parametrize("bad_id", [..., None, True, 0, -1, 1.5, "123", {}, [], 2**63])
def test_missing_or_invalid_profile_id_cannot_select_a_workspace(oidc, bad_id):
    result = sign_in(id=bad_id, sub="424242", telegram_user={"id": 424242})
    assert result.status_code == 401
    assert reason(result) == "oidc_invalid_telegram_id"
    assert oidc == []


@pytest.mark.parametrize("claim", [
    {"aud": [AUDIENCE, "another"]}, {"azp": "another"}, {"sub": ""},
    {"sub": "  "}, {"id": 2**52},
])
def test_identity_contract_fails_before_upsert(oidc, claim):
    assert sign_in(**claim).status_code == 401
    assert not oidc


def test_documented_profile_display_name_without_split_fields(oidc):
    result = sign_in(name="Ada Lee", given_name=" ")
    assert result.status_code == 200
    assert result.json()["user"]["firstName"] == "Ada Lee"


def test_old_signed_session_rejected_even_for_a_small_numeric_subject(monkeypatch):
    import base64
    import hashlib
    import hmac
    import json
    from fastapi import HTTPException
    from app.core.auth_session import create_session_token, decode_session_token

    monkeypatch.setenv("SECRET_KEY", "isolated-test-secret")
    def compact(data):
        return base64.urlsafe_b64encode(data).rstrip(b"=")

    now = int(time.time())
    old = compact(json.dumps({"sub": "424242", "iat": now, "exp": now + 300}).encode())
    sig = compact(hmac.digest(b"isolated-test-secret", old, hashlib.sha256))
    with pytest.raises(HTTPException) as denied:
        decode_session_token((old + b"." + sig).decode())
    assert denied.value.status_code == 401
    assert decode_session_token(create_session_token("424242"))["sub"] == "424242"


def test_parallel_lookup_shares_key_but_never_verification(oidc, monkeypatch):
    import threading
    entered, release = threading.Event(), threading.Event()
    class ObservedFuture(main.Future):
        def result(self, *args, **kwargs):
            release.set()
            return super().result(*args, **kwargs)
    monkeypatch.setattr(main, "Future", ObservedFuture)
    calls = []

    class SlowKeys(_FakeJWKClient):
        def get_signing_key_from_jwt(self, token):
            calls.append(threading.get_ident())
            entered.set()
            if not release.wait(timeout=3):
                raise TimeoutError()
            return _SigningKey()

    monkeypatch.setattr(main, "PyJWKClient", SlowKeys)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver") as c:
            async def login(key):
                values = (await c.post("/auth/telegram/oidc/start")).json()
                return await c.post("/auth/telegram/oidc", json={
                    "nonce": values["nonce"], "attempt": values["attempt"],
                    "id_token": make_token(key=key, nonce=values["nonce"])})
            tasks = [asyncio.create_task(login(key)) for key in (KEY, OTHER_KEY)]
            try:
                assert await asyncio.to_thread(entered.wait, 2)
                assert await asyncio.to_thread(release.wait, 2)
            finally:
                release.set()
            responses = await asyncio.gather(*tasks)
            assert [res.status_code for res in responses] == [200, 401]
            assert len(calls) == 1 and calls[0] != threading.get_ident()
    asyncio.run(scenario())

"""Session token regressions (launch-week P1-E): expiry, tampering, foreign keys and malformed tokens are
rejected, at the token layer and on a real authenticated route.

Known limit, not changed here: there is no server-side revocation. Signing out clears the browser's copy;
a copied token stays valid until `exp` (ACCESS_TOKEN_EXPIRE_MINUTES, 60 by default). Rotating SECRET_KEY
invalidates every session at once."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core import auth_session

KEY = "k" * 40


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", KEY)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _sign(payload: dict, key: str = KEY) -> str:
    body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    return body + "." + _b64(hmac.new(key.encode(), body.encode(), hashlib.sha256).digest())


def _reason(token: str) -> str:
    with pytest.raises(HTTPException) as exc:
        auth_session.decode_session_token(token)
    assert exc.value.status_code == 401
    return exc.value.detail


def test_a_fresh_token_round_trips():
    token = auth_session.create_session_token("1001")
    assert auth_session.decode_session_token(token)["sub"] == "1001"


def test_an_expired_token_is_rejected():
    now = int(time.time())
    assert _reason(_sign({"sub": "1001", "iat": now - 3700, "exp": now - 100})) == "Session token expired"
    assert _reason(_sign({"sub": "1001", "iat": now, "exp": now})) == "Session token expired", "exp is exclusive"


def test_ttl_has_a_floor_and_the_default_is_bounded():
    payload = auth_session.decode_session_token(auth_session.create_session_token("1001", ttl_seconds=1))
    assert payload["exp"] - payload["iat"] == 60
    assert auth_session.DEFAULT_SESSION_TTL_SECONDS <= 24 * 3600


def test_changing_the_subject_breaks_the_signature():
    token = auth_session.create_session_token("1001")
    body, sig = token.split(".", 1)
    claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    claims["sub"] = "2002"
    forged = _b64(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode()) + "." + sig
    assert _reason(forged) == "Invalid session token signature"


def test_a_token_signed_with_another_key_is_rejected():
    now = int(time.time())
    assert _reason(_sign({"sub": "1001", "iat": now, "exp": now + 600}, key="another-key-" + "x" * 30)) \
        == "Invalid session token signature"


def test_rotating_the_secret_invalidates_existing_sessions(monkeypatch):
    token = auth_session.create_session_token("1001")
    monkeypatch.setenv("SECRET_KEY", "rotated-" + "y" * 40)
    assert _reason(token) == "Invalid session token signature"


@pytest.mark.parametrize("token,reason", [
    ("no-dot-at-all", "Invalid session token format"),
    ("abc.%%%", "Invalid session token signature"),
    ("", "Invalid session token format"),
])
def test_malformed_tokens_are_rejected(token, reason):
    assert _reason(token) == reason


def test_a_signed_token_without_a_subject_or_expiry_is_rejected():
    now = int(time.time())
    assert _reason(_sign({"iat": now, "exp": now + 600})) == "Invalid session token subject"
    assert _reason(_sign({"sub": "1001", "iat": now})) == "Session token expired", "a missing exp never means forever"


def test_none_algorithm_style_unsigned_token_is_rejected():
    now = int(time.time())
    body = _b64(json.dumps({"sub": "1001", "iat": now, "exp": now + 600}).encode())
    assert _reason(body + ".") == "Invalid session token signature"


@pytest.fixture
def client():
    from app.main import app
    return TestClient(app)  # no lifespan: every case below is refused before the database is touched


@pytest.mark.parametrize("header", [
    None,
    "Bearer ",
    "Basic Zm9vOmJhcg==",
    "Bearer not-a-session-token",
])
def test_auth_me_refuses_missing_or_malformed_credentials(client, header):
    headers = {"Authorization": header} if header is not None else {}
    assert client.get("/auth/me", headers=headers).status_code == 401


def test_auth_me_refuses_expired_tampered_and_foreign_key_tokens(client):
    now = int(time.time())
    good = auth_session.create_session_token("1001")
    body, sig = good.split(".", 1)
    for token in (
        _sign({"sub": "1001", "iat": now - 7200, "exp": now - 1}),
        _sign({"sub": "1001", "iat": now, "exp": now + 600}, key="foreign-" + "z" * 40),
        body + "." + _b64(b"\x00" * 32),
    ):
        r = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 401, r.text

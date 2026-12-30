"""Independent review of #371. Real routes, token verification, attempt store, schema and account queries on PostgreSQL.

Only Telegram's key lookup is replaced, by a throwaway key pair. Identities are synthetic. Nothing leaves the machine.
``test_finding_*`` assert the behaviour a rollout needs, so on 438ed705 they FAIL. Everything else passes there.
"""
import asyncio
import base64
import hmac
import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from app import main
from tests.test_fundingpips_lifecycle_integrity_db import ctx, pytestmark, run, session  # noqa: F401

VERIFY = main.verify_telegram_oidc_id_token         # before the harness replaces it
ISS, AUD = "https://oauth.telegram.org", "123456789"
KEY, OTHER = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))
A, B, SUBJECT = 987654321, 555000111, "1234123412341234123"      # the shape of Telegram's documented example


@pytest.fixture
def tg(ctx, monkeypatch):      # noqa: F811
    ctx.key, ctx.lookups, ctx.lookup_seconds = KEY.public_key(), 0, 0.0

    class Keys:
        def __init__(self, url):
            pass

        def get_signing_key_from_jwt(self, token):
            ctx.lookups += 1
            time.sleep(ctx.lookup_seconds)
            return type("K", (), {"key": ctx.key})

    monkeypatch.setattr(main, "PyJWKClient", Keys)
    monkeypatch.setattr(main, "verify_telegram_oidc_id_token", VERIFY)
    for name, value in dict(ISSUER=ISS, CLIENT_ID=AUD, AUDIENCE="", JWKS_URL="x", AUTHORIZE_URL="x").items():
        monkeypatch.setattr(main, "TELEGRAM_OIDC_" + name, value)
    return ctx


def forged(body, secret):
    """HS256 with any bytes as the secret, and claims no library would write."""
    part = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=")      # noqa: E731
    head = part(json.dumps(dict(alg="HS256", typ="JWT")).encode()) + b"." + part(json.dumps(body).encode())
    return (head + b"." + part(hmac.new(secret, head, "sha256").digest())).decode()


def token(issued, key=KEY, alg="RS256", **claims):
    now = int(time.time())
    body = dict(iss=ISS, aud=AUD, sub=SUBJECT, iat=now, exp=now + 3600, id=A, name="John Doe",
                preferred_username="same_handle", picture="https://cdn.example/p.jpg", nonce=issued) | claims
    body = {k: v for k, v in body.items() if v is not ...}
    if alg == "HS256":
        return forged(body, key)
    return jwt.api_jws.encode(json.dumps(body).encode(), key, algorithm=alg, headers=dict(typ="JWT"))


async def begin(c):
    return (await c.http.post("/auth/telegram/oidc/start")).json()


async def redeem(c, issued, raw):
    return await c.http.post("/auth/telegram/oidc", json=dict(id_token=raw, nonce=issued["nonce"], attempt=issued["attempt"]))


async def sign_in(c, **claims):
    issued = await begin(c)
    return await redeem(c, issued, token(issued["nonce"], **claims))


def why(res):
    return res.status_code, res.json().get("reason")


# ── contract and identity ───────────────────────────────────────────────────
def test_documented_payload_opens_the_same_workspace_as_the_widget(tg):
    async def scenario():
        await tg.legacy_account(str(A), "ACC-A")
        widget, oidc = await tg.sign_in_legacy(str(A)), (await sign_in(tg)).json()
        assert widget["user"]["telegramUserId"] == oidc["user"]["telegramUserId"] == str(A)
        assert [a["accountId"] for a in widget["accounts"]] == [a["accountId"] for a in oidc["accounts"]] == ["ACC-A"]
        assert [r["telegram_user_id"] for r in await tg.q("SELECT telegram_user_id FROM users")] == [str(A)]

    run(tg, scenario)


def test_a_subject_equal_to_another_users_profile_id_opens_nothing_of_theirs(tg):
    async def scenario():
        await tg.legacy_account(str(B), "ACC-B")
        body = (await sign_in(tg, sub=str(B))).json()
        assert body["user"]["telegramUserId"] == str(A) and body["accounts"] == []

    run(tg, scenario)


@pytest.mark.parametrize("claims", [
    dict(id=...), dict(id=None), dict(id=str(A)), dict(id=float(A)), dict(id=True), dict(id=-A), dict(id=0), dict(id=[A]),
    dict(id=..., user=dict(id=A)), dict(id=..., telegram_user=dict(id=A)), dict(id=..., user_id=A), dict(id=..., preferred_username="victim")])
def test_without_the_signed_profile_id_nobody_is_signed_in_and_the_attempt_survives(tg, claims):
    async def scenario():
        issued = await begin(tg)
        assert why(await redeem(tg, issued, token(issued["nonce"], **claims))) == (401, "oidc_invalid_telegram_id")
        assert not await tg.q("SELECT 1 FROM users")
        assert (await redeem(tg, issued, token(issued["nonce"]))).status_code == 200       # granted profile this time

    run(tg, scenario)


# ── issuer, audience, required claims, signature ────────────────────────────
@pytest.mark.parametrize("claims", [
    dict(iss="https://oauth.telegram.org.evil.example"), dict(iss=ISS + "/"), dict(iss="http://oauth.telegram.org"), dict(iss=...),
    dict(iss=[ISS]), dict(aud="987"), dict(aud=...), dict(aud=[]), dict(aud=["987"]), dict(aud=None), dict(aud=int(AUD)),
    dict(sub=...), dict(sub=None), dict(sub=12), dict(exp=...), dict(exp=1), dict(iat=...), dict(iat=int(time.time()) + 9999),
    dict(nbf=int(time.time()) + 9999)])
def test_wrong_or_missing_standard_claims_are_refused(tg, claims):
    async def scenario():
        assert why(await sign_in(tg, **claims)) == (401, "oidc_invalid_token")
        assert not await tg.q("SELECT 1 FROM users")

    run(tg, scenario)


def test_foreign_keys_and_swapped_algorithms_are_refused(tg):
    pem = KEY.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)

    async def scenario():
        for how in (dict(key=OTHER), dict(key=pem, alg="HS256"), dict(key=None, alg="none"),
                    dict(key=ec.generate_private_key(ec.SECP256R1()), alg="ES256")):
            assert why(await sign_in(tg, **how)) == (401, "oidc_invalid_token")

    run(tg, scenario)


def test_es256_from_the_documented_list_is_accepted(tg):
    key = ec.generate_private_key(ec.SECP256R1())
    tg.key = key.public_key()

    async def scenario():
        assert (await sign_in(tg, key=key, alg="ES256")).status_code == 200

    run(tg, scenario)


# ── nonce and attempt ───────────────────────────────────────────────────────
@pytest.mark.parametrize("nonce", [..., None, "", 5, "another-nonce-0123456789"])
def test_the_token_must_carry_the_issued_nonce(tg, nonce):
    async def scenario():
        res = await sign_in(tg, nonce=nonce)
        assert res.status_code == 401 and res.json()["reason"].startswith("oidc_nonce_")
        assert not await tg.q("SELECT 1 FROM users")

    run(tg, scenario)


def test_one_attempt_signs_in_one_person_once(tg):
    async def scenario():
        issued = await begin(tg)
        both = [token(issued["nonce"], id=n) for n in (A, B)] * 6
        answers = await asyncio.gather(*(redeem(tg, issued, raw) for raw in both))
        assert sorted(r.status_code for r in answers) == [200] + [401] * 11
        assert {r.json()["reason"] for r in answers if r.status_code == 401} == {"oidc_attempt_used"}
        assert len(await tg.q("SELECT 1 FROM users")) == 1

    run(tg, scenario)


def test_two_tabs_cannot_swap_attempts(tg):
    async def scenario():
        one, two = await begin(tg), await begin(tg)
        mixed = dict(nonce=one["nonce"], attempt=two["attempt"])
        assert why(await redeem(tg, mixed, token(one["nonce"]))) == (401, "oidc_attempt_nonce_mismatch")
        assert why(await redeem(tg, two, token(two["nonce"], id=B))) == (401, "oidc_attempt_used")      # burned on purpose
        assert (await redeem(tg, one, token(one["nonce"]))).json()["user"]["telegramUserId"] == str(A)

    run(tg, scenario)


# ── switching and ownership ─────────────────────────────────────────────────
def test_a_b_a_with_one_handle_and_crossed_subjects(tg):
    async def scenario():
        await tg.legacy_account(str(A), "ACC-A")
        await tg.legacy_account(str(B), "ACC-B")
        tokens = []
        for me, other, account in ((A, B, "ACC-A"), (B, A, "ACC-B"), (A, B, "ACC-A")):
            body = (await sign_in(tg, id=me, sub=str(other))).json()
            assert body["user"]["telegramUserId"] == str(me) and [a["accountId"] for a in body["accounts"]] == [account]
            tokens.append(body["access_token"])
        # The earlier sessions still name their own user after each switch.
        for raw, me, account in zip(tokens, (A, B, A), ("ACC-A", "ACC-B", "ACC-A")):
            mine = (await tg.http.get("/auth/me", headers={"Authorization": "Bearer " + raw})).json()
            assert mine["user"]["telegram_user_id"] == str(me) and {a["account_id"] for a in mine["accounts"]} == {account}
        owners = await tg.q("SELECT DISTINCT user_id, external_account_id FROM trading_accounts ORDER BY 2")
        assert [(r["user_id"], r["external_account_id"]) for r in owners] == [(str(A), "ACC-A"), (str(B), "ACC-B")]

    run(tg, scenario)


def test_one_user_cannot_change_the_others_accounts(tg):
    async def scenario():
        await tg.legacy_account(str(A), "ACC-A")
        await sign_in(tg)
        b = {"Authorization": "Bearer " + (await sign_in(tg, id=B, sub=str(A))).json()["access_token"]}
        for path in ("set-primary", "deactivate"):
            await tg.http.post(f"/auth/accounts/ACC-A/{path}", headers=b)
        assert await tg.prop(str(A)) == {"ACC-A": True} and await tg.prop(str(B)) == {}
        assert (await tg.canonical(str(A)))["ACC-A"] == (True, False)

    run(tg, scenario)


# ── records made by the parent ──────────────────────────────────────────────
def test_records_under_the_old_subject_are_left_alone_and_not_adopted(tg):
    async def scenario():
        await tg.legacy_account(SUBJECT, "ACC-OLD")
        body = (await sign_in(tg)).json()
        assert body["accounts"] == [] and await tg.prop(SUBJECT) == {"ACC-OLD": True}
        assert {r["telegram_user_id"] for r in await tg.q("SELECT telegram_user_id FROM users")} == {SUBJECT, str(A)}

    run(tg, scenario)


def test_finding_1_a_session_of_the_old_subject_ends_with_the_change(tg):
    async def scenario():
        await tg.legacy_account(SUBJECT, "ACC-OLD")
        await sign_in(tg)
        assert (await tg.http.get("/auth/me", headers=session(SUBJECT))).status_code == 401

    run(tg, scenario)


# ── profile scope ───────────────────────────────────────────────────────────
def test_finding_2_the_documented_name_claim_is_used(tg):
    async def scenario():
        assert (await sign_in(tg)).json()["user"]["firstName"] == "John Doe"

    run(tg, scenario)


def test_finding_2_signing_in_keeps_the_name_the_widget_stored(tg):
    async def scenario():
        await tg.exec("INSERT INTO users (telegram_user_id, first_name, last_name) VALUES (:u, 'John', 'Doe')", u=str(A))
        await sign_in(tg)
        assert [(r["first_name"], r["last_name"]) for r in await tg.q("SELECT first_name, last_name FROM users")] == [("John", "Doe")]

    run(tg, scenario)


# ── stricter than the libraries ─────────────────────────────────────────────
@pytest.mark.parametrize("claims", [dict(aud=[AUD, "987"]), dict(aud=[AUD, "987"], azp="987"), dict(sub="")])
def test_finding_3_a_second_audience_or_an_empty_subject_is_refused(tg, claims):
    async def scenario():
        assert (await sign_in(tg, **claims)).status_code == 401

    run(tg, scenario)


def test_finding_4_key_lookups_do_not_stop_the_server(tg):
    tg.lookup_seconds = 0.4

    async def scenario():
        issued, worst = [await begin(tg) for _ in range(3)], 0.0

        async def pulse():
            nonlocal worst
            while True:
                at = time.monotonic()
                await asyncio.sleep(0.01)
                worst = max(worst, time.monotonic() - at)

        beat = asyncio.create_task(pulse())
        await asyncio.gather(*(redeem(tg, i, token(i["nonce"])) for i in issued))
        beat.cancel()
        assert worst < 0.2 and tg.lookups == 1, (round(worst, 2), tg.lookups)

    run(tg, scenario)

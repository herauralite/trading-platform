"""Synthetic workspace admission. No real Telegram, users or provider calls."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app import main
from app.core.auth_session import INVITES, create_session_token, decode_session_token


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "unit-test-only")
    monkeypatch.delenv(INVITES, raising=False)


@pytest.mark.parametrize("bad", ["", " ", "*", "11", "11:0", "11:1,", "11:1,*", "11:1,11:2",
                                  "11:1,09:2", "11:1,12:١", "11:1,12:-1", "111:1"])
def test_denied(monkeypatch, bad):
    monkeypatch.setenv(INVITES, bad)
    with pytest.raises(HTTPException) as exc:
        create_session_token("11")
    assert exc.value.status_code == 403


def test_revoke_and_reinvite(monkeypatch):
    old = create_session_token("11")
    assert decode_session_token(old)["sub"] == "11"
    monkeypatch.setenv(INVITES, "11:1, 22:1")
    first, other = map(create_session_token, ("11", "22"))
    assert decode_session_token(first)["sub"] == "11"
    with pytest.raises(HTTPException):
        decode_session_token(old)
    for roster in ("22:1", "11:2,22:1"):
        monkeypatch.setenv(INVITES, roster)
        with pytest.raises(HTTPException) as exc:
            decode_session_token(first)
        assert exc.value.status_code == 401
        assert decode_session_token(other)["sub"] == "22"
    assert decode_session_token(create_session_token("11"))["invite_version"] == "2"


@pytest.mark.parametrize("method", ["widget", "mini", "oidc"])
def test_no_profile_written_for_outsider(monkeypatch, method):
    monkeypatch.setenv(INVITES, "11:1")
    save = AsyncMock()
    monkeypatch.setattr(main, "db_upsert_user", save)
    monkeypatch.setattr(main, "verify_telegram_auth", lambda _: (True, None))
    monkeypatch.setattr(main.discipline_routes, "is_single_founder", lambda _: True)
    monkeypatch.setattr(main.telegram_webapp_auth, "verify_init_data",
                        lambda *_: SimpleNamespace(user_id="22"))
    monkeypatch.setattr(main, "telegram_oidc_enabled", lambda: True)
    with pytest.raises(HTTPException) as exc:
        if method == "widget":
            asyncio.run(main.telegram_login(main.TelegramAuthData(id=22, auth_date=1, hash="fake")))
        elif method == "mini":
            asyncio.run(main.telegram_login_webapp(main.TelegramWebAppAuthData(init_data="fake")))
        else:
            asyncio.run(main.telegram_login_oidc(main.TelegramOidcAuthData(id_token="fake")))
    assert exc.value.status_code == 403
    save.assert_not_awaited()

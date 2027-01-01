"""Offline checks only. No provider keys or network."""
import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app import main


@pytest.mark.parametrize("supplied", [None, "", "   "])
def test_missing_login_nonce_stops_before_key_loading(monkeypatch, supplied):
    monkeypatch.setattr(main, "telegram_oidc_enabled", lambda: True)
    keys = Mock()
    monkeypatch.setattr(main, "PyJWKClient", keys)
    with pytest.raises(ValueError, match="oidc_nonce_mismatch"):
        main.verify_telegram_oidc_id_token("fixture", supplied)
    keys.assert_not_called()


@pytest.mark.parametrize("claims", [{}, {"nonce": None}, {"nonce": ""}, {"nonce": "other"}, {"nonce": "fixture"}])
def test_matching_login_nonce_required(monkeypatch, claims):
    monkeypatch.setattr(main, "telegram_oidc_enabled", lambda: True)
    keys = Mock()
    keys.get_signing_key_from_jwt.return_value = SimpleNamespace(key="fixture")
    monkeypatch.setattr(main, "PyJWKClient", lambda url: keys)
    monkeypatch.setattr(main.jwt, "decode", lambda *args, **kwargs: claims)
    if claims.get("nonce") == "fixture":
        assert main.verify_telegram_oidc_id_token("fixture", "fixture") == claims
    else:
        with pytest.raises(ValueError, match="oidc_nonce_mismatch"):
            main.verify_telegram_oidc_id_token("fixture", "fixture")


def test_application_errors_keep_diagnostics_private(monkeypatch, caplog):
    marker = "private-user-and-balance-fixture"
    monkeypatch.setattr(main, "telegram_oidc_enabled", lambda: True)
    monkeypatch.setattr(main, "PyJWKClient", Mock(side_effect=RuntimeError(marker)))
    with pytest.raises(ValueError, match="oidc_invalid_token"):
        main.verify_telegram_oidc_id_token("fixture", "fixture")
    try:
        raise RuntimeError(marker)
    except RuntimeError as exc:
        response = asyncio.run(main.global_exception_handler(None, exc))
    assert response.status_code == 500 and marker.encode() not in response.body
    assert "RuntimeError" in caplog.text and marker not in caplog.text

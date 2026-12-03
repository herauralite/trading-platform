import asyncio

import pytest

from app.core import config_check


def test_missing_or_short_secret_key_and_database_url_are_reported_without_values():
    found = config_check.problems({"SECRET_KEY": "", "DATABASE_URL": ""})
    assert len(found) == 2 and all("=" not in p for p in found)
    found = config_check.problems({"SECRET_KEY": "short-value", "DATABASE_URL": "postgresql://x"})
    assert found == ["SECRET_KEY is shorter than 16 characters"]
    assert "short-value" not in " ".join(found)
    assert config_check.problems({"SECRET_KEY": "x" * 32, "DATABASE_URL": "postgresql://x"}) == []


def test_validate_raises_on_missing_secret(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(config_check.ConfigurationError):
        asyncio.run(config_check.validate())

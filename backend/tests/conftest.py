import pytest

from app.core import auth_rate_limit


@pytest.fixture(autouse=True)
def _isolated_rate_limits(monkeypatch):
    """Each test starts with empty, in-process rate-limit counters (no database round trip).
    Tests that exercise the PostgreSQL store build their own Limiter."""
    memory = auth_rate_limit.MemoryBackend()
    monkeypatch.setattr(auth_rate_limit, "limiter", auth_rate_limit.Limiter(primary=memory, fallback=memory))
    yield

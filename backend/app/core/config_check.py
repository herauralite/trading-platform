"""Startup validation of required configuration. Values are never logged, only which check failed."""
from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

MIN_SECRET_KEY_LENGTH = 16
RECOMMENDED_SECRET_KEY_LENGTH = 32


class ConfigurationError(RuntimeError):
    pass


def problems(env: dict | None = None) -> list[str]:
    env = os.environ if env is None else env
    found = []
    secret = str(env.get("SECRET_KEY") or "").strip()
    if not secret:
        found.append("SECRET_KEY is not set (signs sessions and encrypts stored broker credentials)")
    elif len(secret) < MIN_SECRET_KEY_LENGTH:
        found.append(f"SECRET_KEY is shorter than {MIN_SECRET_KEY_LENGTH} characters")
    if not str(env.get("DATABASE_URL") or "").strip():
        found.append("DATABASE_URL is not set")
    return found


async def validate() -> None:
    found = problems()
    if found:
        raise ConfigurationError("Missing or unsafe configuration: " + "; ".join(found))
    if len(str(os.getenv("SECRET_KEY") or "").strip()) < RECOMMENDED_SECRET_KEY_LENGTH:
        logger.warning("SECRET_KEY is shorter than %s characters; rotate to a longer random value (see rotation runbook)",
                       RECOMMENDED_SECRET_KEY_LENGTH)

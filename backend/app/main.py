import math
import os
import logging
import httpx
import asyncio
import hashlib
import hmac
import json
from contextlib import asynccontextmanager, nullcontext
from html import escape
from typing import Any, Literal
from urllib.parse import urlparse

import jwt
from jwt import PyJWKClient
from pathlib import Path
from dotenv import load_dotenv
from datetime import datetime, date, timezone, timedelta

load_dotenv(Path(__file__).parent.parent / ".env")

from fastapi import Response, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text
from app.services import challenge_companion
from app.core.config import settings, normalize_origin
from app.services.connector_ingest import (
    SYNC_WORKER_ID,
    clear_connector_config,
    connector_sync_worker_loop,
    enqueue_connector_sync_run,
    compute_position_key,
    deactivate_missing_positions,
    validate_trade_pnl,
    ensure_connector_tables,
    get_connector_config,
    get_connector_sync_runs,
    get_connector_lifecycle,
    ingest_account_snapshot,
    ingest_position,
    ingest_trade,
    upsert_connector_config,
    upsert_connector_lifecycle,
    upsert_trading_account,
    AccountOwnershipError,
    ConnectorDisconnectedError,
    disconnect_connector,
    explicit_reconnect,
    lock_connector_lifecycle,
    connector_user_disconnected,
    compute_account_key,
)
from app.services.connector_catalog import (
    CONNECTOR_CATALOG,
    connector_config_spec,
    connector_supports_live_sync,
    connector_validation_for,
    normalize_connector_type,
)
from app.services.account_workspace import (
    get_account_workspace,
    list_account_workspaces,
)
from app.services.fundingpips_hydration import hydrate_fundingpips_canonical_state
from app.services import live_status
from app.services.fundingpips_connector import (
    CONNECTOR_TYPE as FUNDINGPIPS_PROP_CONNECTOR,
    connect_fundingpips_prop_firm,
    FundingPipsAuthError,
    FundingPipsAccountDiscoveryError,
)
from app.services.mt5_bridge import (
    check_mt5_pairing_state,
    create_mt5_pairing_token,
    get_user_bridge_registration_state,
    get_mt5_bridge_account_state,
    heartbeat_mt5_trusted_bridge,
    register_mt5_trusted_bridge,
    upsert_mt5_bridge_account,
)
from app.services.provider_onboarding import (
    PUBLIC_API_BETA_CONNECTORS,
    TRADINGVIEW_CONNECTOR,
    connect_alpaca_api_account,
    connect_tradelocker_api_account,
    create_public_api_beta_connection,
    create_tradingview_connection,
    ingest_tradingview_event,
)
from app.services.alpaca_provider import AlpacaCredentialValidationError
from app.services.tradelocker_provider import TradeLockerAuthError
from app.core import admin_auth
from app.core import health
from app.core import schema_lock
from app.core import ingest_auth
from app.services.matchtrader_api import config as mt_api_config, routes as mt_api_routes, worker as mt_api_worker
from app.services.matchtrader_api.store import SqlStore as MtApiStore
from app.services.account_setup import config as setup_config, routes as setup_routes
from app.services.account_setup.store import SetupStore
from app.services.account_workspace_prefs import routes as workspace_prefs_routes
from app.services.account_workspace_prefs.store import WorkspacePrefsStore
from app.services.guardian_pro import community as pro_community, live as pro_live, membership as pro_membership, routes as pro_routes, store as pro_store
from app.core.ingest_auth import Principal
from app.core import execution_gate
from app.core import http_security
from app.core import config_check
from app.core import auth_rate_limit
from app.core import telegram_webapp_auth
from app.core.auth_session import (
    DEFAULT_SESSION_TTL_SECONDS,
    create_session_token,
    decode_session_token,
    get_bearer_token,
)


def enforce_single_process_runtime() -> None:
    if int(os.getenv("WEB_CONCURRENCY", "1")) > 1:
        raise RuntimeError(
            "Set WEB_CONCURRENCY=1. Non-sync background schedulers are not yet multi-process safe."
        )


enforce_single_process_runtime()


logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
# HTTPX/HTTPCore debug logs can include full Telegram API URLs, which contain bot tokens.
# Keep transport logs above INFO so credentials are never written through request URLs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

APP_BASE_URL    = os.getenv("APP_BASE_URL", "https://api.talitrade.com").rstrip("/")
PRIMARY_ACCOUNT = os.getenv("PRIMARY_ACCOUNT_ID", "1917136")
FRONTEND_ALLOWED_ORIGINS = settings.FRONTEND_ALLOWED_ORIGINS

ACCOUNT_DATA_TTL_SECONDS = 120

INDEX_CURRENCIES = {"USD", "CNY"}
INDEX_KEYWORDS   = [
    "non-farm", "nfp", "payroll", "cpi", "inflation", "pce",
    "fomc", "fed", "federal reserve", "powell", "interest rate",
    "gdp", "ism", "pmi", "unemployment", "jobless",
    "retail sales", "consumer confidence", "jolts",
]
WARN_MINUTES        = 10
FRIDAY_CLOSE_HOUR_ET = 17


TELEGRAM_OIDC_MODE         = os.getenv("TELEGRAM_LOGIN_MODE", "auto").strip().lower()
TELEGRAM_OIDC_CLIENT_ID    = os.getenv("TELEGRAM_LOGIN_CLIENT_ID", "").strip()
TELEGRAM_OIDC_CLIENT_SECRET= os.getenv("TELEGRAM_LOGIN_CLIENT_SECRET", "").strip()
TELEGRAM_OIDC_ISSUER       = os.getenv("TELEGRAM_LOGIN_ISSUER", "").strip()
TELEGRAM_OIDC_JWKS_URL     = os.getenv("TELEGRAM_LOGIN_JWKS_URL", "").strip()
TELEGRAM_OIDC_AUTHORIZE_URL= os.getenv("TELEGRAM_LOGIN_AUTHORIZE_URL", "").strip()
TELEGRAM_OIDC_AUDIENCE     = os.getenv("TELEGRAM_LOGIN_AUDIENCE", "").strip()


def normalize_telegram_bot_username(value: str | None) -> str:
    candidate = str(value or "").strip().lstrip("@")
    return candidate or "TaliTradeBot"


def normalize_hostname(value: str | None, default: str = "") -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return default
    parsed = urlparse(raw if "://" in raw else f"//{raw}")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    return host or default


def normalize_telegram_login_domain(value: str | None) -> str:
    host = normalize_hostname(value, "www.talitrade.com")
    if host == "talitrade.com":
        return "www.talitrade.com"
    return host


TELEGRAM_BOT_USERNAME_RAW  = os.getenv("TELEGRAM_BOT_USERNAME", "TaliTradeBot")
TELEGRAM_LOGIN_DOMAIN_RAW  = os.getenv("TELEGRAM_LOGIN_DOMAIN", "www.talitrade.com")
TELEGRAM_BOT_USERNAME      = normalize_telegram_bot_username(TELEGRAM_BOT_USERNAME_RAW)
TELEGRAM_LOGIN_DOMAIN      = normalize_telegram_login_domain(TELEGRAM_LOGIN_DOMAIN_RAW)


def telegram_oidc_enabled() -> bool:
    if TELEGRAM_OIDC_MODE == "legacy_widget":
        return False
    return bool(TELEGRAM_OIDC_CLIENT_ID and TELEGRAM_OIDC_JWKS_URL and TELEGRAM_OIDC_ISSUER and TELEGRAM_OIDC_AUTHORIZE_URL)


def telegram_auth_mode() -> str:
    return "oidc" if telegram_oidc_enabled() else "legacy_widget"


def resolved_oidc_authorize_host() -> str:
    return normalize_hostname(TELEGRAM_OIDC_AUTHORIZE_URL, "")


def sanitize_connector_config_payload(connector_type: str, payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    spec = connector_config_spec(connector_type)
    allowed_non_secret = set(spec.get("non_secret_fields") or [])
    allowed_secret = set(spec.get("secret_fields") or [])
    non_secret = {k: v for k, v in (payload.get("non_secret_config") or {}).items() if k in allowed_non_secret}
    secret = {k: v for k, v in (payload.get("secret_config") or {}).items() if k in allowed_secret}
    return non_secret, secret


def build_auth_success_payload(tg_user_id: str, username: str | None, first_name: str | None,
                               last_name: str | None, photo_url: str | None, accounts: list[dict]) -> dict:
    issued_at = datetime.utcnow()
    expires_at = issued_at + timedelta(seconds=DEFAULT_SESSION_TTL_SECONDS)
    access_token = create_session_token(tg_user_id)
    return {
        "ok": True,
        "access_token": access_token,
        "token_type": "bearer",
        "expires_at": expires_at.isoformat() + "Z",
        "user": {
            "telegramUserId": tg_user_id,
            "username": username,
            "firstName": first_name,
            "lastName": last_name,
            "photoUrl": photo_url,
        },
        "accounts": [
            {
                "accountId": a["account_id"],
                "broker": a["broker"],
                "accountType": a["account_type"],
                "accountSize": a["account_size"],
                "label": a["label"],
            }
            for a in accounts
        ],
    }


def get_authenticated_telegram_user_id(token: str | None = Depends(get_bearer_token)) -> str | None:
    if not token:
        return None
    payload = decode_session_token(token)
    return str(payload["sub"])


def get_required_telegram_user_id(token: str | None = Depends(get_bearer_token)) -> str:
    if not token:
        raise HTTPException(status_code=401, detail="Missing authenticated session")
    payload = decode_session_token(token)
    return str(payload["sub"])



def _coerce_telegram_profile_from_claims(claims: dict[str, Any]) -> dict[str, Any]:
    sub = claims.get("sub") or claims.get("user_id") or claims.get("id")
    if sub is None:
        raise ValueError("oidc_missing_sub")
    profile = claims.get("telegram_user") if isinstance(claims.get("telegram_user"), dict) else {}
    user_obj = claims.get("user") if isinstance(claims.get("user"), dict) else {}
    merged = {**profile, **user_obj}
    first_name = merged.get("first_name") or claims.get("given_name") or claims.get("first_name")
    last_name = merged.get("last_name") or claims.get("family_name") or claims.get("last_name")
    username = merged.get("username") or claims.get("preferred_username") or claims.get("username")
    photo_url = merged.get("photo_url") or claims.get("picture") or claims.get("photo_url")
    return {
        "id": str(sub),
        "username": username,
        "first_name": first_name,
        "last_name": last_name,
        "photo_url": photo_url,
    }


def verify_telegram_oidc_id_token(id_token: str, nonce: str | None = None) -> dict[str, Any]:
    if not telegram_oidc_enabled():
        raise ValueError("oidc_not_enabled")
    try:
        jwks_client = PyJWKClient(TELEGRAM_OIDC_JWKS_URL)
        signing_key = jwks_client.get_signing_key_from_jwt(id_token)
        claims = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256", "RS384", "RS512", "ES256", "ES384", "ES512"],
            audience=TELEGRAM_OIDC_AUDIENCE or TELEGRAM_OIDC_CLIENT_ID,
            issuer=TELEGRAM_OIDC_ISSUER,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except Exception as exc:
        logger.warning("Telegram OIDC verification failed: %s", exc)
        raise ValueError("oidc_invalid_token") from exc
    if nonce and claims.get("nonce") and claims.get("nonce") != nonce:
        raise ValueError("oidc_nonce_mismatch")
    return claims

# ─── Phase / rule tables ──────────────────────────────────────────────────────
PHASE_RULES = {
    "2_step_phase1": {
        "label": "2-Step Phase 1 (Student)",
        "is_master": False, "profit_target_pct": 8.0, "min_trading_days": 3,
        "daily_loss_pct": 5.0, "max_loss_pct": 10.0,
        "next_phase": "2_step_phase2", "payout_eligible": False,
    },
    "2_step_phase2": {
        "label": "2-Step Phase 2 (Practitioner)",
        "is_master": False, "profit_target_pct": 5.0, "min_trading_days": 3,
        "daily_loss_pct": 5.0, "max_loss_pct": 10.0,
        "next_phase": "master", "payout_eligible": False,
    },
    "2_step_pro_phase1": {
        "label": "2-Step Pro Phase 1 (Student)",
        "is_master": False, "profit_target_pct": 6.0, "min_trading_days": 1,
        "daily_loss_pct": 3.0, "max_loss_pct": 6.0,
        "next_phase": "2_step_pro_phase2", "payout_eligible": False,
    },
    "2_step_pro_phase2": {
        "label": "2-Step Pro Phase 2 (Practitioner)",
        "is_master": False, "profit_target_pct": 6.0, "min_trading_days": 1,
        "daily_loss_pct": 3.0, "max_loss_pct": 6.0,
        "next_phase": "master", "payout_eligible": False,
    },
    "1_step_phase1": {
        "label": "1-Step Phase 1 (Student)",
        "is_master": False, "profit_target_pct": 10.0, "min_trading_days": 3,
        "daily_loss_pct": 3.0, "max_loss_pct": 6.0,
        "next_phase": "master", "payout_eligible": False,
    },
    "zero": {
        "label": "Zero Challenge (Master)",
        "is_master": True, "profit_target_pct": None, "min_trading_days": 7,
        "daily_loss_pct": 3.0, "max_loss_pct": 5.0,
        "trailing_loss": True, "consistency_score_pct": 15.0, "safety_cushion_pct": 3.0,
        "next_phase": None, "payout_eligible": True,
        "min_payout_pct": 1.0, "payout_split": 0.95,
        "reward_splits": {"bi_weekly": 95},
    },
    "2_step_master": {
        "label": "Master Funded",
        "is_master": True, "profit_target_pct": None, "min_trading_days": 5,
        "daily_loss_pct": 5.0, "max_loss_pct": 10.0,
        "next_phase": None, "payout_eligible": True,
        "min_payout_pct": 2.0, "payout_split": 0.80,
        "reward_splits": {"weekly": 60, "bi_weekly": 80, "monthly": 100, "on_demand": 90},
        "consistency_score_pct": 35.0,
    },
    "2_step_pro_master": {
        "label": "Master Funded (2-Step Pro)",
        "is_master": True, "profit_target_pct": None, "min_trading_days": 5,
        "daily_loss_pct": 3.0, "max_loss_pct": 6.0,
        "next_phase": None, "payout_eligible": True,
        "min_payout_pct": 1.0, "payout_split": 0.80,
        "reward_splits": {"weekly": 80, "daily": 80},
    },
}


PHASE_ALIASES = {
    "2step_eval": "2_step_phase1",
    "2step_master": "2_step_master",
    "2steppro_eval": "2_step_pro_phase1",
    "2steppro_master": "2_step_pro_master",
    "zero_master": "zero",
}


def get_phase_rules(account_type: str | None) -> dict | None:
    key = (account_type or "").strip().lower().replace(" ", "_").replace("-", "_")
    return PHASE_RULES.get(PHASE_ALIASES.get(key, key))


# ─── DB helpers ───────────────────────────────────────────────────────────────
SCRAPER_FILTER = " AND (source = 'scraper' OR source IS NULL)"


async def ensure_trades_table():
    from app.core.database import engine
    async with engine.begin() as conn:
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS trades (
                id                 SERIAL PRIMARY KEY,
                account_id         TEXT,
                account_type       TEXT,
                account_size       INTEGER,
                symbol             TEXT,
                direction          TEXT,
                volume             FLOAT,
                open_price         FLOAT,
                close_price        FLOAT,
                pnl                FLOAT,
                balance_after      FLOAT,
                equity_after       FLOAT,
                daily_loss_used    FLOAT,
                daily_loss_limit   FLOAT,
                overall_loss_used  FLOAT,
                overall_loss_limit FLOAT,
                closed_at          TIMESTAMPTZ,
                logged_at          TIMESTAMPTZ DEFAULT NOW(),
                close_occurrence INTEGER NOT NULL DEFAULT 0 CHECK (close_occurrence >= 0),
                source             TEXT
            )
        """))
    try:
        async with engine.begin() as conn:
            await conn.execute(text("""
                ALTER TABLE trades
                ADD CONSTRAINT trades_dedup
                UNIQUE (account_id, symbol, direction, closed_at, pnl, close_occurrence)
            """))
        logger.info("trades_dedup constraint added")
    except Exception:
        pass
    try:
        async with engine.begin() as conn:
            await conn.execute(text("ALTER TABLE trades ADD COLUMN source TEXT"))
        logger.info("trades source column added")
    except Exception:
        pass
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE trades SET source = 'scraper'  WHERE source IS NULL AND balance_after IS NULL"))
        await conn.execute(text("UPDATE trades SET source = 'realtime' WHERE source IS NULL AND balance_after IS NOT NULL"))
        await conn.execute(text("UPDATE trades SET source = 'scraper'  WHERE source IS NULL"))
    try:
        async with engine.begin() as conn:
            await conn.execute(text("ALTER TABLE trades ADD COLUMN telegram_user_id TEXT"))
        logger.info("trades telegram_user_id column added")
    except Exception:
        pass
    logger.info("trades table ready")


async def ensure_users_tables():
    from app.core.database import engine
    async with engine.begin() as conn:
        result = await conn.execute(text("""
            SELECT column_name FROM information_schema.columns
            WHERE table_name = 'users' AND column_name = 'telegram_user_id'
        """))
        col_exists = result.fetchone()
        if not col_exists:
            table_exists = (await conn.execute(text("SELECT to_regclass('public.users') IS NOT NULL"))).scalar()
            if table_exists:
                # Previously this dropped the table (CASCADE) at startup: a schema mismatch deleted every
                # user row and dependent object. Refuse to start instead; an operator must migrate it.
                raise RuntimeError("users table exists without a telegram_user_id column; refusing to drop it. "
                                   "Migrate or rename the legacy table manually, then restart.")
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS users (
                telegram_user_id    TEXT PRIMARY KEY,
                telegram_username   TEXT,
                first_name          TEXT,
                last_name           TEXT,
                photo_url           TEXT,
                created_at          TIMESTAMPTZ DEFAULT NOW(),
                last_seen_at        TIMESTAMPTZ DEFAULT NOW()
            )
        """))
        await conn.execute(text(challenge_companion.SCHEMA))
    async with engine.begin() as conn:
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS prop_accounts (
                id               SERIAL PRIMARY KEY,
                telegram_user_id TEXT NOT NULL,
                account_id       TEXT NOT NULL,
                broker           TEXT NOT NULL DEFAULT 'fundingpips',
                account_type     TEXT,
                account_size     INTEGER,
                label            TEXT,
                is_active        BOOLEAN DEFAULT TRUE,
                created_at       TIMESTAMPTZ DEFAULT NOW(),
                UNIQUE(telegram_user_id, account_id)
            )
        """))
        await conn.execute(text("ALTER TABLE prop_accounts ADD COLUMN IF NOT EXISTS is_primary BOOLEAN DEFAULT FALSE"))
        await conn.execute(text("""
            WITH first_account AS (
                SELECT telegram_user_id, MIN(id) AS id
                FROM prop_accounts
                WHERE is_active = TRUE
                GROUP BY telegram_user_id
            )
            UPDATE prop_accounts pa
            SET is_primary = TRUE
            FROM first_account fa
            WHERE pa.id = fa.id
              AND NOT EXISTS (
                  SELECT 1
                  FROM prop_accounts p2
                  WHERE p2.telegram_user_id = pa.telegram_user_id
                    AND p2.is_active = TRUE
                    AND p2.is_primary = TRUE
              )
        """))
    logger.info("users + prop_accounts tables ready")


async def ensure_discipline_tables():
    """Discipline Phase 1 tables (additive, IF NOT EXISTS). Created whether or not TALITRADE_DISCIPLINE
    is on, so turning the feature on or off never needs a schema step and never deletes saved data."""
    from app.core.database import engine
    from app.services import discipline
    async with engine.begin() as conn:
        await discipline.ensure_schema(conn)


async def ensure_waitlist_table():
    from app.core.database import engine
    async with engine.begin() as conn:
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS waitlist (
                id                SERIAL PRIMARY KEY,
                telegram_username TEXT UNIQUE NOT NULL,
                joined_at         TIMESTAMPTZ DEFAULT NOW()
            )
        """))
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS verified_waitlist (
            telegram_user_id TEXT PRIMARY KEY, joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
    logger.info("waitlist table ready")


async def ensure_demo_scores_table():
    from app.core.database import engine
    async with engine.begin() as conn:
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS demo_scores (
                telegram_user_id   TEXT PRIMARY KEY,
                telegram_username  TEXT NOT NULL,
                photo_url          TEXT,
                best_pnl           FLOAT NOT NULL DEFAULT 0,
                updated_at         TIMESTAMPTZ DEFAULT NOW()
            )
        """))
    logger.info("demo_scores table ready")


async def db_upsert_user(tg_data: dict) -> dict:
    from app.core.database import engine
    tg_id = str(tg_data.get("id", ""))
    async with engine.begin() as conn:
        await conn.execute(text("""
            INSERT INTO users (telegram_user_id, telegram_username, first_name, last_name, photo_url, last_seen_at)
            VALUES (:tg_id, :username, :first_name, :last_name, :photo_url, NOW())
            ON CONFLICT (telegram_user_id) DO UPDATE SET
                telegram_username = EXCLUDED.telegram_username,
                first_name        = EXCLUDED.first_name,
                last_name         = EXCLUDED.last_name,
                photo_url         = COALESCE(EXCLUDED.photo_url, users.photo_url),
                last_seen_at      = NOW()
        """), {
            "tg_id":      tg_id,
            "username":   tg_data.get("username"),
            "first_name": tg_data.get("first_name"),
            "last_name":  tg_data.get("last_name"),
            "photo_url":  tg_data.get("photo_url"),
        })
        result = await conn.execute(
            text("SELECT * FROM users WHERE telegram_user_id = :tg_id"),
            {"tg_id": tg_id}
        )
        return dict(result.mappings().first() or {})


async def db_get_user_accounts(telegram_user_id: str) -> list:
    from app.core.database import engine
    async with engine.connect() as conn:
        result = await conn.execute(
            text("""
                WITH canonical_accounts AS (
                    SELECT
                        ta.id AS id,
                        ta.user_id AS telegram_user_id,
                        ta.external_account_id AS account_id,
                        COALESCE(NULLIF(ta.broker_name, ''), ta.connector_type, 'unknown') AS broker,
                        ta.account_type AS account_type,
                        ta.account_size AS account_size,
                        ta.display_label AS label,
                        ta.is_active AS is_active,
                        FALSE AS is_primary,
                        ta.created_at AS created_at,
                        ta.connector_type AS connector_type,
                        'trading_accounts'::text AS source_model
                    FROM trading_accounts ta
                    WHERE ta.user_id = :uid AND ta.is_active = TRUE
                ),
                legacy_fallback AS (
                    SELECT
                        pa.id AS id,
                        pa.telegram_user_id AS telegram_user_id,
                        pa.account_id AS account_id,
                        pa.broker AS broker,
                        pa.account_type AS account_type,
                        pa.account_size AS account_size,
                        pa.label AS label,
                        pa.is_active AS is_active,
                        COALESCE(pa.is_primary, FALSE) AS is_primary,
                        pa.created_at AS created_at,
                        'fundingpips_extension'::text AS connector_type,
                        'prop_accounts_compat'::text AS source_model
                    FROM prop_accounts pa
                    WHERE pa.telegram_user_id = :uid
                      AND pa.is_active = TRUE
                      AND NOT EXISTS (
                          SELECT 1
                          FROM canonical_accounts ca
                          WHERE ca.account_id = pa.account_id
                      )
                      -- never list what the user explicitly disconnected or removed
                      AND NOT EXISTS (
                          SELECT 1 FROM connector_lifecycle cl
                          WHERE cl.user_id = pa.telegram_user_id AND cl.connector_type = 'fundingpips_extension'
                            AND cl.user_disconnected_at IS NOT NULL
                      )
                      AND NOT EXISTS (
                          SELECT 1 FROM trading_accounts tr
                          WHERE tr.user_id = pa.telegram_user_id AND tr.connector_type = 'fundingpips_extension'
                            AND tr.external_account_id = pa.account_id AND tr.user_removed_at IS NOT NULL
                      )
                )
                SELECT *
                FROM (
                    SELECT * FROM canonical_accounts
                    UNION ALL
                    SELECT * FROM legacy_fallback
                ) merged_accounts
                ORDER BY created_at DESC NULLS LAST, account_id
            """),
            {"uid": telegram_user_id}
        )
        return [dict(r) for r in result.mappings().all()]


async def db_get_connectors_overview(telegram_user_id: str) -> list:
    from app.core.database import engine
    async with engine.connect() as conn:
        result = await conn.execute(text("""
            WITH latest_snapshots AS (
                SELECT trading_account_id, MAX(snapshot_time) AS last_snapshot_at
                FROM account_snapshots
                GROUP BY trading_account_id
            ),
            latest_trades AS (
                -- trades rows are keyed by the external account id (ownership-enforced); the table has no
                -- trading_account_id or close_time column, so joining on those failed on any fresh schema.
                SELECT account_id, MAX(COALESCE(closed_at, logged_at)) AS last_trade_at
                FROM trades
                WHERE account_id IS NOT NULL
                GROUP BY account_id
            ),
            latest_events AS (
                SELECT trading_account_id, MAX(event_time) AS last_event_at
                FROM connector_events
                WHERE trading_account_id IS NOT NULL
                GROUP BY trading_account_id
            ),
            canonical_accounts AS (
                SELECT
                    ta.id,
                    ta.connector_type,
                    COALESCE(NULLIF(ta.broker_name, ''), ta.connector_type) AS broker_name,
                    ta.external_account_id,
                    ta.display_label,
                    ta.account_type,
                    ta.account_size,
                    ta.metadata,
                    ta.is_active,
                    ta.created_at,
                    GREATEST(
                        COALESCE(ls.last_snapshot_at, 'epoch'::timestamptz),
                        COALESCE(lt.last_trade_at, 'epoch'::timestamptz),
                        COALESCE(le.last_event_at, 'epoch'::timestamptz),
                        ta.updated_at
                    ) AS last_activity_at,
                    ls.last_snapshot_at
                FROM trading_accounts ta
                LEFT JOIN latest_snapshots ls ON ls.trading_account_id = ta.id
                LEFT JOIN latest_trades lt ON lt.account_id = ta.external_account_id
                LEFT JOIN latest_events le ON le.trading_account_id = ta.id
                WHERE ta.user_id = :uid AND ta.is_active = TRUE
            ),
            legacy_only_accounts AS (
                SELECT
                    pa.id AS id,
                    'fundingpips_extension'::TEXT AS connector_type,
                    COALESCE(NULLIF(pa.broker, ''), 'fundingpips') AS broker_name,
                    pa.account_id AS external_account_id,
                    pa.label AS display_label,
                    pa.account_type,
                    pa.account_size,
                    '{}'::jsonb AS metadata,
                    pa.is_active,
                    pa.created_at,
                    pa.created_at AS last_activity_at,
                    NULL::TIMESTAMPTZ AS last_snapshot_at
                FROM prop_accounts pa
                WHERE pa.telegram_user_id = :uid
                  AND pa.is_active = TRUE
                  AND NOT EXISTS (
                      SELECT 1
                      FROM canonical_accounts ca
                      WHERE ca.external_account_id = pa.account_id
                  )
            ),
            account_rows AS (
                SELECT * FROM canonical_accounts
                UNION ALL
                SELECT * FROM legacy_only_accounts
            ),
            lifecycle AS (
                SELECT *
                FROM connector_lifecycle
                WHERE user_id = :uid
            ),
            tradingview_connections AS (
                SELECT trading_account_id, activation_state, last_event_at
                FROM tradingview_webhook_connections
                WHERE user_id = :uid
            )
            SELECT
                ar.*,
                lc.status AS lifecycle_status,
                lc.is_connected AS lifecycle_is_connected,
                lc.last_sync_at AS lifecycle_last_sync_at,
                lc.last_activity_at AS lifecycle_last_activity_at,
                lc.last_error AS lifecycle_last_error,
                lc.last_error_at AS lifecycle_last_error_at,
                tvc.activation_state AS tv_activation_state,
                tvc.last_event_at AS tv_last_event_at
            FROM account_rows ar
            LEFT JOIN lifecycle lc
              ON lc.connector_type = ar.connector_type
            LEFT JOIN tradingview_connections tvc
              ON tvc.trading_account_id = ar.id
            ORDER BY connector_type, created_at DESC NULLS LAST, id DESC
        """), {"uid": telegram_user_id})

        grouped: dict[str, dict[str, Any]] = {}
        for row in result.mappings().all():
            connector = row["connector_type"] or "manual"
            if connector not in grouped:
                grouped[connector] = {
                    "connector_type": connector,
                    "status": "connected",
                    "is_connected": True,
                    "current_sync_state": None,
                    "current_sync_run_id": None,
                    "current_sync_retry_count": 0,
                    "next_retry_at": None,
                    "last_activity_at": None,
                    "last_sync_at": None,
                    "last_error": None,
                    "last_error_at": None,
                    "account_count": 0,
                    "accounts": [],
                    "provider_state": None,
                    "last_validated_at": None,
                    "recent_events": [],
                }

            connector_obj = grouped[connector]
            connector_obj["account_count"] += 1
            connector_obj["accounts"].append({
                "id": row["id"],
                "external_account_id": row["external_account_id"],
                "display_label": row["display_label"],
                "broker_name": row["broker_name"],
                "account_type": row["account_type"],
                "account_size": row["account_size"],
                "metadata": row.get("metadata") or {},
                "is_active": row["is_active"],
                "last_activity_at": row["last_activity_at"],
                "last_sync_at": row["last_snapshot_at"],
                "activation_state": row.get("tv_activation_state"),
                "last_event_at": row.get("tv_last_event_at"),
                "environment": (row.get("metadata") or {}).get("environment"),
                "last_validated_at": (row.get("metadata") or {}).get("last_validated_at"),
                "account_summary": (row.get("metadata") or {}).get("account_summary"),
            })

            activity = row["last_activity_at"]
            sync_at = row["last_snapshot_at"]
            lifecycle_status = row.get("lifecycle_status")
            if lifecycle_status:
                connector_obj["status"] = lifecycle_status
            if row.get("lifecycle_is_connected") is not None:
                connector_obj["is_connected"] = bool(row["lifecycle_is_connected"])
            if row.get("lifecycle_last_sync_at"):
                sync_at = max(sync_at, row["lifecycle_last_sync_at"]) if sync_at else row["lifecycle_last_sync_at"]
            if row.get("lifecycle_last_activity_at"):
                activity = max(activity, row["lifecycle_last_activity_at"]) if activity else row["lifecycle_last_activity_at"]
            if row.get("lifecycle_last_error"):
                connector_obj["last_error"] = row["lifecycle_last_error"]
                connector_obj["last_error_at"] = row["lifecycle_last_error_at"]
            if activity and (connector_obj["last_activity_at"] is None or activity > connector_obj["last_activity_at"]):
                connector_obj["last_activity_at"] = activity
            if sync_at and (connector_obj["last_sync_at"] is None or sync_at > connector_obj["last_sync_at"]):
                connector_obj["last_sync_at"] = sync_at
            if not row["is_active"]:
                connector_obj["status"] = "degraded"
            account_state = (row.get("metadata") or {}).get("provider_state")
            if account_state:
                connector_obj["provider_state"] = account_state
            account_last_validated = (row.get("metadata") or {}).get("last_validated_at")
            if account_last_validated:
                current_last_validated = connector_obj.get("last_validated_at")
                if current_last_validated is None or str(account_last_validated) > str(current_last_validated):
                    connector_obj["last_validated_at"] = account_last_validated
            if row.get("tv_last_event_at"):
                activity = max(activity, row["tv_last_event_at"]) if activity else row["tv_last_event_at"]
                if connector_obj["last_activity_at"] is None or activity > connector_obj["last_activity_at"]:
                    connector_obj["last_activity_at"] = activity

        lifecycle_only = await conn.execute(text("""
            SELECT connector_type, status, is_connected, last_sync_at, last_activity_at, last_error, last_error_at, metadata
            FROM connector_lifecycle
            WHERE user_id = :uid
        """), {"uid": telegram_user_id})
        for row in lifecycle_only.mappings().all():
            connector = row["connector_type"] or "manual"
            if connector in grouped:
                continue
            grouped[connector] = {
                "connector_type": connector,
                "status": row["status"] or "disconnected",
                "is_connected": bool(row["is_connected"]),
                "current_sync_state": None,
                "current_sync_run_id": None,
                "current_sync_retry_count": 0,
                "next_retry_at": None,
                "last_activity_at": row["last_activity_at"],
                "last_sync_at": row["last_sync_at"],
                "last_error": row["last_error"],
                "last_error_at": row["last_error_at"],
                "account_count": 0,
                "accounts": [],
                "provider_state": (row.get("metadata") or {}).get("provider_state"),
                "last_validated_at": (row.get("metadata") or {}).get("last_validated_at"),
                "recent_events": [],
            }

        latest_runs = await conn.execute(text("""
            SELECT DISTINCT ON (connector_type)
                id,
                connector_type,
                status,
                retry_count,
                next_retry_at,
                created_at
            FROM connector_sync_runs
            WHERE user_id = :uid
            ORDER BY connector_type, created_at DESC
        """), {"uid": telegram_user_id})
        for row in latest_runs.mappings().all():
            connector = row["connector_type"] or "manual"
            if connector not in grouped:
                grouped[connector] = {
                    "connector_type": connector,
                    "status": "disconnected",
                    "is_connected": False,
                    "current_sync_state": None,
                    "current_sync_run_id": None,
                    "current_sync_retry_count": 0,
                    "next_retry_at": None,
                    "last_activity_at": None,
                    "last_sync_at": None,
                    "last_error": None,
                    "last_error_at": None,
                    "account_count": 0,
                    "accounts": [],
                    "recent_events": [],
                    "last_validated_at": None,
                }
            grouped[connector]["current_sync_state"] = row["status"]
            grouped[connector]["current_sync_run_id"] = row["id"]
            grouped[connector]["current_sync_retry_count"] = row["retry_count"] or 0
            grouped[connector]["next_retry_at"] = row["next_retry_at"]

        recent_events = await conn.execute(text("""
            SELECT connector_type, event_type, event_payload, event_time
            FROM connector_events
            WHERE user_id = :uid
              AND connector_type = 'tradingview_webhook'
            ORDER BY event_time DESC
            LIMIT 20
        """), {"uid": telegram_user_id})
        for row in recent_events.mappings().all():
            connector = row["connector_type"] or "manual"
            if connector not in grouped:
                continue
            connector_events = grouped[connector]["recent_events"]
            if len(connector_events) >= 5:
                continue
            payload = row.get("event_payload") or {}
            connector_events.append({
                "event_type": row["event_type"],
                "received_at": row["event_time"],
                "symbol": payload.get("symbol"),
                "timeframe": payload.get("timeframe"),
                "title": payload.get("title"),
                "message": payload.get("message"),
                "validity_status": payload.get("validity_status") or "valid",
            })

    connectors = list(grouped.values())
    for connector in connectors:
        config_row = await get_connector_config(telegram_user_id, connector["connector_type"])
        connector["config_status"] = (config_row or {}).get("status", "not_configured")
        connector["has_config"] = bool(config_row)
        connector["configured_secret_fields"] = (config_row or {}).get("configured_secret_fields", [])
        connector["config_validation_error"] = (config_row or {}).get("validation_error")
    return connectors


async def db_link_account(telegram_user_id: str, account_id: str, account_type: str = None,
                           account_size: int = None, label: str = None, broker: str = "fundingpips", *, conn=None):
    """Link (or re-link) an extension account. The canonical row is written first, in the same transaction, so
    a refusal (ConnectorDisconnectedError: the user disconnected or removed it, and this is not their explicit
    reconnect) leaves the legacy row untouched too."""
    from app.core.database import engine
    async with (engine.begin() if conn is None else nullcontext(conn)) as conn:
        await upsert_trading_account({
            "user_id": telegram_user_id,
            "connector_type": "fundingpips_extension",
            "broker_name": broker,
            "external_account_id": account_id,
            "display_label": label,
            "account_type": account_type,
            "account_size": account_size,
            "metadata": {"compat_source": "prop_accounts"},
        }, conn=conn)
        await conn.execute(text("""
            INSERT INTO prop_accounts (telegram_user_id, account_id, broker, account_type, account_size, label)
            VALUES (:uid, :acct_id, :broker, :acct_type, :acct_size, :label)
            ON CONFLICT (telegram_user_id, account_id) DO UPDATE SET
                account_type = COALESCE(EXCLUDED.account_type, prop_accounts.account_type),
                account_size = COALESCE(EXCLUDED.account_size, prop_accounts.account_size),
                label        = COALESCE(EXCLUDED.label, prop_accounts.label),
                is_active    = TRUE
        """), {
            "uid":       telegram_user_id,
            "acct_id":   account_id,
            "broker":    broker,
            "acct_type": account_type,
            "acct_size": account_size,
            "label":     label,
        })
        await conn.execute(text("""
            UPDATE prop_accounts
            SET is_primary = TRUE
            WHERE telegram_user_id = :uid
              AND account_id = :acct_id
              AND NOT EXISTS (
                  SELECT 1
                  FROM prop_accounts p2
                  WHERE p2.telegram_user_id = :uid
                    AND p2.is_active = TRUE
                    AND COALESCE(p2.is_primary, FALSE) = TRUE
              )
        """), {"uid": telegram_user_id, "acct_id": account_id})


async def backfill_legacy_prop_accounts_to_trading_accounts():
    """Startup: give legacy-only accounts their canonical row. Only rows that do not exist yet are created;
    an existing canonical row (active or not) is left as it is, and a disconnected connector is skipped."""
    from app.core.database import engine
    async with engine.connect() as conn:
        result = await conn.execute(text("""
            SELECT pa.telegram_user_id, pa.account_id, pa.broker, pa.account_type, pa.account_size, pa.label
            FROM prop_accounts pa
            WHERE pa.is_active = TRUE
              AND NOT EXISTS (SELECT 1 FROM trading_accounts ta WHERE ta.user_id = pa.telegram_user_id
                              AND ta.connector_type = 'fundingpips_extension' AND ta.external_account_id = pa.account_id)
        """))
        rows = result.mappings().all()

    # The selection above is only a candidate list. Each candidate is re-checked and created in its own
    # transaction under the user's FundingPips lifecycle lock (the lock disconnect, "Remove account", linking
    # and hydration take), with an atomic insert-only write: a row another process created meanwhile is never
    # overwritten, an account removed or disconnected meanwhile is skipped, and an id owned by another user is
    # never reassigned. A failure rolls back only that account; the next startup retries it. Any error other
    # than these expected skips still fails the startup step.
    created = skipped = 0
    for row in rows:
        try:
            if await _backfill_one_legacy_account(row):
                created += 1
            else:
                skipped += 1
        except (ConnectorDisconnectedError, AccountOwnershipError):
            skipped += 1
    if rows:
        logger.info("Legacy account backfill: candidates=%s created=%s skipped=%s", len(rows), created, skipped)


async def _backfill_one_legacy_account(row) -> bool:
    """True when the canonical row was created; False when it is no longer eligible."""
    from app.core.database import engine
    uid = row["telegram_user_id"]
    async with engine.begin() as conn:
        await lock_connector_lifecycle(conn, uid, "fundingpips_extension")
        still_active = (await conn.execute(text(
            "SELECT 1 FROM prop_accounts WHERE telegram_user_id = :uid AND account_id = :acct AND is_active = TRUE"),
            {"uid": uid, "acct": row["account_id"]})).first()
        if not still_active:
            return False
        return await _backfill_insert(conn, row) is not None


async def _backfill_insert(conn, row):
    return await upsert_trading_account({
        "user_id": row["telegram_user_id"],
        "connector_type": "fundingpips_extension",
        "broker_name": row["broker"],
        "external_account_id": row["account_id"],
        "display_label": row["label"],
        "account_type": row["account_type"],
        "account_size": row["account_size"],
        "metadata": {"compat_source": "prop_accounts_backfill"},
    }, conn=conn, insert_only=True)


def verify_telegram_auth(data: dict) -> tuple[bool, str]:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if not token:
        return False, "missing_bot_token"
    check_hash = data.get("hash", "")
    if not isinstance(check_hash, str) or not check_hash:
        return False, "missing_hash"
    data_check = {k: v for k, v in data.items() if k != "hash" and v is not None}
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(data_check.items()))
    secret_key = hashlib.sha256(token.encode()).digest()
    computed   = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    try:
        auth_age = datetime.now(timezone.utc).timestamp() - int(data.get("auth_date", 0))
        if auth_age < -telegram_webapp_auth.FUTURE_SKEW_SECONDS:
            return False, "auth_future"
        if auth_age > telegram_webapp_auth.DEFAULT_MAX_AGE_SECONDS:
            return False, "auth_expired"
    except Exception:
        return False, "invalid_auth_date"
    if not check_hash.isascii() or not hmac.compare_digest(computed, check_hash):
        return False, "hash_mismatch"
    return True, "ok"


def parse_dt(val):
    if val is None or isinstance(val, datetime):
        return val
    try:
        return datetime.fromisoformat(val.replace("Z", "+00:00"))
    except Exception:
        return None


async def db_insert_trade(trade_dict: dict):
    pnl, rejection = validate_trade_pnl(trade_dict.get("pnl"), trade_dict.get("accountSize"))
    if rejection:
        logger.warning("%s", rejection)
        return
    trade_dict = {**trade_dict, "pnl": pnl, "closedAt": parse_dt(trade_dict.get("closedAt"))}
    from app.core.database import engine
    async with engine.begin() as conn:
        await conn.execute(text("""
            INSERT INTO trades (
                account_id, account_type, account_size,
                symbol, direction, volume, open_price, close_price, pnl,
                balance_after, equity_after,
                daily_loss_used, daily_loss_limit,
                overall_loss_used, overall_loss_limit, closed_at, source
            ) VALUES (
                :accountId, :accountType, :accountSize,
                :symbol, :direction, :volume, :openPrice, :closePrice, :pnl,
                :balanceAfter, :equityAfter,
                :dailyLossUsed, :dailyLossLimit,
                :overallLossUsed, :overallLossLimit, :closedAt, :source
            )
            ON CONFLICT DO NOTHING
        """), {k: trade_dict.get(k) for k in [
            "accountId", "accountType", "accountSize", "symbol", "direction", "volume",
            "openPrice", "closePrice", "pnl", "balanceAfter", "equityAfter",
            "dailyLossUsed", "dailyLossLimit", "overallLossUsed", "overallLossLimit",
            "closedAt", "source",
        ]})


async def db_get_trades(
    account_id: str = None, limit: int = 50, offset: int = 0,
    order: str = "desc", source: str = "scraper", account_ids: list | None = None
) -> list:
    from app.core.database import engine
    order_sql     = "ASC" if order.lower() == "asc" else "DESC"
    source_clause = "" if not source or source == "all" \
        else f" AND (source = :src OR (source IS NULL AND :src = 'scraper'))"
    params: dict  = {"l": limit, "o": offset}
    if source and source != "all":
        params["src"] = source
    async with engine.connect() as conn:
        if account_ids is not None:
            where = f"account_id = ANY(CAST(:ids AS text[])){source_clause}"
            params["ids"] = [str(a) for a in account_ids]
        else:
            where = f"account_id=:a{source_clause}" if account_id else f"1=1{source_clause}"
            if account_id:
                params["a"] = account_id
        result = await conn.execute(
            text(f"SELECT * FROM trades WHERE {where} "
                 f"ORDER BY COALESCE(closed_at, logged_at) {order_sql} LIMIT :l OFFSET :o"),
            params,
        )
        return [dict(r) for r in result.mappings().all()]


async def db_get_trade_stats(account_id: str = None, account_ids: list | None = None) -> dict:
    from app.core.database import engine
    where  = "account_id=:a" if account_id else "1=1"
    params = {"a": account_id} if account_id else {}
    if account_ids is not None:
        where  = "account_id = ANY(CAST(:ids AS text[]))"
        params = {"ids": [str(a) for a in account_ids]}
    async with engine.connect() as conn:
        result = await conn.execute(
            text(f"SELECT COUNT(*) as total, MIN(closed_at) as oldest FROM trades WHERE {where}"),
            params,
        )
        row = result.mappings().one_or_none()
        if not row:
            return {"total": 0, "oldest_trade_date": None}
        oldest = row["oldest"]
        if oldest and hasattr(oldest, "isoformat"):
            oldest = oldest.isoformat()
        return {"total": row["total"] or 0, "oldest_trade_date": oldest}


async def db_get_trades_for_date(target_date: str, account_id: str = None) -> list:
    from app.core.database import engine
    parsed = date.fromisoformat(target_date)
    where  = f"account_id=:a AND logged_at::date=:d{SCRAPER_FILTER}" if account_id \
             else f"logged_at::date=:d{SCRAPER_FILTER}"
    params = {"d": parsed}
    if account_id:
        params["a"] = account_id
    async with engine.connect() as conn:
        result = await conn.execute(
            text(f"SELECT * FROM trades WHERE {where} ORDER BY COALESCE(closed_at, logged_at) ASC"),
            params,
        )
        return [dict(r) for r in result.mappings().all()]


async def db_get_trades_today(account_id: str = None) -> list:
    return await db_get_trades_for_date(date.today().isoformat(), account_id)


async def db_count_trading_days(account_id: str = None) -> int:
    from app.core.database import engine
    where  = f"account_id=:a{SCRAPER_FILTER}" if account_id else f"1=1{SCRAPER_FILTER}"
    params = {"a": account_id} if account_id else {}
    async with engine.connect() as conn:
        result = await conn.execute(
            text(f"SELECT COUNT(DISTINCT COALESCE(closed_at, logged_at)::date) FROM trades WHERE {where}"),
            params,
        )
        return result.scalar() or 0


async def db_get_green_streak(account_id: str = None) -> int:
    streak     = 0
    check_date = date.today()
    for _ in range(30):
        rows = await db_get_trades_for_date(check_date.isoformat(), account_id)
        if not rows:
            check_date -= timedelta(days=1)
            continue
        if sum((r.get("pnl") or 0) for r in rows) > 0:
            streak     += 1
            check_date -= timedelta(days=1)
        else:
            break
    return streak


def limit_usage_percent(used, limit) -> int | None:
    """Whole-number share of a loss limit that has been used, or None when the limit is not known.
    No default limit is ever assumed: a percentage of an invented limit would look like a confirmed
    rule reading (this is how a figure such as -1259% could appear)."""
    try:
        used_f, limit_f = float(used if used is not None else 0), float(limit)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(used_f) or not math.isfinite(limit_f) or limit_f <= 0:
        return None
    return round(used_f / limit_f * 100)


def limit_usage_text(label: str, used, limit) -> str:
    pct = limit_usage_percent(used, limit)
    return f"{label}: {pct}%" if pct is not None else f"{label}: limit not confirmed"


def row_to_trade(row: dict) -> dict:
    def iso(v): return v.isoformat() if v and hasattr(v, "isoformat") else v
    pnl         = row.get("pnl") or 0
    daily_used  = row.get("daily_loss_used")  or 0
    daily_limit = row.get("daily_loss_limit")
    return {
        "accountId":        row.get("account_id"),
        "accountType":      row.get("account_type"),
        "accountSize":      row.get("account_size"),
        "symbol":           row.get("symbol"),
        "direction":        row.get("direction"),
        "volume":           row.get("volume"),
        "openPrice":        row.get("open_price"),
        "closePrice":       row.get("close_price"),
        "pnl":              pnl,
        "balanceAfter":     row.get("balance_after"),
        "equityAfter":      row.get("equity_after"),
        "dailyLossUsed":    daily_used,
        "dailyLossLimit":   daily_limit,
        "overallLossUsed":  row.get("overall_loss_used"),
        "overallLossLimit": row.get("overall_loss_limit"),
        "dailyPct":         limit_usage_percent(daily_used, daily_limit),
        "closedAt":         iso(row.get("closed_at")),
        "loggedAt":         iso(row.get("logged_at")),
        "source":           row.get("source") or "scraper",
    }


# ─── Payout eligibility ───────────────────────────────────────────────────────
def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _positive(value) -> bool:
    return _is_number(value) and value > 0


async def evaluate_payout_eligibility(acct_id: str, acct: dict) -> dict:
    account_type = acct.get("accountType", "")
    overall      = acct.get("overallLoss") or {}
    daily        = acct.get("dailyLoss")   or {}
    rules = get_phase_rules(account_type)
    daily_pct = daily.get("pct")
    overall_pct = overall.get("pct")
    inputs = {
        "account_type": rules is not None,
        "account_size": _positive(acct.get("accountSize")),
        "balance": _is_number(acct.get("balance")),
        "loss_limits": _is_number(daily_pct) and _is_number(overall_pct),
    }
    breached = any(_is_number(pct) and pct >= 100 for pct in (daily_pct, overall_pct))
    breach_known = breached or inputs["loss_limits"]
    loss_summary = " | ".join(f"{name} {pct:.0f}%" for name, pct in (("Daily", daily_pct), ("Overall", overall_pct)) if _is_number(pct))
    breach_check = {
        "label": "No rule breach",
        "passed": not breached if breach_known else None,
        "current": loss_summary or "Loss limits not reported",
    }
    account_size = acct.get("accountSize") if inputs["account_size"] else None
    balance = acct.get("balance") if inputs["balance"] else None
    figures_known = inputs["account_size"] and inputs["balance"]
    profit_usd = round(balance - account_size, 2) if figures_known else None
    profit_pct = round((balance - account_size) / account_size * 100, 2) if figures_known else None
    trading_days = await db_count_trading_days(acct_id)

    if rules is None:
        return {
            "accountId": acct_id, "accountType": account_type, "label": "Account type not confirmed",
            "is_master": None, "account_size": account_size, "balance": balance,
            "profit_usd": profit_usd, "profit_pct": profit_pct, "trading_days": trading_days,
            "breached": breached, "breach_known": breach_known, "inputs_known": inputs,
            "all_passed": False, "checks": {"no_breach": breach_check}, "payout": None,
        }

    is_master = rules["is_master"]
    target_pct = rules.get("profit_target_pct")
    target_usd = round(account_size * target_pct / 100, 2) if account_size is not None and target_pct else None
    profit_prog = round(profit_pct / target_pct * 100, 1) if profit_pct is not None and target_pct else None
    min_days = rules.get("min_trading_days", 5)
    days_remaining = max(0, min_days - trading_days)

    checks = {}
    if not is_master and target_pct:
        checks["profit_target"] = {
            "label":    f"Profit target ({target_pct}%)",
            "required": target_usd,
            "current":  profit_usd,
            "pct":      min(100, profit_prog) if profit_prog is not None else None,
            "passed":   (profit_pct >= target_pct) if figures_known else None,
        }
    checks["min_trading_days"] = {
        "label":    f"Minimum trading days ({min_days})",
        "required": min_days, "current": trading_days,
        "pct":      min(100, round(trading_days / min_days * 100)) if min_days else 100,
        "passed":   trading_days >= min_days,
    }
    checks["no_breach"] = breach_check
    # The static phase table and client heartbeat cannot verify account-specific
    # firm terms, feed freshness/provenance or complete criterion coverage.
    # Never accept verification flags supplied by the heartbeat.
    eligibility_verified = False
    all_passed = eligibility_verified and all(inputs.values()) and all(c["passed"] is True for c in checks.values())

    payout_info = None
    if is_master:
        min_payout_pct  = rules.get("min_payout_pct", 2.0)
        payout_split    = rules.get("payout_split", 0.80)
        reward_splits   = rules.get("reward_splits", {})
        payout_eligible = all_passed and figures_known and profit_pct >= min_payout_pct and not breached

        payout_amount = round(profit_usd * payout_split, 2) if payout_eligible else 0
        consistency_note = None
        if rules.get("trailing_loss") and account_size is not None:
            cs_pct   = rules.get("consistency_score_pct", 15.0)
            cushion  = rules.get("safety_cushion_pct", 3.0)
            consistency_note = {
                "required_pct":       cs_pct,
                "safety_cushion_usd": account_size * cushion / 100,
                "note": f"Biggest winning day ≤{cs_pct}% of total profit. "
                        f"First ${account_size*cushion/100:.0f} ({cushion}%) is safety cushion.",
            }

        payout_info = {
            "eligible":         payout_eligible,
            "profit_usd":       profit_usd,
            "profit_pct":       profit_pct,
            "payout_amount":    payout_amount,
            "payout_split":     int(payout_split * 100),
            "reward_splits":    reward_splits,
            "min_profit_pct":   min_payout_pct,
            "min_profit_usd":   account_size * min_payout_pct / 100 if account_size is not None else None,
            "days_remaining":   days_remaining,
            "trading_days":     trading_days,
            "min_trading_days": min_days,
            "breached":         breached,
            "checks":           checks,
            "is_zero":          bool(rules.get("trailing_loss")),
            "consistency_note": consistency_note,
        }

    return {
        "accountId":       acct_id,
        "accountType":     account_type,
        "label":           rules["label"],
        "is_master":       is_master,
        "balance":         balance,
        "account_size":    account_size,
        "profit_usd":      profit_usd,
        "profit_pct":      profit_pct,
        "target_pct":      target_pct,
        "target_usd":      target_usd,
        "profit_progress": profit_prog,
        "trading_days":    trading_days,
        "min_trading_days":min_days,
        "days_remaining":  days_remaining,
        "breached":        breached,
        "breach_known":    breach_known,
        "inputs_known":    inputs,
        "all_passed":      all_passed,
        "eligibility_verified": eligibility_verified,
        "next_phase":      rules.get("next_phase"),
        "checks":          checks,
        "payout":          payout_info,
    }


def verified_checks_passed(ev: dict) -> bool:
    known = ev.get("inputs_known") or {}
    checks = ev.get("checks") or {}
    return (ev.get("eligibility_verified") is True and ev.get("all_passed") is True
            and ev.get("inputs_available") is True and ev.get("breached") is False
            and ev.get("breach_known") is True and bool(checks)
            and all(known.get(k) is True for k in ("account_type", "account_size", "balance", "loss_limits"))
            and all(c.get("passed") is True for c in checks.values()))


def format_payout_status(ev: dict, short: bool = False) -> str:
    is_master = ev.get("is_master")
    label     = ev.get("label", "Unknown")
    checks    = ev.get("checks", {})
    if (ev.get("inputs_known") or {}).get("account_type") is False:
        return "📋 <b>Account type not confirmed</b>" + ("\n  ❌ BREACHED" if ev.get("breached") else "")
    def ck(p): return "❔" if p is None else "✅" if p else "❌"

    if not is_master:
        target_pct   = ev.get("target_pct")
        profit_pct   = ev.get("profit_pct", 0)
        progress     = ev.get("profit_progress") or 0
        trading_days = ev.get("trading_days", 0)
        min_days     = ev.get("min_trading_days", 5)
        next_phase   = (ev.get("next_phase") or "Master").replace("_", " ").title()
        breached     = ev.get("breached")
        known = ev.get("inputs_known") or {}
        figures_known = known.get("account_size", True) and known.get("balance", True)
        if short:
            target_line = (f"  Target: {profit_pct:.2f}% / {target_pct}%  ({progress:.0f}%)\n" if figures_known
                           else "  Target: not confirmed (account size or balance not reported)\n")
            breach_text = "❌ BREACHED" if breached else "❔ Limits not reported" if ev.get("breach_known") is False else "✅ Clean"
            return (
                f"📋 <b>{label}</b>\n"
                f"{target_line}"
                f"  Days: {trading_days}/{min_days}  |  {breach_text}\n"
                f"  {'🎯 Criteria met! → '+next_phase if verified_checks_passed(ev) else '⏳ In progress'}"
            )
        lines = [f"📋 <b>Phase: {label}</b>  →  Next: {next_phase}\n"]
        if "profit_target" in checks:
            c = checks["profit_target"]
            if c["passed"] is None:
                lines.append(f"  {ck(None)} Profit target: not confirmed (account size or balance not reported)")
            else:
                lines.append(f"  {ck(c['passed'])} Profit target: ${c['current']:+.2f} / ${c['required']:.2f}  ({c['pct']:.0f}%)")
        c = checks.get("min_trading_days", {})
        lines.append(f"  {ck(c.get('passed'))} Trading days: {c.get('current',0)}/{c.get('required',5)}")
        c = checks.get("no_breach", {})
        lines.append(f"  {ck(c.get('passed'))} No breach: {c.get('current','')}")
        if verified_checks_passed(ev):
            lines.append(f"\n  🎯 <b>All criteria met! Ready to advance to {next_phase}.</b>")
        return "\n".join(lines)

    payout       = ev.get("payout") or {}
    eligible = (verified_checks_passed(ev)
                and payout.get("eligible") is True and _positive(payout.get("payout_amount")))
    payout_amt   = payout.get("payout_amount", 0)
    profit_pct   = payout.get("profit_pct", 0)
    min_pct      = payout.get("min_profit_pct", 2)
    trading_days = payout.get("trading_days", 0)
    min_days     = payout.get("min_trading_days", 5)
    split        = payout.get("payout_split", 80)
    breached     = payout.get("breached")
    reward_splits= payout.get("reward_splits", {})
    known = ev.get("inputs_known") or {}
    figures_known = known.get("account_size", True) and known.get("balance", True)
    if short:
        profit_text = f"{profit_pct:.2f}%" if figures_known else "not confirmed"
        amount_text = f"  ${payout_amt:,.2f} ({split}% split)" if eligible else "  amount not confirmed"
        return (
            f"💸 <b>Payout: {'Eligible (TaliTrade calculation). Confirm eligibility with your firm.' if eligible else 'Eligibility not confirmed'}</b>"
            f"{amount_text}\n"
            f"  Profit: {profit_text} | Days: {trading_days}/{min_days}" + (" | ❌ BREACHED" if breached else "")
        )
    lines =[f"💸 <b>{label} — Payout Status</b>\n"]
    if figures_known:
        lines.append(f"  {ck(profit_pct >= min_pct)} Profit ≥{min_pct}%:  {profit_pct:.2f}%  (${payout.get('profit_usd',0):+.2f})")
    else:
        lines.append(f"  {ck(None)} Profit ≥{min_pct}%:  not confirmed (account size or balance not reported)")
    lines.append(f"  {ck(trading_days >= min_days)} Min trading days:  {trading_days}/{min_days}")
    lines.append(f"  {ck(None if ev.get('breach_known') is False else not breached)} No rule breach")
    if eligible and payout.get("is_zero") and payout.get("consistency_note"):
        cn = payout["consistency_note"]
        lines.append(f"\n  ℹ️ Consistency: biggest day ≤{cn['required_pct']}% of total profit")
        lines.append(f"  ℹ️ Safety cushion: ${cn['safety_cushion_usd']:.0f} cannot be requested")
    if eligible and reward_splits:
        splits_str = "  |  ".join([f"{k.replace('_',' ').title()}: {v}%" for k, v in reward_splits.items()])
        lines.append(f"\n  📅 Reward splits: {splits_str}")
    if eligible:
        lines.append(f"\n  ✅ <b>Eligible (TaliTrade calculation). Confirm eligibility with your firm.</b>")
        lines.append(f"  Estimated ({split}% split): <b>${payout_amt:,.2f}</b>")
    else:
        blockers = []
        if not figures_known:       blockers.append("Account size or balance not reported")
        elif profit_pct < min_pct:  blockers.append(f"Need {min_pct - profit_pct:.2f}% more profit")
        if trading_days < min_days: blockers.append(f"{min_days - trading_days} more trading day(s)")
        if breached:                blockers.append("Rule breach detected")
        elif ev.get("breach_known") is False: blockers.append("Loss limits not confirmed")
        lines.append(f"\n  ⏳ Eligibility not confirmed. {' · '.join(blockers)}")
    return "\n".join(lines)


# ─── App + middleware ─────────────────────────────────────────────────────────
async def _run_schema_steps(step):
    """Every startup schema/backfill step. Called only while holding the cross-instance schema lock."""
    from app.services import community_bot
    await step("ensure_trades_table", ensure_trades_table)
    await step("ensure_users_tables", ensure_users_tables)
    await step("ensure_connector_tables", ensure_connector_tables)
    await step("ensure_integration_tokens_table", ingest_auth.ensure_integration_tokens_table)
    if mt_api_config.api_enabled():
        # Match-Trader API integration is opt-in: its tables are created only when enabled.
        await step("mt_api_schema", MtApiStore().ensure_schema)
    if setup_config.enabled():
        await step("account_setup_schema", SetupStore().ensure_schema)
    await step("account_workspace_prefs_schema", WorkspacePrefsStore().ensure_schema)
    if pro_store.enabled():
        await step("guardian_pro_paper_schema", pro_store.ensure_schema)
        if pro_community.pilot_enabled():
            await step("guardian_pro_founder_schema", pro_community.ensure_schema)
        if pro_live.enabled():
            await step("guardian_pro_live_schema", pro_live.ensure_schema)
        if pro_membership.enabled():
            await step("guardian_pro_membership_schema", pro_membership.ensure_schema)
    await step("backfill_legacy_prop_accounts", backfill_legacy_prop_accounts_to_trading_accounts)
    await step("ensure_waitlist_table", ensure_waitlist_table)
    await step("ensure_demo_scores_table", ensure_demo_scores_table)
    await step("auth_rate_limit_schema", auth_rate_limit.ensure_schema)
    await step("telegram_webapp_auth_schema", telegram_webapp_auth.ensure_schema)
    await step("discipline_schema", ensure_discipline_tables)
    await step("community_bot_setup", community_bot.setup)


def _qa_background_jobs_disabled() -> bool:
    return (os.getenv("TALITRADE_ENV") == "qa-local"
            and os.getenv("TALITRADE_QA_DISABLE_BACKGROUND_JOBS") == "1")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting TaliTrade...")
    health.startup_state.reset()
    step = health.run_startup_step
    await step("validate_configuration", config_check.validate)
    async with schema_lock.startup_schema_lock():
        await _run_schema_steps(step)
    from app.services import community_bot
    stop_event = asyncio.Event()
    tasks = []
    if not _qa_background_jobs_disabled():
        await setup_telegram_webhook()  # never raises: a Telegram outage must not block startup
        sup = health.supervise_task
        tasks = [
            sup(asyncio.create_task(community_bot.run()), "community_bot"),
            sup(asyncio.create_task(news_scheduler()), "news_scheduler"),
            sup(asyncio.create_task(weekend_scheduler()), "weekend_scheduler"),
            sup(asyncio.create_task(daily_summary_scheduler()), "daily_summary_scheduler"),
            sup(asyncio.create_task(connector_sync_worker_loop(stop_event, worker_id=SYNC_WORKER_ID)), "connector_sync_worker"),
        ]
        if mt_api_config.worker_enabled():
            if pro_store.enabled():
                tasks.append(sup(asyncio.create_task(pro_store.run()), "guardian_pro_paper"))
                if pro_live.enabled():
                    tasks.append(sup(asyncio.create_task(pro_live.run()), "guardian_pro_live"))
                if pro_membership.enabled():
                    tasks.append(sup(asyncio.create_task(pro_membership.renewals()), "guardian_pro_membership"))
            from app.services import guardian_alerts
            from app.services import telegram_limits
            if telegram_limits.cohort():
                tasks.append(sup(asyncio.create_task(telegram_limits.run()), "account_alerts"))
            if guardian_alerts.owner():
                tasks.append(sup(asyncio.create_task(guardian_alerts.run()), "guardian_alerts"))
                from app.services import guardian_review
                if guardian_review.enabled():
                    tasks.append(sup(asyncio.create_task(guardian_review.run()), "guardian_review"))
            tasks.append(sup(asyncio.create_task(mt_api_worker.worker_loop(stop_event)), "mt_api_worker"))
    health.startup_state.complete = True
    logger.info("Startup complete: %s background tasks running", len(tasks))
    try:
        yield
    finally:
        health.startup_state.complete = False
        stop_event.set()
        for t in tasks:
            t.cancel()
        # Give tasks a bounded window to unwind (release leases, close clients) before the process exits.
        if tasks:
            await asyncio.wait(tasks, timeout=10)
        logger.info("Shutting down.")


app = FastAPI(
    title="TaliTrade",
    version="4.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=FRONTEND_ALLOWED_ORIGINS,
    # No wildcard extension grant: only explicitly configured extension ids (see app/core/http_security.py).
    allow_origin_regex=http_security.extension_origin_regex(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "Cache-Control", "Pragma", "X-Requested-With"],
    expose_headers=["Retry-After", "X-Tali-Auth-Mode", "X-Tali-Config-Version"],
)
app.add_middleware(http_security.SecurityHeadersMiddleware)
app.add_middleware(http_security.HttpsRedirectMiddleware)   # added last = outermost: runs before everything else

# Ingestion payloads are small JSON documents; refuse anything far beyond that up front.
MAX_INGEST_BODY_BYTES = 512 * 1024
MAX_CSV_INGEST_BODY_BYTES = 5 * 1024 * 1024
_INGEST_BODY_PREFIXES = ("/extension/", "/journal/", "/ingest/")


# Read-only MVP: refuse anything that looks like order execution, server-side (app/core/execution_gate.py).
app.middleware("http")(execution_gate.block_execution_routes)


@app.middleware("http")
async def limit_ingest_body_size(request: Request, call_next):
    path = request.url.path
    if request.method in ("POST", "PUT", "PATCH") and path.startswith(_INGEST_BODY_PREFIXES):
        limit = MAX_CSV_INGEST_BODY_BYTES if path.startswith("/ingest/csv/") else MAX_INGEST_BODY_BYTES
        declared = request.headers.get("content-length")
        if declared is not None:
            try:
                oversized = int(declared) > limit
            except ValueError:
                return JSONResponse(status_code=400, content={"detail": "Invalid Content-Length"})
            if oversized:
                return JSONResponse(status_code=413, content={"detail": "Request body too large"})
    return await call_next(request)


@app.exception_handler(ConnectorDisconnectedError)
async def connector_disconnected_handler(request: Request, exc: ConnectorDisconnectedError):
    # The user disconnected this connector or removed this account; only their explicit reconnect restores it.
    logger.info("write refused after explicit disconnect: %s %s reason=%s", request.method, request.url.path, exc.reason)
    detail = ("This account was removed. Add it again to reconnect it." if exc.reason == "account_removed"
              else "This connector was disconnected. Reconnect it to resume.")
    return JSONResponse(status_code=409, content={"detail": detail, "code": exc.reason, "reconnect_required": True})


@app.exception_handler(AccountOwnershipError)
async def account_ownership_error_handler(request: Request, exc: AccountOwnershipError):
    logger.warning("ownership denied at storage layer: %s %s", request.method, request.url.path)
    return JSONResponse(status_code=403, content={"detail": "This account is linked to a different user"})


from app.routers import accounts
app.include_router(accounts.router)
from app.routers import ingest
app.include_router(ingest.router)
app.include_router(mt_api_routes.router)
app.include_router(setup_routes.router)
app.include_router(workspace_prefs_routes.router)
app.include_router(pro_routes.router)
from app.routers import discipline as discipline_routes
app.include_router(discipline_routes.router)
from app.core.database import engine

logger.info(
    "Telegram auth config resolved: bot_username=%s login_domain=%s auth_mode=%s oidc_authorize_host=%s",
    TELEGRAM_BOT_USERNAME,
    TELEGRAM_LOGIN_DOMAIN,
    telegram_auth_mode(),
    resolved_oidc_authorize_host() or "none",
)
logger.info("CORS allow_origins resolved: %s", FRONTEND_ALLOWED_ORIGINS)
if ".co" in TELEGRAM_LOGIN_DOMAIN and ".com" not in TELEGRAM_LOGIN_DOMAIN:
    logger.warning(
        "Telegram login domain may be incorrect (possible .co/.com mismatch): raw=%s normalized=%s",
        TELEGRAM_LOGIN_DOMAIN_RAW,
        TELEGRAM_LOGIN_DOMAIN,
    )


def is_frontend_origin_allowed(origin: str | None) -> bool:
    normalized = normalize_origin(origin)
    return bool(normalized and normalized in FRONTEND_ALLOWED_ORIGINS)


@app.get("/health")
async def health_live():
    """Liveness only: never touches the database (see app/core/health.py)."""
    return {"status": "ok"}


@app.get("/health/ready")
async def health_ready():
    status, body = await health.readiness(engine)
    return JSONResponse(status_code=status, content=body)


@app.get("/health/db")
async def health_db():
    # Kept for existing monitors. Failures return a sanitized 503 instead of a 500 with a traceback.
    if await health.check_database(engine):
        return {"status": "ok", "database": "connected"}
    return JSONResponse(status_code=503, content={"status": "unavailable", "database": "unavailable"})


@app.get("/health/client-address")
async def health_client_address(request: Request):
    """The address the rate limiter counts this request against, so proxy configuration can be checked
    after a deploy. It only reflects the caller's own request; raw proxy-hop addresses are not returned."""
    # Read-only: resolves the caller's own address and never touches limiter counters. Nothing about
    # other callers, the proxy chain, the configured mode or counter state is returned.
    resolved = auth_rate_limit.resolve_client(request)
    return JSONResponse(
        headers={"Cache-Control": "no-store"},
        content={"client_address": resolved.key, "source": resolved.source, "via_cloudflare": resolved.via_cloudflare,
                 # Header NAMES only (no values): shows what the proxies pass on, e.g. whether CF-Visitor arrives.
                 "forwarding_headers": sorted(h for h in request.headers.keys()
                                              if h in ("cf-connecting-ip", "cf-visitor", "cf-ray", "true-client-ip",
                                                       "x-forwarded-for", "x-forwarded-proto", "x-real-ip", "forwarded",
                                                       "x-forwarded-host", "x-talitrade-visitor-ip", "x-talitrade-edge-secret")),
                 "shared_edge_bucket": resolved.shared,
                 "forwarded_for_shape": auth_rate_limit.chain_shape(request)},
    )


# ─── Waitlist ─────────────────────────────────────────────────────────────────
class WaitlistJoin(BaseModel):
    telegram_username: str

@app.post("/waitlist", dependencies=[Depends(auth_rate_limit.per_address(auth_rate_limit.WAITLIST))])
async def join_waitlist(data: WaitlistJoin):
    username = data.telegram_username.strip().lstrip("@")
    if not username or len(username) < 5:
        return JSONResponse(status_code=422, content={"detail": "Invalid username"})
    from app.core.database import engine
    async with engine.begin() as conn:
        await conn.execute(text("""
            INSERT INTO waitlist (telegram_username)
            VALUES (:u)
            ON CONFLICT (telegram_username) DO NOTHING
        """), {"u": username})
        result = await conn.execute(text("SELECT (SELECT COUNT(*) FROM waitlist) + (SELECT COUNT(*) FROM verified_waitlist)"))
        count = result.scalar()
    logger.info(f"Waitlist join: @{username} — total {count}")
    return {"ok": True, "count": int(count)}

class VerifiedWaitlistJoin(BaseModel):
    alerts: bool = False


@app.post("/waitlist/verified")
async def join_verified_waitlist(data: VerifiedWaitlistJoin, uid: str = Depends(get_required_telegram_user_id)):
    from app.core.database import engine
    async with engine.begin() as conn:
        await conn.execute(text("INSERT INTO verified_waitlist(telegram_user_id) VALUES (:u) ON CONFLICT DO NOTHING"), {"u":uid})
        if data.alerts:
            await conn.execute(text("INSERT INTO telegram_alert_preferences(user_id) VALUES (:u) ON CONFLICT DO NOTHING"), {"u":uid})
    return {"ok": True}


@app.get("/waitlist/count")
async def waitlist_count():
    from app.core.database import engine
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT (SELECT COUNT(*) FROM waitlist) + (SELECT COUNT(*) FROM verified_waitlist)"))
        count = result.scalar()
    return {"count": int(count or 0)}


# ─── Demo Leaderboard ─────────────────────────────────────────────────────────
class DemoScore(BaseModel):
    # Identity AND the public display name/photo come from the signed-in user's stored Telegram profile.
    # Client-sent telegram_user_id / telegram_username / photo_url are accepted for compatibility and
    # ignored, so nobody can post a leaderboard row under another trader's @handle.
    telegram_user_id: str | None = None
    telegram_username: str | None = Field(default=None, max_length=64)
    photo_url: str | None = Field(default=None, max_length=512)
    pnl: float = Field(ge=-1_000_000_000, le=1_000_000_000, allow_inf_nan=False)

@app.post("/demo/score")
async def save_demo_score(data: DemoScore, session_user_id: str = Depends(get_required_telegram_user_id)):
    from app.core.database import engine
    async with engine.begin() as conn:
        saved = await conn.execute(text("""
            INSERT INTO demo_scores (telegram_user_id, telegram_username, photo_url, best_pnl, updated_at)
            SELECT u.telegram_user_id,
                   COALESCE(NULLIF(u.telegram_username, ''), NULLIF(u.first_name, ''), 'trader'),
                   CASE WHEN u.photo_url LIKE 'https://%' THEN u.photo_url END,
                   :pnl, NOW()
            FROM users u
            WHERE u.telegram_user_id = :uid
            ON CONFLICT (telegram_user_id) DO UPDATE SET
                telegram_username = EXCLUDED.telegram_username,
                photo_url         = COALESCE(EXCLUDED.photo_url, demo_scores.photo_url),
                best_pnl          = GREATEST(demo_scores.best_pnl, EXCLUDED.best_pnl),
                updated_at        = CASE
                    WHEN EXCLUDED.best_pnl > demo_scores.best_pnl THEN NOW()
                    ELSE demo_scores.updated_at
                END
        """), {"uid": str(session_user_id).strip(), "pnl": data.pnl})
    if not saved.rowcount:
        return JSONResponse(status_code=404, content={"detail": "Sign in again to save a score"})
    logger.info("Demo score saved: user=%s pnl=%s", str(session_user_id).strip(), data.pnl)
    return {"ok": True}

@app.get("/demo/leaderboard")
async def demo_leaderboard(response: Response, limit: int = 10,
                           viewer: Principal | None = Depends(ingest_auth.optional_session_principal)):
    # PRIVACY CONTAINMENT (Dec 2026): no Telegram username or profile photo leaves this endpoint any more.
    # Rows carry only the rank, the practice-game score and whether the row is the signed-in viewer's own.
    response.headers["Cache-Control"] = "no-store, private"
    from app.core.database import engine
    async with engine.connect() as conn:
        result = await conn.execute(text("""
            SELECT telegram_user_id, best_pnl
            FROM demo_scores
            ORDER BY best_pnl DESC
            LIMIT :lim
        """), {"lim": max(1, min(int(limit), 50))})
        rows = result.mappings().all()
    viewer_id = viewer.user_id if viewer else None
    return {"leaderboard": [{"rank": i + 1, "best_pnl": float(r["best_pnl"] or 0),
                             "isYou": bool(viewer_id and str(r["telegram_user_id"]) == viewer_id)}
                            for i, r in enumerate(rows)]}


@app.get("/auth/telegram/config")
async def telegram_auth_config(request: Request):
    request_origin = request.headers.get("origin", "")
    request_host = request.headers.get("host", "")
    frontend_host = normalize_hostname(request_origin or request_host, "")
    origin_allowed = is_frontend_origin_allowed(request_origin)
    mode = telegram_auth_mode()
    authorize_host = resolved_oidc_authorize_host()
    try:
        payload = {
            "authMode": mode,
            "botUsername": TELEGRAM_BOT_USERNAME,
            "canonicalBotUsername": TELEGRAM_BOT_USERNAME,
            "botUsernameMatchesCanonical": True,
            "loginDomain": TELEGRAM_LOGIN_DOMAIN,
            "canonicalLoginDomain": TELEGRAM_LOGIN_DOMAIN,
            "loginDomainMatchesCanonical": True,
            "hasBotToken": bool(os.getenv("TELEGRAM_BOT_TOKEN", "")),
            "oidcEnabled": mode == "oidc",
            "oidcClientId": TELEGRAM_OIDC_CLIENT_ID,
            "oidcAuthorizeUrl": TELEGRAM_OIDC_AUTHORIZE_URL,
            "oidcAuthorizeHost": authorize_host,
            "oidcIssuer": TELEGRAM_OIDC_ISSUER,
            "oidcScopes": ["openid", "profile"],
            # Telegram Mini App launches sign in automatically with server-verified initData.
            "webAppAuth": bool(os.getenv("TELEGRAM_BOT_TOKEN", "")),
        }
        logger.info(
            "Telegram config request served: origin=%s origin_allowed=%s auth_mode=%s frontend_host=%s oidc_authorize_host=%s has_bot_token=%s login_domain=%s status=200",
            request_origin or "none", origin_allowed, mode, frontend_host or "unknown",
            authorize_host or "none", payload["hasBotToken"], TELEGRAM_LOGIN_DOMAIN,
        )
        return JSONResponse(status_code=200, content=payload, headers={"X-Tali-Auth-Mode": mode, "X-Tali-Config-Version": "2026-04-17"})
    except Exception as exc:
        logger.exception("Telegram config request failed: %s", exc.__class__.__name__)
        return JSONResponse(status_code=500, content={"detail": "telegram_config_unavailable"}, headers={"X-Tali-Auth-Mode": mode, "X-Tali-Config-Version": "2026-04-17"})


class TelegramAuthData(BaseModel):
    id: int
    first_name: str | None = None
    last_name: str | None = None
    username: str | None = None
    photo_url: str | None = None
    auth_date: int
    hash: str


class TelegramWebAppAuthData(BaseModel):
    init_data: str = Field(min_length=1, max_length=telegram_webapp_auth.MAX_INIT_DATA_LENGTH)


class TelegramOidcAuthData(BaseModel):
    id_token: str
    nonce: str | None = None
    redirect_uri: str | None = None


@app.post("/auth/telegram", dependencies=[Depends(auth_rate_limit.per_address(auth_rate_limit.AUTH_LOGIN))])
async def telegram_login(data: TelegramAuthData):
    payload = data.dict(exclude_none=True)
    is_valid, reason = verify_telegram_auth(payload)
    if not is_valid:
        logger.warning("Telegram login rejected: reason=%s", reason)
        return JSONResponse(status_code=401, content={"detail": "Invalid Telegram auth data", "reason": reason, "hint": "Check bot username, bot token, and BotFather login domain for www.talitrade.com"})
    # A signed widget login is single-use across workers. Keep its receipt separate
    # from Mini App launches and store no raw Telegram fields.
    digest = hashlib.sha256(b"tali-widget-auth\0" + data.hash.encode()).hexdigest()
    expiry = data.auth_date + telegram_webapp_auth.DEFAULT_MAX_AGE_SECONDS + telegram_webapp_auth.FUTURE_SKEW_SECONDS
    if not await telegram_webapp_auth.claim_digest(digest, expiry):
        return JSONResponse(status_code=401, headers={"Cache-Control": "no-store"},
                            content={"detail": "Sign in again with Telegram", "reason": "replayed"})
    await db_upsert_user({"id": data.id, "username": data.username, "first_name": data.first_name, "last_name": data.last_name, "photo_url": data.photo_url})
    await hydrate_fundingpips_canonical_state(str(data.id), trigger="auth_telegram")
    accounts = await db_get_user_accounts(str(data.id))
    logger.info("Telegram widget login accepted")
    return build_auth_success_payload(str(data.id), data.username, data.first_name, data.last_name, data.photo_url, accounts)


@app.post("/auth/telegram/webapp", dependencies=[Depends(auth_rate_limit.per_address(auth_rate_limit.AUTH_LOGIN))])
async def telegram_login_webapp(data: TelegramWebAppAuthData):
    """Telegram Mini App sign-in. The identity comes only from launch data whose signature, age and
    single use the server verified; a session is issued for that user and nobody else. Neither the
    launch data nor the user's identifiers are logged."""
    no_store = {"Cache-Control": "no-store"}
    try:
        launch = telegram_webapp_auth.verify_init_data(data.init_data, os.getenv("TELEGRAM_BOT_TOKEN", ""))
        if not discipline_routes.is_single_founder(launch.user_id):
            return JSONResponse(status_code=403, headers=no_store,
                                content={"reason": "webapp_unavailable"})
        if not await telegram_webapp_auth.claim_once(launch):
            raise telegram_webapp_auth.InitDataRejected("replayed")
    except telegram_webapp_auth.InitDataRejected as exc:
        reason = str(exc)
        logger.warning("Telegram Mini App sign-in rejected: reason=%s", reason)
        status = 503 if reason == "not_configured" else 401
        return JSONResponse(status_code=status, headers=no_store,
                            content={"detail": "Telegram Mini App sign-in was not accepted", "reason": "webapp_" + reason})
    profile = {"id": launch.user_id, "username": launch.username, "first_name": launch.first_name,
               "last_name": launch.last_name, "photo_url": launch.photo_url}
    await db_upsert_user(profile)
    # The workspace loads account data only after its separate founder check.
    payload = build_auth_success_payload(launch.user_id, launch.username, launch.first_name,
                                         launch.last_name, launch.photo_url, [])
    payload["founderBeta"] = True
    return JSONResponse(content=payload, headers=no_store)


@app.post("/auth/telegram/oidc", dependencies=[Depends(auth_rate_limit.per_address(auth_rate_limit.AUTH_LOGIN))])
async def telegram_login_oidc(data: TelegramOidcAuthData):
    if not telegram_oidc_enabled():
        return JSONResponse(status_code=400, content={"detail": "Telegram OIDC not enabled", "reason": "oidc_not_enabled"})
    try:
        claims = verify_telegram_oidc_id_token(data.id_token, data.nonce)
        tg_profile = _coerce_telegram_profile_from_claims(claims)
    except ValueError as exc:
        return JSONResponse(status_code=401, content={"detail": "Invalid Telegram OIDC token", "reason": str(exc)})
    await db_upsert_user(tg_profile)
    await hydrate_fundingpips_canonical_state(tg_profile["id"], trigger="auth_telegram_oidc")
    accounts = await db_get_user_accounts(tg_profile["id"])
    logger.info("Telegram OIDC login accepted")
    return build_auth_success_payload(tg_profile["id"], tg_profile.get("username"), tg_profile.get("first_name"), tg_profile.get("last_name"), tg_profile.get("photo_url"), accounts)


@app.get("/challenges/companion")
async def get_companion(response: Response, tz: str | None = None, uid: str = Depends(get_required_telegram_user_id)):
    """Read only: never stores anything. ``tz``: the browser's IANA time zone; sets the learning day shown
    (stored with the trader's next action, see challenge_companion)."""
    from app.core.database import engine
    response.headers["Cache-Control"] = "private, no-store"
    async with engine.connect() as conn:
        return await challenge_companion.profile(conn, uid, tz=tz)


@app.post("/challenges/companion")
async def update_companion(action: challenge_companion.Action, response: Response, tz: str | None = None,
                           uid: str = Depends(get_required_telegram_user_id)):
    from app.core.database import engine
    response.headers["Cache-Control"] = "private, no-store"
    async with engine.begin() as conn:
        return await challenge_companion.profile(conn, uid, action, tz=tz)


@app.get("/auth/me/avatar")
async def founder_avatar(response: Response, principal: Principal = Depends(ingest_auth.require_session_principal)):
    """No caller-selected identity, third-party URL or file identifier."""
    from fastapi.concurrency import run_in_threadpool
    from app.core import auth_rate_limit
    from app.services.telegram_avatar import read_avatar

    if not discipline_routes.is_single_founder(principal.user_id):
        raise HTTPException(404, "Not found", headers={"Cache-Control": "private, no-store"})
    response.headers["Cache-Control"] = "private, no-store"
    await auth_rate_limit.check_user(principal.user_id, auth_rate_limit.Policy("founder_avatar", 6, 300))
    return {"jpeg": await run_in_threadpool(read_avatar, str(principal.user_id))}


@app.get("/auth/me")
async def get_me(session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    from app.core.database import engine
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT * FROM users WHERE telegram_user_id = :uid"), {"uid": resolved_uid})
        user = dict(result.mappings().first() or {})
    if not user:
        return JSONResponse(status_code=404, content={"detail": "User not found"})
    # Read only: legacy-only accounts are listed by db_get_user_accounts without writing anything;
    # canonical rows for them are created at sign-in (hydrate_fundingpips_canonical_state).
    accounts = await db_get_user_accounts(resolved_uid)
    return {"user": user, "accounts": accounts}


@app.post("/auth/extension-token")
async def create_extension_token(principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Mint a revocable, ingest-only credential for the browser extension. The token is shown once."""
    await auth_rate_limit.check_user(principal.user_id, auth_rate_limit.EXTENSION_TOKEN)
    minted = await ingest_auth.mint_extension_token(principal.user_id)
    logger.info("Extension token issued user=%s", principal.user_id)
    return {"ok": True, "token": minted["token"], "token_type": "extension_ingest", "expires_at": minted["expires_at"]}


@app.delete("/auth/extension-token")
async def revoke_extension_token(principal: Principal = Depends(ingest_auth.require_session_principal)):
    revoked = await ingest_auth.revoke_extension_tokens(principal.user_id)
    logger.info("Extension tokens revoked user=%s count=%s", principal.user_id, revoked)
    return {"ok": True, "revoked": revoked}


@app.post("/auth/session/bridge")
async def create_bridge_session_retired():
    return JSONResponse(status_code=410, content={"detail": "Bridge compatibility route has been retired. Use /auth/telegram or /auth/telegram/oidc.", "retired": True, "replacement": "/auth/telegram"})


@app.post("/auth/link-account")
async def link_account(
    account_id: str,
    session_user_id: str = Depends(get_required_telegram_user_id),
    account_type: str = None,
    account_size: int = None,
    label: str = None,
    broker: str = "fundingpips",
    reconnect: bool = False,
):
    """`reconnect=true` is sent only by the trader's own "add account" form: it may restore an account they
    removed or a connector they disconnected. Automatic callers (sign-in relink, the extension) never send it,
    and get 409 for what the trader disconnected or removed."""
    resolved_uid = str(session_user_id).strip()
    if not str(account_id or "").strip():
        return JSONResponse(status_code=400, content={"detail": "account_id is required"})
    await auth_rate_limit.check_user(resolved_uid, auth_rate_limit.ACCOUNT_LINK)
    # An account id can be claimed only if nobody else already owns it.
    account_id = await ingest_auth.authorize_account_write(resolved_uid, account_id)
    if reconnect:
        with explicit_reconnect(resolved_uid, "fundingpips_extension"):
            await db_link_account(resolved_uid, account_id, account_type, account_size, label, broker)
    else:
        await db_link_account(resolved_uid, account_id, account_type, account_size, label, broker)
    accounts = await db_get_user_accounts(resolved_uid)
    logger.info("Account linked via /auth/link-account user=%s account=%s", resolved_uid, account_id)
    return {"ok": True, "accounts": accounts}


@app.post("/auth/accounts/{account_id}/set-primary")
async def set_primary_account(account_id: str, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    from app.core.database import engine
    async with engine.begin() as conn:
        exists_row = await conn.execute(text("SELECT 1 FROM prop_accounts WHERE telegram_user_id = :uid AND account_id = :acct_id AND is_active = TRUE LIMIT 1"), {"uid": resolved_uid, "acct_id": account_id})
        if not exists_row.first():
            return JSONResponse(status_code=404, content={"detail": "Account not found"})
        await conn.execute(text("UPDATE prop_accounts SET is_primary = CASE WHEN account_id = :acct_id THEN TRUE ELSE FALSE END WHERE telegram_user_id = :uid"), {"uid": resolved_uid, "acct_id": account_id})
    accounts = await db_get_user_accounts(resolved_uid)
    return {"ok": True, "accounts": accounts, "primary_account_id": account_id}


@app.post("/auth/accounts/{account_id}/deactivate")
async def deactivate_account(account_id: str, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    from app.core.database import engine
    async with engine.begin() as conn:
        # Same lock and the same order as linking (db_link_account), hydration and the startup backfill:
        # lifecycle lock(s), then trading_accounts, then prop_accounts. Locks are taken in sorted order.
        connectors = {"fundingpips_extension"} | {r[0] for r in (await conn.execute(text(
            "SELECT DISTINCT connector_type FROM trading_accounts WHERE user_id = :uid AND external_account_id = :acct_id"),
            {"uid": resolved_uid, "acct_id": account_id})).all()}
        for connector in sorted(connectors):
            await lock_connector_lifecycle(conn, resolved_uid, connector)
        # user_removed_at keeps the removal until the trader adds the account again (see upsert_trading_account).
        canonical = await conn.execute(text("UPDATE trading_accounts SET is_active = FALSE, user_removed_at = NOW(), updated_at = NOW() WHERE user_id = :uid AND external_account_id = :acct_id AND is_active = TRUE"), {"uid": resolved_uid, "acct_id": account_id})
        updated = await conn.execute(text("UPDATE prop_accounts SET is_active = FALSE, is_primary = FALSE WHERE telegram_user_id = :uid AND account_id = :acct_id AND is_active = TRUE"), {"uid": resolved_uid, "acct_id": account_id})
        if not updated.rowcount and not canonical.rowcount:
            return JSONResponse(status_code=404, content={"detail": "Account not found"})
        if updated.rowcount:
            # A legacy-only account has no canonical row to carry the removal: record it in an inactive
            # canonical row, so the extension's automatic link cannot restore it (only the add-account form can).
            await conn.execute(text("""
                INSERT INTO trading_accounts (account_key, user_id, connector_type, broker_name, external_account_id,
                                              display_label, account_type, account_size, is_active, user_removed_at, metadata)
                SELECT :key, pa.telegram_user_id, 'fundingpips_extension', COALESCE(pa.broker, 'fundingpips'), pa.account_id,
                       pa.label, pa.account_type, pa.account_size, FALSE, NOW(), '{"compat_source": "prop_accounts_removal"}'::jsonb
                FROM prop_accounts pa WHERE pa.telegram_user_id = :uid AND pa.account_id = :acct_id
                ON CONFLICT (account_key) DO NOTHING
            """), {"key": compute_account_key("fundingpips_extension", resolved_uid, account_id), "uid": resolved_uid, "acct_id": account_id})
        await conn.execute(text("WITH first_account AS (SELECT MIN(id) AS id FROM prop_accounts WHERE telegram_user_id = :uid AND is_active = TRUE) UPDATE prop_accounts SET is_primary = TRUE WHERE id = (SELECT id FROM first_account)"), {"uid": resolved_uid})
    accounts = await db_get_user_accounts(resolved_uid)
    return {"ok": True, "accounts": accounts, "deactivated_account_id": account_id}

@app.post("/auth/link-account/compat")
async def link_account_compat_retired():
    return JSONResponse(status_code=410, content={"detail": "Compatibility account-link route has been retired. Use /auth/link-account with bearer auth.", "retired": True, "replacement": "/auth/link-account"})


@app.get("/connectors/catalog")
async def connectors_catalog():
    return {"connectors": [{"id": key, "connector_type": key, **value} for key, value in CONNECTOR_CATALOG.items()]}


@app.get("/connectors/overview")
async def connectors_overview(session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    connectors = await db_get_connectors_overview(resolved_uid)
    return {"connectors": connectors, "count": len(connectors)}


@app.get("/accounts/workspaces")
async def accounts_workspaces(session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    workspaces = await list_account_workspaces(resolved_uid)
    return {"workspaces": workspaces, "count": len(workspaces), "status_semantics": {"connection_status": "connector-derived rollup per user+connector_type, not a per-account guarantee", "sync_state": "connector-derived rollup per user+connector_type, not a per-account guarantee"}}


@app.get("/accounts/workspaces/{account_key}")
async def account_workspace_detail(account_key: str, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    workspace = await get_account_workspace(resolved_uid, account_key)
    if workspace is None:
        raise HTTPException(status_code=404, detail="Account workspace not found for user")
    return {"workspace": workspace, "status_semantics": {"connection_status": "connector-derived rollup per user+connector_type, not a per-account guarantee", "sync_state": "connector-derived rollup per user+connector_type, not a per-account guarantee"}}


# ─── Pydantic models ──────────────────────────────────────────────────────────
class ConnectorActionRequest(BaseModel):
    broker_name: str | None = None
    external_account_id: str | None = None
    display_label: str | None = None
    account_type: str | None = None
    account_size: int | None = None
    connection_metadata: dict[str, Any] = Field(default_factory=dict)

class ConnectorConfigUpsertRequest(BaseModel):
    non_secret_config: dict[str, Any] = Field(default_factory=dict)
    secret_config: dict[str, Any] = Field(default_factory=dict)

class ConnectorConfigPatchRequest(BaseModel):
    non_secret_config: dict[str, Any] = Field(default_factory=dict)
    secret_config: dict[str, Any] = Field(default_factory=dict)

class MT5PairingCheckRequest(BaseModel):
    external_account_id: str | None = None
    bridge_url: str | None = None
    mt5_server: str | None = None
    bridge_id: str | None = None
    pairing_token: str | None = None

class MT5PairingTokenCreateRequest(BaseModel):
    external_account_id: str | None = None
    mt5_server: str | None = None
    bridge_url: str | None = None
    display_name: str | None = None

class MT5BridgeRegisterRequest(BaseModel):
    pairing_token: str
    machine_label: str | None = None
    display_name: str | None = None
    bridge_metadata: dict[str, Any] = Field(default_factory=dict)

class MT5BridgeHeartbeatRequest(BaseModel):
    bridge_id: str
    bridge_secret: str
    status: str | None = "online"
    metadata: dict[str, Any] = Field(default_factory=dict)

class TradingViewConnectionCreateRequest(BaseModel):
    display_label: str
    account_alias: str | None = None

class PublicApiBetaConnectionCreateRequest(BaseModel):
    display_label: str
    environment: str | None = "paper"
    account_alias: str | None = None

class AlpacaApiConnectRequest(BaseModel):
    label: str
    environment: str | None = "paper"
    api_key: str
    api_secret: str

class TradeLockerApiConnectRequest(BaseModel):
    label: str
    base_url: str
    account_id: str
    email: str
    password: str
    server: str | None = None
    environment: str | None = "demo"

# ── NEW: FundingPips prop firm connector ──────────────────────────────────────
class FundingPipsPropConnectRequest(BaseModel):
    email: str
    password: str
    label: str | None = None


# ─── Connector routes ─────────────────────────────────────────────────────────
@app.get("/connectors/{connector_type}")
async def connector_status_detail(connector_type: str, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    connectors = await db_get_connectors_overview(resolved_uid)
    normalized = normalize_connector_type(connector_type)
    runs = await get_connector_sync_runs(resolved_uid, normalized, limit=10)
    connector = next((c for c in connectors if c["connector_type"] == normalized), None)
    if connector is None:
        lifecycle = await get_connector_lifecycle(resolved_uid, normalized)
        if lifecycle is None:
            raise HTTPException(status_code=404, detail="Connector not found for user")
        connector = {
            "connector_type": normalized,
            "status": lifecycle["status"],
            "is_connected": lifecycle["is_connected"],
            "last_activity_at": lifecycle["last_activity_at"],
            "last_sync_at": lifecycle["last_sync_at"],
            "last_error": lifecycle["last_error"],
            "last_error_at": lifecycle["last_error_at"],
            "account_count": 0,
            "accounts": [],
            "current_sync_state": runs[0]["status"] if runs else None,
            "current_sync_run_id": runs[0]["id"] if runs else None,
            "current_sync_retry_count": runs[0]["retry_count"] if runs else 0,
            "next_retry_at": runs[0]["next_retry_at"] if runs else None,
        }
    return {"connector": connector, "sync_runs": runs}


@app.get("/connectors/{connector_type}/config")
async def connector_config_detail(connector_type: str, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    normalized = normalize_connector_type(connector_type)
    spec = connector_config_spec(normalized)
    config = await get_connector_config(resolved_uid, normalized)
    if not config:
        return {"connector_type": normalized, "status": "not_configured", "non_secret_config": {}, "has_secret_config": False, "configured_secret_fields": [], "supports_external_sync": bool(spec.get("supports_external_sync"))}
    return {"connector_type": normalized, "status": config.get("status"), "non_secret_config": config.get("non_secret_config") or {}, "has_secret_config": bool(config.get("has_secret_config")), "configured_secret_fields": config.get("configured_secret_fields") or [], "validation_error": config.get("validation_error"), "configured_at": config.get("configured_at"), "rotated_at": config.get("rotated_at"), "supports_external_sync": bool(spec.get("supports_external_sync"))}


@app.put("/connectors/{connector_type}/config")
async def connector_config_set(connector_type: str, payload: ConnectorConfigUpsertRequest, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    normalized = normalize_connector_type(connector_type)
    non_secret, secret = sanitize_connector_config_payload(normalized, payload.model_dump())
    status = "configured"; validation_error = None
    validator = connector_validation_for(normalized)
    if validator:
        status, validation_error = validator(non_secret, secret)
    row = await upsert_connector_config(resolved_uid, normalized, non_secret_config=non_secret, secret_config=secret, status=("invalid" if status == "invalid" else status), validation_error=validation_error)
    config = await get_connector_config(resolved_uid, normalized)
    return {"ok": True, "connector_type": normalized, "config": config, "supports_external_sync": bool(connector_config_spec(normalized).get("supports_external_sync")), "stored_at": row.get("updated_at")}


@app.patch("/connectors/{connector_type}/config")
async def connector_config_update(connector_type: str, payload: ConnectorConfigPatchRequest, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    normalized = normalize_connector_type(connector_type)
    existing = await get_connector_config(resolved_uid, normalized, include_secret=True) or {}
    existing_non_secret = dict(existing.get("non_secret_config") or {})
    existing_secret = dict(existing.get("secret_config") or {})
    patch_non_secret, patch_secret = sanitize_connector_config_payload(normalized, payload.model_dump())
    merged_non_secret = {**existing_non_secret, **patch_non_secret}
    merged_secret = {**existing_secret, **patch_secret}
    status = "configured"; validation_error = None
    validator = connector_validation_for(normalized)
    if validator:
        status, validation_error = validator(merged_non_secret, merged_secret)
    await upsert_connector_config(resolved_uid, normalized, non_secret_config=merged_non_secret, secret_config=merged_secret, status=("invalid" if status == "invalid" else status), validation_error=validation_error)
    config = await get_connector_config(resolved_uid, normalized)
    return {"ok": True, "connector_type": normalized, "config": config}


@app.delete("/connectors/{connector_type}/config")
async def connector_config_clear(connector_type: str, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    normalized = normalize_connector_type(connector_type)
    removed = await clear_connector_config(resolved_uid, normalized)
    return {"ok": True, "connector_type": normalized, "removed": removed}


@app.post("/connectors/{connector_type}/connect")
async def connector_connect(connector_type: str, payload: ConnectorActionRequest, session_user_id: str = Depends(get_required_telegram_user_id)):
    """The user's explicit (re)connect: it may restore what they disconnected for this connector."""
    resolved_uid = str(session_user_id).strip()
    normalized = normalize_connector_type(connector_type)
    with explicit_reconnect(resolved_uid, normalized):
        return await _connector_connect(resolved_uid, normalized, payload)


async def _connector_connect(resolved_uid: str, normalized: str, payload: "ConnectorActionRequest"):
    provider_state = "connected"; lifecycle_is_connected = True; trading_account = None
    if payload.external_account_id:
        trading_account = await upsert_trading_account({
            "user_id": resolved_uid, "connector_type": normalized,
            "broker_name": payload.broker_name or normalized,
            "external_account_id": payload.external_account_id,
            "display_label": payload.display_label, "account_type": payload.account_type,
            "account_size": payload.account_size, "is_active": True,
            "metadata": payload.connection_metadata or {},
        })
        if normalized == "mt5_bridge":
            await upsert_mt5_bridge_account(user_id=resolved_uid, trading_account_id=trading_account["id"], external_account_id=payload.external_account_id, bridge_url=(payload.connection_metadata or {}).get("bridge_url"), mt5_server=(payload.connection_metadata or {}).get("mt5_server"), metadata={"source": "connect_action"})
            provider_state = str((payload.connection_metadata or {}).get("provider_state") or "bridge_required")
            lifecycle_is_connected = provider_state == "connected"
    lifecycle = await upsert_connector_lifecycle(user_id=resolved_uid, connector_type=normalized, status=provider_state, is_connected=lifecycle_is_connected, last_activity_at=datetime.now(timezone.utc), metadata={"action": "connect", "provider_state": provider_state})
    return {"ok": True, "connector": lifecycle, "trading_account": trading_account}


@app.post("/connectors/mt5_bridge/pairing/check")
async def mt5_pairing_check(payload: MT5PairingCheckRequest, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    pairing_state = await check_mt5_pairing_state(user_id=resolved_uid, external_account_id=payload.external_account_id, bridge_url=payload.bridge_url, mt5_server=payload.mt5_server, bridge_id=payload.bridge_id, pairing_token=payload.pairing_token)
    return {"ok": True, "pairing": pairing_state}


@app.post("/connectors/mt5_bridge/pairing/token")
async def mt5_pairing_token_create(payload: MT5PairingTokenCreateRequest, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    token_payload = await create_mt5_pairing_token(user_id=resolved_uid, external_account_id=payload.external_account_id, mt5_server=payload.mt5_server, bridge_url=payload.bridge_url, display_name=payload.display_name, metadata={"source": "user_pairing_request"})
    registration_state = await get_user_bridge_registration_state(resolved_uid)
    return {"ok": True, "pairing": token_payload, "registration": registration_state}


@app.get("/connectors/mt5_bridge/registration/status")
async def mt5_bridge_registration_status(session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    registration_state = await get_user_bridge_registration_state(resolved_uid)
    pairing_state = await check_mt5_pairing_state(user_id=resolved_uid)
    return {"ok": True, "registration": registration_state, "pairing": pairing_state}


@app.post("/connectors/mt5_bridge/bridges/register", dependencies=[Depends(auth_rate_limit.per_address(auth_rate_limit.BRIDGE_PAIRING))])
async def mt5_bridge_register(payload: MT5BridgeRegisterRequest, request: Request):
    try:
        registered = await register_mt5_trusted_bridge(pairing_token=payload.pairing_token, machine_label=payload.machine_label, display_name=payload.display_name, bridge_metadata=payload.bridge_metadata, remote_ip=request.client.host if request.client else None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "bridge": registered}


@app.post("/connectors/mt5_bridge/bridges/heartbeat")
async def mt5_bridge_heartbeat(payload: MT5BridgeHeartbeatRequest, request: Request):
    try:
        heartbeat = await heartbeat_mt5_trusted_bridge(bridge_id=payload.bridge_id, bridge_secret=payload.bridge_secret, status=payload.status, metadata=payload.metadata, remote_ip=request.client.host if request.client else None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "bridge": heartbeat}


@app.post("/connectors/{connector_type}/sync")
async def connector_sync(connector_type: str, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    normalized = normalize_connector_type(connector_type)
    if not connector_supports_live_sync(normalized):
        raise HTTPException(status_code=409, detail=f"Connector '{normalized}' does not support remote sync")
    run = await enqueue_connector_sync_run(user_id=resolved_uid, connector_type=normalized, trigger="manual", metadata={"action": "manual_sync"})
    lifecycle = await get_connector_lifecycle(resolved_uid, normalized)
    return {"ok": True, "run": run, "connector": lifecycle}


@app.get("/connectors/{connector_type}/sync-runs")
async def connector_sync_runs(connector_type: str, limit: int = 10, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    normalized = normalize_connector_type(connector_type)
    runs = await get_connector_sync_runs(resolved_uid, normalized, limit=limit)
    return {"connector_type": normalized, "runs": runs, "count": len(runs)}


@app.post("/connectors/{connector_type}/disconnect")
async def connector_disconnect(connector_type: str, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    normalized = normalize_connector_type(connector_type)
    # Durable: ingest, sync, hydration and sign-in cannot undo it; only an explicit connect does.
    lifecycle = await disconnect_connector(resolved_uid, normalized)
    return {"ok": True, "connector": lifecycle}


@app.get("/connectors/mt5_bridge/accounts/{external_account_id}/state")
async def mt5_bridge_account_state(external_account_id: str, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    account_id = str(external_account_id or "").strip()
    if not account_id:
        raise HTTPException(status_code=400, detail="external_account_id is required")
    async with engine.connect() as conn:
        account = (await conn.execute(text("SELECT id, external_account_id FROM trading_accounts WHERE user_id = :uid AND connector_type = 'mt5_bridge' AND external_account_id = :external_account_id AND is_active = TRUE ORDER BY updated_at DESC LIMIT 1"), {"uid": resolved_uid, "external_account_id": account_id})).mappings().first()
    if not account:
        raise HTTPException(status_code=404, detail="MT5 account not found for user")
    state = await get_mt5_bridge_account_state(user_id=resolved_uid, trading_account_id=account["id"], external_account_id=account_id)
    return {"ok": True, "state": state}


# ─── Provider routes ──────────────────────────────────────────────────────────
@app.post("/providers/tradingview-webhook/connections")
async def create_tradingview_webhook_connection(payload: TradingViewConnectionCreateRequest, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    display_label = str(payload.display_label or "").strip()
    if not display_label:
        raise HTTPException(status_code=400, detail="display_label is required")
    with explicit_reconnect(resolved_uid, TRADINGVIEW_CONNECTOR):
        connection = await create_tradingview_connection(user_id=resolved_uid, display_label=display_label, account_alias=payload.account_alias)
    return {"ok": True, "provider": "tradingview_webhook", "connection": {"id": connection["id"], "display_label": connection["display_label"], "activation_state": connection["activation_state"], "created_at": connection["created_at"], "last_event_at": connection.get("last_event_at"), "webhook_token_hint": connection["webhook_token_hint"], "webhook_url": f"{APP_BASE_URL}/webhooks/tradingview/{connection['webhook_token']}", "webhook_secret_hint": connection["webhook_token_hint"]}}


@app.post("/providers/public-api/{provider_type}/beta")
async def create_public_api_beta_provider_connection(provider_type: str, payload: PublicApiBetaConnectionCreateRequest, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    normalized_provider = normalize_connector_type(provider_type)
    if normalized_provider not in PUBLIC_API_BETA_CONNECTORS:
        raise HTTPException(status_code=404, detail="Unsupported beta provider")
    display_label = str(payload.display_label or "").strip()
    if not display_label:
        raise HTTPException(status_code=400, detail="display_label is required")
    with explicit_reconnect(resolved_uid, normalized_provider):
        connection = await create_public_api_beta_connection(user_id=resolved_uid, connector_type=normalized_provider, display_label=display_label, environment=payload.environment, account_alias=payload.account_alias)
    return {"ok": True, "provider": normalized_provider, "connection": connection, "status": "awaiting_secure_auth"}


@app.post("/providers/public-api/alpaca_api/connect")
async def connect_alpaca_public_api_provider(payload: AlpacaApiConnectRequest, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    await auth_rate_limit.check_user(resolved_uid, auth_rate_limit.PROVIDER_CONNECT)
    label = str(payload.label or "").strip()
    if not label:
        raise HTTPException(status_code=400, detail="label is required")
    try:
        with explicit_reconnect(resolved_uid, "alpaca_api"):
            result = await connect_alpaca_api_account(user_id=resolved_uid, label=label, environment=payload.environment, api_key=payload.api_key, api_secret=payload.api_secret)
    except AlpacaCredentialValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "provider": "alpaca_api", "status": result["provider_state"], "environment": result["environment"], "validation_state": "account_verified", "validation_error": result.get("validation_error"), "account": {"id": result["account"]["id"], "display_label": result["account"]["display_label"], "environment": result["account"]["environment"], "provider_state": result["provider_state"], "validation_state": "account_verified", "last_validated_at": result["account"]["last_validated_at"], "summary": result["account"].get("account_summary") or {}}}


@app.post("/providers/public-api/tradelocker_api/connect")
async def connect_tradelocker_public_api_provider(payload: TradeLockerApiConnectRequest, session_user_id: str = Depends(get_required_telegram_user_id)):
    resolved_uid = str(session_user_id).strip()
    await auth_rate_limit.check_user(resolved_uid, auth_rate_limit.PROVIDER_CONNECT)
    label = str(payload.label or "").strip()
    if not label:
        raise HTTPException(status_code=400, detail="label is required")
    try:
        with explicit_reconnect(resolved_uid, "tradelocker_api"):
            result = await connect_tradelocker_api_account(user_id=resolved_uid, label=label, base_url=payload.base_url, account_id=payload.account_id, email=payload.email, password=payload.password, server=payload.server, environment=payload.environment)
    except TradeLockerAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "provider": "tradelocker_api", "status": result["provider_state"], "environment": result["environment"], "validation_state": "account_verified", "validation_error": result.get("validation_error"), "account": {"id": result["account"]["id"], "display_label": result["account"]["display_label"], "external_account_id": result["account"]["external_account_id"], "provider_state": result["provider_state"], "validation_state": "account_verified", "last_validated_at": result["account"]["last_validated_at"]}}


# ── NEW: FundingPips prop firm connector route ─────────────────────────────────
@app.post("/providers/prop-firm/fundingpips/connect")
async def connect_fundingpips_prop_firm_provider(
    payload: FundingPipsPropConnectRequest,
    session_user_id: str = Depends(get_required_telegram_user_id),
):
    resolved_uid = str(session_user_id).strip()
    await auth_rate_limit.check_user(resolved_uid, auth_rate_limit.PROVIDER_CONNECT)
    email = str(payload.email or "").strip()
    password = str(payload.password or "").strip()
    label = str(payload.label or "").strip() or None

    if not email or not password:
        raise HTTPException(status_code=400, detail="email and password are required")

    try:
        with explicit_reconnect(resolved_uid, FUNDINGPIPS_PROP_CONNECTOR):
            result = await connect_fundingpips_prop_firm(
                user_id=resolved_uid,
                email=email,
                password=password,
                label=label,
            )
    except FundingPipsAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except FundingPipsAccountDiscoveryError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {
        "ok": True,
        "provider": "fundingpips",
        "connector_type": "fundingpips_prop",
        "status": "connected",
        "account_count": result["account_count"],
        "accounts": result["accounts"],
    }


@app.post("/webhooks/tradingview/{webhook_token}")
async def ingest_tradingview_webhook_event(webhook_token: str, request: Request):
    raw_body = await request.body()
    if not raw_body:
        raise HTTPException(status_code=400, detail="invalid_payload")
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="malformed_json") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="invalid_payload")
    try:
        result = await ingest_tradingview_event(token=webhook_token, payload=payload)
    except ValueError as exc:
        detail = str(exc)
        if detail in {"invalid_payload", "malformed_json"}:
            raise HTTPException(status_code=400, detail=detail) from exc
        if detail in {"invalid_token", "not_found"}:
            raise HTTPException(status_code=404, detail="not_found") from exc
        raise HTTPException(status_code=400, detail=detail) from exc
    return result


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception(f"Unhandled exception: {exc}")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


# ─── Telegram ─────────────────────────────────────────────────────────────────
async def send_telegram(message: str, chat_id: str = None):
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    cid   = chat_id or os.getenv("TELEGRAM_CHAT_ID")
    if not token or not cid:
        return
    try:
        async with httpx.AsyncClient() as client:
            await client.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": cid, "text": message, "parse_mode": "HTML"})
    except Exception as e:
        logger.error("Telegram send failed (%s)", type(e).__name__)


def resolve_telegram_chat_target(telegram_user_id: str | None = None) -> str | None:
    uid = str(telegram_user_id or "").strip()
    if uid:
        return uid
    return os.getenv("TELEGRAM_CHAT_ID")


def telegram_command_matches(raw_cmd: str, base_cmd: str) -> bool:
    cmd = (raw_cmd or "").strip().lower()
    base = (base_cmd or "").strip().lower()
    if not cmd or not base:
        return False
    if cmd == base:
        return True
    bot_username = TELEGRAM_BOT_USERNAME.strip().lstrip("@").lower()
    return cmd == f"{base}@{bot_username}"


async def setup_telegram_webhook():
    from app.services import community_bot
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        logger.warning("Telegram webhook setup skipped: TELEGRAM_BOT_TOKEN is not configured")
        return
    try:
        async with httpx.AsyncClient() as client:
            res = await client.post(
                f"https://api.telegram.org/bot{token}/setWebhook",
                json={"url": f"{APP_BASE_URL}/telegram/webhook", "secret_token": community_bot.webhook_secret(token)},
            )
            # Never log request URLs or raw HTTPX responses here: the URL contains the bot token.
            if res.is_success:
                logger.info("Telegram webhook registered successfully (HTTP %s)", res.status_code)
            else:
                logger.warning("Telegram webhook registration failed (HTTP %s)", res.status_code)
    except Exception as exc:
        # Exception strings can include the request URL; log only the exception type.
        logger.error("Telegram webhook setup failed (exception type=%s)", type(exc).__name__)


# ─── Schedulers ───────────────────────────────────────────────────────────────
daily_summary_sent: set = set()

async def daily_summary_scheduler():
    logger.info("Daily summary scheduler started")
    while True:
        try:
            now_utc   = datetime.now(timezone.utc)
            from zoneinfo import ZoneInfo
            now_et = now_utc.astimezone(ZoneInfo("America/New_York"))
            if now_et.weekday() < 5:
                today_key = now_et.strftime("%Y-%m-%d")
                target    = now_et.replace(hour=17, minute=5, second=0, microsecond=0)
                if abs((now_et - target).total_seconds()) <= 60 and today_key not in daily_summary_sent:
                    daily_summary_sent.add(today_key)
                    from app.core.database import engine
                    try:
                        async with engine.connect() as conn:
                            result = await conn.execute(text("SELECT user_id FROM telegram_alert_preferences"))
                            user_ids = [r[0] for r in result.fetchall()]
                    except Exception:
                        user_ids = []
                    if user_ids:
                        for uid in user_ids:
                            try:
                                from app.services.bot_reports import api_report
                                from app.services.community_bot import claim_once, deliver
                                report = await api_report(uid, "summary")
                                if report:
                                    await deliver(uid, "summary:" + today_key, report)
                                elif await get_user_primary_account(uid) and await claim_once(uid, "summary-legacy:" + today_key):
                                    # Claimed first: another instance (or a restart within the window) must not resend.
                                    await send_daily_summary(today_key, chat_id=uid, tg_uid=uid)
                            except Exception as e:
                                logger.error(f"Daily summary for {uid}: {e}")
        except Exception as e:
            logger.error(f"Daily summary scheduler: {e}")
        await asyncio.sleep(60)


def _summary_account_header(account_id, account: dict) -> str:
    account_type = str(account.get("accountType") or "").replace("_", " ").title()
    size = account.get("accountSize")
    size_label = f"${size:,.0f}" if _positive(size) else "Size not confirmed"
    return escape(account_type or "Type not confirmed") + " · " + size_label + " · " + escape(str(account_id))


def _summary_risk_line(label: str, reading: dict) -> str:
    pct = reading.get("pct")
    if not _is_number(pct):
        return f"❔ {label}: not confirmed"
    mark = "🚨" if pct >= 90 else "🔴" if pct >= 75 else "⚠️" if pct >= 50 else "✅"
    remaining = reading.get("remaining")
    detail = ""
    if _is_number(remaining):
        if remaining < 0:
            detail = f" (${abs(remaining):,.0f} over limit)"
        elif pct < 100:
            detail = f" (${remaining:,.0f} remaining)"
    status = " · breached" if pct >= 100 else ""
    return f"{mark} {label}: {pct:.0f}%{status}{detail}"


async def send_daily_summary(summary_date: str, chat_id: str = None, tg_uid: str = None):
    if tg_uid:
        acct_id = await get_user_primary_account(tg_uid)
    else:
        acct_id  = PRIMARY_ACCOUNT if PRIMARY_ACCOUNT in account_data_store \
                   else (list(account_data_store.keys())[0] if account_data_store else PRIMARY_ACCOUNT)
    rows     = await db_get_trades_for_date(summary_date, account_id=acct_id)
    trades   = [row_to_trade(r) for r in rows]
    # The trades are historical. Account/risk and payout figures require the live heartbeat.
    acct = get_live_account(acct_id)
    balance = acct.get("balance")
    daily = acct.get("dailyLoss") or {}
    overall = acct.get("overallLoss") or {}
    acct_size = acct.get("accountSize")
    account_header = _summary_account_header(acct_id, acct)
    ev = await evaluate_payout_eligibility(acct_id, acct)

    if trades:
        pnls      = [t.get("pnl") or 0 for t in trades]
        total_pnl = sum(pnls)
        wins      = [p for p in pnls if p > 0]
        losses    = [p for p in pnls if p <= 0]
        win_rate  = round(len(wins) / len(pnls) * 100)
        best      = max(pnls); worst = min(pnls)
        best_t    = next(t for t in trades if (t.get("pnl") or 0) == best)
        worst_t   = next(t for t in trades if (t.get("pnl") or 0) == worst)
        avg_win   = sum(wins)   / len(wins)   if wins   else 0
        avg_loss  = sum(losses) / len(losses) if losses else 0
        pf        = round(sum(wins) / abs(sum(losses)), 2) if losses and sum(losses) != 0 else "∞"
    else:
        total_pnl = 0; wins = []; losses = []

    streak      = await db_get_green_streak(account_id=acct_id)
    streak_line = ""
    if streak >= 3:         streak_line = f"🔥 <b>{streak}-day green streak!</b>\n"
    elif streak == 2:       streak_line = "🔥 2-day green streak — stay focused.\n"
    elif streak == 1 and total_pnl > 0: streak_line = "✨ First green day of a new streak.\n"

    day_icon = "😴" if not trades else ("🟢" if total_pnl > 0 else ("⚪" if total_pnl == 0 else "🔴"))

    daily_line = _summary_risk_line("Daily", daily)
    overall_line = _summary_risk_line("Overall", overall)
    bal_line = ""
    if _is_number(balance):
        overall_change = f" ({balance - acct_size:+,.2f} overall)" if _positive(acct_size) else ""
        bal_line = f"💰 Balance: <b>${balance:,.2f}</b>{overall_change}\n"

    if not trades:
        is_fri   = datetime.strptime(summary_date, "%Y-%m-%d").weekday() == 4
        wknd_note = "Rest up. Markets open Monday 6 PM ET 🌙" if is_fri \
                    else f"{daily_line}\n{overall_line}"
        await send_telegram(f"😴 <b>Market Close — {summary_date}</b>\n{'─'*28}\n\nNo trades today.\n\n{bal_line}{'─'*28}\n{wknd_note}\n\n{'─'*28}\n{format_payout_status(ev, short=True)}", chat_id=chat_id)
        return

    trade_lines = "\n".join([f"  {'✅' if (t.get('pnl') or 0) > 0 else '❌'} {t.get('symbol','?')} {t.get('direction','?')} {'+'if(t.get('pnl') or 0)>=0 else ''}{(t.get('pnl') or 0):.2f}" for t in trades])
    await send_telegram(
        f"{day_icon} <b>Market Close — {summary_date}</b>\n<i>{account_header}</i>\n{'─'*28}\n\n"
        f"{streak_line}📊 <b>Today</b>\n  Net P&L: <b>{'+'if total_pnl>=0 else ''}{total_pnl:.2f}</b>\n"
        f"  Trades: {len(trades)}  (W:{len(wins)} L:{len(losses)})\n  Win Rate: {win_rate}%  |  PF: {pf}\n"
        f"  Best: {best_t.get('symbol','?')} +{best:.2f}  |  Worst: {worst_t.get('symbol','?')} {worst:.2f}\n"
        f"  Avg W: +{avg_win:.2f}  |  Avg L: {avg_loss:.2f}\n\n<b>Trades</b>\n{trade_lines}\n\n"
        f"{'─'*28}\n<b>Risk Tomorrow</b>\n{daily_line}\n"
        f"{overall_line}\n\n"
        f"{bal_line}{'─'*28}\n{format_payout_status(ev, short=True)}\n\nSee you tomorrow 🎯", chat_id=chat_id)
    logger.info(f"Daily summary sent: {summary_date} | P&L: {total_pnl:.2f}")


weekend_alerted: set = set()

async def weekend_scheduler():
    logger.info("Weekend scheduler started")
    while True:
        try:
            now_utc   = datetime.now(timezone.utc)
            from zoneinfo import ZoneInfo
            now_et = now_utc.astimezone(ZoneInfo("America/New_York"))
            if now_et.weekday() == 4:
                today_key = now_et.strftime("%Y-%m-%d")
                for warn_hour, warn_min, label, icon in [(16, 0, "1 HOUR", "⚠️"), (16, 30, "30 MINUTES", "🔴"), (16, 45, "15 MINUTES", "🚨")]:
                    key = f"{today_key}_{warn_hour}_{warn_min}"
                    if key in weekend_alerted:
                        continue
                    target = now_et.replace(hour=warn_hour, minute=warn_min, second=0, microsecond=0)
                    if abs((now_et - target).total_seconds()) <= 60:
                        weekend_alerted.add(key)
                        from app.services import community_bot
                        await community_bot.market_alert("weekend:" + key, "Friday market close",
                            f"5:00 pm New York · {label.lower()}",
                            "Check your instrument’s trading hours and your account’s weekend holding rules.",
                            "Session reminder")
        except Exception as e:
            logger.error(f"Weekend scheduler: {e}")
        await asyncio.sleep(60)


news_cache: list = []; news_alerted: set = set(); news_last_fetch = None

def is_index_relevant(event: dict) -> bool:
    currency = (event.get("country") or "").upper()
    title    = (event.get("title")   or "").lower()
    impact   = (event.get("impact")  or "").lower()
    if impact not in ["high", "red", "3"]: return False
    if currency in INDEX_CURRENCIES:       return True
    return any(kw in title for kw in INDEX_KEYWORDS)

async def fetch_news_calendar() -> list:
    global news_cache, news_last_fetch
    now = datetime.now(timezone.utc)
    if news_last_fetch and 0 <= (now - news_last_fetch).total_seconds() < 3600:
        return news_cache
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            res = await client.get("https://nfs.faireconomy.media/ff_calendar_thisweek.json", headers={"User-Agent": "Mozilla/5.0"})
            if res.status_code == 200:
                rows = res.json()
                if not isinstance(rows, list) or not all(
                    isinstance(row, dict) and all(isinstance(row.get(k), str) for k in ("country", "title", "impact", "date"))
                    for row in rows
                ):
                    return news_cache
                news_cache = rows
                news_last_fetch = now
                logger.info(f"News calendar: {len(news_cache)} events fetched")
                return news_cache
    except Exception as e:
        logger.error(f"News fetch error: {e}")
    return news_cache

def parse_event_time(event: dict):
    try:
        date_str = event.get("date", ""); time_str = event.get("time", "")
        if "T" in date_str:
            event_time = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
            return event_time.astimezone(timezone.utc) if event_time.tzinfo else None
        if not date_str or not time_str or time_str.lower() in ["", "all day", "tentative"]:
            return None
        dt_date  = datetime.strptime(date_str, "%m-%d-%Y").date()
        time_str = time_str.strip().lower()
        dt_time  = (datetime.strptime(time_str, "%I:%M%p") if ":" in time_str else datetime.strptime(time_str, "%I%p")).time()
        naive    = datetime.combine(dt_date, dt_time)
        from zoneinfo import ZoneInfo
        return naive.replace(tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)
    except Exception:
        return None

async def news_scheduler():
    logger.info("News scheduler started")
    while True:
        try:
            events = await fetch_news_calendar()
            now    = datetime.now(timezone.utc)
            for event in events:
                if not is_index_relevant(event): continue
                et = parse_event_time(event)
                if not et: continue
                mins = (et - now).total_seconds() / 60
                key  = f"{event.get('title','')}_{et.isoformat()}"
                if WARN_MINUTES - 1 <= mins <= WARN_MINUTES + 1 and key not in news_alerted:
                    news_alerted.add(key)
                    await send_news_alert(event, et, round(mins))
                key30 = f"30min_{key}"
                tl    = (event.get("title") or "").lower()
                if any(w in tl for w in ["speech", "fomc", "powell", "fed chair", "testimony"]) and 29 <= mins <= 31 and key30 not in news_alerted:
                    news_alerted.add(key30)
                    await send_news_alert(event, et, round(mins))
        except Exception as e:
            logger.error(f"News scheduler: {e}")
        await asyncio.sleep(60)

async def send_news_alert(event: dict, event_time: datetime, minutes: int):
    from app.services import community_bot
    from zoneinfo import ZoneInfo
    title = event.get("title") or "Economic release"
    currency = event.get("country") or ""
    stamp = event_time.astimezone(ZoneInfo("America/New_York"))
    detail = f"{currency} · {stamp:%b %d, %I:%M %p %Z}"
    family = "CPI" if currency == "CAD" and "cpi" in title.lower() else title
    if family == "CPI" and title != family:
        title = "Canadian inflation report"
        caption = "Headline CPI tracks household prices. Median and trimmed CPI help show whether inflation is broad-based."
    else:
        caption = f"{title} is scheduled for {stamp:%I:%M %p %Z}."
        for field in ("forecast", "previous"):
            if event.get(field):
                caption += f" {field.title()}: {event[field]}."
    await community_bot.market_alert(f"calendar:{currency}:{family}:{event_time.isoformat()}:{30 if minutes >= 20 else 10}",
                                    title, detail, caption, "Coming up")


# ─── In-memory live state ─────────────────────────────────────────────────────
account_data_store: dict = {}


def get_live_account(account_id: str) -> dict:
    acct = account_data_store.get(account_id, {})
    if not acct or acct.get("clockWarning") or (acct.get("last_attempt_at") and not acct.get("last_updated")):
        return {}
    age = account_age_seconds(acct)
    return {} if age is not None and age > ACCOUNT_DATA_TTL_SECONDS else acct


def timestamp_age_seconds(value):
    instant = observed_time(value)
    return max(0.0, (datetime.now(timezone.utc) - instant).total_seconds()) if instant else None


def account_age_seconds(acct: dict) -> float | None:
    ages = (timestamp_age_seconds(acct.get("last_updated")), timestamp_age_seconds(acct.get("timestamp")))
    return max((age for age in ages if age is not None), default=None)


async def sync_live_accounts(user_id: str, account_ids: list[str] | None = None) -> set[str]:
    """Reconcile this process's cache with the database and return the user's ACTIVE account ids.

    * The active set comes from trading_accounts on every call, so it reflects a disconnect handled by any
      replica, not just this one.
    * Cached entries of this user for accounts outside the active set (disconnected, deactivated) are
      evicted, so no response or later lookup in this process can use their live values.
    * Newer stored heartbeats are loaded into the cache (restart / other replica); a newer in-memory entry
      is never overwritten.
    Raises if the database cannot be read: callers decide how to fail (status fails closed)."""
    if not user_id:
        return set()
    rows = await live_status.load_active_heartbeats(user_id, account_ids)
    active = set(rows)
    scope = None if account_ids is None else {str(a) for a in account_ids}
    for aid in [a for a, acct in list(account_data_store.items())
                if acct.get("_owner") == user_id and a not in active and (scope is None or a in scope)]:
        account_data_store.pop(aid, None)
    for aid, hb in rows.items():
        if not hb:
            continue
        received = live_status.received_at_naive_utc(hb)
        attempted = hb.get("last_attempt_at") or received
        if not attempted:
            continue
        current = account_data_store.get(aid)
        if current and current.get("_owner") not in (None, user_id):
            continue
        if current and str(current.get("last_attempt_at") or current.get("last_updated") or "") >= attempted:
            continue
        observation = observed_time(hb.get("timestamp"))
        receipt = observed_time(hb.get("received_at"))
        if observation and receipt and observation > receipt + timedelta(seconds=30):
            hb = {**hb, "clockWarning": True}
        hb = ExtensionData.discard_legacy_scrape_defaults(hb)
        account_data_store[aid] = {**{k: v for k, v in hb.items() if k not in ("received_at", "discardedFutureTimestamp")}, "accountId": aid,
                                   "positionsReconciled": hb.get("positionsReconciled") is True,
                                   "closedTrades": [], "telegramUserId": user_id, "_owner": user_id,
                                   "last_updated": received}
    return active


async def hydrate_live_accounts(user_id: str, account_ids: list[str] | None = None) -> None:
    """Best-effort sync_live_accounts for paths that must not fail on a database error."""
    try:
        await sync_live_accounts(user_id, account_ids)
    except Exception as exc:
        logger.warning("Live status hydrate failed: exception_type=%s", type(exc).__name__)


def get_primary_account_id() -> str:
    if PRIMARY_ACCOUNT in account_data_store:
        return PRIMARY_ACCOUNT
    return list(account_data_store.keys())[0] if account_data_store else PRIMARY_ACCOUNT


async def get_user_primary_account(telegram_user_id: str) -> str:
    if not telegram_user_id:
        return get_primary_account_id()
    accounts = await db_get_user_accounts(telegram_user_id)
    if accounts:
        for a in accounts:
            if get_live_account(a["account_id"]):
                return a["account_id"]
        return accounts[0]["account_id"]
    return ""


# ─── Telegram bot commands ────────────────────────────────────────────────────
@app.get("/telegram/profile-status")
async def telegram_profile_status():
    from app.services import community_bot
    return {"mobile_alerts_version": 2, "midnight_avatar_verified": community_bot.profile_verified, "private_menu_verified": community_bot.profile_verified,
            "default_and_english_verified": community_bot.profile_verified,
            "verified_text": community_bot.PROFILE_TEXT if community_bot.profile_verified else None}


@app.post("/telegram/webhook")
async def telegram_webhook(request: Request):
    from app.services import community_bot
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token or not hmac.compare_digest(request.headers.get("X-Telegram-Bot-Api-Secret-Token", ""), community_bot.webhook_secret(token)):
        raise HTTPException(status_code=403, detail="Invalid Telegram webhook")
    body     = await request.json()
    from app.services import telegram_menu as menu
    if "callback_query" in body:
        query = body["callback_query"]
        data = query.get("data") if isinstance(query, dict) else None
        if isinstance(data, str) and data.startswith("gr:"):
            from app.services import guardian_review
            result = await guardian_review.callback(query)
            origin = menu.private_origin(query, TELEGRAM_BOT_USERNAME)
            if result == {"ok": True} and origin and discipline_routes.is_single_founder(origin[0]):
                return menu.unavailable(query)
            return result
        tap = menu.private_tap(query, TELEGRAM_BOT_USERNAME)
        if tap is None or not discipline_routes.is_single_founder(tap[0]):
            return menu.unavailable(query)
        uid, number, view = tap
        await menu.acknowledge(query["id"], uid)
        if view in menu.VIEWS:
            text = menu.VIEWS[view]
            if view == "guardian":
                from app.services import guardian_alerts
                if uid == guardian_alerts.owner():
                    text = await guardian_alerts.command(uid, "/guardian_status", number) or text
            return {"method": "editMessageText", "chat_id": uid, "message_id": number,
                    "text": text, "reply_markup": menu.keyboard(view)}
        return await _telegram_report(uid, view)
    message = body.get("message")
    if not isinstance(message, dict) or not isinstance(message.get("text"), str):
        return {"ok": True}
    chat, tg_from = message.get("chat"), message.get("from")
    if (not isinstance(chat, dict) or not isinstance(tg_from, dict) or chat.get("type") != "private"
            or type(chat.get("id")) is not int or chat["id"] <= 0 or type(tg_from.get("id")) is not int
            or tg_from["id"] != chat["id"] or tg_from.get("is_bot", False) is not False
            or any(k in message for k in ("forward_origin", "forward_from", "forward_date", "via_bot",
                                          "sender_chat", "is_automatic_forward", "business_connection_id"))):
        return {"ok": True}
    from app.services.bot_reports import COMMANDS
    tg_uid = str(tg_from["id"])
    founder = discipline_routes.is_single_founder(tg_uid)
    action, page = menu.route(message["text"])
    if action:
        try:
            return await asyncio.wait_for(_telegram_keyboard(tg_uid, action, message.get("message_id"), page), 7)
        except Exception as exc:
            logger.warning("Telegram keyboard unavailable (%s)", type(exc).__name__)
            return menu.message(tg_uid, "TaliTrade · Could not verify the result. Reopen the tool to check.")
    cmd = message["text"].strip().lower()
    command, payload = (cmd.split(None, 1) + ["", ""])[:2]

    def reply(message):
        return menu.message(tg_uid, message)

    if payload and telegram_command_matches(command, "/alerts"):
        return reply("No change. Open Alerts to choose your preference.")
    from app.services import guardian_alerts
    pilot_command = "/stop" if telegram_command_matches(command, "/stop") else cmd
    if founder:
        # Match qualified opt-outs, even with extra whitespace or trailing text.
        actions = ("/guardian_on", "/guardian_off", "/guardian_status", "/guardian_test",
                   "/guardian_fast", "/guardian_slow", "/guardian_probe", "/guardian_rearm", "/guardian_pause_test", "/guardian_review_test", "/stop")
        pilot_command = next((a for a in actions if telegram_command_matches(command, a)), cmd)
        if payload and pilot_command in actions and pilot_command not in {"/stop", "/guardian_off", "/guardian_slow"}:
            return reply("No change. Send the command on its own.")
    if founder and tg_uid == guardian_alerts.owner() and pilot_command in {"/guardian_pause_test", "/guardian_rearm"}:
        from app.services import guardian_pause_drill
        drill = guardian_pause_drill.handle(tg_uid, pilot_command, message)
        if drill is not None:
            return drill
    if tg_uid == guardian_alerts.owner() and pilot_command == "/guardian_review_test":
        from app.services import guardian_review
        return await guardian_review.rehearse(tg_uid, message.get("message_id"))
    if tg_uid == guardian_alerts.owner() and pilot_command in {"/guardian_on", "/guardian_off", "/guardian_status", "/guardian_test", "/guardian_fast", "/guardian_slow", "/guardian_probe", "/guardian_rearm", "/stop"}:
        if pilot_command == "/guardian_rearm":
            return reply(await guardian_alerts.rearm(tg_uid, message.get("message_id"), message.get("date")))
        notice = await guardian_alerts.command(tg_uid, pilot_command, message.get("message_id"))
        if pilot_command != "/stop":
            return reply(notice) if notice else {"ok": True}
    name = next((key for key in COMMANDS if telegram_command_matches(command, "/" + key)), None)
    if name == "help" or cmd == "menu" or telegram_command_matches(command, "/menu"):
        return reply(menu.HOME)
    if not name:
        return reply(menu.HOME) if cmd.startswith("/") else {"ok": True}
    if name in {"alerts", "stop"}:
        number = message.get("message_id")
        if type(number) is not int or number <= 0:
            return reply("Could not verify the request. Send the command again.")
        changed = await community_bot.subscribe(tg_uid, name == "alerts", message_id=number)
        if changed is False:
            return reply("That request was already handled or superseded. Open Alerts to check.")
        return reply("Private account and market alerts enabled. Send /stop to turn them off."
                     if name == "alerts" else "Subscribed account and market alerts are off.")
    if name == "start":
        await db_upsert_user({key: tg_from.get(key) for key in ("id","username","first_name","last_name")})
        return await menu.welcome(tg_uid)
    return await _telegram_report(tg_uid, name, payload, native=not founder, allow_legacy=True)


async def _telegram_keyboard(uid, action, number, page=1):
    from app.services import community_bot, telegram_menu as menu
    founder = discipline_routes.is_single_founder(uid)
    if action == "back":
        return menu.message(uid, menu.HOME)
    if action == "hide":
        return menu.message(uid, "Keyboard hidden. Send menu to bring it back.", "hide")
    if action == "dashboard":
        return menu.launch(uid, founder=founder)
    if action == "help":
        return menu.message(uid, menu.GUIDE, "help")
    if action == "channel":
        return menu.message(uid, "TaliTrade · Official channel\n" + community_bot.CHANNEL, "help")
    if action == "reports":
        return menu.message(uid, "TaliTrade · Reports\nDay review checks history coverage. Today and 7 days "
                            "show imported closes, which can be incomplete. All dates use UTC.", "reports")
    if action in ("guardian", "review"):
        from app.services import tris_review
        body, more = await tris_review.review(uid, action, page)
        if action == "guardian" and page == 1 and len(body) < 3800:
            body += "\n\n" + menu.PRO_GUIDE
        return menu.message(uid, "TaliTrade · " + menu.LABELS[action] + "\n" + body, action,
                            page=page, more=more, pilot=founder)
    if action in menu.REPORTS or action == "accounts":
        return await _telegram_report(uid, action, native=True)
    return await menu.settings(uid, action, number)


async def _telegram_report(tg_uid, name, payload="", *, native=False, allow_legacy=False):
    from app.services import community_bot, telegram_menu as menu
    from app.services.bot_reports import api_report
    chat_id = tg_uid
    command = "/" + name

    def reply(message):
        if native:
            title = menu.REPORTS.get(name, "Accounts")
            return menu.message(tg_uid, f"TaliTrade · {title}\n{message}", "reports" if name in menu.REPORTS else "home")
        result = {"method": "sendMessage", "chat_id": chat_id, "text": message[:4050]}
        if discipline_routes.is_single_founder(tg_uid):
            result["reply_markup"] = menu.keyboard(name)
        return result

    if name == "accounts":
        return reply(await community_bot.accounts(tg_uid))
    if name in {"status","today","journal","week","summary","payout"}:
        report = None if payload.strip() == "legacy" else await api_report(tg_uid, name)
        if report:
            return reply(report)
        if (native and not allow_legacy) or not await get_user_primary_account(tg_uid):
            return reply("Connect an account at https://www.talitrade.com/app with this Telegram login, then send /accounts.")
    if name == "news":
        from app.services.bot_releases import published
        calendar = await upcoming_news()
        try:
            latest = await published()
        except Exception:
            latest = []
        if latest:
            url, title, period, brief = latest[0]
            return reply(f"{title} · {period}\n{brief}\n{url}\n\n{calendar}")
        return reply(calendar)
    cmd = command
    dispatch = {"/status": handle_status, "/today": handle_today, "/journal": handle_journal}
    for c, fn in dispatch.items():
        if telegram_command_matches(cmd, c):
            await fn(chat_id, tg_uid=tg_uid); return {"ok": True}

    if telegram_command_matches(cmd, "/payout"):    await handle_payout(chat_id, tg_uid=tg_uid)
    elif telegram_command_matches(cmd, "/summary"):  await send_daily_summary(date.today().isoformat(), chat_id=chat_id, tg_uid=tg_uid)
    elif telegram_command_matches(cmd, "/week"):     await send_weekly_summary(chat_id=chat_id, tg_uid=tg_uid)
    return {"ok": True}


async def handle_payout(chat_id: str, tg_uid: str = None):
    acct_id = await get_user_primary_account(tg_uid) if tg_uid else get_primary_account_id()
    acct    = get_live_account(acct_id)
    if not acct:
        await send_telegram("📡 No live data — open FundingPips in your browser first.", chat_id=chat_id)
        return
    ev = await evaluate_payout_eligibility(acct_id, acct)
    await send_telegram(f"💸 <b>Payout Check — {acct_id}</b>\n{'─'*28}\n\n{format_payout_status(ev, short=False)}", chat_id=chat_id)


async def upcoming_news():
    from zoneinfo import ZoneInfo
    events = await fetch_news_calendar()
    if not events and not news_last_fetch:
        return "The economic calendar is temporarily unavailable. Try /news again shortly."
    now = datetime.now(timezone.utc)
    upcoming = sorted(((stamp, event) for event in events if is_index_relevant(event)
                      and (stamp := parse_event_time(event)) and now < stamp <= now + timedelta(hours=8)),
                      key=lambda item: item[0])
    if not upcoming:
        return "No high-impact events listed for the next eight hours."
    lines = ["Next eight hours"]
    for stamp,event in upcoming[:8]:
        local = stamp.astimezone(ZoneInfo("America/New_York"))
        lines.append(f"{local:%I:%M %p %Z} · {event.get('country','')} · {event.get('title','Economic release')}")
    return "\n".join(lines)


def _money(value) -> str | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return f"${number:,.2f}" if math.isfinite(number) else None


def _limit_block(label: str, meter: dict) -> str:
    """One loss meter for the legacy /status reply. Only a positive limit the source actually reported is
    used; nothing is assumed. A missing reading is shown as missing, never as 0 % used."""
    meter = meter if isinstance(meter, dict) else {}
    used, limit = meter.get("used"), meter.get("limit")
    pct = limit_usage_percent(used, limit)
    used_text = _money(used)
    if pct is None:
        detail = f"Used: {used_text}" if used_text else "No reading reported"
        return f"⚪ <b>{label}</b>  limit not confirmed\n  {detail}"
    icon = "🚨" if pct >= 90 else "🔴" if pct >= 75 else "⚠️" if pct >= 50 else "✅"
    filled = max(0, min(10, round(pct / 10)))
    remaining = float(limit) - float(used or 0)
    if remaining >= 0:
        remaining_text = f"<b>{_money(remaining)}</b>"
    else:
        remaining_text = f"<b>-{_money(-remaining)}</b> (limit exceeded)"
    bar = "█" * filled + "░" * (10 - filled)
    return (f"{icon} <b>{label}</b>  {pct}%\n  {bar}  {used_text or '$0.00'} / {_money(limit)}\n"
            f"  Remaining: {remaining_text}")


def format_legacy_status(acct_id: str, acct: dict, payout_text: str, now: datetime | None = None) -> str:
    """Text of the legacy (extension-fed) /status reply."""
    def figure(key):
        return _money(acct.get(key)) or "not reported"
    size = acct.get("accountSize")
    try:
        size_text = f" | ${float(size) / 1000:,.0f}K" if size and float(size) > 0 else ""
    except (TypeError, ValueError):
        size_text = ""
    try:
        profit = float(acct.get("profit"))
        profit_text = f"{'+' if profit >= 0 else ''}{profit:,.2f}"
    except (TypeError, ValueError):
        profit_text = "not reported"
    last = str(acct.get("last_updated") or "")
    age_line = "🕐 Last update time unknown"
    if last:
        try:
            age = ((now or datetime.utcnow()) - datetime.fromisoformat(last)).total_seconds()
            age_line = f"🕐 {last[:19].replace('T', ' ')} UTC ({max(0, int(age // 60))} min ago)"
        except ValueError:
            age_line = f"🕐 {last[:19]} UTC"
    risk = acct.get("riskPerTradeIdea") or {}
    risk_block = ""
    if risk.get("applicable"):
        risk_block = _limit_block("Trade Idea Risk", {"used": risk.get("combined"), "limit": risk.get("limit")}) + "\n\n"
    rule = "─" * 28
    account_type = acct.get("accountType") or "account type not reported"
    return (f"📊 <b>TaliTrade — {acct_id}</b>\n<i>{account_type}{size_text}</i>\n{rule}\n\n"
            f"💰 Balance: <b>{figure('balance')}</b>\n📈 Equity: <b>{figure('equity')}</b>\n"
            f"📉 P&L: <b>{profit_text}</b>\n\n{rule}\n"
            f"{risk_block}{_limit_block('Daily Loss', acct.get('dailyLoss'))}\n\n"
            f"{_limit_block('Overall Loss', acct.get('overallLoss'))}\n\n"
            f"{rule}\n{payout_text}\n\n{age_line}")


async def handle_status(chat_id: str, tg_uid: str = None):
    acct_id = await get_user_primary_account(tg_uid) if tg_uid else get_primary_account_id()
    acct    = get_live_account(acct_id)
    if not acct:
        await send_telegram("📡 No live data — open FundingPips in your browser first.", chat_id=chat_id)
        return
    ev = await evaluate_payout_eligibility(acct_id, acct)
    await send_telegram(format_legacy_status(acct_id, acct, format_payout_status(ev, short=True)), chat_id=chat_id)


async def handle_today(chat_id: str, tg_uid: str = None):
    acct_id      = await get_user_primary_account(tg_uid) if tg_uid else get_primary_account_id()
    today        = date.today().isoformat()
    rows         = await db_get_trades_today(account_id=acct_id)
    today_trades = [row_to_trade(r) for r in rows]
    if not today_trades:
        await send_telegram(f"📅 No trades logged today ({today}).", chat_id=chat_id)
        return
    total_pnl = sum(t.get("pnl") or 0 for t in today_trades)
    wins      = [t for t in today_trades if (t.get("pnl") or 0) > 0]
    win_rate  = round(len(wins) / len(today_trades) * 100)
    lines = [f"{'✅' if (t.get('pnl') or 0) > 0 else '❌'} {t.get('symbol','?')} {t.get('direction','?')} <b>{'+'if(t.get('pnl') or 0)>=0 else ''}{(t.get('pnl') or 0):.2f}</b> @ {(t.get('closedAt') or '')[11:16]}" for t in today_trades]
    await send_telegram(f"📅 <b>Today — {today}</b>\n{'─'*28}\n\n" + "\n".join(lines) + f"\n\n{'─'*28}\nP&L: <b>{'+'if total_pnl>=0 else ''}{total_pnl:.2f}</b> | {len(today_trades)} trades | WR: {win_rate}%", chat_id=chat_id)


async def handle_journal(chat_id: str, tg_uid: str = None):
    acct_id = await get_user_primary_account(tg_uid) if tg_uid else get_primary_account_id()
    rows    = await db_get_trades(account_id=acct_id, limit=10)
    recent  = [row_to_trade(r) for r in rows]
    if not recent:
        await send_telegram("📒 No trades in journal yet.", chat_id=chat_id)
        return
    total_pnl = sum(t.get("pnl") or 0 for t in recent)
    wins      = len([t for t in recent if (t.get("pnl") or 0) > 0])
    lines = [f"{'✅' if (t.get('pnl') or 0) > 0 else '❌'} <b>{t.get('symbol','?')}</b> {t.get('direction','?')} {'+'if(t.get('pnl') or 0)>=0 else ''}{(t.get('pnl') or 0):.2f} | {(t.get('closedAt') or '')[:10]}" for t in recent]
    await send_telegram(f"📒 <b>Last {len(recent)} Trades</b>\n{'─'*28}\n\n" + "\n".join(lines) + f"\n\n{'─'*28}\nP&L: <b>{'+'if total_pnl>=0 else ''}{total_pnl:.2f}</b> | WR: {round(wins/len(recent)*100)}%", chat_id=chat_id)


# ─── Weekly summary ────────────────────────────────────────────────────────────
async def send_weekly_summary(chat_id: str = None, tg_uid: str = None):
    acct_id = await get_user_primary_account(tg_uid) if tg_uid else get_primary_account_id()
    from app.core.database import engine
    week_start = (date.today() - timedelta(days=6)).isoformat()
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT * FROM trades WHERE account_id=:a AND COALESCE(closed_at, logged_at) >= :ws AND (source='scraper' OR source IS NULL) ORDER BY COALESCE(closed_at, logged_at) ASC"), {"a": acct_id, "ws": week_start})
        rows = [dict(r) for r in result.mappings().all()]
    trades = [row_to_trade(r) for r in rows]
    if not trades:
        await send_telegram(f"📅 <b>Weekly Report</b>\n{'─'*28}\n\nNo trades this week.", chat_id=chat_id)
        return
    pnls      = [t.get("pnl") or 0 for t in trades]; total_pnl = sum(pnls)
    wins      = [p for p in pnls if p > 0]; losses = [p for p in pnls if p < 0]
    win_rate  = round(len(wins) / len(pnls) * 100); gp, gl = sum(wins), abs(sum(losses))
    pf        = round(gp / gl, 2) if gl > 0 else "∞"
    sym_pnl: dict = {}
    for t in trades:
        s = t.get("symbol") or "?"; sym_pnl[s] = sym_pnl.get(s, 0) + (t.get("pnl") or 0)
    best_sym  = max(sym_pnl, key=sym_pnl.get); worst_sym = min(sym_pnl, key=sym_pnl.get)
    trading_days = len({(t.get("closedAt") or t.get("loggedAt") or "")[:10] for t in trades if (t.get("closedAt") or t.get("loggedAt"))})
    acct = get_live_account(acct_id)
    account_header = _summary_account_header(acct_id, acct)
    ev = await evaluate_payout_eligibility(acct_id, acct)
    icon = "🟢" if total_pnl > 0 else ("🔴" if total_pnl < 0 else "⚪")
    await send_telegram(f"{icon} <b>Weekly Report</b>\n<i>{account_header}</i>\n<i>{week_start} → {date.today().isoformat()}</i>\n{'─'*28}\n\n📊 <b>Performance</b>\n  Net P&L: <b>{'+'if total_pnl>=0 else ''}{total_pnl:.2f}</b>\n  Trades: {len(trades)}  (W:{len(wins)} L:{len(losses)})\n  Win Rate: {win_rate}%  |  PF: {pf}\n  Trading Days: {trading_days}\n\n🏆 Best Symbol:  {best_sym}  ({'+' if sym_pnl[best_sym]>=0 else ''}{sym_pnl[best_sym]:.2f})\n📉 Worst Symbol: {worst_sym}  ({'+' if sym_pnl[worst_sym]>=0 else ''}{sym_pnl[worst_sym]:.2f})\n\n{'─'*28}\n{format_payout_status(ev, short=True)}", chat_id=chat_id)
    logger.info(f"Weekly summary sent: {acct_id} | P&L: {total_pnl:.2f}")


# ─── Extension endpoints ──────────────────────────────────────────────────────
TelemetrySource = Literal["reported", "verified", "estimated", "unknown", "stale"]


class ExtensionAccountTelemetry(BaseModel):
    accountType: str | None = None
    accountSize: int | None = None
    accountTypeSource: TelemetrySource | None = None
    accountSizeSource: TelemetrySource | None = None

    @model_validator(mode="before")
    @classmethod
    def discard_legacy_scrape_defaults(cls, raw):
        # v1.2 always includes riskPerTradeIdea on heartbeats, even when
        # inapplicable. Its default count is indistinguishable from a real zero.
        if not isinstance(raw, dict) or raw.get("accountSizeSource") is not None:
            return raw
        legacy = "riskPerTradeIdea" in raw or raw.get("accountType") in (
            "2step_master", "2step_eval", "2steppro_master", "2steppro_eval",
            "1step_master", "1step_eval", "zero_master",
        )
        if not legacy:
            return raw
        data = dict(raw)
        if data.get("hasPositions") is False and data.get("openPositionCount") == 0:
            data.update(hasPositions=None, openPositionCount=None)
        guessed_size = data.get("accountSize") == 10000
        guessed_type = data.get("accountType") == "2step_master" and not data.get("accountTypeSource")
        if guessed_size:
            data["accountSize"] = None
        if guessed_type:
            data.update(accountType=None, isMaster=False)
        legacy_heartbeat = "riskPerTradeIdea" in raw or "hasPositions" in raw
        if legacy_heartbeat:
            # v1.2 substitutes cached balances and derives equity without a source bit.
            data.update(balance=None, equity=None, profit=None, extensionUpgradeRequired=True)
        if legacy_heartbeat or guessed_size or guessed_type:
            # v1.2 derives these limits and alerts from its guessed rules.
            data.update(dailyLoss=None, overallLoss=None, riskPerTradeIdea=None,
                        dailyLossLimit=None, overallLossLimit=None, alerts=[])
            if isinstance(data.get("closedTrades"), list):
                data["closedTrades"] = [
                    dict(t, balanceAfter=None, dailyLossLimit=None, overallLossLimit=None) if isinstance(t, dict) else t
                    for t in data["closedTrades"]
                ]
        return data

    @field_validator("accountSize", mode="before")
    @classmethod
    def reject_boolean_size(cls, value):
        if isinstance(value, bool):
            raise ValueError("account size must be numeric")
        return value

    @model_validator(mode="after")
    def normalize_account_telemetry(self):
        # Extension credentials can report observations. Provider verification is server-owned.
        for field in ("accountType", "accountSize"):
            value = getattr(self, field)
            source_field = field + "Source"
            source = getattr(self, source_field)
            if (not value) or (field == "accountSize" and value <= 0):
                setattr(self, field, None)
                setattr(self, source_field, source if source in {"estimated", "stale"} else "unknown")
            elif source in {"estimated", "unknown", "stale"}:
                setattr(self, field, None)
            else:
                setattr(self, source_field, "reported")
        return self


class ExtensionData(ExtensionAccountTelemetry):
    extensionUpgradeRequired: bool = False
    profit: float | None = None
    balance: float | None = None
    equity: float | None = None
    accountId: str | None = Field(default=None, max_length=64)
    accountLabel: str | None = None
    isMaster: bool = False
    hasPositions: bool | None = Field(default=None, strict=True)
    openPositionCount: int | None = Field(default=None, ge=0, strict=True)
    positions: list = Field(default_factory=list, max_length=500)
    riskPerTradeIdea: dict | None = None
    dailyLoss: dict | None = None
    overallLoss: dict | None = None
    alerts: list = Field(default_factory=list, max_length=50)
    closedTrades: list = Field(default_factory=list, max_length=200)
    timestamp: str | None = None
    url: str | None = None
    telegramUserId: str | None = None


def has_complete_position_snapshot(data: ExtensionData) -> bool:
    """Only reconcile absent positions when the heartbeat establishes a complete snapshot."""
    count = data.openPositionCount
    listed = len(data.positions)
    if data.hasPositions is False:
        return listed == 0 and count == 0
    if data.hasPositions is None and "hasPositions" in data.model_fields_set:
        return False
    return count is not None and count == listed and (count > 0 or data.hasPositions is None)


class TradeData(ExtensionAccountTelemetry):
    accountId: str | None = Field(default=None, max_length=64)
    symbol: str | None = None
    direction: str | None = None
    volume: float | None = None
    openPrice: float | None = None
    closePrice: float | None = None
    pnl: float | None = None
    balanceAfter: float | None = None
    equityAfter: float | None = None
    dailyLossUsed: float | None = None
    dailyLossLimit: float | None = None
    overallLossUsed: float | None = None
    overallLossLimit: float | None = None
    closedAt: str | None = None
    closeOccurrence: int = Field(default=0, strict=True, ge=0, le=9999)
    source: str | None = "realtime"

    @field_validator("pnl", mode="before")
    @classmethod
    def reject_boolean_pnl(cls, value):
        if isinstance(value, bool):
            raise ValueError("trade P&L must be numeric")
        return value


ALLOWED_EXTENSION_TRADE_SOURCES = {"scraper", "realtime"}


def closed_trade_fingerprint(account_id: str, ct: dict) -> str:
    fields = {k: ct.get(k) for k in ("symbol", "direction", "volume", "openPrice", "pnl", "balanceAfter")}
    return hashlib.sha256(json.dumps({"account": account_id, **fields}, sort_keys=True, default=str).encode()).hexdigest()


@asynccontextmanager
async def heartbeat_transaction(user_id, account_id):
    from app.core.database import engine
    async with engine.begin() as conn:
        # Share the disconnect/remove lock and hold it through the ordering check and all writes.
        await lock_connector_lifecycle(conn, user_id, "fundingpips_extension")
        if await connector_user_disconnected(conn, user_id, "fundingpips_extension"):
            raise ConnectorDisconnectedError("fundingpips_extension", account_id)
        row = (await conn.execute(text("""
            SELECT id, user_removed_at, metadata->'last_heartbeat' AS heartbeat FROM trading_accounts
            WHERE user_id = :uid AND account_key = :key
        """), {"uid": user_id, "key": compute_account_key("fundingpips_extension", user_id, account_id)})).mappings().first()
        active = []
        if row:
            if row["user_removed_at"] is not None:
                raise ConnectorDisconnectedError("fundingpips_extension", account_id, reason="account_removed")
            active = (await conn.execute(text("""
                SELECT position_key, average_entry FROM positions
                WHERE trading_account_id = :id AND (is_active OR opened_at IS NOT NULL)
            """), {"id": row["id"]})).mappings().all()
        yield conn, (row["heartbeat"] if row else None) or {}, active


def observed_time(value):
    dt = parse_dt(value)
    return dt.replace(tzinfo=timezone.utc) if dt and dt.tzinfo is None else dt


def heartbeat_disposition(observed, received, previous_view, untimed=False):
    if observed is None:
        return "accepted" if untimed and not previous_view else "missing_observation"
    ahead = timedelta(seconds=30)
    previous = observed_time(previous_view.get("timestamp"))
    receipt = observed_time(previous_view.get("received_at"))
    ttl = timedelta(seconds=ACCOUNT_DATA_TTL_SECONDS)
    trusted = previous and receipt and receipt - ttl <= previous <= receipt + ahead
    if observed == observed_time(previous_view.get("discardedFutureTimestamp")):
        return "out_of_order"
    if trusted and observed <= previous and (observed == previous or previous >= received - ttl):
        return "out_of_order"
    if not received - ttl <= observed <= received + ahead:
        return "clock_window"
    if previous and receipt and previous > receipt + ahead:
        if observed == previous or observed <= receipt + ahead:
            return "recovery_wait"
        previous = None
    return "out_of_order" if previous and observed <= previous else "accepted"


def scraped_position_keys(rows, active):
    """Match unkeyed legs by entry within symbol/side. Ordinals only name established slots."""
    keys = []
    identifiable = True
    reserved = {r["position_key"] for r in active if r["position_key"]}
    for pos in rows:
        if not isinstance(pos, dict):
            return None, False
        symbol = pos.get("symbol") or pos.get("instrument")
        side = pos.get("direction") or pos.get("side")
        if not symbol or not side:
            return None, False
        opened = pos.get("openedAt")
        key = compute_position_key(symbol, side, opened)
        if opened and not parse_dt(opened):
            return None, False
        if opened:
            instant = observed_time(opened)
            prefix = key.rsplit("|", 1)[0] + "|"
            equivalent = [old for old in reserved if old.startswith(prefix)
                          and observed_time(old[len(prefix):]) == instant]
            if len(equivalent) > 1:
                return None, False
            key = equivalent[0] if equivalent else prefix + instant.astimezone(timezone.utc).isoformat()
        if not opened:
            slots = [r for r in active if r["position_key"] == key or
                     (r["position_key"] or "").startswith(key + "#")]
            entry = pos.get("entryPrice", pos.get("openPrice"))
            peers = [p for p in rows if isinstance(p, dict) and not p.get("openedAt") and compute_position_key(
                p.get("symbol") or p.get("instrument"), p.get("direction") or p.get("side")) == key]
            if len(peers) > 1:
                # Separate observations may be stored, but row order and entry price are not broker IDs.
                identifiable = False
            if len(peers) > 1 and (entry is None or sum(
                    p.get("entryPrice", p.get("openPrice")) == entry for p in peers) != 1):
                return None, False
            if entry is None and len(slots) > 1:
                return None, False
            matches = [r["position_key"] for r in slots if entry is None or r["average_entry"] == entry]
            if len(matches) > 1:
                return None, False
            if not matches and len(slots) == 1 and len(peers) == 1:
                # Refresh the sole display slot. A changed entry cannot prove a close.
                matches = [slots[0]["position_key"]]
                identifiable = False
            if matches:
                key = matches[0]
            else:
                base = key
                ordinal = 1
                while key in reserved or key in keys:
                    ordinal += 1
                    key = f"{base}#{ordinal}"
        if key in keys:
            return None, False
        keys.append(key)
    return keys, identifiable


def shared_daily_estimate(data, prev, received):
    """One first-observed UTC balance per owned connection. Caller holds lifecycle lock."""
    day = received.date().isoformat()
    ref = prev.get("_dailyBasis") or {}
    if ref.get("day") != day:
        ref = {}
    daily = data.dailyLoss or {}
    if daily.get("basis") != "first_observed_utc":
        return data, ref
    balance, limit = data.balance, daily.get("limit")
    valid = balance is not None and math.isfinite(balance) and data.equity is not None and math.isfinite(data.equity)
    if not ref and valid:
        ref = {"day": day, "balance": balance}
    used = max(0.0, ref["balance"] - balance) if valid else None
    if type(limit) not in (float, int) or not 0 < limit <= 1e12:
        limit = None
    alerts = [a for a in data.alerts if a.get("type") != "daily_loss"]
    ratio = used / limit if used is not None and limit else None
    if ratio is not None and ratio >= .5:
        level = "critical" if ratio >= .9 else "danger" if ratio >= .8 else "warn"
        alerts.append({"type": "daily_loss", "level": level,
                       "message": f"DAILY LOSS · {level.upper()}\nEstimated ${used:,.2f} of ${limit:,.2f}"})
    measurement = dict(basis="first_observed_utc", used=used, limit=limit,
                       remaining=limit-used if ratio is not None else None,
                       pct=round(ratio*100) if ratio is not None else None)
    return data.model_copy(update={"alerts": alerts, "dailyLoss": measurement}), ref


@app.post("/extension/data")
async def receive_extension_data(data: ExtensionData, principal: Principal = Depends(ingest_auth.require_ingest_principal)):
    account_id  = str(data.accountId or "").strip() or "unknown"
    # Identity comes from the authenticated principal only. data.telegramUserId is ignored.
    tg_uid      = principal.user_id
    if account_id != "unknown":
        account_id = await ingest_auth.authorize_account_write(tg_uid, account_id)
    notify_chat = resolve_telegram_chat_target(tg_uid)
    prev = {}
    current = False
    disposition = "missing_account"
    if account_id != "unknown":
        async with heartbeat_transaction(tg_uid, account_id) as (conn, prev, active):
            received = datetime.now(timezone.utc)
            observed = observed_time(data.timestamp)
            disposition = heartbeat_disposition(observed, received, prev, data.timestamp is None)
            current = disposition == "accepted"
            if not current:
                warning = disposition == "clock_window"
                if warning and not prev:
                    await db_link_account(tg_uid, account_id, conn=conn)
                await conn.execute(text("""
                    UPDATE trading_accounts SET metadata = coalesce(metadata, '{}'::jsonb)
                        || jsonb_build_object('last_attempt_at', CAST(:receipt AS text))
                        || CASE WHEN :warning THEN jsonb_build_object('clock_warning_at', CAST(:receipt AS text))
                                ELSE '{}'::jsonb END
                    WHERE user_id = :uid AND account_key = :key
                """), {"uid": tg_uid, "key": compute_account_key("fundingpips_extension", tg_uid, account_id),
                       "receipt": received.isoformat(), "warning": warning})
            if current:
                data, daily_basis = shared_daily_estimate(data, prev, received)
                connector_account_payload = {"user_id": tg_uid, "connector_type": "fundingpips_extension", "broker_name": "fundingpips", "external_account_id": account_id, "display_label": data.accountLabel, "account_type": data.accountType, "account_size": data.accountSize, "account_size_source": data.accountSizeSource, "metadata": {"source": "legacy_extension", "latest_account_size_source": data.accountSizeSource, "latest_account_type_source": data.accountTypeSource}}
                normalized_account = await upsert_trading_account(connector_account_payload, conn=conn)
                contradictory = (data.hasPositions is False and (data.openPositionCount not in (None, 0) or data.positions)) or (
                    data.hasPositions is True and data.openPositionCount == 0)
                groups = {}
                malformed = False
                for position in data.positions:
                    if not isinstance(position, dict) or not all(isinstance(value, str) for value in
                            (position.get("symbol") or position.get("instrument"), position.get("direction") or position.get("side"))):
                        malformed = True
                        continue
                    group = compute_position_key(position.get("symbol") or position.get("instrument"),
                                                 position.get("direction") or position.get("side"))
                    groups.setdefault(group, []).append(position)
                keys, safe_rows, identifiable = [], [], not malformed
                for group_rows in groups.values():
                    group_keys, distinct = scraped_position_keys(group_rows, active)
                    identifiable = identifiable and distinct
                    if group_keys is not None:
                        keys.extend(group_keys)
                        safe_rows.extend(group_rows)
                if len(safe_rows) != len(data.positions):
                    data = data.model_copy(update={"positions": safe_rows, "openPositionCount": None, "hasPositions": None})

                if contradictory:
                    keys = None
                reconcile = bool(keys is not None and identifiable and observed and
                                 not data.extensionUpgradeRequired and has_complete_position_snapshot(data))
                if keys is None or observed is None:
                    data = data.model_copy(update={"positions": [], "hasPositions": None, "openPositionCount": None})
                await ingest_account_snapshot({**connector_account_payload, "timestamp": data.timestamp or datetime.now(timezone.utc).isoformat(), "balance": data.balance, "equity": data.equity, "drawdown": (data.overallLoss or {}).get("used"), "risk_used": (data.dailyLoss or {}).get("used"), "source_metadata": {"legacy_route": "/extension/data", "has_positions": data.hasPositions, "open_position_count": data.openPositionCount}}, conn=conn)
                for pos, explicit_key in zip(data.positions, keys or []):
                    await ingest_position({**connector_account_payload, "position_key": explicit_key, "symbol": pos.get("symbol") or pos.get("instrument") or "unknown", "side": pos.get("direction") or pos.get("side"), "size": pos.get("volume") or pos.get("size"), "average_entry": pos.get("entryPrice") or pos.get("openPrice"), "unrealized_pnl": pos.get("pnl", pos.get("profit")), "stop_loss": pos.get("stopLoss"), "take_profit": pos.get("takeProfit"), "opened_at": pos.get("openedAt"), "source_metadata": {"legacy_route": "/extension/data"}}, conn=conn)
                if reconcile:
                    await deactivate_missing_positions(trading_account_id=normalized_account["id"],
                                                      seen_position_keys=keys, allow_empty_snapshot=not keys, conn=conn)
                heartbeat_view = {**data.model_dump(), "positionsReconciled": reconcile}
                # Only the server can assign an episode. Keep the receipt key stable
                # across concurrent tabs, worker restarts and transient failures.
                # An unreadable poll is not a recovery. Persist only episode IDs,
                # never replay old warning bodies. Each level has its own receipt.
                episodes = dict(prev.get("_warningEpisodes") or {})
                for old in prev.get("alerts") or []:
                    if old.get("episode"):
                        episodes.setdefault(old.get("type"), old["episode"])
                active_types = set()
                for warning in heartbeat_view["alerts"] or []:
                    kind = warning.get("type")
                    active_types.add(kind)
                    warning["episode"] = episodes.setdefault(kind, received.isoformat())
                for kind in list(episodes):
                    if kind in active_types:
                        continue
                    observed_risk = {
                        "daily_loss": (data.dailyLoss or {}).get("used"),
                        "overall_loss": (data.overallLoss or {}).get("used"),
                        "risk_per_trade_idea": (data.riskPerTradeIdea or {}).get("combined"),
                    }
                    if kind not in observed_risk or (
                        data.balance is not None and data.equity is not None and
                        (observed_risk[kind] is not None or
                         (kind == "risk_per_trade_idea" and reconcile and not keys))
                    ):
                        episodes.pop(kind)
                heartbeat_view["_warningEpisodes"] = episodes
                heartbeat_view["_dailyBasis"] = daily_basis
                prior_time = observed_time(prev.get("timestamp"))
                prior_receipt = observed_time(prev.get("received_at"))
                discarded = prev.get("discardedFutureTimestamp")
                if prior_time and prior_receipt and prior_time > prior_receipt + timedelta(seconds=30):
                    discarded = prev["timestamp"]
                if discarded and observed and observed < observed_time(discarded):
                    heartbeat_view["discardedFutureTimestamp"] = discarded
                await live_status.persist_heartbeat(trading_account_id=normalized_account["id"], user_id=tg_uid,
                                                    data=heartbeat_view, received_at=received, conn=conn)
                await db_link_account(telegram_user_id=tg_uid, account_id=account_id, account_type=data.accountType,
                                      account_size=data.accountSize, label=data.accountLabel, conn=conn)
        if current:
            received_iso = received.replace(tzinfo=None).isoformat()
            cached = account_data_store.get(account_id, {})
            if cached.get("_owner") != tg_uid or received_iso >= (cached.get("last_attempt_at") or cached.get("last_updated") or ""):
                account_data_store[account_id] = {**heartbeat_view, "telegramUserId": tg_uid,
                                                  "_owner": tg_uid, "last_updated": received_iso}
    from app.services import community_bot, guardian_cards, telegram_limits
    import re
    visual = telegram_limits.released(tg_uid)
    allowed = await telegram_limits.connector_allowed(tg_uid)
    alerts_fired = 0
    for alert in (heartbeat_view["alerts"] or []) if current and allowed else []:
        episode = alert.get("episode")
        if not episode:
            continue
        kind, level = alert.get("type"), alert.get("level")
        key = hashlib.sha256(str((account_id, kind, level, episode)).encode()).hexdigest()
        message = alert.get("message", "") + f"\n\n<i>Account: {account_id}</i>"
        if visual:
            labels = {"daily_loss": "Daily loss", "overall_loss": "Overall loss", "risk_per_trade_idea": "Trade risk"}
            if kind not in labels or level not in ("warn", "danger", "critical"):
                continue
            if not await telegram_limits.connector_allowed(tg_uid, account_id):
                continue
            message = guardian_cards.Notice("halt" if level == "critical" else "risk", labels[kind],
                telegram_limits.masked(account_id), f"{received:%H:%M UTC} · Extension estimate. No orders blocked.")
        try:
            alerts_fired += int(bool(await community_bot.deliver(tg_uid, "extension_warning:" + key, message,
                require_subscription=False, parse_mode="HTML", settle_permanent_failures=True)))
        except Exception as exc:
            logger.warning("Extension warning unavailable (%s)", type(exc).__name__)

    # Closed-trade alerts go through community_bot.deliver: receipt and send in one transaction.
    # * Delivered: receipt committed; replays of the same close are suppressed.
    # * Transient failure (network, timeout, 429, 5xx, bot misconfiguration): receipt rolled back, and this
    #   request answers 503 so the extension keeps its queue (it clears only on a 2xx) and resends.
    # * Permanent per-alert rejection (Bot API 400/403, e.g. the user blocked the bot): receipt committed as
    #   settled, so it is not retried; on its own it does not make the request fail.
    # The extension resends its whole queue after a 503, so in a mixed batch the delivered and rejected
    # closes are suppressed by their receipts and only the transient ones are attempted again.
    # Everything stored above (account, snapshot, positions, link) is idempotent on that retry.
    from app.services import community_bot
    undelivered_closes = 0
    rejected_closes = 0
    delivered_closes = 0
    telegram_configured = allowed and bool(os.getenv("TELEGRAM_BOT_TOKEN")) and bool(tg_uid)
    for ct in data.closedTrades:
        if not telegram_configured:
            break
        pnl = ct.get("pnl")
        result = "Result unavailable" if pnl is None else f"{pnl:+.2f}"
        icon = "ℹ️" if not pnl else ("✅" if pnl > 0 else "❌")
        # Percentages only against limits the extension actually reported; never an assumed default.
        usage_line = " | ".join([limit_usage_text("Daily", ct.get("dailyLossUsed"), ct.get("dailyLossLimit")),
                                 limit_usage_text("Overall", ct.get("overallLossUsed"), ct.get("overallLossLimit"))])
        bal = ct.get("balanceAfter"); bal_line = f"Balance: ${bal:,.2f}\n" if bal else ""
        message = f"{icon} <b>Trade Closed</b>\nAccount: {account_id}\n{ct.get('symbol','?')} {ct.get('direction','?')} | <b>{result}</b>\n{bal_line}{usage_line}"
        if visual:
            symbol = str(ct.get("symbol") or "")
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,24}",symbol):
                symbol = "Position"
            message = guardian_cards.Notice("loss" if pnl and pnl < 0 else "closed", result if pnl is None else f"Net {pnl:+,.2f}",
                f"{symbol} · {telegram_limits.masked(account_id)}",
                "Extension close. No orders blocked.")
        try:
            delivered = await community_bot.deliver(tg_uid, "closed_trade:" + closed_trade_fingerprint(account_id, ct), message,
                                        require_subscription=False, parse_mode="HTML", settle_permanent_failures=True)
            delivered_closes += int(bool(delivered))
        except community_bot.TelegramDeliveryRejected as exc:
            rejected_closes += 1
            logger.warning("Closed-trade alert permanently rejected by Telegram; not retried: error_code=%s", exc.error_code)
        except Exception as exc:
            undelivered_closes += 1
            # Structured fields only: never the Telegram response text or the request URL (it holds the token).
            logger.warning("Closed-trade alert delivery failed; left retryable: exception_type=%s status=%s error_code=%s",
                           type(exc).__name__, getattr(exc, "status_code", None), getattr(exc, "error_code", None))

    prev_profit = prev.get("profit"); curr_profit = data.profit
    if current and allowed and not visual and curr_profit is not None and prev_profit is not None:
        if prev_profit - curr_profit >= 10:
            await send_telegram(f"📉 <b>Profit Drop</b>\nAccount: {account_id}\n${prev_profit:.2f} → ${curr_profit:.2f}  (-${prev_profit-curr_profit:.2f})", chat_id=notify_chat)
        if prev_profit < 0 and curr_profit >= 0:
            await send_telegram(f"✅ <b>Position in Profit!</b>\nAccount: {account_id} | ${curr_profit:.2f}", chat_id=notify_chat)

    acknowledgment = {"telegramLinked": bool(tg_uid), "stateAccepted": current, "stateDisposition": disposition,
                      "closedTradesSettled": len(data.closedTrades) - undelivered_closes if telegram_configured else 0,
                      "closedTradesDelivered": delivered_closes,
                      "closedTradesDisabled": 0 if telegram_configured else len(data.closedTrades),
                      "rejected_closed_trades": rejected_closes}
    if current and daily_basis and (data.dailyLoss or {}).get("basis") == "first_observed_utc":
        acknowledgment["dailyBasis"] = daily_basis
    if undelivered_closes:
        return JSONResponse(status_code=503, content={**acknowledgment, "detail": "Telegram delivery failed; resend to retry", "retryable": True,
                                                      "undelivered_closed_trades": undelivered_closes,
                                                      "rejected_closed_trades": rejected_closes, "account": account_id})
    if not current:
        return {**acknowledgment, "status": "state_ignored", "account": account_id, "alerts_fired": 0}
    risk = data.riskPerTradeIdea or {}; daily = data.dailyLoss or {}; overall = data.overallLoss or {}
    return {**acknowledgment, "status": "ok", "account": account_id, "balance": data.balance, "equity": data.equity, "tradeRisk": {"used": risk.get("combined"), "remaining": risk.get("remaining"), "pct": risk.get("pct")}, "dailyLoss": {"used": daily.get("used"), "remaining": daily.get("remaining"), "pct": daily.get("pct")}, "overallLoss": {"used": overall.get("used"), "remaining": overall.get("remaining"), "pct": overall.get("pct")}, "alerts_fired": alerts_fired, "rejected_closed_trades": rejected_closes}


@app.post("/extension/trade")
async def log_trade(trade: TradeData, principal: Principal = Depends(ingest_auth.require_ingest_principal)):
    payload = trade.dict()
    payload["accountId"] = await ingest_auth.authorize_account_write(principal.user_id, payload.get("accountId"))
    # 1.2 sent local-time scraper rows without an occurrence. After UTC
    # cutover even a single old tab could recreate the pre-migration key.
    if ("closeOccurrence" not in trade.model_fields_set and
            ("source" not in trade.model_fields_set or trade.source != "realtime")):
        raise HTTPException(409, "Update the FundingPips extension before importing history")
    if trade.closeOccurrence and (trade.source != "scraper" or not observed_time(trade.closedAt) or not trade.symbol or not trade.direction):
        raise HTTPException(422, "An occurrence needs a dated scraper trade")
    from sqlalchemy.exc import DBAPIError
    try:
        persisted = await ingest_trade({"user_id": principal.user_id, "connector_type": "fundingpips_extension", "external_account_id": payload.get("accountId"), "account_type": payload.get("accountType"), "account_size": payload.get("accountSize"), "account_size_source": payload.get("accountSizeSource"), "symbol": payload.get("symbol"), "side": payload.get("direction"), "size": payload.get("volume"), "entry_price": payload.get("openPrice"), "exit_price": payload.get("closePrice"), "close_time": payload.get("closedAt"), "close_occurrence": trade.closeOccurrence, "pnl": payload.get("pnl"), "balance_after": payload.get("balanceAfter"), "equity_after": payload.get("equityAfter"), "daily_loss_used": payload.get("dailyLossUsed"), "daily_loss_limit": payload.get("dailyLossLimit"), "overall_loss_used": payload.get("overallLossUsed"), "overall_loss_limit": payload.get("overallLossLimit"), "source": payload.get("source") if payload.get("source") in ALLOWED_EXTENSION_TRADE_SOURCES else "scraper", "source_metadata": {"legacy_route": "/extension/trade"}})
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) == "PT409":
            raise HTTPException(409, "History awaiting reconciliation") from None
        raise
    return {"status": "ok", "persisted": persisted}


@app.post("/journal/trade")
async def log_trade_alias(trade: TradeData, principal: Principal = Depends(ingest_auth.require_ingest_principal)):
    return await log_trade(trade, principal)


async def _readable_account_ids(principal: Principal, account_id: str | None) -> list[str]:
    """Accounts this principal may read: the requested one if they own it, else all they own."""
    if account_id is not None and str(account_id).strip():
        return [await ingest_auth.authorize_account_read(principal.user_id, account_id)]
    return await ingest_auth.get_owned_account_ids(principal.user_id)


@app.get("/extension/journal")
async def get_journal(account_id: str = None, limit: int = 50, offset: int = 0, order: str = "desc", source: str = "scraper", principal: Principal = Depends(ingest_auth.require_ingest_principal)):
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    account_ids = await _readable_account_ids(principal, account_id)
    rows = await db_get_trades(account_ids=account_ids, limit=limit, offset=offset, order=order, source=source) if account_ids else []
    return {"trades": [row_to_trade(r) for r in rows], "total": len(rows), "offset": offset, "limit": limit}


@app.get("/extension/journal/stats")
async def get_journal_stats(account_id: str = None, principal: Principal = Depends(ingest_auth.require_ingest_principal)):
    account_ids = await _readable_account_ids(principal, account_id)
    if not account_ids:
        return {"total": 0, "oldest_trade_date": None}
    return await db_get_trade_stats(account_ids=account_ids)


@app.get("/extension/status")
async def extension_status(principal: Principal = Depends(ingest_auth.require_ingest_principal)):
    """`accounts`: fresh (heartbeat within ACCOUNT_DATA_TTL_SECONDS), same shape as before.
    `stale_accounts`: the last known values for owned accounts whose feed stopped, with their age; kept
    separate so a client that treats every `accounts` entry as live never shows stale numbers as live.
    Both fields are limited to the caller's currently ACTIVE accounts, read from the database on each call
    (a disconnected account disappears from both, even if this process still had it cached)."""
    try:
        active = await sync_live_accounts(principal.user_id)
    except Exception as exc:
        # Fail closed: without the active set we cannot tell which cached accounts may still be shown.
        logger.warning("Live status unavailable: exception_type=%s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Live status temporarily unavailable")
    live, stale = {}, {}
    for aid in sorted(active):
        acct = account_data_store.get(aid)
        if not acct or acct.get("_owner") != principal.user_id:
            continue
        entry = {k: v for k, v in acct.items() if k not in ("_owner", "discardedFutureTimestamp", "_warningEpisodes", "_dailyBasis")}
        age = account_age_seconds(acct)
        entry["freshness"] = {"accepted_observation_at": acct.get("timestamp"),
                              "accepted_received_at": acct.get("last_updated"),
                              "clock_warning_at": acct.get("clock_warning_at"),
                              "last_attempt_at": acct.get("last_attempt_at") or acct.get("last_updated"),
                              "received_age_seconds": timestamp_age_seconds(acct.get("last_updated")),
                              "client_timestamp_age_seconds": timestamp_age_seconds(acct.get("timestamp")),
                              "last_updated": acct.get("last_updated"), "age_seconds": None if age is None else round(age),
                              "ttl_seconds": ACCOUNT_DATA_TTL_SECONDS, "state": "live" if get_live_account(aid) else "stale"}
        (live if entry["freshness"]["state"] == "live" else stale)[aid] = entry
    return {"accounts": live, "count": len(live), "stale_accounts": stale}


@app.get("/extension/news")
async def get_news():
    from zoneinfo import ZoneInfo
    events = await fetch_news_calendar()
    now = datetime.now(timezone.utc)
    available = bool(news_last_fetch and 0 <= (now - news_last_fetch).total_seconds() < 3600)
    upcoming = []
    for event in events if available else []:
        if not is_index_relevant(event):
            continue
        et = parse_event_time(event)
        if not et:
            continue
        mins = (et - now).total_seconds() / 60
        if -60 < mins < 480:
            upcoming.append({
                "title": event.get("title"), "currency": event.get("country"),
                "impact": "High", "time_et": et.astimezone(ZoneInfo("America/New_York")).strftime("%I:%M %p ET"),
                "time_utc": et.isoformat(), "minutes_until": round(mins),
                "forecast": event.get("forecast"), "previous": event.get("previous"),
            })
    upcoming.sort(key=lambda event: event["time_utc"])
    return {"events": upcoming[:10], "available": available, "fetched_at": news_last_fetch,
            "source": "Fair Economy", "firm_restrictions_verified": False}


@app.get("/extension/payout")
async def get_payout(account_id: str = None, principal: Principal = Depends(ingest_auth.require_ingest_principal)):
    account_ids = await _readable_account_ids(principal, account_id)
    if not account_ids:
        raise HTTPException(status_code=404, detail="No linked trading account")
    # Live inputs (balance, equity...) only from accounts that are still active; a disconnected account's
    # history stays readable by its owner, but its cached live values are evicted and never used.
    try:
        active = await sync_live_accounts(principal.user_id, account_ids)
    except Exception as exc:
        logger.warning("Payout live inputs unavailable: exception_type=%s", type(exc).__name__)
        active = set()
    acct_id = next((a for a in account_ids if a in active and get_live_account(a)), account_ids[0])
    acct    = get_live_account(acct_id) if acct_id in active else {}
    if acct.get("_owner") not in (None, principal.user_id):
        acct = {}
    result = await evaluate_payout_eligibility(acct_id, acct)
    # Without a recent heartbeat the evaluation above falls back to balance = account size, which reads as
    # "flat, not breached". Say so, so clients show "waiting for an update" instead of those numbers.
    result["inputs_available"] = acct.get("balance") is not None
    result["extension_upgrade_required"] = bool(acct.get("extensionUpgradeRequired"))
    return result


# ─── Admin ────────────────────────────────────────────────────────────────────
# Every route in this section requires admin_auth.require_admin: maintenance mode must be
# explicitly enabled AND the server-side admin token presented. User sessions grant nothing.
@app.get("/admin/dedup-trades/preview", dependencies=[Depends(admin_auth.require_admin)], include_in_schema=False)
async def dedup_trades_preview():
    from app.core.database import engine
    async with engine.connect() as conn:
        count_res = await conn.execute(text("SELECT COUNT(*) FROM trades WHERE source = 'realtime'"))
        total = count_res.scalar()
        sample_res = await conn.execute(text("SELECT id, account_id, symbol, direction, pnl, closed_at, source, balance_after FROM trades WHERE source = 'realtime' ORDER BY closed_at DESC LIMIT 50"))
        rows = [dict(r) for r in sample_res.mappings().all()]
    return {"total_realtime_rows": total, "sample": rows}


@app.delete("/admin/dedup-trades", dependencies=[Depends(admin_auth.require_admin)], include_in_schema=False)
async def dedup_trades():
    from app.core.database import engine
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text("DELETE FROM trades WHERE source = 'realtime' RETURNING id, account_id, symbol, direction, pnl, closed_at"))
            deleted = [dict(r) for r in result.mappings().all()]
    except Exception as exc:
        # engine.begin() has already rolled the transaction back.
        logger.error("admin maintenance: op=dedup-trades outcome=failed error_type=%s", type(exc).__name__)
        return JSONResponse(status_code=500, content={"detail": "Maintenance operation failed; no changes were made"})
    logger.warning("admin maintenance: op=dedup-trades outcome=ok deleted=%s", len(deleted))
    return {"status": "ok", "deleted_count": len(deleted), "deleted_rows": deleted}


@app.delete("/admin/purge-corrupt-trades", dependencies=[Depends(admin_auth.require_admin)], include_in_schema=False)
async def purge_corrupt_trades():
    from app.core.database import engine
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text("DELETE FROM trades WHERE ABS(pnl) > account_size RETURNING id, account_id, symbol, pnl, account_size"))
            deleted = [dict(r) for r in result.mappings().all()]
    except Exception as exc:
        # engine.begin() has already rolled the transaction back.
        logger.error("admin maintenance: op=purge-corrupt-trades outcome=failed error_type=%s", type(exc).__name__)
        return JSONResponse(status_code=500, content={"detail": "Maintenance operation failed; no changes were made"})
    logger.warning("admin maintenance: op=purge-corrupt-trades outcome=ok deleted=%s", len(deleted))
    return {"status": "ok", "deleted_count": len(deleted), "deleted_rows": deleted}


@app.get("/test/db", dependencies=[Depends(admin_auth.require_admin)], include_in_schema=False)
async def test_db():
    async with engine.connect() as conn:
        count = (await conn.execute(text("SELECT COUNT(*) FROM trades"))).scalar()
    return {"status": "ok", "trades_in_db": count}


# ─── Leaderboard ──────────────────────────────────────────────────────────────
@app.get("/leaderboard")
async def get_leaderboard(response: Response, limit: int = 10, principal: Principal = Depends(ingest_auth.require_session_principal)):
    # PRIVACY CONTAINMENT (Dec 2026): this board used to be public and listed the first name, account size and
    # dollar P&L of every active real account, with no opt-in. It now needs a session and returns no
    # participants until the consent-based, pseudonymous replacement is approved. The app hides an empty board.
    response.headers["Cache-Control"] = "no-store, private"
    return {"leaderboard": [], "total": 0, "status": "paused"}

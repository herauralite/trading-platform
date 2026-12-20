"""Workspace organization for a trader's linked accounts.

Archiving is a display preference only. It never reads or writes connections, credentials,
sync state, history, setup profiles or free alert settings. Archiving revokes optional paper
monitoring consent. An archived Match-Trader login keeps
syncing and keeps its stored key exactly as before. Disconnecting (which deletes the key) is a
separate operation in the Match-Trader routes and is never reached from here.

Accounts are identified the way their own integration identifies them, so the preference follows
the account across token rotations and devices:

* Match-Trader: (platform host, login) of a live connection *owned by the signed-in user*.
  An archive applies only to the connection that existed when it was archived; linking the same
  login again later (a new connection) shows it again rather than hiding a fresh link.
* Legacy (extension) accounts: the account id, when the user owns it in trading_accounts or as an
  active prop_accounts row.

Every read and write resolves ownership from the session user first. An id that is not owned
gives the same answer whether or not it exists.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Callable

from sqlalchemy import text

MT = "matchtrader_api"
LEGACY = "legacy"
MT_KEY = re.compile(r"^mtapi:([1-9]\d{0,17})$")
LEGACY_KEY = re.compile(r"^legacy:([A-Za-z0-9_-]{1,64})$")

DDL = [
    """CREATE TABLE IF NOT EXISTS account_workspace_archive (
        user_id TEXT NOT NULL,
        provider TEXT NOT NULL,
        platform_host TEXT NOT NULL,
        external_login TEXT NOT NULL,
        archived_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (user_id, provider, platform_host, external_login)
    )""",
    """CREATE TABLE IF NOT EXISTS account_workspace_selection (
        user_id TEXT PRIMARY KEY,
        provider TEXT NOT NULL,
        platform_host TEXT NOT NULL,
        external_login TEXT NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )""",
]
DROP_ORDER = ["account_workspace_selection", "account_workspace_archive"]

_LIVE_MT = """SELECT id, platform_host, external_login, created_at FROM mtapi_connections
              WHERE user_id = :user AND status <> 'disconnected'"""
_LEGACY_OWNED = """SELECT external_account_id AS account_id FROM trading_accounts WHERE user_id = :user
                   UNION SELECT account_id FROM prop_accounts WHERE telegram_user_id = :user AND is_active = TRUE"""


class NotFound(Exception):
    """The account key is malformed or not owned by this user."""


def _default_engine():
    from app.core.database import engine

    return engine


async def _table_exists(conn, name: str) -> bool:
    return bool((await conn.execute(text("SELECT to_regclass(:n) IS NOT NULL"), {"n": name})).scalar())


class WorkspacePrefsStore:
    def __init__(self, engine_getter: Callable[[], Any] = _default_engine):
        self._engine_getter = engine_getter

    @property
    def engine(self):
        return self._engine_getter()

    async def ensure_schema(self) -> None:
        async with self.engine.begin() as conn:
            for statement in DDL:
                await conn.execute(text(statement))

    # ── ownership ────────────────────────────────────────────────────────────
    async def _owned(self, conn, user_id: str) -> dict[str, dict]:
        """account_key -> identity for every account this user owns right now."""
        owned: dict[str, dict] = {}
        if await _table_exists(conn, "mtapi_connections"):
            for r in (await conn.execute(text(_LIVE_MT), {"user": user_id})).mappings():
                owned[f"mtapi:{r['id']}"] = {"provider": MT, "host": r["platform_host"], "login": r["external_login"], "since": r["created_at"]}
        legacy_sources = [await _table_exists(conn, "trading_accounts"), await _table_exists(conn, "prop_accounts")]
        if all(legacy_sources):
            for r in (await conn.execute(text(_LEGACY_OWNED), {"user": user_id})).mappings():
                account_id = str(r["account_id"] or "")
                if LEGACY_KEY.match("legacy:" + account_id):
                    owned[f"legacy:{account_id}"] = {"provider": LEGACY, "host": "", "login": account_id, "since": None}
        return owned

    @staticmethod
    def _identity_of(owned: dict[str, dict], key: Any) -> dict:
        if not isinstance(key, str) or not (MT_KEY.match(key) or LEGACY_KEY.match(key)) or key not in owned:
            raise NotFound()
        return owned[key]

    # ── reads ────────────────────────────────────────────────────────────────
    async def _state(self, conn, user_id: str, owned: dict[str, dict]) -> dict:
        rows = (await conn.execute(text("""SELECT provider, platform_host, external_login, archived_at FROM account_workspace_archive
                                           WHERE user_id = :user"""), {"user": user_id})).mappings().all()
        archived_at = {(r["provider"], r["platform_host"], r["external_login"]): r["archived_at"] for r in rows}
        archived = []
        for key, ident in owned.items():
            at = archived_at.get((ident["provider"], ident["host"], ident["login"]))
            # A later, separate link of the same login is a new choice by the trader: do not hide it.
            if at is not None and (ident["since"] is None or not isinstance(ident["since"], datetime) or at >= ident["since"]):
                archived.append(key)
        sel = (await conn.execute(text("""SELECT provider, platform_host, external_login FROM account_workspace_selection
                                          WHERE user_id = :user"""), {"user": user_id})).mappings().first()
        selected = None
        if sel:
            for key, ident in owned.items():
                if (ident["provider"], ident["host"], ident["login"]) == (sel["provider"], sel["platform_host"], sel["external_login"]) and key not in archived:
                    selected = key
                    break
        return {"archived": sorted(archived), "selected": selected}

    async def read(self, user_id: str) -> dict:
        async with self.engine.connect() as conn:
            return await self._state(conn, user_id, await self._owned(conn, user_id))

    # ── writes ───────────────────────────────────────────────────────────────
    async def set_archived(self, user_id: str, key: str, archived: bool) -> dict:
        """Idempotent. Revokes optional Pro paper consent on archive."""
        async with self.engine.begin() as conn:
            # Serialize both preference writes for one owner before reading visibility.
            await conn.execute(text("SELECT pg_advisory_xact_lock(26001, hashtext(:owner))"), {"owner": user_id})
            owned = await self._owned(conn, user_id)
            ident = self._identity_of(owned, key)
            params = {"user": user_id, "p": ident["provider"], "h": ident["host"], "l": ident["login"]}
            if archived:
                await conn.execute(text("""INSERT INTO account_workspace_archive (user_id, provider, platform_host, external_login)
                                           VALUES (:user, :p, :h, :l)
                                           ON CONFLICT (user_id, provider, platform_host, external_login) DO UPDATE SET archived_at = NOW()"""), params)
                if ident["provider"] == MT:
                    from app.services.guardian_pro import store as pro_store
                    if pro_store.enabled():
                        await pro_store.pause_archived(conn, user_id, int(key.split(":")[1]))
                # An archived account is never the remembered selection.
                await conn.execute(text("""DELETE FROM account_workspace_selection WHERE user_id = :user AND provider = :p
                                           AND platform_host = :h AND external_login = :l"""), params)
            else:
                await conn.execute(text("""DELETE FROM account_workspace_archive WHERE user_id = :user AND provider = :p
                                           AND platform_host = :h AND external_login = :l"""), params)
            return await self._state(conn, user_id, owned)

    async def set_selected(self, user_id: str, key: str | None) -> dict:
        async with self.engine.begin() as conn:
            # Serialize both preference writes for one owner before reading visibility.
            await conn.execute(text("SELECT pg_advisory_xact_lock(26001, hashtext(:owner))"), {"owner": user_id})
            owned = await self._owned(conn, user_id)
            if key is None:
                await conn.execute(text("DELETE FROM account_workspace_selection WHERE user_id = :user"), {"user": user_id})
                return await self._state(conn, user_id, owned)
            ident = self._identity_of(owned, key)
            if key in (await self._state(conn, user_id, owned))["archived"]:
                raise NotFound()
            await conn.execute(text("""INSERT INTO account_workspace_selection (user_id, provider, platform_host, external_login)
                                       VALUES (:user, :p, :h, :l)
                                       ON CONFLICT (user_id) DO UPDATE SET provider = EXCLUDED.provider, platform_host = EXCLUDED.platform_host,
                                           external_login = EXCLUDED.external_login, updated_at = NOW()"""),
                               {"user": user_id, "p": ident["provider"], "h": ident["host"], "l": ident["login"]})
            return await self._state(conn, user_id, owned)

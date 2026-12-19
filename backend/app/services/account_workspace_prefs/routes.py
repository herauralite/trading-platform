"""Session-authenticated routes for archiving accounts and remembering the selected account.

A user session is required (extension tokens are refused) and the owner comes from the session
only. Nothing here can disconnect an account, delete or change a credential, or stop syncing.
Set TALITRADE_ACCOUNT_ARCHIVE_ENABLED=false to answer 404 (stored preferences are kept).
"""
from __future__ import annotations

import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core import ingest_auth
from app.routers.discipline import is_single_founder
from app.core.ingest_auth import Principal
from app.services.account_workspace_prefs.store import NotFound, WorkspacePrefsStore

logger = logging.getLogger("app.account_workspace_prefs")
ENV_FLAG = "TALITRADE_ACCOUNT_ARCHIVE_ENABLED"


def enabled() -> bool:
    return str(os.getenv(ENV_FLAG, "false")).strip().lower() in {"1", "true", "yes", "on"}


def require_enabled() -> None:
    if not enabled():
        raise HTTPException(status_code=404, detail="Not Found")


def founder(principal: Principal = Depends(ingest_auth.require_session_principal)) -> Principal:
    if not is_single_founder(principal.user_id):
        raise HTTPException(status_code=404, detail="Not Found")
    return principal


router = APIRouter(prefix="/account-workspace", tags=["account-workspace"], dependencies=[Depends(require_enabled)])


def get_store() -> WorkspacePrefsStore:
    return WorkspacePrefsStore()


class ArchiveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account: str = Field(min_length=1, max_length=80)
    archived: bool


class SelectionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account: str | None = Field(max_length=80)


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@router.get("/state")
async def read_state(response: Response, principal: Principal = Depends(founder)):
    _private(response)
    return await get_store().read(principal.user_id)


@router.put("/archive")
async def set_archived(body: ArchiveBody, response: Response, principal: Principal = Depends(founder)):
    try:
        state = await get_store().set_archived(principal.user_id, body.account, body.archived)
    except NotFound:
        raise HTTPException(status_code=404, detail="Account not found") from None
    logger.info("account workspace %s user=%s", "archived" if body.archived else "restored", principal.user_id)
    _private(response)
    return {"ok": True, **state}


@router.put("/selection")
async def set_selection(body: SelectionBody, response: Response, principal: Principal = Depends(founder)):
    try:
        state = await get_store().set_selected(principal.user_id, body.account)
    except NotFound:
        raise HTTPException(status_code=404, detail="Account not found") from None
    _private(response)
    return {"ok": True, **state}

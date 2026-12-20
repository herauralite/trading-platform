"""The browser supplies rules and consent only. All facts and grants are server-owned."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.core import ingest_auth
from app.services.guardian_pro import membership, policy, store
from app.services.matchtrader_api.read_models import NotFound


def require_enabled():
    if not store.enabled():
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(prefix="/guardian-pro", tags=["guardian-pro"], dependencies=[Depends(require_enabled)])
router.include_router(membership.router)


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["arm", "pause"]
    revision: StrictInt = Field(ge=0, le=2**53-1)
    consent: StrictBool | None = None
    rules: dict | None = None


async def _account(response, principal, connection_id, **operation):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        if not 0 < connection_id <= 2**31-1:
            raise NotFound()
        return await store.account(principal.user_id, connection_id, **operation)
    except NotFound:
        raise HTTPException(404, "Account unavailable.") from None
    except store.NoGrant:
        raise HTTPException(403, "Guardian Pro access is required.") from None
    except store.Conflict:
        raise HTTPException(409, "Account or rules changed. Refresh before trying again.") from None


@router.get("/{connection_id}")
async def read(connection_id: int, response: Response,
               principal: ingest_auth.Principal = Depends(ingest_auth.require_session_principal)):
    return await _account(response, principal, connection_id)


@router.put("/{connection_id}")
async def update(connection_id: int, body: Update, response: Response,
                 principal: ingest_auth.Principal = Depends(ingest_auth.require_session_principal)):
    rules = None
    if body.action == "arm":
        if body.consent is not True or body.rules is None:
            raise HTTPException(422, "Confirm the paper rules first.")
        try:
            rules = policy.validate_rules(body.rules)
        except ValueError:
            raise HTTPException(422, "Check your paper rules.") from None
    elif body.model_fields_set & {"consent", "rules"}:
        raise HTTPException(422, "Pause cannot change rules.")
    return await _account(response, principal, connection_id, action=body.action,
                          revision=body.revision, rules=rules)

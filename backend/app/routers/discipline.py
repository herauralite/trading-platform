"""Discipline Phase 1 routes. Session users only (extension ingest tokens are refused).

The user is always the authenticated session's subject: no route accepts an owner id. Every
response is private (no-store) and carries only the caller's own routine. See
app/services/discipline.py for day-boundary, completion and privacy rules.
"""
import os
import re

from fastapi import APIRouter, Depends, HTTPException, Response

from app.core import ingest_auth
from app.core.ingest_auth import Principal
from app.services import discipline

router = APIRouter(prefix="/discipline", tags=["discipline"])


def _engine():
    from app.core.database import engine
    return engine


def _review_member(uid: str) -> bool:
    """Only personal routines. A missing or malformed roster grants nobody access."""
    roster = [v.strip() for v in os.getenv("TALITRADE_REVIEW_USER_IDS", "").split(",")]
    return all(re.fullmatch(r"[1-9][0-9]{1,18}", v) for v in roster) and str(uid) in roster


@router.get("/review-access")
async def review_access(response: Response, principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Check the current member without creating a routine or revealing the roster."""
    if not _review_member(principal.user_id):
        raise HTTPException(404, "Not found", headers={"Cache-Control": "private, no-store"})
    response.headers["Cache-Control"] = "private, no-store"
    return {"review": True}


async def _allowed(principal: Principal = Depends(ingest_auth.require_session_principal)) -> str:
    if not (discipline.enabled_for(principal.user_id) or _review_member(principal.user_id)):
        raise HTTPException(404, "Not found")      # rollout off for this user: indistinguishable from absent
    return principal.user_id


def is_single_founder(user_id: str) -> bool:
    raw = os.getenv(discipline.ENV_FLAG, "").strip()
    return bool(re.fullmatch(r"[1-9][0-9]+", raw)) and raw == str(user_id)


@router.get("/founder-access")
async def founder_access(response: Response, principal: Principal = Depends(ingest_auth.require_session_principal)):
    """Read-only eligibility check for the separately packaged founder review.
    A single numeric owner ID is required; off, global and multi-user settings all deny.
    No identity or routine is returned, and no routine day is created.
    """
    if not is_single_founder(principal.user_id):
        raise HTTPException(404, "Not found", headers={"Cache-Control": "private, no-store"})
    response.headers["Cache-Control"] = "private, no-store"
    return {"allowed": True}


@router.get("/today")
async def get_today(response: Response, tz: str | None = None, view: str | None = None, uid: str = Depends(_allowed)):
    """``tz``: the browser's IANA zone. It sets the shared learning/discipline zone under the
    Challenges rule (first time, then at most once a week). ``view=page``: the trader opened the
    Discipline page (a product event), as opposed to the background availability check."""
    response.headers["Cache-Control"] = "private, no-store"
    if view == "page":
        discipline.event("page_opened", uid)
    async with _engine().begin() as conn:
        return await discipline.today_state(conn, uid, tz)


async def _save(kind: str, body, response: Response, uid: str):
    response.headers["Cache-Control"] = "private, no-store"
    async with _engine().begin() as conn:
        return await discipline.save_entry(conn, uid, kind, body)


@router.put("/today/prepare")
async def put_prepare(body: discipline.PrepareIn, response: Response, uid: str = Depends(_allowed)):
    return await _save("prepare", body, response, uid)


@router.put("/today/plan")
async def put_plan(body: discipline.PlanIn, response: Response, uid: str = Depends(_allowed)):
    return await _save("plan", body, response, uid)


@router.put("/today/reflect")
async def put_reflect(body: discipline.ReflectIn, response: Response, uid: str = Depends(_allowed)):
    return await _save("reflect", body, response, uid)


@router.post("/today/activity")
async def post_activity(body: discipline.ActivityIn, response: Response, uid: str = Depends(_allowed)):
    response.headers["Cache-Control"] = "private, no-store"
    async with _engine().begin() as conn:
        return await discipline.record_activity(conn, uid, body)

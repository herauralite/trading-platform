"""Named account-program access never confers owner or Review privileges."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response

from app.routers.discipline import is_single_founder
from app.services.account_setup import config, routes, schemas
from app.services import discipline

FLAG = "TALITRADE_ACCOUNT_PROGRAM_USER_IDS"


@pytest.mark.parametrize("setting", ["", "all", "1", "true", " ", "12340", "1234,", "1234,all", "1234,012", "1234,-21"])
def test_programs_fail_closed(setting, monkeypatch):
    monkeypatch.setenv(FLAG, setting)
    assert not config.program_member("1234")


def test_member_access_checked_on_read_and_again_on_save(monkeypatch):
    monkeypatch.setenv(discipline.ENV_FLAG, "7001")
    monkeypatch.setenv(FLAG, " 1234, 9876 ")
    assert is_single_founder("7001")
    assert not is_single_founder("1234")
    assert not discipline.enabled_for("1234")
    assert config.program_member("9876")
    writes = []

    class Store:
        async def read(self, cid, uid):
            if (cid, uid) != (7, "1234"):
                raise routes.NotFound()
            return {"detected": {"platform_host": "fixture.example"}}

        async def save(self, cid, uid, **kwargs):
            writes.append((cid, uid))
            return {"version": 1}

    monkeypatch.setattr(routes, "get_store", Store)
    member = SimpleNamespace(user_id="1234")
    other = SimpleNamespace(user_id="1235")
    body = schemas.SaveBody(base_version=0, save_id="synthetic-01", profile={
        "status": "in_progress", "preset": {
            "firm": "fundingpips", "program": "2step_pro", "version": "2026-12-31"
        }
    })

    async def check():
        response = Response()
        record = await routes.read_profile(7, response, member)
        assert record["program_access"] is True
        assert "platform_host" not in record["detected"]
        assert response.headers["cache-control"] == "no-store"
        with pytest.raises(HTTPException) as denied:
            await routes.read_profile(7, Response(), other)
        assert denied.value.status_code == 404
        await routes.save_profile(7, body, Response(), member)
        monkeypatch.delenv(FLAG)
        assert "program_access" not in await routes.read_profile(7, Response(), member)
        for principal in (member, other):
            with pytest.raises(HTTPException) as revoked:
                await routes.save_profile(7, body, Response(), principal)
            assert revoked.value.status_code == 422
        assert writes == [(7, "1234")]

    asyncio.run(check())

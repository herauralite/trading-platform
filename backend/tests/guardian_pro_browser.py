"""Explicit disposable integration run, never deployed. No HTTP listeners or external requests."""
import json
import os
from pathlib import Path
import runpy
import secrets
from urllib.parse import urlsplit

import httpx
from playwright.async_api import async_playwright, expect

import pytest
from app.core.auth_session import create_session_token
from app.services.guardian_pro import live, routes
from fastapi import FastAPI
from tests.test_pro_live_postgres import (
    pytestmark as db_marks,
    OWNER, OTHER, TOKEN, _history, _move, _secret, linked,
)


pytestmark = db_marks

APP = Path(__file__).resolve().parents[2] / "frontend" / "revision-2-1"
FIXTURE = runpy.run_path(str(APP / "chromium-acceptance.py"))
SITE, API = FIXTURE["SITE"], FIXTURE["API"]
ASSETS = {"workspace-data.js", "entry-data.js", "protection.js", "membership.js", "review-data.js", "visual-data.js"}
READ, CHANGE = "/guardian-pro/1", "/guardian-pro/live/1"


async def exercise(browser, width, session, token, handle, advance):
    """Intercept every origin. Only the two Guardian routes enter the in-process API."""
    context = await browser.new_context(
        viewport={"width": width, "height": 850}, reduced_motion="reduce", service_workers="block",
        storage_state={"cookies": [], "origins": [{"origin": SITE, "localStorage": [
            {"name": "tali_session_token_v1", "value": session}]}]})
    failures, actions = [], []
    card = dict(FIXTURE["card"](1), broker_name="Funding-Pips")

    async def route(r):
        req = r.request
        url = urlsplit(req.url)
        origin, path = f"{url.scheme}://{url.netloc}", url.path
        if origin == SITE and req.method == "GET":
            if path == "/app":
                return await r.fulfill(path=APP / "index.html", content_type="text/html")
            if path.lstrip("/") in ASSETS:
                return await r.fulfill(path=APP / path.lstrip("/"), content_type="application/javascript")
            return await r.fulfill(status=404, body="")
        if origin != API or url.username or url.password or token in req.url:
            failures.append("Unexpected origin or credential in URL")
            return await r.abort()

        async def reply(data, status=200):
            return await r.fulfill(status=status, json=data, headers={
                "access-control-allow-origin": SITE, "access-control-allow-methods": "GET,PUT,OPTIONS",
                "access-control-allow-headers": "content-type,authorization", "cache-control": "no-store"})

        if req.method == "OPTIONS":
            return await reply({})
        if req.headers.get("authorization") != "Bearer " + session:
            failures.append("Unexpected session")
            return await reply({}, 401)
        if (req.method, path) in {("GET", READ), ("PUT", CHANGE)}:
            if req.method == "PUT":
                data = req.post_data_json
                actions.append(data["action"])
                if data["action"] == "arm":
                    assert data["token"] == token and data["consent"] is True
                    assert data["permissions"] == {"stops": True, "exits": False}
                    assert data["rules"]["trail"] and not (data["rules"]["profit"] or data["rules"]["buffer"])
                else:
                    assert data["action"] == "stop" and set(data) == {"action", "revision"}
            status, payload = await handle(req.method, path, req.headers, req.post_data_buffer)
            assert token not in json.dumps(payload)
            return await reply(payload, status)
        if req.method != "GET":
            failures.append("Unexpected write outside Guardian")
            return await r.abort()
        if path == "/auth/me":
            return await reply({"user": {"telegram_user_id": "1001", "first_name": "Fixture"}, "accounts": []})
        if path == "/connectors/matchtrader-api/connections":
            return await reply({"connections": [{"card": card}], "service": {"accepting_connections": True}})
        if path == "/account-setup/profiles":
            return await reply({"profiles": []})
        if path == "/account-setup/connections/1":
            return await reply({"connection_id": 1, "version": 0, "profile": None})
        if path.endswith("/snapshot"):
            snap = FIXTURE["snapshot"](1)
            snap.update(connection=card, positions=[dict(id="A", symbol="INDEX", side="BUY", volume="1",
                        open_price="100", current_price="100", sl_price="90", open_time=snap["server_time"])])
            return await reply(snap)
        if path.endswith("/trades"):
            return await reply({"trades": [], "has_more": False})
        return await reply({}, 404)

    await context.route("**/*", route)
    page = await context.new_page()
    page.set_default_timeout(8500)
    page.on("pageerror", lambda _: failures.append("Browser error"))
    try:
        await page.goto(SITE + "/app")
        await expect(page.locator("#main .sessionHome")).to_be_visible()
        await page.locator("#top [data-guardian-pro]").click()
        panel = page.locator("#gp")
        for name in ("profit", "buffer"):
            control = panel.locator(f'[data-rule="{name}"]')
            await expect(control).to_be_disabled()
            await expect(control).not_to_be_checked()
        await panel.locator('[data-pro="review"]').click()
        await expect(panel.locator("[data-covered]")).to_contain_text("INDEX")
        await expect(panel.locator("[data-covered]")).to_contain_text("Stop 90")
        key = panel.locator("[data-broker-token]")
        consent = panel.locator("[data-live-consent]")
        arm = panel.locator('[data-pro="live-arm"]')
        await expect(key).to_have_attribute("type", "password")
        await expect(consent).to_have_count(1)
        await key.fill(token)
        await expect(arm).to_be_disabled()
        assert not actions
        await consent.check()
        await expect(arm).to_be_enabled()
        assert not actions
        await arm.click()
        stop = panel.locator('[data-pro="stop"]')
        await expect(stop).to_be_visible()
        await expect(key).to_have_count(0)
        assert actions == ["arm"]
        assert token not in await page.evaluate("JSON.stringify([localStorage,sessionStorage,location.href])")
        await advance()
        await panel.locator('[data-pro="live-refresh"]').click()
        await expect(panel.locator("[data-record]")).to_contain_text("INDEX stop 115")
        await stop.click()
        await expect(panel.locator("[data-title]")).to_have_text("Live stopped")
        assert actions == ["arm", "stop"] and not failures, failures
    finally:
        await context.close()


@pytest.mark.parametrize("width", [390, 1280])
async def test_stop_only_workspace(linked, monkeypatch, width):
    db, _, broker, _ = linked
    monkeypatch.setenv("SECRET_KEY", secrets.token_urlsafe(48))
    key = live.PREFIX + "EXECUTION_ACCOUNTS"
    config = json.loads(os.environ[key])
    config["1"]["firm_clearance"]["actions"] = "tighten_stops"
    monkeypatch.setenv(key, json.dumps(config))
    monkeypatch.setenv(live.PREFIX + "FRESH_HISTORY_ENABLED", "true")
    session = create_session_token(OWNER)
    app = FastAPI()
    app.include_router(routes.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://qa.invalid",
                                 trust_env=False) as client:
        assert (await client.get(READ)).status_code == 401
        foreign = {"authorization": "Bearer " + create_session_token(OTHER)}
        assert (await client.get(READ, headers=foreign)).status_code == 404

        async def handle(method, path, headers, body):
            reply = await client.request(method, path, content=body, headers={
                k: headers[k] for k in ("authorization", "content-type") if k in headers})
            assert reply.status_code == 200
            assert "no-store" in reply.headers["cache-control"]
            return reply.status_code, reply.json()

        async def advance():
            assert not broker.writes and await _secret(db)
            assert (await client.put(CHANGE, headers=foreign,
                    json={"action": "stop", "revision": 0})).status_code == 404
            assert await _secret(db)
            await _move(db, broker)
            await live.sweep()
            assert broker.writes == [("A", 115)]

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(args=[
                "--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND"])
            try:
                await exercise(browser, width, session, TOKEN, handle, advance)
            finally:
                await browser.close()

    assert await _secret(db) is None
    await live.sweep()
    assert broker.writes == [("A", 115)]
    rows = await _history(db)
    assert [r.event_kind for r in rows] == [
        "owner_consent", "reserved", "broker_readback", "batch_confirmed", "owner_stop"]
    assert TOKEN not in str(rows) and session not in str(rows)

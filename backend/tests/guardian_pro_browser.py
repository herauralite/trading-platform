"""Explicit disposable integration run, never deployed. Only a temporary loopback status listener. No external requests."""
import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
import json
import socket
import uvicorn
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import text
import runpy
import secrets
from urllib.parse import parse_qs, urlsplit

import httpx
from playwright.async_api import async_playwright, expect

import pytest
from app.core.auth_session import create_session_token
from app.services.guardian_pro import live, routes
from fastapi import FastAPI, Request, Response
from tests.entry_clearance import allow_entries
from tests.test_pro_live_postgres import (
    pytestmark as db_marks,
    OWNER, OTHER, TOKEN, _history, _move, _secret, linked,
)


pytestmark = db_marks

APP = Path(__file__).resolve().parents[2] / "frontend" / "revision-2-1"
FIXTURE = runpy.run_path(str(APP / "chromium-acceptance.py"))
QA = runpy.run_path(str(APP.parent / "qa" / "guardian_workspace.py"))
QA_EXTENSION = runpy.run_path(str(APP.parent / "qa" / "guardian_extension.py"))
ASSETS = set(QA["ASSETS"])
READ, CHANGE = "/guardian-pro/1", "/guardian-pro/live/1"


async def exercise(browser, width, session, token, handle, advance, isolated, extension=None):
    """Intercept every origin. Only the two Guardian routes enter the in-process API."""
    site, api = (QA["SITE"], QA["API"]) if isolated else (FIXTURE["SITE"], FIXTURE["API"])
    assets = QA["assemble"]() if isolated else {}
    sign_ins = []
    if extension:
        worker, endpoint, transport, observe = extension
        assets["protection.js"] = QA["once"](assets["protection.js"], "aigdpcmfcnnjkbdikpnblooomhjlkcao",
                                               urlsplit(worker.url).hostname)
    context = browser if extension else await browser.new_context(
        viewport={"width": width, "height": 850}, reduced_motion="reduce", service_workers="block",
        storage_state=None if isolated else {"cookies": [], "origins": [{"origin": site, "localStorage": [
            {"name": "tali_session_token_v1", "value": session}]}]})
    failures, actions = [], []
    card = dict(FIXTURE["card"](1), broker_name="Funding-Pips")

    async def route(r):
        req = r.request
        url = urlsplit(req.url)
        origin, path = f"{url.scheme}://{url.netloc}", url.path
        if extension and req.url == endpoint + STATE and req.method == "GET":
            return await r.continue_()
        if extension and req.url == "https://ticket.test/frame" and req.method == "GET":
            return await r.fulfill(content_type="text/html", body=FRAME)
        if extension and req.url == "https://ticket.test/orders" and req.method == "GET":
            return await r.fulfill(content_type="text/html", body="""
                <button data-testid="active-account-button">
                  <span data-testid="trading-account-name">12345</span>
                  <span data-testid="trading-account-demo-badge">Demo</span>
                </button>
                <trade-order-panel data-testid="mw-order-panel">
                  <button data-testid="order-panel-buy-button" id="buy"><span>Buy</span> 1.00</button>
                  <button data-testid="order-panel-sell-button" id="sell"><span>Sell</span> 0.99</button>
                </trade-order-panel>
                <div data-testid="mw-action-buttons"><button data-testid="advanced-order-button" id="advanced">Options</button></div>
                <button id="exit">Close position</button>
                <iframe name="linked" src="/frame"></iframe>
                <iframe name="inline" srcdoc='""" + FRAME + """'></iframe>
                <iframe name="blank"></iframe>
                <script>window.seen=[];document.onclick=e=>seen.push(e.target.id)</script>""")
        if origin == site and req.method == "GET":
            name = "index.html" if path == "/app" else path.lstrip("/")
            if name not in ASSETS | {"index.html"}:
                return await r.fulfill(status=404, body="")
            content = assets[name] if isolated else (APP / name).read_text(encoding="utf8")
            return await r.fulfill(body=content, content_type=(
                "text/html; charset=utf-8" if name == "index.html" else "application/javascript; charset=utf-8"))
        if (isolated and req.method == "GET" and origin == "https://oauth.telegram.org"
                and path == "/embed/" + QA["BOT"]):
            params = parse_qs(url.query)
            assert params["origin"] == [site] and params["return_to"] == [site + "/app"]
            return await r.fulfill(content_type="text/html", body="""
                <button>Sign in fixture</button><script>
                document.querySelector("button").onclick = () => {
                  parent.postMessage({event:"auth_user",auth_data:{
                    id:1001,first_name:"Fixture",auth_date:1730000000,hash:"b".repeat(64)}}, "QA_ORIGIN");
                };
                </script>""".replace("QA_ORIGIN", site))
        if origin != api or url.username or url.password or token in req.url:
            failures.append("Unexpected origin or credential in URL")
            return await r.abort()

        async def reply(data, status=200):
            return await r.fulfill(status=status, json=data, headers={
                "access-control-allow-origin": site, "access-control-allow-methods": "GET,POST,PUT,OPTIONS",
                "access-control-allow-headers": "content-type,authorization", "cache-control": "no-store"})

        if req.method == "OPTIONS":
            return await reply({})
        if isolated and path == "/auth/telegram/config" and req.method == "GET":
            host = urlsplit(site).hostname
            return await reply(dict(authMode="legacy_widget", hasBotToken=True, loginDomain=host,
                                    canonicalLoginDomain=host, botUsername=QA["BOT"], canonicalBotUsername=QA["BOT"]))
        if isolated and path == "/auth/telegram" and req.method == "POST":
            assert req.post_data_json["id"] == 1001 and not sign_ins
            sign_ins.append(True)
            return await reply({"ok": True, "access_token": session})
        if req.headers.get("authorization") != "Bearer " + session:
            failures.append("Unexpected session")
            return await reply({}, 401)
        if extension and (req.method, path) in {
                ("GET", "/guardian-pro/entry/1"), ("PUT", "/guardian-pro/entry/1"),
                ("POST", "/guardian-pro/entry/1/pair")}:
            status, payload = await handle(req.method, path, req.headers, req.post_data_buffer)
            if req.method == "PUT":
                assert req.post_data_json == {"cap_cents": 10000, "consent": True, "revision": 0}
                assert payload["state"] == "clear"
            if req.method == "POST":
                assert req.post_data_json == {"consent": True}
                assert payload["pairing_label"] == "2345"
            return await reply(payload, status)
        if (req.method, path) in {("GET", READ), ("PUT", CHANGE)}:
            if req.method == "PUT":
                data = req.post_data_json
                actions.append(data["action"])
                if data["action"] == "check_key":
                    assert data["token"] == token and data["consent"] is True
                    assert set(data) == {"token", "scope", "consent", "revision", "action"}
                elif data["action"] == "arm":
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
        if extension:
            await page.bring_to_front()
        await page.goto(site + "/app")
        if isolated:
            await expect(page.get_by_text("QA · Synthetic data only.", exact=False)).to_be_visible()
            widget = page.frame_locator("#telegramWidget iframe").get_by_text("Sign in fixture")
            if extension:
                # The parent removes the fixture iframe immediately on auth_user.
                # Fire its handler without an outstanding keyup in the detached frame.
                await widget.dispatch_event("click")
            else:
                await widget.click()
        if extension:
            assert len(sign_ins) <= 1
            await expect(page.locator("#telegramWidget iframe")).to_have_count(0, timeout=10000)
        await expect(page.locator("#main .sessionHome")).to_be_visible(timeout=15000 if extension else 5000)
        assert len(sign_ins) == int(isolated)
        if isolated:
            assert await page.evaluate("""() => {
              const e = TaliRevisionEntry;
              const host = location.hostname;
              const cfg = {canonicalLoginDomain:host,loginDomain:host,botUsername:'TaliTradeBot',
                           canonicalBotUsername:'TaliTradeBot',authMode:'legacy_widget',hasBotToken:true};
              if (localStorage.getItem('tali_session_token_v1') || !localStorage.getItem('guardian_qa_session_v1'))
                return false;
              if (['https://www.talitrade.com','https://preview.invalid','http://' + host]
                  .some(origin => e.canonical({origin,pathname:'/app'}))) return false;
              try { e.authConfig(cfg,location); return false } catch { return true }
            }""")
        await page.locator("#top [data-guardian-pro]").click()
        panel = page.locator("#gp")
        if extension:
            await panel.locator('[data-pro="entry"]').click()
            await panel.locator("[data-entry-cap]").fill("100")
            await panel.locator("[data-entry-consent]").check()
            await panel.locator('[data-pro="entry-save"]').click()
            await expect(panel).to_contain_text("No pause reported")
            await panel.locator("[data-entry-consent]").check()
            await panel.locator('[data-pro="entry-pair"]').click()
            await expect(panel).to_contain_text("Pairing sent")
            ticket = await context.new_page()
            await ticket.goto("https://ticket.test/orders")
            banner = ticket.get_by_role("status")
            await expect(banner).to_contain_text("2345")
            await expect(banner).to_contain_text("No entry pause", timeout=13000)
            await ticket.click("#buy")
            assert await ticket.evaluate("window.seen") == ["buy"]
            # Audit F-02: a ticket in a frame of the platform, by address, inline or written by script.
            await ticket.frame("blank").evaluate("body=>{document.body.innerHTML=body;window.seen=[];document.onclick=e=>seen.push(e.target.id)}", FRAME)
            frames = [ticket.frame(name) for name in ("linked", "inline", "blank")]

            async def framed(expected):
                for frame in frames:
                    await frame.evaluate("window.seen=[]")
                    await frame.click("#fbuy")
                    await frame.click("#fexit")
                    assert await frame.evaluate("window.seen") == expected, frame.name
            for frame in frames:
                await frame.evaluate("window.seen=[]")
                async with asyncio.timeout(8):
                    while not await frame.evaluate("window.seen.length"):
                        await frame.click("#fbuy")
                        await asyncio.sleep(.2)
            # An exit in one frame ends the clearance of the page and of every other frame at once.
            await frames[0].click("#fexit")
            await expect(banner).to_contain_text("trade you just closed", timeout=1000)
            await ticket.click("#buy")
            assert await ticket.evaluate("window.seen") == ["buy"]
            await framed(["fexit"])
            # Fresh decisions about older readings do not count. Only a reading made after the exit does.
            await asyncio.sleep(4.5)
            await expect(banner).to_contain_text("trade you just closed")
            await observe("reading")
            await expect(banner).to_contain_text("No entry pause", timeout=13000)
            # Identical four-digit suffix. A switch must invalidate the old decision synchronously.
            header = ticket.get_by_test_id("trading-account-name")
            # Confirm a real framed control is clear, then switch and click in one JS turn.
            # Wait for both leases without changing the header on an already paused frame.
            async with asyncio.timeout(12):
                while not await frames[0].evaluate("""() => {
                    const button = document.getElementById('fbuy')
                    window.seen = []
                    button.click()
                    if (!window.seen.length) return false
                    top.document.querySelector('[data-testid="trading-account-name"]').textContent='92345'
                    button.click()
                    return true
                }"""):
                    await asyncio.sleep(.1)
            assert await frames[0].evaluate("window.seen") == ["fbuy"]
            await ticket.click("#sell")
            await expect(banner).to_contain_text("Cannot verify")
            await ticket.click("#exit")
            assert await ticket.evaluate("window.seen") == ["buy", "exit"]
            await header.evaluate("el=>el.textContent='12345'")
            await asyncio.sleep(2.5)
            await observe("reading")
            await expect(banner).to_contain_text("No entry pause", timeout=13000)
            transport["offline"] = True
            await expect(banner).to_contain_text("Waiting for verified data", timeout=13000)
            await ticket.click("#buy")
            assert transport["outages"] > 0
            transport["offline"] = False
            await expect(banner).to_contain_text("No entry pause", timeout=13000)
            for event, message in (("first", "Cooling down"), ("second", "Two consecutive losses")):
                await observe(event)
                await expect(banner).to_contain_text(message, timeout=13000)
                for selector in ("#buy span", "#sell span", "#advanced", "#exit"):
                    await ticket.click(selector)
                await framed(["fexit"])
            assert await ticket.evaluate("window.seen") == ["buy", "exit", "exit", "exit"]
            await observe("cap")
            await expect(banner).to_contain_text("Daily loss cap reached", timeout=13000)
            for selector in ("#buy span", "#sell span", "#advanced", "#exit"):
                await ticket.click(selector)
            assert await ticket.evaluate("window.seen") == ["buy", "exit", "exit", "exit", "exit"]
            assert {"clear", "cooldown", "two_losses", "daily_cap"} <= set(transport["states"])
            assert not failures and not actions
            return
        await panel.locator('[data-pro="demo-key"]').click()
        check = panel.locator('[data-pro="check-key"]')
        key = panel.locator("[data-broker-token]")
        await expect(check).to_be_disabled()
        await expect(panel.locator('[data-pro="live-arm"]')).to_have_count(0)
        await key.fill(token)
        assert not actions
        await check.click()
        await expect(panel).to_contain_text("Demo login matched")
        await expect(key).to_have_count(0)
        assert actions == ["check_key"]
        assert token not in await page.evaluate("JSON.stringify([localStorage,sessionStorage,location.href])")
        await panel.locator('[data-pro="back-key"]').click()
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
        assert actions == ["check_key"]
        await consent.check()
        await expect(arm).to_be_enabled()
        assert actions == ["check_key"]
        await arm.click()
        stop = panel.locator('[data-pro="stop"]')
        await expect(stop).to_be_visible()
        await expect(key).to_have_count(0)
        assert actions == ["check_key", "arm"]
        assert token not in await page.evaluate("JSON.stringify([localStorage,sessionStorage,location.href])")
        await advance()
        await panel.locator('[data-pro="live-refresh"]').click()
        await expect(panel.locator("[data-record]")).to_contain_text("INDEX stop 115")
        await stop.click()
        await expect(panel.locator("[data-title]")).to_have_text("Live stopped")
        assert actions == ["check_key", "arm", "stop"] and not failures, failures
    finally:
        await context.close()


@pytest.mark.parametrize("isolated", [False, True], ids=["original", "test-hosts"])
@pytest.mark.parametrize("width", [390, 1280])
async def test_stop_only_workspace(linked, monkeypatch, width, isolated):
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
            if path == CHANGE and method == "PUT" and json.loads(body)["action"] == "check_key":
                assert not broker.writes and not await _secret(db) and not await _history(db)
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
            if isolated and width == 1280:
                with monkeypatch.context() as scoped:
                    await exercise_pairing(pw, scoped, client, db, session, handle)
                assert not broker.writes and not await _secret(db) and not await _history(db)
            browser = await pw.chromium.launch(args=[
                "--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND"])
            try:
                await exercise(browser, width, session, TOKEN, handle, advance, isolated)
                if isolated:
                    await exercise_entry_controls(browser, width)
            finally:
                await browser.close()

    assert await _secret(db) is None
    await live.sweep()
    assert broker.writes == [("A", 115)]
    rows = await _history(db)
    assert [r.event_kind for r in rows] == [
        "owner_consent", "reserved", "broker_readback", "batch_confirmed", "owner_stop"]
    assert TOKEN not in str(rows) and session not in str(rows)


async def exercise_entry_controls(browser, width):
    """Run the shipped content script with a synthetic ticket and an in-memory extension bridge."""
    page = await browser.new_page(viewport={"width": width, "height": 850}, service_workers="block")
    try:
        await page.route("**/*", lambda route: route.abort())
        await page.set_content("""
        <form data-testid="new-order-ticket"><input id="size">
          <button id="buy">Buy</button><button id="sell">Sell</button></form>
        <div role="dialog"><h2>Close position</h2><form><button id="exit">Confirm</button></form></div>
        <button id="protect">Edit stop loss</button>
        <script>
        window.events = []
        document.addEventListener('click',e=>window.events.push(e.target.id))
        document.addEventListener('submit',e=>{e.preventDefault();window.events.push('submit')})
        </script>""")
        guard = (APP.parents[1] / "extension" / "entry-guard.js").read_text(encoding="utf8")
        await page.add_script_tag(content="""(() => {
          const chrome = {storage:{local:{get:async()=>({tali_guard_lease:'synthetic'})},
            onChanged:{addListener(){}}},runtime:{sendMessage:async()=>({state:'daily_cap'})}}
        """ + guard + "\n})()")
        status = page.get_by_role("status")
        await expect(status).to_contain_text("Daily loss cap reached")
        await page.click("#buy")
        await page.click("#sell")
        await page.press("#size", "Enter")
        await page.eval_on_selector("form", "form=>form.requestSubmit()")
        await expect(status).to_contain_text("Entry blocked")
        assert await page.evaluate("window.events") == []
        await page.click("#exit")
        await page.click("#protect")
        assert await page.evaluate("window.events") == ["exit", "submit", "protect"]
    finally:
        await page.close()


async def exercise_pairing(pw, scoped, client, db, session, handle):
    """Load MV3 only into a disposable test profile, with reserved hosts and DNS disabled."""
    from tests.test_pro_entry_guard import entry_guard, feed, gate, monitor
    scoped.setenv(gate.FLAG, "true")
    allow_entries(scoped, "1:1001")
    await monitor(db, scoped)
    # No worker runs here, so the browser steps would outlast one synthetic positions read.
    scoped.setattr(gate, "MONITOR_AGE", timedelta(minutes=10))

    async def observations(conn, *args, **kwargs):
        stamp = await conn.scalar(text("SELECT clock_timestamp()"))
        start, _ = gate.progress.last_reset(stamp, gate.progress.zone("UTC"), "20:00")
        count = await conn.scalar(text("""SELECT count(*) FROM mtapi_closed_positions
            WHERE connection_id=1 AND close_time>=:start"""), {"start": start})
        total = -20 * count
        facts = feed(now=stamp, reset=start, closed_today=str(total))
        facts.equity = facts.balance = facts.balance + total
        facts.firm_day.update(entries=count, positions=count)
        facts.all_trades.update(entries=count, positions=count, net=facts.firm_day["net"])
        facts.closed.synced_at = facts.ledgers.synced_at = facts.summary_at = stamp
        facts.firm_day["cut"] = stamp
        return facts

    async def observe(event):
        async with db.begin() as conn:
            if event == "reading":
                await conn.execute(text("UPDATE mtapi_sync_state SET snapshot_at=now() WHERE resource='positions'"))
                await conn.execute(text("""INSERT INTO mtapi_history_intervals(connection_id,resource,range_from,range_to,status)
                    VALUES (1,'closed_positions',0,CAST(extract(epoch FROM now())*1000 AS bigint),'done')"""))
                return
            if event in ("first", "second"):
                # Readings on both sides of the trade, as the worker keeps them. A slow browser
                # run must not look like missing telemetry while a position was open.
                reading = text("""INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity)
                    SELECT 1,now()-CAST(:before AS interval),50000-20*count(*),50000-20*count(*)
                    FROM mtapi_closed_positions WHERE connection_id=1""")
                await conn.execute(reading, {"before": timedelta(seconds=2)})
                await conn.execute(text("""INSERT INTO mtapi_closed_positions
                    (connection_id,uid,position_id,symbol,open_time,close_time,net_profit,raw)
                    VALUES (1,:uid,:uid,'DJI30',now()-interval '1 second',now(),-20,'{}')"""),
                                   {"uid": event})
                await conn.execute(reading, {"before": timedelta(0)})
                return
            assert event == "cap"
            await conn.execute(text("""INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity)
                VALUES (1,clock_timestamp(),49960,49900)"""))

    scoped.setattr(gate.progress, "gather", observations)
    async with db.begin() as conn:
        await entry_guard.ensure_schema(conn)
        await conn.execute(text("""INSERT INTO mtapi_balance_samples(connection_id,observed_at,balance,equity)
            VALUES (1,clock_timestamp(),50000,50000)"""))
    source = APP.parents[1] / "extension"
    async with status_listener(client) as (endpoint, transport):
        await run_extension(pw, source, session, handle, endpoint, transport, observe)


async def run_extension(pw, source, session, handle, endpoint, transport, observe):
    with TemporaryDirectory() as tmp:
        dest = Path(tmp) / "extension"
        dest.mkdir()
        make = QA_EXTENSION["assemble"]
        assert QA_EXTENSION["PAIR_SITE"] == QA["SITE"] and QA_EXTENSION["API"] == QA["API"]
        for bad in ("https://api.talitrade.com", "https://other.test",
                    "http://127.0.0.1:8000@other.test", endpoint+"/redirect", "http://127.0.0.1:65536"):
            with pytest.raises(ValueError):
                make(source, bad)
        assert json.loads(make(source)["manifest.json"])["host_permissions"] == [QA["API"] + "/*"]
        assets = make(source, endpoint)
        manifest = json.loads(assets["manifest.json"])
        assert manifest["permissions"] == ["storage"]
        assert manifest["externally_connectable"]["matches"] == [QA["SITE"] + "/app"]
        assert manifest["content_scripts"][0]["matches"] == ["https://ticket.test/*"]
        assert manifest["content_scripts"][0]["all_frames"] is True
        assert set(assets) == {"manifest.json", "background.js", "entry-guard.js", "popup.js", "popup.html"}
        for filename, data in assets.items():
            (dest / filename).write_text(data, encoding="utf8")
        context = await pw.chromium.launch_persistent_context(
            str(Path(tmp) / "profile"), channel="chromium", headless=True, reduced_motion="reduce",
            viewport={"width": 1280, "height": 850}, args=[
                "--disable-background-networking", "--no-proxy-server",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                f"--disable-extensions-except={dest}", f"--load-extension={dest}"])
        try:
            worker = (context.service_workers or [await context.wait_for_event("serviceworker", timeout=10000)])[0]
            assert worker.url.startswith("chrome-extension://") and worker.url.endswith("/background.js")
            # Verify loopback reachability before authentication. Nothing else is routable.
            context.on("requestfailed", lambda r: transport["errors"].append(r.failure)
                       if r.url == endpoint + STATE else None)
            code = await worker.evaluate("""async url=>{
                try{return (await fetch(url,{credentials:'omit',redirect:'error'})).status}
                catch(e){return e.name}
            }""", endpoint + STATE)
            assert code == 401, (code, transport)
            await exercise(context, 1280, session, TOKEN, handle, None, True, (worker, endpoint, transport, observe))
        finally:
            await context.close()


STATE = "/guardian-pro/entry/browser/state"
FRAME = ("<button id=fbuy>Buy market</button><button id=fexit>Close position</button>"
         "<script>window.seen=[];document.onclick=e=>seen.push(e.target.id)</script>")


@asynccontextmanager
async def status_listener(client):
    """A disposable HTTP boundary with a single status GET and no access logs or broker path."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    transport = {"offline": False, "outages": 0, "states": [], "codes": [], "errors": []}

    @app.get(STATE)
    async def state(request: Request):
        if transport["offline"]:
            transport["outages"] += 1
            return Response(status_code=503)
        if request.url.query or request.headers.get("cookie"):
            return Response(status_code=400)
        result = await client.get(STATE, headers={"authorization": request.headers.get("authorization", "")})
        transport["codes"].append(result.status_code)
        if result.status_code == 200:
            transport["states"].append(result.json()["state"])
        return Response(content=result.content, status_code=result.status_code, media_type="application/json",
                        headers={"cache-control": "no-store"})

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_config=None, lifespan="off",
                                              proxy_headers=False, ws="none"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(6):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Loopback listener unavailable")
                    await asyncio.sleep(0.02)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}", transport
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, timeout=8)

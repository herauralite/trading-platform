"""Run after the frontend build. Real dist files, synthetic sessions, no network."""
import hashlib
import json
from pathlib import Path
import runpy
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent
DIST = HERE.parent / "dist"
FIXTURE = runpy.run_path(str(HERE / "chromium-acceptance.py"))
SITE, API, SESSION = (FIXTURE[key] for key in ("SITE", "API", "SESSION"))
TOKEN = "tali_session_token_v1"
ORIGINAL = "f8f68811088fb7327557284daf62d3c4f34a0f8dc7b68e281cb6a20556715d32"
PRO = "/revision-2-1/guardian-pro.txt"
ROUTES = {
    row["source"]: DIST / row["destination"].lstrip("/")
    for row in json.loads((HERE.parent / "vercel.json").read_text())["rewrites"]
    if row["source"] in ("/app", "/founder-beta")
}


def check(browser, width, founder):
    context = browser.new_context(
        viewport={"width": width, "height": 844 if width == 390 else 900},
        reduced_motion="reduce",
        storage_state={"cookies": [], "origins": [
            {"origin": SITE, "localStorage": [{"name": TOKEN, "value": SESSION}]}
        ]},
    )
    # Ensure the fetch of the paper workspace explicitly omits credentials.
    context.add_cookies([{"url": SITE, "name": "fixture", "value": "private"}])
    errors, reads, paper_requests, logins = [], [], [], []

    empty = False
    community_member = False
    receipts, member_reads = [], []
    settings = dict(breakeven=True, be_at=100, trail=True, trail_at=150, trail_gap=50,
                    buffer=True, buffer_usd=100, profit=False, profit_usd=300, giveback_usd=100)
    state = dict(mode="paper", revision=0, status="off", reason="Paper rules are off.", events=[],
                 entitled=founder, expires_at="2099-01-01T00:00:00Z" if founder else None,
                 rules=settings, summary=None)
    updates = []

    def intercept(route):
        request = route.request
        url = urlsplit(request.url)
        origin, path = f"{url.scheme}://{url.netloc}", url.path
        if origin == "https://oauth.telegram.org" and path == "/embed/TaliTradeBot":
            # A real cross-origin child under the production CSP, with a synthetic identity.
            return route.fulfill(content_type="text/html", body="""<button>Sign in fixture</button>
                <script>parent.postMessage(JSON.stringify({event:'resize',width:220,height:50}),'https://www.talitrade.com')</script>
                <script>document.querySelector('button').onclick=()=>{
                  const message=JSON.stringify({event:'auth_user',auth_data:{id:900000002,
                    auth_date:1730000000,first_name:'Fixture',hash:'b'.repeat(64)}});
                  parent.postMessage(message,'https://www.talitrade.com');
                  parent.postMessage(message,'https://www.talitrade.com');
                }</script>""")
        exchange = origin == API and path == "/auth/telegram" and request.method == "POST"
        paper_write = origin == API and path == "/guardian-pro/7" and request.method == "PUT" and founder
        receipt = (community_member and origin == API and path == "/guardian-pro/plan/welcome/seen"
                   and request.method == "POST")
        if not exchange and not paper_write and not receipt and request.method not in ("GET", "OPTIONS"):
            errors.append(f"Unexpected {request.method} {path}")
            return route.abort()
        if not request.is_navigation_request() and request.frame.parent_frame:
            errors.append(f"Paper workspace attempted a request to {path}")
            return route.abort()
        if origin == SITE:
            if path == "/":
                # Test the shipped landing link without running any analytics or external assets.
                return route.fulfill(path=DIST / "landing.html", content_type="text/html",
                                     headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})
            if path == "/landing/scenes.js":
                return route.fulfill(path=DIST / "landing/scenes.js", content_type="application/javascript")
            if path in ROUTES:
                return route.fulfill(path=ROUTES[path], content_type="text/html")
            if path == "/session-transition":
                return route.fulfill(body="<!doctype html>", content_type="text/html")
            if path == PRO:
                paper_requests.append(path)
                headers = request.all_headers()
                if url.query or "authorization" in headers or "cookie" in headers:
                    errors.append("Credentials or query sent with paper workspace")
                return route.fulfill(path=DIST / path[1:], content_type="text/plain; charset=utf-8")
            if path.startswith("/revision-2-1/") and path.endswith(".js") and ".." not in path:
                return route.fulfill(path=DIST / path[1:], content_type="application/javascript")
            return route.fulfill(status=404, body="")
        if origin != API:
            errors.append(f"Unexpected host {origin}")
            return route.abort()

        def reply(payload, status=200):
            return route.fulfill(status=status, json=payload, headers={
                "access-control-allow-origin": SITE,
                "access-control-allow-headers": "authorization,content-type",
                "access-control-allow-methods": "GET,POST,PUT,OPTIONS",
                "cache-control": "no-store",
            })

        # This fixture has no member Review grant. Allow only its eligibility
        # check. Any routine data request by the uninvited user still fails.
        if not founder and path == "/discipline/review-access":
            if request.method == "OPTIONS":
                return reply({})
            assert request.method == "GET" and request.headers.get("authorization") == "Bearer " + SESSION
            return reply({}, 404)
        if not founder and path.startswith("/discipline/") and path != "/discipline/founder-access":
            errors.append(f"Non-founder requested private route {path}")
            return reply({}, 403)
        if request.method == "OPTIONS":
            return reply({})
        if path == "/auth/telegram/config":
            return reply({"authMode":"legacy_widget","hasBotToken":True,
                          "loginDomain":"www.talitrade.com","canonicalLoginDomain":"www.talitrade.com",
                          "botUsername":"TaliTradeBot","canonicalBotUsername":"TaliTradeBot"})
        if exchange:
            logins.append(request.post_data_json)
            return reply({"ok":True,"access_token":SESSION})
        if request.headers.get("authorization") != "Bearer " + SESSION:
            return reply({}, 401)
        if founder and path == "/discipline/today" and request.method == "GET":
            return reply(dict(enabled=True, date="2026-12-31", timezone="UTC",
                              activities=dict(prepare=None, plan=None, learn=None, reflect=None),
                              consistency=dict(history=[])))
        if path == "/discipline/founder-access":
            return reply({"allowed": True}) if founder else reply({}, 404)
        if path == "/guardian-pro/7":
            if paper_write:
                change = request.post_data_json
                assert change["revision"] == state["revision"]
                updates.append(change)
                state.update(revision=state["revision"]+1, checked_at=FIXTURE["stamp"]())
                if change["action"] == "arm":
                    assert change["consent"] is True and change["rules"]["trail_gap"] == 65
                    state.update(status="watching", rules=change["rules"], reason="Watching synced positions.",
                                 events=[dict(kind="trail", message="US30 would trail to 20130.", at=FIXTURE["stamp"]())],
                                 summary=dict(room_cents=45000, profit_cents=36000, peak_cents=39000,
                                              positions=[dict(symbol="US30",side="BUY",stop="20130",reason="Trailing")]))
                else:
                    assert change["action"] == "pause"
                    state.update(status="paused", reason="You paused paper monitoring.", summary=None)
            return reply(state)
        if receipt:
            assert not request.post_data and not url.query
            receipts.append(True)
            return reply({"seen": True})
        if path == "/guardian-pro/plan/status":
            if community_member:
                member_reads.append(True)
                return reply(dict(mode="community", action="none", source="community", entitled=True,
                                  can_manage_founders=False, lifetime_welcome=not receipts))
            return reply(dict(mode="sandbox", action="none" if founder else "checkout", entitled=founder,
                              source="community" if founder else None,
                              quote=None if founder else dict(price_id="price_preview", amount=1200,
                                                             currency="usd", interval="month")))
        reads.append(path)
        if path == "/auth/me":
            uid = "900000001" if founder else "900000002"
            return reply({"user": {"telegram_user_id": uid, "first_name": "Fixture"}, "accounts": []})
        if path == "/connectors/matchtrader-api/connections":
            return reply({"connections": [] if empty else [{"card": FIXTURE["card"](i)} for i in (7, 8)],
                          "service": {"accepting_connections": True}})
        if path == "/account-setup/connections/7":
            return reply({"connection_id": 7, "version": 0, "profile": None})
        if path.endswith("/snapshot"):
            cid = int(path.split("/")[-2])
            data = FIXTURE["snapshot"](cid)
            if founder and cid == 7:
                data["positions"] = [
                    dict(id=symbol, symbol=symbol, side=side, open_price="105", volume="1",
                         current_price=mark, sl_price=stop, open_time=data["server_time"])
                    for symbol, side, mark, stop in (
                        ("TESTBUY", "BUY", "100", "100"),
                        ("TESTSELL", "SELL", "111", "110"),
                        ("NOLEVEL", "BUY", "101", None),
                    )
                ]
            return reply(data)
        if path.endswith("/trades"):
            return reply({"trades": [], "has_more": False})
        if path == "/account-setup/profiles":
            return reply({"profiles": []})
        if path == "/extension/news":
            return reply({"available": False})
        return reply({}, 404)

    context.route("**/*", intercept)
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(8000)
    home = page.locator("#main .sessionHome")
    launch = page.locator("#main [data-guardian-pro]").first
    dialog = page.locator("dialog#guardianPro")
    iframe = page.locator("iframe#guardianProFrame")
    paper = page.frame_locator("#guardianProFrame")

    try:
        page.goto(SITE + "/founder-beta")
        if founder:
            expect(home).to_be_visible()
            expect(launch).to_be_visible()
        else:
            expect(page.locator("#dialogTitle")).to_have_text("Founder access unavailable")
            expect(launch).to_have_count(0)
            assert not reads and not paper_requests, reads

        reads.clear()
        paper_requests.clear()
        page.goto(SITE + "/app")
        expect(page).to_have_url(SITE + "/app")
        expect(home).to_be_visible()
        expect(launch).to_be_visible()
        assert "/auth/me" in reads and any(path.endswith("/snapshot") for path in reads)
        tabs = ["Home", "Accounts", "Activity"] + (["Review"] if founder else []) + ["Learn"]
        expect(page.locator("#mobile .navitem")).to_have_text(tabs)
        expect(page.locator("#mobile [data-guardian-pro], #rail nav [data-guardian-pro]")).to_have_count(0)
        expect(iframe).to_have_count(0)

        if not founder:
            page.locator("button.profile-avatar").click()
            expect(page.locator("#dialog [data-guardian-pro]")).to_be_visible()
            page.locator("#dialog [data-open=add]").click()
            expect(page.locator("#connectAccountForm [data-firm-guide]").first).to_be_visible()
            page.locator("#dialog [data-close]").first.click()
            page.locator(".navitem[data-page=accounts]:visible").first.click()
            page.locator('.walletCard [data-profile-id="mtapi:7"]').first.click()
            expect(page.locator('#linkRules [data-pick="stage"]').first).to_be_visible()
            expect(page.locator("#linkRules [data-firm]")).to_have_count(0)
            page.locator("#dialog [data-close]").first.click()
            page.locator('.walletCard [data-wallet="mtapi:7"]').click()
            page.locator('#dialog [data-remove-login="mtapi:7"]').click()
            expect(page.locator("#dialog [data-confirm-remove]")).to_be_visible()
            page.locator("#dialog [data-close]").first.click()
            page.locator(".navitem[data-page=home]:visible").first.click()
        shield = page.locator("#top [data-guardian-pro]")
        expect(shield).to_be_visible()
        expect(shield).to_have_accessible_name("Guardian Pro · Check stops" if founder else "Guardian Pro")
        expect(page.locator("#top [data-reset]")).to_have_count(0)
        bell = page.locator("#top .bell")
        expect(bell).to_be_visible()
        # Compare the actual theme and responsive layout, including the glyphs.
        def header_style(button):
            return button.evaluate("""button => {
                const box = getComputedStyle(button), glyph = getComputedStyle(button.querySelector('svg'));
                return [box.width, box.height, box.border, box.borderRadius, box.background,
                        box.color, glyph.width, glyph.height, glyph.stroke, glyph.strokeWidth];
            }""")
        assert header_style(shield) == header_style(bell)
        shield.click()
        panel = page.locator("#gp")
        expect(panel).to_be_visible()
        expect(panel).to_contain_text("TEST-7")
        if founder:
            check_stops = panel.locator(".gpCheck")
            for symbol in ("TESTBUY", "TESTSELL"):
                expect(check_stops).to_contain_text(f"{symbol} · price at or past stop")
            expect(check_stops).to_contain_text("NOLEVEL · no stop reported")
        assert panel.evaluate("p=>p.scrollWidth<=p.clientWidth+1")
        gap = panel.locator('[data-rule="trail_gap"]')
        gap.fill("1.9")
        panel.locator('[data-pro="review"]').click()
        expect(panel.locator("[data-notice]")).to_contain_text("trail distance")
        gap.fill("0.65")
        panel.locator('[data-pro="review"]').click()
        expect(panel).to_contain_text("0.65R")
        arm = panel.locator('[data-pro="arm"]')
        if founder:
            expect(panel.locator('[data-pro="checkout"]')).to_have_count(0)
            expect(panel).to_contain_text("Included with your community")
            expect(arm).to_be_disabled()
            panel.locator("[data-consent]").check()
            expect(arm).to_be_enabled()
            arm.click()
            expect(panel.locator("[data-title]")).to_have_text("Paper watch")
            expect(panel).to_contain_text("US30 would trail")
            expect(panel.locator(".gpStops")).to_contain_text("20130")
            page.locator("#dialog [data-close]").click()
            expect(launch).to_contain_text("Paper watch")
            launch.click()
            panel.locator('[data-pro="pause"]').click()
            expect(panel.locator("[data-title]")).to_have_text("Paused")
            assert len(updates) == 2
            panel.locator('[data-pro="edit"]').click()
            expect(gap).to_have_value("0.65")
        else:
            expect(arm).to_have_count(0)
            panel.locator('[data-pro="checkout"]').click()
            offer = page.locator("#mp")
            expect(offer).to_contain_text("$12.00")
            offer.locator('[data-plan="review"]').click()
            expect(offer).to_contain_text("Renews monthly")
            expect(offer.locator('[data-plan="checkout"]')).to_be_visible()
            assert offer.evaluate("p=>p.scrollWidth<=p.clientWidth+1")
            offer.locator('[data-plan="overview"]').click()
            offer.locator('[data-plan="back"]').click()
            expect(gap).to_have_value("0.65")
            panel.locator('[data-pro="review"]').click()
            expect(panel.locator('[data-pro="checkout"]')).to_be_visible()
            assert not updates
        panel.locator('[data-pro="replay"]').click()
        expect(dialog).to_be_visible()
        expect(paper.locator("#chart svg").first).to_be_visible()
        assert paper_requests == [PRO], paper_requests
        assert set(iframe.get_attribute("sandbox").split()) == {"allow-scripts", "allow-downloads"}
        source = iframe.get_attribute("srcdoc")
        assert hashlib.sha256(source.encode()).hexdigest() == ORIGINAL
        assert SESSION not in source and "TEST-7" not in source
        bounds = iframe.bounding_box()
        assert bounds and bounds["x"] >= -1 and bounds["x"] + bounds["width"] <= width + 1
        for selector in ("#plan", "#try", "#next"):
            paper.locator(selector).click()
        confirm = paper.locator("#confirm")
        expect(confirm).to_be_disabled()
        paper.locator("#move").check()
        expect(confirm).to_be_disabled()
        paper.locator("#exit").check()
        expect(confirm).to_be_enabled()
        confirm.click()
        expect(paper.locator("#mode")).to_contain_text("Paper Pro")
        paper.locator("#kill").click()
        expect(paper.locator("#mode")).to_contain_text("Paused")

        page.locator("#guardianProBack").click()
        expect(dialog).to_be_hidden()
        expect(iframe).to_have_count(0)
        expect(home).to_be_visible()
        launch.click()
        if founder:
            panel.locator('[data-pro="edit"]').click()
        panel.locator('[data-pro="replay"]').click()
        expect(paper.locator("#mode")).to_contain_text("Pro example")
        # Trigger the browser's own storage event from a second same-origin tab.
        sibling = context.new_page()
        sibling.goto(SITE + "/session-transition")
        sibling.evaluate("(key) => localStorage.removeItem(key)", TOKEN)
        sibling.close()
        expect(dialog).to_be_hidden()
        expect(iframe).to_have_count(0)
        expect(page.locator("#dialogTitle")).to_have_text("Sign in with Telegram")
        expect(page.locator("#shell[inert]")).to_have_count(1)
        expect(page.locator("#dialog [data-close]")).to_have_count(0)
        expect(page.locator("#telegramWidget iframe")).to_be_visible()
        expect(page.locator("#entryNotice")).to_be_empty()
        expect(page.locator("[data-sign-in]")).to_be_hidden()
        card = page.locator(".portalCard").bounding_box()
        assert abs(card["x"] + card["width"]/2 - width/2) < 2
        assert card["y"] > 0 and card["y"] + card["height"] < page.viewport_size["height"]
        expect(launch).to_have_count(0)
        if not founder:
            reads.clear()
            page.goto(SITE + "/")
            page.get_by_role("link", name="Open TaliTrade").first.click()
            expect(page).to_have_url(SITE + "/app")
            expect(page.locator("#telegramWidget iframe")).to_be_visible()
            assert not reads and not logins
            page.frame_locator("#telegramWidget iframe").get_by_text("Sign in fixture").click()
            expect(home).to_be_visible()
            assert len(logins) == 1 and logins[0]["id"] == 900000002
            assert page.url == SITE + "/app"
            print("PASS strict CSP widget sign-in with one exchange and signed workspace")
            welcome = page.locator("#entryWelcome")
            expect(welcome).to_have_count(0)  # Reduced motion skips the timed scene.
            page.emulate_media(reduced_motion="no-preference")
            for empty in (False, True):
                page.goto(SITE + "/session-transition")
                page.evaluate("(key) => localStorage.removeItem(key)", TOKEN)
                page.goto(SITE + "/app")
                page.frame_locator("#telegramWidget iframe").get_by_text("Sign in fixture").click()
                expect(welcome).to_be_visible()
                expect(welcome.locator("h2")).to_have_text("Welcome, Fixture" if empty else "Welcome back, Fixture")
                assert welcome.evaluate("d=>d.scrollWidth<=d.clientWidth+1")
                if empty:
                    expect(page.locator("#linkWelcome h2")).to_have_text("Choose your firm")
                    welcome.get_by_role("button", name="Continue").click()
                    page.get_by_role("button", name="Set up later").click()
                    expect(page.locator("#main .welcome")).to_be_visible()
                else:
                    expect(welcome).to_have_count(0, timeout=4000)
                    expect(home).to_be_visible()
                page.reload()
                expect(page.locator("#main .welcome" if empty else "#main .sessionHome")).to_be_visible()
                expect(welcome).to_have_count(0)
                expect(page.locator("#connectAccountForm")).to_have_count(0)
            assert len(logins) == 3
            print("PASS welcome, automatic handoff, first account, skip, quiet reload")
            # A pre-granted member has no broker connection and no billing session.
            community_member = True
            empty = True
            if width == 390:
                page.emulate_media(reduced_motion="reduce")
            page.goto(SITE + "/session-transition")
            page.evaluate("(key) => localStorage.removeItem(key)", TOKEN)
            page.goto(SITE + "/app")
            page.frame_locator("#telegramWidget iframe").get_by_text("Sign in fixture").click()
            expect(page.locator("#entryWelcome.lifetime")).to_be_visible()
            expect(welcome.locator("h2")).to_have_text("You’ve unlocked lifetime Pro.")
            expect(welcome).to_contain_text("Thank you for believing in TaliTrade from the start.")
            expect(welcome).to_contain_text("No payment required.")
            expect(page.locator("#linkWelcome h2")).to_have_text("Choose your firm")
            assert welcome.evaluate("d=>d.scrollWidth<=d.clientWidth+1")
            assert not receipts
            with page.expect_response(lambda r: r.url.endswith("/guardian-pro/plan/welcome/seen")
                                      and r.request.method == "POST"):
                welcome.get_by_role("button", name="Continue").click()
            expect(welcome).to_have_count(0)
            page.get_by_role("button", name="Set up later").click()
            expect(page.locator("#main .welcome")).to_be_visible()
            with page.expect_response(lambda r: r.url.endswith("/guardian-pro/plan/status")
                                      and r.request.method == "GET"):
                page.reload()
            expect(page.locator("#main .welcome")).to_be_visible()
            expect(welcome).to_have_count(0)
            assert len(receipts) == 1 and len(member_reads) >= 2
            print("PASS lifetime Pro before linking, one dismissal, no checkout or repeat on reload")
        assert not errors, errors
    finally:
        context.close()


def main():
    assert ROUTES["/app"].name == "app.html"
    assert ROUTES["/founder-beta"].name == "founder-beta.html"
    assert ROUTES["/app"].read_bytes() == ROUTES["/founder-beta"].read_bytes()
    assert hashlib.sha256((DIST / PRO[1:]).read_bytes()).hexdigest() == ORIGINAL
    with sync_playwright() as pw:
        for engine in (pw.chromium, pw.webkit):
            browser = engine.launch(headless=True)
            try:
                for width in (390, 1280):
                    for founder in (False, True):
                        check(browser, width, founder)
                        print(f"PASS Guardian Pro {engine.name} width={width} founder={founder}")
            finally:
                browser.close()


if __name__ == "__main__":
    main()

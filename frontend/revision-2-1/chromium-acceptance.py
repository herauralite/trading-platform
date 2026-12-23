"""Actual replacement in Chromium, all requests intercepted; no production access."""
import json
import pathlib
import time
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent
SITE = "https://www.talitrade.com"
API = "https://api.talitrade.com"
SESSION = "chromium-fixture-session"
def stamp():
    return datetime.now(timezone.utc).isoformat()
def card(i):
    return dict(id=i, account_key=f"mtapi:{i}", masked_login=f"TEST-{i}", broker_name="Fixture", currency="USD", status="active")
def snapshot(i):
    t=stamp()
    fresh=dict(status="fresh",is_stale=False,last_success_at=t,last_error=None)
    return dict(connection=card(i),summary=dict(balance=10000*i,equity=10000*i,fetched_at=t),
      server_time=t,background_refresh=dict(enabled=True),
      freshness={k:fresh for k in ("summary","positions","pending_orders","closed_positions")},
      history=dict(coverage_status="complete_for_requested_range",closed_entry_count=0,period_stats=dict(net_profit=0)),
      positions=[],pending_orders=[],
      guardian_progress=dict(connection_id=i,currency="USD",server_time=t,
       daily_pnl=dict(day_end=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),status="verified",value=0),
       rows=[dict(id=k,status="within",measurable=True,stale=False,remaining=400,limit=500) for k in ("daily_loss","overall_drawdown")]))
def main():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,args=["--disable-background-networking","--disable-component-update","--disable-sync","--no-first-run"])
        context=browser.new_context(viewport={"width":1280,"height":900},service_workers="block")
        state={"offline":False,"expired":False,"snapshots":0,"founder":False,"account_reads":0}
        errors=[]
        def handle(route):
            req=route.request
            url=req.url.split("?")[0]
            if url.startswith(SITE+"/"):
                path=url[len(SITE):]
                if path=="/session-transition":
                    return route.fulfill(status=200,content_type="text/html",body="<!doctype html><title>Transition</title>")
                if path in ("/founder-beta","/founder-beta/"):
                    return route.fulfill(status=200,content_type="text/html",body=(ROOT.parent/"dist"/"founder-beta.html").read_text())
                if path in ("/app","/app/accounts","/app/connections"):
                    html=(ROOT.parent/"dist"/"app.html").read_text()
                    return route.fulfill(status=200,content_type="text/html",body=html)
                if path in tuple("/revision-2-1/"+n for n in ("workspace-data.js","protection.js","membership.js","visual-data.js","review-data.js","entry-data.js")):
                    return route.fulfill(status=200,content_type="application/javascript",body=(ROOT.parent/"dist"/"revision-2-1"/path.rsplit("/",1)[-1]).read_text())
                return route.fulfill(status=404,body="")
            if not url.startswith(API+"/"):
                return route.abort()
            path=url[len(API):]
            if state["offline"]:
                return route.abort("internetdisconnected")
            headers={"access-control-allow-origin":SITE,"access-control-allow-headers":"authorization,content-type","access-control-allow-methods":"GET,PUT,POST,OPTIONS","cache-control":"no-store"}
            def reply(body,status=200):
                return route.fulfill(status=status,headers=headers,content_type="application/json",body=json.dumps(body))
            if req.method=="OPTIONS":
                return reply({})
            if req.headers.get("authorization")!="Bearer "+SESSION or state["expired"]:
                return reply({},401)
            if path=="/discipline/founder-access":
                return reply({"allowed":True}) if state["founder"] else reply({},404)
            if path=="/auth/me":
                state["account_reads"]+=1
                return reply({"user":{"telegram_user_id":"900000001","first_name":"Fixture"},"accounts":[]})
            if path=="/connectors/matchtrader-api/connections":
                return reply({"connections":[{"card":card(i)} for i in (7,8)],"service":{"accepting_connections":False}})
            if path.endswith("/snapshot"):
                if state.get("delayed_id")==int(path.split("/")[-2]):
                    return reply({},503)
                state["snapshots"]+=1
                return reply(snapshot(int(path.split("/")[-2])))
            if path.endswith("/trades"):
                return reply({"has_more":False,"trades":[]})
            if path=="/account-setup/profiles":
                return reply({"profiles":[]})
            if path=="/extension/news":
                return reply({"available":False})
            return reply({},404)
        context.route("**/*",handle)
        context.add_init_script("if(location.origin==='https://www.talitrade.com'&&!sessionStorage.getItem('qa-initialized')){localStorage.setItem('tali_session_token_v1','chromium-fixture-session');sessionStorage.setItem('qa-initialized','1')}")
        page=context.new_page()
        page.on("pageerror",lambda e: errors.append(str(e)))
        cdp=context.new_cdp_session(page)
        def evaluate(expression):
            result=cdp.send("Runtime.evaluate",{"expression":expression,"returnByValue":True,"awaitPromise":True,"allowUnsafeEvalBlockedByCSP":False})
            if "exceptionDetails" in result:
                raise AssertionError(result["exceptionDetails"].get("text","Evaluation failed"))
            return result["result"].get("value")
        def wait(expression,timeout=30000):
            end=time.monotonic()+timeout/1000
            while time.monotonic()<end:
                if evaluate(expression): return
                page.wait_for_timeout(100)
            raise AssertionError("Timed out: "+expression)
        page.goto(SITE+"/app")
        assert not evaluate("(()=>{try{eval('1');return true}catch(e){return false}})()"), "Production CSP must still forbid eval"
        wait("workspaceAccepted && accounts.length===2 && accounts.every(a=>a.freshness==='fresh')")
        for width,height in ((1280,900),(820,1180),(390,844)):
            page.set_viewport_size({"width":width,"height":height})
            page.wait_for_timeout(150)
            assert evaluate("document.documentElement.scrollWidth <= innerWidth+2"),f"Horizontal overflow at {width}"
            assert page.locator("#main").is_visible()
        print("PASS actual Chromium desktop/tablet/mobile layout")
        page.set_viewport_size({"width":820,"height":1180})
        evaluate("select('mtapi:8','accounts')")
        wait("selected==='mtapi:8' && current().balance===80000")
        evaluate("window.__qaNavigationMarker=1")
        # Only the other login loses its snapshot. Keep the menu open across
        # recovery and wait for the normal poll without sending an online event.
        wait("!workspaceBusy")
        page.locator('#main [data-wallet="mtapi:7"]').first.click()
        menu=page.locator("#dialog .walletContext")
        assert "Synced" in menu.inner_text()
        action=page.locator('#dialog [data-guardian="mtapi:7"]')
        action.focus()
        state["delayed_id"]=7
        evaluate("refreshWorkspace()")
        assert "Delayed" in menu.inner_text() and "Synced" not in menu.inner_text()
        assert evaluate("selected==='mtapi:8' && current().freshness==='fresh' && current().balance===80000")
        state["delayed_id"]=None
        wait("document.querySelector('#dialog .walletContext')?.textContent.includes('Synced')",timeout=20000)
        assert evaluate("document.activeElement?.dataset.guardian==='mtapi:7' && window.__qaNavigationMarker===1")
        page.locator('#dialog [data-close]').click()
        print("PASS partial snapshot outage and silent recovery in the open account menu")
        state["offline"]=True
        wait("current()?.freshness==='delayed'",timeout=25000)
        for cid in (7, 8):
            evaluate(f"select('mtapi:{cid}','accounts')")
            assert evaluate(f"selected==='mtapi:{cid}' && current().balance==={cid*10000} && "
                            "current().freshness==='delayed' && current().positions===null && "
                            "current().rules.every(r=>r.status==='unknown')")
        start=time.monotonic()
        while time.monotonic()-start<30:
            assert evaluate("selected==='mtapi:8' && current().freshness!=='fresh' && current().balance===80000")
            page.wait_for_timeout(1000)
        state["offline"]=False
        evaluate("window.dispatchEvent(new Event('online'))")
        wait("current()?.freshness==='fresh' && current().balance===80000",timeout=20000)
        assert evaluate("window.__qaNavigationMarker===1 && selected==='mtapi:8'")
        assert evaluate("new Set(accounts.map(a=>a.id)).size===accounts.length")
        print("PASS 30-second intercepted outage, last-known values, recovery without reload, account isolation")
        state["expired"]=True
        evaluate("refreshWorkspace()")
        wait("!workspaceAccepted && accounts.length===0 && !localStorage.getItem('tali_session_token_v1')")
        assert page.locator("#dialogTitle").inner_text()=="Sign in with Telegram"
        assert not errors,errors
        print("PASS rejected session clears account data; no page errors")
        # Stop the previous /app tab's token watcher before restoring the fixture.
        # All reads after restoration must still wait for the founder access check.
        page.goto(SITE+"/session-transition")
        state["expired"]=False
        before=state["account_reads"]
        evaluate("localStorage.setItem('tali_session_token_v1','chromium-fixture-session')")
        page.goto(SITE+"/founder-beta")
        wait("document.getElementById('dialogTitle')?.textContent==='Founder access unavailable'")
        assert evaluate("accounts.length===0 && !workspaceAccepted")
        assert state["account_reads"]==before
        assert evaluate("localStorage.getItem('tali_session_token_v1')==='chromium-fixture-session'")
        state["founder"]=True
        evaluate("refreshWorkspace()")
        wait("workspaceAccepted && accounts.length===2 && !workspaceBusy")
        evaluate("select('mtapi:8','accounts')")
        wait("!workspaceBusy && current()?.balance===80000")
        reads=state["account_reads"]
        snapshots=state["snapshots"]
        state["offline"]=True
        evaluate("window.__qaNavigationMarker=2;refreshWorkspace()")
        assert evaluate("current()?.freshness==='delayed' && current().balance===80000")
        evaluate("window.dispatchEvent(new Event('offline'))")
        start=time.monotonic()
        while time.monotonic()-start<30:
            assert evaluate("selected==='mtapi:8' && current()?.freshness==='delayed' && current().balance===80000 && current().closed===null && current().rules.every(r=>r.status==='unknown')")
            page.wait_for_timeout(1000)
        assert state["account_reads"]==reads
        state["offline"]=False
        # Recover by polling, even when the browser emits no online event.
        wait("current()?.freshness==='fresh' && current().balance===80000 && !workspaceBusy",timeout=20000)
        assert state["snapshots"]>snapshots
        assert evaluate("window.__qaNavigationMarker===2 && selected==='mtapi:8' && new Set(accounts.map(a=>a.id)).size===2")
        print("PASS packaged founder outage, isolation and automatic recovery")
        state["founder"]=False
        evaluate("refreshWorkspace()")
        wait("!workspaceAccepted && accounts.length===0 && document.getElementById('dialogTitle')?.textContent==='Founder access unavailable'")
        assert evaluate("localStorage.getItem('tali_session_token_v1')==='chromium-fixture-session'")
        assert not errors,errors
        print("PASS built founder beta denies non-owner and clears revoked owner access")
        context.close()
        browser.close()
if __name__=="__main__":
    main()

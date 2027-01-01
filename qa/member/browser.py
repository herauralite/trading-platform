"""Ordinary signed-in member on the built workspace. All HTTP intercepted."""
import json
import pathlib
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path("frontend/dist")
SITE = "https://www.talitrade.com"
API = "https://api.talitrade.com"
SESSION = "chromium-fixture-session"
def stamp():
    return datetime.now(timezone.utc).isoformat()
def card(i):
    return dict(id=i, account_key=f"mtapi:{i}", masked_login=f"TEST-{i}", broker_name="FundingPips", currency="USD", status="active")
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

def run(browser,w,h):
        mobile=w<1200
        context=browser.new_context(viewport={"width":w,"height":h},service_workers="block",is_mobile=mobile,has_touch=mobile,reduced_motion="reduce",timezone_id="UTC")
        state={"snapshots":0,"expired":False,"account_reads":0}
        errors=[]
        def handle(route):
            req=route.request
            url=req.url.split("?")[0]
            if url.startswith(SITE+"/"):
                path=url[len(SITE):]
                if path=="/app":
                    return route.fulfill(status=200,content_type="text/html",body=(ROOT/"app.html").read_text())
                if path.startswith("/revision-2-1/") and path.endswith(".js"):
                    return route.fulfill(status=200,content_type="application/javascript",body=(ROOT/"revision-2-1"/path.split("/")[-1]).read_text())
                return route.fulfill(status=404,body="")
            if not url.startswith(API+"/"):
                return route.abort()
            path=url[len(API):]
            headers={"access-control-allow-origin":SITE,"access-control-allow-headers":"authorization,content-type","access-control-allow-methods":"GET,PUT,POST,OPTIONS","cache-control":"no-store"}
            def reply(body,status=200):
                return route.fulfill(status=status,headers=headers,content_type="application/json",body=json.dumps(body))
            if req.method=="OPTIONS":
                return reply({})
            if req.headers.get("authorization")!="Bearer "+SESSION or state["expired"]:
                return reply({},401)
            if path=="/discipline/founder-access":
                return reply({},404)
            if path=="/auth/me":
                state["account_reads"]+=1
                return reply({"user":{"telegram_user_id":"900000001","first_name":"Fixture"},"accounts":[]})
            if path=="/connectors/matchtrader-api/connections":
                return reply({"connections":[{"card":card(i)} for i in (7,8)],"service":{"accepting_connections":True}})
            if req.method!='GET':
                errors.append(path)
                return reply({},403)
            if path.endswith("/snapshot"):
                state["snapshots"]+=1
                return reply(snapshot(int(path.split("/")[-2])))
            if path.endswith("/trades"):
                return reply({"has_more":False,"trades":[]})
            if path.startswith("/account-setup/connections/"):
                i=int(path.split('/')[-1])
                return reply(dict(connection_id=i,version=0,profile=None,
                    program_access=state.get("grant",False),
                    detected={"currency":"USD","masked_login":card(i)["masked_login"],"broker":"FundingPips"}))
            if path=="/account-setup/profiles":
                return reply({"profiles":[]})
            if path=="/extension/news":
                return reply({"available":False})
            return reply({},404)
        context.route("**/*",handle)
        context.add_init_script("if(location.origin==='https://www.talitrade.com'&&!sessionStorage.getItem('qa-initialized')){localStorage.setItem('tali_session_token_v1','chromium-fixture-session');sessionStorage.setItem('qa-initialized','1')}")
        p=context.new_page()
        p.on("pageerror",lambda e: errors.append(str(e)))
        p.set_default_timeout(6500)
        def click(sel):
            el=p.locator(sel+':visible').first
            el.tap() if mobile else el.click()
        def until(expression,arg=None):
            for _ in range(90):
                if p.evaluate(expression,arg):
                    return
                p.wait_for_timeout(100)
            raise AssertionError((expression,p.locator("body").inner_text()[:260]))
        def ready():
            until("workspaceAccepted && !workspaceBusy && accounts.length===2 && !ownerAccess")
        def check(name):
            p.wait_for_timeout(300)
            assert p.locator('#main').inner_text().strip(),name
            assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1"),name
            print(w,name,p.locator('#main').inner_text()[:70],flush=True)
        try:
            p.goto(SITE+'/app')
            ready()
            check("Home")
            click('[data-page="accounts"]')
            for grant in (False,True,False):
                state["grant"]=grant
                click('[data-profile-id="mtapi:7"]')
                p.wait_for_selector('#linkRules')
                assert p.is_visible('#linkRules [data-firm="fundingpips"]')==grant
                assert not p.evaluate("ownerAccess")
                assert not p.locator('[data-page=discipline]:visible').count()
                print(w,"preset visibility",grant,flush=True)
                click('#dialog [data-close]')
            click('[data-page="home"]')
            assert not p.locator('[data-page=discipline]:visible').count()
            for name in ['accounts','trade','learn','home']:
                click('[data-page="'+name+'"]')
                until("expected=>page===expected",arg=name)
                check(name)
            click('[data-open=switch]')
            new=p.locator('[data-select][aria-pressed=false]:visible').first
            key=new.get_attribute('data-select')
            new.tap() if mobile else new.click()
            ready()
            assert p.evaluate("current().id")==key
            assert p.evaluate("current().balance")==10000*int(key.split(':')[-1])
            check("switch")
            click('[data-page=guardian]')
            until("page==='guardian'")
            check("Risk Center")
            until("current().freshness==='fresh'")
            generation=state["snapshots"]
            context.set_offline(True)
            until("current().freshness==='delayed'")
            context.set_offline(False)
            ready()
            until("current().freshness==='fresh'")
            assert state["snapshots"]>generation and p.evaluate("current().id")==key
            click('[data-open=profile]')
            click('[data-sign-out]')
            until("!workspaceAccepted && accounts.length===0 && !storedToken()")
            assert "TEST-" not in p.locator('body').inner_text()
            assert not errors,errors
            print(w,"PASS ordinary member, switch, recovery, sign-out")
        except Exception:
            print(p.locator('body').inner_text()[:290],flush=True)
            raise
        finally:
            print(w,"errors",errors,"state",state,flush=True)
            context.close()

if __name__=="__main__":
    import traceback
    failures=0
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",args=["--host-resolver-rules=MAP * ~NOTFOUND","--disable-background-networking"])
        for w,h in [(1440,900),(390,844)]:
            try:
                run(browser,w,h)
            except Exception:
                failures+=1
                traceback.print_exc()
        browser.close()
    assert failures==0

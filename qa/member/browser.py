"""Ordinary signed-in member on the built workspace. All HTTP intercepted."""
import asyncio
import os
import json
import httpx
from tests.test_discipline import _schema, _drop, _pg_url
import pathlib
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path("../frontend/dist")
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

def run(browser,w,h,uid,call):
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
            if path.startswith("/account-setup/connections/") or path.startswith("/discipline/") or path=="/challenges/companion":
                if path=="/discipline/review-access" and state.pop("fail_review",False):
                    return reply({},503)
                result=call(req.method,req.url[len(API):],req.post_data)
                if result.status_code>=400 and not path.endswith("access"):
                    print(req.method,path,result.status_code,flush=True)
                return reply(result.json(),result.status_code)
            if path=="/auth/me":
                state["account_reads"]+=1
                return reply({"user":{"telegram_user_id":uid,"first_name":"Fixture"},"accounts":[]})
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
            def check_program(granted):
                os.environ["TALITRADE_ACCOUNT_PROGRAM_USER_IDS"]=uid if granted else ""
                click('[data-page=accounts]')
                until("page==='accounts'")
                click('[data-profile-id="mtapi:7"]')
                until("!!document.querySelector('#linkRules #quickRules')")
                assert p.locator('#quickRules [data-firm="fundingpips"]').is_visible() == granted
                assert p.evaluate("!ownerAccess && !privateEntry")
                print(w,"program picker",granted,flush=True)
                p.keyboard.press("Escape")
                until("document.querySelector('#overlay').hidden")
            check_program(False)
            check_program(True)
            os.environ['TALITRADE_REVIEW_USER_IDS']=uid
            p.reload()
            ready()
            until("reviewAccess && routineState && !ownerAccess")
            check_program(True)
            check_program(False)
            assert p.evaluate("reviewAccess && !ownerAccess")
            click('[data-page=discipline]')
            until("page==='discipline' && !!lessonState")
            check("Review")
            assert p.evaluate("reviewAccess && !ownerAccess && !privateEntry")
            assert call("GET","/discipline/founder-access",None).status_code==404
            assert p.locator('#journal').is_visible()
            assert p.evaluate("!routineState.reflect && !routineState.prepare")
            def save(kind, choices):
                click('.steps [data-step="'+kind+'"]')
                for field,value in choices:
                    click('#routine-'+kind+' label:has(input[name="'+field+'"][value="'+value+'"])')
                if kind == "reflect":
                    until("Object.keys(routineDrafts).length>0")
                    state["fail_review"]=True
                    p.evaluate("refreshWorkspace()")
                    until("!workspaceBusy && !reviewBusy")
                    assert "fail_review" not in state
                    assert p.evaluate("reviewAccess && !ownerAccess && page==='discipline' && Object.keys(routineDrafts).length>0")
                    assert p.locator('#routine-reflect input[name=lesson]:checked').input_value()=='Check limits first'
                    print(w,"PASS transient Review failure preserved draft",flush=True)
                click('#routine-'+kind+' button[type=submit]')
                until('k=>!reviewBusy && !!routineState?.activities[k]',kind)
                print(w,kind,"saved",flush=True)
            save("prepare",[("intention","Entry count")])
            save("plan",[("dayType","rest")])
            save("learn",[("answer","0")])
            save("reflect",[("followed","Yes"),("lesson","Check limits first")])
            p.reload()
            ready()
            until("routineState?.reflect?.data?.lesson==='Check limits first'")
            assert p.evaluate("routineState.status==='complete' && routineState.day_type==='rest'")
            click('[data-page=discipline]')
            click('#journal [data-step=reflect]')
            until("!!document.querySelector('#routine-reflect input[name=lesson]:checked')")
            assert p.locator('#routine-reflect input[name=lesson]:checked').input_value()=='Check limits first'
            del os.environ['TALITRADE_REVIEW_USER_IDS']
            click('#routine-reflect button[type=submit]')
            until("!reviewAccess && !routineState && page==='home'")
            assert not p.locator('#journal').count()
            assert p.evaluate("!Object.keys(routineDrafts).length && !ownerAccess && workspaceAccepted")
            print(w,"PASS journal persistence and same-session removal",flush=True)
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


def test_member_workspace(monkeypatch):
    from app.core import database
    from app.core.auth_session import create_session_token
    from app.main import app
    from app.services import discipline
    from app.services.account_setup import config, routes
    class Profile:
        async def read(self,cid,uid):
            if cid not in (7,8) or uid not in ("101","202","404"):
                raise routes.NotFound()
            return dict(connection_id=cid,version=0,profile=None,detected=dict(broker="FundingPips",currency="USD",masked_login=f"TEST-{cid}"))
    monkeypatch.setattr(routes,"get_store",Profile)
    monkeypatch.setattr(config,"enabled",lambda:True)
    monkeypatch.setenv("TALITRADE_ACCOUNT_PROGRAM_USER_IDS","")
    monkeypatch.setenv(discipline.ENV_FLAG,"303")
    monkeypatch.setenv("TALITRADE_REVIEW_USER_IDS","")

    async def scenario():
        loop=asyncio.get_running_loop()
        admin,db,schema=await _schema(_pg_url())
        async with db.begin() as conn:
            from sqlalchemy import text
            await conn.execute(text("INSERT INTO users VALUES ('404')"))
            await conn.execute(text("CREATE TABLE mtapi_closed_positions(connection_id int)"))
        monkeypatch.setattr(database,"engine",db)
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as http:
                def browser_test():
                    failures=0
                    import traceback
                    with sync_playwright() as pw:
                        browser=pw.chromium.launch(channel="chrome",args=["--host-resolver-rules=MAP * ~NOTFOUND","--disable-background-networking"])
                        for w,h,uid in [(1440,900,"101"),(820,1180,"202"),(390,844,"404")]:
                            headers={"Authorization":"Bearer "+create_session_token(uid),"Content-Type":"application/json"}
                            def call(method,path,body):
                                future=asyncio.run_coroutine_threadsafe(http.request(method,path,content=body,headers=headers),loop)
                                return future.result(12)
                            try:
                                run(browser,w,h,uid,call)
                            except Exception:
                                failures+=1
                                traceback.print_exc()
                            finally:
                                os.environ.pop("TALITRADE_REVIEW_USER_IDS",None)
                        browser.close()
                    assert failures==0
                await asyncio.to_thread(browser_test)
        finally:
            await _drop(admin,db,schema)
    asyncio.run(scenario())

def test_combined_grants(monkeypatch):
    from app.services import discipline
    from app.services.account_setup import routes, config
    from app.main import app
    from app.core.auth_session import create_session_token

    monkeypatch.setenv(discipline.ENV_FLAG, '303')
    monkeypatch.setattr(config, 'enabled', lambda: True)
    class Owned:
        async def read(self, cid, uid):
            if cid != int(uid):
                raise routes.NotFound()
            return dict(detected=dict(platform_host='fixture.invalid'))
    monkeypatch.setattr(routes, 'get_store', Owned)
    async def verify():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
            for programs, review in [('101,404','202,404'),('202','101'),('','')]:
                monkeypatch.setenv('TALITRADE_ACCOUNT_PROGRAM_USER_IDS', programs)
                monkeypatch.setenv('TALITRADE_REVIEW_USER_IDS', review)
                for uid in ['101','202','404','505']:
                    headers={'Authorization':'Bearer '+create_session_token(uid)}
                    async def get(path):
                        return await client.get(path,headers=headers)
                    assert (await get('/discipline/founder-access')).status_code == 404
                    assert (await get('/discipline/review-access')).status_code == (200 if uid in review.split(',') else 404)
                    path='/account-setup/connections/'
                    assert (await get(path+'303')).status_code == 404
                    r=await get(path+uid)
                    assert r.status_code == 200
                    assert 'platform_host' not in r.json()['detected']
                    assert r.json().get('program_access',False) is (uid in programs.split(','))
    asyncio.run(verify())

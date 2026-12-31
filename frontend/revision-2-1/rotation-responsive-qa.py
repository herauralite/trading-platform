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
       daily_pnl=dict(day_end=(fixed+timedelta(days=1)).isoformat(),status="verified",value=0),
       rows=[dict(id=k,status="within",measurable=True,stale=False,remaining=400,limit=500) for k in ("daily_loss","overall_drawdown")]))
import sys
import hashlib
base='47c8634735f9b13d6045d3c0930d6f193cd3d801'
# The isolated runner mounts a source tree without .git. Reverse the four
# additive hunks and the hidden selector, checking both exact GitHub copies.
raw=(ROOT/'index.html').read_bytes()
assert hashlib.sha256(raw).hexdigest()=='91666694a873e2c8f6cb6b500fb3813f7771b250de0abce6a2d2d0d10b4ec270'
lines=raw.decode().splitlines(keepends=True)
for first,count in [(5311,1),(5280,13),(5205,59),(5083,1)]:
    del lines[first-1:first-1+count]
original=''.join(lines).replace('#rotationCheck[hidden],','')
assert hashlib.sha256(original.encode()).hexdigest()=='030d2ade818bbf980dab0d92b1a53b0cf7b4b7a2d5e6e647ac68d54c80b5962d'
fixed=datetime(2026,12,30,16,0,tzinfo=timezone.utc)
def stamp():return fixed.isoformat()
images={}
def run(browser,w,h,version,case='normal'):
        mobile=w<1200
        context=browser.new_context(viewport={"width":w,"height":h},service_workers="block",is_mobile=mobile,has_touch=mobile,reduced_motion="reduce",timezone_id="UTC")
        state={"offline":False,"expired":False,"snapshots":0,"founder":False,"account_reads":0,"posts":0,"reads":0,"job":None,"status":"pending"}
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
                    html=original if version=='base.html' else (ROOT/version).read_text()
                    return route.fulfill(status=200,content_type="text/html",body=html)
                if path in tuple("/"+n for n in ("workspace-data.js","protection.js","membership.js","visual-data.js","review-data.js","entry-data.js")):
                    return route.fulfill(status=200,content_type="application/javascript",body=(ROOT/path.rsplit("/",1)[-1]).read_text())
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
                return reply({"connections":[{"card":card(i),"pending_rotation_id":state["job"] if i==7 and state["status"]=="pending" else None} for i in (7,8)],"service":{"accepting_connections":True,"async_rotation":True}})
            if path.endswith('/7/rotate') and req.method=='POST':
                state['posts']+=1
                state['job']=req.post_data_json['rotation_id']
                if case=='lost':return route.abort()
                return reply({},202)
            if '/rotations/' in path:
                state['reads']+=1
                if state.get('offlineStatus'):return route.abort()
                if case=='wrong' and state['reads']==1:return reply({'connection_id':8,'rotation_id':state['job'],'status':'succeeded','connection':{'id':8,'status':'active'}})
                return reply({'connection_id':7,'rotation_id':state['job'],'status':state['status'],'connection':{'id':7,'status':'paused' if case=='paused' else 'active'}})
            if req.method!='GET':errors.append(path)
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
        page=context.new_page()
        page.on("pageerror",lambda e: errors.append(str(e)))

        p=page
        p.set_default_timeout(4000)
        p.clock.set_fixed_time(fixed)
        def click(sel):
            el=p.locator(sel+':visible').first
            el.tap() if mobile else el.click()
        def shot(name):
            p.wait_for_timeout(400)
            geom=p.evaluate("""()=>{let d=document.querySelector('#dialog');return [document.documentElement.scrollWidth-innerWidth,d.scrollWidth-d.clientWidth,d.getBoundingClientRect().right-innerWidth]}""")
            if max(geom)>1:print('OVERFLOW',w,name,geom)
            if case=='normal':
                pic=p.screenshot(animations='disabled')
                digest=hashlib.sha256(pic).hexdigest()
                print('FRAME',version,w,name,digest[:12],geom,flush=True)
                if version=='base.html':images[name]=digest
                elif name in images:assert digest==images[name],name+' differs from #365'
                assert max(geom)<=1,geom
        try:
            p.goto(SITE+'/app')
            p.locator('[data-page="accounts"]:visible').first.wait_for()
            def enter():
                click('[data-open="add"]')
                click('[data-existing-accounts]')
                click('[data-existing-key="mtapi:7"]')
            if case=='normal':shot('home')
            click('[data-page="accounts"]')
            if case=='normal':shot('accounts')
            enter()
            p.wait_for_selector('#linkToken')
            shot('replace')
            if version=='base.html':return
            p.fill('#linkToken','x'*24)
            click('[name=confirmReplacement]')
            click('#connectAccountForm button[type=submit]')
            p.wait_for_selector('#rotationStatus')
            if case=='wrong':
                p.wait_for_selector('#rotationCheck')
                state['status']='succeeded'
                click('#rotationCheck')
            else:
                p.get_by_text('Verification is still running.',exact=False).wait_for()
                assert not p.is_visible('#rotationCheck')
                shot('waiting')
                if case=='resume':
                    click('#dialog [data-close]')
                    enter()
                    p.wait_for_selector('#rotationStatus')
                if case=='offline':
                    state['offlineStatus']=True
                    p.get_by_text('Waiting for an update',exact=False).wait_for()
                    state['offlineStatus']=False
                state['status']=case if case in ['deferred','cancelled','failed'] else 'succeeded'
            p.locator('#dialogTitle').filter(has_text='API key replaced' if state['status']=='succeeded' else 'Key not replaced').wait_for(timeout=8000)
            shot('final')
            assert ('API key replaced'==p.inner_text('#dialogTitle'))==(state['status']=='succeeded')
            assert state['posts']==1 and state['reads']>=2 and not errors
            assert not p.evaluate("JSON.stringify([sessionStorage,localStorage,document.body.innerHTML]).includes('x'.repeat(24))")
            if case=='paused':assert 'remains paused' in p.inner_text('#dialog')
            print('PASS',w,h,case,state['reads'],flush=True)
        except Exception as e:
            print('FAIL',w,case,str(e)[:350],errors,p.inner_text('body')[-450:],flush=True)
            print('SYNTHETIC STATE',state,flush=True)
            raise
        finally:context.close()
with sync_playwright() as pw:
 failures=[]
 for engine in [pw.chromium,pw.webkit]:
    b=engine.launch()
    for w,h in [(1440,900),(820,1180),(390,844),(320,700)]:
        images.clear()
        print('DEVICE',engine.name,w,h,flush=True)
        for ver in ['base.html','index.html']:
            try:run(b,w,h,ver)
            except Exception as e:failures.append((engine.name,w,ver,str(e)[:140]))
    for case in ['lost','resume','wrong','paused','offline','deferred','cancelled','failed']:
        try:run(b,390,844,'index.html',case)
        except Exception as e:failures.append((engine.name,case,str(e)[:140]))
    b.close()
 assert not failures,failures

"""Run only on a disposable CI database. Synthetic accounts and intercepted browser."""
import asyncio
import os, time, uuid
from app.services.matchtrader_api import routes
from pathlib import Path
import pytest
from playwright.async_api import async_playwright, Error
from tests.test_matchtrader_api_db import ctx, auth, ALICE, BOB, P, run_db, pytestmark
from tests.test_key_handoff import held, limited, monitored, stored, NEW, TOKEN_A
from tests.mt_fakes import TOKEN_B

ROOT = Path(__file__).resolve().parents[2] / 'frontend' / 'revision-2-1'
SITE = 'https://www.talitrade.com'
API = 'https://api.talitrade.com'

@pytest.mark.parametrize('case', ['success','wrong','late','lost','resume','pause','paused_ui'])
def test_combined(held, monkeypatch, case):
    assert os.environ['TALITRADE_TEST_DATABASE_URL'].endswith('/talitrade_test')
    monkeypatch.setenv('TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED','false')
    monkeypatch.delenv('TALITRADE_GUARDIAN_PRO_EXECUTION_ACCOUNTS',raising=False)
    c = held
    async def scenario():
        cid = await monitored(c,monkeypatch)
        if case=='paused_ui':
            assert (await c.http.post(P+f'/{cid}/pause',headers=auth(ALICE))).status_code==200
        if case in ('late','resume','pause'):
            real=routes._replace
            async def delayed(*args,**kwargs):
                await asyncio.sleep(32 if case=='late' else 5)
                return await real(*args,**kwargs)
            monkeypatch.setattr(routes,'_replace',delayed)
        target = P+f'/{cid}/rotate'
        access = auth(ALICE)
        directory = (await c.http.get(P+'?view=cards',headers=access)).json()
        assert directory['service'].get('async_rotation') is True
        assert directory['connections'][0]['card']['status']==('paused' if case=='paused_ui' else 'active')
        status_url=P+f'/{cid}/rotations/00000000-0000-4000-8000-000000000000'
        assert (await c.http.get(status_url,headers=access)).status_code==404
        assert (await c.http.post(target,headers=auth(BOB),json={'token':NEW})).status_code==404
        assert await stored(c,cid)==('paused' if case=='paused_ui' else 'active',TOKEN_A)
        print('CONTRACT async supported, unknown id 404, other owner refused',flush=True)
        jobs=[]
        posts=[]
        errors=[]
        done=asyncio.Event()
        async with async_playwright() as pw:
            mobile=case!='success'
            b=await (pw.webkit if mobile else pw.chromium).launch()
            page=await b.new_page(viewport={'width':390 if mobile else 1440,'height':844 if mobile else 900},
                                  is_mobile=mobile,has_touch=mobile,service_workers='block',reduced_motion='reduce')
            page.set_default_timeout(8000)
            page.on('pageerror',lambda e:errors.append(type(e).__name__))
            headers={'access-control-allow-origin':SITE,'access-control-allow-headers':'authorization,content-type','access-control-allow-methods':'GET,POST,OPTIONS','cache-control':'no-store'}
            async def handle(r):
                req=r.request
                if req.url==SITE+'/app':
                    return await r.fulfill(path=ROOT/'index.html')
                if req.url.startswith(SITE+'/'):
                    for js in ROOT.glob('*.js'):
                        if req.url==SITE+'/'+js.name:return await r.fulfill(path=js)
                if not req.url.startswith(API+'/'):return await r.abort()
                path=req.url[len(API):]
                if req.method=='OPTIONS':return await r.fulfill(headers=headers,json={})
                if req.headers.get('authorization')!=access['Authorization']:
                    return await r.fulfill(headers=headers,json={},status=401)
                if (req.method=='GET' and (path.split('?')[0] in (P,P+f'/{cid}/snapshot') or path.startswith(P+f'/{cid}/rotations/'))) or (req.method=='POST' and path==target):
                    start=time.monotonic()
                    res=await c.http.request(req.method,path,headers={'Authorization':req.headers['authorization'],'Content-Type':'application/json'},content=req.post_data)
                    if req.method=='POST':
                        posts.append(res.status_code)
                        jobs.append(req.post_data_json['rotation_id'])
                        print('ACK',case,res.status_code,round(time.monotonic()-start,3),flush=True)
                        if time.monotonic()-start>5:errors.append('slow acknowledgment')
                        done.set()
                        if case=='lost':return await r.abort()
                    try:return await r.fulfill(headers=headers,status=res.status_code,body=res.content,content_type='application/json')
                    except Error:
                        if case!='late':raise
                        return
                if req.method!='GET':errors.append('unexpected write')
                if path=='/auth/me':return await r.fulfill(headers=headers,json={'user':{'telegram_user_id':ALICE,'first_name':'QA'},'accounts':[]})
                if path.startswith('/account-setup/profiles'):return await r.fulfill(headers=headers,json={'profiles':[]})
                if '/trades' in path:return await r.fulfill(headers=headers,json={'trades':[],'has_more':False})
                return await r.fulfill(headers=headers,json={},status=404)
            await page.context.route('**/*',handle)
            await page.add_init_script("localStorage.setItem('tali_session_token_v1','"+access['Authorization'][7:]+"')")
            await page.goto(SITE+'/app')
            async def click(selector):
                el=page.locator(selector+':visible').first
                if mobile:await el.tap()
                else:await el.click()
            await click('[data-page="accounts"]')
            await click('[data-open="add"]')
            if case=='paused_ui':
                await page.wait_for_selector('#linkToken')
                assert await page.locator('[data-existing-accounts]').count()==0
                print('PAUSED no replacement option in Add account',flush=True)
                job=str(uuid.uuid4())
                res=await c.http.post(target,headers=access,json={'rotation_id':job,'token':NEW})
                assert res.status_code==202
                for _ in range(60):
                    result=(await c.http.get(P+f'/{cid}/rotations/'+job,headers=access)).json()
                    if result['status']!='pending':break
                    await asyncio.sleep(0.2)
                assert result['status']=='succeeded' and result['connection']['status']=='paused'
                assert await stored(c,cid)==('paused',NEW)
                await b.close()
                return
            await click('[data-existing-accounts]')
            await click(f'[data-existing-key="mtapi:{cid}"]')
            await page.fill('#linkToken',TOKEN_B if case=='wrong' else NEW)
            await click('[name=confirmReplacement]')
            await click('#connectAccountForm button[type=submit]')
            await asyncio.wait_for(done.wait(),8)
            status=P+f'/{cid}/rotations/'+jobs[0]
            assert (await c.http.get(status,headers=auth(BOB))).status_code==404
            if case in ('late','resume','pause'):
                await page.wait_for_selector('#rotationStatus')
                assert await stored(c,cid)==('active',TOKEN_A)
                assert (await c.http.post(target,headers=access,json={'token':NEW,'rotation_id':jobs[0]})).status_code==202
                assert (await c.http.post(target,headers=access,json={'token':NEW,'rotation_id':str(uuid.uuid4())})).status_code==423
                if case=='resume':
                    await click('#dialog [data-close]')
                    await click('[data-open="add"]')
                    await click('[data-existing-accounts]')
                    await click(f'[data-existing-key="mtapi:{cid}"]')
                    await page.wait_for_selector('#rotationStatus')
                if case=='pause':
                    assert (await c.http.post(P+f'/{cid}/pause',headers=access)).status_code==200
            success=case not in ('pause','wrong')
            expected='API key replaced' if success else 'Key not replaced'
            await page.locator('#dialog').filter(has_text=expected).wait_for(timeout=49000)
            assert posts==[202],posts
            result=await c.http.get(status,headers=access)
            assert result.json()['status']==({'pause':'cancelled','wrong':'failed'}.get(case,'succeeded'))
            assert NEW not in result.text and TOKEN_A not in result.text
            assert await stored(c,cid)==('paused' if case=='pause' else 'active',NEW if success else TOKEN_A)
            assert not errors,errors
            assert all(method=='GET' for method,*_ in c.broker.requests)
            print('COMBINED',case,expected,posts,result.json()['status'],flush=True)
            await b.close()
    run_db(c,scenario)

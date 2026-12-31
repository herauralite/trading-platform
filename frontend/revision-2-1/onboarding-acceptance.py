"""Exercise the packaged founder flow with intercepted requests and synthetic identities only."""
import json, pathlib
from datetime import datetime,timezone,timedelta
from playwright.sync_api import sync_playwright
ROOT=pathlib.Path(__file__).resolve().parent.parent/'dist'
site='https://www.talitrade.com'
import subprocess,sys
subprocess.run([sys.executable,str(pathlib.Path(__file__).with_name("rotation-responsive-qa.py"))],check=True)
with sync_playwright() as pw:
 for engine in [pw.chromium,pw.webkit]:
  browser=engine.launch()
  for width,height in [(1280,850),(820,1024),(390,844),(320,700)]:
   motion='reduce' if width<=390 else 'no-preference'
   p=browser.new_page(viewport={'width':width,'height':height},service_workers='block',reduced_motion=motion)
   p.set_default_timeout(6500)
   state={'status':'needs_reauth'}
   errors=[]
   p.on('pageerror',lambda e:errors.append(str(e)))
   # Account, review and paper status reads can finish independently.
   pending=set()
   p.on('request',lambda req:pending.add(req) if req.url.startswith('https://api.talitrade.com/') else None)
   p.on('requestfinished',lambda req:pending.discard(req))
   p.on('requestfailed',lambda req:pending.discard(req))
   def route(r):
    req=r.request
    url=req.url.split('?')[0]
    if url.startswith(site+'/'):
     path=url[len(site)+1:]
     f=ROOT/('founder-beta.html' if path=='founder-beta' else path)
     if not f.is_file():return r.abort()
     return r.fulfill(path=f)
    if not url.startswith('https://api.talitrade.com/'):return r.abort()
    path=url.split('.com')[1]
    def res(data,code=200):
     return r.fulfill(json=data,status=code,headers={'access-control-allow-origin':site,'access-control-allow-methods':'GET, POST, PUT, DELETE, OPTIONS','access-control-allow-headers':'authorization,content-type'})
    if req.method=='OPTIONS':return res({})
    if path=='/auth/me/avatar':
     assert req.headers.get('authorization')=='Bearer synthetic-session'
     return res({'jpeg':'/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAEAAQDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAb/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFQEBAQAAAAAAAAAAAAAAAAAABgf/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIRAxEAPwCLAGVxf//Z'})
    if path=='/discipline/founder-access':return res({'allowed':True})
    now=datetime.now(timezone.utc)
    if path.endswith('/7/snapshot'):
     fresh=dict(status='fresh',is_stale=False,last_success_at=now.isoformat())
     return res(dict(connection=dict(id=7,account_key='mtapi:7',currency='USD',status='active'),
       summary=dict(balance=50000,equity=50000,fetched_at=now.isoformat()),
       positions=[],freshness=dict(summary=fresh,positions=fresh,closed_positions=fresh),
       history=dict(coverage_status='complete_for_requested_range',closed_entry_count=6,period_stats=dict(net_profit=85))))
    if path.endswith('/7/trades'):
     return res(dict(has_more=False,trades=[dict(entry_key=f'mtapi:7:{i}',symbol='EURUSD',net_profit=pnl,
       position_id=str(i+1),volume='0.2',side='BUY',
       open_time=(now-timedelta(minutes=i+1,seconds=20)).isoformat().replace('+00:00','Z'),
       close_time=(now-timedelta(minutes=i+1)).isoformat().replace('+00:00','Z')) for i,pnl in enumerate([20,5,-5,-5,-30,100])]))
    if path=='/discipline/today':return res(dict(enabled=True,date='2026-12-17',activities={},consistency=dict(history=[
     dict(date=(datetime(2026,12,17)-timedelta(days=i)).date().isoformat(),state='today' if not i else 'partial',status='partial') for i in reversed(range(30))])))
    if path=='/auth/me':return res({'user':{'telegram_user_id':'900000001','first_name':'Test'},'accounts':[]})
    if req.method=='DELETE':
     assert path=='/connectors/matchtrader-api/connections/8' and state.get('added')
     state['deletes']=state.get('deletes',0)+1
     if state['deletes']==1:return res({},503)
     state['added']=False
     return res({'ok':True})
    if path=='/account-setup/connections/8':
     if req.method=='PUT':
      payload=req.post_data_json
      assert payload['base_version']==0 and payload['profile']['type']=='trial'
      assert 'firmRules' not in payload['profile']
      state['trial']=payload['profile']
     return res(dict(version=int('trial' in state),profile=state.get('trial'),connection_id=8,
                     detected=dict(broker='E8 Markets',currency='USD',masked_login='…5678')))
    if path=='/connectors/matchtrader-api/connections':
     second=dict(id=8,account_key='mtapi:8',masked_login='…5678',broker_name='E8 Markets',currency='USD',status='active')
     if req.method=='POST':
      assert req.post_data_json=={'token':'second-synthetic-key-only'}
      state['added']=True
      return res(dict(ok=True,card=second))
     return res({'connections':[{'card':{'id':7,'account_key':'mtapi:7','masked_login':'…1234','broker_name':'Sample','currency':'USD','status':state['status']}}]+([dict(card=second)] if state.get('added') else []),'service':{'accepting_connections':True}})
    if path.endswith('/8/rotate') and req.method=='POST':
     assert state.get('added') and req.post_data_json=={'token':'synthetic-active-replacement'}
     state['rotations']=state.get('rotations',0)+1
     return res({'ok':True,'connection':{'id':8,'status':'active'}})
    if path.endswith('/7/rotate') and req.method=='POST':
     if not state.get('attempted'):
      state['attempted']=True
      return res({'detail':'different login'},409)
     state['status']='active'
     return res({'ok':True,'connection':{'id':7,'status':'active'}})
    if path=='/account-setup/connections/7':
     if req.method=='PUT':
      state['saved']=req.post_data_json['profile'];state['puts']=state.get('puts',0)+1
      return res({'version':1,'profile':state['saved']})
     return res({'version':0,'profile':None,'connection_id':7})
    if path=='/account-setup/profiles':
     return res({'profiles':[dict(connection_id=8,version=1,profile=state['trial'])] if state.get('trial') and state.get('added') else []})
    return res({},404)
   p.route('**/*',route)
   p.add_init_script("localStorage.setItem('tali_session_token_v1','synthetic-session')")
   p.goto(site+'/founder-beta')
   def check(step):
    p.locator('#dialogTitle').filter(has_text=step).wait_for()
    assert p.locator('#dialog').evaluate('d=>d.scrollWidth<=d.clientWidth+1'),(step,width)
   p.locator('.horizon [data-check-session]').wait_for()
   p.locator('button.profile-avatar img').wait_for(state='visible')
   p.click('button.profile-avatar')
   check('Your profile')
   p.locator('#dialog .profile-avatar img').wait_for(state='visible')
   p.click('#dialog .menurow[data-open=add]')
   p.locator('#connectAccountForm').wait_for()
   p.click('#dialog [data-close]')
   assert p.locator('.deskChoices [data-desk]').all_inner_texts()==['Performance','Trades','News','Routine','Portfolio']
   p.click('[data-desk=Routine]')
   p.locator('[data-date-read]').first.wait_for()
   assert p.locator('[data-date-read]').count()==(7 if width<760 else 30)
   p.locator('[data-page=learn]:visible').first.click()
   p.locator('.school').wait_for()
   assert p.locator('.station').count()==7
   assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width
   p.locator('.launch [data-study]').click()
   p.locator('.exercise').wait_for()
   p.click('[data-study=tip]')
   p.evaluate("renderSync()")
   assert p.locator('.playCard .coach').is_visible()
   p.click('[data-study=exit]')
   p.click('[data-study="chapter:1"]')
   p.locator('.launch [data-study]').click()
   p.locator('.exercise').wait_for()
   p.click('[data-study=exit]')
   p.locator('[data-page=accounts]:visible').first.click()
   p.locator('[data-open=add]').first.click()
   p.locator('#connectAccountForm [data-firm-guide=e8]').wait_for()
   assert p.locator('[data-firm-guide]').count()==5
   assert p.locator('[data-firm-guide]').all_text_contents()==['FundingPips','E8 Markets','Pipster','FundedNext','Another firm']
   assert not p.locator('.firmAdvice').is_visible()
   assert p.locator('#linkWelcome .wizardText h2').inner_text()=='Choose your firm'
   assert p.locator('#linkWelcome').evaluate('e=>e.clientWidth>=0.95*e.closest("form").clientWidth')
   assert p.locator('#dialog').evaluate('e=>e.scrollWidth<=e.clientWidth+1')
   p.click('[data-firm-guide=e8]')
   p.fill('[name=token]','second-synthetic-key-only')
   p.click('#connectAccountForm [type=submit]');check('Where')
   assert '…5678' in p.inner_text('#ticket') and state['status']=='needs_reauth'
   assert 'second-synthetic-key-only' not in p.content()
   p.click('[data-e8-trial]');check('E8 free trial')
   p.click('[data-trial-size="100000"]')
   if p.locator('#trialEdit').is_visible():
    for k,v in dict(target='6',daily='4',overall='6').items():p.fill('[name='+k+']',v)
   p.check('[name=agree]')
   p.click('#linkRules [type=submit]');p.locator('#linkRules').wait_for(state='detached')
   assert state['trial']['trial']==dict(target='6',daily='4',overall='6')
   # Let the post-save read complete before navigation. WebKit treats a
   # cancelled cross-origin preflight during reload as a page error.
   def check_trial_sync():
    # Use the same polling strategy as the history recovery check. The
    # workspace's CSP intentionally prohibits JS string evaluation.
    for _ in range(100):
     if p.evaluate("typeof workspaceAccepted!=='undefined' && workspaceAccepted && !workspaceBusy && accounts.some(a=>a.id==='mtapi:8' && a.type==='Free trial')"):
      break
     p.wait_for_timeout(50)
    else:
     raise AssertionError('Trial profile was not loaded')
    # The workspace flag does not cover background reads. Require a quiet
    # interval before reloading so WebKit can complete the intercepted preflight.
    quiet=0
    for _ in range(100):
     p.wait_for_timeout(50)
     quiet=0 if pending else quiet+1
     if quiet>=2:break
    else:
     raise AssertionError('Background account reads did not settle')
    assert not errors,errors
   check_trial_sync()
   p.reload()
   check_trial_sync()
   p.locator('[data-page=accounts]:visible').first.click()
   p.locator('[data-open=add]').first.click()
   p.click('[data-existing-accounts]');check('Use a linked account')
   assert p.locator('[data-existing-pro="mtapi:8"]').count()==1
   assert p.locator('[data-existing-pro="mtapi:7"]').count()==0
   p.click('[data-existing-key="mtapi:8"]')
   p.locator('[name=confirmReplacement]').wait_for()
   check('Replace API key')
   assert '…5678' in p.inner_text('#dialog') and '…1234' not in p.inner_text('#dialog')
   p.fill('#linkToken','synthetic-active-replacement')
   assert not p.locator('#connectAccountForm').evaluate('form=>form.checkValidity()')
   p.check('[name=confirmReplacement]')
   p.click('#connectAccountForm [type=submit]');check('API key replaced')
   assert state['rotations']==1 and 'synthetic-active-replacement' not in p.content()
   p.locator('#dialog [data-close]').first.click()
   p.locator('.walletCard [data-profile-id="mtapi:8"]').first.click();check('E8 free trial')
   assert 'your saved terms' in p.inner_text('#trialPreview').casefold()
   assert p.locator('#trialPreview .trialFigures strong').all_inner_texts()==['6%','4%','6%']
   assert '…5678' in p.inner_text('#ticket') and '…1234' not in p.inner_text('#ticket')
   p.click('[data-close]')
   actions=p.locator('.walletCard [data-wallet="mtapi:8"]').first
   remove=p.locator('#dialog [data-remove-login="mtapi:8"]')
   actions.click()
   p.locator('#dialog [data-manage="mtapi:8"]').click()
   remove.click()
   assert '…5678' in p.inner_text('#dialog') and 'history stays stored' in p.inner_text('#dialog')
   p.get_by_text('Cancel',exact=True).click()
   assert 'deletes' not in state
   actions.click()
   p.locator('#dialog [data-manage="mtapi:8"]').click()
   remove.click()
   p.click('[data-confirm-remove]')
   p.get_by_text('Removal not confirmed.',exact=False).wait_for()
   assert state['added']
   p.locator('#dialog [data-close]').first.click()
   actions.click()
   p.locator('#dialog [data-manage="mtapi:8"]').click()
   remove.click()
   p.click('[data-confirm-remove]')
   actions.wait_for(state='detached')
   assert state['deletes']==2 and not state['added']
   p.locator('[data-link-id="mtapi:7"]').first.click();check('Reconnect')
   p.fill('[name=token]','synthetic-test-input-only')
   p.click('#connectAccountForm [type=submit]')
   p.get_by_text('Account changed or key belongs to another login. Nothing changed.',exact=True).first.wait_for()
   assert state['status']=='needs_reauth' and not p.input_value('[name=token]')
   p.fill('[name=token]','synthetic-correct-replacement')
   p.click('#connectAccountForm [type=submit]');check('Where')
   assert '…1234' in p.inner_text('#ticket')
   assert p.locator('.verifiedCard').is_visible() and 'Verified by Match-Trader' in p.inner_text('.verifiedCard')
   anim=p.eval_on_selector('.verifiedCard','e=>getComputedStyle(e).animationName')
   assert (anim=='none')==(motion=='reduce'),(engine.name,width,motion,anim)
   p.click('[data-pick=stage][data-answer="1"]')
   p.click('[data-pick=count][data-answer="2"]')
   p.click('[data-size="50000"]')
   p.click('#linkRules [type=submit]');check('Set your')
   assert not p.locator('#advancedRules').evaluate('d=>d.open')  # measurement details are optional
   p.click('#advancedRules summary')
   for k,v in dict(target='8',daily='5',overall='10',reset='00:00',zone='America/New_York').items():p.fill('[name='+k+']',v)
   for k,v in dict(basis='starting',fromRef='sod_balance',mode='static',ref='equity').items():p.select_option('[name='+k+']',v)
   assert '$4,000.00' in p.inner_text('#ruleTotals')
   p.click('#linkRules [type=submit]');check('Review account')
   assert 'starting balance, counted from the opening balance at each reset, 00:00 America/New_York' in p.inner_text('.resetBasis')
   assert p.locator('#ruleSummary [data-edit-step]').count()==2
   p.click('#linkRules [type=submit]')
   p.get_by_text('Confirm that these limits',exact=False).wait_for()
   assert 'puts' not in state
   p.check('[name=confirmRules]')
   p.click('#linkRules [type=submit]');p.locator('#linkRules').wait_for(state='detached')
   assert state['puts']==1
   assert state['saved']['status']=='saved' and not errors,errors
   p.locator('[data-page=home]:visible').first.click()
   p.locator('.tracePad:visible').first.wait_for()
   # Let the post-save refresh finish before simulating expiry, then recover via a new read.
   for _ in range(100):
    if p.evaluate('!workspaceBusy'):break
    p.wait_for_timeout(50)
   assert p.evaluate('!workspaceBusy')
   p.evaluate('current().historyUntil=0; workspaceRetryAt=Date.now()+15000')
   p.locator('.refinedPerformance').wait_for(state='detached')
   assert p.evaluate('current().closed===null')
   p.evaluate('async()=>{workspaceRetryAt=0;await refreshWorkspace()}')
   p.locator('.tracePad:visible').first.wait_for()
   assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
   p.click('[data-scene-open]');check('Welcome scene')
   p.click('[data-phase="3"]');p.click('[data-land="arctic"]')
   p.locator('.horizon[data-scene=arctic][data-light="3"]>.skyArt').wait_for()
   p.locator('[data-page=accounts]:visible').first.click()
   options=p.locator('.walletCard [data-wallet="mtapi:7"]').first
   options.focus()
   p.keyboard.press('Enter')
   p.keyboard.press('Escape')
   assert options.evaluate('el=>el===document.activeElement')
   options.click()
   p.locator('#dialog [data-lens-id="mtapi:7"]').click()
   p.get_by_text('1 of 3 finished positive').wait_for()
   p.locator('.guardianReplay').wait_for()
   assert p.locator('.guardianReplay li').count()==3
   assert '40.0s after exit' in p.inner_text('.guardianReplay')
   assert 'No alerts sent' in p.inner_text('.guardianReplay')
   p.locator('[data-closepoint]').first.click()
   assert '5.00' in p.inner_text('#lensTrade')
   p.click('[data-period="7"]')
   p.fill('#lensAsk input','Compare my assets')
   p.press('#lensAsk input','Enter')
   p.locator('#tv-studio .tv-assets:visible').wait_for()
   p.fill('#lensAsk input','What is my win rate?')
   p.press('#lensAsk input','Enter')
   assert '50.0%' in p.inner_text('#tv-studio')
   assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
   p.click('[data-lens-note]')
   assert p.evaluate('document.activeElement.name')=='lesson'
   assert not errors,errors
   print(engine.name,width,'OK',flush=True)
   p.close()
  browser.close()

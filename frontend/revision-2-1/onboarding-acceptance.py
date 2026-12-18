"""Exercise the packaged founder flow with intercepted requests and synthetic identities only."""
import json, pathlib
from playwright.sync_api import sync_playwright
ROOT=pathlib.Path(__file__).resolve().parent.parent/'dist'
site='https://www.talitrade.com'
with sync_playwright() as pw:
 for engine in [pw.chromium,pw.webkit]:
  browser=engine.launch()
  for width,height in [(1280,850),(820,1024),(390,844),(320,700)]:
   p=browser.new_page(viewport={'width':width,'height':height},service_workers='block')
   p.set_default_timeout(3300)
   state={'status':'needs_reauth'}
   errors=[]
   p.on('pageerror',lambda e:errors.append(str(e)))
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
     return r.fulfill(json=data,status=code,headers={'access-control-allow-origin':site,'access-control-allow-methods':'GET, POST, PUT, OPTIONS','access-control-allow-headers':'authorization,content-type'})
    if req.method=='OPTIONS':return res({})
    if path=='/discipline/founder-access':return res({'allowed':True})
    if path=='/auth/me':return res({'user':{'telegram_user_id':'900000001','first_name':'Test'},'accounts':[]})
    if path=='/connectors/matchtrader-api/connections':
     return res({'connections':[{'card':{'id':7,'account_key':'mtapi:7','masked_login':'…1234','broker_name':'Sample','currency':'USD','status':state['status']}}],'service':{'accepting_connections':False}})
    if path.endswith('/7/rotate') and req.method=='POST':
     state['status']='active'
     return res({'ok':True,'connection':{'id':7,'status':'active'}})
    if path=='/account-setup/connections/7':
     if req.method=='PUT':
      state['saved']=req.post_data_json['profile']
      return res({'version':1,'profile':state['saved']})
     return res({'version':0,'profile':None,'connection_id':7})
    if path=='/account-setup/profiles':return res({'profiles':[]})
    return res({},404)
   p.route('**/*',route)
   p.add_init_script("localStorage.setItem('tali_session_token_v1','synthetic-session')")
   p.goto(site+'/founder-beta')
   def check(step):
    p.locator('#dialogTitle').filter(has_text=step).wait_for()
    assert p.locator('#dialog').evaluate('d=>d.scrollWidth<=d.clientWidth+1'),(step,width)
   p.locator('[data-link-id]').first.click();check('Reconnect')
   p.fill('[name=token]','synthetic-test-input-only')
   p.click('#connectAccountForm button');check('Where')
   p.select_option('[name=stage]','1');p.select_option('[name=count]','2');p.fill('[name=size]','50000')
   p.click('#linkRules [type=submit]');check('Set your')
   for k,v in dict(target='8',daily='5',overall='10',reset='00:00',zone='America/New_York').items():p.fill('[name='+k+']',v)
   for k,v in dict(basis='starting',fromRef='sod_balance',mode='static',ref='equity').items():p.select_option('[name='+k+']',v)
   p.click('#linkRules [type=submit]');check('Review account')
   p.click('#linkRules [type=submit]');p.locator('#linkRules').wait_for(state='detached')
   assert state['saved']['status']=='saved' and not errors,errors
   print(engine.name,width,'OK',flush=True)
   p.close()
  browser.close()

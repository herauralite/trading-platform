import test from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {JSDOM} from 'jsdom'

function fixture(){
  const dom=new JSDOM('<main><span data-pro-label></span></main><div id="dialog"></div>',{runScripts:'outside-only'})
  const {window:w}=dom, q=s=>w.document.querySelector(s)
  w.eval(readFileSync(new URL('protection.js',import.meta.url),'utf8'))
  const account={id:'mtapi:7',active:true,token:'synthetic',name:'Example'}
  const rules={breakeven:true,be_at:100,trail:true,trail_at:150,trail_gap:50,buffer:true,buffer_usd:100,profit:false,profit_usd:300,giveback_usd:100}
  const data={mode:'paper',revision:3,entitled:true,status:'off',rules,events:[],reason:'Off',expires_at:'2099-01-01T00:00:00Z'}
  const record={requests:[],account,rules,data,q,dom,plan:{mode:'sandbox',action:'portal'}}
  const pro=w.createProtection({context:()=>account,escape:x=>String(x??'').replaceAll('<','&lt;'),
    show:(_,html)=>q('#dialog').innerHTML=html,request:async (url,opts)=>{
      assert.equal(opts.token,'synthetic')
      assert.ok(opts.guard())
      record.requests.push([url,opts])
      if(url.endsWith('/plan/status'))return record.plan
      if(record.custom)return record.custom(url,opts)
      return data
    }})
  return {...record,pro,intercept:fn=>record.custom=fn}
}
const turn=()=>new Promise(done=>setTimeout(done,0))
test('restored account status loads, later account switches reject a pending status',async()=>{
  const {data,pro,q,account,intercept}=fixture()
  data.status='watching'
  data.checked_at=new Date().toISOString()
  await pro.sync()
  assert.equal(q('[data-pro-label]').textContent,'Paper watch')
  let complete
  intercept(()=>new Promise(done=>complete=done))
  const opened=pro.open()
  await turn()
  account.id='mtapi:8'
  pro.clear()
  complete(data)
  await opened
  assert.equal(q('[data-record]'),null)
  assert.equal(pro.label(),'Explore')
})
test('consent and exact revision are mandatory, stale writes require reload',async()=>{
  const {pro,q,requests,intercept}=fixture()
  await pro.open()
  q('[data-pro="review"]').click()
  const arm=q('[data-pro="arm"]')
  assert.ok(arm.disabled)
  arm.click()
  assert.equal(requests.length,2)
  q('[data-consent]').click()
  intercept(()=>{throw Object.assign(Error(),{status:409})})
  arm.click()
  arm.click()
  await turn()
  assert.equal(requests.length,3)
  assert.equal(requests.at(-1)[1].body.consent,true)
  assert.equal(requests.at(-1)[1].body.revision,3)
  assert.match(q('[data-notice]').parentElement.textContent,/changed elsewhere/)
  assert.equal(q('[data-pro="arm"]'),null)
})
test('plan management remains accessible after the last account is removed',async()=>{
  const {pro,q,account}=fixture()
  account.active=false
  await pro.open()
  assert.ok(q('[data-pro="portal"]'))
})
test('a Free account can edit a preview but cannot submit or infer permission from checkout',async()=>{
  const {pro,q,data,requests,plan}=fixture()
  data.entitled=false
  data.expires_at=null
  plan.action='checkout'
  await pro.open()
  q('[data-rule=profit]').click()
  q('[data-rule=giveback_usd]').value='400'
  q('[data-pro=review]').click()
  assert.match(q('[data-notice]').textContent,/pullback/)
  q('[data-rule=giveback_usd]').value='75'
  q('[data-pro=review]').click()
  assert.ok(q('[data-pro=checkout]'))
  assert.equal(q('[data-pro=arm]'),null)
  assert.deepEqual(requests.map(([url])=>url),['/guardian-pro/7','/guardian-pro/plan/status'])
})

test('the private offline workspace opens Pro without any live requests',async()=>{
  const {mkdtempSync,rmSync}=await import('node:fs')
  const {tmpdir}=await import('node:os')
  const {join}=await import('node:path')
  const {fileURLToPath}=await import('node:url')
  const {execFileSync}=await import('node:child_process')
  const dir=mkdtempSync(join(tmpdir(),'offline-guardian-'))
  const path=join(dir,'index.html')
  let dom
  const requests=[]
  try{
    execFileSync(process.execPath,[fileURLToPath(new URL('build-offline-review.mjs',import.meta.url)),path])
    dom=new JSDOM(readFileSync(path,'utf8'),{url:'http://127.0.0.1:5199/app',runScripts:'dangerously',
      pretendToBeVisual:true,beforeParse(w){
        w.scrollTo=()=>{}
        w.HTMLElement.prototype.scrollIntoView=()=>{}
        w.fetch=url=>{requests.push(url);throw Error('Unexpected network request')}
      }})
    const q=s=>dom.window.document.querySelector(s)
    await turn()
    assert.ok(q('#main [data-guardian-pro]'))
    q('#main [data-guardian-pro]').click()
    await turn()
    assert.ok(q('#gp [data-pro="review"]'))
    assert.deepEqual(requests,[])
  }finally{
    dom?.window.close()
    rmSync(dir,{force:true,recursive:true})
  }
})

test('reports source ages at evaluation and marks a lost connection',async()=>{
  const {data,pro,q,intercept,dom}=fixture()
  data.status='watching'
  const checked=Date.now()-10000
  data.checked_at=new Date(checked).toISOString()
  data.summary={positions:[],sources:{
    positions_at:new Date(checked-2000).toISOString(),equity_at:new Date(checked-4000).toISOString(),
    history_at:new Date(checked-32000).toISOString()}}
  await pro.open()
  assert.match(q('[data-record]').textContent,/Positions 2s · Equity 4s · History 32s/)
  assert.equal(q('.gpStats'),null)
  dom.window.Date.now=()=>checked+20000
  intercept(()=>{throw Error('offline')})
  await pro.sync()
  assert.equal(q('[data-title]').textContent,'Check status')
})
test('discloses the optional extra history reads before consent',async()=>{
  const {data,pro,q}=fixture()
  data.fresh_history=true
  await pro.open()
  q('[data-pro="review"]').click()
  assert.match(q('#dialog').textContent,/sync trade history more often/)
  assert.ok(q('[data-pro="arm"]').disabled)
})

function liveFixture(status='off'){
  const f=fixture()
  f.data.entitled=false
  f.data.expires_at=null
  f.data.fresh_history=true
  f.data.live={status,eligible:true,revision:4,
    review:{scope:'a'.repeat(64),allow_exits:true,positions:[{symbol:'TEST',side:'BUY',volume:'1',open_price:'100',sl_price:'95'}]},
    reason:'Check open trades.',checked_at:new Date(Date.now()-(status==='review'?50000:0)).toISOString(),
    expires_at:'2099-01-01T00:00:00Z',events:[],rules:status==='off'?null:f.rules}
  return {...f,btn:key=>f.q('[data-pro="'+key+'"]'),consents:()=>[...f.dom.window.document.querySelectorAll('[data-live-consent]')]}
}
function fillSecret({dom,q}){
  const input=q('[data-broker-token]')
  input.value='synthetic-fixture-credential'
  input.dispatchEvent(new dom.window.Event('input',{bubbles:true}))
  return input
}

test('free live setup requires each permission, submits once, clears the credential and stops',async t=>{
  const f=liveFixture(),{dom,pro,q,requests,btn,consents,data,intercept}=f
  t.after(()=>dom.window.close())
  await pro.open()
  assert.deepEqual(requests.map(([url])=>url),['/guardian-pro/7'])
  assert.equal(btn('portal'),null)
  assert.equal(q('[data-broker-token]'),null)
  btn('review').click()
  const arm=btn('live-arm')
  assert.ok(arm.disabled)
  const key=fillSecret(f)
  assert.equal(key.type,'password')
  assert.match(q('[data-covered]').textContent,/TEST · BUY · 1 lots.*Entry 100 · Stop 95/)
  assert.equal(consents().length,2)
  consents()[0].click()
  assert.ok(arm.disabled)
  consents()[1].click()
  assert.equal(arm.disabled,false)
  let submitted
  intercept((path,{body,method})=>{
    submitted=[path,method,body.token==='synthetic-fixture-credential',body.consent,body.action,body.revision,body.rules.trail,body.permissions.stops,body.permissions.exits]
    return {...data.live,status:'active',revision:5,rules:body.rules,events:[{at:data.live.checked_at,message:'Updated stop'}]}
  })
  arm.click()
  arm.click()
  await turn()
  assert.deepEqual(submitted,['/guardian-pro/live/7','PUT',true,true,'arm',4,true,true,true])
  assert.equal(requests.length,2)
  assert.equal(key.value,'')
  assert.equal(requests.at(-1)[1].body.token,undefined)
  assert.equal(requests.at(-1)[1].body.scope,data.live.review.scope)
  assert.doesNotMatch(q('#dialog').innerHTML,/synthetic-fixture-credential/)
  assert.equal(pro.label(),'Live protection')
  assert.match(q('[data-record]').textContent,/Access ends.*Live rules.*Updated stop/)
  assert.equal(btn('paper-mode'),null)
  intercept(()=>({...data.live,status:'stopped',revision:6,reason:'Stopped'}))
  btn('stop').click()
  await turn()
  assert.deepEqual(JSON.parse(JSON.stringify(requests.at(-1)[1].body)),{action:'stop',revision:5})
  assert.equal(pro.label(),'Live stopped')
  assert.ok(btn('live-mode'))
})
test('paper consent and live consent are distinct and no payment is required for live',async t=>{
  const {dom,pro,q,btn,consents}=liveFixture()
  t.after(()=>dom.window.close())
  await pro.open()
  btn('paper-mode').click()
  btn('review').click()
  assert.equal(btn('live-arm'),null)
  assert.equal(q('[data-broker-token]'),null)
  assert.equal(btn('checkout'),null)
  btn('edit').click()
  btn('live-mode').click()
  q('[data-rule=buffer]').click()
  btn('review').click()
  assert.equal(consents().length,1)
  assert.match(consents()[0].parentNode.textContent,/tighten/)
  btn('edit').click()
  for(const k of ['buffer','trail','breakeven'])q('[data-rule='+k+']').click()
  btn('review').click()
  assert.equal(consents().length,1)
  assert.match(consents()[0].parentNode.textContent,/close covered positions/)
})
test('a pending paper watch blocks live activation, unavailable broker has a reason',async t=>{
  const {dom,pro,q,btn,data}=liveFixture()
  t.after(()=>dom.window.close())
  data.entitled=true
  data.expires_at='2099-01-01T00:00:00Z'
  data.status='watching'
  await pro.open()
  assert.ok(btn('pause'))
  assert.equal(btn('live-mode'),null)
  data.status='off'
  data.live.eligible=false
  data.live.reason='Firm approval required.'
  await pro.open()
  assert.match(q('#dialog').textContent,/Firm approval required/)
  assert.equal(btn('live-mode'),null)
  assert.equal(btn('portal'),null)
})
test('ambiguous outcome requires broker review and blocks all activation',async t=>{
  const {dom,pro,btn,consents,data,requests,intercept}=liveFixture('review')
  t.after(()=>dom.window.close())
  await pro.open()
  assert.equal(pro.label(),'Check broker')
  assert.equal(btn('live-mode'),null)
  assert.equal(btn('paper-mode'),null)
  assert.ok(btn('acknowledge').disabled)
  consents()[0].click()
  intercept(()=>({...data.live,status:'stopped',revision:5}))
  btn('acknowledge').click()
  await turn()
  assert.deepEqual(JSON.parse(JSON.stringify(requests.at(-1)[1].body)),{action:'acknowledge',revision:4})
  assert.equal(pro.label(),'Live stopped')
})
test('lost live transport keeps Stop reachable and recovers on fresh account read',async t=>{
  const {dom,pro,q,btn,data,intercept}=liveFixture('active')
  t.after(()=>dom.window.close())
  await pro.open()
  intercept(()=>{throw Error('offline')})
  await pro.sync(true)
  assert.equal(pro.label(),'Check live status')
  assert.ok(btn('stop'))
  btn('stop').click()
  await turn()
  assert.match(q('[data-notice]').textContent,/Could not confirm/)
  assert.ok(!btn('stop').disabled)
  intercept(()=>({...data,live:{...data.live,checked_at:new Date().toISOString()}}))
  await pro.sync(true)
  assert.equal(q('[data-title]').textContent,'Live protection')
  assert.equal(q('[data-notice]').textContent,'')
  intercept(()=>({...data,live:{...data.live,checked_at:new Date(Date.now()-65000).toISOString()}}))
  await pro.sync(true)
  assert.equal(q('[data-title]').textContent,'Check live status')
  assert.ok(btn('stop'))
})
test('closing review or changing account clears the broker key, superseded actions cannot submit',async t=>{
  const f=liveFixture(),{dom,pro,account,q,btn,requests,consents}=f
  t.after(()=>dom.window.close())
  await pro.open()
  btn('review').click()
  const before=fillSecret(f)
  q('#dialog').replaceChildren()
  await turn()
  assert.equal(before.value,'')
  await pro.open()
  btn('review').click()
  const key=fillSecret(f)
  consents().forEach(c=>c.click())
  const arm=btn('live-arm')
  account.id='mtapi:8'
  arm.click()
  pro.clear()
  assert.equal(key.value,'')
  assert.equal(requests.length,2)
})
test('polling removes live consent when another device starts protection and failed starts never resend',async t=>{
  const f=liveFixture(),{dom,pro,q,btn,consents,data,intercept,requests}=f
  t.after(()=>dom.window.close())
  await pro.open()
  btn('review').click()
  const input=fillSecret(f)
  consents().forEach(c=>c.click())
  intercept(()=>{throw Error('synthetic-fixture-credential')})
  btn('live-arm').click()
  await turn()
  assert.equal(input.value,'')
  assert.doesNotMatch(q('#dialog').textContent,/synthetic-fixture-credential/)
  assert.match(q('#dialog').textContent,/unconfirmed/)
  assert.equal(btn('live-arm'),null)
  intercept(()=>({...data,live:{...data.live,status:'active',revision:5,rules:data.rules}}))
  await pro.sync(true)
  assert.equal(pro.label(),'Live protection')
  assert.ok(btn('stop'))
  assert.equal(requests.filter(([,opts])=>opts.method==='PUT').length,1)
})
test('an expired authorization does not hide emergency stop, even if execution is now ineligible',async t=>{
  const {dom,pro,data,requests,btn,intercept,account}=liveFixture('active')
  t.after(()=>dom.window.close())
  Object.assign(data.live,{eligible:false,expires_at:new Date(Date.now()-20000).toISOString()})
  await pro.open()
  assert.equal(pro.label(),'Check live status')
  account.active=false
  intercept(()=>{throw Error('interrupted')})
  await pro.open()
  assert.ok(btn('stop'))
  intercept(()=>({...data.live,status:'review',revision:8}))
  btn('stop').click()
  await turn()
  assert.equal(requests.at(-1)[1].body.action,'stop')
  assert.equal(pro.label(),'Check broker')
  assert.ok(btn('acknowledge').disabled)
  assert.equal(btn('live-mode'),null)
})
test('replaced account status and ineligible state invalidate any live consent',async t=>{
  const f=liveFixture(),{dom,pro,q,btn,consents,data,intercept}=f
  t.after(()=>dom.window.close())
  await pro.open()
  btn('review').click()
  const input=fillSecret(f)
  consents().forEach(c=>c.click())
  intercept(()=>({...data,live:{...data.live,eligible:false,reason:'Access ended.'}}))
  await pro.sync(true)
  assert.equal(input.value,'')
  assert.equal(btn('live-arm'),null)
  assert.match(q('#dialog').textContent,/Access ended/)
})
test('the broker review wait blocks early confirmation while an action can still settle',async t=>{
  const {dom,pro,btn,consents,data,q,requests}=liveFixture('review')
  t.after(()=>dom.window.close())
  data.live.checked_at=new Date().toISOString()
  await pro.open()
  assert.match(q('[data-wait]').textContent,/45 seconds/)
  assert.ok(consents()[0].disabled)
  assert.ok(btn('acknowledge').disabled)
  btn('acknowledge').click()
  assert.equal(requests.length,1)
})
test('stop-only access disables account exits and limits live error details to approved strings',async t=>{
  const f=liveFixture(),{dom,pro,btn,consents,data,q,intercept}=f
  t.after(()=>dom.window.close())
  data.fresh_history=false
  await pro.open()
  for(const k of ['buffer','profit']){
    const box=q('[data-rule='+k+']')
    assert.equal(box.checked,false)
    assert.ok(box.disabled)
  }
  btn('review').click()
  assert.equal(consents().length,1)
  fillSecret(f)
  consents()[0].click()
  intercept(()=>{throw Object.assign(Error('synthetic-fixture-credential'),{status:422,liveReason:'Review initial stops.'})})
  btn('live-arm').click()
  await turn()
  assert.match(q('#dialog').textContent,/Review initial stops/)
  assert.doesNotMatch(q('#dialog').innerHTML,/synthetic-fixture-credential/)
})
test('selected account shield checks actual stops, expires and never writes',async()=>{
  const {account,pro,q,dom,requests,data}=fixture()
  q('main').innerHTML='<div id="top"><button class="proShield"></button></div>'
  const until=Date.now()+50000
  const a=account.account={id:account.id,freshness:'fresh',validUntil:until,positionsUntil:until,positions:[
    {symbol:'FX1',side:'BUY',mark:'99',stop:'100'},
    {symbol:'FX2',side:'SELL',mark:'101',stop:'100'},
    {symbol:'<img>',side:'BUY',mark:'25',stop:null},
    {symbol:'FX3',side:'BUY',mark:'25',stop:'0.00'}
  ]}
  data.revision=0
  await pro.open()
  assert.equal(q('[data-rule=buffer]').checked,false)
  assert.ok(q('.proShield[data-warning]'))
  assert.match(q('.gpCheck').textContent,/FX1.*past stop.*FX2.*past stop.*no stop reported.*FX3.*no stop/)
  assert.equal(q('.gpCheck img'),null)
  a.positions=[{symbol:'Q',side:'SELL',mark:'21',stop:'22'}]
  pro.refreshCheck()
  assert.match(q('.gpCheck').textContent,/Stops reported/)
  assert.equal(q('.proShield[data-warning]'),null)
  delete a.positions[0].stop
  pro.refreshCheck()
  assert.match(q('.gpCheck').textContent,/unverified/)
  a.positionsUntil=Date.now()-1
  pro.refreshCheck()
  assert.match(q('.gpCheck').textContent,/unavailable/)
  assert.equal(q('.proShield[data-warning]'),null)
  a.id='mtapi:8';pro.refreshCheck()
  assert.equal(q('.gpCheck'),null)
  assert.ok(requests.every(([,o])=>!o.method))
  dom.window.close()
})

test('stop comparison keeps distinct ticks and refuses malformed prices',async t=>{
  const {account,pro,q,dom}=fixture()
  t.after(()=>dom.window.close())
  const until=Date.now()+50000
  const p={symbol:'FX',side:'BUY',mark:'12345.123456789012',stop:'12345.123456789011'}
  account.account={id:account.id,freshness:'fresh',validUntil:until,positionsUntil:until,positions:[p]}
  await pro.open()
  assert.match(q('.gpCheck').textContent,/Stops reported/)
  p.side='SELL'
  pro.refreshCheck()
  assert.match(q('.gpCheck').textContent,/past stop/)
  p.stop=p.mark
  pro.refreshCheck()
  assert.match(q('.gpCheck').textContent,/past stop/)
  for(const bad of [[],['12346'],'-5','1e-7',true,'9'.repeat(100)]){
    p.stop=bad
    pro.refreshCheck()
    assert.match(q('.gpCheck').textContent,/unverified/)
  }
})

test('changed stops clear the key and all live consents before activation',async t=>{
  const f=liveFixture(),{dom,pro,btn,consents,requests,data,intercept}=f
  t.after(()=>dom.window.close())
  await pro.open()
  btn('review').click()
  const key=fillSecret(f)
  consents().forEach(c=>c.click())
  intercept(()=>({...data,live:{...data.live,review:{...data.live.review,scope:'b'.repeat(64)}}}))
  await pro.sync(true)
  assert.equal(key.value,'')
  assert.equal(btn('live-arm'),null)
  assert.equal(consents().length,0)
  assert.ok(requests.every(([,opts])=>!opts.method||opts.method==='GET'))
})
test('paper account explains firm restriction without asking for an execution key',async t=>{
  const {dom,account,pro,q}=fixture()
  t.after(()=>dom.window.close())
  account.name='Funding-Pips'
  await pro.open()
  assert.match(q('[data-access]').textContent,/FundingPips/)
  assert.equal(q('[data-broker-token]'),null)
})

test('firm authorization can allow stops while refusing account exits even with fresh history',async t=>{
  const f=liveFixture(),{dom,data,btn,q,pro,consents}=f
  t.after(()=>dom.window.close())
  data.live.review.allow_exits=false
  data.live.review.approval_until='2099-01-01T00:00:00Z'
  data.fresh_history=true
  await pro.open()
  for(const key of ['buffer','profit']){
    const input=q('[data-rule='+key+']')
    assert.equal(input.disabled,true)
    assert.equal(input.checked,false)
  }
  assert.match(q('#dialog').textContent,/stop adjustments only/)
  btn('review').click()
  assert.equal(consents().length,1)
  assert.match(q('#dialog').textContent,/Approval ends/)
  assert.match(q('#dialog').textContent,/before editing stops manually/)
  assert.doesNotMatch(q('#dialog').textContent,/close covered positions/)
})

for(const [name,permission,history] of [
  ['stop-only',false,true],['missing permission',undefined,true],['invalid permission','true',true],
  ['missing history',true,undefined],['invalid history',true,'true']
]){
  test('linked demo submits stop tightening only with '+name,async t=>{
    const f=liveFixture(),{dom,data,btn,q,pro,consents,intercept}=f
    t.after(()=>dom.window.close())
    data.live.review.allow_exits=permission
    data.fresh_history=history
    await pro.open()
    for(const key of ['buffer','profit']){
      const box=q('[data-rule='+key+']')
      assert.ok(box.disabled&&!box.checked)
    }
    btn('review').click()
    assert.equal(consents().length,1)
    assert.match(consents()[0].parentNode.textContent,/tighten/)
    fillSecret(f)
    consents()[0].click()
    let submitted
    intercept((url,{body})=>{
      submitted=[url,body.permissions.stops,body.permissions.exits,body.rules.buffer,body.rules.profit]
      return {...data.live,status:'active',revision:5,rules:body.rules}
    })
    btn('live-arm').click()
    await turn()
    assert.deepEqual(submitted,['/guardian-pro/live/7',true,false,false,false])
  })
}
test('withdrawn exit rights erase pending consent even if the same scope is returned',async t=>{
  const f=liveFixture(),{dom,data,btn,q,pro,consents,intercept,requests}=f
  t.after(()=>dom.window.close())
  await pro.open()
  btn('review').click()
  const key=fillSecret(f)
  consents().forEach(c=>c.click())
  intercept(()=>({...data,live:{...data.live,review:{...data.live.review,allow_exits:false}}}))
  await pro.sync(true)
  assert.equal(key.value,'')
  assert.equal(btn('live-arm'),null)
  assert.ok(q('[data-rule=buffer]').disabled)
  assert.ok(requests.every(([,opts])=>!opts.method||opts.method==='GET'))
})

test('demo identity check works without a position and never arms or retains the key', async t=>{
  const f=liveFixture(),{dom,data,q,pro,btn,requests,intercept}=f
  t.after(()=>dom.window.close())
  delete data.live.review
  Object.assign(data.live,{eligible:false,key_check_scope:'d'.repeat(64)})
  await pro.open()
  btn('demo-key').click()
  assert.equal(btn('live-arm'),null)
  assert.ok(btn('check-key').disabled)
  const key=fillSecret(f)
  assert.equal(key.type,'password')
  assert.equal(requests.length,1)
  let submission
  intercept((path,{method,body})=>{
    submission=[path,method,body.action,body.scope,body.consent,Object.keys(body).sort()]
    return {matched:true,write_verified:false,revision:4}
  })
  const check=btn('check-key')
  check.click()
  check.click()
  await turn()
  assert.deepEqual(submission,['/guardian-pro/live/7','PUT','check_key','d'.repeat(64),true,['action','consent','revision','scope','token']])
  assert.equal(requests.length,2)
  assert.equal(key.value,'')
  assert.equal(requests.at(-1)[1].body.token,undefined)
  assert.match(q('#dialog').textContent,/Demo login matched.*permissions remain unverified/)
  assert.doesNotMatch(q('#dialog').innerHTML,/synthetic-fixture-credential/)
  btn('back-key').click()
  assert.equal(btn('live-mode'),null)
  assert.equal(q('[data-broker-token]'),null)
})
test('demo check fails closed on approval loss, server error and changed account',async t=>{
  const f=liveFixture(),{dom,data,q,pro,btn,requests,intercept,account}=f
  t.after(()=>dom.window.close())
  await pro.open()
  assert.equal(btn('demo-key'),null)
  data.live.key_check_scope='a'.repeat(64)
  await pro.open()
  btn('demo-key').click()
  const field=fillSecret(f)
  intercept(()=>({...data,live:{...data.live,key_check_scope:null}}))
  await pro.sync(true)
  assert.equal(field.value,'')
  assert.equal(btn('check-key'),null)
  intercept(()=>data)
  await pro.open()
  btn('demo-key').click()
  fillSecret(f)
  intercept(()=>{throw Error('synthetic-fixture-credential')})
  btn('check-key').click()
  await turn()
  assert.match(q('#dialog').textContent,/Could not verify/)
  assert.doesNotMatch(q('#dialog').innerHTML,/synthetic-fixture-credential/)
  btn('back-key').click()
  btn('demo-key').click()
  const last=fillSecret(f)
  const count=requests.length
  account.id='mtapi:8'
  btn('check-key').click()
  pro.clear()
  assert.equal(last.value,'')
  assert.equal(requests.length,count)
})

test('demo key errors use fixed copy and Back restores a valid draft',async t=>{
  const f=liveFixture(),{dom,data,q,pro,btn,intercept}=f
  t.after(()=>dom.window.close())
  data.live.key_check_scope='c'.repeat(64)
  await pro.open()
  q('[data-rule="be_at"]').value='bad'
  for(const [status,message] of [[401,/Sign in again/],[409,/Account status changed/],[429,/Wait ten minutes/],[503,/Service unavailable/]]){
    btn('demo-key').click()
    assert.match(q('#dialog').textContent,/five attempts per ten minutes/)
    fillSecret(f)
    intercept(()=>{throw Object.assign(Error('synthetic-fixture-credential'),{status})})
    btn('check-key').click()
    await turn()
    assert.match(q('#dialog').textContent,message)
    assert.doesNotMatch(q('#dialog').textContent,/synthetic-fixture-credential/)
    btn('back-key').click()
    assert.equal(q('[data-rule="be_at"]').value,'1')
  }
})

for(const [provider,extension,heading] of [
  ['fundingpips','aigdpcmfcnnjkbdikpnblooomhjlkcao','Web guard'],['e8','hphdoffoflpicfimmmjhogjjinmjlfln','E8 web guard']
])test('per-account daily cap, browser pairing consent and no trading credential · '+provider,async t=>{
  const f=liveFixture(),{dom,data,pro,btn,q,intercept}=f
  t.after(()=>dom.window.close())
  data.entry_guard=true
  data.entry_provider=provider
  const writes=[],messages=[]
  const credential='k'.repeat(43)
  dom.window.chrome={runtime:{sendMessage:(id,m,reply)=>{
    assert.equal(id,extension)
    messages.push(m.type)
    reply(m.type==='TALI_GUARD_PRESENT'?{supported:true}:{paired:m.key===credential})
  }}}
  let saved={state:'off',revision:0}
  intercept((url,opts)=>{
    if(url==='/guardian-pro/7')return data
    assert.ok(url.startsWith('/guardian-pro/entry/7'))
    if(opts.method)writes.push([url,opts.method,JSON.stringify(opts.body)])
    if(opts.method==='PUT')saved={state:'cooldown',revision:1,cap_cents:opts.body.cap_cents,remaining_cents:5800}
    return opts.method==='POST'?{...saved,pairing_key:credential,pairing_label:'1234'}:saved
  })
  await pro.open()
  btn('entry').click()
  await turn()
  const input=q('[data-entry-cap]')
  input.value='123.45'
  btn('entry-save').click()
  assert.equal(writes.length,0)
  q('[data-entry-consent]').click()
  btn('entry-save').click()
  await turn()
  assert.equal(JSON.parse(writes[0][2]).cap_cents,12345)
  assert.match(q('#gp').textContent,/30-minute cooldown/)
  assert.equal(q('.gpIdentity b').textContent,heading)
  assert.equal(q('[data-broker-token]'),null)
  btn('entry-pair').click()
  assert.equal(messages.length,0)
  q('[data-entry-consent]').click()
  btn('entry-pair').click()
  await turn()
  assert.deepEqual(messages,['TALI_GUARD_PRESENT','TALI_GUARD_PAIR'])
  assert.equal(writes[1][0],'/guardian-pro/entry/7/pair')
  assert.equal(q('#gp').innerHTML.includes(credential),false)
  assert.equal(q('[data-entry-consent]').checked,false)
})

for(const provider of [undefined,'other','constructor'])test('no guard panel without a known provider · '+provider,async t=>{
  const f=liveFixture(),{dom,data,pro,btn}=f
  t.after(()=>dom.window.close())
  data.entry_guard=true
  data.entry_provider=provider
  await pro.open()
  assert.equal(btn('entry'),null)
})

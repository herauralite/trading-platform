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
test('plan management survives last account removal, live or untrusted redirects fail closed',async()=>{
  const {pro,q,account,intercept}=fixture()
  account.active=false
  await pro.open()
  assert.ok(q('[data-pro="portal"]'))
  for(const result of [{mode:'live',url:'https://billing.stripe.com/test'},{mode:'sandbox',url:'https://billing.stripe.com.example.org/'}]){
    intercept(()=>result)
    q('[data-pro="portal"]').click()
    await turn()
    assert.match(q('[data-notice]').textContent,/unavailable/)
  }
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
  assert.deepEqual(requests.map(([url])=>url),['/guardian-pro/plan/status','/guardian-pro/7'])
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

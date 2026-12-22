// Run with node --test qa/e8-login-offline.cjs. No browser or external requests.
const assert=require('node:assert/strict')
const test=require('node:test')
const vm=require('node:vm')
const fs=require('node:fs')
const {join}=require('node:path')
const {JSDOM}=require('../frontend/node_modules/jsdom')
const read=name=>fs.readFileSync(join(__dirname,'e8-private',name),'utf8')
const js=read('check.js')
const origin='https://synthetic-qa.up.railway.app'
const privateText='fixture-only-never-render'
const tick=()=>new Promise(resolve=>setImmediate(resolve))

function page(t,{login=true,nonce='first',sdk=true,verify=true,reason,stage='stopped_identity'}={}){
  const html=read(login?'login.html':'check.html').replace('CLIENT_ID','123456789').replace('NONCE_VALUE',nonce)
  const dom=new JSDOM(html,{url:origin+(login?'/':'/app')})
  t.after(()=>dom.window.close())
  const document=dom.window.document, el=id=>document.getElementById(id)
  const callbacks=[],calls=[],navigation=[]
  let timeout
  const scope={
    document,location:{replace:path=>navigation.push(path)},
    setTimeout:fn=>{timeout=fn;return 1},clearTimeout:()=>{timeout=null},
    addEventListener:()=>{},
    fetch:async(path,options)=>{
      calls.push([path,options])
      if(path==='/verify')return {ok:verify,json:async()=>({ok:true})}
      if(path==='/status')return {ok:true,json:async()=>({stage,samples:0,lookups:0,reason})}
      throw Error('Unexpected route')
    }
  }
  if(sdk)scope.Telegram={Login:{auth:(options,callback)=>callbacks.push({options,callback})}}
  scope.window=scope
  vm.runInNewContext(js,scope)
  return {el,callbacks,calls,navigation,expire:()=>timeout(),status:()=>el('status').textContent}
}

test('a fresh GET is available even if either script never loads',t=>{
  const html=read('login.html')
  assert.match(html,/<a id="retry" href="\/">/)
  const p=page(t,{sdk:false})
  assert.ok(p.el('login').disabled)
  assert.match(p.status(),/could not load/)
  assert.equal(p.el('retry').hidden,false)
  assert.equal(p.el('retry').href,origin+'/')
  assert.equal(p.calls.length,0)
})

test('popup error never displays provider data or submits a token',async t=>{
  const p=page(t)
  p.el('login').click()
  p.el('login').click()
  assert.equal(p.callbacks.length,1)
  await p.callbacks[0].callback({error:privateText})
  assert.match(p.status(),/final slash/)
  assert.ok(!p.status().includes(privateText))
  assert.equal(p.el('retry').hidden,false)
  assert.equal(p.calls.length,0)
})

test('timeout invalidates a late popup result',async t=>{
  const p=page(t)
  p.el('login').click()
  p.expire()
  await p.callbacks[0].callback({id_token:privateText})
  assert.match(p.status(),/timed out/)
  assert.equal(p.calls.length,0)
  assert.equal(p.el('retry').hidden,false)
})

test('verification rejection requires a new nonce and duplicate callbacks are ignored',async t=>{
  const p=page(t,{verify:false})
  p.el('login').click()
  const first=p.callbacks[0]
  await first.callback({id_token:privateText})
  await first.callback({id_token:privateText})
  assert.equal(p.calls.length,1)
  assert.equal(p.calls[0][0],'/verify')
  assert.equal(p.calls[0][1].redirect,'error')
  assert.equal(p.el('retry').hidden,false)
  assert.match(p.status(),/could not verify/)
  assert.ok(!p.status().includes(privateText))
  assert.deepEqual(p.navigation,[])
  const next=page(t,{nonce:'fresh'})
  next.el('login').click()
  assert.notEqual(next.callbacks[0].options.nonce,first.options.nonce)
  await next.callbacks[0].callback({id_token:privateText})
  assert.deepEqual(next.navigation,['/app'])
  assert.deepEqual(next.calls.map(x=>x[0]),['/verify'])
})

test('only known reasons produce specific guidance and no stopped state can pair',async t=>{
  for(const [reason,expected] of [
    ['platform_url',/platform address/],['broker',/broker name/],['login',/trial login/],
    ['account_type',/demo account/],['currency',/USD/],['creation_missing',/time was missing/],
    ['creation_before_day',/precedes/],['creation_after_observation',/follows/],
    ['assignment',/trial assignment/],['creation_invalid',/timestamp is invalid/],
    ['platform_unauthorized',/platform check.*authentication/],
    ['account_forbidden',/account check.*denied access/],
    ['account_invalid_response',/account check.*validated/],
    ['account_timeout',/account check.*timed out/],
    ['platform_'+privateText,/could not be verified/],['constructor',/could not be verified/],
    [null,/could not be verified/]
  ]){
    const p=page(t,{login:false,reason})
    await tick()
    assert.match(p.status(),expected,reason)
    assert.match(p.status(),/Revoke the new test key/)
    assert.ok(!p.status().includes(privateText))
    assert.equal(p.el('setup').hidden,true)
    assert.equal(p.el('start').disabled,true)
    assert.deepEqual(p.calls.map(x=>x[0]),['/status'])
  }
})

test('history failures give fixed instructions without pairing',async t=>{
  for(const stage of ['stopped_sync','stopped_flat']){
    for(const [reason,expected] of [['history_incomplete',/history has a gap/],['opening_credit',/deposit/],
                                    ['credit_outside_assignment',/outside the verified trial assignment window/],
                                    ['late_credit',/opening funding window/]]){
      const p=page(t,{login:false,reason,stage})
      await tick()
      assert.match(p.status(),expected)
      assert.equal(p.el('setup').hidden,true)
      assert.deepEqual(p.calls.map(x=>x[0]),['/status'])
    }
  }
})

import test from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {JSDOM} from 'jsdom'
const script=readFileSync(new URL('../../qa/e8-extension/entry-guard.js',import.meta.url),'utf8')
async function mount(t,decision,paired=true){
  const dom=new JSDOM('<body><form data-testid="new-order-ticket"><button type="button"><span>Buy</span></button><button type="button">Sell</button></form><button>Close position</button><button>Cancel order</button><button>Edit stop loss</button><button>Reduce position</button></body>',{runScripts:'outside-only'})
  t.after(()=>dom.window.close())
  const w=dom.window
  w.document.body.insertAdjacentHTML('afterbegin','<button data-testid="active-account-button"><span data-testid="trading-account-name">1002345</span><span data-testid="trading-account-demo-badge">Demo</span></button>')
  for(const el of w.document.querySelectorAll('[data-testid]')){
    el.getClientRects=()=>[{}]
    Object.defineProperty(el,'innerText',{get(){return this.textContent}})
  }
  w.chrome={storage:{local:{get:async()=>paired?{tali_guard_lease:'stub'}:{}},onChanged:{addListener(){}}},
    runtime:{sendMessage:async()=>decision}}
  w.eval(script)
  await new Promise(r=>setTimeout(r,0))
  const send=(target,type='click')=>target.dispatchEvent(new w.KeyboardEvent(type,{bubbles:true,cancelable:true,key:'Enter'}))
  return {w,buttons:[...w.document.querySelectorAll('button:not([data-testid=active-account-button])')],send}
}
for(const state of ['daily_cap','two_losses','cooldown','unverified','unexpected']){
  test('web entry controls refuse '+state+' without blocking risk reductions',async t=>{
    const {w,buttons,send}=await mount(t,{state})
    for(const type of ['click','pointerdown','touchstart','keydown']){
      assert.equal(send(buttons[0].firstChild,type),false)
      assert.equal(send(buttons[1],type),false)
      for(const btn of buttons.slice(2))assert.equal(send(btn,type),true)
    }
    assert.equal(send(w.document.querySelector('form'),'submit'),false)
    assert.match(w.document.querySelector('[role=status]').textContent,/Entry blocked/)
  })
}
test('unpaired browser is untouched, expired decisions refuse another entry',async t=>{
  const plain=await mount(t,{state:'cooldown'},false)
  assert.ok(plain.send(plain.buttons[0]))
  const {w,buttons,send}=await mount(t,{state:'clear',ttl:3})
  assert.ok(send(buttons[0]))
  w.performance.now=()=>10000
  assert.equal(send(buttons[1]),false)
  assert.equal(send(buttons[2]),true)
})
test('generic actions in an exit or stop dialog are never entry controls',async t=>{
  const {w,send}=await mount(t,{state:'daily_cap'})
  for(const title of ['Close position?', 'Reduce exposure', 'Edit stop loss','']){
    const el=w.document.createElement('div')
    el.setAttribute('data-testid','trading-panel')
    el.innerHTML='<div role="dialog"><h2>'+title+'</h2><form><button type="button">Confirm</button></form></div>'
    w.document.body.appendChild(el)
    assert.equal(send(el.querySelector('button')),true)
    assert.equal(send(el.querySelector('form'),'submit'),true)
  }
})
test('expired or unavailable pairing can be removed without contacting any service',async t=>{
  const dom=new JSDOM(readFileSync(new URL('../../qa/e8-extension/popup.html',import.meta.url),'utf8'),{runScripts:'outside-only'})
  t.after(()=>dom.window.close())
  const w=dom.window
  const state={tali_guard_lease:'test-grant',tali_guard_label:'1234',other:'preserve'}
  w.chrome={storage:{local:{get:async()=>({...state}),remove:async keys=>keys.forEach(k=>delete state[k])}}}
  w.eval(readFileSync(new URL('../../qa/e8-extension/popup.js',import.meta.url),'utf8'))
  await new Promise(r=>setTimeout(r,0))
  assert.ok(w.document.querySelector('#unpair').disabled)
  w.document.querySelector('#confirm').click()
  w.document.querySelector('#unpair').click()
  await new Promise(r=>setTimeout(r,0))
  assert.deepEqual(state,{other:'preserve'})
  assert.match(w.document.querySelector('#status').textContent,/blocking is off/)
})

for(const change of ['same suffix','badge','duplicate','hidden','expanded','missing','ambiguous']){
  test('no prior clearance survives a changed header · '+change,async t=>{
    const {w,buttons,send}=await mount(t,{state:'clear',ttl:5})
    const root=w.document.querySelector('[data-testid=active-account-button]')
    const name=root.querySelector('[data-testid=trading-account-name]')
    assert.equal(send(buttons[0]),true)
    if(change==='same suffix')name.textContent='2002345'
    if(change==='badge')root.querySelector('[data-testid=trading-account-demo-badge]').textContent='Real'
    if(change==='duplicate')root.after(root.cloneNode(true))
    if(change==='hidden')root.hidden=true
    if(change==='expanded')root.setAttribute('aria-expanded','true')
    if(change==='missing')root.remove()
    if(change==='ambiguous')name.textContent='1002345 2002345'
    assert.equal(send(buttons[0]),false)
    assert.equal(send(buttons[2]),true)
    assert.match(w.document.querySelector('[role=status]').textContent,/Cannot verify this demo/)
    name.textContent='1002345'
    assert.equal(send(buttons[1]),false)
  })
}
test('observed Market Watch controls pause with nested prices and protective controls remain available',async t=>{
  const {w,send}=await mount(t,{state:'daily_cap'})
  const panel=w.document.createElement('trade-market-watch-item')
  panel.innerHTML='<trade-order-panel data-testid="mw-order-panel"><button data-testid="order-panel-buy-button"><span>Buy</span> 5.00</button><button data-testid="order-panel-sell-button"><span>Sell</span> 4.95</button></trade-order-panel><div data-testid="mw-action-buttons"><button data-testid="advanced-order-button">Options</button></div><div role="dialog"><h2>Close position</h2><button data-testid="order-panel-sell-button">Sell</button></div>'
  panel.setAttribute('aria-label','Edit workspace')
  w.document.body.appendChild(panel)
  for(const ev of ['click','pointerdown','keydown','touchstart']){
    for(const el of panel.querySelectorAll('span, [data-testid=advanced-order-button]'))assert.equal(send(el,ev),false)
    assert.equal(send(panel.querySelector('[role=dialog] button'),ev),true)
  }
})

test('E8 numeric header without a demo badge still needs a verified full login',async t=>{
  const {w,send,buttons}=await mount(t,{state:'clear',ttl:5})
  const badge=w.document.querySelector('[data-testid=trading-account-demo-badge]')
  badge.remove()
  assert.equal(send(buttons[0]),true)
  w.document.querySelector('[data-testid=active-account-button]').append(' Live')
  assert.equal(send(buttons[0]),false)
})
test('E8 quote controls pause, including nested captions',async t=>{
  const {w,send}=await mount(t,{state:'cooldown'})
  const panel=w.document.createElement('trade-order-panel')
  panel.dataset.testid='mw-order-panel'
  panel.innerHTML='<button><span>SELL</span> 21.85</button><button>BUY 21.90</button><button>Advanced Order</button><button>Close position</button>'
  w.document.body.appendChild(panel)
  for(const el of panel.querySelectorAll('button:nth-child(-n+3), span'))assert.equal(send(el),false)
  assert.equal(send(panel.lastChild),true)
})

import vm from 'node:vm'
import {createHash,createHmac,webcrypto} from 'node:crypto'
const asset=name=>readFileSync(new URL('../../qa/e8-extension/'+name,import.meta.url),'utf8')
test('isolated manifest, pinned app ID, exact trial and no legacy broker permissions',()=>{
  const m=JSON.parse(asset('manifest.json'))
  const id=createHash('sha256').update(Buffer.from(m.key,'base64')).digest('hex').slice(0,32)
    .replace(/./g,c=>String.fromCharCode(97+parseInt(c,16)))
  assert.ok(readFileSync(new URL('./protection.js',import.meta.url),'utf8').includes(",e8:'"+id+"'}"))
  assert.deepEqual(m.permissions,['storage'])
  assert.deepEqual(m.host_permissions,['https://api.talitrade.com/*'])
  assert.deepEqual(m.content_scripts,[{matches:['https://mtr.e8markets.com/*'],js:['entry-guard.js'],run_at:'document_start',all_frames:true,match_origin_as_fallback:true}])
  assert.deepEqual(m.externally_connectable.matches,['https://www.talitrade.com/app'])
})
test('worker checks the full login locally, isolates senders and rejects failed decisions',async()=>{
  const id='test',key='t'.repeat(43),data={},calls=[]
  const app={url:'https://www.talitrade.com/app',origin:'https://www.talitrade.com',frameId:0}
  const page={id,url:'https://mtr.e8markets.com/app/trade',frameId:0,tab:{}}
  const pairing={type:'TALI_GUARD_PAIR',key,label:'2345'}
  let external,internal
  const chrome={runtime:{id,onMessageExternal:{addListener:fn=>external=fn},onMessage:{addListener:fn=>internal=fn}},
    storage:{local:{get:async()=>({...data}),set:async x=>Object.assign(data,x)}}}
  const binding=createHmac('sha256',key).update('guardian-e8-trial-v1/1002345').digest('hex')
  let response={state:'clear',ttl:5,binding}
  const fetch=async(url,opts)=>{
    calls.push({url,opts})
    if(response===null)throw Error()
    return {ok:true,json:async()=>response}
  }
  vm.runInNewContext(asset('background.js'),{chrome,fetch,crypto:webcrypto,URL,TextEncoder,AbortController,setTimeout,clearTimeout})
  for(const bad of [{...app,frameId:1},{...app,url:app.url+'-other'},{...app,origin:'null'}])
    assert.equal(external(pairing,bad,()=>assert.fail()),false)
  assert.equal(internal({type:'TALI_GUARD_READ'},{...page,url:'https://example.invalid'},()=>assert.fail()),false)
  assert.equal(internal({type:'TALI_API'},page,()=>assert.fail()),false)
  assert.equal((await new Promise(resolve=>external(pairing,app,resolve))).paired,true)
  const read=login=>new Promise(resolve=>internal({type:'TALI_GUARD_READ',login},page,resolve))
  const [good,bad]=await Promise.all([read('1002345'),read('2002345')])
  assert.equal(good.state,'clear')
  assert.equal(bad.state,'account')
  assert.equal(calls.length,1)
  assert.equal(calls[0].url,'https://api.talitrade.com/guardian-pro/entry/browser/state')
  assert.equal(calls[0].opts.method,'GET')
  assert.equal(calls[0].opts.credentials,'omit')
  assert.equal(calls[0].opts.redirect,'error')
  assert.equal(JSON.stringify([data,calls]).includes('1002345'),false)
  for(response of [null,{state:'clear',ttl:6,binding},{state:'off'}, {},{state:'clear',ttl:2}])
    assert.notEqual((await read('1002345')).state,'clear')
})

test('already-open new-order dialogs pause, singular existing position rows and their forms stay available',async t=>{
  const {w,send}=await mount(t,{state:'two_losses'})
  const box=w.document.createElement('div')
  w.document.body.appendChild(box)
  for(const title of ['New Order','Advanced Order','Open new position','Open Position','Pending Order','Close position','Partial close','Modify stop loss']){
    box.innerHTML='<div role="dialog"><h2>'+title+'</h2><form><button type="button">Buy</button><button type="button">Sell 21.90</button><button type="button">Confirm</button><button type="button">Cancel</button></form></div>'
    const exit=/close|modify|^open position$|^pending order$/i.test(title)
    for(const b of box.querySelectorAll('button'))assert.equal(send(b),exit||b.textContent==='Cancel',title)
    assert.equal(send(box.querySelector('form'),'submit'),exit,title)
  }
  box.innerHTML='<div role="button" data-testid="open-position-row">Buy 32.30</div><form data-testid="open-position-form"><button type="button">Confirm</button></form>'
  for(const el of box.querySelectorAll('button,div,form'))assert.equal(send(el,el.matches('form')?'submit':'click'),true)
})

test('expanded E8 ticket uses inline Market and Pending tabs with price buttons',async t=>{
  const {w,send}=await mount(t,{state:'cooldown'})
  const panel=w.document.createElement('section')
  panel.innerHTML='<div>Market Pending</div><div>Volume Risk Mode</div><div>Stop Loss Take Profit</div><div>Required margin</div><footer><button>SELL<span>20.01</span></button><button>BUY<span>20.03</span></button></footer>'
  w.document.body.appendChild(panel)
  for(const el of panel.querySelectorAll('span,button'))assert.equal(send(el),false)
  for(const button of panel.querySelectorAll('button')){
    button.setAttribute('aria-label',button.textContent.slice(0,button.textContent.startsWith('BUY')?3:4))
    button.querySelector('span').textContent=' 1 200.25 · 0.10 lots'
    assert.equal(send(button),false)
  }
  const row=w.document.createElement('button')
  row.textContent='BUY 20.03'
  w.document.body.appendChild(row)
  assert.equal(send(row),true)
})

test('E8 Pending ticket stays paused as quote movement changes Limit to Stop',async t=>{
  const {w,send}=await mount(t,{state:'daily_cap'})
  const panel=w.document.createElement('section')
  w.document.body.appendChild(panel)
  for(const left of ['LIMIT','STOP'])for(const right of ['LIMIT','STOP']){
    panel.innerHTML='<div>Market Pending</div><div>Volume Risk Mode Price</div><div>Stop Loss Take Profit</div><div>Required margin</div><footer><button>SELL '+left+'<span>22.05</span></button><button>BUY '+right+'<span>22.05</span></button></footer>'
    for(const el of panel.querySelectorAll('span,button'))assert.equal(send(el),false)
  }
  panel.innerHTML='<div role="dialog"><h2>Pending order</h2><button>Confirm</button><button>Cancel order</button></div>'
  for(const el of panel.querySelectorAll('button'))assert.equal(send(el),true)
})

test('explicit new-entry confirmations pause, ambiguous sides and protective edits remain usable',async t=>{
  const {w,send}=await mount(t,{state:'daily_cap'})
  const panel=w.document.createElement('section')
  w.document.body.appendChild(panel)
  for(const [allowed,headings] of [
    [false,['Confirm new order','Confirm a new pending order','Confirm new market order','Confirm opening a new position','Confirm new order?']],
    [true,['Confirm buy','Order confirmation','Confirm new stop loss','Confirm close position',
      'Confirm new order cancellation','Confirm new position size','Confirm new limit order price',
      'Confirm new position volume','Confirm new order changes','Modify pending order','Confirm partial close','Cancel pending order']]
  ]){
    for(const title of headings){
      panel.innerHTML='<div role="dialog"><h2>'+title+'</h2><form><button type="button"><span>Confirm</span></button><button type="button">Cancel</button></form></div>'
      const [confirm,cancel]=panel.querySelectorAll('button')
      for(const event of ['pointerdown','keydown','click']){
        assert.equal(send(confirm.firstChild,event),allowed,title)
        assert.equal(send(cancel,event),true,title)
      }
      assert.equal(send(panel.querySelector('form'),'submit'),allowed,title)
    }
  }
})
test('wording never claims more protection than the pilot has',()=>{
  const read=path=>readFileSync(new URL(path,import.meta.url),'utf8')
  const panel=read('./protection.js')
  // The panel cannot see whether a browser is paired, so it cannot say entries are paused.
  assert.match(panel,/unverified:'Data unverified · check the browser banner'/)
  assert.match(panel,/Temporary pilot limit:<\/strong> in a paired browser, entries stay paused while any position is open/)
  assert.equal(panel.split('Fast monitoring must be running.').length,3)
  assert.doesNotMatch(panel,/eight seconds old/)
  assert.match(script,/unverified:'Entries paused while a position is open or data is unverified\./)
  assert.match(read('../../extension/entry-guard.js'),/unverified:'Entries paused\. Waiting for verified data\./)
})

// ── audit F-04: the moment the user closes a trade ends any earlier clearance ──
for(const [name,html] of [['a close button','<button id="x">Close position</button>'],['close all','<button id="x">Close All</button>'],
  ['a confirmed close','<div role="dialog"><h2>Close position</h2><button id="x">Confirm</button></div>'],
  ['a reduction','<button id="x" data-testid="reduce-position-button">50%</button>']]){
  test('entries wait after '+name+', which itself always goes through',async t=>{
    const {w,buttons,send}=await mount(t,{state:'clear',ttl:5})
    w.document.body.insertAdjacentHTML('beforeend',html)
    const sent=[];w.chrome.runtime.sendMessage=async m=>{sent.push(m.type);return {state:'clear',ttl:5}}
    assert.equal(send(buttons[0]),true)
    assert.equal(send(w.document.querySelector('#x')),true)
    assert.equal(send(buttons[0]),false)
    assert.match(w.document.querySelector('[role=status]').textContent,/trade you just closed/)
    assert.equal(send(buttons[2]),true)
    assert.ok(sent.includes('TALI_GUARD_EXIT'))
  })
}
test('cancelling, stop edits and closing a panel are not exits',async t=>{
  const {w,buttons,send}=await mount(t,{state:'clear',ttl:5})
  w.document.body.insertAdjacentHTML('beforeend','<div role="dialog"><h2>Close position</h2><button id="a">Cancel</button></div><div role="dialog"><h2>Settings</h2><button id="b">Close</button></div>')
  for(const el of [buttons[3],buttons[4],w.document.querySelector('#a'),w.document.querySelector('#b')]){
    assert.equal(send(el),true)
    assert.equal(send(buttons[0]),true)
  }
})

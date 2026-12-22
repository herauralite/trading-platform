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
    const {w,buttons,send}=await mount(t,{state:'clear',ttl:8})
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
  const {w,send,buttons}=await mount(t,{state:'clear',ttl:8})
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

import test from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {JSDOM} from 'jsdom'
const script=readFileSync(new URL('../../extension/entry-guard.js',import.meta.url),'utf8')
async function mount(t,decision,paired=true){
  const dom=new JSDOM('<body><form data-testid="new-order-ticket"><button type="button"><span>Buy</span></button><button type="button">Sell</button></form><button>Close position</button><button>Cancel order</button><button>Edit stop loss</button><button>Reduce position</button></body>',{runScripts:'outside-only'})
  t.after(()=>dom.window.close())
  const w=dom.window
  w.chrome={storage:{local:{get:async()=>paired?{tali_guard_lease:'stub'}:{}},onChanged:{addListener(){}}},
    runtime:{sendMessage:async()=>decision}}
  w.eval(script)
  await new Promise(r=>setTimeout(r,0))
  const send=(target,type='click')=>target.dispatchEvent(new w.KeyboardEvent(type,{bubbles:true,cancelable:true,key:'Enter'}))
  return {w,buttons:[...w.document.querySelectorAll('button')],send}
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
  const dom=new JSDOM(readFileSync(new URL('../../extension/popup.html',import.meta.url),'utf8'),{runScripts:'outside-only'})
  t.after(()=>dom.window.close())
  const w=dom.window
  const state={tali_guard_lease:'test-grant',tali_guard_label:'1234',other:'preserve'}
  w.chrome={storage:{local:{get:async()=>({...state}),remove:async keys=>keys.forEach(k=>delete state[k])}}}
  w.eval(readFileSync(new URL('../../extension/popup.js',import.meta.url),'utf8'))
  await new Promise(r=>setTimeout(r,0))
  assert.ok(w.document.querySelector('#unpair').disabled)
  w.document.querySelector('#confirm').click()
  w.document.querySelector('#unpair').click()
  await new Promise(r=>setTimeout(r,0))
  assert.deepEqual(state,{other:'preserve'})
  assert.match(w.document.querySelector('#status').textContent,/blocking is off/)
})

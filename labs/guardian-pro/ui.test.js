'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const { JSDOM, VirtualConsole } = require(require.resolve('jsdom',{paths:[require('node:path').join(__dirname,'../../frontend')]}))
const { replay } = require('./replay')
const html = require('./build')
const { cases } = require('./scenarios')

function start(t){
 const errors=[]
 const dom=new JSDOM(html,{url:'https://offline.example.test/',runScripts:'dangerously',
  virtualConsole:new VirtualConsole().on('jsdomError',e=>errors.push(e.message)),
  beforeParse(win){
   win.HTMLElement.prototype.scrollIntoView=()=>{}
   win.HTMLDialogElement.prototype.showModal=function(){this.open=true}
   win.HTMLDialogElement.prototype.close=function(){this.open=false}
  }})
 const w=dom.window,$=id=>w.document.getElementById(id)
 t.after(()=>{w.close();assert.deepEqual(errors,[])})
 function click(...keys){for(const k of keys)$(k).click()}
 function change(k,v,type='change'){$(k).value=v;$(k).dispatchEvent(new w.Event(type))}
 return {$,click,change,seek:v=>change('scrub',v,'input')}
}

test('Rule scope, explicit consent, pause, reset, downgrade and account switching',t=>{
 const {$,click,change,seek}=start(t)
 assert.match($('mode').textContent,/example/)
 click('start','d-trail','d-protect')
 assert.ok($('next').disabled)
 click('d-protect','next')
 assert.equal($('move'),null)
 assert.ok($('confirm').disabled)
 click('exit','confirm','kill')
 assert.match($('mode').textContent,/Paused/)
 click('kill','lift')
 assert.match($('mode').textContent,/Paused/)
 click('toggle')
 assert.match($('mode').textContent,/Armed/)
 change('scenario','limit')
 seek(7)
 click('access','revoke')
 assert.match($('mode').textContent,/Paused/)
 seek(30)
 assert.match($('caption').textContent,/reached the loss floor/)
 change('account','summit')
 assert.match($('mode').textContent,/Paused/)
 click('plan','free')
 assert.match($('mode').textContent,/Free/)
})
test('Browser paper outcomes agree with permissioned SQLite runs across all fixtures',t=>{
 const {$,click,change,seek}=start(t)
 for(const account of ['alpine','summit']){
  change('account',account)
  for(const side of ['long','short']){
   click(side)
   for(const scenario of Object.keys(cases)){
    change('scenario',scenario)
    click('start','next','move','exit','confirm')
    seek(100)
    const result=replay({scenario,account,side,tier:'pro'})
    const free=replay({scenario,account,side,tier:'free'})
    const number=v=>Math.sign(v)*Math.abs(v/100)
    const val=e=>Number(e.textContent.replace('−','-').replace(/[^0-9.-]/g,''))
    assert.equal(val($('pnl')),number(result.pnlCents),scenario)
    assert.equal(val($('compare').querySelector('b')),number(free.pnlCents),scenario)
   }
  }
 }
})
test('A feed interruption requires manual recovery and never loses the old stop',t=>{
 const {$,click,change,seek}=start(t)
 change('scenario','outage')
 seek(10)
 const before=$('stop').textContent
 seek(13)
 assert.equal($('stop').textContent,before)
 assert.ok($('toggle').disabled)
 seek(19)
 assert.match($('mode').textContent,/Paused/)
 click('toggle')
 assert.match($('mode').textContent,/Armed/)
})
test('No remote resources, account secrets or external form actions',t=>{
 const {$}=start(t)
 const doc=$('art').ownerDocument
 assert.equal(doc.querySelectorAll('a,script[src],link,img[src],iframe,form,input[type=password]').length,0)
 assert.match(html,/connect-src 'none'/)
})

test('Free, paused and single-scope plans do not advertise active limit exits',t=>{
 const {$,click}=start(t)
 const inactive=()=>{
  assert.equal($('trigger').textContent,'Auto-exit off')
  assert.ok($('threshold').hidden)
  assert.equal($('lineLegend').textContent,'Loss floor')
 }
 click('plan','free')
 inactive()
 assert.equal($('stopLegend').textContent,'Venue stop')
 assert.match($('caption').textContent,/Monitoring only/)
 click('start','d-protect','next')
 assert.match($('dialog').textContent,/all long and short replays/)
 click('move','confirm')
 inactive()
 assert.equal($('stopLegend').textContent,'Trailing stop')
 click('toggle')
 inactive()
 assert.equal($('stopLegend').textContent,'Venue stop')
})

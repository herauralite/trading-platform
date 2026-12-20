'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const root = join(__dirname,'../../frontend')
const {JSDOM,VirtualConsole} = require(require.resolve('jsdom',{paths:[root]}))
const read = name => readFileSync(join(root,'guardian-pro',name),'utf8')

function host(t) {
 const shell = read('shell.html').replace('</dialog>',()=>read('controls.html')+'</dialog>')
 const errors=[]
 const dom = new JSDOM('<div id="gate" style="display:none"></div><span id="tbAcctId"></span><button id="profileSignOut"></button>'+
  '<div id="challengeBlock"></div><div id="rulesSheet"><div id="rulesBody"></div></div><div id="mtApiPanel"></div>'+
  read('entry.html')+shell,{url:'https://app.invalid/',runScripts:'outside-only',pretendToBeVisual:true,
   virtualConsole:new VirtualConsole().on('jsdomError',e=>errors.push(e.message))})
 const w=dom.window, $=id=>w.document.getElementById(id)
 w.HTMLDialogElement.prototype.showModal=function(){this.open=true}
 w.HTMLDialogElement.prototype.close=function(){this.open=false}
 const timers=new Map()
 w.setInterval=(fn,ms)=>{timers.set(fn,ms);return fn}
 w.clearInterval=fn=>timers.delete(fn)
 let now=Date.now(),token='private-preview-subject'
 w.Date.now=()=>now
 const trade={id:'one',symbol:'US30',side:'BUY',open_price:'42800',current_price:'42826',sl_price:'42740'}
 const data={mode:'paper',currency:'USD',connection_id:7,equity_cents:1000000,daily_room_cents:10000,overall_room_cents:50000,warning:null}
 const card={id:7,account_key:'mtapi:7',status:'active',masked_login:'…1001'}
 w.activeAcct='mtapi:7'
 w.TaliMatchTrader={cardFor:()=>card,snapshotFor:()=>{
  const stamp=new Date(now).toISOString()
  return {connection:card,server_time:stamp,freshness:{positions:{last_success_at:stamp,is_stale:false,status:'fresh'}},positions:[trade]}
 }}
 w.getSessionToken=()=>token
 w.TaliApiBase={resolveApiBase:()=>''}
 w.fetch=async(path,opts)=>{
  if(!path.endsWith('/7/guardian-pro')||opts.headers.Authorization!=='Bearer private-preview-subject'||opts.method!=='GET') errors.push('request')
  return {status:200,ok:true,json:async()=>({...data,expires_at:new Date(now+60000).toISOString()})}
 }
 w.eval(read('host.js').replace('/* WATCH */',()=>read('watch.js')).replace('/* PAPER_DOCUMENT */null',()=>JSON.stringify(require('./build'))))
 t.after(()=>{w.close();assert.deepEqual(errors,[])})
 const click=(...ids)=>ids.forEach(id=>$(id).click())
 const flush=()=>new Promise(resolve=>setImmediate(resolve))
 return {$,w,trade,data,click,flush,open:async()=>{click('gpLimits');await flush()},
  tick:async()=>{now+=10500;for(const fn of [...timers.keys()])await fn()}}
}
test('A valid watch still flags a $4.99 reading below the $5 setup minimum',async t=>{
 const {open,click,$,tick,data}=host(t)
 await open()
 $('gpBuffer').value='500'
 click('gpNext','gpMove','gpExit','gpConfirm')
 assert.match($('gpLimits').textContent,/Paper stop 42814/)
 data.daily_room_cents=499
 data.equity_cents-=9501
 data.overall_room_cents-=9501
 await tick()
 assert.match($('gpLimits').textContent,/exit threshold reached/)
 await tick()
 assert.match($('gpLimits').textContent,/No order sent/)
})
test('A new ticket between consent review and confirmation requires a fresh review',async t=>{
 const {open,click,$,trade}=host(t)
 await open()
 click('gpNext','gpMove','gpExit')
 trade.id='replacement'
 click('gpConfirm')
 assert.match($('guardianProStatus').textContent,/Position changed/)
 assert.equal($('gpMove').checked,false)
 assert.equal($('gpConfirm').disabled,true)
 assert.doesNotMatch($('gpLimits').textContent,/Paper stop/)
})
test('Account switch erases watch data before a replacement position card paints',async t=>{
 const {open,click,$,w,flush}=host(t)
 await open()
 click('gpNext','gpMove','gpExit','gpConfirm')
 assert.match($('gpLimits').textContent,/Paper stop 42814/)
 w.activeAcct='mtapi:8'
 $('mtApiPanel').innerHTML='<div id="mtApiPositions"><table></table></div>'
 await flush()
 for(const id of ['gpLimits','gpPositions','gpRules','guardianProRow']) assert.doesNotMatch($(id).textContent,/42814|\$100 left/)
})
test('No ticket means no automatic trailing consent. Limit-only mode remains usable.',async t=>{
 const {open,click,$,w}=host(t)
 w.TaliMatchTrader.snapshotFor=()=>undefined
 await open()
 assert.equal($('gpTrail').checked,false)
 click('gpNext','gpExit','gpConfirm')
 assert.match($('gpLimits').textContent,/\$100 left/)
 Object.defineProperty(w.document,'hidden',{value:true})
 w.document.dispatchEvent(new w.Event('visibilitychange'))
 assert.match($('gpLimits').textContent,/paused/)
})
test('Offline or wrong account falls back to a net-isolated example, never watch approval',async t=>{
 const {open,click,$,data}=host(t)
 data.connection_id=19
 await open()
 click('gpNext')
 const frame=$('guardianProFrame')
 assert.doesNotMatch(frame.getAttribute('sandbox'),/allow-same-origin/)
 assert.doesNotMatch(frame.srcdoc,/private-preview-subject|1000000,"dayFloor"/)
 assert.match(frame.srcdoc,/connect-src 'none'/)
 assert.ok($('gpConfirm').disabled)
})

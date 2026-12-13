// Real-browser presentation smoke: exact app.html, loopback fixtures, never production.
// Usage: node scripts/qa/premium_browser_check.mjs /path/to/chrome
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'

const chrome = process.argv[2]
if (!chrome) throw new Error('Pass an installed Chromium executable')
const root = fileURLToPath(new URL('../../', import.meta.url))
const pause = ms => new Promise(resolve => setTimeout(resolve, ms))
async function until(fn, label, ms=18000) {
  const end = Date.now()+ms
  let last
  while(Date.now()<end) {
    try { last=await fn(); if(last) return last } catch(e) { last=e.message }
    await pause(150)
  }
  throw Error(label+' timed out: '+String(last).slice(0,160))
}
const profile = await mkdtemp(join(tmpdir(),'tali-premium-'))
let server, browser, ws, lines, origin, sessionId
let count=0
function pass(label) { count++; console.log('PASS '+label) }
const pending=new Map()
let seq=0
function send(method,params={},session=sessionId) {
  const id=++seq
  return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>{pending.delete(id);reject(Error('CDP timeout: '+method))},12000)
    pending.set(id,m=>{clearTimeout(timer);m.error?reject(Error(method+': '+m.error.message)):resolve(m.result)})
    ws.send(JSON.stringify({id,method,params,...(session?{sessionId:session}:{})}))
  })
}
async function evaluate(expression) {
  const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true})
  if(r.exceptionDetails)throw Error(r.exceptionDetails.text)
  return r.result.value
}
async function click(selector) {
  const q=JSON.stringify(selector)
  const point=await evaluate('(function(){const e=document.querySelector('+q+');if(!e)return null;e.scrollIntoView({block:"center",inline:"nearest",behavior:"instant"});const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;const hit=document.elementFromPoint(x,y);return r.width>0&&r.height>0&&x>=0&&y>=0&&x<innerWidth&&y<innerHeight&&hit&&(hit===e||e.contains(hit))?{x,y}:null})()')
  assert.ok(point,'visible, unobstructed control: '+selector)
  await send('Input.dispatchMouseEvent',{type:'mousePressed',...point,button:'left',clickCount:1})
  await send('Input.dispatchMouseEvent',{type:'mouseReleased',...point,button:'left',clickCount:1})
}
async function navigate(path) {
  const url=origin+path
  await send('Page.navigate',{url})
  await until(()=>evaluate('location.href==='+JSON.stringify(url)+'&&document.readyState==="complete"'),path)
}
async function layout(label,selector) {
  const state=await evaluate('(function(){const e=document.querySelector('+JSON.stringify(selector)+');if(!e)return null;const r=e.getBoundingClientRect();return {viewport:innerWidth,document:document.documentElement.scrollWidth,visible:r.width>0&&r.height>0,left:r.left,right:r.right}})()')
  assert.ok(state?.visible,label+' visible')
  assert.ok(state.document<=state.viewport+2,label+' document overflow '+JSON.stringify(state))
  assert.ok(state.left>=-2&&state.right<=state.viewport+2,label+' content outside viewport '+JSON.stringify(state))
  pass(label)
}
const errors=[]
try {
  server=spawn(process.execPath,[join(root,'frontend/preview/server.mjs')],{env:{...process.env,PREVIEW_PORT:'0'},stdio:['ignore','pipe','inherit']})
  lines=createInterface({input:server.stdout})
  origin=await new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>reject(Error('Preview startup timeout')),10000)
    server.once('error',reject)
    server.once('exit',n=>reject(Error('Preview exited '+n)))
    lines.on('line',line=>{const match=line.match(/http:\/\/127\.0\.0\.1:\d+/);if(match){clearTimeout(timer);resolve(match[0])}})
  })
  assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/)
  browser=spawn(chrome,['--headless=new','--no-first-run','--disable-extensions','--disable-background-networking','--disable-component-update','--disable-sync','--disable-dev-shm-usage','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost','--remote-debugging-address=127.0.0.1','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],{stdio:'ignore'})
  const port=await until(async()=>Number((await readFile(join(profile,'DevToolsActivePort'),'utf8')).split('\n')[0]),'Chrome startup')
  const meta=await (await fetch('http://127.0.0.1:'+port+'/json/version')).json()
  ws=new WebSocket(meta.webSocketDebuggerUrl)
  await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject})
  ws.onmessage=e=>{
    const m=JSON.parse(e.data)
    if(m.id&&pending.has(m.id)){const done=pending.get(m.id);pending.delete(m.id);done(m);return}
    if(m.sessionId!==sessionId)return
    if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails.text)
    if(m.method==='Fetch.requestPaused'){
      const u=new URL(m.params.request.url)
      const local=u.origin===origin||['data:','blob:','about:'].includes(u.protocol)
      send(local?'Fetch.continueRequest':'Fetch.failRequest',{requestId:m.params.requestId,...(local?{}:{errorReason:'BlockedByClient'})}).catch(e=>errors.push(e.message))
    }
  }
  const {targetId}=await send('Target.createTarget',{url:'about:blank'},null)
  ;({sessionId}=await send('Target.attachToTarget',{targetId,flatten:true},null))
  await send('Page.enable')
  await send('Runtime.enable')
  await send('Fetch.enable',{patterns:[{urlPattern:'*'}]})
  await send('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]})
  for(const [w,h] of [[360,800],[390,844],[834,1112],[1180,820],[1440,900]]) {
    await send('Emulation.setDeviceMetricsOverride',{width:w,height:h,deviceScaleFactor:1,mobile:false})
    await navigate('/app?preview=positions')
    await until(()=>evaluate('getComputedStyle(document.querySelector("#gate")).display==="none"&&/Northbridge Funded/.test(document.querySelector("#tbAcctName").textContent)&&/synced/i.test(document.querySelector("#tb-status").textContent)&&document.querySelectorAll(".meter").length>0'),w+' positions ready')
    assert.ok(await evaluate('Array.from(document.styleSheets).some(s=>s.href&&s.href.endsWith("/tali-premium.css")&&s.cssRules.length>0)'),'premium CSS loaded')
    await layout(w+' dashboard','#page-dash')
    await layout(w+' risk disclosure','#apiAlertCapability')
    assert.ok(await evaluate('getComputedStyle(document.querySelector("#ovBalance")).fontVariantNumeric.includes("tabular-nums")'),'financial typography')
    assert.ok(await evaluate('document.querySelector("#ovBalance").textContent.includes("51,325.40")'),'fixture balance preserved')
    assert.equal(await evaluate('getComputedStyle(document.querySelector(".bnav")).flexDirection'),w>=1120?'column':'row')
    pass(w+' typography, fixture balance and navigation layout')
    await click('#btnAccounts')
    await until(()=>evaluate('document.querySelector("#acct-sheet").classList.contains("open")'),'switcher open')
    await pause(300)
    await layout(w+' account sheet','#acct-sheet')
    await click('#acctSheetClose')
    await until(()=>evaluate('!document.querySelector("#acct-sheet").classList.contains("open")'),'switcher close')
    await pause(350)
    await click('.bnav-item[data-page="analytics"]')
    await until(()=>evaluate('document.querySelector("#page-analytics").classList.contains("active")'),'analytics')
    await layout(w+' analytics','#page-analytics')
    await click('.bnav-item[data-page="challenges"]')
    await until(()=>evaluate('document.querySelector("#page-challenges").classList.contains("active")'),'challenges')
    await layout(w+' challenges','#page-challenges')
    await click('#btnProfile')
    await until(()=>evaluate('document.querySelector("#page-account").classList.contains("active")'),'profile')
    await layout(w+' profile','#page-account')
    for(const file of ['landing.html','privacy.html','404.html']) {
      await navigate('/'+file)
      assert.ok(await evaluate('Array.from(document.styleSheets).some(s=>s.href&&s.href.endsWith("/tali-premium-public.css")&&s.cssRules.length>0)'),'public stylesheet loaded')
      await layout(w+' '+file,'main')
    }
  }
  for(const scenario of ['unconfirmed','rules-error','empty']) {
    await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:false})
    await navigate('/app?preview='+scenario)
    await until(()=>evaluate('getComputedStyle(document.querySelector("#gate")).display==="none"&&document.querySelector("#page-dash").classList.contains("active")'),scenario+' signed in fixture')
    await pause(1000)
    await layout('390 '+scenario,'#page-dash')
  }
  assert.deepEqual(errors,[],'uncaught browser errors')
  console.log(count+' real-browser premium smoke checks passed; external page requests blocked; synthetic loopback only.')
} finally {
  ws?.close()
  browser?.kill()
  server?.kill()
  lines?.close()
  await pause(500)
  await rm(profile,{recursive:true,force:true,maxRetries:3,retryDelay:100}).catch(()=>{})
}

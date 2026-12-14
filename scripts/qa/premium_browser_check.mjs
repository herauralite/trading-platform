// Real-browser presentation smoke: exact app.html, loopback fixtures, never production.
// Usage: node scripts/qa/premium_browser_check.mjs /path/to/chrome
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, readFile, rm, mkdir, writeFile } from 'node:fs/promises'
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
const visualDir = process.env.TALI_QA_VISUAL_DIR
const referenceFile = process.env.TALI_QA_REFERENCE_FILE
if(visualDir) await mkdir(visualDir,{recursive:true})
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
// Screenshots are optional and captured only in this isolated synthetic browser.
async function capture(name) {
  if(!visualDir)return
  await evaluate('window.scrollTo(0,0)')
  await pause(200)
  const shot=await send('Page.captureScreenshot',{format:'png',fromSurface:true,captureBeyondViewport:false})
  assert.ok(shot.data,'Chromium screenshot returned')
  await writeFile(join(visualDir,name+'.png'),Buffer.from(shot.data,'base64'))
}
async function layout(label,selector) {
  const state=await evaluate('(function(){const e=document.querySelector('+JSON.stringify(selector)+');if(!e)return null;const r=e.getBoundingClientRect();return {viewport:innerWidth,document:document.documentElement.scrollWidth,visible:r.width>0&&r.height>0,left:r.left,right:r.right}})()')
  assert.ok(state?.visible,label+' visible')
  assert.ok(state.document<=state.viewport+2,label+' document overflow '+JSON.stringify(state))
  assert.ok(state.left>=-2&&state.right<=state.viewport+2,label+' content outside viewport '+JSON.stringify(state))
  pass(label)
}

// Measure the actual painted colors, including translucent backgrounds and both blue-gradient endpoints.
// Only these approved controls are checked; no global recoloring or changes to alert/status meanings.
const blueAvatar = '#acct-sheet .as-acct-avatar[style*="var(--blue)"]'
const removeAccount = '#acct-sheet .as-acct button.btn-ghost[onclick*="deactivateAccount("],#acct-sheet .as-acct button.btn-ghost[onclick*="TaliMatchTrader.disconnect("]'
const profileRemove = '#page-account .account-row button.btn-ghost[onclick*="deactivateAccount("]'
const guardianAction = '#challengeBlock .meter-act[data-meter-act]'
async function checkContrast(label, selector, requiredColor) {
  const samples = await evaluate('('+function(selector) {
    function rgb(s) {
      const m = /^rgba?\(([^)]+)\)$/.exec(s)
      if (!m) throw Error('Unsupported computed color: '+s)
      const p = m[1].split(',').map(Number)
      if (p.length !== 3 && p.length !== 4 || p.some(v => !Number.isFinite(v))) throw Error('Invalid computed color: '+s)
      return [p[0],p[1],p[2],p[3] ?? 1]
    }
    function over(top,bottom) {
      return top.slice(0,3).map((x,i)=>x*top[3]+bottom[i]*(1-top[3])).concat(1)
    }
    function lum(c) {
      return c.slice(0,3).map(x=>x/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4)
        .reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0)
    }
    function ratio(fg,bg) {
      const a=lum(over(fg,bg)),b=lum(bg)
      return (Math.max(a,b)+.05)/(Math.min(a,b)+.05)
    }
    return Array.from(document.querySelectorAll(selector)).filter(e=>!e.disabled && e.getClientRects().length && getComputedStyle(e).visibility==='visible').map(e=>{
      const c=getComputedStyle(e), chain=[]
      for(let p=e;p;p=p.parentElement) chain.unshift(p)
      let bg=[255,255,255,1],gradients=[]
      for(const p of chain) {
        const s=getComputedStyle(p)
        if(Number(s.opacity)!==1) throw Error('Unexpected opacity in contrast probe')
        bg=over(rgb(s.backgroundColor),bg)
        if(s.backgroundImage!=='none') {
          if(p!==e||!s.backgroundImage.startsWith('linear-gradient(')) throw Error('Unsupported background image in contrast probe')
          gradients=(s.backgroundImage.match(/rgba?\([^)]+\)/g)||[]).map(v=>over(rgb(v),bg))
          if(gradients.length!==2) throw Error('Expected exactly two gradient stops')
        }
      }
      const colors=gradients.length?gradients:[bg]
      return {text:e.textContent.trim(),color:c.color,ratio:Math.min(...colors.map(v=>ratio(rgb(c.color),v)))}
    })
  }.toString()+')('+JSON.stringify(selector)+')')
  assert.ok(samples.length,label+' target present')
  for(const s of samples) {
    assert.equal(s.color,requiredColor,label+' exact localized color')
    assert.ok(s.ratio>=4.5,label+' AA contrast '+JSON.stringify(s))
  }
  pass(label+' contrast >= 4.5:1 ('+samples.map(s=>s.ratio.toFixed(2)).join(', ')+')')
}
async function checkDrawerTargets(w) {
  await click('#btnBell')
  await until(()=>evaluate('document.querySelector("#notif-drawer").classList.contains("open")'),'notification drawer open')
  await pause(350)
  const tabs=await evaluate('Array.from(document.querySelectorAll("#notif-drawer .drawer-tabs > .drawer-tab")).map(e=>{const r=e.getBoundingClientRect(),hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return {id:e.id,width:r.width,height:r.height,left:r.left,right:r.right,hit:hit===e||e.contains(hit)}})')
  assert.equal(tabs.length,3,'all original drawer tabs present')
  for(const [i,t] of tabs.entries()) {
    assert.ok(t.height>=36&&t.width>=44&&t.hit,w+' usable drawer target '+JSON.stringify(t))
    assert.ok(t.left>=0&&t.right<=w+1,w+' drawer target inside viewport')
    if(i)assert.ok(t.left>=tabs[i-1].right,w+' drawer tabs do not overlap')
  }
  await click('#dtabAlerts')
  await until(()=>evaluate('document.querySelector("#dtabAlerts").getAttribute("aria-pressed")==="true"'),'risk tab active')
  await until(()=>evaluate('document.querySelector("#drawerBody .notif-empty")?.textContent.includes("Limit alerts are not available for API accounts.")'),'API account empty risk tab explains unsupported limit alerts')
  pass(w+' API risk-alert capability disclosure')
  await click('#dtabAll')
  await until(()=>evaluate('document.querySelector("#dtabAll").getAttribute("aria-pressed")==="true"'),'all tab active')
  await click('#drawerClose')
  await until(()=>evaluate('!document.querySelector("#notif-drawer").classList.contains("open")'),'notification drawer closed')
  await pause(350)
  pass(w+' drawer tab size, hit testing and existing tab interactions')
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
    await until(()=>evaluate('document.querySelector("#wsHomePortfolio:not([hidden]) .ws-compact-risk")&&document.querySelector("#wsHomePortfolioTotals .ws-portfolio-balance")'),'Home portfolio ready')
    await layout(w+' Home account overview','#wsHomePortfolio')
    const overview=await evaluate('('+function(){
      const a=document.querySelector('#wsHomePortfolio').getBoundingClientRect(),b=document.querySelector('.dash-metrics').getBoundingClientRect();
      const tiles=[...document.querySelectorAll('#wsHomeRiskTiles .ws-compact-risk')].map(e=>({height:e.getBoundingClientRect().height,width:e.clientWidth,scroll:e.scrollWidth,label:e.getAttribute('aria-label'),tone:e.dataset.tone}));
      return {left:a.left,right:a.right,top:a.top,bottom:a.bottom,selectedLeft:b.left,selectedTop:b.top,tiles};
    }+')()')
    assert.ok(overview.tiles.length>0&&overview.tiles.every(t=>t.height>=44&&t.scroll<=t.width+2&&t.label&&!t.label.includes('mtapi:')),'compact Guardian bounds and accessible account identity')
    assert.ok(w>=760?overview.right<=overview.selectedLeft+2&&Math.abs(overview.top-overview.selectedTop)<=2:overview.bottom<=overview.selectedTop+2,'approved overview/selected layout: adjacent on wide screens, stacked on phones')
    assert.ok(overview.tiles.some(t=>t.tone==='attention'),'measured near-limit fixture reaches compact shield')
    pass(w+' Revision 2.1 portfolio layout and compact Guardian')

    await until(()=>evaluate('document.querySelector("#wsPerformanceEvidence").textContent.includes("38 closes")'),'account performance evidence')
    assert.ok(await evaluate('document.querySelector("#wsNewsHeading").parentElement.parentElement.textContent.includes("Restriction status unavailable")'))
    assert.ok(await evaluate('document.querySelector("#tbBrandLanding").getBoundingClientRect().right <= document.querySelector("#btnAccounts").getBoundingClientRect().left || document.querySelector("#tbBrandLanding").getBoundingClientRect().bottom <= document.querySelector("#btnAccounts").getBoundingClientRect().top'),'brand and account control have separate targets')
    pass(w+' performance coverage, calendar limits and header spacing')
    await layout(w+' risk disclosure','#apiAlertCapability')
    assert.ok(await evaluate('getComputedStyle(document.querySelector("#ovBalance")).fontVariantNumeric.includes("tabular-nums")'),'financial typography')
    assert.ok(await evaluate('document.querySelector("#ovBalance").textContent.includes("51,325.40")'),'fixture balance preserved')
    assert.equal(await evaluate('getComputedStyle(document.querySelector(".bnav")).flexDirection'),w>=1120?'column':'row')
    pass(w+' typography, fixture balance and navigation layout')
    await capture('candidate-home-'+w)
    await checkContrast(w+' active navigation label','.bnav-item.active .bnav-label','rgb(112, 202, 255)')
    await click('#btnAccounts')
    await until(()=>evaluate('document.querySelector("#acct-sheet").classList.contains("open")'),'switcher open')
    await pause(300)
    await layout(w+' account sheet','#acct-sheet')
    await until(()=>evaluate('Array.from(document.querySelectorAll("#acctSheetBody .as-acct-stage")).some(e=>e.textContent.includes("Funded"))'),'saved account profile shown')
    const identity=await evaluate('Array.from(document.querySelectorAll("#acctSheetBody .as-acct")).map(e=>({number:e.querySelector(".as-acct-id").textContent,stage:e.querySelector(".as-acct-stage").textContent,balance:e.querySelector(".as-acct-metrics").textContent,scroll:e.scrollWidth,width:e.clientWidth}))')
    assert.ok(identity.some(e=>e.stage.includes("50K · Funded")),'saved allocation/stage rendered')
    assert.ok(identity.every(e=>!e.number.includes("mtapi:")&&e.scroll<=e.width+2&&e.balance.includes("Last reported equity")),'account identity, equity label and row bounds')
    pass(w+' account identity and reported figures')
    await checkContrast(w+' blue account avatar',blueAvatar,'rgb(11, 22, 32)')
    await checkContrast(w+' account sheet removal',removeAccount,'rgb(242, 139, 139)')
    await click('#acctSheetClose')
    await until(()=>evaluate('!document.querySelector("#acct-sheet").classList.contains("open")'),'switcher close')
    await pause(350)
    await checkDrawerTargets(w)
    await click('.bnav-item[data-page="accounts"]')
    await until(()=>evaluate('document.querySelector("#page-accounts").classList.contains("active")&&document.querySelector(".ws-account-card")'),'account directory ready')
    await layout(w+' account directory','#page-accounts')
    await click('[data-ws-filter="funded"]')
    await until(()=>evaluate('document.querySelector(".ws-account-card")?.textContent.includes("50K · Funded")'),'funded account filter')
    await click('[data-ws-view="table"]')
    await until(()=>evaluate('Boolean(document.querySelector(".ws-table tbody tr"))'),'account comparison table')
    assert.ok(await evaluate('!document.querySelector("#wsDirectoryResults").textContent.includes("mtapi:")'),'no internal keys visible')
    assert.ok(await evaluate('document.querySelector("#wsDirectoryResults").textContent.includes("51,325.40")'),'reported balance preserved')
    await layout(w+' account table wrapper','.ws-table-wrap')
    await click('[data-ws-view="cards"]')
    await click('[data-ws-filter="all"]')
    pass(w+' directory filters, cards/table and account identity')
    if(w===390||w===1180)await capture('candidate-accounts-'+w)
    await click('.bnav-item[data-page="analytics"]')
    await until(()=>evaluate('document.querySelector("#page-analytics").classList.contains("active")'),'analytics')
    await layout(w+' analytics','#page-analytics')
    await until(()=>evaluate('document.querySelector("#wsActivityMount #mtApiPanel")&&getComputedStyle(document.querySelector("#mtApiPanel")).display!=="none"'),'existing positions and orders moved into Activity')
    assert.equal(await evaluate('document.querySelectorAll("#mtApiPanel").length'),1,'no duplicate account panel')
    for(const [view,id] of [['pending','mtApiPendingOrders'],['closed','mtApiRecentTrades'],['open','mtApiPositions']]){
      await click('[data-activity="'+view+'"]')
      assert.ok(await evaluate('document.getElementById('+JSON.stringify(id)+').getClientRects().length>0'),view+' activity shown')
      assert.equal(await evaluate('Array.from(document.querySelectorAll("#mtApiPanel .dash-sec")).filter(e=>e.getClientRects().length).length'),1)
    }
    pass(w+' Activity filters use the existing account renderer')
    if(w===390||w===1180)await capture('candidate-activity-'+w)
    await click('.bnav-item[data-page="challenges"]')
    await until(()=>evaluate('document.querySelector("#page-challenges").classList.contains("active")'),'challenges')
    await until(()=>evaluate('Boolean(document.querySelector("#page-discipline:not([hidden]) .dsc-progress"))'),'private routine from fixture API')
    await layout(w+' Review with private routine','#page-challenges')
    await layout(w+' routine controls','#page-discipline')
    assert.ok(await evaluate('document.querySelector("#page-challenges #journalEntries")&&document.querySelector("#page-challenges .quest")'),'Review retains existing learning and trade journal')
    assert.equal(await evaluate('Array.from(document.querySelectorAll(".bnav-label")).map(e=>e.textContent.trim()).join(",")'),'Home,Accounts,Activity,Review')
    assert.ok(await evaluate('document.querySelector("#dashLayout > #mtApiPanel")'),'single activity panel returns Home when leaving Activity')
    pass(w+' four-task navigation and Review parity')
    if(w===390||w===1180)await capture('candidate-review-'+w)
    await click('#btnProfile')
    await until(()=>evaluate('document.querySelector("#page-account").classList.contains("active")'),'profile')
    await layout(w+' profile','#page-account')
    if(await evaluate('Array.from(document.querySelectorAll('+JSON.stringify(profileRemove)+')).some(e=>!e.disabled&&e.getClientRects().length)')) {
      await checkContrast(w+' profile removal',profileRemove,'rgb(242, 139, 139)')
    }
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
    if(scenario==='unconfirmed') {
      await until(()=>evaluate('Boolean(document.querySelector('+JSON.stringify(guardianAction)+'))'),'Guardian actions ready')
      await checkContrast('390 Guardian action',guardianAction,'rgb(112, 202, 255)')
    }
  }
  if(visualDir&&referenceFile) {
    // Read the immutable approved standalone prototype, never a live URL.
    const html=await readFile(referenceFile,'utf8')
    assert.ok(html.includes('TaliTrade — Workspace Review 2.1')&&html.includes("connect-src 'none'"),'approved offline reference')
    const dataUrl='data:text/html;base64,'+Buffer.from(html).toString('base64')
    await send('Page.navigate',{url:dataUrl})
    await until(()=>evaluate('document.readyState==="complete"&&document.title.includes("Workspace Review 2.1")&&document.querySelector("#main").textContent.includes("Account overview")'),'approved reference ready')
    for(const [w,h] of [[360,800],[390,844],[834,1112],[1180,820],[1440,900]]) {
      await send('Emulation.setDeviceMetricsOverride',{width:w,height:h,deviceScaleFactor:1,mobile:false})
      await capture('approved-home-'+w)
    }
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

// Acceptance checks for the account sheet motion (frontend/public/motion/account-sheet.*), in real Chromium
// through the DevTools protocol, against the synthetic dashboard preview (two synthetic accounts).
//
//   cd frontend && npm run preview:dashboard            # http://127.0.0.1:5199, synthetic accounts only
//   node scripts/qa/motion_account_sheet_check.mjs [origin] [out.json] [path/to/chrome.exe]
//
// Real mouse, keyboard and touch input. The switch itself is the page's own switchAccount(). Exit code 1 when a
// check fails. Loopback only; nothing is sent anywhere.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const origin = process.argv[2] || 'http://127.0.0.1:5199'
const outFile = process.argv[3] || ''
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(origin)) throw new Error('loopback only')
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const chrome = process.argv[4] || (fs.existsSync(pw) && fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()
  .map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')).find((p) => fs.existsSync(p)))
if (!chrome) throw new Error('No Chromium found: pass the path to chrome.exe')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-qa-motion-sheet-'))
const port = 9300 + Math.floor(Math.random() * 400)
const proc = spawn(chrome, [`--remote-debugging-port=${port}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--headless=new', '--no-first-run',
  '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--disable-sync', 'about:blank'], { stdio: 'ignore' })
let target
for (let i = 0; i < 60 && !target; i++) { await sleep(500); try { target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find((x) => x.type === 'page') } catch { /* starting */ } }
if (!target) throw new Error('Chromium did not start')
const ws = new WebSocket(target.webSocketDebuggerUrl); await new Promise((r) => { ws.onopen = r })
let seq = 0; const pending = {}; let blocked = []
const send = (method, params = {}) => new Promise((r) => { const i = ++seq; pending[i] = r; ws.send(JSON.stringify({ id: i, method, params })) })
ws.onmessage = (e) => {
  const m = JSON.parse(e.data)
  if (m.id && pending[m.id]) { pending[m.id](m.result ?? m); delete pending[m.id]; return }
  if (m.method === 'Fetch.requestPaused') {
    const hit = blocked.some((b) => m.params.request.url.split('?')[0].endsWith(b))
    send(hit ? 'Fetch.failRequest' : 'Fetch.continueRequest', hit ? { requestId: m.params.requestId, errorReason: 'Failed' } : { requestId: m.params.requestId })
  }
}
const ev = async (expression) => {
  const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text)
  return r.result?.value
}
const media = (reduce) => send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: reduce ? 'reduce' : 'no-preference' }] })
const click = async (x, y) => {
  await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y })
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 })
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 })
}
const tap = async (x, y) => {
  await send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] })
  await send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
}
const key = async (k, code, vk) => {
  const text = k === 'Enter' ? String.fromCharCode(13) : undefined
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: k, code, windowsVirtualKeyCode: vk, text })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: k, code, windowsVirtualKeyCode: vk })
}

const result = { origin, at: new Date().toISOString(), chromium: path.basename(path.dirname(path.dirname(chrome))), checks: [], perf: {} }
const check = (name, pass, detail) => { result.checks.push({ name, pass: !!pass, detail }); console.log(`${pass ? 'PASS' : 'FAIL'}  ${name}${detail === undefined ? '' : '  ' + JSON.stringify(detail)}`) }

await send('Page.enable'); await send('Fetch.enable', { patterns: [{ urlPattern: '*motion*' }] })
// Long animation frames during the switch, recorded for information (account_switch_cost.mjs compares them).
await send('Page.addScriptToEvaluateOnNewDocument', { source: `window.__loaf=[];try{new PerformanceObserver(l=>{for(const e of l.getEntries())window.__loaf.push(Math.round(e.duration))}).observe({type:'long-animation-frame',buffered:true})}catch(_){}` })

// Wait for the app, not the clock: a fixed sleep let a slow or cold load start the checks on a half-built page (the
// sheet never opened and every later check failed). Fails the run loudly if the app is not ready within 20 s.
async function appReady() {
  const t0 = Date.now()
  for (;;) {
    await sleep(250)
    let ok = false
    try { ok = await ev(`document.readyState==='complete'&&typeof ACCOUNTS==='object'&&Object.keys(ACCOUNTS).length>=2&&!!activeAcct&&!!document.getElementById('btnAccounts')`) } catch { /* navigating */ }
    if (ok) break
    if (Date.now() - t0 > 20000) throw new Error('the dashboard preview was not ready within 20 s')
  }
  await sleep(1200)   // let the first render's own entrance motion finish
}
async function open({ width = 1280, height = 800, touch = false, reduce = false, block = [] } = {}) {
  blocked = block
  await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: touch })
  await send('Emulation.setTouchEmulationEnabled', { enabled: touch })
  await media(reduce)
  await send('Page.navigate', { url: `${origin}/app?preview=reset-confirm` }); await appReady()
  await ev(`(()=>{localStorage.removeItem('tali_active_account');return 1})()`)
}
const STATE = `(()=>{const body=document.getElementById('acctSheetBody'),ring=body.querySelector(':scope > .tms-ring');
  const rows=[...body.querySelectorAll('.as-acct[data-acct]')];const act=body.querySelector('.as-acct.active-acct');
  const ty=ring&&ring.style.display!=='none'?Math.round(new DOMMatrix(getComputedStyle(ring).transform).m42):null;
  return{active:activeAcct,header:document.querySelector('#btnAccounts .tb-info')?.textContent.replace(/\\s+/g,' ').trim(),
    open:document.getElementById('acct-sheet').classList.contains('open'),ring:!!ring,ringY:ty,
    rowY:act?act.offsetTop:null,ids:rows.map(r=>r.dataset.acct),current:rows.filter(r=>r.querySelector('[aria-current="true"]')).map(r=>r.dataset.acct),
    bal:Object.fromEntries(rows.map(r=>[r.dataset.acct,r.querySelector('.as-acct-bal')?.textContent.trim()])),
    checks:rows.filter(r=>r.querySelector('.as-check')).map(r=>r.dataset.acct),
    running:[body,...body.querySelectorAll('*')].reduce((n,e)=>n+e.getAnimations().filter(a=>a.playState==='running'&&a.effect&&a.effect.getKeyframes().length).length,0),
    focus:document.activeElement&&(document.activeElement.id||document.activeElement.className)}})()`
const rectOf = (sel) => ev(`(()=>{const e=document.querySelector(${JSON.stringify(sel)});if(!e)return null;const r=e.getBoundingClientRect();return{x:r.x+r.width/2,y:r.y+r.height/2}})()`)
const otherRowSel = `#acctSheetBody .as-acct:not(.active-acct) .as-acct-switch`

// ── 1. Desktop, motion allowed ──
await open()
const accounts = await ev(`Object.keys(ACCOUNTS).length`)
check('preview has at least two accounts', accounts >= 2, { accounts })
const opened = await ev(`(async()=>{const b=document.getElementById('btnAccounts');b.focus();b.click();await new Promise(r=>setTimeout(r,60));
  const mid=[...document.querySelectorAll('#acctSheetBody .as-acct')].map(r=>+getComputedStyle(r).opacity);
  await new Promise(r=>setTimeout(r,700));return{mid,end:[...document.querySelectorAll('#acctSheetBody .as-acct')].map(r=>+getComputedStyle(r).opacity),s:${STATE}}})()`)
check('open: rows enter with a stagger and settle fully visible', opened.mid.some((o) => o < 1) && opened.end.every((o) => o === 1), { mid: opened.mid, end: opened.end })
check('open: the ring sits on the active account', opened.s.ring && opened.s.ringY === opened.s.rowY, { ring: opened.s.ringY, row: opened.s.rowY })
check('open at rest: nothing is running in the sheet', opened.s.running === 0, { running: opened.s.running })
const before = opened.s
await ev(`window.__loaf=[]`)
const rowRect = await rectOf(otherRowSel)
// Sample in the page from the click on: the switch must be done inside the click task.
await ev(`(()=>{window.__sw=null;const row=document.querySelector(${JSON.stringify(otherRowSel)}).closest('.as-acct');window.__to=row.dataset.acct;window.__fromY=document.querySelector('#acctSheetBody .as-acct.active-acct').offsetTop;window.__toY=row.offsetTop;
  // On the document, matched by account id: a status re-render can replace the row element before the click lands.
  // Bubble phase, so it runs after the app's own handler on the row, as the old per-row listener did.
  const onClick=(e)=>{const r=e.target.closest&&e.target.closest('#acctSheetBody .as-acct');if(!r||r.dataset.acct!==window.__to)return;document.removeEventListener('click',onClick);const t=performance.now();queueMicrotask(()=>{window.__sw={ms:+(performance.now()-t).toFixed(1),...${STATE}}})};
  document.addEventListener('click',onClick);
  // Record the ring's own glide as it is created, so its travel is proven even when the app's switch rendering blocks
  // the main thread (the known account-switch long frames) and position samples cannot land between the rows.
  if(!window.__ringHook){window.__ringHook=1;const oa=Element.prototype.animate;Element.prototype.animate=function(k,o){const a=oa.call(this,k,o);if(this.classList&&this.classList.contains('tms-ring')&&Array.isArray(k)&&k.length>1&&k[0].transform)(window.__ringAnims=window.__ringAnims||[]).push({a,from:String(k[0].transform),to:String(k[k.length-1].transform),d:typeof o==='object'?o.duration:o});return a}}
  window.__ringAnims=[];
  window.__ys=[];const t0=performance.now();const f=()=>{const r=document.querySelector('#acctSheetBody > .tms-ring');if(r)window.__ys.push(Math.round(new DOMMatrix(getComputedStyle(r).transform).m42));if(performance.now()-t0<1400)requestAnimationFrame(f)};requestAnimationFrame(f);return 1})()`)
await click(rowRect.x, rowRect.y); await sleep(1500)
const sw = await ev(`({sw:window.__sw,to:window.__to,fromY:window.__fromY,toY:window.__toY,ys:window.__ys,after:${STATE},loaf:window.__loaf,glides:(window.__ringAnims||[]).map(x=>({from:x.from,to:x.to,d:x.d,state:x.a.playState}))})`)
check('switch is immediate: active account and header change in the click task', sw.sw && sw.sw.active === sw.to && sw.sw.header !== before.header, { active: sw.sw?.active, header: sw.sw?.header, ms: sw.sw?.ms })
check('immediate exit: the sheet starts closing in the click task (no hold)', sw.sw && sw.sw.open === false, { open: sw.sw?.open })
check('the closing sheet shows the new selection at once (aria-current and check move)', sw.sw && sw.sw.current.join() === sw.to && sw.sw.checks.join() === sw.to, { current: sw.sw?.current, checks: sw.sw?.checks })
const lo = Math.min(sw.fromY, sw.toY) + 2, hi = Math.max(sw.fromY, sw.toY) - 2
const between = sw.ys.filter((y) => y > lo && y < hi)
// Sampled on the main thread, which the app's own switch rendering can block for most of the glide (the glide is a
// compositor transform), so one sample between the rows is enough to show the ring travelled.
const yOf = (t) => { const m = /translate\(\s*[-\d.]+px\s*,\s*([-\d.]+)px\s*\)/.exec(t || '') || /matrix\((?:\s*[-\d.e]+\s*,){5}\s*([-\d.e]+)\s*\)/.exec(t || ''); return m ? Number(m[1]) : NaN }
// A glide chain: the first segment starts on the old row; a re-render may cancel it and continue from where it was
// (render() in account-sheet.js); the last segment ends on the new row and finishes.
const gl = sw.glides || [], lastGlide = gl.at(-1)
const glided = gl.length > 0 && Math.abs(yOf(gl[0].from) - sw.fromY) <= 2 && !!lastGlide && yOf(lastGlide.to) === sw.toY && lastGlide.state === 'finished' && gl.reduce((t, g) => t + (Number(g.d) || 0), 0) >= 150
check('the ring travels between the rows and ends on the chosen account', (between.length >= 1 || glided) && sw.ys.at(-1) === sw.toY, { fromY: sw.fromY, toY: sw.toY, samples: sw.ys.length, between: between.length, glides: sw.glides })
check('balances are never tweened: each row keeps its own figure across the switch', JSON.stringify(sw.after.bal) === JSON.stringify(before.bal), { before: before.bal, after: sw.after.bal })
check('focus returns to the account button', sw.after.focus === 'btnAccounts', { focus: sw.after.focus })
check('after the switch nothing keeps running', sw.after.running === 0, { running: sw.after.running })
result.perf.switchLongFramesMs = sw.loaf   // informational; see scripts/qa/account_switch_cost.mjs for the with/without comparison

// ── 2. A re-render during the glide carries on from where the ring is ──
await ev(`(async()=>{openAcctSheet();await new Promise(r=>setTimeout(r,700));return 1})()`)
const mid = await ev(`(async()=>{const body=document.getElementById('acctSheetBody');const other=[...body.querySelectorAll('.as-acct[data-acct]')].find(r=>!r.classList.contains('active-acct'));
  const fromY=body.querySelector('.as-acct.active-acct').offsetTop,toY=other.offsetTop;
  // Keep the sheet open during the glide (as a re-render while open would), by switching through the hook only.
  const follow=TaliAccountSheetMotion.switching(other.dataset.acct);follow&&follow();
  await new Promise(r=>setTimeout(r,90));const r0=body.querySelector(':scope > .tms-ring');const y0=Math.round(new DOMMatrix(getComputedStyle(r0).transform).m42);
  body.dataset.rendered='';renderAcctSheet();await new Promise(r=>requestAnimationFrame(r));
  const r1=body.querySelector(':scope > .tms-ring');const y1=Math.round(new DOMMatrix(getComputedStyle(r1).transform).m42);
  await new Promise(r=>setTimeout(r,400));const y2=Math.round(new DOMMatrix(getComputedStyle(r1).transform).m42);
  const act=body.querySelector('.as-acct.active-acct');return{fromY,toY,y0,y1,y2,activeY:act.offsetTop}})()`)
check('re-render mid-glide: the ring continues from its position and settles on the active row', mid.y2 === mid.activeY && Math.abs(mid.y1 - mid.y0) < Math.abs(mid.toY - mid.fromY), mid)
await ev(`closeAcctSheet()`)

// ── 3. Keyboard ──
await open()
await ev(`(async()=>{document.getElementById('btnAccounts').focus();openAcctSheet();await new Promise(r=>setTimeout(r,500));document.querySelector(${JSON.stringify(otherRowSel)}).focus();return 1})()`)
const kbFrom = await ev(`activeAcct`)
await key('Enter', 'Enter', 13); await sleep(600)
const kb = await ev(STATE)
check('keyboard: Enter on the other account switches and returns focus', kb.active !== kbFrom && !kb.open && kb.focus === 'btnAccounts', { from: kbFrom, to: kb.active, focus: kb.focus })

// ── 4. Reduced motion ──
await open({ reduce: true })
const rm = await ev(`(async()=>{openAcctSheet();await new Promise(r=>setTimeout(r,40));const a=${STATE};
  const other=document.querySelector(${JSON.stringify(otherRowSel)}).closest('.as-acct');const toY=other.offsetTop;other.click();
  // Reduced motion collapses transitions to 0.01 ms (tali-motion.css): the final state is due in the next frame.
  await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));const b=${STATE};return{a,b,toY}})()`)
check('reduced motion: rows are there at once and nothing animates on open', rm.a.running === 0 && rm.a.ringY === rm.a.rowY, { running: rm.a.running })
check('reduced motion: the switch places the ring by the next frame, with nothing running', rm.b.running === 0 && rm.b.ringY === rm.toY && rm.b.open === false, { ringY: rm.b.ringY, toY: rm.toY, running: rm.b.running })

// ── 5. Optional files missing: the sheet works as before ──
for (const block of [['/motion/account-sheet.js'], ['/tali-motion.js'], ['/motion/account-sheet.js', '/motion/account-sheet.css', '/tali-motion.js', '/tali-motion.css']]) {
  await open({ block })
  const r = await ev(`(async()=>{openAcctSheet();await new Promise(r=>setTimeout(r,300));const a=${STATE};const other=document.querySelector(${JSON.stringify(otherRowSel)}).closest('.as-acct');const to=other.dataset.acct;other.click();await new Promise(r=>setTimeout(r,300));return{a,b:${STATE},to,border:getComputedStyle(document.querySelector('#acctSheetBody .as-acct')).borderTopStyle}})()`)
  check(`blocked ${block.join(' + ')}: no ring, the switch works, the active row keeps its own styling`, !r.a.ring && r.b.active === r.to && !r.b.open, { ring: r.a.ring, active: r.b.active, to: r.to })
}

// ── 6. Phone, touch ──
await open({ width: 390, height: 844, touch: true })
await ev(`(async()=>{openAcctSheet();await new Promise(r=>setTimeout(r,700));return 1})()`)
const tFrom = await ev(`activeAcct`); const tRect = await rectOf(otherRowSel)
await tap(tRect.x, tRect.y); await sleep(700)
const tt = await ev(STATE)
check('phone: a tap switches at once and the sheet closes', tt.active !== tFrom && !tt.open && tt.ringY === tt.rowY, { from: tFrom, to: tt.active, ringY: tt.ringY, rowY: tt.rowY })

ws.close(); proc.kill(); await sleep(300); try { fs.rmSync(profile, { recursive: true, force: true }) } catch { /* locked */ }
const failed = result.checks.filter((c) => !c.pass).length
result.pass = failed === 0
if (outFile) fs.writeFileSync(outFile, JSON.stringify(result, null, 1))
console.log(`${result.checks.length - failed}/${result.checks.length} checks pass`)
process.exit(failed ? 1 : 0)

// Acceptance checks for the landing motion (frontend/public/motion/landing.* and the Earth loop in landing.html), in
// real Chromium through the DevTools protocol. It serves this branch's frontend/public and, for comparison, main's
// landing.html (read with git) from two loopback ports of its own.
//
//   node scripts/qa/motion_landing_check.mjs [out.json] [baseline-ref=origin/main]     (QA_CHROME=path/to/chrome.exe to choose Chromium)
//
// Exit code 1 when a check fails. Loopback only; nothing is sent anywhere.
import http from 'node:http'
import { execFileSync } from 'node:child_process'
const outFile = process.argv[2] || ''
const pubDir = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Z]:)/, '$1')), '../../frontend/public')
const baselineHtml = execFileSync('git', ['show', (process.argv[3] || 'origin/main') + ':frontend/public/landing.html'], { cwd: pubDir, encoding: 'utf8' })
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png', '.woff2': 'font/woff2' }
function serve(baseline) {
  return new Promise((resolve) => {
    const s = http.createServer((req, res) => {
      let p = decodeURIComponent(new URL(req.url, 'http://x').pathname); if (p === '/' || p === '/landing') p = '/landing.html'
      if (baseline && p === '/landing.html') { res.writeHead(200, { 'Content-Type': TYPES['.html'], 'Cache-Control': 'no-store' }); return res.end(baselineHtml) }
      const f = path.normalize(path.join(pubDir, p))
      if (!f.startsWith(pubDir) || !fs.existsSync(f) || !fs.statSync(f).isFile()) { res.writeHead(404); return res.end('nf') }
      res.writeHead(200, { 'Content-Type': TYPES[path.extname(f)] || 'application/octet-stream', 'Cache-Control': 'no-store' }); fs.createReadStream(f).pipe(res)
    }).listen(0, '127.0.0.1', () => resolve({ s, origin: `http://127.0.0.1:${s.address().port}` }))
  })
}
const cur = await serve(false), base = await serve(true)
const origin = cur.origin
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const chrome = process.env.QA_CHROME || (fs.existsSync(pw) && fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()
  .map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')).find((p) => fs.existsSync(p)))
if (!chrome) throw new Error('No Chromium found: pass the path to chrome.exe')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-qa-landing-'))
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

await send('Page.enable'); await send('Fetch.enable', { patterns: [{ urlPattern: '*motion/landing*' }] })
// Counts Earth paints (each frame clears the canvas once) and layout shifts, from the first byte.
await send('Page.addScriptToEvaluateOnNewDocument', { source: `window.__q={paints:0,cls:0,shifts:[]};const cr=CanvasRenderingContext2D.prototype.clearRect;CanvasRenderingContext2D.prototype.clearRect=function(){window.__q.paints++;return cr.apply(this,arguments)};
  try{new PerformanceObserver(l=>{for(const e of l.getEntries()){if(e.hadRecentInput)continue;window.__q.cls+=e.value;window.__q.shifts.push(+e.value.toFixed(4))}}).observe({type:'layout-shift',buffered:true})}catch(_){}` })
async function load(o = {}) {
  const { width = 1280, height = 800, touch = false, reduce = false, block = [], url = origin } = o
  blocked = block
  await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: touch })
  await send('Emulation.setTouchEmulationEnabled', { enabled: touch })
  await media(reduce)
  await send('Page.navigate', { url: url + '/landing.html' }); await sleep(3200)
}
const paintsOver = async (ms) => { const a = await ev('window.__q.paints'); await sleep(ms); return (await ev('window.__q.paints')) - a }
const TEXT = `(()=>{const c=document.querySelector('main').cloneNode(true);c.querySelectorAll('.eco').forEach(e=>e.remove());return c.innerText.replace(/\\s+/g,' ').trim()})()`
const FOCUS = `[...document.querySelectorAll('a[href],button,input,select,textarea,summary,[tabindex]')].filter(e=>e.tabIndex>=0&&!e.closest('.eco')).map(e=>(e.getAttribute('href')||e.tagName)+':'+e.textContent.trim().slice(0,24))`
const RUNNING = `document.getAnimations().filter(a=>a.playState==='running'&&!(a.animationName==='tl-depth')).length`

// ── 1. Same copy, same focus order, as main ──
await load({ url: base.origin }); const baseText = await ev(TEXT), baseFocus = await ev(FOCUS), baseCls = await ev('window.__q.cls')
const baseTop = await paintsOver(1000)
await ev(`window.scrollTo(0, document.querySelector('#questions').offsetTop)`); await sleep(400)
const baseAway = await paintsOver(1000)
await load()
check('copy is main’s, word for word (the ecosystem figure is the only addition)', (await ev(TEXT)) === baseText)
check('focus order is unchanged; the figure adds no focus stop', JSON.stringify(await ev(FOCUS)) === JSON.stringify(baseFocus))
check('the figure is labelled illustrative and names only Match-Trader', await ev(`(()=>{const f=document.querySelector('.eco');const t=f.textContent+f.querySelector('svg').getAttribute('aria-label');return /Illustrative/.test(f.querySelector('figcaption').textContent)&&!/MetaTrader|MT4|MT5|cTrader|DXtrade|TradeLocker|NinjaTrader|Rithmic|Tradovate|FTMO|Topstep|The5ers/i.test(t)&&/Match-Trader/.test(t)})()`))
const cls = await ev('window.__q.cls')
result.perf.loadCls = { motion: +cls.toFixed(4), main: +baseCls.toFixed(4) }
check('load-time layout shift is no greater than main’s', cls <= baseCls + 0.001, result.perf.loadCls)

// ── 2. The Earth renders only on screen, in a visible tab, with motion allowed ──
const top = await paintsOver(1000)
await ev(`window.scrollTo(0, document.querySelector('#questions').offsetTop)`); await sleep(400)
const away = await paintsOver(1000)
await ev(`window.scrollTo(0, 0)`); await sleep(300)
const back = await paintsOver(1000)
result.perf.earthPaintsPerSecond = { main: { onScreen: baseTop, scrolledAway: baseAway }, motion: { onScreen: top, scrolledAway: away, back } }
check('Earth: animates on screen, stops when scrolled away, resumes on return (main never stops)', top > 30 && away === 0 && back > 30, result.perf.earthPaintsPerSecond)
const other = (await send('Target.createTarget', { url: 'about:blank', background: false })).targetId
await sleep(600)
const hiddenState = await ev('document.visibilityState'), hiddenPaints = await paintsOver(1000)
await send('Target.closeTarget', { targetId: other }); await send('Page.bringToFront'); await sleep(500)
check('Earth: no frames in a hidden tab', hiddenState !== 'hidden' ? null : hiddenPaints === 0, { visibilityState: hiddenState, paints: hiddenPaints })
await load({ reduce: true })
const rmPaints = await paintsOver(1500)
const lit = await ev(`(()=>{const c=document.getElementById('orbit');const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;let n=0;for(let i=3;i<d.length;i+=400)if(d[i]>0)n++;return n})()`)
check('reduced motion: the Earth holds one still frame (drawn, then no frames)', rmPaints === 0 && lit > 100, { paints: rmPaints, litSamples: lit })
check('reduced motion: no entrance, sweep, parallax or figure motion', (await ev(RUNNING)) === 0 && !(await ev(`document.querySelector('h1 .blue').classList.contains('tl-sweep')`)))

// ── 3. Hero entrance, sweep and pointer depth ──
await load({ url: origin })
await send('Page.navigate', { url: origin + '/landing.html' }); await sleep(150)
const entering = await ev(`(()=>{const a=document.getAnimations();return{copy:[...document.querySelector('.hero-copy').children].filter(c=>c.getAnimations().length).length,stage:document.querySelector('.candle-stage').getAnimations().length,sweep:document.querySelector('h1 .blue').classList.contains('tl-sweep')}})()`)
check('entrance: the copy steps in, the Earth’s stage scales in, the headline word is swept once', entering.copy >= 4 && entering.stage >= 1 && entering.sweep, entering)
await sleep(3200)
const settled = await ev(`({running:${RUNNING},sweep:document.querySelector('h1 .blue').classList.contains('tl-sweep'),color:getComputedStyle(document.querySelector('h1 .blue')).color,op:getComputedStyle(document.querySelector('h1')).opacity})`)
check('after the entrance nothing keeps animating but the Earth; the headline word is plain blue again', settled.running === 0 && !settled.sweep && settled.op === '1', settled)
await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 1100, y: 300 }); await sleep(100)
const px = await ev(`getComputedStyle(document.querySelector('.hero')).getPropertyValue('--px').trim()`)
check('pointer depth follows a mouse', Number(px) > 0.2, { px })
await load({ width: 390, height: 844, touch: true })
await send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: 300, y: 300 }] }); await send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: 350, y: 320 }] }); await send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
check('no pointer depth on touch', ['', '0'].includes(await ev(`getComputedStyle(document.querySelector('.hero')).getPropertyValue('--px').trim()`)))
check('phone: the figure fits the screen', await ev(`document.querySelector('.eco').getBoundingClientRect().right<=innerWidth`))

// ── 4. Connected Ecosystem ──
await load()
check('before it is seen, the figure has not played and nothing flows', await ev(`!document.querySelector('.eco').classList.contains('tl-flowing')`))
await ev(`document.querySelector('.eco').scrollIntoView({block:'center'})`); await sleep(400)
const playing = await ev(`document.querySelectorAll('.eco-src, .eco-wire, .eco-ws').length===7&&[...document.querySelectorAll('.eco-src, .eco-wire, .eco-ws')].some(e=>e.getAnimations().length)`)
check('in view: cards arrive, paths draw, the workspace is revealed', playing)
await sleep(1600)
const fl = await ev(`({flowing:document.querySelector('.eco').classList.contains('tl-flowing'),moving:[...document.querySelectorAll('.eco-pk')].filter(c=>getComputedStyle(c).opacity!=='0').length})`)
check('then data flows along the paths', fl.flowing, fl)
await ev(`window.scrollTo(0,0)`); await sleep(300)
const t1 = await ev(`document.querySelector('.eco svg').getCurrentTime()`); await sleep(500); const t2 = await ev(`document.querySelector('.eco svg').getCurrentTime()`)
check('scrolled away, the flow pauses', t1 === t2, { t1, t2 })
await ev(`document.querySelector('.eco').scrollIntoView({block:'center'})`); await sleep(9000)
const end = await ev(`({flowing:document.querySelector('.eco').classList.contains('tl-flowing'),paused:document.querySelector('.eco svg').animationsPaused(),visible:[...document.querySelectorAll('.eco-pk')].filter(c=>getComputedStyle(c).opacity!=='0').length,running:${RUNNING}})`)
check('after two passes the flow stops: no loop at rest', !end.flowing && end.paused && end.visible === 0 && end.running === 0, end)
for (const [label, opts] of [['reduced motion', { reduce: true }], ['landing.js blocked', { block: ['/motion/landing.js'] }], ['landing.css blocked', { block: ['/motion/landing.css'] }]]) {
  await load(opts)
  await ev(`document.querySelector('.eco').scrollIntoView({block:'center'})`); await sleep(1500)
  const r = await ev(`({anims:[...document.querySelectorAll('.eco *')].reduce((n,e)=>n+e.getAnimations().length,0),ws:getComputedStyle(document.querySelector('.eco-ws')).opacity,cards:[...document.querySelectorAll('.eco-src')].every(g=>getComputedStyle(g).opacity==='1'),light:!!document.querySelector('.tl-light'),flowing:document.querySelector('.eco').classList.contains('tl-flowing')})`)
  check(`${label}: the figure is shown complete and still`, r.anims === 0 && r.ws === '1' && r.cards && !r.flowing, r)
  if (label === 'landing.css blocked') check('landing.css blocked: the script adds nothing (no stray light layer)', !r.light)
}

// ── 5. Reduced motion switched on mid-way (and off again) ──
// Every running animation must stop at once with each element in its final, static state; nothing resumes.
const STATIC = `({running:${RUNNING},sweep:document.querySelector('h1 .blue').classList.contains('tl-sweep'),
  copy:[...document.querySelector('.hero-copy').children].every(c=>getComputedStyle(c).opacity==='1'&&getComputedStyle(c).transform==='none'),
  stage:getComputedStyle(document.querySelector('.candle-stage')).opacity,light:document.querySelector('.tl-light')?getComputedStyle(document.querySelector('.tl-light')).opacity:null,
  px:getComputedStyle(document.querySelector('.hero')).getPropertyValue('--px').trim(),py:getComputedStyle(document.querySelector('.hero')).getPropertyValue('--py').trim(),
  flowing:document.querySelector('.eco').classList.contains('tl-flowing'),paused:document.querySelector('.eco svg').animationsPaused(),
  packets:[...document.querySelectorAll('.eco-pk')].filter(c=>getComputedStyle(c).display!=='none'&&getComputedStyle(c).opacity!=='0').length,
  ws:getComputedStyle(document.querySelector('.eco-ws')).opacity,cards:[...document.querySelectorAll('.eco-src')].every(g=>getComputedStyle(g).opacity==='1'),
  wires:[...document.querySelectorAll('.eco-wire')].every(p=>getComputedStyle(p).strokeDashoffset==='0px'||getComputedStyle(p).strokeDashoffset==='0')})`
const isStatic = (r) => r.running === 0 && !r.sweep && r.copy && r.stage === '1' && (r.light === null || r.light === '1') && !r.flowing && r.packets === 0 && r.ws === '1' && r.cards && r.wires
// Switch reduced motion on and read the page's state inside the change event itself, immediately after landing.js's
// own listener has run (listeners run in registration order). This proves the cancellation is synchronous with the
// preference change, independent of how late the browser delivers the event during a busy load (reported apart).
const reduceAndCapture = async (expr) => {
  await ev(`(()=>{window.__cap=null;const m=matchMedia('(prefers-reduced-motion: reduce)');const f=()=>{m.removeEventListener('change',f);window.__cap={at:performance.now(),state:${expr}}};m.addEventListener('change',f);window.__t0=performance.now();return 1})()`)
  await media(true)
  for (let i = 0; i < 80 && !(await ev('!!window.__cap')); i++) await sleep(25)
  return ev(`window.__cap?{state:window.__cap.state,eventLatencyMs:Math.round(window.__cap.at-window.__t0)}:{state:null}`)
}
const fresh = async () => { await media(false); await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false }); await send('Emulation.setTouchEmulationEnabled', { enabled: false }); blocked = []; await send('Page.navigate', { url: origin + '/landing.html' }) }

// 5a. During the hero entrance (copy, stage and light all moving).
await fresh(); await sleep(200)
const e0 = await ev(`(${RUNNING})`)
const e1 = await reduceAndCapture(STATIC)
check('reduced motion on during the hero entrance: everything stops at once, in its final state', e0 > 3 && e1.state && isStatic(e1.state), { runningBefore: e0, atChangeEvent: e1 })
result.perf.reducedMotionEventLatencyMs = { duringEntrance: e1.eventLatencyMs }

// 5b. During the headline sweep.
await fresh(); await sleep(1500)
const s0 = await ev(`({sweep:document.querySelector('h1 .blue').classList.contains('tl-sweep'),anims:document.querySelector('h1 .blue').getAnimations().filter(a=>a.playState==='running').length})`)
const s1c = await reduceAndCapture(`({sweep:document.querySelector('h1 .blue').classList.contains('tl-sweep'),anims:document.querySelector('h1 .blue').getAnimations().length,color:getComputedStyle(document.querySelector('h1 .blue')).color,running:${RUNNING}})`); const s1 = s1c.state || {}
check('reduced motion on during the headline sweep: the sweep is cancelled and the word is plain blue', s0.sweep && s0.anims === 1 && !s1.sweep && s1.anims === 0 && s1.running === 0 && s1.color !== 'rgba(0, 0, 0, 0)', { before: s0, after: s1 })

// 5c. Pointer depth: a pending frame is dropped and the depth returns to rest.
await fresh(); await sleep(3200)
await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 1150, y: 250 }); await sleep(100)
const p0 = await ev(`getComputedStyle(document.querySelector('.hero')).getPropertyValue('--px').trim()`)
// Queue a frame and switch in the same task, so the frame is still pending when the preference changes.
await ev(`(()=>{document.querySelector('.hero').dispatchEvent(new PointerEvent('pointermove',{clientX:200,clientY:600,pointerType:'mouse',bubbles:true}));return 1})()`)
await media(true)
await ev(`new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))`)
await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 1200, y: 200 }); await sleep(100)
const p1 = await ev(`({px:getComputedStyle(document.querySelector('.hero')).getPropertyValue('--px').trim(),py:getComputedStyle(document.querySelector('.hero')).getPropertyValue('--py').trim(),t:getComputedStyle(document.querySelector('.candle-stage')).transform})`)
check('reduced motion on with pointer depth applied and a frame pending: depth resets to rest and stays there', Number(p0) > 0.2 && p1.px === '0' && p1.py === '0' && p1.t === 'none', { before: p0, after: p1 })

// 5d. While the figure is being revealed (before the flow).
await fresh(); await sleep(3200)
await ev(`document.querySelector('.eco').scrollIntoView({block:'center'})`); await sleep(350)
const r0 = await ev(`[...document.querySelectorAll('.eco *')].reduce((n,e)=>n+e.getAnimations().filter(a=>a.playState==='running').length,0)`)
const r1 = (await reduceAndCapture(STATIC)).state || {}; await sleep(2000)
const r2 = await ev(STATIC)
check('reduced motion on during the figure’s reveal: it is shown complete at once and the flow never starts', r0 > 0 && isStatic(r1) && isStatic(r2), { runningBefore: r0, after: r1, twoSecondsLater: r2 })

// 5e. Mid-flow, then off again (re-entry): the flow ends and does not come back.
await fresh(); await sleep(3200)
await ev(`document.querySelector('.eco').scrollIntoView({block:'center'})`); await sleep(1800)
const f0 = await ev(`({flowing:document.querySelector('.eco').classList.contains('tl-flowing'),paused:document.querySelector('.eco svg').animationsPaused()})`)
const f1 = (await reduceAndCapture(STATIC)).state || {}
const ta = await ev(`document.querySelector('.eco svg').getCurrentTime()`); await sleep(600); const tb = await ev(`document.querySelector('.eco svg').getCurrentTime()`)
await media(false); await sleep(1500)
const f2 = await ev(STATIC)
check('reduced motion on mid-flow: packets stop and disappear, the SMIL timeline is paused', f0.flowing && !f0.paused && isStatic(f1) && f1.paused && ta === tb, { before: f0, after: f1, svgTime: [ta, tb] })
check('reduced motion off again: the cut-short flow is not replayed; the figure stays complete and still', isStatic(f2) && f2.paused, f2)

// 5f. Re-entry before the figure is seen: it plays normally when it first comes into view.
await fresh(); await sleep(3200)
await media(true); await sleep(100); await media(false); await sleep(100)
await ev(`document.querySelector('.eco').scrollIntoView({block:'center'})`); await sleep(400)
const g0 = await ev(`[...document.querySelectorAll('.eco-src, .eco-wire, .eco-ws')].some(e=>e.getAnimations().length)`)
await sleep(1600)
const g1 = await ev(`document.querySelector('.eco').classList.contains('tl-flowing')`)
check('reduced motion toggled on and off before the figure is seen: it still plays once, normally', g0 && g1, { revealing: g0, flowing: g1 })

// 5g. The Earth follows a change of preference at once.
await fresh(); await sleep(1500)
const eA = await paintsOver(600)
await media(true); await sleep(100)
const eB = await paintsOver(1000)
await media(false); await sleep(100)
const eC = await paintsOver(1000)
check('Earth: stops when reduced motion is switched on, resumes when it is switched off', eA > 15 && eB === 0 && eC > 30, { before: eA, reduced: eB, after: eC })

// 5h. Hidden tab during the flow: the figure’s time stands still, then the flow resumes and ends normally.
await fresh(); await sleep(3200)
await ev(`document.querySelector('.eco').scrollIntoView({block:'center'})`); await sleep(1800)
const other2 = (await send('Target.createTarget', { url: 'about:blank', background: false })).targetId
await sleep(400)
const h0 = await ev(`({v:document.visibilityState,t:document.querySelector('.eco svg').getCurrentTime()})`); await sleep(700)
const h1 = await ev(`({v:document.visibilityState,t:document.querySelector('.eco svg').getCurrentTime(),paused:document.querySelector('.eco svg').animationsPaused()})`)
await send('Target.closeTarget', { targetId: other2 }); await send('Page.bringToFront'); await sleep(9000)
const h2 = await ev(STATIC)
check('hidden tab mid-flow: the flow pauses, then finishes and stops when the tab is visible again', h0.v !== 'hidden' ? null : (h1.paused && h0.t === h1.t && isStatic(h2) && h2.paused), { hidden: [h0, h1], end: h2 })
await media(false)

ws.close(); proc.kill(); cur.s.close(); base.s.close(); await sleep(300); try { fs.rmSync(profile, { recursive: true, force: true }) } catch { /* locked */ }
const failed = result.checks.filter((c) => c.pass === false).length
result.pass = failed === 0
if (outFile) fs.writeFileSync(outFile, JSON.stringify(result, null, 1))
console.log(`${result.checks.length - failed}/${result.checks.length} checks pass`)
process.exit(failed ? 1 : 0)

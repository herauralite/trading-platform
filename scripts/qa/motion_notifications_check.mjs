// Acceptance checks for the notification drawer motion (frontend/public/motion/notifications.*), in real Chromium
// through the DevTools protocol, against the synthetic dashboard preview. The drawer's items are synthetic and set
// in the page (three risk alerts of every severity and two news events); nothing is fetched for them.
//
//   cd frontend && npm run preview:dashboard            # http://127.0.0.1:5199, synthetic accounts only
//   node scripts/qa/motion_notifications_check.mjs [origin] [out.json] [path/to/chrome.exe]
//
// Real mouse, keyboard and touch input. Exit code 1 when a check fails. Loopback only; nothing is sent anywhere.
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
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-qa-motion-notif-'))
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
// Layout shifts after load, reported separately from load-time shifts.
await send('Page.addScriptToEvaluateOnNewDocument', { source: `window.__cls={load:0,post:0,mark:false};try{new PerformanceObserver(l=>{for(const e of l.getEntries()){if(e.hadRecentInput)continue;window.__cls[window.__cls.mark?'post':'load']+=e.value}}).observe({type:'layout-shift',buffered:true})}catch(_){}` })

const SEED = `(()=>{const iso=(m)=>new Date(Date.now()-m*60000).toISOString(),soon=(m)=>new Date(Date.now()+m*60000).toISOString();
  drawerNotifs={alerts:[{type:'alert',id:'qa-crit',level:'critical',title:'Daily loss at 96% of the limit',sub:'$2,400 of $2,500 used today',tag:'Critical',updated_at:iso(2)},
    {type:'alert',id:'qa-warn',level:'warn',title:'Overall drawdown at 82%',sub:'$8,200 of $10,000',tag:'Warning',updated_at:iso(5)},
    {type:'alert',id:'qa-info',level:'info',title:'Open position into a high-impact release',sub:'XAUUSD is open into US CPI',tag:'Info',updated_at:iso(9)}],
   news:[{type:'news',id:'qa-n1',title:'US CPI',time:'13:30',start_at:soon(40),impact:'High'},{type:'news',id:'qa-n2',title:'FOMC minutes',time:'19:00',start_at:soon(300),impact:'High'}]};
  updateBellDot();window.__cls.mark=true;return getFilteredItems().length})()`
// Wait for the app, not the clock: a fixed sleep could start a check before the motion layer and its reduced-motion
// rules had applied, so the base drawer transition ran under reduced motion (seen once). Fails loudly after 20 s.
async function appReady(block = []) {
  const t0 = Date.now(); let parts = null
  // A file the scenario blocks on purpose is not waited for.
  const want = (f) => !block.some((b) => b.endsWith(f))
  for (;;) {
    await sleep(250)
    try { parts = await ev(`({loaded:document.readyState==='complete',motion:${want('/tali-motion.js')}?!!window.TaliMotion:true,css:${want('/tali-motion.css')}?[...document.styleSheets].some(s=>(s.href||'').includes('tali-motion.css')):true,tabs:!!document.getElementById('dtabAlerts'),accounts:typeof ACCOUNTS==='object'&&Object.keys(ACCOUNTS).length>=1,active:!!activeAcct})`) } catch { parts = null }
    if (parts && Object.values(parts).every(Boolean)) break
    if (Date.now() - t0 > 20000) throw new Error('the dashboard preview was not ready within 20 s: ' + JSON.stringify(parts))
  }
  await sleep(1200)   // let the first render's own entrance motion finish
}
async function load({ width = 1280, height = 800, touch = false, reduce = false, block = [] } = {}) {
  blocked = block
  await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: touch })
  await send('Emulation.setTouchEmulationEnabled', { enabled: touch })
  await media(reduce)
  await send('Page.navigate', { url: `${origin}/app?preview=challenge` }); await appReady(block)
  return ev(SEED)
}
// Each row: kind, opacity now, and whether an opacity animation is attached to it.
const ROWS = `[...document.querySelectorAll('#drawerBody .notif-item')].map(r=>({key:r.dataset.readKey.split('|').slice(0,2).join('|'),
  opacity:+getComputedStyle(r).opacity,fading:r.getAnimations().some(a=>a.effect.getKeyframes().some(k=>'opacity' in k)),
  unread:r.classList.contains('unread'),ack:r.classList.contains('tmn-ack')}))`
const RUNNING_WHAT = `[...document.querySelectorAll('#notif-drawer, #notif-drawer *')].flatMap(e=>e.getAnimations().filter(a=>a.playState==='running').map(a=>(e.id||e.className)+':'+(a.animationName||a.transitionProperty||'waapi')+':'+a.effect.getTiming().duration+'ms'))`
// Counts animations that can be seen. Under reduced motion tali-motion.css makes every transition 0.01 ms; such an
// instant change can still be caught in the one frame before it completes, so effects of 1 ms or less are not motion.
const RUNNING = `[...document.querySelectorAll('#notif-drawer, #notif-drawer *')].reduce((n,e)=>n+e.getAnimations().filter(a=>a.playState==='running'&&a.effect&&a.effect.getKeyframes().length&&Number(a.effect.getTiming().duration)>1).length,0)`
const frame = `await new Promise(r=>requestAnimationFrame(()=>r()))`
const rectOf = (sel) => ev(`(()=>{const e=document.querySelector(${JSON.stringify(sel)});if(!e)return null;const r=e.getBoundingClientRect();return{x:r.x+r.width/2,y:r.y+r.height/2,top:r.top}})()`)
const alerts = (rows) => rows.filter((r) => r.key.startsWith('alert|'))

// ── 1. Baseline order and read state without the feature ──
await load({ block: ['/motion/notifications.js', '/motion/notifications.css'] })
const bell = await rectOf('#btnBell'); await click(bell.x, bell.y); await sleep(600)
const base = await ev(ROWS)
const baseBell = await ev(`document.getElementById('btnBell').getAttribute('aria-label')`)
const basePad = await ev(`getComputedStyle(document.getElementById('dtabAll')).paddingLeft`)

// ── 2. Desktop, motion allowed: open with a real click ──
const n = await load()
check('five synthetic items: three risk alerts (critical, warning, info) and two news events', n === 5, { n })
await click(bell.x, bell.y)
const first = await ev(`(async()=>{${frame};return ${ROWS}})()`)
check('open: every risk alert is fully visible in the first frame, with no fade attached', alerts(first).length === 3 && alerts(first).every((r) => r.opacity === 1 && !r.fading), alerts(first))
check('open: news rows enter (an opacity entrance is attached)', first.filter((r) => r.key.startsWith('news|')).every((r) => r.fading), first.filter((r) => r.key.startsWith('news|')))
check('order is the app’s, identical to the drawer without the feature', JSON.stringify(first.map((r) => r.key)) === JSON.stringify(base.map((r) => r.key)), first.map((r) => r.key))
check('read state is the app’s: everything visible is marked read at once, as without the feature', first.every((r) => !r.unread) && base.every((r) => !r.unread), { motion: first.map((r) => r.unread), base: base.map((r) => r.unread) })
check('acknowledgement: the rows that were unread keep their tint and dot', first.every((r) => r.ack) && await ev(`document.querySelectorAll('.tmn-ackdot[aria-hidden="true"]').length`) === 5)
check('bell label matches the build without the feature', await ev(`document.getElementById('btnBell').getAttribute('aria-label')`) === baseBell, { baseBell })
check('restored pill: the tabs have their padding back (main renders them as bare words)', await ev(`getComputedStyle(document.getElementById('dtabAll')).paddingLeft`) === '14px', { withFeature: '14px?', withoutFeature: basePad })
await sleep(2200)
const settled = await ev(`({rows:${ROWS},running:${RUNNING},dots:document.querySelectorAll('.tmn-ackdot').length})`)
check('after the hold the acknowledgement settles; nothing keeps running', settled.rows.every((r) => !r.ack) && settled.running === 0 && settled.dots === 0, { running: settled.running, dots: settled.dots })

// ── 3. Tab change with a real click ──
const tabR = await rectOf('#dtabAlerts'); await click(tabR.x, tabR.y)
const t1 = await ev(`(async()=>{${frame};const ind=document.querySelector('.tmn-ind');return{rows:${ROWS},pressed:document.getElementById('dtabAlerts').getAttribute('aria-pressed'),
  red:ind.classList.contains('tmn-red'),sliding:ind.getAnimations().filter(a=>a.effect.getKeyframes().some(k=>'clipPath' in k)).length,clip0:getComputedStyle(ind).clipPath}})()`)
check('Risk alerts tab: alerts visible in the first frame; indicator slides and turns red; aria-pressed set by the app', t1.rows.length === 3 && t1.rows.every((r) => r.opacity === 1 && !r.fading) && t1.red && t1.sliding === 1 && t1.pressed === 'true', t1)
await sleep(400)
const clipA = await ev(`getComputedStyle(document.querySelector('.tmn-ind')).clipPath`)
const tabN = await rectOf('#dtabNews'); await click(tabN.x, tabN.y); await sleep(400)
const clipN = await ev(`getComputedStyle(document.querySelector('.tmn-ind')).clipPath`)
check('the indicator ends under the selected tab', clipA !== clipN && /inset\(0px 0px 0px/.test(clipN), { clipA, clipN })

// ── 4. A critical alert arriving while the drawer is open ──
const all = await rectOf('#dtabAll'); await click(all.x, all.y); await sleep(500)
const live = await ev(`(async()=>{drawerNotifs.alerts=[{type:'alert',id:'qa-live',level:'critical',title:'Daily loss limit reached',sub:'Stop trading for today',tag:'Critical',updated_at:new Date().toISOString()},...drawerNotifs.alerts];renderDrawer();${frame};return ${ROWS}})()`)
const liveRow = live.find((r) => r.key === 'alert|qa-live')
check('a critical alert arriving while open is first and fully visible in the next frame', live[0].key === 'alert|qa-live' && liveRow.opacity === 1 && !liveRow.fading, liveRow)

// ── 5. Keyboard ──
await ev(`document.getElementById('dtabAlerts').focus()`); await key('Enter', 'Enter', 13); await sleep(80)
check('keyboard: Enter on a tab selects it', await ev(`document.getElementById('dtabAlerts').getAttribute('aria-pressed')`) === 'true')
await key('Escape', 'Escape', 27)

// ── 6. Reduced motion ──
await load({ reduce: true })
await click(bell.x, bell.y)
const rm = await ev(`(async()=>{${frame};${frame};return{rows:${ROWS},running:${RUNNING},what:${RUNNING_WHAT}}})()`)
check('reduced motion: nothing animates; rows are all visible; the acknowledgement is shown', rm.running === 0 && rm.rows.every((r) => r.opacity === 1 && r.ack), { running: rm.running, what: rm.what })
await sleep(2000)
check('reduced motion: the acknowledgement clears as one change after the hold', await ev(`document.querySelectorAll('.tmn-ack, .tmn-ackdot').length`) === 0)

// ── 7. Optional files missing: the drawer works as before ──
for (const block of [['/motion/notifications.js'], ['/tali-motion.js'], ['/motion/notifications.js', '/motion/notifications.css', '/tali-motion.js', '/tali-motion.css']]) {
  await load({ block })
  await click(bell.x, bell.y); await sleep(500)
  const r = await ev(`({open:document.getElementById('notif-drawer').classList.contains('open'),rows:${ROWS},ind:!!document.querySelector('.tmn-ind')})`)
  check(`blocked ${block.join(' + ')}: the drawer opens with every row visible and no indicator`, r.open && r.rows.length === 5 && r.rows.every((x) => x.opacity === 1) && !r.ind, { open: r.open, n: r.rows.length, ind: r.ind })
}

// ── 8. Phone: drag to dismiss ──
await load({ width: 390, height: 844, touch: true })
await ev(`openDrawer()`); await sleep(700)
const h = await rectOf('#notif-drawer .drawer-handle')
const touch = (type, y) => send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x: h.x, y }] })
await touch('touchStart', h.y); await touch('touchMove', h.y + 20); await touch('touchMove', h.y + 40); await sleep(80)
const held = await ev(`({t:document.getElementById('notif-drawer').style.transform,o:document.getElementById('notif-overlay').style.opacity})`)
await touch('touchEnd'); await sleep(600)
const back = await ev(`({open:document.getElementById('notif-drawer').classList.contains('open'),t:document.getElementById('notif-drawer').style.transform})`)
check('phone: the drawer follows the finger and returns below the app’s 60 px rule', held.t === 'translateY(40px)' && back.open && back.t === '', { held, back })
await touch('touchStart', h.y); for (const d of [30, 70, 120]) await touch('touchMove', h.y + d)
await touch('touchEnd'); await sleep(700)
const closed = await ev(`({open:document.getElementById('notif-drawer').classList.contains('open'),t:document.getElementById('notif-drawer').style.transform,ty:new DOMMatrix(getComputedStyle(document.getElementById('notif-drawer')).transform).m42})`)
check('phone: past 60 px the app closes it and the drawer carries on from the finger to closed', !closed.open && closed.t === '' && closed.ty > 300, closed)
await ev(`(()=>{for(let i=3;i<15;i++)drawerNotifs.news.push({type:'news',id:'qa-n'+i,title:'Event '+i,time:'20:00',start_at:new Date(Date.now()+(400+i)*60000).toISOString(),impact:'Medium'});openDrawer();return 1})()`); await sleep(600)
await ev(`document.getElementById('drawerBody').scrollTop=40`)
const inList = await rectOf('#drawerBody .notif-item:last-child')
await send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: inList.x, y: inList.y }] })
await send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: inList.x, y: inList.y + 30 }] })
await sleep(80)
const scrolling = await ev(`document.getElementById('notif-drawer').style.transform`)
await send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
const scrolled = await ev(`document.getElementById('drawerBody').scrollTop`)
check('phone: a drag inside a scrolled list scrolls; it does not move the drawer', scrolled > 0 && scrolling === '', { scrolled, scrolling })

result.perf.cls = await ev(`({load:+window.__cls.load.toFixed(4),postLoad:+window.__cls.post.toFixed(4)})`)
console.log('layout shift (phone run):', JSON.stringify(result.perf.cls))

ws.close(); proc.kill(); await sleep(300); try { fs.rmSync(profile, { recursive: true, force: true }) } catch { /* locked */ }
const failed = result.checks.filter((c) => !c.pass).length
result.pass = failed === 0
if (outFile) fs.writeFileSync(outFile, JSON.stringify(result, null, 1))
console.log(`${result.checks.length - failed}/${result.checks.length} checks pass`)
process.exit(failed ? 1 : 0)

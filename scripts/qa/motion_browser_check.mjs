// Regression checks for the motion layer that depend on the real CSS cascade, Web Animations timing or pointer
// handling, run in real Chromium through the DevTools protocol against the synthetic dashboard preview.
//
//   cd frontend && npm run preview:dashboard            # http://127.0.0.1:5199, synthetic accounts only
//   node scripts/qa/motion_browser_check.mjs [origin] [out.json] [path/to/chrome.exe]
//
// The legacy meter is driven through the page's own setBar() with the page's own freshness variables, so the
// checks exercise the shipped code path, styles and animations; the only harness changes are making the hidden
// legacy card measurable and adding a spacer to make the page scrollable. Exit code 1 when a check fails.
// Loopback only; nothing is sent anywhere.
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
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-qa-motion-b-'))
const port = 9800 + Math.floor(Math.random() * 500)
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
const mouse = (x, y) => send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y })
const frames = (n = 2) => ev(`new Promise(r=>{let i=${n};const f=()=>--i?requestAnimationFrame(f):r(1);requestAnimationFrame(f)})`)

const result = { origin, at: new Date().toISOString(), chromium: path.basename(path.dirname(path.dirname(chrome))), checks: [] }
const check = (name, pass, detail) => { result.checks.push({ name, pass: !!pass, detail }); console.log(`${pass ? 'PASS' : 'FAIL'}  ${name}${detail === undefined ? '' : '  ' + JSON.stringify(detail)}`) }

await send('Page.enable'); await send('Fetch.enable', { patterns: [{ urlPattern: '*tali-motion*' }] })
await send('Page.addScriptToEvaluateOnNewDocument', { source: `window.__raf=0;const __r=window.requestAnimationFrame.bind(window);window.requestAnimationFrame=function(c){window.__raf++;return __r(c)};` })
// Wait for the app, not the clock: with a fixed 4.5 s sleep a cold load (first run after a server start) could reach
// the harness setup before the legacy card existed and crash it. Fails the run loudly if not ready within 20 s.
async function appReady() {
  const t0 = Date.now()
  for (;;) {
    await sleep(250)
    let ok = false
    try { ok = await ev(`document.readyState==='complete'&&typeof setBar==='function'&&typeof showPage==='function'&&!!document.getElementById('rb1')&&typeof ACCOUNTS==='object'&&Object.keys(ACCOUNTS).length>=2&&!!activeAcct`) } catch { /* navigating */ }
    if (ok) break
    if (Date.now() - t0 > 20000) throw new Error('the dashboard preview was not ready within 20 s')
  }
  await sleep(1500)   // the first render's own entrance motion and meter settling
}
async function open({ width = 1280, height = 800, touch = false, reduce = false, block = [] } = {}) {
  blocked = block
  await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: touch })
  await send('Emulation.setTouchEmulationEnabled', { enabled: touch })
  await media(reduce)
  await send('Page.navigate', { url: `${origin}/app?preview=reset-confirm` }); await appReady()
  // Harness: the legacy limit card is hidden for API accounts; make it measurable (it is never shown this way to users).
  await ev(`(()=>{const b=document.getElementById('rb1');let e=b;while(e&&e!==document.body){if(getComputedStyle(e).display==='none'){e.hidden=false;e.style.setProperty('display','block','important')}e.classList.remove('sk-out');e=e.parentElement}
    window.__q={
      live(){payoutLiveness={acct:activeAcct,live:true};legacyFreshness={account:activeAcct,until:performance.now()+600000}},
      set(p,limit=1000){setBar(1,p,p*limit/100,limit,limit-p*limit/100,[])},
      pct(){const b=document.getElementById('rb1');return +(b.getBoundingClientRect().width/b.parentElement.getBoundingClientRect().width*100).toFixed(2)},
      anims(){return document.getElementById('rb1').getAnimations().filter(a=>a.playState==='running').length},
      async sample(ms){const out=[];const t0=performance.now();while(performance.now()-t0<ms){await new Promise(r=>requestAnimationFrame(r));out.push(this.pct())}return out}};
    return 1})()`)
}

// ── 1. Cascade: bars have no CSS transition; under reduced motion nothing transitions or animates ──
await open()
const barStyle = await ev(`(()=>{const s=getComputedStyle(document.getElementById('rb1'));const m=document.querySelector('.meter-bar>span');const t=m&&getComputedStyle(m);
  return{property:s.transitionProperty,duration:s.transitionDuration,meterSpan:t?t.transitionProperty+' '+t.transitionDuration:'no challenge meter on screen'}})()`)
check('legacy .bar-fill has no CSS transition (motion allowed)', barStyle.property === 'none' || /^0s(, 0s)*$/.test(barStyle.duration), barStyle)
check('challenge .meter-bar>span has no CSS transition', !/\d/.test(barStyle.meterSpan) || /^none|0s$/.test(barStyle.meterSpan.split(' ')[0]) || / 0s$/.test(barStyle.meterSpan), barStyle.meterSpan)
await media(true); await frames()
const scan = await ev(`(()=>{const ms=v=>Math.max(...v.split(',').map(x=>parseFloat(x)*(x.trim().endsWith('ms')?1:1000)));const bad=[];
  for(const el of document.querySelectorAll('*')){const s=getComputedStyle(el);const t=ms(s.transitionDuration)+ms(s.transitionDelay),a=s.animationName!=='none'?ms(s.animationDuration)+ms(s.animationDelay):0;
  if(t>0.011||a>0.011)bad.push((el.id||el.className||el.tagName)+' t='+t+' a='+a)}return{elements:document.querySelectorAll('*').length,bad:bad.slice(0,10),count:bad.length}})()`)
check('reduced motion: no element transitions or animates longer than 0.01 ms', scan.count === 0, scan)
check('reduced motion: legacy .bar-fill still has no transition', /^(none|all)$/.test(await ev(`getComputedStyle(document.getElementById('rb1')).transitionProperty`)) && /^0s|1e-05s/.test(await ev(`getComputedStyle(document.getElementById('rb1')).transitionDuration`)))
await media(false)

// ── 2. Legacy meter sequence with real Web Animations ──
await ev('TaliMotion.forget(); __q.live(); __q.set(20)')
check('first view is drawn at its figure, not animated from zero', (await ev('__q.anims()')) === 0 && Math.abs((await ev('__q.pct()')) - 20) < 0.5, await ev('__q.pct()'))
await ev('__q.set(20)'); check('identical reading does not move', (await ev('__q.anims()')) === 0)
await ev('__q.set(30)'); const move = await ev('(async()=>({anims:__q.anims(),frames:await __q.sample(700)}))()')
check('confirmed same-account change moves, never past its figure, and settles', move.anims === 1 && Math.max(...move.frames) <= 30.05 && Math.abs(move.frames.at(-1) - 30) < 0.1 && move.frames[0] < 30,
  { first: move.frames[0], peak: Math.max(...move.frames), last: move.frames.at(-1), frames: move.frames.length })
await ev('__q.set(95)'); const crit = await ev('({anims:__q.anims(),pct:__q.pct()})')
check('critical reading appears immediately (no animation, full figure in the same frame)', crit.anims === 0 && Math.abs(crit.pct - 95) < 0.5, crit)
await ev('__q.set(97)'); check('a deeper breach is not interpolated', (await ev('__q.anims()')) === 0 && Math.abs((await ev('__q.pct()')) - 97) < 0.5)
await ev('__q.set(60)'); check('leaving critical (status change) is drawn at once', (await ev('__q.anims()')) === 0)
await ev('__q.set(55)'); await sleep(50); await ev('__q.set(70)'); check('confirmed change within one status moves (Caution 55 -> 70)', (await ev('__q.anims()')) === 1); await sleep(700)
await ev('__q.set(74)'); await sleep(700)
await ev('__q.set(75)'); check('Caution 74 -> Warning 75 (same orange) is drawn at once', (await ev('__q.anims()')) === 0 && Math.abs((await ev('__q.pct()')) - 75) < 0.5)
await ev('__q.set(74)'); check('Warning 75 -> Caution 74 is drawn at once', (await ev('__q.anims()')) === 0 && Math.abs((await ev('__q.pct()')) - 74) < 0.5)
await ev('__q.set(70)'); await sleep(700)
await ev('legacyFreshness=null; __q.set(72)'); check('stale reading is drawn at once', (await ev('__q.anims()')) === 0 && Math.abs((await ev('__q.pct()')) - 72) < 0.5)
await ev('__q.live(); __q.set(74)'); check('recovery after stale is drawn at once', (await ev('__q.anims()')) === 0)
await ev('__q.set(76, 2000)'); check('a changed limit is a new rule, drawn at once', (await ev('__q.anims()')) === 0)
const accts = await ev(`(()=>({a:activeAcct,b:Object.keys(ACCOUNTS).find(k=>k!==activeAcct)}))()`)
await ev(`switchAccount(${JSON.stringify(accts.b)}); switchAccount(${JSON.stringify(accts.a)})`); await frames()
await ev('__q.live(); __q.set(66, 2000)')
check('A -> B -> A: nothing is remembered across the switch (drawn at once)', (await ev('__q.anims()')) === 0 && Math.abs((await ev('__q.pct()')) - 66) < 0.5, accts)
await ev('__q.set(68, 2000)'); check('after A -> B -> A, the next confirmed change on A moves', (await ev('__q.anims()')) === 1); await sleep(700)

// ── 3. Reduced motion switched on during a move ──
await ev('TaliMotion.forget(); __q.live(); __q.set(10)'); await ev('__q.set(40)')
const before = await ev('({anims:__q.anims(),pct:__q.pct()})'); await sleep(80); await media(true); await frames()
const after = await ev('({anims:__q.anims(),pct:__q.pct(),motion:document.documentElement.dataset.motion})')
check('reduced motion turned on mid-move: the move stops and the bar shows the final figure', before.anims === 1 && after.anims === 0 && Math.abs(after.pct - 40) < 0.5 && after.motion === 'reduced', { before, after })
await ev('__q.set(45)'); check('under reduced motion, a confirmed change is drawn at once', (await ev('__q.anims()')) === 0 && Math.abs((await ev('__q.pct()')) - 45) < 0.5)

// ── 4. showPage() scroll-to-top ──
// Each iteration first waits until scrolling has settled (scrollY unchanged for 5 frames). Without this the
// reduced-motion iteration could start while the previous iteration's smooth scroll was still running, so its
// precondition scroll to 3000 was overtaken (observed: start 759 on a cold first run, 2985 on warm runs).
// The precondition is asserted exactly, not loosely, so a harness race fails instead of passing by luck.
const SETTLE = `async(limit=600)=>{let last=-1,same=0,n=0;for(;n<limit&&same<5;n++){await new Promise(r=>requestAnimationFrame(r));if(scrollY===last)same++;else{same=0;last=scrollY}}return same>=5}`
for (const reduce of [false, true]) {
  await media(reduce)
  const y = await ev(`(async()=>{const settle=${SETTLE};if(!document.getElementById('__spacer')){const d=document.createElement('div');d.id='__spacer';d.style.height='6000px';document.querySelector('.page.active').appendChild(d)}
    const settledBefore=await settle();window.scrollTo({top:3000,behavior:'instant'});const settledAt3000=await settle();const start=scrollY;showPage('dash');const sync=scrollY;
    await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));const twoFrames=scrollY;const arrived=await settle();return{settledBefore,settledAt3000,start,sync,twoFrames,arrived,end:scrollY}})()`)
  const ready = y.settledBefore && y.settledAt3000 && y.start === 3000
  if (reduce) check('showPage under reduced motion jumps to the top at once', ready && y.sync === 0 && y.twoFrames === 0, y)
  else {
    check('showPage with motion allowed scrolls smoothly (not at the top after one frame)', ready && y.twoFrames > 0 && y.twoFrames < 3000, y)
    check('showPage with motion allowed: the smooth scroll arrives at the top', y.arrived && y.end === 0, y)
  }
}
await media(false)

// ── 5. Cursor: capability, leaving the window, module failures ──
const cursorState = () => ev(`(()=>{const c=document.getElementById('cur'),s=getComputedStyle(c),r=c.getBoundingClientRect(),h=document.documentElement.classList;
  return{tmCursor:h.contains('tm-cursor'),live:h.contains('tm-cursor-live'),system:getComputedStyle(document.querySelector('.bnav-item')).cursor,plain:getComputedStyle(document.querySelector('.page.active')||document.body).cursor,
  drawn:s.display!=='none'&&s.visibility!=='hidden'&&+s.opacity>0,x:Math.round(r.left+r.width/2),y:Math.round(r.top+r.height/2),motion:!!window.TaliMotion}})()`)
const nativeShown = (st) => !st.drawn && st.system !== 'none' && st.plain !== 'none'
await open()                                                             // fresh load, no pointer move yet
let c = await cursorState()
check('initial load, desktop mouse, before any move: native cursor shown, nothing drawn', c.tmCursor && !c.live && nativeShown(c), c)
await mouse(290, 190); await sleep(50); await mouse(300, 200); await sleep(100)
c = await cursorState()
check('after a real mouse move: branded cursor drawn at the pointer, native hidden', c.tmCursor && c.live && c.drawn && c.system === 'none' && c.plain === 'none' && Math.abs(c.x - 300) <= 1 && Math.abs(c.y - 200) <= 1, c)
await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 1400, y: 900 }); await sleep(100)   // outside the 1280x800 viewport
let left = await cursorState(); let how = 'CDP mouse move outside the viewport'
if (left.drawn) { await ev(`document.documentElement.dispatchEvent(new MouseEvent('mouseout',{bubbles:true,relatedTarget:null}))`); left = await cursorState(); how = 'synthetic mouseout with no related target (CDP move did not leave the window)' }
check('pointer leaves the window: native cursor back, drawn cursor hidden', nativeShown(left) && !left.live, { ...left, how })
await mouse(500, 400); await sleep(100); c = await cursorState()
check('re-entry: branded cursor drawn again at the pointer (ring starts there)', c.drawn && c.system === 'none' && c.plain === 'none' && Math.abs(c.x - 500) <= 1 && Math.abs(c.y - 400) <= 1, c)
await ev(`window.dispatchEvent(new Event('blur'))`); c = await cursorState()
check('window blur: native cursor back, drawn cursor hidden', nativeShown(c) && !c.live, { ...c, how: 'blur event dispatched to window (headless has no OS focus change)' })
await mouse(510, 410); await sleep(50)
await send('Emulation.setTouchEmulationEnabled', { enabled: true }); await frames()   // setEmulatedMedia does not emulate pointer/hover; touch emulation does
const fine = await ev(`matchMedia('(hover: hover) and (pointer: fine)').matches`)
c = await cursorState()
check('capability changes to touch while drawn: native cursor back at once, nothing drawn', !fine && !c.tmCursor && !c.live && nativeShown(c), { emulatedFine: fine, ...c })
await send('Emulation.setTouchEmulationEnabled', { enabled: false }); await frames(); c = await cursorState()
check('capability back to mouse, before any move: native cursor still shown', c.tmCursor && !c.live && nativeShown(c), c)
await mouse(320, 220); await sleep(50); c = await cursorState()
check('then a mouse move: branded cursor resumes', c.drawn && c.system === 'none' && c.plain === 'none', c)
await media(true); await frames(); c = await cursorState()
check('reduced motion turned on while drawn: native cursor back at once, nothing drawn', !c.tmCursor && !c.live && nativeShown(c), c)
await media(false); await frames(); c = await cursorState()
check('reduced motion turned off, before any move: native cursor still shown', c.tmCursor && !c.live && nativeShown(c), c)
await mouse(330, 230); await sleep(50); c = await cursorState()
check('then a mouse move: branded cursor resumes', c.drawn && c.system === 'none' && c.plain === 'none', c)

for (const [block, label] of [[['/tali-motion.js'], 'motion script fails to load'], [['/tali-motion.css'], 'motion stylesheet fails to load'], [['/tali-motion.js', '/tali-motion.css'], 'both fail to load']]) {
  for (const env of [{ touch: false, reduce: false }, { touch: false, reduce: true }, { touch: true, reduce: false }]) {
    await open({ ...env, block })
    const c0 = await cursorState()
    check(`${label} (${env.touch ? 'touch' : 'mouse'}${env.reduce ? ', reduced motion' : ''}): before any move the native cursor is shown`, nativeShown(c0), c0)
    const r0 = await ev('window.__raf'); await mouse(200, 150); await sleep(1500); const r1 = await ev('window.__raf'); await sleep(1000); const r2 = await ev('window.__raf')
    c = await cursorState()
    const wantDrawn = !block.includes('/tali-motion.js') && !env.touch && !env.reduce
    const name = `${label} (${env.touch ? 'touch' : 'mouse'}${env.reduce ? ', reduced motion' : ''})`
    check(`${name}: ${wantDrawn ? 'after a move, branded cursor drawn and native hidden' : 'native cursor visible, nothing drawn'}; no idle frame loop`,
      (wantDrawn ? c.drawn && c.system === 'none' && c.plain === 'none' : !c.drawn && c.system !== 'none') && r2 - r1 <= 2,
      { ...c, framesAfterSettle: r2 - r1, framesDuringMove: r1 - r0 })
    if (!env.touch && !env.reduce) {
      const bars = await ev(`(async()=>{__q.live();__q.set(20);await new Promise(r=>setTimeout(r,1600));__q.set(60);const anims=__q.anims(),f=await __q.sample(1800);return{anims,peak:Math.max(...f),last:f.at(-1)}})()`)
      // The page's own .bar-fill no longer transitions, so meters stay honest without the optional motion files.
      check(`${label}: meters are drawn at their figure at once (base page CSS)`, bars.anims === 0 && Math.abs(bars.last - 60) < 0.5 && bars.peak <= 60.05, bars)
    }
  }
}

result.failures = result.checks.filter((x) => !x.pass).map((x) => x.name)
console.log(`\n${result.checks.length - result.failures.length}/${result.checks.length} checks pass`)
if (outFile) fs.writeFileSync(outFile, JSON.stringify(result, null, 2) + '\n')
ws.close(); proc.kill()
try { fs.rmSync(profile, { recursive: true, force: true }) } catch { /* Chromium may still hold files */ }
process.exit(result.failures.length ? 1 : 0)

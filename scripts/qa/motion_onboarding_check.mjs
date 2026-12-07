// Acceptance checks for the connection journey rail (frontend/public/motion/connection-journey.*), in real Chromium
// through the DevTools protocol, against the QA journey server (synthetic connect lifecycle, nothing external):
//
//   node scripts/qa/journey_preview_server.mjs 5366
//   node scripts/qa/motion_onboarding_check.mjs [origin] [out.json] [path/to/chrome.exe]
//
// Every station is compared with the app's own state, sampled every 100 ms. Exit code 1 when a check fails.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const origin = process.argv[2] || 'http://127.0.0.1:5366'
const outFile = process.argv[3] || ''
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(origin)) throw new Error('loopback only')
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const chrome = process.argv[4] || (fs.existsSync(pw) && fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()
  .map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')).find((p) => fs.existsSync(p)))
if (!chrome) throw new Error('No Chromium found: pass the path to chrome.exe')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-qa-journey-'))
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
// pass === null: the fixture cannot exercise the check. Reported as SKIP (never as a pass) and listed in result.skipped.
const check = (name, pass, detail) => { const skip = pass === null; result.checks.push({ name, pass: skip ? null : !!pass, detail }); console.log(`${skip ? 'SKIP' : pass ? 'PASS' : 'FAIL'}  ${name}${detail === undefined ? '' : '  ' + JSON.stringify(detail)}`) }

await send('Page.enable'); await send('Fetch.enable', { patterns: [{ urlPattern: '*motion*' }] })
await send('Page.addScriptToEvaluateOnNewDocument', { source: `window.__cls={load:0,post:0,mark:false,rail:0,entries:[]};try{new PerformanceObserver(l=>{for(const e of l.getEntries()){if(e.hadRecentInput)continue;window.__cls[window.__cls.mark?'post':'load']+=e.value;if(!window.__cls.mark)continue;const src=(e.sources||[]).map(x=>{const n=x.node;if(!n||!n.nodeType)return'?';const el=n.nodeType===1?n:n.parentElement;const r=document.getElementById('tcjJourney');const near=r&&(r.contains(el)||(r.parentElement&&r.parentElement.contains(el)&&!!(r.compareDocumentPosition(el)&Node.DOCUMENT_POSITION_FOLLOWING)&&r.parentElement!==document.body));if(near)window.__cls.railHit=true;return (near?'RAIL:':'')+(el.id||el.className||el.tagName).toString().slice(0,40)});const ev=window.__cls.railEvents||[];if(src.some(x=>x.startsWith('RAIL:'))&&ev.some(t=>e.startTime>=t-20&&e.startTime-t<120))window.__cls.rail+=e.value;window.__cls.entries.push({v:+e.value.toFixed(4),t:Math.round(e.startTime),src})}}).observe({type:'layout-shift',buffered:true});window.__cls.railEvents=[];let ro=null,seen=null,lastH=-1;new MutationObserver(()=>{const r=document.getElementById('tcjJourney');if(!r)return;if(r!==seen){seen=r;ro=new ResizeObserver(()=>{const h=r.offsetHeight;if(h!==lastH){lastH=h;window.__cls.railEvents.push(performance.now())}});ro.observe(r)}}).observe(document.documentElement,{childList:true,subtree:true});let parent=null;setInterval(()=>{const r=document.getElementById('tcjJourney');const p=r&&!r.hidden?r.parentElement:null;if(p!==parent){parent=p;window.__cls.railEvents.push(performance.now())}},16)}catch(_){}` })

async function load({ width = 1280, height = 800, touch = false, reduce = false, block = [] } = {}) {
  blocked = block
  await fetch(origin + '/__qa/reset', { method: 'POST' })
  await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: touch })
  await send('Emulation.setTouchEmulationEnabled', { enabled: touch })
  await media(reduce)
  await send('Page.navigate', { url: `${origin}/app` }); await sleep(3500)
  await ev(`window.__cls.mark=true`)
}
// The rail and the app's own state, side by side.
const SAMPLE = `(()=>{const J=window.TaliConnectionJourney?TaliConnectionJourney.state():null,p=document.getElementById('tcjJourney');
  const key=J&&J.key,ms=key?getManualSyncState(key):null,im=key&&window.TaliAccountSetup?null:null;
  const where=!p||p.hidden?'hidden':p.classList.contains('tcj-docked')?(p.closest('#setup-sheet')?'setup':p.closest('#add-acct-sheet')?'add':'?'):'strip';
  return{t:performance.now(),J,where,loading:!!addAcctFlowState.loading,error:addAcctFlowState.error||'',active:activeAcct,sync:ms&&{status:ms.status,label:ms.label},
    classes:p?[...p.querySelectorAll('.tcj-st')].map(g=>g.getAttribute('class').replace('tcj-st is-','')):[],subs:p?[...p.querySelectorAll('.tcj-sub')].map(s=>s.textContent):[],
    running:p?p.getAnimations({subtree:true}).filter(a=>a.playState==='running'&&(a.effect.getTiming().duration>20||a.effect.getTiming().iterations===Infinity)).length:0,what:p?p.getAnimations({subtree:true}).filter(a=>a.playState==='running').map(a=>(a.animationName||a.transitionProperty||'waapi')+':'+a.effect.getTiming().duration):[],status:p?p.querySelector('.tcj-status').textContent:''}})()`
async function connect(token) {
  await ev(`(async()=>{openAddAccountFlow();await new Promise(r=>setTimeout(r,700));setAddAccountPath('matchtraderApi');return 1})()`)
  await ev(`document.getElementById('mtApiTokenInput').value=${JSON.stringify(token)}`)
  const r = await rectOf('#addAcctFooter .btn-blue'); await click(r.x, r.y)
}
const rectOf = (sel) => ev(`(()=>{const e=document.querySelector(${JSON.stringify(sel)});if(!e)return null;e.scrollIntoView({block:'nearest'});const r=e.getBoundingClientRect();return{x:r.x+r.width/2,y:r.y+r.height/2}})()`)
async function samples(ms, every = 100) { const out = []; for (let t = 0; t < ms; t += every) { out.push(await ev(SAMPLE)); await sleep(every) } return out }
const steps = (xs, f) => xs.map(f).filter((v, i, a) => i === 0 || v !== a[i - 1])

// ── 1. A successful connection, end to end (desktop) ──
await load()
await connect('qa-token-abcdefghijklmnopqrstuvwxyz')
let s = await samples(9000)
const verifying = s.filter((x) => x.J && x.J.verify === 'active')
check('verify: in progress while the app waits on the server, docked in the add-account sheet', verifying.length > 0 && verifying.every((x) => x.loading && x.where === 'add'), { n: verifying.length, where: [...new Set(verifying.map((x) => x.where))] })
const firstConnected = s.findIndex((x) => x.J && x.J.connect === 'done')
check('connected: only once the app has activated the new mtapi account (authentication confirmed)', firstConnected > 0 && s.slice(firstConnected).every((x) => /^mtapi:/.test(x.active)) && s.slice(0, firstConnected).every((x) => !/^mtapi:/.test(x.active) || x.loading), { at: firstConnected, active: s[firstConnected] && s[firstConnected].active })
const syncMismatch = s.filter((x) => x.J && x.J.connect === 'done' && x.sync).filter((x) => {
  const want = x.sync.status === 'failed' ? 'failed' : x.sync.status === 'success' ? 'done' : x.sync.status === 'syncing' ? (x.sync.label === 'queued' ? 'queued' : 'active') : x.J.sync
  return want !== x.J.sync })
check('first sync: the station always equals the app’s own sync state', syncMismatch.length === 0, { sequence: steps(s, (x) => x.J ? x.J.sync : ''), mismatches: syncMismatch.length })
check('after connecting, the rail is a strip on the dashboard (the sheet closed)', s.some((x) => x.J && x.J.connect === 'done' && x.where === 'strip'))
// The app opens the setup sheet on the first snapshot: the rail docks there.
s = s.concat(await samples(3000))
check('the setup sheet opens on the first snapshot and the rail docks inside it', s.some((x) => x.where === 'setup'), steps(s, (x) => x.where))
// History: the app learns the import outcome once its import screen polls.
await ev(`document.querySelector('#setup-sheet [data-act="import"]').click()`)
s = await samples(7000)
const histApp = await ev(`TaliAccountSetup&&TaliAccountSetup.isEnabled()?1:0`)
const hseq = steps(s, (x) => x.J.history + (x.J.trades != null ? ':' + x.J.trades : ''))
check('history: importing (with the app’s count), then complete, from the app’s adopted import status', s.some((x) => x.J.history === 'active') && s.at(-1).J.history === 'done' && s.at(-1).classes[3] === 'done', { hseq, enabled: histApp })
check('history: never shown complete while the app’s import screen still says importing', s.every((x) => x.J.history !== 'done' || !/Importing trade history/.test(x.status) ), steps(s, (x) => x.status))
// Setup is optional: a skip does not complete it.
await ev(`document.querySelector('#setup-sheet [data-act="continueSetup"]').click()`); await sleep(600)
let st = await ev(SAMPLE)
check('setup: the real step index (1 of n) drives the station; it is marked optional', st.J.setup === 'active' && st.J.step === 1 && st.J.steps >= 2 && /optional/i.test(st.status), { step: st.J.step, steps: st.J.steps, status: st.status })
await ev(`document.querySelector('#setup-sheet [data-act="skip"]')?.click()`); await sleep(600)
st = await ev(SAMPLE)
check('setup: skipping a step does not complete the optional station', st.J.setup !== 'done' && st.classes[4] !== 'done', { setup: st.J.setup, cls: st.classes[4], sub: st.subs[4] })
check('nothing in the rail is a live region: the app’s own announcements are not repeated', await ev(`document.querySelectorAll('#tcjJourney [aria-live], #tcjJourney [role="status"], #tcjJourney [role="alert"], #tcjJourney[aria-live]').length`) === 0)
check('no spinner runs once nothing is in progress', (await ev(SAMPLE)).running === 0 || (await ev(SAMPLE)).J.setup === 'active', { running: (await ev(SAMPLE)).running })
result.perf.clsDesktop = await ev(`({load:+window.__cls.load.toFixed(4),postLoad:+window.__cls.post.toFixed(4),fromRail:+window.__cls.rail.toFixed(4),top:window.__cls.entries.sort((a,b)=>b.v-a.v).slice(0,5)})`)
console.log('layout shift (desktop journey):', JSON.stringify(result.perf.clsDesktop))

// ── 2. Saving the setup completes the optional station (server-confirmed) ──
await load()
await connect('qa-token-abcdefghijklmnopqrstuvwxyz'); await sleep(7500)
await ev(`document.querySelector('#setup-sheet [data-act="import"]').click()`); await sleep(5500)
await ev(`document.querySelector('#setup-sheet [data-act="continueSetup"]').click()`); await sleep(600)
const saved = await ev(`(async()=>{const w=(ms)=>new Promise(r=>setTimeout(r,ms));const seen=[];
  for(let i=0;i<8;i++){const sh=document.getElementById('setup-sheet');if(!sh.classList.contains('open'))break;
    const opt=sh.querySelector('#setupBody .su-opt, #setupBody button[aria-pressed="false"]');const inp=sh.querySelector('#setupBody input[type="text"], #setupBody input[inputmode]');
    if(inp&&!inp.value){inp.value='100000';inp.dispatchEvent(new Event('input',{bubbles:true}))}else if(opt)opt.click();
    await w(120);const last=/Save/.test(sh.querySelector('#setupPrimary')?.textContent||'');seen.push(TaliConnectionJourney.state().setup);
    sh.querySelector('#setupPrimary')?.click();await w(700);if(last)break}
  return{seen,after:TaliConnectionJourney.state().setup,cls:document.querySelector('#tcjJourney .tcj-st[data-st="setup"]').getAttribute('class')}})()`)
check('setup: done only after the server saved it; never before', saved.seen.every((x) => x !== 'done') && saved.after === 'done' && /is-done/.test(saved.cls), saved)

// ── 3. A refused token stops at Verify ──
await load()
await connect('qa-token-decline-abcdefghijklmnopqrstuv'); s = await samples(2500)
let end = s.at(-1)
check('refused: Verify fails in red; nothing after it moves; no account added', end.J.verify === 'failed' && ['connect', 'sync', 'history', 'setup'].every((k) => end.J[k] === 'idle') && !/^mtapi:/.test(end.active) && end.classes[0] === 'failed', { classes: end.classes, active: end.active })
check('refused: the form shows the app’s own message; the rail does not repeat it', !!end.error && !end.status.includes(end.error) && /reason is shown in the form/.test(end.status), { status: end.status })
check('refused: no spinner keeps running', end.running === 0, { running: end.running })
await ev(`document.getElementById('mtApiTokenInput').value='qa-token-abcdefghijklmnopqrstuvwxyz'`)
const retry = await rectOf('#addAcctFooter .btn-blue'); await click(retry.x, retry.y); s = await samples(2500)
check('retry after a refusal starts again and connects only when the app activates the account', s.some((x) => x.J.verify === 'active') && s.at(-1).J.connect === 'done' && /^mtapi:/.test(s.at(-1).active))

// ── 4. Saved but not active (pending review): not shown as connected ──
await load()
await connect('qa-token-pending-abcdefghijklmnopqrstu'); s = await samples(3000)
end = s.at(-1)
check('pending review: Verify fails; Connected is never shown', end.J.verify === 'failed' && s.every((x) => !x.J || x.J.connect !== 'done'), { verify: end.J.verify, error: end.error })

// ── 5. Each history outcome stays distinct ──
const outcomes = {}
for (const [word, want, look, sub] of [['limited', 'limited', 'partial', 'limited'], ['empty', 'empty', 'partial', 'no trades'], ['interrupted', 'interrupted', 'partial', 'interrupted'], ['unavailable', 'failed', 'failed', 'failed']]) {
  await load()
  await connect(`qa-token-${word}-abcdefghijklmnopqrstuvwx`); await sleep(7500)
  await ev(`document.querySelector('#setup-sheet [data-act="import"]').click()`); await sleep(5500)
  const x = await ev(SAMPLE); outcomes[word] = { history: x.J.history, cls: x.classes[3], sub: x.subs[3] }
  check(`history ${word}: shown as ${want}, never as a plain complete check`, x.J.history === want && x.classes[3] === look && x.subs[3] === sub, outcomes[word])
}
check('the five history outcomes are all distinguishable', new Set(['done', ...Object.values(outcomes).map((o) => o.history + '/' + o.sub)]).size === 5, outcomes)

// ── 6. A failed first sync ──
await load()
await connect('qa-token-failsync-abcdefghijklmnopqrs'); s = await samples(6000)
end = s.at(-1)
check('a failed first sync is shown failed, as the app reports it', end.J.sync === 'failed' && end.classes[2] === 'failed' && end.sync && end.sync.status === 'failed', { sync: end.sync, cls: end.classes[2] })

// ── 7. Hide ──
await load()
await connect('qa-token-abcdefghijklmnopqrstuvwxyz'); await sleep(2200)
const hide = await rectOf('#tcjJourney .tcj-hide'); await click(hide.x, hide.y); await sleep(200)
const hid = await ev(`({hidden:document.getElementById('tcjJourney').hidden,focusInRail:document.getElementById('tcjJourney').contains(document.activeElement)})`)
await sleep(5000)
check('Hide dismisses the rail, moves focus out of it, and it stays hidden as the journey continues', hid.hidden && !hid.focusInRail && await ev(`document.getElementById('tcjJourney').hidden`), hid)

// ── 8. Reduced motion: the same states, no motion ──
await load({ reduce: true })
await connect('qa-token-abcdefghijklmnopqrstuvwxyz'); s = await samples(7000)
check('reduced motion: nothing animates at any sample; the states still change', s.every((x) => x.running === 0) && s.at(-1).J.connect === 'done' && s.some((x) => x.J && x.J.sync === 'active'), { maxRunning: Math.max(...s.map((x) => x.running)), what: [...new Set(s.flatMap((x) => x.what))], syncSeq: steps(s, (x) => x.J ? x.J.sync : '') })

// ── 9. Optional files missing: connecting works, no rail ──
for (const block of [['/motion/connection-journey.js'], ['/tali-motion.js']]) {
  await load({ block })
  await connect('qa-token-abcdefghijklmnopqrstuvwxyz'); await sleep(3000)
  const r = await ev(`({rail:!!document.getElementById('tcjJourney')&&!document.getElementById('tcjJourney').hidden,active:activeAcct})`)
  check(`blocked ${block.join(' + ')}: the account connects; no rail`, !r.rail && /^mtapi:/.test(r.active), r)
}

// ── 10. Phone ──
await load({ width: 390, height: 844, touch: true })
await connect('qa-token-abcdefghijklmnopqrstuvwxyz'); s = await samples(4000)
const strip = await ev(`(()=>{const p=document.getElementById('tcjJourney');const r=p.getBoundingClientRect();return{w:Math.round(r.width),fixed:getComputedStyle(p).position}})()`)
check('phone: docked during verify, then a fixed strip that fits the screen', s.some((x) => x.where === 'add') && s.some((x) => x.where === 'strip') && strip.w <= 390, { where: steps(s, (x) => x.where), strip })
result.perf.clsPhone = await ev(`({load:+window.__cls.load.toFixed(4),postLoad:+window.__cls.post.toFixed(4),fromRail:+window.__cls.rail.toFixed(4),top:window.__cls.entries.sort((a,b)=>b.v-a.v).slice(0,5)})`)
await load({ width: 390, height: 844, touch: true, block: ['/motion/connection-journey.js', '/motion/connection-journey.css'] })
await connect('qa-token-abcdefghijklmnopqrstuvwxyz'); await sleep(4000)
result.perf.clsPhoneWithout = await ev(`({load:+window.__cls.load.toFixed(4),postLoad:+window.__cls.post.toFixed(4),fromRail:+window.__cls.rail.toFixed(4),top:window.__cls.entries.sort((a,b)=>b.v-a.v).slice(0,5)})`)
console.log('layout shift, phone journey (first 4 s after connecting), with the rail:', JSON.stringify(result.perf.clsPhone), 'without:', JSON.stringify(result.perf.clsPhoneWithout))
check('the rail causes no post-load layout shift: no shifted element is the rail, inside it, or after it in its container', result.perf.clsPhone.fromRail === 0 && result.perf.clsDesktop.fromRail === 0, { phone: result.perf.clsPhone, desktop: result.perf.clsDesktop, phoneWithout: result.perf.clsPhoneWithout })

// ── 11. Scope: one journey per session and per connection attempt (independent HOLD on bb4cde1) ──
const railText = `(()=>{const p=document.getElementById('tcjJourney');return p&&!p.hidden?p.textContent:''})()`
// 11a. Connect A, Hide, then a second new connection in the same tab, without a reload.
await load()
await connect('qa-token-abcdefghijklmnopqrstuvwxyz'); await sleep(2600)
const a = await ev(SAMPLE)
const hideA = await rectOf('#tcjJourney .tcj-hide'); await click(hideA.x, hideA.y); await sleep(200)
await ev(`(async()=>{const c=document.querySelector('#setup-sheet.open #setupClose');if(c){c.click();await new Promise(r=>setTimeout(r,400))}openAddAccountFlow();await new Promise(r=>setTimeout(r,700));setAddAccountPath('matchtraderApi');return 1})()`)
const b0 = await ev(SAMPLE)
check('second connection, after Hide, no reload: the token step shows a fresh rail with nothing of the first journey', a.J.connect === 'done' && b0.where === 'add' && b0.J.connect === 'idle' && b0.J.verify === 'idle' && !b0.J.dismissed && b0.J.attempt > a.J.attempt && !b0.status.includes(a.J.name), { first: { attempt: a.J.attempt, name: a.J.name }, second: { attempt: b0.J.attempt, where: b0.where, status: b0.status } })
await ev(`document.getElementById('mtApiTokenInput').value='qa-token-abcdefghijklmnopqrstuvwxyz'`)
const sub2 = await rectOf('#addAcctFooter .btn-blue'); await click(sub2.x, sub2.y)
s = await samples(3000)
check('second connection: verifies, connects and restarts first sync and history for its own attempt', s.some((x) => x.J.verify === 'active' && x.where === 'add') && s.at(-1).J.connect === 'done' && s.at(-1).J.attempt === b0.J.attempt && ['queued', 'active', 'done'].includes(s.at(-1).J.sync), { seq: steps(s, (x) => x.J.verify + '/' + x.J.connect + '/' + x.J.sync), attempt: s.at(-1).J.attempt })

// 11b. Switching the dashboard to another account does not change the journey's account. A second new connection
// (synthetic account 8) starts its own journey; switching the dashboard back to account 7 must leave it alone.
await ev(`(async()=>{const c=document.querySelector('#setup-sheet.open #setupClose');if(c){c.click();await new Promise(r=>setTimeout(r,400))}return 1})()`)
await connect('qa-token-acct8-abcdefghijklmnopqrstuvwxyz'); await sleep(3000)
const before = await ev(SAMPLE)
const others = await ev(`Object.keys(ACCOUNTS).filter(k=>/^mtapi:/.test(k)&&k!==${JSON.stringify(before.J.key)})`)
if (others.length) { await ev(`switchAccount(${JSON.stringify(others[0])})`); await sleep(800) }
const after = await ev(SAMPLE)
check('account switching: the rail keeps its own account and status; the other account changes nothing', before.J.key === 'mtapi:8' && others.includes('mtapi:7') && after.active === 'mtapi:7' && after.J.key === before.J.key && after.J.name === before.J.name && after.J.attempt === before.J.attempt && after.J.connect === 'done',
  { journey: before.J.key, switchedTo: after.active, others, keptKey: after.J.key, keptName: after.J.name === before.J.name })

// 11c. Same-tab session replacement by a second synthetic identity, through the app's own sign-in path.
await ev(`applyUserToTopbar({telegramUserId:'900000002',telegram_user_id:'900000002',firstName:'QA Two',username:'qa_two'})`); await sleep(200)
const r1 = await ev(SAMPLE)
check('same-tab replacement by another identity: the rail disappears and the journey is cleared', r1.where === 'hidden' && r1.J.connect === 'idle' && r1.J.key === null && r1.J.name === '' && String(r1.J.owner).startsWith('900000002#'), { where: r1.where, J: { connect: r1.J.connect, key: r1.J.key, owner: r1.J.owner } })
await ev(`(async()=>{openAddAccountFlow();await new Promise(r=>setTimeout(r,700));setAddAccountPath('matchtraderApi');return 1})()`)
const r2 = await ev(SAMPLE), r2t = await ev(railText)
check('the new identity’s first token step shows a fresh rail; the previous user’s account appears nowhere in it', r2.where === 'add' && r2.J.connect === 'idle' && !r2t.includes(before.J.name), { where: r2.where, text: r2t })
await ev(`closeAddAccountFlow()`)

// 11d. Sign-out / rejected session (clearStoredSession is what handleSessionRejected runs before reloading).
await load()
await connect('qa-token-abcdefghijklmnopqrstuvwxyz'); await sleep(2600)
const so0 = await ev(SAMPLE)
await ev(`clearStoredSession()`); await sleep(200)
const so1 = await ev(SAMPLE)
check('sign-out or a rejected session: the rail disappears and nothing of the account is kept', so0.J.connect === 'done' && so1.where === 'hidden' && so1.J.key === null && so1.J.name === '' && so1.J.connect === 'idle', { before: so0.J.connect, after: { where: so1.where, key: so1.J.key } })

// 11e. Stylesheet-only failure: the script loads, the stylesheet does not. No unstyled rail.
await load({ block: ['/motion/connection-journey.css'] })
await connect('qa-token-abcdefghijklmnopqrstuvwxyz'); await sleep(3000)
const nc = await ev(`({rail:!!document.getElementById('tcjJourney')&&!document.getElementById('tcjJourney').hidden,active:activeAcct,J:window.TaliConnectionJourney&&TaliConnectionJourney.state().connect})`)
check('blocked connection-journey.css only: the account connects; no (unstyled) rail is shown', !nc.rail && /^mtapi:/.test(nc.active) && nc.J === 'done', nc)

// ── 12. Late connect answers through the real connector (independent HOLD on 66f21ef) ──
// The QA server holds a connect answer until released (token "hold-<tag>"), so the order is chosen here.
const heldTags = async () => (await (await fetch(origin + '/__qa/held')).json())
const waitHeld = async (tag) => { for (let i = 0; i < 60; i++) { if ((await heldTags()).includes(tag)) return true; await sleep(100) } return false }
const release = (tag) => fetch(origin + '/__qa/release?tag=' + tag, { method: 'POST' })
const reopen = () => ev(`(async()=>{closeAddAccountFlow();await new Promise(r=>setTimeout(r,400));openAddAccountFlow();await new Promise(r=>setTimeout(r,700));setAddAccountPath('matchtraderApi');return 1})()`)
const submitTyped = async (token) => { await ev(`document.getElementById('mtApiTokenInput').value=${JSON.stringify(token)}`); const r = await rectOf('#addAcctFooter .btn-blue'); await click(r.x, r.y) }
const sheetState = `({open:document.getElementById('add-acct-sheet').classList.contains('open'),loading:!!addAcctFlowState.loading,error:addAcctFlowState.error||'',active:activeAcct,accounts:Object.keys(ACCOUNTS).filter(k=>/^mtapi:/.test(k)),J:TaliConnectionJourney.state()})`

// 12a. The dashboard shows account 8. A submitted (account 7), the sheet closed and reopened, B submitted (account 8
// again). A answers while B is still verifying: B's sheet must stay, and the dashboard must stay on account 8.
await load()
await connect('qa-token-acct8-abcdefghijklmnopqrstuvwxyz'); await sleep(3000)
await ev(`(async()=>{const c=document.querySelector('#setup-sheet.open #setupClose');if(c){c.click();await new Promise(r=>setTimeout(r,400))}openAddAccountFlow();await new Promise(r=>setTimeout(r,700));setAddAccountPath('matchtraderApi');return 1})()`)
const start12 = await ev(`activeAcct`)
await submitTyped('qa-token-hold-a-acct7-abcdefghijklmn'); const heldA = await waitHeld('a')
await reopen()
await submitTyped('qa-token-hold-b-acct8-abcdefghijklmn'); const heldB = await waitHeld('b')
await release('a'); await sleep(1500)
const mid = await ev(sheetState)
check('late success of an abandoned opening: B’s sheet stays open and verifying, the dashboard does not switch, A is listed', start12 === 'mtapi:8' && heldA && heldB && mid.open && mid.loading && mid.active === 'mtapi:8' && mid.accounts.includes('mtapi:7') && mid.J.verify === 'active' && mid.J.connect === 'idle',
  { start: start12, open: mid.open, loading: mid.loading, active: mid.active, accounts: mid.accounts, J: { verify: mid.J.verify, connect: mid.J.connect } })
await release('b'); await sleep(2500)
const fin = await ev(sheetState)
check('B’s own answer then connects B, and the journey is B’s', !fin.open && fin.active === 'mtapi:8' && fin.J.connect === 'done' && fin.J.key === 'mtapi:8' && fin.accounts.includes('mtapi:7'),
  { open: fin.open, active: fin.active, J: { connect: fin.J.connect, key: fin.J.key }, accounts: fin.accounts })

// 12b. A late refusal of an abandoned opening is not shown on the newer one.
await load()
await ev(`(async()=>{openAddAccountFlow();await new Promise(r=>setTimeout(r,700));setAddAccountPath('matchtraderApi');return 1})()`)
await submitTyped('qa-token-hold-c-decline-abcdefghijkl'); await waitHeld('c')
await reopen()
await submitTyped('qa-token-hold-d-acct7-abcdefghijklmn'); await waitHeld('d')
await release('c'); await sleep(800)
const rf = await ev(sheetState)
const formErr = await ev(`(document.getElementById('addAcctFlowBody')||document.body).textContent.includes('did not accept')`)
check('late refusal of an abandoned opening: the newer sheet shows no error and keeps verifying', rf.open && rf.loading && rf.error === '' && !formErr && rf.J.verify === 'active', { open: rf.open, loading: rf.loading, error: rf.error, formErr, verify: rf.J.verify })
await release('d'); await sleep(2500)
const rf2 = await ev(sheetState)
check('the newer opening’s own answer still connects it', !rf2.open && rf2.active === 'mtapi:7' && rf2.J.connect === 'done', { open: rf2.open, active: rf2.active, connect: rf2.J.connect })

// 12c. Same-user sign-in in this tab (a new session token) while a connect is waiting: its answer changes nothing.
await load()
await ev(`(async()=>{openAddAccountFlow();await new Promise(r=>setTimeout(r,700));setAddAccountPath('matchtraderApi');return 1})()`)
await submitTyped('qa-token-hold-e-acct7-abcdefghijklmn'); await waitHeld('e')
// What finishTelegramLogin does for the same user: store a new token (a new session epoch) and apply the user.
await ev(`(()=>{localStorage.setItem(TALI_SESSION_TOKEN_KEY,'preview-session-journey-2');taliSessionEpoch+=1;applyUserToTopbar(JSON.parse(localStorage.getItem('tali_user_v1')));return 1})()`)
await release('e'); await sleep(1500)
const rp = await ev(sheetState)
const statusText = await ev(`(document.getElementById('accountActionStatus')||{textContent:''}).textContent`)
check('same-user token replacement: the earlier session’s connect answer activates nothing and is not announced; the spinner stops', rp.active !== 'mtapi:7' && rp.J.connect === 'idle' && !rp.loading && !/connected/i.test(statusText), { active: rp.active, connect: rp.J.connect, loading: rp.loading, statusText })

// 12d. Sign-out while a connect is waiting.
await load()
await ev(`(async()=>{openAddAccountFlow();await new Promise(r=>setTimeout(r,700));setAddAccountPath('matchtraderApi');return 1})()`)
await submitTyped('qa-token-hold-f-acct7-abcdefghijklmn'); await waitHeld('f')
await ev(`clearStoredSession()`)
await release('f'); await sleep(1500)
const so = await ev(sheetState)
check('sign-out while connecting: the late answer activates nothing and adds no account to the signed-out page', so.active !== 'mtapi:7' && !so.accounts.includes('mtapi:7') && so.J.connect === 'idle', { active: so.active, accounts: so.accounts, connect: so.J.connect })

ws.close(); proc.kill(); await sleep(300); try { fs.rmSync(profile, { recursive: true, force: true }) } catch { /* locked */ }
const failed = result.checks.filter((c) => c.pass === false).length
result.skipped = result.checks.filter((c) => c.pass === null).map((c) => c.name)
result.pass = failed === 0
if (outFile) fs.writeFileSync(outFile, JSON.stringify(result, null, 1))
console.log(`${result.checks.length - failed - result.skipped.length}/${result.checks.length - result.skipped.length} checks pass` + (result.skipped.length ? `, ${result.skipped.length} skipped` : ''))
process.exit(failed ? 1 : 0)

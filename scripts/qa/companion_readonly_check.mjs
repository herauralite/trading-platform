// PA-014: ordinary dashboard viewing and monitoring never contacts the learning companion, and reading it never
// changes it. Real Chromium against the local live QA stack (loopback only, synthetic identities).
//
//   node scripts/qa/companion_readonly_check.mjs [page origin] [path/to/chrome.exe]
//
// Phase 1, monitoring: every /challenges/companion request (any method) is BLOCKED in the browser before it is sent,
// and counted. The dashboard is opened, reloaded, focused, hidden and shown, sent a storage event (another tab's
// sign-in), and scrolled to the Challenge progress card. Pass: no companion request was even attempted.
// Phase 2, the trader opens Challenges: GET (and its CORS preflight) is let through, POST still blocked. Pass: reads happen, no POST is
// attempted, and the companion's revision stays 0 across reads (nothing stored).
// The same browser-level block (phase 1) is how a read-only QA session can guarantee no companion write.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'

const origin = process.argv[2] || 'http://127.0.0.1:5320'
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(origin)) throw new Error('loopback page only')
if (!process.env.QA_SESSIONS) throw new Error('Set QA_SESSIONS to the active private launcher run')
const sessions = JSON.parse(fs.readFileSync(process.env.QA_SESSIONS, 'utf8'))
const api = new URL(sessions.api)
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(sessions.api)) throw new Error('QA API must be numeric loopback HTTP on an explicit port')
const destinations = new Set([new URL(origin).origin, api.origin])
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const chrome = process.argv[3] || (fs.existsSync(pw) && fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()
  .map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')).find((p) => fs.existsSync(p)))
if (!chrome) throw new Error('No Chromium found: pass the path to chrome.exe')

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const profile = fs.mkdtempSync(path.join(path.dirname(fs.realpathSync(process.env.QA_SESSIONS)), 'tali-qa-companion-'))
const proc = spawn(chrome, ['--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--headless=new', '--no-first-run',
  '--proxy-server=http://127.0.0.1:9', '--proxy-bypass-list=' + [...destinations].join(';'),
  '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--disable-sync', '--window-size=1280,900', 'about:blank'], { stdio: 'ignore' })
let pass = 0, fail = 0
const check = (name, ok, detail = '') => { if (ok) pass++; else fail++; console.log((ok ? 'PASS ' : 'FAIL ') + name + (ok ? '' : '  [' + String(detail).slice(0, 400) + ']')) }

async function cdp (wsUrl) {
  const ws = new WebSocket(wsUrl); let id = 0; const pending = new Map(), handlers = []
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
  ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) } else handlers.forEach((h) => h(m)) }
  return { send: (method, params = {}, sessionId) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params, ...(sessionId ? { sessionId } : {}) })) }),
    on: (h) => handlers.push(h), close: () => ws.close() }
}

try {
  let endpoint
  const active = path.join(profile, 'DevToolsActivePort')
  for (let i = 0; i < 160 && !endpoint; i++) {
    if (proc.exitCode !== null) throw new Error('Chromium exited before opening DevTools')
    if (fs.existsSync(active)) {
      const [number, route] = fs.readFileSync(active, 'utf8').trim().split(/\r?\n/)
      if (/^\d+$/.test(number) && /^\/devtools\/browser\/[a-f\d-]+$/i.test(route) && Number(number) > 0 && Number(number) <= 65535) {
        endpoint = 'ws://127.0.0.1:' + number + route
      }
    }
    if (!endpoint) await sleep(250)
  }
  if (!endpoint) throw new Error('Chromium did not open DevTools for the private profile')
  const b = await cdp(endpoint)
  const { result: { targetId } } = await b.send('Target.createTarget', { url: 'about:blank' })
  const { result: { sessionId } } = await b.send('Target.attachToTarget', { targetId, flatten: true })
  const attempts = { GET: 0, POST: 0, OPTIONS: 0, other: 0 }
  let allowGet = false
  b.on((m) => {
    if (m.sessionId !== sessionId || m.method !== 'Fetch.requestPaused') return
    const { requestId, request } = m.params
    const u = new URL(request.url)
    if (u.origin === api.origin && u.pathname === '/challenges/companion') {
      const method = ['GET', 'POST', 'OPTIONS'].includes(request.method) ? request.method : 'other'
      attempts[method]++
      // OPTIONS is the CORS preflight for a read: it carries no body and changes nothing.
      if (allowGet && (method === 'GET' || method === 'OPTIONS')) void b.send('Fetch.continueRequest', { requestId }, sessionId)
      else void b.send('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' }, sessionId)
    } else if (destinations.has(u.origin)) {
      void b.send('Fetch.continueRequest', { requestId }, sessionId)
    } else {
      void b.send('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' }, sessionId)
    }
  })
  // Request stage: a blocked request never leaves the browser.
  const interception = await b.send('Fetch.enable', { patterns: [{ urlPattern: '*', requestStage: 'Request' }] }, sessionId)
  if (interception.error) throw new Error('Could not enable Chromium request interception')
  await b.send('Page.enable', {}, sessionId)
  const evaluate = async (expr) => (await b.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true }, sessionId)).result?.result?.value
  const loaded = async () => { for (let i = 0; i < 40 && !(await evaluate("typeof showPage==='function'&&!!document.querySelector('#page-dash')")); i++) await sleep(500) }

  // Phase 1: monitoring.
  await b.send('Page.navigate', { url: origin + '/app?as=owner' }, sessionId)
  await loaded(); await sleep(6000)
  await b.send('Page.reload', {}, sessionId)
  await loaded(); await sleep(4000)
  await evaluate(`(()=>{window.dispatchEvent(new Event('focus'));
    Object.defineProperty(document,'visibilityState',{configurable:true,get:()=> 'hidden'});document.dispatchEvent(new Event('visibilitychange'));
    Object.defineProperty(document,'visibilityState',{configurable:true,get:()=> 'visible'});document.dispatchEvent(new Event('visibilitychange'));
    window.dispatchEvent(new StorageEvent('storage',{key:'tali_session'}));
    const block=document.querySelector('#challengeBlock'); if(block){block.hidden=false;block.scrollIntoView({block:'center'});}
    window.scrollTo(0,document.body.scrollHeight);return true})()`)
  await sleep(4000)
  const onDash = await evaluate("document.querySelector('#page-dash')?.classList.contains('active')")
  check('the dashboard was open throughout the monitoring phase', onDash === true, onDash)
  check('monitoring: no companion request of any method was attempted', attempts.GET + attempts.POST + attempts.OPTIONS + attempts.other === 0, JSON.stringify(attempts))

  // Phase 2: the trader opens Challenges. Reads are let through; any write is still blocked and counted.
  allowGet = true
  await evaluate("showPage('challenges'),true")
  await sleep(4000)
  const first = await evaluate(`fetch(${JSON.stringify(api.origin)}+'/challenges/companion',{headers:{Authorization:'Bearer '+getSessionToken()}}).then(r=>r.json()).then(j=>j.revision)`)
  await evaluate("showPage('dash'),true"); await sleep(1500)
  await evaluate("showPage('challenges'),true"); await sleep(3000)
  const again = await evaluate(`fetch(${JSON.stringify(api.origin)}+'/challenges/companion',{headers:{Authorization:'Bearer '+getSessionToken()}}).then(r=>r.json()).then(j=>j.revision)`)
  check('opening Challenges reads the companion', attempts.GET >= 2, JSON.stringify(attempts))
  check('opening Challenges attempts no write', attempts.POST === 0 && attempts.other === 0, JSON.stringify(attempts))
  check('reading stores nothing: the revision stays 0 across reads', first === 0 && again === 0, JSON.stringify({ first, again }))
  b.close()
} catch (e) {
  check('run', false, e && e.stack)
} finally {
  if (proc.exitCode === null && proc.signalCode === null) {
    const exited = new Promise((resolve) => proc.once('exit', resolve))
    proc.kill()
    await exited
  }
  fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
}
console.log(`\n${pass}/${pass + fail} companion read-only checks passed`)
process.exit(fail ? 1 : 0)

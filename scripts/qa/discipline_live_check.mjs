// Discipline Phase 1 daily routine in REAL Chromium against the LOCAL live QA stack (real FastAPI and
// PostgreSQL, synthetic identities). Complements live_acceptance.py (API) and the jsdom fixture flow.
//
//   QA_SESSIONS=<qa/.local/run-*/sessions.json> node scripts/qa/discipline_live_check.mjs [page origin] [chrome.exe]
//   default origin http://127.0.0.1:5320 (start qa_live_stack.py and qa-live.mjs first)
//
// Run on a freshly provisioned QA database (the launcher seeds owner and returning history). Covers:
// returning user (welcome back, neutral calendar), preparation, a trading plan with personal boundaries,
// learning participation with a WRONG answer (step done, no XP), evening reflection, persistence after
// reload, a failed save (network error) with the answers kept and one stored revision after retry, the
// owner's late reflection for yesterday, an observation day, and that an ordinary user has no Discipline.
// Loopback only; never prints tokens. Exit code 1 on any failure.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const origin = process.argv[2] || 'http://127.0.0.1:5320'
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) throw new Error('loopback page origin only')
if (!process.env.QA_SESSIONS) throw new Error('Set QA_SESSIONS to the active launcher run')
const sessions = JSON.parse(fs.readFileSync(process.env.QA_SESSIONS, 'utf8'))
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(sessions.api)) throw new Error('QA API must be loopback')
const here = path.dirname(fileURLToPath(import.meta.url))
const BANK = JSON.parse(fs.readFileSync(path.join(here, '../../backend/app/services/challenge_questions.json'), 'utf8'))
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const chrome = process.argv[3] || (fs.existsSync(pw) && fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()
  .map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')).find((p) => fs.existsSync(p)))
if (!chrome) throw new Error('No Chromium found: pass the path to chrome.exe')

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
let pass = 0, fail = 0
const check = (name, ok, detail = '') => { if (ok) pass++; else fail++; console.log((ok ? 'PASS ' : 'FAIL ') + name + (ok ? '' : '  [' + String(detail).slice(0, 400) + ']')) }
const section = (t) => console.log('\n== ' + t + ' ==')

async function api (role, method, p, body) {
  const r = await fetch(sessions.api + p, { method, redirect: 'error', headers: { Authorization: 'Bearer ' + sessions[role].token, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
  let json = null; try { json = await r.json() } catch { /* empty */ }
  return { status: r.status, json }
}

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-qa-discipline-'))
const port = 9800 + Math.floor(Math.random() * 150)
const proc = spawn(chrome, [`--remote-debugging-port=${port}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--headless=new', '--no-first-run',
  '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--disable-sync', 'about:blank'], { stdio: 'ignore' })

async function cdp (wsUrl) {
  const ws = new WebSocket(wsUrl); let id = 0; const pending = new Map(); const listeners = []
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
  ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) } else if (m.method) listeners.forEach((f) => f(m)) }
  return { send: (method, params = {}, sessionId) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params, ...(sessionId ? { sessionId } : {}) })) }), on: (f) => listeners.push(f), close: () => ws.close() }
}

let b
async function openPage (role, { width = 390, height = 844 } = {}) {
  // A separate browser context per identity: its own storage, like a separate device.
  const { result: { browserContextId } } = await b.send('Target.createBrowserContext', { disposeOnDetach: true })
  const { result: { targetId } } = await b.send('Target.createTarget', { url: 'about:blank', browserContextId })
  const { result: { sessionId } } = await b.send('Target.attachToTarget', { targetId, flatten: true })
  const ev = async (expression) => { const r = await b.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, sessionId); if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description || 'eval failed'); return r.result.result.value }
  const errors = []
  b.on((m) => { if (m.sessionId === sessionId && m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails.exception?.description?.slice(0, 200)) })
  await b.send('Runtime.enable', {}, sessionId)
  await b.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: width < 768 }, sessionId)
  const until = async (expr, ms = 15000) => { const t = Date.now(); while (Date.now() - t < ms) { try { if (await ev(expr)) return true } catch { /* not yet */ } await sleep(200) } return false }
  const load = async () => {
    await b.send('Page.navigate', { url: `${origin}/app?as=${role}` }, sessionId)
    await until("typeof taliSessionAccepted !== 'undefined' && eval('taliSessionAccepted') === true", 30000)
    await sleep(1500)
  }
  await load()
  const text = () => ev("(document.getElementById('page-discipline').innerText||'').replace(/\\s+/g,' ')")
  const openDiscipline = async () => { await ev("document.querySelector('.bnav-item[data-page=\"discipline\"]').click()"); return until("/steps done|Routine complete/.test(document.getElementById('page-discipline').innerText)") }
  const choose = (name, value, scope = '#page-discipline') => ev(`(()=>{const r=document.querySelector('${scope} input[name="${name}"][value="${value}"]'); r.click(); return r.checked})()`)
  const submit = async (kind) => { await ev(`document.querySelector('form[data-form="${kind}"]').requestSubmit()`); await sleep(1200) }
  return { sessionId, ev, until, load, text, openDiscipline, choose, submit, errors, close: () => b.send('Target.closeTarget', { targetId }) }
}

try {
  let version
  for (let i = 0; i < 160 && !version; i++) { try { version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json() } catch { await sleep(250) } }
  if (!version) throw new Error('Chromium did not start')
  b = await cdp(version.webSocketDebuggerUrl)

  section('ordinary user: Discipline is not offered')
  {
    const p = await openPage('ordinary')
    check('no Discipline item in the bottom navigation', await p.ev("!document.querySelector('.bnav-item[data-page=\"discipline\"]') || getComputedStyle(document.querySelector('.bnav-item[data-page=\"discipline\"]')).display==='none'"))
    check('the API answers 404 for this user', (await api('ordinary', 'GET', '/discipline/today')).status === 404)
    await p.close()
  }

  section('returning user: full routine on a trading day')
  try {
  const before = await api('returning', 'GET', '/discipline/today')
  check('returning user starts today with nothing done', before.status === 200 && !before.json.activities?.prepare, before.status)
  const xp0 = (await api('returning', 'GET', '/challenges/companion')).json
  const p = await openPage('returning')
  check('Discipline opens from the bottom navigation', await p.openDiscipline())
  let t = await p.text()
  check('welcomed back without blame', /Welcome back\. Today is another opportunity to practice\./.test(t) && !/missed|failed|broke your/i.test(t), t.slice(0, 200))
  check('days without a routine are labelled neutrally in the calendar', await p.ev("[...document.querySelectorAll('#page-discipline .dsc-cal li')].some(li=>/No routine recorded/.test(li.getAttribute('aria-label')||li.textContent))"))
  check('0 of 4 steps at the start', /0 of 4 steps done/.test(t), t.slice(0, 120))

  await p.choose('emotion', 'calm')
  await p.ev("(()=>{const f=document.querySelector('form[data-form=\"prepare\"]'); const i=f.querySelector('[name=\"intention\"]'); if(i&&i.tagName!=='SELECT'){i.value='Wait for my A setups only'; i.dispatchEvent(new Event('input',{bubbles:true}))}})()")
  await p.submit('prepare')
  check('preparation saved: 1 of 4', /1 of 4 steps done/.test(await p.text()))

  await p.choose('day_type', 'trading')
  await p.ev(`(()=>{const f=document.querySelector('form[data-form="plan"]'); const set=(n,v)=>{const e=f.querySelector('[name="'+n+'"]'); if(!e) return; e.value=v; e.dispatchEvent(new Event('input',{bubbles:true})); e.dispatchEvent(new Event('change',{bubbles:true}))}; set('max_trades','3'); set('risk_per_trade_pct','0.5'); set('daily_stop_value','2'); set('setups','London open breakout')})()`)
  check('trading day shows the personal-boundaries statement', /personal boundaries/i.test(await p.text()))
  await p.submit('plan')
  const planNow = (await api('returning', 'GET', '/discipline/today')).json
  check('trading plan saved with its boundaries: 2 of 4', /2 of 4 steps done/.test(await p.text()) && planNow.plan?.data?.max_trades == 3, JSON.stringify(planNow.plan?.data))

  // Learning: a WRONG answer in the existing Challenges quiz counts as participation and earns no XP.
  const quiz = xp0.quizzes?.daily
  const item = quiz && quiz.item
  const correct = item && BANK.daily.find((q) => q[0] === item[0])?.[3]
  const wrong = correct === 0 ? 1 : 0
  await p.ev("document.querySelector('#page-discipline [data-learn]').click()")
  check('the lesson opens the existing Challenges page', await p.until("document.getElementById('page-challenges').classList.contains('active') && !!document.querySelector('[data-quiz=\"daily\"]')"))
  await p.ev(`document.querySelector('[data-quiz="daily"][data-option="${wrong}"]').click()`)
  await sleep(1500)
  const xp1 = (await api('returning', 'GET', '/challenges/companion')).json
  check('a wrong answer earns no XP', xp1.xp === xp0.xp, `${xp0.xp} -> ${xp1.xp}`)
  check('the correct answer and why are shown after a wrong answer', await p.ev("/quiz-miss|Correct answer|The answer/i.test(document.getElementById('page-challenges').innerHTML)"))
  await p.openDiscipline()
  await p.until("/3 of 4 steps done/.test(document.getElementById('page-discipline').innerText)")
  t = await p.text()
  check('the attempt counts as learning participation: 3 of 4', /3 of 4 steps done/.test(t), t.slice(0, 200))
  check('Discipline itself shows no XP', !/\+\d+ XP/.test(t))

  // Evening reflection, with the first save failing at the network layer.
  await p.choose('followed_plan', 'yes'); await p.choose('feeling', 'calm')
  await b.send('Fetch.enable', { patterns: [{ urlPattern: '*/discipline/today/reflect*', requestStage: 'Request' }] }, p.sessionId)
  let failed = 0
  const failer = async (m) => { if (m.sessionId === p.sessionId && m.method === 'Fetch.requestPaused') { if (failed === 0 && m.params.request.method === 'PUT') { failed++; await b.send('Fetch.failRequest', { requestId: m.params.requestId, errorReason: 'InternetDisconnected' }, p.sessionId) } else await b.send('Fetch.continueRequest', { requestId: m.params.requestId }, p.sessionId) } }
  b.on(failer)
  await p.submit('reflect')
  t = await p.text()
  check('a failed save says so and keeps the answers', /Could not save\. Your answers are still here/.test(t) && await p.ev("document.querySelector('#page-discipline input[name=\"followed_plan\"][value=\"yes\"]').checked"), t.slice(0, 300))
  check('still 3 of 4 after the failure', /3 of 4 steps done/.test(t))
  await p.submit('reflect')
  await b.send('Fetch.disable', {}, p.sessionId)
  t = await p.text()
  check('retry completes the routine', /Routine complete/.test(t), t.slice(0, 200))
  const done = (await api('returning', 'GET', '/discipline/today')).json
  check('exactly one stored reflection revision', done.reflect?.revision === 1, JSON.stringify(done.reflect))

  await p.load(); await p.openDiscipline()
  t = await p.text()
  check('after reload: routine complete, restored from the server', /Routine complete/.test(t) && /London open breakout/.test(t), t.slice(0, 300))
  check('calendar marks today complete', await p.ev("[...document.querySelectorAll('#page-discipline .dsc-cal li')].pop().className.includes('complete')"))
  check('no page errors (returning)', !p.errors.length, p.errors.join(' | '))
  await p.close()
  } catch (e) { check('returning-user section completed', false, e.stack || e) }

  section('owner: late reflection for yesterday, then an observation day')
  try {
  const o = await openPage('owner', { width: 768, height: 1024 })
  await o.openDiscipline()
  const hasLate = await o.ev("!!document.querySelector('.dsc-prev-details')")
  if (hasLate) {
    check('yesterday offers a compact late-reflection prompt', await o.ev("!document.querySelector('.dsc-prev-details').open && /Reflect on /.test(document.querySelector('.dsc-prev-details summary').textContent)"))
    await o.ev("document.querySelector('.dsc-prev-details summary').click()")
    await o.choose('followed_plan', 'partly', 'form[data-form="reflect-prev"]')
    await o.ev("document.querySelector('form[data-form=\"reflect-prev\"]').requestSubmit()"); await sleep(1500)
    check('shown as reflected late', /Reflected late, on/.test(await o.text()))
    const ot = (await api('owner', 'GET', '/discipline/today')).json
    check('filed to yesterday, today untouched', ot.previous_day?.reflected_late === true && !ot.reflect, JSON.stringify(ot.previous_day))
  } else {
    // live_acceptance.py already wrote yesterday's late reflection on this database.
    check('yesterday already reflected (by live_acceptance.py) is shown as reflected late, without a new prompt', /Reflected late, on/.test(await o.text()))
  }
  const ownerToday = (await api('owner', 'GET', '/discipline/today')).json
  check('owner has not started today (fresh database expected)', !ownerToday.activities?.prepare && !ownerToday.activities?.plan, JSON.stringify(ownerToday.activities))
  {
    await o.choose('emotion', 'tired'); await o.submit('prepare')
    const fieldsHidden = "(()=>{const f=document.querySelector('[data-trading-fields]'); return !f || f.hidden || getComputedStyle(f).display==='none'})()"
    await o.choose('day_type', 'rest')
    check('a rest day hides the trading boundaries', await o.ev(fieldsHidden))
    await o.choose('day_type', 'observation')
    check('an observation day keeps the optional personal boundaries (docs/DISCIPLINE_PHASE_1.md)', !(await o.ev(fieldsHidden)))
    await o.submit('plan')
    const t2 = await o.text()
    check('observation day saved and described without pressure to trade', /Watching without trading is practice too/.test(t2) && !/trade now|open a (trade|position)/i.test(t2), t2.slice(0, 200))
  }
  await o.load(); await o.openDiscipline()
  check('owner state persists after reload', /steps done|Routine complete/.test(await o.text()))
  check('no page errors (owner)', !o.errors.length, o.errors.join(' | '))
  await o.close()
  } catch (e) { check('owner section completed', false, e.stack || e) }
} catch (e) {
  check('run completed', false, e.stack || e)
} finally {
  try { b && b.close() } catch { /* closed */ }
  proc.kill()
  await sleep(500)
  try { fs.rmSync(profile, { recursive: true, force: true }) } catch { /* browser still exiting */ }
  console.log(`\n${pass}/${pass + fail} Discipline live checks passed`)
  process.exit(fail ? 1 : 0)
}

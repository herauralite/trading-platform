// Phase C2 (Guardian surface) check in real Chromium against the LOCAL synthetic preview.
//
//   cd frontend && npm run preview:dashboard          (127.0.0.1:5199, synthetic accounts only)
//   node scripts/qa/guardian_status_check.mjs [preview origin] [path/to/chrome]
//
// * Each preview state shows the Guardian heading, an overall status that matches the server's rule statuses,
//   and the API-account limit-alert disclosure word for word and visible.
// * A real polling interruption (snapshot requests failed at the network layer) keeps the last known figures
//   visible, labelled with their age and account, never reads as current or healthy, and keeps a verified
//   caution; recovery without reload returns to the current state.
// * Disconnected, removed and never-synced inputs (injected into the bridge accessors) get their own wording and
//   never hide a critical rule.
// * Accessibility: heading levels, a status region, the disclosure note; 390, 834 and 1440px without overflow.
// Loopback only. Exit code 1 on any failure.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const origin = process.argv[2] || 'http://127.0.0.1:5199'
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(origin)) throw new Error('loopback only')
const pw = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright')
const candidates = [process.argv[3], process.env.CHROME, '/usr/bin/google-chrome', '/usr/bin/chromium',
  ...(fs.existsSync(pw) ? fs.readdirSync(pw).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse().map((d) => path.join(pw, d, 'chrome-win64', 'chrome.exe')) : [])]
const chrome = candidates.find((p) => p && fs.existsSync(p))
if (!chrome) throw new Error('No Chromium found: pass its path')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tali-qa-c2-'))
const port = 9300 + Math.floor(Math.random() * 500)
const proc = spawn(chrome, [`--remote-debugging-port=${port}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--headless=new', '--no-first-run',
  '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--disable-sync', '--force-renderer-accessibility', 'about:blank'], { stdio: 'ignore' })
let pass = 0, fail = 0
const check = (name, ok, detail = '') => { if (ok) pass++; else fail++; console.log((ok ? 'PASS ' : 'FAIL ') + name + (ok ? '' : '  [' + String(detail).slice(0, 400) + ']')) }
async function cdp (wsUrl) {
  const ws = new WebSocket(wsUrl); let id = 0; const pending = new Map(); const handlers = []
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
  ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) } else if (m.method) handlers.forEach((h) => h(m)) }
  return { send: (method, params = {}, sessionId) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params, ...(sessionId ? { sessionId } : {}) })) }),
    on: (h) => handlers.push(h), close: () => ws.close() }
}
const DISCLOSURE = 'Limit alerts: not available for this account. TaliTrade shows these figures but does not send a warning when you approach your daily loss or drawdown limit. Keep an eye on them yourself.'
const FORBIDDEN = /all clear|protected|you('| a)re safe/i
// Expected overall status per preview state, from the fixture rows' own server statuses.
const EXPECT = [
  ['positions', 'caution', /^Caution$/, /Daily loss is close to the limit/],
  ['challenge', 'healthy', /^Within limits$/, /measured from current data/],
  ['unconfirmed', 'unknown', /^(Partly measured|Not measured)$/, /Not measured: daily loss/],
  ['no-setup', 'unknown', /^Not measured$/, /not set up/],
  ['rules-error', 'unknown', /^Not available$/, /could not be loaded/],
  ['reset-estimated', 'unknown', /^Partly measured$/, /daily loss \(estimate only\)/]
]

try {
  let version
  for (let i = 0; i < 160 && !version; i++) { try { version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json() } catch { await sleep(250) } }
  if (!version) throw new Error('Chromium did not start')
  const b = await cdp(version.webSocketDebuggerUrl)
  const { result: { targetId } } = await b.send('Target.createTarget', { url: 'about:blank' })
  const { result: { sessionId } } = await b.send('Target.attachToTarget', { targetId, flatten: true })
  const ev = async (expression) => (await b.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, sessionId)).result.result?.value
  await b.send('Accessibility.enable', {}, sessionId)
  // Network-layer outage switch for snapshot requests (the dashboard's real polling path).
  let outage = false
  await b.send('Fetch.enable', { patterns: [{ urlPattern: '*/snapshot*', requestStage: 'Request' }] }, sessionId)
  b.on((m) => { if (m.method === 'Fetch.requestPaused') b.send(outage ? 'Fetch.failRequest' : 'Fetch.continueRequest', outage ? { requestId: m.params.requestId, errorReason: 'ConnectionRefused' } : { requestId: m.params.requestId }, sessionId) })
  async function open (scenario, width = 1440) {
    await b.send('Emulation.setDeviceMetricsOverride', { width, height: width < 700 ? 844 : 1000, deviceScaleFactor: 1, mobile: width < 700 }, sessionId)
    await b.send('Page.navigate', { url: `${origin}/app?preview=${scenario}` }, sessionId)
    for (let i = 0; i < 40; i++) { await sleep(250); if (await ev("(() => { const p = document.getElementById('guardianPill'); return !!p && p.offsetParent !== null && !/^Checking$/.test(p.textContent) })()")) break }
    await sleep(500)
  }
  const read = `(() => { const pill = document.getElementById('guardianPill'), sum = document.getElementById('guardianSummary'), note = document.getElementById('apiAlertCapability'), box = document.getElementById('challengeBlock');
    const r = note.getBoundingClientRect(); return { title: document.getElementById('challengeTitle').textContent, sub: document.getElementById('challengeSubTitle').textContent,
      label: pill.textContent, state: pill.dataset.state, tone: pill.dataset.tone, notes: sum.textContent, noteText: note.textContent.replace(/\\s+/g, ' ').trim(),
      noteVisible: !note.hidden && getComputedStyle(note).display !== 'none' && r.height > 0, lastKnown: box.classList.contains('is-last-known'),
      appearance: [...document.querySelectorAll('#challengeBody .meter-value, #challengeBody .meter-bar')].map(m => [getComputedStyle(m).color, getComputedStyle(m).opacity]),
      meters: [...document.querySelectorAll('#challengeBody .meter-value')].map((m) => m.textContent), header: document.getElementById('tb-status').textContent } })()`

  for (const [scenario, state, label, note] of EXPECT) {
    await open(scenario)
    const r = await ev(read)
    check(`${scenario}: heading reads Guardian`, r.title === 'Guardian', r.title)
    check(`${scenario}: overall status ${state} (${r.label})`, r.state === state && label.test(r.label), JSON.stringify(r))
    check(`${scenario}: status explains itself`, note.test(r.notes), r.notes)
    check(`${scenario}: limit-alert disclosure unchanged and visible`, r.noteText === DISCLOSURE && r.noteVisible, r.noteText)
    check(`${scenario}: no all-clear or protection wording`, !FORBIDDEN.test(r.label + ' ' + r.notes))
  }
  {
    await open('challenge')
    const r = await ev(read)
    check('challenge: prop-firm account keeps the Challenge progress subsection', r.sub === 'Challenge progress', r.sub)
  }

  // Real polling interruption and recovery, without reload.
  await open('positions')
  const before = await ev(read)
  outage = true
  await ev('TaliMatchTrader.refreshSnapshot(activeAcct, { force: true })')
  await sleep(800)
  const during = await ev(read)
  check('outage: header shows connection error', /connection error/.test(during.header), during.header)
  check('outage: verified caution stays, marked last known', during.state === 'caution' && during.label === 'Caution · last known', JSON.stringify(during))
  check('outage: summary says last known, with account and age', /cannot load fresh data right now\. Figures shown are last known for .*4417, updated .+ ago/.test(during.notes), during.notes)
  check('outage: last known figures stay visible with their original styling', during.meters.join('|') === before.meters.join('|') && during.meters.length === 3 && during.lastKnown && JSON.stringify(during.appearance) === JSON.stringify(before.appearance), JSON.stringify(during.meters))
  await ev('TaliMatchTrader.refreshSnapshot(activeAcct, { force: true })'); await sleep(600)
  const still = await ev(read)
  check('outage continues: still last known, not current', still.label === 'Caution · last known' && still.lastKnown, still.label)
  outage = false
  await ev('TaliMatchTrader.refreshSnapshot(activeAcct, { force: true })')
  await sleep(1000)
  const after = await ev(read)
  check('recovery without reload: current caution again', after.label === 'Caution' && !after.lastKnown && /^synced/.test(after.header), JSON.stringify(after))

  // Same outage on a healthy account: never stays "Within limits".
  await open('challenge')
  outage = true
  await ev('TaliMatchTrader.refreshSnapshot(activeAcct, { force: true })'); await sleep(800)
  const hOut = await ev(read)
  check('outage on a healthy account: Connection error, not Within limits', hOut.state === 'delayed' && hOut.label === 'Connection error', JSON.stringify(hOut))
  outage = false
  await ev('TaliMatchTrader.refreshSnapshot(activeAcct, { force: true })'); await sleep(1000)
  check('healthy account recovers to Within limits', (await ev(read)).label === 'Within limits')

  // Connection states the preview cannot produce: injected through the bridge accessors the dashboard reads.
  const inject = async (scenario, js) => { await open(scenario); await ev(`(() => { ${js}; renderChallengeBlock(); })()`); return ev(read) }
  let r = await inject('positions', "const c = TaliMatchTrader.cardFor; TaliMatchTrader.cardFor = (k) => Object.assign({}, c(k), { status: 'needs_reauth' })")
  check('disconnected: Reconnect needed, caution still said', r.state === 'disconnected' && r.label === 'Reconnect needed' && /close to the limit in the last known figures/.test(r.notes) && /not receiving this account/.test(r.notes), JSON.stringify(r))
  r = await inject('positions', "TaliMatchTrader.cardFor = () => null")
  check('removed: Account removed', r.label === 'Account removed' && /no longer linked/.test(r.notes), JSON.stringify(r))
  r = await inject('positions', "const s = TaliMatchTrader.snapshotFor; TaliMatchTrader.snapshotFor = (k) => { const x = JSON.parse(JSON.stringify(s(k))); x.freshness.summary.last_success_at = null; return x }")
  check('never synced: Waiting for first sync', r.state === 'unknown' && r.label === 'Waiting for first sync', JSON.stringify(r))
  r = await inject('positions', "const p = TaliMatchTrader.progressFor, c = TaliMatchTrader.cardFor; TaliMatchTrader.progressFor = (k) => { const x = JSON.parse(JSON.stringify(p(k))); x.rows.find((w) => w.id === 'daily_loss').status = 'breached'; return x }; TaliMatchTrader.cardFor = (k) => Object.assign({}, c(k), { status: 'needs_reauth' })")
  check('critical while disconnected: Critical · last known, both conditions said', r.state === 'critical' && r.label === 'Critical · last known' && /at or past the limit/.test(r.notes) && /Reconnect needed/.test(r.notes), JSON.stringify(r))

  // Accessibility and layout.
  for (const width of [390, 834, 1440]) {
    await open('positions', width)
    const ax = (await b.send('Accessibility.getFullAXTree', {}, sessionId)).result.nodes.filter((n) => !n.ignored)
    const heading = ax.find((n) => n.role?.value === 'heading' && n.name?.value === 'Guardian')
    const level = heading?.properties?.find((p) => p.name === 'level')?.value?.value
    check(`${width}px: Guardian is a level-2 heading`, level === 2, level)
    check(`${width}px: Challenge progress is a level-3 heading`, ax.some((n) => n.role?.value === 'heading' && n.name?.value === 'Challenge progress' && n.properties?.find((p) => p.name === 'level')?.value?.value === 3))
    check(`${width}px: overall status is a live status region`, ax.some((n) => n.role?.value === 'status' && /close to the limit/.test(String(n.name?.value || '') + JSON.stringify(n))) || await ev("document.getElementById('guardianSummary').getAttribute('role') === 'status'"))
    check(`${width}px: disclosure exposed as a note`, ax.some((n) => n.role?.value === 'note'))
    check(`${width}px: no sideways scrolling`, (await ev('document.documentElement.scrollWidth - innerWidth')) <= 0)
    const pillBox = await ev("(() => { const p = document.getElementById('guardianPill').getBoundingClientRect(), h = document.getElementById('challengeBlock').getBoundingClientRect(); return p.right <= h.right && p.width > 0 })()")
    check(`${width}px: status pill inside the card`, pillBox)
  }
  b.close()
} finally {
  proc.kill()
  console.log(`\n${pass} passed, ${fail} failed`)
  process.exitCode = fail ? 1 : 0
}

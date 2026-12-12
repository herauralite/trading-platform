// Phase C2: the Guardian overall status reducer (public/tali-guardian-state.js).
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { fileURLToPath } from 'node:url'

const pub = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../public')
const ctx = {}
vm.runInNewContext(fs.readFileSync(path.join(pub, 'tali-guardian-state.js'), 'utf8'), ctx)
const G = ctx.TaliGuardianState

const row = (id, status, extra = {}) => ({ id, measurable: !['unavailable', 'pending'].includes(status), status, status_label: status, ...extra })
const progress = (daily, overall, more = []) => ({ rows: [daily, overall, ...more].filter(Boolean) })
const base = { connectionStatus: 'active', everSynced: true, summaryStale: false, transportFailed: false, progressError: null, ageText: '40s ago', accountLabel: '…4417' }
const run = (over) => G.derive({ ...base, ...over })
const FORBIDDEN = /all clear|protect|safe\b|monitored for you|alert(s)? (on|active)/i
const everyText = (r) => [r.label, ...r.notes].join(' | ')

test('within limits only with current data, a working connection and both rules measured as within', () => {
  const r = run({ progress: progress(row('daily_loss', 'within'), row('overall_drawdown', 'within')) })
  assert.equal(r.state, 'healthy'); assert.equal(r.label, 'Within limits'); assert.equal(r.tone, 'ok')
  assert.equal(r.freshness, 'current'); assert.equal(r.availability, 'complete')
  assert.match(r.notes.at(-1), /measured from current data, updated 40s ago/)
})

test('severity comes from the server status words, not from figures', () => {
  assert.equal(run({ progress: progress(row('daily_loss', 'near'), row('overall_drawdown', 'within')) }).state, 'caution')
  assert.equal(run({ progress: progress(row('daily_loss', 'within'), row('overall_drawdown', 'breached')) }).state, 'critical')
  assert.equal(run({ progress: progress(row('daily_loss', 'limit_reached'), row('overall_drawdown', 'within')) }).state, 'critical')
  // fraction or remaining figures are never read: a "within" row with a large fraction stays within
  assert.equal(run({ progress: progress(row('daily_loss', 'within', { fraction: 0.99, remaining: '-5' }), row('overall_drawdown', 'within')) }).state, 'healthy')
})

test('unmeasured, unconfirmed and estimated rules never count as within limits', () => {
  for (const s of ['unconfirmed', 'estimated', 'unavailable', 'pending']) {
    const r = run({ progress: progress(row('daily_loss', s), row('overall_drawdown', 'within')) })
    assert.equal(r.state, 'unknown', s); assert.equal(r.label, 'Partly measured', s)
    assert.match(r.notes.join(' '), /Not measured: daily loss/, s)
  }
  const none = run({ progress: progress(null, null, [row('payout_target', 'in_progress')]) })
  assert.equal(none.state, 'unknown'); assert.equal(none.label, 'Not measured')
  assert.match(none.notes.join(' '), /daily loss \(not set up\), overall drawdown \(not set up\)/)
})

test('missing progress is checking or not available, never healthy and never zero', () => {
  assert.equal(run({ progress: null }).label, 'Checking')
  const err = run({ progress: null, progressError: 'timeout' })
  assert.equal(err.state, 'unknown'); assert.equal(err.label, 'Not available')
  assert.match(err.notes.join(' '), /could not be loaded/)
  const off = run({ progress: null, unavailableReason: 'Targets and limits need account setup, which is not turned on for this server yet.' })
  assert.equal(off.label, 'Not available'); assert.match(off.notes.join(' '), /not turned on for this server/)
})

test('stale data keeps the last known figures labelled with age and account, and is not healthy', () => {
  const r = run({ summaryStale: true, ageText: '14 minutes ago', progress: progress(row('daily_loss', 'within'), row('overall_drawdown', 'within')) })
  assert.equal(r.state, 'delayed'); assert.equal(r.label, 'Data delayed'); assert.equal(r.freshness, 'stale')
  assert.match(r.notes.join(' '), /last known for …4417, updated 14 minutes ago/)
  const rowStale = run({ progress: progress(row('daily_loss', 'within', { stale: true }), row('overall_drawdown', 'within')) })
  assert.equal(rowStale.state, 'delayed', 'a rule computed from a delayed balance is not current')
})

test('a temporary transport failure differs from a disconnected, removed, paused or never-synced account', () => {
  const p = progress(row('daily_loss', 'within'), row('overall_drawdown', 'within'))
  const transport = run({ transportFailed: true, progress: p })
  assert.equal(transport.connection, 'transport_error'); assert.equal(transport.label, 'Connection error'); assert.equal(transport.state, 'delayed')
  assert.match(transport.notes.join(' '), /cannot load fresh data right now. Figures shown are last known for …4417/)
  const disc = run({ connectionStatus: 'needs_reauth', progress: p })
  assert.equal(disc.connection, 'disconnected'); assert.equal(disc.state, 'disconnected'); assert.equal(disc.label, 'Reconnect needed')
  assert.match(disc.notes.join(' '), /not receiving this account/)
  const removed = run({ removed: true, progress: p })
  assert.equal(removed.label, 'Account removed'); assert.match(removed.notes.join(' '), /no longer linked/)
  const paused = run({ connectionStatus: 'paused', progress: p })
  assert.equal(paused.label, 'Paused'); assert.equal(paused.tone, 'dim')
  const never = run({ everSynced: false, progress: null })
  assert.equal(never.connection, 'never_synced'); assert.equal(never.state, 'unknown'); assert.equal(never.label, 'Waiting for first sync')
  assert.equal(never.freshness, 'none'); assert.equal(never.lastKnown, false)
})

test('a verified critical rule is never hidden by stale data or a lost connection', () => {
  const p = progress(row('daily_loss', 'breached'), row('overall_drawdown', 'within'))
  for (const over of [{ summaryStale: true }, { transportFailed: true }, { connectionStatus: 'needs_reauth' }, { connectionStatus: 'paused' }, { removed: true }]) {
    const r = run({ ...over, progress: p })
    assert.equal(r.state, 'critical', JSON.stringify(over)); assert.equal(r.label, 'Critical · last known', JSON.stringify(over))
    assert.match(r.notes[0], /Daily loss is at or past the limit in the last known figures/)
    assert.ok(r.notes.length >= 2, 'the data problem is reported as well: ' + JSON.stringify(over))
  }
})

test('critical and caution together, and both communicated with a sync problem', () => {
  const r = run({ transportFailed: true, progress: progress(row('daily_loss', 'near'), row('overall_drawdown', 'breached')) })
  assert.equal(r.state, 'critical')
  assert.match(r.notes[0], /Overall drawdown is at or past the limit/)
  assert.match(r.notes[1], /Daily loss is close to the limit/)
  assert.match(r.notes[2], /cannot load fresh data/)
  const caut = run({ connectionStatus: 'needs_reauth', progress: progress(row('daily_loss', 'near'), row('overall_drawdown', 'within')) })
  assert.equal(caut.state, 'disconnected', 'a lost connection outranks a last-known caution in the pill')
  assert.match(caut.notes.join(' '), /close to the limit in the last known figures/, 'but the caution is still said')
})

test('aliases resolve the monitored rows the way the challenge view does', () => {
  const p = { rows: [{ id: 'firm_limits', measurable: true, status: 'near', also: [{ id: 'daily_loss' }] }, row('overall_drawdown', 'within')] }
  assert.equal(run({ progress: p }).state, 'caution')
})

test('no state or note claims alerts, protection or an all-clear', () => {
  const inputs = [
    { progress: progress(row('daily_loss', 'within'), row('overall_drawdown', 'within')) },
    { progress: progress(row('daily_loss', 'breached'), row('overall_drawdown', 'near')), transportFailed: true },
    { connectionStatus: 'error', progress: null }, { everSynced: false }, { removed: true }, { summaryStale: true, progress: progress(null, null) }]
  for (const i of inputs) assert.doesNotMatch(everyText(run(i)), FORBIDDEN)
  for (const s of G.STATES) assert.ok(['healthy', 'caution', 'critical', 'delayed', 'disconnected', 'unknown'].includes(s))
})

test('the dashboard Guardian block and the Challenges page no longer share an element id', () => {
  const html = fs.readFileSync(path.join(pub, 'app.html'), 'utf8')
  assert.equal((html.match(/\sid="challengeMeta"/g) || []).length, 1, 'only the Challenges page owns #challengeMeta')
  assert.equal((html.match(/\sid="guardianMeta"/g) || []).length, 1)
  assert.match(html, /<h2 class="challenge-title" id="challengeTitle">Guardian<\/h2>/)
  assert.match(html, /<h3 class="challenge-sub meter-q" id="challengeSubTitle">Challenge progress<\/h3>/)
  assert.match(html, /<script src="\/tali-guardian-state\.js"><\/script>/)
  assert.match(html, /class="meter-status st-dim" id="guardianPill"/)
  assert.match(html, /<h2 class="sec-label">Risk Parameters<\/h2>/)
  // The API limit-alert disclosure stays visible markup, word for word (#187; condensing waits for #223 reconciliation).
  assert.match(html, /<p class="capability-note" id="apiAlertCapability" role="note"><strong>Limit alerts: not available for this account\.<\/strong> TaliTrade shows these figures but does not send a warning when you approach your daily loss or drawdown limit\. Keep an eye on them yourself\.<\/p>/)
})

test('only a confirmed active feed can show Within limits', () => {
  const p = progress(row('daily_loss', 'within'), row('overall_drawdown', 'within'))
  for (const connectionStatus of [null, 'disconnected', 'unknown', 'paused']) {
    assert.notEqual(run({ connectionStatus, progress: p }).state, 'healthy')
  }
  assert.equal(run({ summaryStale: undefined, progress: p }).state, 'delayed')
  assert.equal(run({ checking: true, everSynced: false, progress: null }).label, 'Checking')
  assert.equal(run({ transportFailed: true, everSynced: false, progress: null }).label, 'Connection error')
})

// Exercise the actual bridge and page input with a controlled clock and deferred HTTP responses.
const midnight = Date.parse('2026-12-13T00:00:00Z')
const iso = ms => new Date(ms).toISOString()
const key = 'mtapi:1'
const reading = (end, status = 'within') => ({
  connection_id: 1, server_time: iso(end - 1000), setup: 'saved',
  daily_pnl: { day_end: iso(end), day_start: iso(end - 86400000) },
  rows: [row('daily_loss', status, { reset: '00:00', reset_zone: 'UTC', day_start: iso(end - 86400000) }), row('overall_drawdown', 'within')]
})

async function dashboard(initial = reading(midnight)) {
  const t = { now: midnight - 1000, setup: true, caps: {}, response: initial, stale: false, events: [] }
  const card = () => ({ id: 1, account_key: key, status: 'active', capabilities: { ...t.caps } })
  const api = {
    listConnections: async () => ({ service: { account_setup: t.setup }, connections: [{ card: card() }] }),
    getSnapshot: async () => ({ connection: card(), summary: { balance: '100', fetched_at: iso(midnight - 2000) },
      freshness: { summary: { last_success_at: iso(midnight - 2000), status: t.stale ? 'stale' : 'fresh', is_stale: t.stale } },
      service: { account_setup: t.snapshotSetup ?? true } }),
    getProgress: async () => t.response
  }
  const window = { TaliGuardianState: G }
  for (const script of ['tali-matchtrader-api.js', 'tali-matchtrader-dashboard.js']) {
    vm.runInNewContext(fs.readFileSync(path.join(pub, script), 'utf8'), { window, Intl, Date, AbortController })
  }
  window.TaliMatchTraderApi.create = () => api
  const bridge = window.TaliMatchTrader.createBridge({
    now: () => t.now, getSessionToken: () => 'synthetic',
    setTimeout: (fn, ms) => (t.timer = { fn, at: t.now + ms }), clearTimeout: () => { t.timer = null }
  })
  const html = fs.readFileSync(path.join(pub, 'app.html'), 'utf8')
  const input = vm.runInNewContext('(' + html.slice(html.indexOf('function guardianInputFor('), html.indexOf('function renderGuardianStatus(')) + ')',
    { TaliMatchTrader: bridge, TaliMatchTraderCore: window.TaliMatchTraderCore, Date: { now: () => t.now, parse: Date.parse } })
  t.read = () => G.derive(input(key, window.TaliMatchTraderCore.challengeView(bridge.progressFor(key), { setupEnabled: bridge.serviceStatus()?.account_setup })))
  const paint = () => t.events.push(t.read().label)
  bridge.attach({ getActiveAccount: () => key, rehydrateAccounts: paint, onProgress: paint, setTopStatus() {}, applyApiState: paint })
  t.list = () => bridge.loadConnections()
  t.poll = () => bridge.refreshSnapshot(key, { force: true })
  t.replace = body => { t.response = body; return bridge.refreshProgress(key) }
  t.defer = () => { t.response = new Promise((resolve, reject) => { t.release = resolve; t.fail = reject }) }
  await t.list()
  await t.poll()
  await t.replace(initial)
  return t
}

test('calendar rollover repaints before the request resolves and rejects previous-period replacements', async () => {
  const t = await dashboard()
  assert.equal(t.read().label, 'Within limits')
  t.defer()
  t.now = midnight
  assert.equal(t.read().label, 'Data delayed')
  assert.equal(t.timer.at, midnight)
  t.timer.fn()
  assert.equal(t.events.at(-1), 'Data delayed')
  t.release(reading(midnight))
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(t.read().lastKnown, true)
  await t.replace(reading(midnight + 2 * 86400000))
  assert.notEqual(t.read().state, 'healthy')
  await t.replace(reading(midnight + 86400000))
  assert.equal(t.read().label, 'Within limits')
})

test('firm reset expires before local midnight, even across a DST offset change', async () => {
  // New York resets at 17:00. Today the boundary is 22:00 UTC.
  const p = reading(midnight)
  p.rows[0] = row('daily_loss', 'within', { reset: '17:00', reset_zone: 'America/New_York', day_start: '2026-12-11T22:00:00Z' })
  const t = await dashboard(p)
  assert.equal(t.read().lastKnown, true)
  p.rows[0].day_start = '2026-12-12T22:00:00Z'
  await t.replace(p)
  assert.equal(t.read().state, 'healthy')
  p.rows[0].day_start = '2026-03-07T22:00:00Z'
  p.daily_pnl.day_start = '2026-03-08T00:00:00Z'
  p.daily_pnl.day_end = '2026-03-09T00:00:00Z'
  p.server_time = '2026-03-08T20:59:59Z'
  t.now = Date.parse(p.server_time)
  await t.replace(p)
  assert.equal(t.timer.at, t.now + 1000)
  t.now += 1000
  assert.equal(t.read().lastKnown, true)
})

test('failed rollover, late old response and stale snapshot keep critical last known until verified recovery', async () => {
  const t = await dashboard(reading(midnight, 'breached'))
  t.now = midnight
  t.defer()
  t.timer.fn()
  assert.equal(t.read().label, 'Critical · last known')
  t.fail(new Error('offline'))
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(t.read().label, 'Critical · last known')
  await t.replace(reading(midnight))
  assert.equal(t.read().label, 'Critical · last known')
  t.stale = true
  await t.poll()
  await t.replace(reading(midnight + 86400000))
  assert.equal(t.read().label, 'Critical · last known')
  t.stale = false
  await t.poll()
  await t.replace(reading(midnight + 86400000))
  assert.equal(t.read().state, 'healthy')
})

test('lost setup or rule permissions invalidate cached progress and requests begun before withdrawal', async () => {
  const t = await dashboard()
  t.defer()
  const old = t.replace(t.response)
  t.setup = false
  await t.list()
  assert.equal(t.events.at(-1), 'Not available')
  assert.equal(t.read().label, 'Not available')
  t.setup = true
  await t.list()
  t.release(reading(midnight))
  await old
  assert.notEqual(t.read().state, 'healthy')
  await t.replace(reading(midnight))
  assert.equal(t.read().state, 'healthy')
  t.caps.closed_positions = false
  await t.list()
  assert.notEqual(t.read().state, 'healthy')
  t.caps.closed_positions = true
  await t.list()
  assert.notEqual(t.read().state, 'healthy')
  await t.replace(reading(midnight))
  assert.equal(t.read().state, 'healthy')
  t.snapshotSetup = false
  await t.poll()
  assert.notEqual(t.read().state, 'healthy')
})

test('disabled setup and disabled higher-of reset cannot authorize cached healthy readings', () => {
  const p = reading(midnight)
  assert.equal(run({ progress: p, unavailableReason: 'Setup unavailable' }).label, 'Not available')
  assert.notEqual(run({ progress: { ...p, setup: 'disabled' } }).state, 'healthy')
  p.rows[0].counted_from = 'sod_higher'
  p.features = { firm_reset: false }
  assert.notEqual(run({ progress: p }).state, 'healthy')
  assert.equal(run({ progress: reading(midnight, 'breached'), unavailableReason: 'Setup unavailable' }).label, 'Critical · last known')
})

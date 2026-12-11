// Legacy analytics and history: the trader's own day, no rows dropped on an assumed account size, and paging
// that follows what the server returned. Runs the served page's own functions in a Los Angeles time zone.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'
import process from 'node:process'

process.env.TZ = 'America/Los_Angeles'
const app = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8')

function slice(start, end) {
  const a = app.indexOf(start), b = app.indexOf(end, a)
  assert.ok(a > 0 && b > a, start + ' present in the served page')
  return app.slice(a, b)
}

function load(accounts = {}, active = 'A') {
  const ctx = { ACCOUNTS: accounts, activeAcct: active, Date, Number, Math,
    historyState: { filter: 'all', datePreset: 'all', customStart: '', customEnd: '' } }
  vm.createContext(ctx)
  vm.runInContext(slice('function reportedAccountSize(', 'async function fetchStatus(') + slice('// A row whose |P&L| exceeds', '// An ESTIMATE of the balance') +
    slice('function tradeDateISO(', 'function resetHistoryState(') +
    ';this.api={tradeLooksPlausible,localDayKey,passesHistoryFilter};', ctx)
  return ctx
}

test('runs in Los Angeles time (the day-boundary cases below depend on it)', () => {
  assert.equal(new Date('2026-12-04T01:30:00Z').getDate(), 3)
})

test('a trade is dated on the trader\'s own day, not the UTC date', () => {
  const { api } = load()
  assert.equal(api.localDayKey('2026-12-04T01:30:00Z'), '2026-12-03')      // 17:30 on Dec 3 in Los Angeles
  assert.equal(api.localDayKey('2026-12-04T17:47:00Z'), '2026-12-04')
  assert.equal(api.localDayKey('not a date'), '')
})

test('the custom date range uses the trader\'s day', () => {
  const ctx = load()
  Object.assign(ctx.historyState, { datePreset: 'custom', customStart: '2026-12-04', customEnd: '2026-12-04' })
  assert.equal(ctx.api.passesHistoryFilter({ pnl: 1, closedAt: '2026-12-04T01:30:00Z' }), false)   // Dec 3 locally
  assert.equal(ctx.api.passesHistoryFilter({ pnl: 1, closedAt: '2026-12-04T17:47:00Z' }), true)
})

test('a large trade is kept when the account size is unknown; an implausible one is left out when it is known', () => {
  assert.equal(load({ A: { accountSize: null } }).api.tradeLooksPlausible({ pnl: 12000 }), true)   // was dropped ($10K default)
  assert.equal(load({ A: { accountSize: 200000 } }).api.tradeLooksPlausible({ pnl: 12000 }), true)
  assert.equal(load({ A: { accountSize: 10000 } }).api.tradeLooksPlausible({ pnl: 20345, accountSize: 10000 }), false)
  const linked = load({ A: { accountSize: 5000 } }).api
  assert.equal(linked.tradeLooksPlausible({ pnl: 7000 }), true)
  for (const accountSizeSource of ['unknown', 'stale', 'estimated']) {
    assert.equal(linked.tradeLooksPlausible({ pnl: 7000, accountSize: 5000, accountSizeSource }), true)
  }
  assert.equal(load({}).api.tradeLooksPlausible({ pnl: -500, accountSize: 10000 }), true)
})

test('Today\'s P&L counts the trader\'s day, and break-even is not a loss, profit factor is undefined without losses', () => {
  const analytics = slice('async function fetchAnalytics(', 'const avgW=wins.length')
  assert.doesNotMatch(analytics, /toISOString\(\)\.slice\(0,10\)/)
  assert.match(analytics, /const todayKey=localDayKey\(new Date\(\)\)/)
  assert.match(analytics, /const pf=gl>0\?\(gp\/gl\)\.toFixed\(2\):'—'/)              // undefined, not ∞
  assert.match(analytics, /losses=trades\.filter\(t=>\(t\.pnl\|\|0\)<0\)/)             // break-even is not a loss
  assert.doesNotMatch(analytics, /cacheBalance\(/)                          // an estimate is not stored as the balance
  assert.match(analytics, /left out \(P&L larger than the account\)/)          // rows left out are disclosed
})

test('history paging advances by what the server returned, so a left-out row cannot end paging early', () => {
  const page = slice('async function loadHistoryPage(', 'function formatHistoryTime(')
  assert.match(page, /historyState\.offset\+=page\.length/)
  assert.match(page, /historyState\.hasMore=page\.length===HISTORY_PAGE_SIZE/)
  assert.doesNotMatch(page, /offset\+=chunk\.length/)
})

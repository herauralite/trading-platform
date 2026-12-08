// Guardian data integrity: missing account information is never shown as a real figure, a healthy reading or a
// passed requirement, and one account's readings never appear on another. Runs the served page's own functions.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'
import { JSDOM } from 'jsdom'

const app = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8')

function slice(start, end) {
  const a = app.indexOf(start), b = app.indexOf(end, a)
  assert.ok(a > 0 && b > a, start + ' present in the served page')
  return app.slice(a, b)
}

test('no balance is inferred from nothing: the account size is never shown as a balance', () => {
  const ctx = {}
  vm.createContext(ctx)
  vm.runInContext(slice('function inferBalanceFromTrades(', 'async function fetchAllTrades(') + ';this.f=inferBalanceFromTrades;', ctx)
  assert.equal(ctx.f([], 10000), null)                                           // was 10000
  assert.equal(ctx.f(null, 10000), null)
  assert.equal(ctx.f([{ pnl: 50 }], null), null)                                 // was 0 + 50 = $50
  assert.equal(ctx.f([{ pnl: 50 }, { pnl: -20 }], 10000), 10030)                 // a labelled estimate
  assert.equal(ctx.f([{ pnl: 50, balanceAfter: 10123 }], 10000), 10123)
})

test('every risk meter is redrawn for the current account, even when it sent no reading', () => {
  const status = slice('async function fetchStatus(', 'fetchStatus();setInterval(fetchStatus')
  assert.doesNotMatch(status, /if\(dl\)setBar|if\(ol\)setBar/)                  // kept the previous account's bar
  assert.match(status, /setBar\(2,dl\?\.pct,dl\?\.used,dl\?\.limit,dl\?\.remaining/)
  assert.match(status, /setBar\(3,ol\?\.pct,ol\?\.used,ol\?\.limit,ol\?\.remaining/)
  assert.match(status, /setBar\(1\);/)                                          // risk per trade N/A also clears its bar
})

test('an unknown account size is never assumed to be $10K', () => {
  const status = slice('async function fetchStatus(', 'fetchStatus();setInterval(fetchStatus')
  assert.doesNotMatch(status, /accountSize\|\|10000/)
  assert.match(status, /'Size not confirmed'/)
  assert.doesNotMatch(slice('function buildRulesSheet(', 'function updateRulesSheet('), /accountSize\|\|10000/)
  assert.doesNotMatch(slice('Pre-load trades on boot', '// ── LEADERBOARD'), /accountSize\|\|10000/)
})

test('the header size is the update’s own reported size, never a stored linked size', () => {
  const ctx = { ACCOUNTS: { A: { accountSize: 10000 } }, activeAcct: 'A' }   // a stored size, e.g. a v1.2 default auto-linked earlier
  vm.createContext(ctx)
  vm.runInContext(slice('function reportedAccountSize(', 'async function fetchStatus(') + ';this.f=reportedAccountSize;', ctx)
  assert.equal(ctx.f({ accountSize: 25000 }), 25000)                                     // reported by this update: shown
  assert.equal(ctx.f({ accountSize: '50000' }), 50000)
  assert.equal(ctx.f({ accountSize: null }), null)                                       // not reported: unknown, not the stored 10,000
  assert.equal(ctx.f({}), null)
  assert.equal(ctx.f({ accountSize: 0 }), null)
  assert.equal(ctx.f({ accountSize: 10000, accountSizeSource: 'unknown' }), null)        // flagged as not observed
  assert.equal(ctx.f({ accountSize: 10000, accountSizeSource: 'estimated' }), null)
  assert.equal(ctx.f(null), null)
  const status = slice('async function fetchStatus(', 'fetchStatus();setInterval(fetchStatus')
  assert.match(status, /const sz=reportedAccountSize\(acct\);/)
  assert.doesNotMatch(status, /ACCOUNTS\[activeAcct\]\?\.accountSize/)                   // the linked size is not a fallback
})

test('a payout check with an unreported input reads "Not confirmed", neither passed nor failed', () => {
  const dom = new JSDOM('<!doctype html><body></body>', { runScripts: 'outside-only' })
  const w = dom.window
  w.usd = (v) => '$' + v
  w.eval(slice('function buildChecks(', '\nfunction ') + '\n' + slice('function mkCheck(', '// Poll payout every 30s'))
  const html = w.buildChecks({
    profit_target: { label: 'Profit target (8%)', passed: null, required: 800, current: 14000, pct: 100 },
    min_trading_days: { label: 'Minimum trading days (3)', passed: true, required: 3, current: 4, pct: 100 },
  })
  const doc = new JSDOM(html).window.document
  const [unknown, known] = doc.querySelectorAll('.pcheck')
  assert.ok(unknown.classList.contains('unknown'))
  assert.ok(!unknown.classList.contains('passed') && !unknown.classList.contains('failed'))
  assert.match(unknown.textContent, /Not confirmed/)
  assert.doesNotMatch(unknown.textContent, /14000|800/)                         // no placeholder-based figures
  assert.equal(unknown.querySelector('.bar-fill'), null)
  assert.ok(known.classList.contains('passed'))
})

test('the payout card and the Challenges card do not present placeholder figures', () => {
  const render = slice('function renderPayout(ev){', 'function buildChecks(')
  assert.match(render, /known\.account_size===false\|\|known\.balance===false/)
  assert.match(render, /'Account size not confirmed'/)
  assert.match(app, /c\.passed===null\?'Not confirmed'/)                       // Challenges card rows
  assert.match(app, /account_size===false\?'Size not confirmed'/)               // Challenges card size
})

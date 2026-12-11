// Legacy (extension-fed) risk meters: no invented limits, no "0 % / Safe" for missing data, breaches not capped.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'

const app = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8')

function meter() {
  const start = app.indexOf('function getRiskStatus(')
  const end = app.indexOf('// MAIN STATUS POLL')
  assert.ok(start > 0 && end > start, 'legacy meter helpers present in the served page')
  const els = {}
  const el = () => ({ textContent: '', className: '', innerHTML: '', style: {}, parentElement: { className: '' } })
  const ctx = {
    usd: v => '$' + Number(v).toFixed(2),
    document: { getElementById: id => (els[id] ||= el()) },
  }
  vm.createContext(ctx)
  vm.runInContext(app.slice(start, end) + ';this.setBar=setBar;', ctx)
  return { setBar: ctx.setBar, els }
}

test('a missing reading is "not confirmed", never 0 % Safe', () => {
  const { setBar, els } = meter()
  setBar(2, undefined, undefined, undefined, undefined, [{ cls: 'hard', label: 'x' }])
  assert.equal(els.rp2.textContent, '—')
  assert.equal(els.r2tag.textContent, 'Not confirmed')
  assert.equal(els.r2sub.textContent, 'Limit not confirmed')
  assert.equal(els.r2remVal.textContent, '—')
  assert.equal(els.r2chips.innerHTML, '')
})

test('a percentage without a positive limit is not shown as a rule reading', () => {
  const { setBar, els } = meter()
  setBar(3, 40, 400, 0, 0, [])
  assert.equal(els.rp3.textContent, '—')
  assert.equal(els.r3tag.textContent, 'Not confirmed')
})

test('a breach keeps its real figure; only the bar width is capped', () => {
  const { setBar, els } = meter()
  setBar(2, 120, 6000, 5000, -1000, [])
  assert.equal(els.rp2.textContent, 120)
  assert.equal(els.rb2.style.width, '100%')
  assert.equal(els.r2tag.textContent, 'Critical')
  assert.equal(els.r2sub.textContent, 'Max $5000.00')
})

test('the evaluation hero never assumes an 8 % target or 3 trading days', () => {
  assert.doesNotMatch(app, /ev\.target_pct\|\|8/)
  assert.doesNotMatch(app, /ev\.min_trading_days\|\|3/)
  assert.match(app, /'Target: not confirmed'/)
})

test('a breached meter says how far over the limit it is, never "$X left"', () => {
  const { setBar, els } = meter()
  setBar(2, 120, 6000, 5000, -1000, [])
  assert.equal(els.r2leftLbl.textContent, 'Over by $1000.00')
  assert.equal(els.r2remVal.textContent, '-$1000.00')
  setBar(3, 40, 400, 1000, 600, [])
  assert.equal(els.r3leftLbl.textContent, '$600.00 left')
})

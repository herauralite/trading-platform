// Confirming the day's opening figures from FundingPips: amount parsing, validation, and the review
// shown before saving. Uses the real backend's estimated payload (preview/reset-cases.json).
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const apiSrc = fs.readFileSync(path.join(here, '../public/tali-matchtrader-api.js'), 'utf8')
const core = (() => { const ctx = { globalThis: {} }; ctx.window = ctx.globalThis; vm.createContext(ctx); vm.runInContext(apiSrc, ctx); return ctx.globalThis.TaliMatchTraderCore })()
const cases = JSON.parse(fs.readFileSync(path.join(here, '../preview/reset-cases.json'), 'utf8'))

test('amounts: separators and $ are fine, more than two decimals, zero, negatives and words are not', () => {
  assert.equal(core.parseAmount('51,200.00').value, '51200.00')
  assert.equal(core.parseAmount(' $50000 ').value, '50000.00')
  assert.equal(core.parseAmount('50000.5').value, '50000.50')
  assert.ok(core.parseAmount('').empty)
  assert.match(core.parseAmount('50000.123').error, /two decimals/)
  assert.match(core.parseAmount('0').error, /above zero/)
  assert.match(core.parseAmount('-5').error, /like 50000\.00/)
  assert.match(core.parseAmount('fifty').error, /like 50000\.00/)
  assert.match(core.parseAmount('1e6').error, /like 50000\.00/)
})

test('the form only appears for a "higher of balance or equity" daily rule', () => {
  assert.ok(core.firmFormRow(cases.estimated))
  const other = JSON.parse(JSON.stringify(cases.estimated))
  other.rows.find((r) => r.id === 'daily_loss').counted_from = 'sod_balance'
  assert.equal(core.firmFormRow(other), null)
  assert.equal(core.firmFormRow(null), null)
})

test('review shows the date, reset, source and which values were entered, before saving', () => {
  const row = core.firmFormRow(cases.estimated)
  const rv = core.firmFigureReview(row, { balance: '50,000.00', equity: '51200', shown: '00:00 17 Nov' }, 'USD')
  assert.ok(rv.ok)
  const l = Object.fromEntries(rv.lines)
  assert.equal(l['Firm day'], 'Nov 17, 2026')
  assert.equal(l.Reset, '00:00 Europe/Athens (Nov 16, 22:00 UTC)')
  assert.equal(l.Source, 'FundingPips dashboard, entered by you (shown 00:00 17 Nov)')
  assert.equal(l['Opening balance'], '$50,000.00 · entered')
  assert.equal(l['Opening equity'], '$51,200.00 · entered')
  assert.equal(l.Reference, '$51,200.00 (the higher of the two)')
  assert.equal(l['Limit and floor'], '$1,536.00 · floor $49,664.00')       // the pilot's confirmed 3 % option
  assert.match(rv.note, /Replaces TaliTrade’s estimate \(\$51,180\.00\)/)
  assert.deepEqual({ ...rv.body }, { firm_day: '2026-11-17', opening_balance: '50000.00', opening_equity: '51200.00', firm_shown_at: '00:00 17 Nov' })
})

test('only one value entered: the review says which one, and the body carries only that one', () => {
  const rv = core.firmFigureReview(core.firmFormRow(cases.estimated), { balance: '', equity: '51200' }, 'USD')
  const l = Object.fromEntries(rv.lines)
  assert.equal(l['Opening balance'], '$50,000.00 · not entered, TaliTrade’s figure')
  assert.equal('opening_balance' in rv.body, false)
})

test('validation errors are per field, and an empty form says what to enter', () => {
  const row = core.firmFormRow(cases.estimated)
  assert.deepEqual(Object.keys(core.firmFigureReview(row, { balance: '50000.123', equity: '-1' }, 'USD').errors).sort(), ['balance', 'equity'])
  assert.match(core.firmFigureReview(row, { balance: '', equity: ' ' }, 'USD').errors.form, /opening balance, the opening equity, or both/)
})

test('a correction says it replaces the figures entered before', () => {
  const rv = core.firmFigureReview(core.firmFormRow(cases.verified), { balance: '50000', equity: '51150' }, 'USD')
  assert.equal(rv.note, 'Replaces the figures you entered before.')
})

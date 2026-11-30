// Calculation trust on the three challenge cards: an opening credit counted once, and figures an
// unrecognised ledger entry touches shown as Unconfirmed with no breach and no percentage.
// The payloads are the real backend's output (preview/ledger-cases.json, kept current by a backend test).
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const apiSrc = fs.readFileSync(path.join(here, '../public/tali-matchtrader-api.js'), 'utf8')
const core = (() => { const ctx = { globalThis: {} }; ctx.window = ctx.globalThis; vm.createContext(ctx); vm.runInContext(apiSrc, ctx); return ctx.globalThis.TaliMatchTraderCore })()
const cases = JSON.parse(fs.readFileSync(path.join(here, '../preview/ledger-cases.json'), 'utf8'))
const view = (p) => core.challengeView(p, { setupEnabled: true })

test('reconciled ledger: opening credit counted once, the figures read normally', () => {
  const [t, d, o] = view(cases.reconciled).meters
  assert.equal(t.state, 'ok'); assert.equal(t.headline, '−$764.11'); assert.equal(t.statusLabel, 'Below starting point')
  assert.equal(o.state, 'ok'); assert.equal(o.headline, '$9,235.89 left'); assert.equal(o.statusLabel, 'Within limit')
  assert.equal(o.barLabel, '$764.11 used of $10,000.00 (7.6%)')
  assert.equal(d.headline, '$5,000.00 left')
  assert.ok(t.help.some((s) => /^Opening balance \$100,000\.00 \(.*\) is your starting point, counted once\.$/.test(s)), t.help)
  assert.ok(t.help.some((s) => /Broker balance \$99,235\.89; rebuilt from history \$99,235\.89 \(matches\)\. Reconciled\. 12 closed trade entries imported; the broker doesn’t report a total/.test(s)), t.help)
})

test('unrecognised entry: target and drawdown stay unconfirmed with no breach, bar or percentage', () => {
  const [t, d, o] = view(cases.unconfirmed).meters
  for (const m of [t, o]) {
    assert.equal(m.state, 'unconfirmed'); assert.equal(m.statusLabel, 'Broker balance'); assert.equal(m.fraction, 0)
    assert.equal(m.reason, 'A balance entry of a type TaliTrade doesn\'t recognise was found.')
    assert.doesNotMatch(m.headline + m.barLabel + (m.headlineNote || '') + (m.detail || ''), /past the limit|%/)
  }
  assert.equal(t.balanceComparison, '−$764.11'); assert.equal(o.balanceComparison, '+$9,235.89')
  assert.equal(t.headline, '−$764.11'); assert.equal(t.barLabel, 'Progress not confirmed'); assert.equal(t.headlineNote, '')
  assert.equal(o.headline, '$9,235.89 left'); assert.equal(o.barLabel, 'Usage not confirmed')
  assert.match(t.next, /amount and date are under “How it’s measured”/)
  assert.equal(d.state, 'ok')                                                     // the entry is not since today's reset
  // This rollout doesn't infer the undocumented opening entry: it is named as a possible opening balance, never subtracted.
  assert.ok(t.help.some((s) => /^2 balance entries totalling \+\$99,999\.80 .* TaliTrade doesn’t recognise/.test(s)), t.help)
  assert.ok(t.help.some((s) => /^\$100,000\.00 of it was booked when the account opened .* may be its opening balance\. It isn’t counted either way/.test(s)), t.help)
  for (const m of [t, o]) assert.ok(!m.help.some((s) => /would be|100,763|90,763/.test(s)), m.help)
  assert.ok(t.help.some((s) => /Not reconciled: the opening balance entry isn’t identified; some balance entries aren’t recognised\./.test(s)), t.help)
  assert.match(core.progressTiles({ overview: cases.unconfirmed.overview, currency: 'USD' }).payout.progressVal, /^—$/)
})

test('the reported bug can no longer read as a breach: an unconfirmed limit past its floor says "Not confirmed"', () => {
  // What the old backend sent for the 100,000 account at 99,235.89 (opening credit subtracted twice).
  const old = { id: 'overall_drawdown', kind: 'limit', title: 'Static drawdown limit', mode: 'static', measurable: true, status: 'unconfirmed', status_label: 'Unconfirmed', tone: 'neutral',
    unconfirmed_reason: 'A balance entry of a type TaliTrade doesn\'t recognise was found.', limit: '10000.00', used: '100763.91', remaining: '-90763.91', fraction: 1, ratio_percent: '1007.6', floor: '90000.00' }
  const oldTarget = { id: 'phase_target', kind: 'target', title: 'Phase 1 profit target', measurable: true, status: 'unconfirmed', status_label: 'Unconfirmed', tone: 'neutral',
    unconfirmed_reason: old.unconfirmed_reason, target: '10000.00', current: '-100763.91', current_percent: '-100.8', remaining: '110763.91', fraction: 0, ratio_percent: '-1007.6', baseline: { kind: 'starting_size', amount: '100000.00' } }
  const [, , o] = view({ currency: 'USD', rows: [oldTarget, old], overview: { state: 'unconfirmed', label: 'Phase 1 profit target', row: 'phase_target' }, setup: 'saved' }).meters
  assert.equal(o.headline, 'Not confirmed'); assert.equal(o.headlineTone, 'plain'); assert.equal(o.fraction, 0); assert.equal(o.barLabel, 'Usage not confirmed')
  assert.doesNotMatch(o.headline + o.barLabel + o.headlineNote, /past the limit|90,763/)
})

test('a confirmed breach still reads as a breach', () => {
  const breached = { id: 'overall_drawdown', kind: 'limit', title: 'Static drawdown limit', mode: 'static', measurable: true, status: 'breached', status_label: 'Limit breached', tone: 'red',
    limit: '10000.00', used: '10500.00', remaining: '-500.00', fraction: 1, ratio_percent: '105.0', floor: '90000.00' }
  const [, , o] = view({ currency: 'USD', rows: [breached], overview: {}, setup: 'saved' }).meters
  assert.equal(o.headline, '$500.00 past the limit'); assert.equal(o.headlineTone, 'neg'); assert.equal(o.fraction, 1)
})

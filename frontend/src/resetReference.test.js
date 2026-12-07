// Daily loss room against the firm's opening reference (higher of opening balance and equity):
// verified, estimated and missing references on the daily card. Payloads are the real backend's
// output (preview/reset-cases.json, kept current by a backend test). Synthetic data only.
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
const dailyMeter = (p) => core.challengeView(p, { setupEnabled: true }).meters[1]

test('verified reference: room left, a limit status, and the reference behind How it’s measured', () => {
  const d = dailyMeter(cases.verified)
  assert.equal(d.state, 'ok'); assert.equal(d.statusLabel, 'Within limit'); assert.equal(d.headline, '$1,236.00 left')
  assert.equal(d.barLabel, '$300.00 used of $1,536.00 (19.5%)')
  assert.ok(d.help.some((s) => /^Room = equity now − \(opening reference − limit\)/.test(s)), d.help)
  assert.ok(d.help.some((s) => /Opening reference \$51,200\.00: balance \$50,000\.00, equity \$51,200\.00 at the 20:00 UTC reset/.test(s)), d.help)
  assert.ok(d.help.some((s) => /Verified from the opening figures you entered/.test(s)), d.help)
  assert.ok(d.help.some((s) => /Limit \$1,536\.00 \(3% of the reference\); floor \$49,664\.00\./.test(s)), d.help)
})

test('estimated reference: room shown as an estimate, no percentage, not for alerts', () => {
  const d = dailyMeter(cases.estimated)
  assert.equal(d.state, 'unconfirmed'); assert.equal(d.statusLabel, 'Estimated'); assert.equal(d.headline, '$1,255.40 left')
  assert.equal(d.fraction, 0); assert.equal(d.barLabel, 'Estimate · not used for alerts')
  // An estimate always explains itself in view (never just a badge) and says what happens next.
  assert.match(d.reason, /could not verify your opening equity/); assert.match(d.next, /Not used for alerts/)
  assert.doesNotMatch(d.headline + d.barLabel + d.headlineNote, /%|past the limit/)
  assert.ok(d.help.some((s) => /Estimated from a balance reading taken after the reset\. Reference time .*, 2 min from the reset\./.test(s)), d.help)
  assert.ok(d.help.some((s) => /never used for alerts/.test(s)))
})

test('missing reference: a short status, a reason and no figure', () => {
  const d = dailyMeter(cases.missing)
  assert.equal(d.state, 'unavailable'); assert.equal(d.statusLabel, 'No opening reference'); assert.equal(d.headline, undefined)
  assert.equal(d.reason, 'TaliTrade has no balance or equity reading from around today\'s reset.')
  assert.equal(d.next, 'Measured again from the next reset.')
  assert.ok(d.help.some((s) => /Opening balance \$50,000\.00 at the 20:00 UTC reset .*; opening equity unknown\./.test(s)), d.help)
  assert.ok(d.help.some((s) => /A position was open at the reset and there is no balance reading near it\./.test(s)), d.help)
})

test('an estimate that would be past the limit never reads as a breach', () => {
  const row = { ...cases.estimated.rows.find((r) => r.id === 'daily_loss'), remaining: '-120.00', used: '2679.00' }
  const d = dailyMeter({ ...cases.estimated, rows: cases.estimated.rows.map((r) => (r.id === 'daily_loss' ? row : r)) })
  assert.equal(d.headline, 'Not confirmed'); assert.equal(d.headlineTone, 'plain'); assert.equal(d.fraction, 0)
})

test('an uncertain reset time reads as an estimate in How it’s measured, whatever the source', () => {
  const p = JSON.parse(JSON.stringify(cases.verified))
  const row = p.rows.find((r) => r.id === 'daily_loss')
  Object.assign(row, { status: 'estimated', status_label: 'Estimated', tone: 'neutral', fraction: null, ratio_percent: null, alert_eligible: false })
  Object.assign(row.reference, { status: 'estimated', reset_uncertain: true, estimate_reason: 'reset_uncertain' })
  const d = dailyMeter(p)
  assert.equal(d.statusLabel, 'Estimated')
  assert.ok(d.help.some((s) => /^Estimated from the opening figures you entered/.test(s)), d.help)
  assert.ok(!d.help.some((s) => /^Verified/.test(s)), d.help)
  assert.ok(d.help.some((s) => /doesn’t say on which dates its platform time moves/.test(s)), d.help)
})

test('a saved reset that disagrees with the firm dashboard reads as an estimate and says why', () => {
  const p = JSON.parse(JSON.stringify(cases.verified))
  const row = p.rows.find((r) => r.id === 'daily_loss')
  Object.assign(row, { status: 'estimated', status_label: 'Estimated', tone: 'neutral', fraction: null, ratio_percent: null, alert_eligible: false, estimate_reason: 'reset_conflict' })
  Object.assign(row.reference, { status: 'estimated', reset_conflict: true, dashboard_reset_utc: '20:00', estimate_reason: 'reset_conflict' })
  const d = dailyMeter(p)
  assert.equal(d.statusLabel, 'Estimated')
  assert.ok(!d.help.some((s) => /^Verified/.test(s)), d.help)
  assert.ok(d.help.some((s) => /dashboard counted down to 20:00 UTC/.test(s)), d.help)
})

test('an account type the reset was never observed for says so', () => {
  const p = JSON.parse(JSON.stringify(cases.verified))
  const row = p.rows.find((r) => r.id === 'daily_loss')
  Object.assign(row, { status: 'estimated', status_label: 'Estimated', tone: 'neutral', fraction: null, ratio_percent: null, alert_eligible: false, estimate_reason: 'reset_conflict' })
  Object.assign(row.reference, { status: 'estimated', reset_conflict: true, reset_conflict_reason: 'program_not_observed', estimate_reason: 'reset_conflict' })
  const d = dailyMeter(p)
  assert.ok(d.help.some((s) => /only seen FundingPips’ reset time for 2-phase evaluations/.test(s)), d.help)
  assert.ok(!d.help.some((s) => /^Verified/.test(s)), d.help)
})

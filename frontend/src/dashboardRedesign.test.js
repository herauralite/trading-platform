// Dashboard redesign: challenge progress meters, one display format, the dismissible setup prompt,
// and the static page contract (no debug clock, labelled bell and switcher, hidden empty leaderboard).
// Synthetic data only.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { fileURLToPath } from 'node:url'
import jsdomPkg from 'jsdom'
const { JSDOM } = jsdomPkg

const here = path.dirname(fileURLToPath(import.meta.url))
const pub = path.join(here, '../public')
const apiSrc = fs.readFileSync(path.join(pub, 'tali-matchtrader-api.js'), 'utf8')
const setupSrc = fs.readFileSync(path.join(pub, 'tali-account-setup.js'), 'utf8')
const appHtml = fs.readFileSync(path.join(pub, 'app.html'), 'utf8')
const core = (() => { const ctx = { globalThis: {} }; ctx.window = ctx.globalThis; vm.createContext(ctx); vm.runInContext(apiSrc, ctx); return ctx.globalThis.TaliMatchTraderCore })()
const pct = (v) => ({ value: String(v), unit: 'percent', base: 'starting' })

const target = { id: 'phase_target', group: 'target', kind: 'target', title: 'Phase 1 profit target', measurable: true, status: 'in_progress', status_label: 'In progress', tone: 'cyan',
  target: '8000.00', current: '3252.90', current_percent: '3.25', remaining: '4747.10', fraction: 0.4066, ratio_percent: '40.7', baseline: { kind: 'starting_size', amount: '100000.00' } }
const daily = { id: 'daily_loss', group: 'firm', kind: 'limit', title: 'Daily loss limit', measurable: true, status: 'near', status_label: 'Close to limit', tone: 'amber',
  limit: '2000.00', used: '1640.25', remaining: '359.75', fraction: 0.82, ratio_percent: '82.0', reset: '17:00', reset_zone: 'America/New_York' }
const overall = { id: 'overall_drawdown', group: 'firm', kind: 'limit', title: 'Static drawdown limit', mode: 'static', measurable: true, status: 'within', status_label: 'Within limit', tone: 'green',
  limit: '10000.00', used: '0.00', remaining: '13252.90', fraction: 0, ratio_percent: '0.0', floor: '90000.00' }
const progress = (rows, overview) => ({ currency: 'USD', rows, overview: overview || { state: 'in_progress', label: 'Phase 1 profit target', row: 'phase_target' }, setup: 'saved' })

test('one display format: true minus, at most one decimal, readable dates', () => {
  assert.equal(core.formatMoney('-210', 'USD'), '−$210.00')
  assert.equal(core.formatMoney('0', 'USD', { signed: true }), '$0.00')            // zero is a plain value, no sign
  assert.equal(core.formatPercent('40.0'), '40%')
  assert.equal(core.formatPercent('66.666'), '66.7%')
  assert.equal(core.formatPercent('-2.45', { signed: true }), '−2.5%')
  assert.equal(core.formatPercent(null), '—')
  assert.equal(core.winRateText(2, 3), '66.7%')
  assert.equal(core.winRateText(0, 0), '—')
  assert.match(core.formatDate('2026-11-26T15:04:00Z'), /^Nov 2[67], 2026$/)
  assert.match(core.formatDateTime('2026-11-26T15:04:00Z'), /^Nov 2[67], 2026, \d{1,2}:04 (AM|PM)$/)
})

test('challenge progress: target in dollars and percent, loss room left, drawdown room left', () => {
  const v = core.challengeView(progress([target, daily, overall]), { setupEnabled: true })
  assert.equal(v.state, 'ready')
  const [t, d, o] = v.meters
  assert.deepEqual([t.question, d.question, o.question], ['Profit toward target', 'Daily loss room', 'Overall drawdown room'])
  assert.equal(t.headline, '+$3,252.90'); assert.equal(t.headlineNote, '+3.3% on starting balance')
  assert.equal(t.barLabel, '40.7% of the $8,000.00 target'); assert.equal(t.detail, '$4,747.10 to go')
  assert.equal(d.headline, '$359.75 left'); assert.equal(d.statusLabel, 'Close to limit'); assert.equal(d.tone, 'warn')
  assert.equal(d.barLabel, '$1,640.25 used of $2,000.00 (82%)'); assert.match(d.detail, /Resets at 17:00/)
  assert.equal(o.headline, '$13,252.90 left'); assert.equal(o.fraction, 0)                  // a real 0% is a figure, not "missing"
  assert.equal(o.detail, 'Floor $90,000.00, fixed')
})

test('challenge progress: unconfirmed, unmeasurable and missing rules say why and give one next step', () => {
  const unconf = { ...target, status: 'unconfirmed', status_label: 'Unconfirmed', tone: 'neutral', unconfirmed_reason: 'Deposit and withdrawal history is still importing.' }
  const noReset = { id: 'daily_loss', kind: 'limit', title: 'Daily loss limit', measurable: false, status: 'unavailable', status_label: 'Not measured', tone: 'neutral',
    reason: "Needs the time your firm's trading day resets and its time zone.", action: { id: 'flow', label: 'Add reset time', flow: 'firm', step: 'firmDaily' } }
  const [t, d, o] = core.challengeView(progress([unconf, noReset]), { setupEnabled: true }).meters
  assert.equal(t.state, 'unconfirmed'); assert.equal(t.headline, '+$3,252.90')               // figures still shown, clearly marked
  assert.equal(t.reason, 'Deposit and withdrawal history is still importing.')
  assert.match(t.next, /confirms on its own when the import finishes/)
  assert.equal(d.state, 'unavailable'); assert.equal(d.action.label, 'Add reset time'); assert.equal(d.headline, undefined)
  assert.equal(o.state, 'missing'); assert.equal(o.statusLabel, 'Not set up')
  assert.deepEqual({ ...o.action }, { id: 'flow', label: 'Add drawdown limit', flow: 'firm', step: 'firmOverall' })
  // No setup yet: the target meter points at setting up the account.
  const fresh = core.challengeView(progress([], { state: 'setup', action: { id: 'flow', label: 'Set up account', flow: 'basics' } }), { setupEnabled: true })
  assert.equal(fresh.meters[0].action.label, 'Set up account')
})

test('challenge progress: every loading state has an end', () => {
  assert.equal(core.challengeView(null, { setupEnabled: true }).state, 'loading')
  const err = core.challengeView(null, { setupEnabled: true, error: 'Service unavailable.' })
  assert.equal(err.state, 'error'); assert.match(err.message, /could not be loaded\. Service unavailable\./)
  assert.equal(core.challengeView(null, { setupEnabled: false }).state, 'disabled')
  const stale = core.challengeView(progress([target]), { setupEnabled: true, error: 'Timed out.' })
  assert.equal(stale.state, 'ready'); assert.equal(stale.error, 'Timed out.')                  // last figures kept, with the error beside them
})

test('profit factor hint explains the actual value', () => {
  assert.match(core.profitFactorHint({ profit_factor: '1.70' }, 'USD'), /^You made \$1\.70 for every \$1\.00 lost\. Above 1/)
  assert.match(core.profitFactorHint({ profit_factor: null, profit_factor_undefined_reason: 'no_losses' }, 'USD'), /No losing trades yet/)
})

test('balance and equity share a tile until positions are open; sync problems become a banner', () => {
  const snap = (o) => ({ connection: { id: 7, account_key: 'mtapi:7', status: 'active', currency: 'USD', broker_name: 'B' },
    summary: { balance: '100', equity: '90', profit: '-10', fetched_at: '2026-11-28T10:00:00Z' }, positions: [], freshness: { summary: { last_success_at: '2026-11-28T10:00:00Z' } }, history: {}, ...o })
  const flat = core.deriveDisplayState(snap(), Date.parse('2026-11-28T10:00:30Z'))
  assert.equal(flat.overviewStatus.openPositions, 0); assert.match(flat.overviewStatus.balanceSub, /Equity is the same: no open positions/)
  assert.equal(flat.attention, null)
  const open = core.deriveDisplayState(snap({ positions: [{ id: 1 }] }), Date.parse('2026-11-28T10:00:30Z'))
  assert.equal(open.overviewStatus.openPositions, 1); assert.match(open.overviewStatus.equitySub, /^Balance plus open P&L \(−\$10\.00\)/)
  const stale = core.deriveDisplayState(snap({ freshness: { summary: { last_success_at: '2026-11-28T08:00:00Z', is_stale: true } } }), Date.parse('2026-11-28T10:00:30Z'))
  assert.equal(stale.attention.title, 'Data is delayed'); assert.equal(stale.attention.action, 'sync'); assert.equal(stale.topStatus.tone, 'warn')
  const reauth = core.deriveDisplayState(snap({ connection: { id: 7, account_key: 'mtapi:7', status: 'needs_reauth', currency: 'USD' } }), Date.now())
  assert.equal(reauth.attention.action, 'reconnect')
})

// ── setup prompt and card (the real tali-account-setup.js against a fake host) ──
function setupPage(profile, { wide = false } = {}) {
  const dom = new JSDOM('<!doctype html><body><div id="mtApiSetupCard" class="card"></div></body>', { url: 'http://localhost/app', runScripts: 'outside-only', pretendToBeVisual: true })
  const w = dom.window, puts = []
  w.matchMedia = (q) => ({ matches: /max-width: 899px/.test(q) ? !wide : false, addEventListener() {}, removeEventListener() {} })
  w.fetch = async (url, init = {}) => {
    const json = (status, b) => ({ ok: status < 400, status, json: async () => b, text: async () => JSON.stringify(b) })
    if (String(url).endsWith('/account-setup/profiles')) return json(200, { profiles: [{ connection_id: 1, version: 3, profile }] })
    if ((init.method || 'GET') === 'PUT') { puts.push(init.body); return json(200, { version: 4, profile }) }
    return json(200, { version: 3, profile, detected: { balance: '1000' } })
  }
  w.eval(setupSrc)
  const progressRows = { currency: 'USD', rows: [{ ...target, entered: pct(8) }, { ...daily, entered: pct(4) }, { id: 'risk_per_trade', group: 'personal', kind: 'limit', title: 'Risk per trade', entered: pct(1), measurable: true,
    status: 'within', status_label: 'Within limit', tone: 'green', limit: '500.00', used: '100.00', remaining: '400.00', fraction: 0.2, ratio_percent: '20.0', worst_symbol: 'XAUUSD' }], overview: { row: 'phase_target' } }
  w.TaliAccountSetup.attach({ getUserId: () => 'u', getActiveAccount: () => 'mtapi:1', isEnabled: () => true, getSessionToken: () => 's', getApiBase: () => 'http://api.test',
    getAccount: () => ({ broker: 'FundingPips', ending: '1842', currency: 'USD', accountType: 'REAL' }), getSnapshot: () => ({ summary: { balance: '1000', fetched_at: '2026-11-28T10:00:00Z' } }),
    getProgress: () => progressRows, refreshSwitcher() {}, isBusy: () => false, onProfileSaved() {},
    ringsShownElsewhere: () => ['phase_target', 'daily_loss', 'overall_drawdown'], cardHeading: () => 'Account setup' })
  const card = w.document.getElementById('mtApiSetupCard')
  return { w, card, puts, render: async () => { w.TaliAccountSetup.renderCard(card, 'mtapi:1'); for (let i = 0; i < 50 && /Loading account setup/.test(card.textContent); i++) await new Promise((r) => setTimeout(r, 10)); w.TaliAccountSetup.renderCard(card, 'mtapi:1') } }
}
const resumeProfile = { status: 'saved', type: 'evaluation', size: { amount: '25000', currency: 'USD' }, evaluation: { phaseCount: 2, currentPhase: 1, phaseTarget: pct(8) },
  firmRules: { dailyLoss: pct(5) }, done: { basics: true, phase: true }, resume: { flow: 'firm', step: 'firmDaily' }, draft: {} }

test('setup prompt: a small banner; dismissing it keeps the saved answers and the resume point', async () => {
  const p = setupPage(resumeProfile)
  await p.render()
  const b = p.w.TaliAccountSetup.bannerFor('mtapi:1')
  assert.equal(b.label, 'Resume firm rules'); assert.match(b.text, /answers so far are saved/)
  const before = JSON.stringify(p.w.TaliAccountSetup.profile('mtapi:1'))
  p.w.TaliAccountSetup.dismissBanner('mtapi:1')
  assert.equal(p.w.TaliAccountSetup.bannerFor('mtapi:1'), null)
  assert.equal(JSON.stringify(p.w.TaliAccountSetup.profile('mtapi:1')), before)      // nothing about the answers changed
  assert.equal(p.puts.length, 0)                                                     // and nothing was saved
  p.w.TaliAccountSetup.renderCard(p.card, 'mtapi:1')
  const next = p.card.querySelector('#setupNextAction')
  assert.equal(next.textContent, 'Resume firm rules')                                // the card still lets the trader return
  assert.ok(!next.classList.contains('btn-blue'))                                    // as a quiet control, not the bright button
})

test('setup card: no repeated account name, "You entered" folds on phones, section labels are not jammed', async () => {
  const p = setupPage({ ...resumeProfile, personal: { riskPerTrade: pct(1) } })
  await p.render()
  assert.equal(p.card.querySelector('.su-card-title').textContent, 'Account setup')
  const det = p.card.querySelector('details.su-entered')
  assert.ok(det && !det.open)                                                        // collapsed by default on a narrow screen
  const firm = p.card.querySelector('.su-sec-btn[data-setup="firm"]')
  assert.equal(firm.querySelector('.su-sec-name').textContent, 'Firm rules')
  assert.equal(firm.querySelector('.su-sec-state').textContent, 'Resume')            // separate element, not "Firm rulesResume"
  assert.equal(firm.getAttribute('aria-label'), 'Resume firm rules')
  // The challenge block shows the target and daily loss: their circles are not repeated in the card.
  assert.deepEqual([...p.card.querySelectorAll('.pg-ring')].map((r) => r.dataset.id), ['risk_per_trade'])
  const wide = setupPage(resumeProfile, { wide: true })
  await wide.render()
  assert.ok(wide.card.querySelector('details.su-entered').open)                     // open on desktop
})

test('setup card copy: drawdown modes in plain words', async () => {
  const p = setupPage({ ...resumeProfile, firmRules: { dailyLoss: pct(5), overall: pct(10), overallMode: 'static', overallRef: 'balance' }, done: { basics: true, phase: true, firm: true }, resume: null })
  await p.render()
  assert.match(p.card.textContent, /Firm overall drawdown · 10% of starting size \(\$2,500\) · fixed floor, measured on balance/)
  assert.ok(!/static on balance/.test(p.card.textContent))
})

test('page contract: no debug clock, labelled controls, no Charts tab, hidden empty leaderboard', () => {
  assert.ok(!/id="clock"/.test(appHtml) && !/id="footerTime"/.test(appHtml) && !/function tick\(\)/.test(appHtml))
  assert.match(appHtml, /id="btnBell" aria-label="Notifications"/)
  assert.match(appHtml, /<button type="button" class="tb-acct rip" id="btnAccounts"[^>]*aria-label="Switch or add trading account"/)
  assert.ok(!/data-page="charts"|data-page="market"/.test(appHtml))
  assert.match(appHtml, /<div id="leaderboardSection" hidden>/)
  assert.ok(!/gross P \/ gross L|BE:|closed entries|static on balance|shown ·|Loaded \$\{/.test(appHtml))
  assert.match(appHtml, /<nav class="bnav" aria-label="Main">/)
  for (const page of ['dash', 'analytics', 'challenges']) assert.match(appHtml, new RegExp(`data-page="${page}" role="button" tabindex="0"`))
})

test('history filters say exactly what they cover', () => {
  const start = appHtml.indexOf('function historyScopeText('), end = appHtml.indexOf('function renderHistoryPanel(')
  const ctx = { historyState: null, historyWideCounts: null, activeAcct: 'mtapi:7', TaliMatchTraderCore: core, window: { TaliMatchTraderCore: core } }
  vm.createContext(ctx); vm.runInContext(appHtml.slice(start, end) + ';this.scope=historyScopeText;', ctx)
  const rows = Array.from({ length: 20 }, (_, i) => ({ pnl: i < 13 ? -1 : 1 }))
  ctx.historyState = { rows, hasMore: true, filter: 'losses', datePreset: 'all', loading: false }
  const losses = rows.filter((r) => r.pnl < 0)
  assert.equal(ctx.scope(losses), '13 losses among the 20 most recent loaded trades. Filters apply to loaded trades only; load more to include older ones.')
  ctx.historyWideCounts = { total: 230, wins: 92, losses: 120, accountKey: 'mtapi:7' }
  assert.match(ctx.scope(losses), / 120 losses across all imported history\.$/)                // only when the server supplied it
  ctx.historyState = { rows: rows.slice(0, 5), hasMore: false, filter: 'wins', datePreset: '7d', loading: false }
  assert.equal(ctx.scope([]), '0 wins from the last 7 days among all 5 imported trades.')
})

for (const [rule, index, ordinary, reached, breached] of [
  [daily, 1, 'can still be lost today', 'Today’s loss limit has been reached.', 'Over today’s loss limit.'],
  [overall, 2, 'before the account floor', 'At the account floor.', 'Below the account floor.']
]) {
  const meter = extras => core.challengeView(progress([target, { ...rule, ...extras }]), { setupEnabled: true }).meters[index]
  for (const [status, remaining, note, headline] of [
    ['limit_reached', '0.00', reached, '$0.00 left'],
    ['breached', '-140.25', breached, '$140.25 past the limit']
  ]) {
    test(rule.id + ' supporting text follows ' + status + ' even when delayed', () => {
      for (const stale of [false, true]) {
        const m = meter({ status, remaining, stale, tone: 'red', status_label: 'Limit', fraction: 1 })
        assert.equal(m.headlineNote, note)
        assert.equal(m.headline, headline)
        assert.equal(m.statusLabel, stale ? 'Limit · balance delayed' : 'Limit')
        assert.equal(m.tone, 'bad')
        assert.equal(m.fraction, 1)
      }
      // The server can distinguish statuses even when the display value rounds to zero.
      assert.equal(meter({ status, remaining: '0.00' }).headlineNote, note)
    })
  }
  test(rule.id + ' retains ordinary and unconfirmed handling', () => {
    assert.equal(meter({}).headlineNote, ordinary)
    for (const status of ['unconfirmed', 'estimated']) {
      for (const stale of [false, true]) {
        const m = meter({ status, stale, remaining: '-1.00' })
        assert.equal(m.headline, 'Not confirmed')
        assert.equal(m.headlineNote, 'room left can’t be confirmed yet')
        assert.equal(m.tone, 'dim')
        assert.equal(m.fraction, 0)
        assert.equal(meter({ status, stale, remaining: '0.00' }).headlineNote, ordinary)
      }
    }
  })
}

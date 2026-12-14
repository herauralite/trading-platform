// Synthetic TaliTrade backend for the local dashboard preview and its browser-flow test.
//
// Every account, balance and trade here is made up. Nothing in this file talks to a broker, to
// Telegram or to api.talitrade.com. The response shapes follow the real routes (snapshot, trades,
// analytics, progress, account-setup) closely enough for the served /app page to render them.
//
// Scenarios (pick one with /app?preview=<name>):
//   challenge   configured evaluation, no open positions, 46 closed trades
//   positions   funded account with open positions and a broker-reported pending order
//   unconfirmed incomplete setup: unconfirmed target, daily rule missing its reset, no drawdown rule
//   no-setup    connected account the trader has not set up yet
//   empty       signed in, no account connected
//   rules-error configured account whose targets and limits (and Trading Rules) fail to load
//   ledger-reconciled   opening balance booked under a non-deposit type, matched to the saved size; history reconciles
//   ledger-unconfirmed  the same account with one balance entry of unknown type: figures unconfirmed, no breach, no percent
//
// The two ledger-* progress payloads are not hand-written: ledger-cases.json is produced by the real
// backend (backend/tests/ledger_preview_cases.py) and a backend test keeps it current.
import { createDisciplineFake } from './discipline-fake.mjs'
import fs from 'node:fs'
const LEDGER_CASES = JSON.parse(fs.readFileSync(new URL('./ledger-cases.json', import.meta.url), 'utf8'))
// reset-* states: the daily loss reference at the firm reset, also produced by the real backend
// (backend/tests/reset_preview_cases.py): verified, estimated, missing.
const RESET_CASES = JSON.parse(fs.readFileSync(new URL('./reset-cases.json', import.meta.url), 'utf8'))

const DAY = 86400000
const pct = (v, base = 'starting') => ({ value: String(v), unit: 'percent', base })
const money = (n) => (Math.round(n * 100) / 100).toFixed(2)
const iso = (ms) => new Date(ms).toISOString()

export const SCENARIOS = {
  challenge: { title: 'Configured challenge, no open positions', blurb: 'Evaluation with a profit target, daily loss limit and static drawdown. Nothing open right now.' },
  positions: { title: 'Funded account with open positions', blurb: 'Two open trades, equity below balance, a broker-reported pending order, daily loss close to the limit.' },
  unconfirmed: { title: 'Unconfirmed / incomplete setup', blurb: 'Target figures are unconfirmed while history imports; the daily rule is missing its reset time; no drawdown rule saved.' },
  'no-setup': { title: 'Connected, not set up yet', blurb: 'The broker data is in, but the trader has not told TaliTrade what kind of account this is.' },
  empty: { title: 'Empty dashboard', blurb: 'Signed in with no account connected: the Add Account flow.' },
  'rules-error': { title: 'Trading Rules error', blurb: 'Targets and limits fail to load: the challenge block and the Trading Rules sheet offer Retry.' },
  'reset-verified': { title: 'Daily reset: reference verified', blurb: '$50K 2-Step, position held over the reset, firm opening figures entered: room measured from the higher of opening balance and equity.' },
  'reset-estimated': { title: 'Daily reset: reference estimated', blurb: 'Same account, opening equity taken from a balance reading 2 minutes after the reset: room shown as an estimate, no percentage, not used for alerts.' },
  'reset-confirm': { title: 'Daily reset: estimated → firm figures recorded → confirmed', blurb: 'Starts Estimated. Open Trading Rules, enter the opening figures FundingPips shows (e.g. 50000.00 and 51200.00), review, save: the reference becomes confirmed.' },
  'reset-off': { title: 'Daily reset: pilot switched off', blurb: 'The same account when it is not the listed pilot connection: the rule shows a short status, no figure, no form, and the option is hidden in setup.' },
  'reset-missing': { title: 'Daily reset: reference missing', blurb: 'Same account with no balance reading near the reset: a short status instead of a figure.' },
  'ledger-reconciled': { title: 'Ledger: opening credit counted once (reconciled)', blurb: '100,000 opening balance under a non-deposit ledger type, matched to the saved size. Balance 99,235.89 rebuilds from history to the cent.' },
  'ledger-unconfirmed': { title: 'Ledger: unrecognised balance entry (unconfirmed)', blurb: 'Same account plus one -0.20 entry of unknown type. Target and drawdown stay Unconfirmed with no percent and no breach; the arithmetic is under How it’s measured.' },
}

// Deterministic pseudo-random trades so the preview and the tests always see the same history.
function rng(seed) { let s = seed >>> 0; return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296 } }
function makeTrades({ id, count, seed, days, now, scale = 1 }) {
  const r = rng(seed)
  const symbols = [['XAUUSD', 2650, 0.1], ['EURUSD', 1.085, 0.5], ['US30', 39000, 0.2], ['NAS100', 18200, 0.3]]
  const out = []
  for (let i = 0; i < count; i++) {
    const [sym, px, vol] = symbols[Math.floor(r() * symbols.length)]
    const closeMs = now - Math.floor((i / count) * days * DAY) - Math.floor(r() * 3600000) - 600000
    const win = r() < 0.52
    let net = i === 7 ? 0 : (win ? 1 : -1) * Math.round((40 + r() * 420) * scale * 100) / 100   // one breakeven trade
    const side = r() < 0.5 ? 'BUY' : 'SELL'
    const commission = -Math.round(vol * 7 * 100) / 100
    out.push({ entry_key: `mtapi:${id}:${1000 + i}`, uid: String(1000 + i), position_id: 'P' + (5000 + i), symbol: sym, alias: sym, side, volume: String(vol),
      open_price: String(px), close_price: String(Math.round(px * (1 + (net >= 0 ? 1 : -1) * 0.002) * 100000) / 100000),
      open_time: iso(closeMs - Math.floor((0.2 + r() * 5) * 3600000)), close_time: iso(closeMs), profit: money(net - commission), commission: money(commission), swap: '0.00',
      net_profit: money(net), close_reason: 'USER' })
  }
  return out   // newest first
}

// Makes the closed trades add up to the balance change the account shows (adjusts the oldest trade).
function fitTotal(trades, total) {
  const sum = trades.reduce((a, t) => a + Number(t.net_profit), 0)
  const last = trades[trades.length - 1]
  const net = Number(last.net_profit) + (total - sum)
  last.net_profit = money(net); last.profit = money(net - Number(last.commission))
  return trades
}

function analyticsFor(trades, currency, tz) {
  const nets = trades.map((t) => Number(t.net_profit))
  const wins = nets.filter((n) => n > 0), losses = nets.filter((n) => n < 0), be = nets.filter((n) => n === 0)
  const grossP = wins.reduce((a, b) => a + b, 0), grossL = -losses.reduce((a, b) => a + b, 0)
  const bySym = {}
  trades.forEach((t) => { bySym[t.symbol] = (bySym[t.symbol] || 0) + Number(t.net_profit) })
  const best = Object.entries(bySym).sort((a, b) => b[1] - a[1])[0]
  let cum = 0
  const curve = [...trades].reverse().map((t) => { cum += Number(t.net_profit); return { close_time: t.close_time, cumulative_net: money(cum) } })
  return { currency, time_zone: tz, summary: { net_profit: money(nets.reduce((a, b) => a + b, 0)), closed_entries: trades.length, entries_with_result: trades.length, entries_without_result: 0,
      positions: trades.length, winning_entries: wins.length, losing_entries: losses.length, breakeven_entries: be.length,
      entry_win_rate_percent: trades.length ? (Math.round(wins.length / trades.length * 1000) / 10).toFixed(1) : null,
      profit_factor: grossL ? (Math.round(grossP / grossL * 100) / 100).toFixed(2) : null, profit_factor_undefined_reason: grossL ? null : 'no_losses',
      average_win: wins.length ? money(grossP / wins.length) : null, average_loss: losses.length ? money(-grossL / losses.length) : null },
    best_symbol: best ? { symbol: best[0], net_profit: money(best[1]) } : null, positive_day_streak: 2, cumulative_realized: curve,
    coverage: { status: 'complete_for_requested_range', requested_from: trades.length ? trades[trades.length - 1].close_time : null, gap_count: 0 }, counting_rules: {}, not_derived: [] }
}

// ── the accounts behind each scenario ──
function accountsFor(name, now) {
  const tz = 'America/New_York'
  if (name === 'empty') return []
  if (name === 'positions') {
    const trades = fitTotal(makeTrades({ id: 12, count: 38, seed: 12, days: 34, now }), 1325.4)
    const balance = 50000 + 1325.4
    return [{ id: 12, broker: 'Northbridge Funded', login: '…4417', currency: 'USD', type: 'REAL', tz, trades,
      summary: { balance: money(balance), equity: money(balance - 480.25), free_funds: money(balance - 2480.25), margin: '2000.00', profit: '-480.25', credit: '0', margin_level: '2542.1' },
      positions: [
        { id: 'P9001', symbol: 'XAUUSD', alias: 'XAUUSD', side: 'BUY', volume: '0.20', open_price: '2651.40', current_price: '2639.10', commission: '-1.40', swap: '-0.85', profit: '-246.00', net_profit: '-248.25', margin: '1060', open_time: iso(now - 5.2 * 3600000), sl_price: '2630.00', tp_price: '2690.00' },
        { id: 'P9002', symbol: 'US30', alias: 'US30', side: 'SELL', volume: '0.50', open_price: '39012.0', current_price: '39058.4', commission: '-0.00', swap: '0', profit: '-232.00', net_profit: '-232.00', margin: '940', open_time: iso(now - 1.4 * 3600000), sl_price: null, tp_price: null }],
      pending: [{ id: 'O77', symbol: 'EURUSD', alias: 'EURUSD', side: 'BUY', type: 'LIMIT', volume: '1.00', activation_price: '1.08120' }],
      profile: { status: 'saved', type: 'master', size: { amount: '50000', currency: 'USD' }, master: { goal: { id: 'payout', text: '' }, payoutTarget: pct(4), profitSplit: '80' },
        firmRules: { dailyLoss: pct(4), dailyReset: '17:00', dailyResetZone: tz, dailyFrom: 'sod_balance', overall: pct(6), overallMode: 'trailing', overallRef: 'balance' },
        personal: { riskPerTrade: pct(1) }, done: { basics: true, payout: true, firm: true, personal: true }, draft: {} },
      progress: (cur) => progressPayload(12, cur, tz, now, {
        daily: { value: '-1160.00', status: 'verified' },
        overview: { state: 'in_progress', label: 'Your payout target', row: 'payout_target' },
        rows: [
          { id: 'payout_target', group: 'target', kind: 'target', title: 'Your payout target', source: 'Your target', entered: pct(4), measurable: true, status: 'in_progress', status_label: 'In progress', tone: 'cyan',
            target: '2000.00', current: '1325.40', current_percent: '2.65', remaining: '674.60', fraction: 0.6627, ratio_percent: '66.3', baseline: { kind: 'starting_size', amount: '50000.00' }, profit_split: '80', your_share: '1060.32', target_share: '1600.00', eligibility_note: true },
          { id: 'daily_loss', group: 'firm', kind: 'limit', title: 'Daily loss limit', source: 'Firm rule', entered: pct(4), reset: '17:00', reset_zone: tz, counted_from: 'sod_balance', measurable: true, status: 'near', status_label: 'Close to limit', tone: 'amber',
            limit: '2000.00', used: '1640.25', remaining: '359.75', fraction: 0.8201, ratio_percent: '82.0', realized_since_reset: '-1160.00', open_pnl: '-480.25', reference: { kind: 'sod_balance', amount: '52485.40' } },
          { id: 'overall_drawdown', group: 'firm', kind: 'limit', title: 'Trailing drawdown limit', source: 'Firm rule', entered: pct(6), mode: 'trailing', measured_on: 'balance', measurable: true, status: 'within', status_label: 'Within limit', tone: 'green',
            limit: '3000.00', used: '1160.00', remaining: '1840.00', fraction: 0.3867, ratio_percent: '38.7', floor: '49485.40', current: '51325.40', reference: { kind: 'highest_balance', amount: '52485.40', at: iso(now - DAY) } },
          { id: 'risk_per_trade', group: 'personal', kind: 'limit', title: 'Risk per trade', source: 'Your limit', entered: pct(1), measurable: true, status: 'within', status_label: 'Within limit', tone: 'green',
            limit: '500.00', used: '424.00', remaining: '76.00', fraction: 0.848, ratio_percent: '84.8', worst_symbol: 'XAUUSD', estimate: false, unmeasured_count: 1, unmeasured: [{ symbol: 'US30', reason: 'no_stop', reason_text: 'no stop loss' }] }] }) }]
  }
  if (name.startsWith('reset-')) {
    const payload = RESET_CASES[name === 'reset-confirm' ? 'estimated' : name.slice(6)]
    const trades = makeTrades({ id: 51, count: 10, seed: 51, days: 12, now, scale: 0.4 })
    const accts = [{ id: 51, broker: 'FundingPips', login: '…0051', currency: 'USD', type: 'DEMO', tz: 'UTC', trades,
      summary: { balance: '50000.00', equity: '50900.00', free_funds: '49900.00', margin: '1000', profit: '900.00', credit: '0', margin_level: null },
      positions: [{ id: 'P5101', symbol: 'XAUUSD', alias: 'XAUUSD', side: 'BUY', volume: '0.30', open_price: '2640.00', current_price: '2670.00', commission: '-2.10', swap: '-1.40', profit: '900.00', net_profit: '896.50', margin: '1000', open_time: iso(now - 30 * 3600000), sl_price: '2620.00', tp_price: null }],
      pending: [],
      profile: { status: 'saved', type: 'evaluation', size: { amount: '50000', currency: 'USD' }, evaluation: { phaseCount: 2, currentPhase: 1, phaseTarget: pct(8) },
        firmRules: { dailyLoss: { value: '5', unit: 'percent', base: 'sod_higher' }, dailyReset: '00:00', dailyResetZone: 'Europe/Athens', overall: pct(10), overallMode: 'static', overallRef: 'equity' },
        done: { basics: true, phase: true, firm: true }, draft: {} },
      confirmable: name === 'reset-confirm',
      progress: () => ({ connection_id: 51, ...JSON.parse(JSON.stringify(payload)), server_time: iso(now) }) }]
    if (name === 'reset-confirm') {
      // A second account on the same rules, to show that figures and drafts never cross accounts.
      const other = JSON.parse(JSON.stringify({ ...accts[0], progress: undefined, trades: undefined }))
      accts.push({ ...other, id: 52, login: '…0052', trades: makeTrades({ id: 52, count: 6, seed: 52, days: 8, now, scale: 0.4 }), confirmable: true,
        progress: () => ({ connection_id: 52, ...JSON.parse(JSON.stringify(payload)), server_time: iso(now) }) })
    }
    return accts
  }
  if (name === 'ledger-reconciled' || name === 'ledger-unconfirmed') {
    const payload = LEDGER_CASES[name === 'ledger-reconciled' ? 'reconciled' : 'unconfirmed']
    const trades = fitTotal(makeTrades({ id: 41, count: 12, seed: 41, days: 20, now, scale: 0.6 }), Number(payload.reconciliation.trades_net))
    const bal = payload.reconciliation.broker_balance
    return [{ id: 41, broker: 'Sample Prop Firm', login: '…0041', currency: 'USD', type: 'DEMO', tz: 'UTC', trades,
      summary: { balance: bal, equity: bal, free_funds: bal, margin: '0', profit: '0.00', credit: '0', margin_level: null },
      positions: [], pending: [],
      profile: { status: 'saved', type: 'evaluation', size: { amount: '100000', currency: 'USD' }, evaluation: { phaseCount: 2, currentPhase: 1, phaseTarget: pct(10) },
        firmRules: { dailyLoss: pct(5), dailyReset: '00:00', dailyResetZone: 'UTC', dailyFrom: 'sod_balance', overall: pct(10), overallMode: 'static', overallRef: 'balance' },
        done: { basics: true, phase: true, firm: true }, draft: {} },
      progress: () => ({ connection_id: 41, ...JSON.parse(JSON.stringify(payload)), server_time: iso(now) }) }]
  }
  if (name === 'unconfirmed') {
    const trades = fitTotal(makeTrades({ id: 21, count: 14, seed: 21, days: 9, now, scale: 0.5 }), 612.8)
    return [{ id: 21, broker: 'Sample Prop Firm', login: '…3301', currency: 'USD', type: 'DEMO', tz, trades, coverage: 'in_progress',
      summary: { balance: '25612.80', equity: '25612.80', free_funds: '25612.80', margin: '0', profit: '0', credit: '0', margin_level: null },
      positions: [], pending: [],
      profile: { status: 'saved', type: 'evaluation', size: { amount: '25000', currency: 'USD' }, evaluation: { phaseCount: 2, currentPhase: 1, phaseTarget: pct(8) },
        firmRules: { dailyLoss: pct(5) }, done: { basics: true, phase: true }, resume: { flow: 'firm', step: 'firmDaily' }, draft: {} },
      progress: (cur) => progressPayload(21, cur, tz, now, {
        daily: { value: '86.40', status: 'importing' },
        overview: { state: 'unconfirmed', label: 'Phase 1 profit target', row: 'phase_target' },
        rows: [
          { id: 'phase_target', group: 'target', kind: 'target', title: 'Phase 1 profit target', source: 'Firm target', entered: pct(8), measurable: true, status: 'unconfirmed', status_label: 'Unconfirmed', tone: 'neutral',
            unconfirmed_reason: 'Deposit and withdrawal history is still importing.', target: '2000.00', current: '612.80', current_percent: '2.45', remaining: '1387.20', fraction: 0.3064, ratio_percent: '30.6', baseline: { kind: 'starting_size', amount: '25000.00' } },
          { id: 'daily_loss', group: 'firm', kind: 'limit', title: 'Daily loss limit', source: 'Firm rule', entered: pct(5), measurable: false, status: 'unavailable', status_label: 'Not measured', tone: 'neutral',
            reason: "Needs the time your firm's trading day resets and its time zone.", action: { id: 'flow', label: 'Add reset time', flow: 'firm', step: 'firmDaily' } }] }) }]
  }
  const trades = name === 'no-setup' ? makeTrades({ id: 31, count: 9, seed: 31, days: 12, now }) : fitTotal(makeTrades({ id: 7, count: 46, seed: 7, days: 42, now }), 3252.9)
  const realized = trades.reduce((a, t) => a + Number(t.net_profit), 0)
  if (name === 'no-setup') {
    return [{ id: 31, broker: 'Sample Broker', login: '…7730', currency: 'USD', type: 'DEMO', tz, trades,
      summary: { balance: money(10000 + realized), equity: money(10000 + realized), free_funds: money(10000 + realized), margin: '0', profit: '0', credit: '0', margin_level: null },
      positions: [], pending: [], profile: null,
      progress: (cur) => progressPayload(31, cur, tz, now, { daily: { value: '0.00', status: 'verified' }, setup: 'new', overview: { state: 'setup', action: { id: 'flow', label: 'Set up account', flow: 'basics' } }, rows: [] }) }]
  }
  const balance = 103252.9
  return [{ id: 7, broker: 'FundingPips', login: '…1842', currency: 'USD', type: 'REAL', tz, trades,
    summary: { balance: money(balance), equity: money(balance), free_funds: money(balance), margin: '0', profit: '0.00', credit: '0', margin_level: null },
    positions: [], pending: [],
    profile: { status: 'saved', type: 'evaluation', size: { amount: '100000', currency: 'USD' }, evaluation: { phaseCount: 1, phaseTarget: pct(8) },
      firmRules: { dailyLoss: pct(5), dailyReset: '17:00', dailyResetZone: tz, dailyFrom: 'sod_balance', overall: pct(10), overallMode: 'static', overallRef: 'balance' },
      done: { basics: true, phase: true, firm: true }, draft: {} },
    progressFails: name === 'rules-error',
    progress: (cur) => progressPayload(7, cur, tz, now, {
      daily: { value: '-160.00', status: 'verified' },
      overview: { state: 'in_progress', label: 'Profit target', row: 'phase_target' },
      rows: [
        { id: 'phase_target', group: 'target', kind: 'target', title: 'Profit target', source: 'Firm target', entered: pct(8), measurable: true, status: 'in_progress', status_label: 'In progress', tone: 'cyan',
          target: '8000.00', current: '3252.90', current_percent: '3.25', remaining: '4747.10', fraction: 0.4066, ratio_percent: '40.7', baseline: { kind: 'starting_size', amount: '100000.00' } },
        { id: 'daily_loss', group: 'firm', kind: 'limit', title: 'Daily loss limit', source: 'Firm rule', entered: pct(5), reset: '17:00', reset_zone: tz, counted_from: 'sod_balance', measurable: true, status: 'within', status_label: 'Within limit', tone: 'green',
          limit: '5000.00', used: '160.00', remaining: '4840.00', fraction: 0.032, ratio_percent: '3.2', realized_since_reset: '-160.00', open_pnl: '0.00', reference: { kind: 'sod_balance', amount: '103412.90' } },
        { id: 'overall_drawdown', group: 'firm', kind: 'limit', title: 'Static drawdown limit', source: 'Firm rule', entered: pct(10), mode: 'static', measured_on: 'balance', measurable: true, status: 'within', status_label: 'Within limit', tone: 'green',
          limit: '10000.00', used: '0.00', remaining: '13252.90', fraction: 0, ratio_percent: '0.0', floor: '90000.00', current: '103252.90', reference: { kind: 'starting_size', amount: '100000.00' } }] }) }]
}

function progressPayload(id, cur, tz, now, o) {
  const dayStart = new Date(now); dayStart.setUTCHours(0, 0, 0, 0)
  return { connection_id: id, currency: cur, server_time: iso(now), time_zone: tz, setup: o.setup || 'saved',
    definitions: { target: 'Closed profit since the baseline, open trades not counted.', daily_loss: 'Closed and open losses since the daily reset.', static_drawdown: 'How far the balance is above the fixed floor.', trailing_drawdown: 'How far the balance is above a floor that rises with your highest balance.' },
    daily_pnl: { basis: 'realized_net', time_zone: tz, day_start: iso(dayStart.getTime()), day_end: iso(dayStart.getTime() + DAY), value: o.daily.value, status: o.daily.status, closed_entries: 2, positions: 2, entries_without_result: 0, checked_through: iso(now) },
    rows: o.rows, labels: [], overview: o.overview }
}

// Preview stand-in for PUT /firm-day-reference: the server's validation, then the daily row recomputed
// from the firm's figures with the same arithmetic as progress.daily_loss_higher (backend tests own the real one).
const AMOUNT = /^\d+(\.\d{1,2})?$/
function firmDayError(body, progress) {
  const row = progress.rows.find((r) => r.id === 'daily_loss')
  if (!body || !/^\d{4}-\d{2}-\d{2}$/.test(body.firm_day || '')) return 'firm_day must be a date (YYYY-MM-DD)'
  if (body.firm_day !== row.reference.firm_day) return 'This preview only accepts the current firm day.'
  if (body.opening_balance == null && body.opening_equity == null) return 'Enter the opening balance, the opening equity, or both'
  for (const k of ['opening_balance', 'opening_equity']) {
    if (body[k] == null) continue
    if (!AMOUNT.test(String(body[k])) || Number(body[k]) <= 0 || Number(body[k]) > 1e12) return k + ': enter an amount above zero with at most two decimals'
  }
  return null
}
function confirmPayload(progress, firm) {
  const out = JSON.parse(JSON.stringify(progress)), row = out.rows.find((r) => r.id === 'daily_loss'), ref = row.reference
  const ob = Number(firm.balance || ref.opening_balance), oe = Number(firm.equity || ob), base = Math.max(ob, oe)
  const limit = row.entered.unit === 'amount' ? Number(row.entered.value) : Number(row.entered.value) * base / 100
  const floor = base - limit, equity = Number(row.equity_now), used = Math.max(base - equity, 0)
  Object.assign(ref, { status: 'verified', source: 'firm_record', at: firm.at, gap_seconds: null, opening_balance: money(ob), opening_equity: money(oe), amount: money(base),
    firm_shown_at: firm.shown, firm_entered: { balance: firm.balance, equity: firm.equity, shown_at: firm.shown, entered_at: firm.at } })
  delete ref.from_record
  const ratio = used / limit
  const [status, label, tone] = used > limit ? ['breached', 'Limit breached', 'red'] : used === limit ? ['limit_reached', 'Limit reached', 'red'] : ratio >= 0.7 ? ['near', 'Close to limit', 'amber'] : ['within', 'Within limit', 'green']
  Object.assign(row, { status, status_label: label, tone, limit: money(limit), floor: money(floor), used: money(used), remaining: money(equity - floor),
    fraction: Math.min(Math.max(ratio, 0), 1), ratio_percent: (Math.round(ratio * 1000) / 10).toFixed(1), alert_eligible: true })
  delete row.estimate_reason
  return out
}

export function createPreviewBackend(name, { now = () => Date.now(), discipline = true } = {}) {
  if (!SCENARIOS[name]) name = 'challenge'
  const disciplineFake = createDisciplineFake(name, { now, enabled: discipline })
  const t0 = now()
  const accounts = accountsFor(name, t0)
  const profiles = {}
  accounts.forEach((a) => { profiles[a.id] = { version: a.profile ? 1 : 0, profile: a.profile ? JSON.parse(JSON.stringify(a.profile)) : null } })
  const service = { secure_storage: true, worker: true, connect_enabled: true, accepting_connections: true, market_data: false, account_setup: true }
  const card = (a) => ({ id: a.id, account_key: 'mtapi:' + a.id, connector_type: 'matchtrader_api', broker_name: a.broker, display_label: a.broker + ' · ' + a.login, masked_login: a.login,
    currency: a.currency, provider_account_type: a.type, status: 'active', display_state: 'ready', balance: a.summary.balance, last_synced_at: iso(now() - 40000) })
  const fresh = () => ({ status: 'fresh', last_success_at: iso(now() - 40000), last_attempt_at: iso(now() - 40000), last_error: null, is_stale: false })
  const snapshot = (a) => {
    const n = a.trades.length, w = a.trades.filter((t) => Number(t.net_profit) > 0).length, l = a.trades.filter((t) => Number(t.net_profit) < 0).length
    return { connection: card(a), sync_request: { id: 1, state: 'completed', pending: false, resources: {}, requested_at: iso(t0), started_at: iso(t0), finished_at: iso(t0) },
      summary: { ...a.summary, fetched_at: iso(now() - 40000) }, positions: a.positions, pending_orders: a.pending,
      freshness: { summary: fresh(), positions: fresh(), pending_orders: fresh(), closed_positions: fresh(), ledgers: fresh() },
      history: { coverage_status: a.coverage || 'complete_for_requested_range', requested_from: n ? a.trades[n - 1].close_time : iso(t0), requested_to: iso(t0), queued_intervals: 0, gap_count: 0, closed_entry_count: n,
        period_stats: { net_profit: money(a.trades.reduce((x, t) => x + Number(t.net_profit), 0)), closed_entries: n, positions: n, winning_entries: w, losing_entries: l, first_close_time: n ? a.trades[n - 1].close_time : null, last_close_time: n ? a.trades[0].close_time : null, is_complete_for_requested_range: !a.coverage } },
      background_refresh: { enabled: true }, service, server_time: iso(now()) }
  }
  const importStatus = (a) => ({ connection_id: a.id, state: a.coverage === 'in_progress' ? 'importing' : 'imported', reason: null, closed_trades: a.trades.length, checked_from: a.trades.length ? a.trades[a.trades.length - 1].close_time : iso(t0), checked_to: iso(now()),
    first_trade_at: a.trades.length ? a.trades[a.trades.length - 1].close_time : null, earliest_boundary: 'account_created_at', account_created_at: iso(t0 - 60 * DAY), target_from: iso(t0 - 60 * DAY), window_limited: false, gaps: [], retention_known: false, attempts: 1, queued_ranges: 0 })

  return {
    name, accounts, discipline: disciplineFake,
    async handle(method, pathAndQuery, bodyText) {
      const u = new URL(pathAndQuery, 'http://preview.local'), p = u.pathname
      const ok = (body, status = 200) => ({ status, body })
      const fromDiscipline = disciplineFake.handle(method, u, bodyText)
      if (fromDiscipline) return fromDiscipline
      if (p === '/auth/telegram/config') return ok({ ok: true, config: { botUsername: 'PreviewBot', loginDomain: 'localhost', authMode: 'legacy_widget', hasBotToken: false } })
      if (p === '/auth/me') return ok({ user: { telegram_user_id: '424242', first_name: 'Preview' }, accounts: [] })
      if (p === '/extension/news') return ok({ events: [], available: true, fetched_at: new Date().toISOString() })
      if (p === '/extension/status') return ok({ accounts: {}, count: 0 })
      if (p === '/leaderboard') return ok({ leaderboard: [], total: 0 })
      if (p === '/account-setup/profiles') return ok({ profiles: accounts.map((a) => ({ connection_id: a.id, version: profiles[a.id].version, profile: profiles[a.id].profile })) })
      let m = /^\/account-setup\/connections\/(\d+)$/.exec(p)
      if (m) {
        const a = accounts.find((x) => x.id === Number(m[1]))
        if (!a) return ok({ detail: 'Account not found' }, 404)
        const row = profiles[a.id]
        if (method === 'PUT') {
          const body = JSON.parse(bodyText || '{}')
          if (body.base_version !== row.version) return ok({ detail: 'These answers were changed in another tab or on another device.', version: row.version, profile: row.profile }, 409)
          row.version += 1; row.profile = body.profile
          return ok({ version: row.version, profile: row.profile, replayed: false })
        }
        return ok({ connection_id: a.id, version: row.version, profile: row.profile, detected: { broker: a.broker, masked_login: a.login, currency: a.currency, reported_account_type: a.type, balance: a.summary.balance, equity: a.summary.equity, observed_at: iso(now() - 40000),
          not_supplied: ['starting_size', 'evaluation_or_funded', 'evaluation_phase', 'profit_target', 'loss_limits', 'payout_rules'] } })
      }
      const BASE = '/connectors/matchtrader-api/connections'
      if (p === BASE && method === 'GET') return ok({ service, connections: accounts.map((a) => ({ id: a.id, card: card(a) })) })
      if (p === BASE && method === 'POST') return ok({ detail: 'This is a local preview: connecting a real broker is turned off. Nothing was sent anywhere.' }, 422)
      m = /^\/connectors\/matchtrader-api\/connections\/(\d+)(\/[a-z-]+)?$/.exec(p)
      const a = m && accounts.find((x) => x.id === Number(m[1]))
      if (!a) return ok({ detail: 'Connection not found' }, 404)
      const rest = m[2] || ''
      if (rest === '/snapshot') {
        const saved = snapshot(a)
        if (u.searchParams.get('guardian') === 'true' && !a.progressFails) {
          saved.guardian_progress = { ...a.progress(a.currency), server_time: saved.server_time }
        }
        return ok(saved)
      }
      if (rest === '/trades') {
        const limit = Math.min(Number(u.searchParams.get('limit')) || 20, 100), from = Number(u.searchParams.get('cursor') || 0)
        const page = a.trades.slice(from, from + limit), next = from + limit < a.trades.length ? String(from + limit) : null
        return ok({ trades: page, next_cursor: next, has_more: !!next })
      }
      if (rest === '/analytics') return ok({ connection_id: a.id, ...analyticsFor(a.trades, a.currency, u.searchParams.get('tz') || a.tz) })
      if (rest === '/progress') {
        if (a.progressFails) return ok({ detail: 'Targets and limits are temporarily unavailable (preview: simulated server error).' }, 503)
        return ok(a.progress(a.currency))
      }
      if (rest === '/firm-day-reference' && method === 'PUT') {
        if (!a.confirmable) return ok({ detail: 'Not available for this preview account.' }, 404)
        const body = JSON.parse(bodyText || '{}'), cur = a.progress(a.currency)
        const err = firmDayError(body, cur)
        if (err) return ok({ detail: err }, 422)
        a.firmFigures = { balance: body.opening_balance || null, equity: body.opening_equity || null, shown: body.firm_shown_at || null, at: iso(now()) }
        a.firmSaves = (a.firmSaves || 0) + 1
        const confirmed = confirmPayload(cur, a.firmFigures)
        a.progress = () => ({ ...JSON.parse(JSON.stringify(confirmed)), server_time: iso(now()) })
        return ok({ connection_id: a.id, firm_day: body.firm_day, saved: true, reference: confirmed.rows.find((r) => r.id === 'daily_loss').reference })
      }
      if (rest === '/sync') return ok({ accepted: true, already_pending: false, request: { id: 2, state: 'completed', pending: false, resources: {}, requested_at: iso(now()), started_at: iso(now()), finished_at: iso(now()) } }, method === 'POST' ? 202 : 200)
      if (rest === '/history-import') return ok(importStatus(a))
      if (rest === '/backfill') return ok({ ok: true, queued: [], requested_from: iso(t0 - 60 * DAY), clamped_to_account_creation: false })
      if (rest === '/rotate' || method === 'DELETE') return ok({ detail: 'Not available in the local preview.' }, 422)
      return ok({ detail: 'Not Found' }, 404)
    },
  }
}

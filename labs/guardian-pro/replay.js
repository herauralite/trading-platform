#!/usr/bin/env node
'use strict'

// Synthetic fixtures only. Every run has its own in-memory billing ledger and paper account.
const { SubscriptionDesk } = require('./entitlements.js')
const examples = require('./scenarios.js')

const names = Object.keys(examples.cases)
const choices = { account: ['alpine', 'summit'], side: ['long', 'short'], tier: ['free', 'pro'] }
const usage = [
  'node replay.js [all|' + names.join('|') + ']',
  '  [--account alpine|summit] [--side long|short] [--tier free|pro]',
  '  [--rearm] [--events] [--json]',
  'Default runs all paper accounts, sides and tiers. Quotes are recorded fixtures.',
  '--rearm gives a simulated operator permission to arm once after a fresh recovery quote.',
  '--events includes the decision history. --json returns integer cents and whole price points.'
].join('\n')

function validate(options) {
  if (!names.includes(options.scenario)) throw new Error('Unknown scenario')
  for (const [key, values] of Object.entries(choices)) {
    if (!values.includes(options[key])) throw new Error('Invalid ' + key)
  }
  if (typeof options.rearm !== 'boolean') throw new Error('Invalid rearm option')
}

function replay({ scenario, account, side, tier, rearm = false }) {
  validate({ scenario, account, side, tier, rearm })
  const owner = 'paper-operator'
  const cfg = examples.config(account, side, examples.defaults, false)
  const tape = examples.cases[scenario][2]
  let seq = 0
  const desk = new SubscriptionDesk(':memory:', () => seq * 1_000)
  try {
    const seat = desk.forOwner(owner)
    let run = seat.create(cfg)
    if (tier === 'pro') {
      desk.ingest({ owner, eventId: 'sample-plan', version: 1, status: 'paid',
        startMs: 0, endMs: (tape.length + 1) * 1_000 })
      const consent = seat.grant(account, { trail: cfg.trail, protect: cfg.protect })
      run = seat.arm(account, consent.revision)
    }
    let rearmedAt = null
    for (seq = 1; seq <= tape.length && run.state.status !== 'closed'; seq++) {
      const previous = run.state.status
      const quote = examples.tick(scenario, seq, cfg, run.armed)
      // The same tape plays for both plans. Free has no earlier Guardian request to reconcile.
      if (!run.state.pending) delete quote.reconcile
      run = seat.tick(account, quote)
      // The first good quote is processed while paused. An explicit operator action
      // may then arm protection on future quotes. Never replay missed highs.
      if (rearm && rearmedAt === null && run.pro && previous === 'stale' &&
          run.state.status === 'paused' && !run.needsRefresh && run.state.verified) {
        run = seat.arm(account, run.revision)
        rearmedAt = seq
      }
    }
    const { state } = seat.get(account)
    const history = seat.audit(account)
    const events = history.flatMap(row => row.action === 'arm'
      ? [{ seq: row.seq, kind: 'arm', text: row.seq ? 'Operator re-armed after a fresh quote.' : 'Operator armed Guardian.' }]
      : row.events)
    return {
      scenario, account, side, tier, floor: cfg.dayFloor >= cfg.totalFloor ? 'daily' : 'overall',
      floorCents: state.floor, status: state.status, quotes: state.seq, stop: state.stop,
      lastFill: state.exit, remaining: state.remaining, pnlCents: state.pnl, equityCents: state.equity,
      breached: state.breached, rearmedAt, events
    }
  } finally {
    desk.close()
  }
}

function parse(args) {
  const options = { scenario: 'all', rearm: false, json: false, events: false }
  const tokens = [...args]
  if (tokens.length && !tokens[0].startsWith('-')) options.scenario = tokens.shift()
  if (options.scenario !== 'all' && !names.includes(options.scenario)) throw new Error('Unknown scenario')
  while (tokens.length) {
    const flag = tokens.shift()
    if (['--events', '--json', '--rearm'].includes(flag)) options[flag.slice(2)] = true
    else if (flag.startsWith('--') && Object.hasOwn(choices, flag.slice(2))) {
      const name = flag.slice(2)
      const value = tokens.shift()
      if (options[name] || !choices[name].includes(value)) throw new Error('Invalid or repeated ' + flag)
      options[name] = value
    } else throw new Error('Unknown option')
  }
  return options
}

function runs(options) {
  const selected = key => options[key] ? [options[key]] : choices[key]
  const results = []
  for (const scenario of options.scenario === 'all' ? names : [options.scenario]) {
    for (const account of selected('account')) {
      for (const side of selected('side')) {
        for (const tier of selected('tier')) {
          results.push(replay({ scenario, account, side, tier, rearm: options.rearm }))
        }
      }
    }
  }
  return results
}

const cash = cents => (cents < 0 ? '-' : '+') + '$' + (Math.abs(cents) / 100).toFixed(2)
function format(results, options) {
  if (options.json) {
    return JSON.stringify(options.events ? results : results.map(({ events, ...summary }) => summary), null, 2)
  }
  const lines = [
    'Guardian Pro  /  US30 paper replay  /  Synthetic quotes only',
    'Net includes fees and simulated slippage. Missed quotes are never replayed as fills.',
    'Scenario Account Side  Tier Floor   Status   Last stop Last fill      Net     Breach'
  ]
  for (const r of results) {
    lines.push([r.scenario.padEnd(8), r.account.padEnd(7), r.side.padEnd(5), r.tier.padEnd(4),
      r.floor.padEnd(7), r.status.padEnd(8), String(r.stop).padStart(9), String(r.lastFill ?? '—').padStart(9),
      cash(r.pnlCents).padStart(10), ' ', r.breached ? 'Yes' : 'No'].join(' '))
    if (options.events) {
      for (const event of r.events) lines.push('  #' + event.seq + '  ' + event.text)
    }
    if (r.rearmedAt !== null) lines.push('  Operator re-armed after quote ' + r.rearmedAt + '.')
  }
  return lines.join('\n')
}

if (require.main === module) {
  try {
    const args = process.argv.slice(2)
    if (args.length === 1 && args[0] === '--help') console.log(usage)
    else {
      const options = parse(args)
      console.log(format(runs(options), options))
    }
  } catch (err) {
    console.error(err.message + '\n' + usage)
    process.exitCode = 1
  }
}

module.exports = { replay, parse, runs, format }

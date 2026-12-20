'use strict'

// One synchronous synthetic worker on a private SQLite file. No routes,
// real orders, user credentials, checkout or remote data are supported.
const { DatabaseSync } = require('node:sqlite')
const { SubscriptionDesk } = require('./entitlements')
const book = require('./book')

const actions = ['breakeven', 'trail', 'scale', 'protect', 'profit']
const deny = () => Object.fromEntries(actions.map(k => [k, false]))
function check(ok, message) {
  if (!ok) throw new Error(message)
}
function key(id) {
  check((Number.isSafeInteger(id) && id > 0) ||
    (typeof id === 'string' && id.length > 0 && id.length <= 100), 'Invalid paper account')
  return JSON.stringify(id) // Number and string accounts are distinct.
}

function evidence(input, owner, state) {
  check(input && Object.hasOwn(input, 'accountId') && input.accountId === state.config.accountId &&
    (!Object.hasOwn(input, 'owner') || input.owner === owner), 'Paper identity mismatch')
  check(Object.hasOwn(input, 'seq') && Number.isSafeInteger(input.seq) && input.seq > 0, 'Invalid sequence')
  // Persist only recognized scalars. Do not let caller-supplied flags, config,
  // metadata or inherited quote properties grant authority.
  const q = { accountId: input.accountId, seq: input.seq, quotes: Object.create(null) }
  for (const name of ['slippage', 'verified']) {
    if (!Object.hasOwn(input, name) || input[name] === undefined) continue
    check(name === 'verified' ? typeof input[name] === 'boolean' :
      Number.isSafeInteger(input[name]) && input[name] >= 0, 'Invalid quote field')
    q[name] = input[name]
  }
  const quotes = Object.hasOwn(input, 'quotes') && input.quotes
  for (const pos of state.config.positions) {
    if (!quotes || !Object.hasOwn(quotes, pos.id)) continue
    const raw = quotes[pos.id], item = {}
    for (const k of ['bid', 'ask', 'ageMs']) {
      if (raw && Object.hasOwn(raw, k) && Number.isSafeInteger(raw[k])) item[k] = raw[k]
    }
    q.quotes[pos.id] = item
  }
  return q
}

class BookDesk {
  #plans
  #db
  #epoch
  #billingEpoch

  constructor(filename = ':memory:', clock = Date.now) {
    this.#plans = new SubscriptionDesk(filename, clock)
    try {
      this.#db = new DatabaseSync(filename)
      this.#db.exec('PRAGMA synchronous=FULL; PRAGMA busy_timeout=3000;')
      this.#write(() => {
        this.#db.exec(`
          CREATE TABLE IF NOT EXISTS book_worker(slot INTEGER PRIMARY KEY CHECK(slot=1), epoch INTEGER NOT NULL) STRICT;
          INSERT INTO book_worker VALUES (1,1) ON CONFLICT(slot) DO UPDATE SET epoch=epoch+1;
          CREATE TABLE IF NOT EXISTS book_kill(owner TEXT PRIMARY KEY) STRICT;
          CREATE TABLE IF NOT EXISTS books(owner TEXT, account TEXT, snapshot TEXT NOT NULL,
            PRIMARY KEY(owner,account)) STRICT;
          CREATE TABLE IF NOT EXISTS book_history(owner TEXT, account TEXT, revision INTEGER, tick INTEGER, payload TEXT NOT NULL,
            PRIMARY KEY(owner,account,revision), UNIQUE(owner,account,tick)) STRICT;
        `)
        this.#epoch = this.#db.prepare('SELECT epoch FROM book_worker WHERE slot=1').get().epoch
        // On disk the billing ledger shares this file. In-memory databases
        // are private to the desk and cannot race another billing connection.
        if (filename !== ':memory:') this.#billingEpoch = this.#billingWorker()
        for (const row of this.#db.prepare('SELECT owner,snapshot FROM books').all()) {
          const r = JSON.parse(row.snapshot)
          if (r.state.status !== 'closed') {
            r.armed = false
            r.needsRefresh = true
            this.#save(row.owner, r, 'restart')
          }
        }
      })
    } catch (err) {
      this.close()
      throw err
    }
  }

  #billingWorker() {
    return this.#db.prepare('SELECT generation FROM billing_worker WHERE slot=1').get().generation
  }

  #write(fn) {
    this.#db.exec('BEGIN IMMEDIATE')
    try {
      if (this.#epoch !== undefined) {
        const epoch = this.#db.prepare('SELECT epoch FROM book_worker WHERE slot=1').get().epoch
        check(epoch === this.#epoch && (this.#billingEpoch === undefined ||
          this.#billingWorker() === this.#billingEpoch), 'Book worker superseded')
      }
      const result = fn()
      this.#db.exec('COMMIT')
      return result
    } catch (err) {
      this.#db.exec('ROLLBACK')
      throw err
    }
  }

  #save(owner, r, action, tick = null, events = []) {
    const account = key(r.state.config.accountId)
    r.revision++
    const { revision, armed, scopes, killed, paidVersion, needsRefresh, state } = r
    const audit = { revision, action, seq: state.seq, armed, scopes, killed, paidVersion,
      needsRefresh, tick, events, status: state.status, equity: state.equity, pnl: state.pnl }
    if (action === 'create') audit.config = state.config
    this.#db.prepare(`INSERT INTO books VALUES (?,?,?)
      ON CONFLICT(owner,account) DO UPDATE SET snapshot=excluded.snapshot`)
      .run(owner, account, JSON.stringify(r))
    this.#db.prepare('INSERT INTO book_history VALUES (?,?,?,?,?)')
      .run(owner, account, revision, tick?.seq ?? null, JSON.stringify(audit))
    return r
  }

  #record(owner, id) {
    const row = this.#db.prepare('SELECT snapshot FROM books WHERE owner=? AND account=?').get(owner, key(id))
    check(row, 'Unknown paper account')
    const r = JSON.parse(row.snapshot)
    check(r.state.config.accountId === id, 'Paper identity mismatch')
    return r
  }

  #killed(owner) {
    return Boolean(this.#db.prepare('SELECT 1 FROM book_kill WHERE owner=?').get(owner))
  }

  #halt(owner, enabled) {
    return this.#write(() => {
      this.#db.prepare(enabled ? 'INSERT OR IGNORE INTO book_kill VALUES (?)' :
        'DELETE FROM book_kill WHERE owner=?').run(owner)
      return this.#db.prepare('SELECT snapshot FROM books WHERE owner=?').all(owner).map(row => {
        const r = JSON.parse(row.snapshot)
        r.armed = false
        r.killed = enabled
        return this.#save(owner, r, enabled ? 'kill' : 'resetKill')
      })
    })
  }

  #plan(owner) {
    try {
      return this.#plans.forOwner(owner).plan()
    } catch (error) {
      // Losing the billing clock must not silently re-arm a book when
      // that clock recovers. Stale workers cannot write to a new lease.
      this.#write(() => {
        for (const row of this.#db.prepare('SELECT snapshot FROM books WHERE owner=?').all(owner)) {
          const r = JSON.parse(row.snapshot)
          if (r.state.status === 'closed' || (r.needsRefresh && !r.armed)) continue
          r.armed = false
          r.needsRefresh = true
          this.#save(owner, r, 'planUnavailable')
        }
      })
      throw error
    }
  }

  // The ledger's clock is monotonic. Check it before the transaction, then
  // fence replacement workers and check for an intervening billing update.
  #authorized(owner, fn) {
    const plan = this.#plan(owner)
    return this.#write(() => {
      if (this.#billingEpoch !== undefined) {
        const { version } = this.#db.prepare(
          'SELECT coalesce(max(version),0) AS version FROM billing_events WHERE owner=?').get(owner)
        check(version === plan.version, 'Plan changed')
      }
      return fn(plan.active ? plan.paidVersion : 0)
    })
  }

  #sync(owner, r, version) {
    if (version !== r.paidVersion) {
      r.scopes = deny()
      r.armed = false
      r.paidVersion = version
      this.#save(owner, r, 'entitlement')
    }
    return r
  }

  // Host-only normalized synthetic billing snapshots. The owner capability
  // below deliberately cannot submit a payment, identity or entitlement.
  ingest(event) {
    const plan = this.#plans.ingest(event)
    const owner = event.owner
    this.#authorized(owner, version => {
      for (const row of this.#db.prepare('SELECT snapshot FROM books WHERE owner=?').all(owner))
        this.#sync(owner, JSON.parse(row.snapshot), version)
    })
    return plan
  }

  #tick(owner, r, input) {
    const s = r.state, tick = evidence(input, owner, s)
    if (tick.seq <= s.seq) {
      const prior = this.#db.prepare('SELECT payload FROM book_history WHERE owner=? AND account=? AND tick=?')
        .get(owner, key(tick.accountId), tick.seq)
      check(prior && JSON.stringify(JSON.parse(prior.payload).tick) === JSON.stringify(tick), 'Conflicting replay')
      return r // A delayed replay never resurrects old grants or armed state.
    }
    check(tick.seq === s.seq + 1, 'Sequence gap')
    check(s.status !== 'closed', 'Book closed')
    const consent = actions.some(k => r.scopes[k])
    const armed = r.armed && !r.needsRefresh && !r.killed && !this.#killed(owner)
    const rules = { ...s.config.rules, ...r.scopes }
    const next = book.step({ ...s, config: { ...s.config, rules } },
      { ...tick, pro: r.paidVersion > 0, consent, armed })
    check(next.seq === tick.seq && next.config.accountId === tick.accountId, 'Quote not applied')
    r.state = { ...next, config: s.config } // Original requested config is immutable.
    r.needsRefresh = next.verified !== true || next.status === 'stale'
    if (r.needsRefresh || next.status === 'closed') r.armed = false
    return this.#save(owner, r, 'tick', tick, next.events.slice(s.events.length))
  }

  forOwner(owner) {
    this.#plans.forOwner(owner) // validates owner format
    const use = (id, fn) => this.#authorized(owner, v => fn(this.#sync(owner, this.#record(owner, id), v)))
    const stop = (id, revoke) => this.#write(() => {
      const r = this.#record(owner, id)
      r.armed = false
      if (revoke) r.scopes = deny()
      return this.#save(owner, r, revoke ? 'revoke' : 'pause')
    })
    return Object.freeze({
      plan: () => this.#plan(owner),
      create: config => this.#authorized(owner, paidVersion => {
        const state = book.create(config)
        check(!this.#db.prepare('SELECT 1 FROM books WHERE owner=? AND account=?')
          .get(owner, key(state.config.accountId)), 'Paper book already exists')
        return this.#save(owner, { state, revision: 0, paidVersion, scopes: deny(), armed: false,
          killed: this.#killed(owner), needsRefresh: false }, 'create', null, state.events)
      }),
      get: id => use(id, r => r),
      grant: (id, input) => use(id, r => {
        check(r.paidVersion && !r.killed && r.state.status !== 'closed', 'No Pro access')
        check(input && Object.keys(input).every(k => actions.includes(k)), 'Invalid scope')
        const scopes = deny()
        for (const k of actions) if (Object.hasOwn(input, k)) {
          check(typeof input[k] === 'boolean' && (!input[k] || r.state.config.rules[k]), 'Inactive rule')
          scopes[k] = input[k]
        }
        check(actions.some(k => scopes[k]), 'No selected rules')
        r.scopes = scopes
        r.armed = false
        return this.#save(owner, r, 'grant')
      }),
      arm: (id, revision) => use(id, r => {
        check(r.revision === revision, 'Stale revision')
        check(!r.killed && r.paidVersion && actions.some(k => r.scopes[k]), 'No authorization')
        check(!r.needsRefresh && r.state.status !== 'closed', 'Fresh verified data required')
        r.armed = true
        return this.#save(owner, r, 'arm')
      }),
      tick: (id, tick) => use(id, r => this.#tick(owner, r, tick)),
      pause: id => stop(id, false),
      revoke: id => stop(id, true),
      kill: () => this.#halt(owner, true),
      resetKill: () => this.#halt(owner, false),
      audit: id => this.#write(() => {
        this.#record(owner, id)
        return this.#db.prepare('SELECT payload FROM book_history WHERE owner=? AND account=? ORDER BY revision')
          .all(owner, key(id)).map(row => JSON.parse(row.payload))
      })
    })
  }

  close() {
    this.#db?.close()
    this.#plans.close()
  }
}

// Trusted local rehearsal. A separate in-memory ledger is discarded per run.
function runBook(config, ticks, { pro = false, rearmAfter = [] } = {}) {
  const desk = new BookDesk(':memory:', () => 1)
  try {
    const owner = 'sample', account = config.accountId, seat = desk.forOwner(owner)
    if (pro === true) desk.ingest({ owner, eventId: 'paper', version: 1, status: 'paid', startMs: 0, endMs: 2 })
    let r = seat.create(config)
    const scopes = Object.fromEntries(actions.map(k => [k, config.rules[k]]))
    if (pro === true && actions.some(k => scopes[k])) {
      r = seat.grant(account, scopes)
      r = seat.arm(account, r.revision)
    }
    const states = [r.state]
    for (const tick of ticks) {
      if (r.state.status !== 'closed') {
        r = seat.tick(account, tick)
        if (pro === true && !r.armed && rearmAfter.includes(tick.seq) && r.state.status !== 'closed')
          r = seat.arm(account, r.revision)
      }
      states.push(r.state)
    }
    return { states, state: r.state, audit: seat.audit(account) }
  } finally {
    desk.close()
  }
}

module.exports = { BookDesk, runBook }

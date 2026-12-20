/**
 * One synthetic net position, one fixed rule window, no I/O or clock.
 * Prices are integer points, cash is integer cents. The caller owns account
 * isolation, entitlement, consent, session resets and the ordered quote tape.
 * An accepted stop belongs to the paper venue even after Guardian is paused.
 */
(function (root) {
  'use strict';

  const MAX_PRICE = 100_000_000;
  const MAX_AGE_MS = 3000;
  const integer = (value, low, high) => Number.isSafeInteger(value) && value >= low && value <= high;
  const sign = c => c.side === 'long' ? 1 : -1;
  const event = (s, kind, text) => s.events.push({ seq: s.seq, kind, text });

  function validate(c) {
    if (!c || typeof c.accountId !== 'string' || !c.accountId.trim() || c.accountId.length > 128)
      throw new TypeError('Invalid paper account');
    if (!['long', 'short'].includes(c.side)) throw new TypeError('Invalid side');
    for (const k of ['entry', 'initialStop', 'activation', 'distance']) {
      if (!integer(c[k], 1, MAX_PRICE)) throw new RangeError('Invalid ' + k);
    }
    if (sign(c) * (c.entry - c.initialStop) <= 0) throw new RangeError('Invalid initialStop for side');
    if (!integer(c.pointValue, 1, 1_000_000)) throw new RangeError('Invalid pointValue');
    for (const k of ['balance', 'dayFloor', 'totalFloor', 'fee', 'buffer']) {
      if (!integer(c[k], k === 'balance' ? 1 : 0, 1e14)) throw new RangeError('Invalid ' + k);
    }
    for (const k of ['trail', 'protect', 'pro', 'consent']) {
      if (typeof c[k] !== 'boolean') throw new TypeError('Invalid ' + k);
    }
  }

  // Keep fractional cents in the paper ledger until combining both legs.
  // Six halvings give a minimum lot of 1/64, exact within the price/value bounds.
  function gross(c, price, size) {
    return sign(c) * (price - c.entry) * c.pointValue * size;
  }

  function breach(s, seq) {
    if (s.breached) return;
    s.breached = true;
    event(s, 'breach', 'The simulated equity floor was reached on quote ' + seq +
      '. An exit cannot undo a breach.');
  }

  function mark(s) {
    const c = s.config;
    s.pnl = Math.floor(s.realizedGross + gross(c, s.price, s.remaining)) - c.fee;
    s.equity = c.balance + s.pnl;
    s.floor = Math.max(c.dayFloor, c.totalFloor);
    s.room = s.equity - s.floor;
    if (s.verified && s.room <= 0) breach(s, s.seq);
  }

  function create(config) {
    validate(config);
    const s = {
      config: { ...config }, seq: 0, stop: config.initialStop, high: config.entry,
      price: config.entry, remaining: 1, realizedGross: 0, exit: null,
      status: 'open', pending: null, residual: null, breached: false, verified: false,
      events: [{ seq: 0, kind: 'open', text: 'Paper position opened. Initial stop at ' + config.initialStop + '.' }]
    };
    mark(s);
    return s;
  }

  function settle(s, order, outcome) {
    const adjustment = order.kind === 'trail';
    if (outcome === 'timeout') {
      s.pending = order;
      s.status = 'pending';
      event(s, 'pending', 'Confirmation missing. New requests are blocked until reconciliation.');
      return;
    }
    if (outcome === 'reject' || (outcome === 'partial' && (adjustment || s.remaining <= 1 / 64))) {
      s.status = 'rejected';
      event(s, 'rejected', adjustment
        ? 'Stop change rejected. The previous stop remains in place.'
        : 'Exit rejected. Exposure remains open. Check the next quote.');
      return;
    }
    if (adjustment) {
      s.stop = order.price;
      event(s, 'trail', 'Stop moved to ' + s.stop + ' after a favorable price move.');
      return;
    }
    const quantity = outcome === 'partial' ? s.remaining / 2 : s.remaining;
    s.realizedGross += gross(s.config, order.price, quantity);
    s.remaining -= quantity;
    s.exit = order.price;
    s.residual = s.remaining ? order.kind : null;
    s.status = s.remaining ? 'partial' : 'closed';
    event(s, s.remaining ? 'partial' : 'fill', s.remaining
      ? 'Partial fill at ' + s.exit + '. ' + (s.remaining * 100) + '% still open.'
      : 'Paper position closed at ' + s.exit + '.');
    mark(s);
  }

  function step(previous, tick) {
    const c = previous.config;
    validate(c);
    if (!tick || !integer(tick.seq, 1, Number.MAX_SAFE_INTEGER)) throw new RangeError('Invalid sequence');
    if (tick.accountId !== undefined && tick.accountId !== c.accountId) throw new Error('Account mismatch');
    if (tick.seq <= previous.seq || previous.status === 'closed') return previous;
    const { outcome = 'fill', slippage = 0, reconcile } = tick;
    // A fixture must supply freshness and rule evidence on every quote.
    const ageMs = Object.hasOwn(tick, 'ageMs') ? tick.ageMs : undefined;
    const verified = Object.hasOwn(tick, 'verified') && tick.verified === true;
    if (!['fill', 'reject', 'partial', 'timeout'].includes(outcome)) throw new TypeError('Invalid outcome');
    if (reconcile !== undefined && !['filled', 'rejected'].includes(reconcile)) throw new TypeError('Invalid reconciliation');
    if (!integer(slippage, 0, MAX_PRICE)) throw new RangeError('Invalid slippage');
    const s = { ...previous, seq: tick.seq, events: previous.events.slice() };
    const dir = sign(c);
    if (!integer(ageMs, 0, MAX_AGE_MS) || !integer(tick.bid, 1, MAX_PRICE) ||
        !integer(tick.ask, 1, MAX_PRICE) || tick.bid > tick.ask) {
      s.verified = false;
      s.status = s.pending ? 'pending' : 'stale';
      if (s.events.at(-1).kind !== 'stale')
        event(s, 'stale', 'Quote delayed or invalid. Last known values retained.');
      return s;
    }
    s.verified = verified === true;
    s.price = dir === 1 ? tick.bid : tick.ask;
    s.status = 'open';
    const crossed = stop => dir * (s.price - stop) <= 0;
    function exitOrder(kind) {
      const price = s.price - dir * slippage;
      if (!integer(price, 1, MAX_PRICE)) throw new RangeError('Invalid execution price');
      return { kind, price, seq: s.seq };
    }
    if (s.pending) {
      const pending = s.pending;
      const revision = pending.kind === 'trail';
      if (!reconcile && revision && crossed(s.stop)) {
        // A confirmed venue stop takes precedence over a pending amendment.
        // Once triggered, the outstanding amendment can no longer apply.
        s.pending = null;
        event(s, 'reconciled', 'The venue stop superseded the outstanding change.');
      } else if (!reconcile) {
        // A delayed acknowledgement must not erase a stop crossing. Hold the
        // first conditional fill until the venue tells us which order stood.
        const conditionalStop = revision ? pending.price : s.stop;
        if (!pending.crossing && crossed(conditionalStop))
          s.pending = { ...pending, crossing: exitOrder('stop') };
        if (revision && !s.pending.crossing) {
          mark(s);
        } else {
          // A rejected exit may leave exposure through the entire outage.
          // A confirmed early fill must not inherit later hypothetical losses.
          const exposed = c.balance + Math.floor(s.realizedGross + gross(c, s.price, s.remaining)) - c.fee;
          if (s.verified && !pending.possibleBreach && (revision || !pending.crossing) && exposed <= s.floor)
            s.pending = { ...s.pending, possibleBreach: s.seq };
          s.price = previous.price;
        }
        s.status = 'pending';
        return s;
      } else {
        s.pending = null;
        event(s, 'reconciled', 'Paper venue confirmed the earlier request was ' + reconcile + '.');
        settle(s, pending, reconcile === 'filled' ? 'fill' : 'reject');
        if (s.status === 'closed') return s;
        if (s.verified && reconcile === 'rejected' && pending.possibleBreach) breach(s, pending.possibleBreach);
        if (pending.crossing && revision === (reconcile === 'filled')) {
          event(s, 'stop', 'Venue confirmed the stop triggered on quote ' + pending.crossing.seq + '.');
          settle(s, pending.crossing, 'fill');
          return s;
        }
      }
    }
    mark(s);
    // No new Guardian action on a reconciliation tick. A venue stop can
    // still execute even if automation was revoked in the meantime.
    const allowed = c.pro && c.consent && tick.armed === true && verified === true;
    const stopped = crossed(s.stop) || s.residual === 'stop';
    if (stopped || (!previous.pending && allowed && c.protect && (s.room <= c.buffer || s.residual === 'limit'))) {
      const kind = stopped ? 'stop' : 'limit';
      event(s, kind, stopped ? 'Venue stop triggered at ' + s.stop + '.'
        : s.residual ? 'Requesting an exit for the remaining exposure.'
          : 'Equity entered the ' + (c.dayFloor >= c.totalFloor ? 'daily' : 'overall') + ' loss buffer.');
      settle(s, exitOrder(kind), outcome);
      return s;
    }
    if (previous.pending) return s;
    if (!allowed || (!c.trail && !c.protect) || (s.residual && !c.protect)) {
      s.status = 'paused';
      if (previous.status !== 'paused' || verified !== true) {
        event(s, 'paused', verified !== true ? 'Unverified rules. Guardian actions paused.'
          : 'Monitoring only. The last accepted stop stays in place.');
      }
      return s;
    }
    if (previous.status === 'stale' || previous.status === 'paused')
      event(s, 'resumed', 'Fresh data and permissions confirmed. Guardian resumed.');
    if (!c.trail) return s;
    if (dir * (s.price - s.high) > 0) s.high = s.price;
    const candidate = s.high - dir * c.distance;
    if (dir * (s.high - c.entry) >= c.activation && dir * (candidate - s.stop) > 0 &&
        dir * (s.price - candidate) > 0) {
      settle(s, { kind: 'trail', price: candidate, seq: s.seq }, outcome);
    }
    return s;
  }

  const api = Object.freeze({ create, step });
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.GuardianEngine = api;
})(globalThis);

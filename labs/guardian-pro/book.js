/**
 * One account, one fixed rule window, pre-existing synthetic positions.
 * No clocks, transport, credential or broker integration. The caller supplies
 * one ordered snapshot per tick and owns the authorization / rearm latch.
 * All simulated fills are immediate. Use engine.js for order failure replays.
 */
(function(root) {
  'use strict';

  // 64 legs at 10M points × 1M cents per point fit safely in JS integers.
  // The only partial sizes are exact binary fractions of the starting size.
  const MAX_PRICE = 10_000_000;
  const MAX_CASH = 1e14;
  const switches = ['breakeven', 'trail', 'scale', 'protect', 'profit'];
  const int = (n, min, max) => Number.isSafeInteger(n) && n >= min && n <= max;
  const dir = p => p.side === 'long' ? 1 : -1;
  const own = (obj, key) => obj && Object.hasOwn(obj, key) ? obj[key] : undefined;
  const yes = (obj, key) => own(obj, key) === true;
  const identity = id => int(id, 1, Number.MAX_SAFE_INTEGER) ||
    (typeof id === 'string' && /^[A-Za-z0-9_.:-]{1,96}$/.test(id) &&
      !['__proto__', 'constructor', 'prototype'].includes(id));

  function check(ok, label) {
    if (!ok) throw new RangeError('Invalid paper ' + label);
  }

  function configOf(input) {
    const { accountId, balance, dayFloor, totalFloor, rules, positions } = input;
    check(identity(accountId), 'account');
    check(int(balance, 1, MAX_CASH) && int(dayFloor, 0, MAX_CASH) &&
      int(totalFloor, 0, MAX_CASH), 'balance or floor');
    const controls = {};
    for (const key of switches) {
      check(typeof own(rules, key) === 'boolean', key);
      controls[key] = rules[key];
    }
    for (const key of ['beAt', 'activation', 'distance', 'lock', 'scaleAt', 'buffer', 'profitAt', 'giveback']) {
      const cash = ['buffer', 'profitAt', 'giveback'].includes(key);
      const min = key === 'lock' || key === 'buffer' ? 0 : 1;
      check(int(own(rules, key), min, cash ? MAX_CASH : MAX_PRICE), key);
      controls[key] = rules[key];
    }
    check([25, 50, 75].includes(own(rules, 'scalePct')), 'scale percentage');
    controls.scalePct = rules.scalePct;

    check(Array.isArray(positions) && int(positions.length, 1, 64), 'position count');
    const ids = new Set();
    const legs = Array.from(positions, ({id, symbol, side, entry, initialStop, pointValue, fee}) => {
      check(identity(id) && !ids.has(String(id)), 'position ID');
      ids.add(String(id));
      check(typeof symbol === 'string' && /^[a-zA-Z0-9_./:# -]{1,48}$/.test(symbol) && symbol.trim(), 'symbol');
      check(['long', 'short'].includes(side), 'side');
      check(int(entry, 1, MAX_PRICE) && int(initialStop, 1, MAX_PRICE) &&
        dir({side}) * (entry - initialStop) > 0, 'initial stop');
      check(int(pointValue, 1, 1_000_000) && int(fee, 0, 1e10), 'point value or fee');
      return Object.freeze({id, symbol, side, entry, initialStop, pointValue, fee});
    });
    return Object.freeze({accountId, balance, dayFloor, totalFloor,
      rules: Object.freeze(controls), positions: Object.freeze(legs)});
  }

  function log(s, kind, text, p) {
    s.events.push(Object.freeze({seq: s.seq, kind, text, id: p ? p.id : null}));
  }

  function finish(s) {
    s.positions.forEach(Object.freeze);
    Object.freeze(s.positions);
    Object.freeze(s.events);
    return Object.freeze(s);
  }

  function gross(p, price, size) {
    return dir(p) * (price - p.entry) * p.pointValue * size;
  }

  function mark(s) {
    s.pnl = 0;
    for (const p of s.positions) {
      // Reserve the round-trip fee once. Retain fractional realized cents
      // until combining with a position's outstanding exposure.
      p.pnl = Math.floor(p.realizedGross + gross(p, p.price, p.remaining)) - p.fee;
      s.pnl += p.pnl;
    }
    s.equity = s.config.balance + s.pnl;
    s.room = s.equity - s.floor;
    if (!s.verified) return;
    s.peak = Math.max(s.peak, s.pnl);
    if (!s.breached && s.room <= 0) {
      s.breached = true;
      log(s, 'breach', 'Equity reached the loss floor. A later recovery cannot undo a breach.');
    }
  }

  function create(input) {
    const config = configOf(input);
    const positions = config.positions.map(p => ({...p, price: p.entry, high: p.entry,
      remaining: 1, realizedGross: 0, exit: null, stop: p.initialStop, scaled: false, fresh: false}));
    const s = {config, positions, seq: 0, events: [], status: 'open', verified: false,
      floor: Math.max(config.dayFloor, config.totalFloor), peak: 0, breached: false, reason: null};
    log(s, 'open', positions.length + (positions.length === 1 ? ' paper position' : ' paper positions') +
      ' open. Round-trip fees reserved.');
    mark(s);
    return finish(s);
  }

  function priceOf(q, p, slippage) {
    const bid = own(q, 'bid'), ask = own(q, 'ask');
    if (!int(own(q, 'ageMs'), 0, 3000) || !int(bid, 1, MAX_PRICE) || !int(ask, bid, MAX_PRICE)) return null;
    const price = p.side === 'long' ? bid : ask;
    return int(price - dir(p) * slippage, 1, MAX_PRICE) ? price : null;
  }

  function fill(s, p, size, slip) {
    const price = p.price - dir(p) * slip;
    p.realizedGross += gross(p, price, size);
    p.remaining -= size;
    if (p.remaining) {
      p.scaled = true;
      log(s, 'scale', p.symbol + ' reduced by ' + (100 * size) + '% at ' + price + '.', p);
    } else {
      p.exit = price;
      log(s, 'fill', p.symbol + ' closed at ' + price + '.', p);
    }
  }

  function closeBook(s, slip) {
    const rules = s.config.rules;
    if (rules.protect && s.room <= rules.buffer) {
      s.reason = 'limit';
      log(s, 'limit', 'Equity entered the ' + (s.config.dayFloor >= s.config.totalFloor ?
        'daily' : 'overall') + ' loss buffer. Closing all remaining exposure.');
    } else if (rules.profit && s.peak >= rules.profitAt && s.peak - s.pnl >= rules.giveback) {
      s.reason = 'profit';
      log(s, 'profit', 'Net P&L fell from its peak by the selected amount. Closing all remaining exposure.');
    } else {
      return false;
    }
    for (const p of s.positions) if (p.remaining) fill(s, p, p.remaining, slip);
    mark(s);
    s.status = 'closed';
    return true;
  }

  function tighten(s, p) {
    const r = s.config.rules, sign = dir(p);
    const best = (p.high - p.entry) * sign;
    const options = [];
    if (r.breakeven && best >= r.beAt) options.push(['breakeven', p.entry + sign * r.lock]);
    if (r.trail && best >= r.activation) options.push(['trail', p.high - sign * r.distance]);
    // One accepted adjustment per tick. An offset at the executable price
    // would trigger immediately, so wait until it is strictly behind price.
    let kind, next = p.stop;
    for (const [rule, price] of options) {
      if ((price - next) * sign > 0 && (p.price - price) * sign > 0) {
        next = price;
        kind = rule;
      }
    }
    if (!kind) return;
    p.stop = next;
    log(s, kind, p.symbol + ' stop tightened to ' + next +
      (kind === 'trail' ? ' from its best price.' : ' relative to entry, before fees and slippage.'), p);
  }

  function step(previous, tick) {
    check(own(tick, 'accountId') === previous.config.accountId, 'account mismatch');
    const seq = own(tick, 'seq');
    check(int(seq, 1, Number.MAX_SAFE_INTEGER), 'sequence');
    if (seq <= previous.seq || previous.status === 'closed') return previous;
    check(seq === previous.seq + 1, 'sequence gap');
    const slip = Object.hasOwn(tick, 'slippage') ? tick.slippage : 0;
    check(int(slip, 0, MAX_PRICE), 'slippage');
    // A service may have rehydrated a snapshot and restricted its scopes.
    // Snapshot the new rules without freezing objects held by that caller.
    const config = Object.isFrozen(previous.config) ? previous.config : configOf(previous.config);
    const events = previous.events.map(e => Object.isFrozen(e) ? e : Object.freeze({...e}));
    const s = {...previous, config, seq, events, positions: previous.positions.map(p => ({...p}))};
    const r = s.config.rules;
    let complete = true;
    for (const p of s.positions) {
      if (!p.remaining) continue;
      const q = own(own(tick, 'quotes'), p.id);
      const price = priceOf(q, p, slip);
      p.fresh = price !== null;
      if (p.fresh) p.price = price;
      else complete = false;
    }
    s.verified = complete && yes(tick, 'verified');

    // Existing stops belong to the paper venue and remain active even
    // when another leg's quote is stale or the subscriber has revoked access.
    for (const p of s.positions) {
      if (p.remaining && p.fresh && (p.price - p.stop) * dir(p) <= 0) {
        log(s, 'stop', p.symbol + ' reached its accepted stop at ' + p.stop + '.', p);
        fill(s, p, p.remaining, slip);
      }
    }
    mark(s);
    if (s.positions.every(p => !p.remaining)) {
      s.status = 'closed';
      s.reason = 'stop';
      return finish(s);
    }
    if (!s.verified || !yes(tick, 'armed') || !yes(tick, 'pro') || !yes(tick, 'consent') ||
        !switches.some(k => r[k])) {
      s.status = complete ? 'paused' : 'stale';
      if (previous.status !== s.status || previous.verified !== s.verified) {
        log(s, s.status, !complete ? 'Quotes incomplete. Some values are stale. Automation paused.' :
          !s.verified ? 'Rules unverified. Automation paused.' : 'Monitoring only. Accepted stops remain active.');
      }
      return finish(s);
    }

    s.status = 'open';
    if (['paused', 'stale'].includes(previous.status)) log(s, 'resumed', 'Paper rules resumed.');
    if (closeBook(s, slip)) return finish(s);
    for (const p of s.positions) {
      if (!p.remaining) continue;
      const sign = dir(p);
      if ((p.price - p.high) * sign > 0) p.high = p.price;
      if (r.scale && !p.scaled && (p.price - p.entry) * sign >= r.scaleAt) {
        fill(s, p, r.scalePct / 100, slip);
        // The friction of a partial fill can itself cross an account threshold.
        mark(s);
        if (closeBook(s, slip)) return finish(s);
      }
    }
    for (const p of s.positions) if (p.remaining) tighten(s, p);
    return finish(s);
  }

  const api = Object.freeze({create, step});
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.GuardianBook = api;
})(globalThis);

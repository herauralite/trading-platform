/* TaliTrade Motion System runtime (window.TaliMotion). See docs/motion/MOTION_SYSTEM.md.
 *
 * - Keeps <html data-motion="full|reduced"> and the custom-cursor class in step with the user's settings,
 *   including changes made while the page is open; switching to reduced motion cancels what is running.
 * - Marks hidden tabs (<html class="tm-hidden">) so CSS can pause animations.
 * - play()/cancel(): Web Animations with one live animation per key, so a newer state always replaces an
 *   older one (rapid account switching never leaves a stale animation running). No-ops under reduced motion.
 * - meters(): moves the dashboard's progress graphics only when the same account's figure really changed
 *   and the reading is current. Never on a first view, an account switch, an unchanged poll, a stale or
 *   error state, a hidden tab or reduced motion. The markup always holds the true end state, so the bar is
 *   correct with motion off, with scripts off and for assistive technology. Numbers are never animated.
 * - accountSwap(): cancels per-account motion and empties hidden legacy meters, so the next account's first
 *   reading never slides from the previous account's position.
 * - Draws the analytics equity line in when its data changes (never on an identical redraw).
 */
(function (global) {
  'use strict';
  var doc = global.document;
  if (!doc) return;
  var root = doc.documentElement;

  var TOKENS = Object.freeze({
    press: 120, nav: 180, menu: 220, sheet: 300, page: 240, progressMin: 300, progressMax: 500, celebrate: 900, stagger: 40,
    easeOut: 'cubic-bezier(.2,.7,.25,1)', easeInOut: 'cubic-bezier(.45,0,.25,1)', easeExit: 'cubic-bezier(.4,0,1,1)',
    guardian: 'cubic-bezier(.2,.7,.25,1)', discipline: 'cubic-bezier(.3,1.25,.5,1)', intelligence: 'cubic-bezier(.65,0,.35,1)'
  });

  function media(q) { try { return global.matchMedia ? global.matchMedia(q) : null; } catch { return null; } }
  var reducedMq = media('(prefers-reduced-motion: reduce)');
  var fineMq = media('(hover: hover) and (pointer: fine)');
  var forcedMq = media('(forced-colors: active)');
  function matches(mq) { return !!(mq && mq.matches); }
  function reduced() { return matches(reducedMq); }

  // ── one live animation per key ──
  var running = new Map();
  function cancel(key) {
    var a = running.get(key);
    if (!a) return;
    running.delete(key);
    try { a.cancel(); } catch { /* already finished */ }
  }
  function cancelAll(prefix) {
    Array.from(running.keys()).forEach(function (k) { if (!prefix || k.indexOf(prefix) === 0) cancel(k); });
  }
  function play(key, el, keyframes, options) {
    cancel(key);
    if (!el || typeof el.animate !== 'function' || reduced() || doc.hidden) return null;
    var a;
    try { a = el.animate(keyframes, options); } catch { return null; }
    running.set(key, a);
    var done = function () { if (running.get(key) === a) running.delete(key); };
    a.onfinish = done; a.oncancel = done;
    return a;
  }
  // Staggered entrance for a group that appears together (opacity/transform only).
  function enter(els, opts) {
    opts = opts || {};
    var list = Array.prototype.slice.call(els && els.length != null ? els : [els]).filter(Boolean);
    return list.map(function (el, i) {
      return play((opts.key || 'enter') + ':' + i, el, [{ opacity: 0, transform: 'translateY(' + (opts.distance || 6) + 'px)' }, { opacity: 1, transform: 'none' }],
        { duration: opts.duration || TOKENS.page, delay: i * (opts.stagger == null ? TOKENS.stagger : opts.stagger), easing: opts.easing || TOKENS.easeOut, fill: 'backwards' });
    });
  }
  // 300 ms for a small move, up to 500 ms for a full-width one.
  function progressDuration(fraction) {
    var f = Math.min(1, Math.abs(Number(fraction) || 0));
    return Math.round(TOKENS.progressMin + (TOKENS.progressMax - TOKENS.progressMin) * f);
  }

  // ── settings ──
  function sync() {
    var r = reduced();
    root.setAttribute('data-motion', r ? 'reduced' : 'full');
    root.classList.toggle('tm-cursor', matches(fineMq) && !r && !matches(forcedMq));
    if (r) cancelAll();
  }
  function listen(mq) {
    if (!mq) return;
    if (mq.addEventListener) mq.addEventListener('change', sync);
    else if (mq.addListener) mq.addListener(sync);
  }
  [reducedMq, fineMq, forcedMq].forEach(listen);
  function onVisibility() { root.classList.toggle('tm-hidden', !!doc.hidden); if (doc.hidden) cancelAll(); }
  doc.addEventListener('visibilitychange', onVisibility);
  sync(); onVisibility();

  // ── Guardian meters ──
  var meterMemory = new WeakMap();   // container -> { scope, values: [width %], anims: [{from,to,anim}] }
  function widthOf(el) { var w = parseFloat(el.style.width); return isFinite(w) ? Math.max(0, Math.min(100, w)) : null; }
  function visibleValue(rec) {
    if (!rec || !rec.anim || rec.anim.playState !== 'running') return null;
    try { var p = rec.anim.effect.getComputedTiming().progress; return p == null ? null : rec.from + (rec.to - rec.from) * p; } catch { return null; }
  }
  function meters(container, opts) {
    if (!container) return 0;
    opts = opts || {};
    var scope = String(opts.scope == null ? '' : opts.scope);
    var bars = Array.prototype.slice.call(container.querySelectorAll(opts.selector || '.meter-bar>span'));
    var values = bars.map(widthOf);
    var mem = meterMemory.get(container);
    var prev = mem && mem.scope === scope ? mem.values.map(function (v, i) { var live = visibleValue(mem.anims[i]); return live == null ? v : live; }) : null;
    if (mem) mem.anims.forEach(function (rec, i) { if (rec) cancel('meter:' + mem.key + ':' + i); });
    var key = mem && mem.key || String(Math.random()).slice(2, 10);
    var rec = { scope: scope, key: key, values: values, anims: [] };
    meterMemory.set(container, rec);
    if (!prev || opts.fresh === false || reduced() || doc.hidden) return 0;
    var moved = 0;
    bars.forEach(function (bar, i) {
      var from = prev[i], to = values[i];
      if (from == null || to == null || Math.abs(to - from) < 0.05) return;
      var anim = play('meter:' + key + ':' + i, bar, [{ width: from + '%' }, { width: to + '%' }],
        { duration: progressDuration((to - from) / 100), easing: TOKENS.guardian });
      if (anim) { rec.anims[i] = { from: from, to: to, anim: anim }; moved++; }
    });
    return moved;
  }

  // ── account switching ──
  function accountSwap(opts) {
    opts = opts || {};
    cancelAll('meter:'); cancelAll('equity');
    // Legacy meters sit in panels that are hidden until the new account's data arrives. Empty them now, with
    // no transition, so that data fills them from zero rather than from the previous account's figure.
    var legacy = doc.querySelectorAll(opts.legacyBars || '#realRisk .bar-fill,#payoutHero .bar-fill,#ppBar');
    Array.prototype.forEach.call(legacy, function (b) { b.style.setProperty('transition', 'none', 'important'); b.style.width = '0%'; });
    if (legacy.length) {
      void root.offsetWidth;
      Array.prototype.forEach.call(legacy, function (b) { b.style.removeProperty('transition'); });
    }
    // The header is the one place that names the account: let its new name arrive visibly.
    var id = doc.querySelector(opts.identity || '#btnAccounts .tb-info');
    play('account-identity', id, [{ opacity: 0, transform: 'translateY(4px)' }, { opacity: 1, transform: 'none' }],
      { duration: TOKENS.nav, easing: TOKENS.easeOut });
  }

  // ── analytics equity line ──
  function drawEquity(path, fill) {
    if (path.closest && path.closest('.page:not(.active)')) return;
    play('equity', path, [{ strokeDasharray: '1 1', strokeDashoffset: 1 }, { strokeDasharray: '1 1', strokeDashoffset: 0 }],
      { duration: 520, easing: TOKENS.intelligence });
    if (fill) play('equity-fill', fill, [{ opacity: 0 }, { opacity: 0.3 }], { duration: 360, delay: 160, easing: TOKENS.easeOut, fill: 'backwards' });
  }
  function watchEquity() {
    var path = doc.getElementById('equityPath');
    if (!path || !global.MutationObserver) return;
    if (!path.hasAttribute('pathLength')) path.setAttribute('pathLength', '1');
    new global.MutationObserver(function (records) {
      var now = path.getAttribute('d');
      if (records.some(function (r) { return r.oldValue !== now; })) drawEquity(path, doc.getElementById('equityFill'));
    }).observe(path, { attributes: true, attributeFilter: ['d'], attributeOldValue: true });
  }
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', watchEquity); else watchEquity();

  global.TaliMotion = Object.freeze({
    tokens: TOKENS, reduced: reduced, play: play, cancel: cancel, cancelAll: cancelAll, enter: enter,
    progressDuration: progressDuration, meters: meters, accountSwap: accountSwap, cursorEnabled: function () { return root.classList.contains('tm-cursor'); }
  });
})(typeof window !== 'undefined' ? window : globalThis);

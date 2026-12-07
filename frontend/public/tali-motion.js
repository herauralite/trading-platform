/* TaliTrade Motion System runtime (window.TaliMotion). See docs/motion/MOTION_SYSTEM.md.
 *
 * - Keeps <html data-motion="full|reduced"> and the custom-cursor class in step with the user's settings,
 *   including changes made while the page is open; switching to reduced motion cancels what is running.
 * - Marks hidden tabs (<html class="tm-hidden">) so CSS can pause animations.
 * - play()/cancel(): Web Animations with one live animation per key, so a newer state always replaces an
 *   older one (rapid account switching never leaves a stale animation running). No-ops under reduced motion.
 * - progress()/meters(): a progress graphic (bar width) moves only between two CONFIRMED, CURRENT readings
 *   of the SAME rule on the SAME account, while its status stays the same. Everything else is drawn at once:
 *   a first view, an account switch (A -> B -> A included), a changed target or limit, an estimate, a
 *   balance comparison, a stale/error/"last figures" state, recovery after any of those, a critical or breach
 *   reading, any status change, a hidden tab and reduced motion. Bars are matched by their meter id, never by
 *   position. The markup always holds the true end state; numbers are never animated.
 * - accountSwap(): forgets every per-account reading, cancels per-account motion and empties hidden legacy
 *   meters, so nothing carries over from the previous account.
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
    var cursor = matches(fineMq) && !r && !matches(forcedMq);
    root.classList.toggle('tm-cursor', cursor);
    if (!cursor) root.classList.remove('tm-cursor-live');   // the native cursor returns at once, before any pointer move
    if (r) cancelAll();
    try { doc.dispatchEvent(new CustomEvent('tali-motion-settings', { detail: { reduced: r, cursor: cursor } })); } catch { /* old engines */ }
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

  // ── Guardian progress graphics ──
  // Memory belongs to one account at a time. A reading is remembered only when it is confirmed and current;
  // anything else forgets it, so the next confirmed reading is treated as a first view (drawn, not moved).
  var progressScope = null;
  var progressMemory = new Map();   // key -> { value, rule, tone, from, to, anim }
  function clamp(v) { v = Number(v); return isFinite(v) ? Math.max(0, Math.min(100, v)) : null; }
  function widthOf(el) { return clamp(parseFloat(el && el.style.width)); }
  function forgetKey(key) { cancel('progress:' + key); progressMemory.delete(key); }
  function forget(prefix) {
    Array.from(progressMemory.keys()).forEach(function (k) { if (!prefix || k.indexOf(prefix) === 0) forgetKey(k); });
  }
  function shownValue(rec) {
    if (!rec) return null;
    if (rec.anim && rec.anim.playState === 'running') {
      try { var p = rec.anim.effect.getComputedTiming().progress; if (p != null) return rec.from + (rec.to - rec.from) * p; } catch { /* finished */ }
    }
    return rec.value;
  }
  // o: { scope, key, value (0-100, the width already written to el), rule, confirmed, critical, status, tone }
  // status is the semantic status (e.g. Caution / Warning, which share a colour); tone is the colour class.
  function progress(el, o) {
    o = o || {};
    var scope = String(o.scope == null ? '' : o.scope);
    if (scope !== progressScope) { forget(); progressScope = scope; }
    var key = String(o.key), to = o.value == null ? widthOf(el) : clamp(o.value);
    var rule = String(o.rule == null ? '' : o.rule), tone = String(o.tone == null ? '' : o.tone), status = String(o.status == null ? '' : o.status);
    var prev = progressMemory.get(key), from = shownValue(prev);
    cancel('progress:' + key);
    if (!el || to == null || !o.confirmed) { progressMemory.delete(key); return false; }
    var rec = { value: to, rule: rule, tone: tone, status: status };
    progressMemory.set(key, rec);
    if (!prev || from == null || prev.rule !== rule || prev.tone !== tone || prev.status !== status || o.critical || Math.abs(to - from) < 0.05) return false;
    var anim = play('progress:' + key, el, [{ width: from + '%' }, { width: to + '%' }], { duration: progressDuration((to - from) / 100), easing: TOKENS.guardian });
    if (anim) { rec.from = from; rec.to = to; rec.anim = anim; }
    return !!anim;
  }
  // Match-Trader challenge meters: call after re-rendering, with the view's meters. Each bar is found by its
  // data-meter-id; m.motion = { rule, status, confirmed, critical } comes from the meter model.
  function meters(container, o) {
    o = o || {};
    if (!container) return 0;
    var moved = 0, seen = {};
    (o.meters || []).forEach(function (m) {
      if (!m || !m.id) return;
      var key = 'meter:' + m.id, bar = container.querySelector('[data-meter-id="' + String(m.id).replace(/"/g, '') + '"]');
      seen[key] = true;
      if (!bar) { forgetKey(key); return; }
      var mo = m.motion || {};
      if (progress(bar, { scope: o.scope, key: key, rule: mo.rule, tone: m.tone, status: mo.status, critical: !!mo.critical,
        confirmed: o.fresh !== false && mo.confirmed === true })) moved++;
    });
    if (String(o.scope == null ? '' : o.scope) === progressScope)
      Array.from(progressMemory.keys()).forEach(function (k) { if (k.indexOf('meter:') === 0 && !seen[k]) forgetKey(k); });
    return moved;
  }

  // ── account switching ──
  function accountSwap(opts) {
    opts = opts || {};
    forget(); progressScope = null;
    cancelAll('equity');
    // Legacy meters sit in panels hidden until the new account's data arrives: empty them now, so the previous
    // account's position is never on screen under the new account's name.
    Array.prototype.forEach.call(doc.querySelectorAll(opts.legacyBars || '#realRisk .bar-fill,#payoutHero .bar-fill,#ppBar'),
      function (b) { b.style.width = '0%'; });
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
    progressDuration: progressDuration, progress: progress, meters: meters, forget: forget, accountSwap: accountSwap, cursorEnabled: function () { return root.classList.contains('tm-cursor'); }
  });
})(typeof window !== 'undefined' ? window : globalThis);

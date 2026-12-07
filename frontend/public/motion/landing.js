/* Landing motion: the approved hybrid. No dependency on the app's Motion System.
 *
 *   Hero (Cinematic): a coordinated entrance (the copy steps in, the Earth's stage scales in, a light layer
 *   fades up), one sweep across the blue headline word, pointer depth on a fine pointer, and scroll depth for the
 *   sections below (CSS, only where scroll-driven animations exist).
 *   How it works (Connected Ecosystem): when the figure first scrolls into view, the illustrative Match-Trader
 *   account cards arrive, their paths draw, the workspace is revealed, and data flows along the paths for two passes,
 *   then stops. Nothing loops at rest.
 *
 * The Earth's own loop lives in landing.html. It renders only while on screen, in a visible tab and with motion
 * allowed; otherwise it holds a still frame.
 * Never: animate a figure between values, imply a platform or capability TaliTrade does not have, move anything under
 * reduced motion, or run before landing.css has applied (so a failed stylesheet cannot leave a stray element).
 *
 * Reduced motion is honoured when it is switched on mid-way too: every running animation is cancelled (each element
 * returns to its final, static style), the data flow stops for good, a pending pointer frame is dropped and the
 * pointer depth returns to rest. Turning reduced motion off again does not replay what was cut short; it only lets
 * what has not happened yet (the figure's first appearance, pointer depth) run.
 */
(function () {
  'use strict';
  var doc = document, root = doc.documentElement;
  if (!root.animate || getComputedStyle(root).getPropertyValue('--tl-ready').trim() !== '1') return;
  var mq = window.matchMedia ? matchMedia('(prefers-reduced-motion: reduce)') : { matches: false };
  var fine = window.matchMedia ? matchMedia('(hover: hover) and (pointer: fine)') : { matches: false };
  var EASE = 'cubic-bezier(.2,.8,.2,1)', SLOW = 'cubic-bezier(.16,1,.3,1)';
  function still() { return mq.matches || doc.hidden; }
  // An SVG group placed with a transform attribute: a CSS transform would replace it, so keyframes include it.
  function at(g) { var m = /translate\(\s*([-\d.]+)[ ,]+([-\d.]+)\s*\)/.exec(g.getAttribute('transform') || ''); return m ? 'translate(' + m[1] + 'px,' + m[2] + 'px)' : ''; }
  var live = [];   // running WAAPI animations, so a change to reduced motion can cancel them
  function play(node, frames, opts) {
    if (!node || still()) return null;
    var o = { easing: EASE, fill: 'backwards' }; for (var k in opts) o[k] = opts[k];
    var a = node.animate(frames, o);
    live.push(a);
    var drop = function () { var i = live.indexOf(a); if (i >= 0) live.splice(i, 1); };
    a.finished.then(drop, drop);
    return a;
  }
  var onReduce = [];   // what each part does when reduced motion is switched on
  function reduceNow() {
    live.slice().forEach(function (a) { try { a.cancel(); } catch (e) { /* already gone */ } });
    live.length = 0;
    onReduce.forEach(function (f) { f(); });
  }
  if (mq.addEventListener) mq.addEventListener('change', function () { if (mq.matches) reduceNow(); });
  else if (mq.addListener) mq.addListener(function () { if (mq.matches) reduceNow(); });

  // ── Hero ──
  var hero = doc.querySelector('.hero'), copy = hero && hero.querySelector('.hero-copy'), stage = hero && hero.querySelector('.candle-stage');
  if (hero && copy && stage) {
    hero.classList.add('tl-on');
    root.classList.add('tl-depth');
    var light = doc.createElement('div'); light.className = 'tl-light'; light.setAttribute('aria-hidden', 'true');
    hero.insertBefore(light, hero.firstChild);
    if (!still()) {
      Array.prototype.forEach.call(copy.children, function (c, i) {
        play(c, [{ opacity: 0, transform: 'translateY(22px)' }, { opacity: 1, transform: 'none' }], { duration: 640, delay: 80 + i * 90 });
      });
      play(stage, [{ opacity: 0, transform: 'scale(.95)' }, { opacity: 1, transform: 'none' }], { duration: 1200, easing: SLOW });
      play(light, [{ opacity: 0 }, { opacity: 1 }], { duration: 1500, delay: 250 });
      var word = copy.querySelector('h1 .blue');
      if (word) sweepOnce(word);
    }
    // Pointer depth: a mouse only, never under reduced motion; at most once per frame, only while it moves.
    var raf = 0, px = 0, py = 0;
    hero.addEventListener('pointermove', function (e) {
      if (mq.matches || !fine.matches || e.pointerType !== 'mouse') return;
      var r = hero.getBoundingClientRect(); px = (e.clientX - r.left) / r.width - 0.5; py = (e.clientY - r.top) / r.height - 0.5;
      if (!raf) raf = requestAnimationFrame(function () { raf = 0; hero.style.setProperty('--px', px.toFixed(3)); hero.style.setProperty('--py', py.toFixed(3)); });
    });
    var rest = function () { hero.style.setProperty('--px', '0'); hero.style.setProperty('--py', '0'); };
    hero.addEventListener('pointerleave', rest);
    onReduce.push(function () { if (raf) cancelAnimationFrame(raf); raf = 0; rest(); });
  }
  function sweepOnce(word) {
    word.classList.add('tl-sweep');
    var a = play(word, [{ backgroundPosition: '0% 0' }, { backgroundPosition: '100% 0' }], { duration: 1400, delay: 900, easing: 'ease-in-out', fill: 'none' });
    var done = function () { word.classList.remove('tl-sweep'); };
    onReduce.push(done);
    if (a) a.finished.then(done, done); else done();
  }

  // ── Connected Ecosystem ──
  var eco = doc.querySelector('.eco'), svg = eco && eco.querySelector('svg');
  if (eco && svg && window.IntersectionObserver) {
    var played = false, flowing = false, visible = false, stopFlow = null;
    var flow = function (on) {
      // SMIL packets: two passes, started once; paused while off screen, in a hidden tab or under reduced motion.
      if (!svg.pauseAnimations) return;
      if (on && visible && !doc.hidden && !mq.matches) svg.unpauseAnimations(); else svg.pauseAnimations();
    };
    // Reduced motion mid-flow: end every pass now (the packets disappear), and never resume.
    onReduce.push(function () { if (stopFlow) stopFlow(); else flow(false); });
    var start = function () {
      played = true;
      if (still()) return;   // reduced motion: the figure is already in its final state
      var cards = eco.querySelectorAll('.eco-src'), wires = eco.querySelectorAll('.eco-wire'), ws = eco.querySelector('.eco-ws'), rows = eco.querySelectorAll('.eco-row');
      Array.prototype.forEach.call(cards, function (g, i) { play(g, [{ opacity: 0, transform: 'translateX(-14px) ' + at(g) }, { opacity: 1, transform: 'translateX(0px) ' + at(g) }], { duration: 560, delay: i * 110 }); });
      Array.prototype.forEach.call(wires, function (p, i) { play(p, [{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { duration: 760, delay: 320 + i * 110 }); });
      var reveal = ws && play(ws, [{ opacity: 0, transform: at(ws) + ' scale(.96)' }, { opacity: 1, transform: at(ws) + ' scale(1)' }], { duration: 640, delay: 560 });
      Array.prototype.forEach.call(rows, function (r, i) { play(r, [{ opacity: 0 }, { opacity: 1 }], { duration: 360, delay: 820 + i * 80 }); });
      var go = function () {
        if (still()) return;
        flowing = true; eco.classList.add('tl-flowing');
        // The flow ends when every packet has finished its two passes, in the figure's own time: that time stands
        // still while the figure is off screen or the tab is hidden, so a pause never cuts a pass short.
        var anims = eco.querySelectorAll('.eco-packets animateMotion, .eco-packets animate'), left = anims.length;
        var stop = stopFlow = function () {
          if (!flowing) return;
          flowing = false; eco.classList.remove('tl-flowing');
          // Done for good. A pass ended early keeps its last sampled opacity when the timeline is paused in the same
          // task, so the packets are hidden by class, not left to SMIL.
          eco.classList.add('tl-done');
          Array.prototype.forEach.call(anims, function (m) { try { m.endElement(); } catch (e) { /* already ended */ } });
          flow(false);
        };
        Array.prototype.forEach.call(anims, function (m) {
          m.addEventListener('endEvent', function () { if (--left <= 0) stop(); });
          try { m.beginElementAt(Number(m.getAttribute('data-offset')) || 0); } catch (e) { left = 0; }
        });
        if (left <= 0) { stop(); return; }   // SMIL unavailable: the figure stays as it is, complete and still
        flow(true);
      };
      if (reveal) reveal.finished.then(go, function () {}); else go();
    };
    if (svg.pauseAnimations) svg.pauseAnimations();
    new IntersectionObserver(function (es) {
      visible = es[es.length - 1].isIntersecting;
      if (visible && !played) start();
      flow(flowing);
    }, { threshold: 0.35 }).observe(eco);
    doc.addEventListener('visibilitychange', function () { flow(flowing); });
  }
})();

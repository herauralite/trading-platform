/* Notification drawer motion (window.TaliNotificationMotion). It needs the Motion System runtime (tali-motion.js).
 * Without the runtime, every hook does nothing and the drawer behaves exactly as before.
 *
 * What it adds to the existing drawer:
 *   - one tab indicator, which slides between All, Risk alerts and News. It is red on Risk alerts, as now;
 *   - the tabs' pill shape, restored in a scoped way (see notifications.css);
 *   - a restrained entrance for news rows when the drawer opens or the tab changes;
 *   - acknowledgement. Rows that were unread when you looked keep their tint and dot briefly, then settle.
 *     The app still marks them read at once, as before;
 *   - drag to dismiss on touch. The drawer follows the finger and then closes or returns from where it is.
 *     The app's own 60 px rule still decides which.
 *
 * What it never does:
 *   - animate, fade, delay or reorder a risk alert of any severity. Alert rows are present and fully visible in
 *     the same frame as the list, on open, on a tab change and when one arrives while the drawer is open;
 *   - change ordering, read state, delivery, the backend contract or what assistive technology is told.
 *     The indicator and the acknowledgement dot are aria-hidden; aria-pressed on the tabs is the app's;
 *   - move anything under reduced motion or in a hidden tab. There the acknowledgement is one change after the
 *     same hold, and the indicator is placed at once.
 *
 * Hooks called by app.html (all guarded):
 *   acknowledge(keys)   before the app marks visible items read: keys = read keys that are unread now
 *   tapped(key)         before the app marks one tapped row read
 *   rendered(body)      at the end of renderDrawer()
 *   opened()            at the end of openDrawer()
 *   tabChanged()        after a tab click has re-rendered the list
 *   closed()            in closeDrawer()
 */
(function (global) {
  'use strict';
  var doc = global.document;
  if (!doc) return;
  var ACK_HOLD = 1200, ACK_FADE = 600, IND_MS = 300, ROW_MS = 240, ROW_STAGGER = 32, OPEN_DELAY = 120, MAX_STAGGERED = 6;

  function tm() { return global.TaliMotion || null; }
  function now() { return global.performance ? global.performance.now() : Date.now(); }
  function el(id) { return doc.getElementById(id); }
  function tabsEl() { var d = el('notif-drawer'); return d && d.querySelector('.drawer-tabs'); }
  function isAlertRow(row) { return (row.getAttribute('data-read-key') || '').indexOf('alert|') === 0; }

  // ── Tab indicator: one element, whose clip-path moves between the tabs (paint only, no layout) ──
  var shown = null;
  function indicator(tabs) {
    var ind = tabs.querySelector(':scope > .tmn-ind');
    if (!ind) {
      ind = doc.createElement('div');
      ind.className = 'tmn-ind';
      ind.setAttribute('aria-hidden', 'true');
      tabs.insertBefore(ind, tabs.firstChild);
    }
    return ind;
  }
  function geometry(tabs) {
    var all = tabs.querySelectorAll('.drawer-tab');
    if (!all.length) return null;
    var first = all[0], last = all[all.length - 1];
    var sel = tabs.querySelector('.drawer-tab.active, .drawer-tab.red-active') || first;
    var left = first.offsetLeft, width = last.offsetLeft + last.offsetWidth - left;
    if (!width) return null;   // the drawer is not laid out (display:none or a zero-size viewport)
    return { left: left, top: first.offsetTop, width: width, height: first.offsetHeight,
      l: sel.offsetLeft - left, r: left + width - (sel.offsetLeft + sel.offsetWidth), red: sel.classList.contains('red-active') };
  }
  function clip(g) { return 'inset(0px ' + g.r + 'px 0px ' + g.l + 'px round 100px)'; }
  function placeIndicator(animate) {
    var T = tm(), tabs = tabsEl();
    if (!T || !tabs) return;
    tabs.classList.add('tmn-on');
    var ind = indicator(tabs), g = geometry(tabs);
    if (!g) { ind.style.display = 'none'; shown = null; return; }
    ind.style.display = '';
    ind.style.left = g.left + 'px'; ind.style.top = g.top + 'px';
    ind.style.width = g.width + 'px'; ind.style.height = g.height + 'px';
    ind.style.clipPath = clip(g);
    ind.classList.toggle('tmn-red', g.red);
    if (animate && shown && (shown.l !== g.l || shown.r !== g.r)) {
      // The leading edge moves first and the trailing edge follows, so the indicator stretches toward the tab.
      var right = g.l > shown.l;
      var mid = 'inset(0px ' + (right ? g.r : shown.r) + 'px 0px ' + (right ? shown.l : g.l) + 'px round 100px)';
      T.play('notif:tab', ind, [{ clipPath: clip(shown) }, { clipPath: mid, offset: 0.45 }, { clipPath: clip(g) }], { duration: IND_MS, easing: T.tokens.easeOut });
    }
    shown = g;
  }

  // ── News-row entrance. Risk alerts are skipped: present at once, never faded or delayed ──
  function entrance(delay) {
    var T = tm(), body = el('drawerBody');
    if (!T || !body) return;
    var rows = Array.prototype.filter.call(body.querySelectorAll('.notif-item'), function (r) { return !isAlertRow(r); }).slice(0, MAX_STAGGERED);
    rows.forEach(function (row, i) {
      T.play('notif:row:' + i, row, [{ opacity: 0, transform: 'translateY(6px)' }, { opacity: 1, transform: 'none' }],
        { duration: ROW_MS, delay: delay + i * ROW_STAGGER, easing: T.tokens.easeOut, fill: 'backwards' });
    });
  }

  // ── Acknowledgement of what was unread when you looked ──
  var pending = {};   // read key -> time it was acknowledged (performance.now)
  function acknowledge(keys) {
    if (!tm() || !keys) return;
    var t = now();
    for (var i = 0; i < keys.length; i++) if (keys[i] && !(keys[i] in pending)) pending[keys[i]] = t;
  }
  function tapped(key) {
    if (!tm() || !key) return;
    pending[key] = now() - ACK_HOLD;   // a tap is acknowledgement enough: fade only
  }
  function applyAck(body) {
    var T = tm(), t = now();
    Array.prototype.forEach.call(body.querySelectorAll('.notif-item[data-read-key]'), function (row) {
      var key = row.getAttribute('data-read-key'), at = pending[key];
      if (at == null || row.classList.contains('unread') || row.classList.contains('tmn-ack')) return;
      var left = at + ACK_HOLD + ACK_FADE - t;
      if (left <= 0) { delete pending[key]; return; }
      row.classList.add('tmn-ack');
      var meta = row.querySelector('.notif-meta'), dot = doc.createElement('span');
      dot.className = 'tmn-ackdot';
      dot.setAttribute('aria-hidden', 'true');
      if (meta) meta.insertBefore(dot, meta.firstChild);
      var finished = false;
      var done = function () { if (finished) return; finished = true; row.classList.remove('tmn-ack'); if (dot.parentNode) dot.parentNode.removeChild(dot); delete pending[key]; };
      var timing = { duration: ACK_FADE, delay: Math.max(0, left - ACK_FADE), easing: T.tokens.easeInOut, fill: 'both' };
      var a = T.play('notif:ack:' + key, row, [{ backgroundColor: 'rgba(42,171,238,.07)' }, { backgroundColor: 'rgba(42,171,238,0)' }], timing);
      var b = a && T.play('notif:ackdot:' + key, dot, [{ opacity: 1, transform: 'scale(1)' }, { opacity: 0, transform: 'scale(.2)' }], timing);
      if (a && b) { b.finished.then(done, done); return; }
      // Reduced motion or a hidden tab: one change after the same time, without a fade.
      global.setTimeout(done, Math.max(0, left - ACK_FADE));
    });
  }

  function rendered(body) {
    if (!tm() || !body) return;
    applyAck(body);
  }
  function opened() {
    if (!tm()) return;
    placeIndicator(false);
    entrance(OPEN_DELAY);
  }
  function tabChanged() {
    if (!tm()) return;
    placeIndicator(true);
    entrance(0);
  }
  function closed() {
    pending = {};
  }

  // ── Drag to dismiss (touch). The app's own touchend still decides to close past 60 px ──
  function wireDrag() {
    var drawer = el('notif-drawer'), overlay = el('notif-overlay'), body = el('drawerBody');
    if (!drawer || !overlay) return;
    var y0 = null;
    drawer.addEventListener('touchstart', function (e) {
      var T = tm();
      var inList = body && body.contains(e.target);
      y0 = !T || T.reduced() || !drawer.classList.contains('open') || (inList && body.scrollTop > 0) ? null : e.touches[0].clientY;
    }, { passive: true });
    drawer.addEventListener('touchmove', function (e) {
      if (y0 == null) return;
      var dy = Math.max(0, e.touches[0].clientY - y0);
      drawer.classList.add('tmn-drag'); overlay.classList.add('tmn-drag');
      drawer.style.transform = 'translateY(' + dy + 'px)';
      overlay.style.opacity = String(Math.max(0, 1 - dy / Math.max(1, drawer.offsetHeight)));
    }, { passive: true });
    var release = function () {
      if (y0 == null) return;
      y0 = null;
      // Releasing the inline position lets the drawer's own transition carry it on, from where the finger left it,
      // to closed (if the app's touchend closed it in this same task) or back open.
      drawer.classList.remove('tmn-drag'); overlay.classList.remove('tmn-drag');
      drawer.style.transform = ''; overlay.style.opacity = '';
    };
    drawer.addEventListener('touchend', release, { passive: true });
    drawer.addEventListener('touchcancel', release, { passive: true });
  }
  wireDrag();

  global.TaliNotificationMotion = Object.freeze({ acknowledge: acknowledge, tapped: tapped, rendered: rendered, opened: opened, tabChanged: tabChanged, closed: closed });
})(typeof window !== 'undefined' ? window : globalThis);

/* Account sheet motion (window.TaliAccountSheetMotion). Needs the Motion System runtime (tali-motion.js);
 * without it, every hook does nothing and the sheet behaves exactly as before.
 *
 * What it adds to the existing sheet:
 *   - the rows enter with a short stagger when the sheet opens;
 *   - one selection ring for the list, which glides from the previous account's row to the chosen one;
 *   - the chosen row's check mark is drawn rather than swapped in.
 *   Press feedback on the rows comes from tali-motion.css.
 * What it never does:
 *   - delay or reorder the switch. switchAccount() runs first and in full (active account, header, data reset,
 *     requests), and the sheet starts closing in the same click, as before. The glide plays while it exits;
 *   - animate a number. Each row shows its own account's figure; nothing is tweened between accounts;
 *   - move anything under reduced motion or in a hidden tab. The ring is then placed at once.
 *
 * Hooks called by app.html (all guarded):
 *   opened()            after the sheet is shown
 *   render(body)        before renderAcctSheet() replaces the list; returns a function to call after it
 *   switching(id)       at the start of switchAccount(); returns a function to call after the switch, or null
 */
(function (global) {
  'use strict';
  var doc = global.document;
  if (!doc) return;
  var GLIDE = 280, SETTLE = 180, ROW_ENTER = 260, ROW_STAGGER = 38, MAX_STAGGERED = 8;
  var CHECK = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';

  function tm() { return global.TaliMotion || null; }
  function list() { return doc.getElementById('acctSheetBody'); }
  function sheetOpen() { var s = doc.getElementById('acct-sheet'); return !!(s && s.classList.contains('open')); }
  function activeRow(body) { return body.querySelector('.as-acct.active-acct'); }
  function rowFor(body, id) {
    var rows = body.querySelectorAll('.as-acct[data-acct]');
    for (var i = 0; i < rows.length; i++) if (rows[i].dataset.acct === String(id)) return rows[i];
    return null;
  }

  function ring(body) {
    var r = body.querySelector(':scope > .tms-ring');
    if (!r) {
      r = doc.createElement('div');
      r.className = 'tms-ring';
      r.setAttribute('aria-hidden', 'true');
      body.insertBefore(r, body.firstChild);
    }
    return r;
  }
  function box(row) { return { x: row.offsetLeft, y: row.offsetTop, w: row.offsetWidth, h: row.offsetHeight }; }
  // Puts the ring on a row (or on a box measured earlier) without motion. Returns the box, or null (no ring).
  function place(r, row, measured) {
    if (!row) { r.style.display = 'none'; return null; }
    var g = measured || box(row);
    r.style.display = '';
    r.style.width = g.w + 'px';
    r.style.height = g.h + 'px';
    r.style.transform = 'translate(' + g.x + 'px,' + g.y + 'px)';
    return g;
  }
  function enable(body) { body.classList.add('tms-on'); }

  function opened() {
    var T = tm(), body = list();
    if (!T || !body) return;
    enable(body);
    place(ring(body), activeRow(body));
    var rows = Array.prototype.slice.call(body.querySelectorAll('.as-acct, .as-add'), 0, MAX_STAGGERED);
    T.enter(rows, { key: 'acct-sheet:row', duration: ROW_ENTER, stagger: ROW_STAGGER, distance: 10 });
    T.play('acct-sheet:ring-in', ring(body), [{ opacity: 0 }, { opacity: 1 }], { duration: 200, delay: 120, easing: T.tokens.easeOut, fill: 'backwards' });
  }

  // A balance or status update can re-render the list while the ring is gliding: carry on from where it is.
  function render(body) {
    var T = tm();
    if (!T || !body) return null;
    var old = body.querySelector(':scope > .tms-ring');
    var midway = old && old.classList.contains('tms-gliding') && !T.reduced() ? global.getComputedStyle(old).transform : null;
    return function () {
      enable(body);
      var r = ring(body), g = place(r, activeRow(body));
      if (midway && midway !== 'none' && g) glide(r, [{ transform: midway }, { transform: 'translate(' + g.x + 'px,' + g.y + 'px)' }], SETTLE);
    };
  }

  function glide(r, frames, ms) {
    var T = tm();
    var a = T && T.play('acct-sheet:ring', r, frames, { duration: ms, easing: T.tokens.easeOut });
    if (!a) return;
    r.classList.add('tms-gliding');
    var done = function () { r.classList.remove('tms-gliding'); };
    a.finished.then(done, done);
  }

  function switching(id) {
    var T = tm(), body = list();
    if (!T || !body || !sheetOpen()) return null;
    var fromRow = activeRow(body), toRow = rowFor(body, id);
    if (!fromRow || !toRow || fromRow === toRow) return null;
    // Measure now, while the page's layout is still clean: after the switch the dashboard is rebuilt, and reading
    // geometry then would force a full synchronous layout inside the click.
    var from = box(fromRow), to = box(toRow);
    return function () { follow(body, id, from, to); };
  }

  // The switch has happened. Mirror the new selection in the closing sheet (classes, aria-current, the check
  // and the active colour of each row's own figure), then let the ring travel there.
  function follow(body, id, from, toBox) {
    var to = rowFor(body, id);
    if (!to) return;
    Array.prototype.forEach.call(body.querySelectorAll('.as-acct[data-acct]'), function (row) {
      var on = row === to;
      row.classList.toggle('active-acct', on);
      var b = row.querySelector('.as-acct-switch');
      if (b) { if (on) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current'); }
      var bal = row.querySelector('.as-acct-bal');
      if (bal) bal.style.color = on ? 'var(--green)' : 'var(--t2)';
      var c = row.querySelector('.as-check');
      if (!on && c) c.remove();
    });
    if (!to.querySelector('.as-check')) {
      var check = doc.createElement('div');
      check.className = 'as-check';
      check.innerHTML = CHECK;
      to.appendChild(check);
    }
    enable(body);
    var r = ring(body), g = place(r, to, toBox);
    if (!g) return;
    glide(r, [
      { transform: 'translate(' + g.x + 'px,' + from.y + 'px) scale(1,' + (from.h / g.h) + ')' },
      { transform: 'translate(' + g.x + 'px,' + g.y + 'px)' }
    ], GLIDE);
    var T = tm(), line = to.querySelector('.as-check polyline');
    if (line) T.play('acct-sheet:check', line, [{ strokeDashoffset: 24 }, { strokeDashoffset: 0 }], { duration: 220, delay: 110, easing: T.tokens.easeOut, fill: 'backwards' });
  }

  global.TaliAccountSheetMotion = Object.freeze({ opened: opened, render: render, switching: switching });
})(typeof window !== 'undefined' ? window : globalThis);

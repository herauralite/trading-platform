/* Connection journey rail (window.TaliConnectionJourney). It needs the Motion System runtime (tali-motion.js).
 * Without the runtime, report() does nothing and no rail is shown.
 *
 * Five stations follow a new Match-Trader connection:
 *   Verify → Connected → First sync → History → Setup
 * The rail sits inside the open add-account or setup sheet. Otherwise it is a compact strip on the dashboard.
 * It can be dismissed.
 *
 * It only reflects state that the app reports through report(kind, data), called from guarded hooks in the app's
 * own functions. It never calls the API, reads a response, decides an outcome or runs ahead of the app:
 *   flow         renderAddAccountFlow(): the Match-Trader path is waiting on the server, or shows the server's refusal
 *   flowClosed   closeAddAccountFlow()
 *   activated    the host's activateAccount(key). The connector calls it only after the server returned an active
 *                connection, so it confirms authentication
 *   sync         setManualSyncState(key, state): the app's own queued, running, completed, partial or failed state
 *   history      the account-setup module adopted a history-import status from the server
 *   historyError a request to start the import failed
 *   setupSheet   the setup sheet opened or closed
 *   setupStep    the setup sheet shows step i of n
 *   setupSaved   the setup PUT succeeded. The status is the server's
 *   session      the signed-in identity was applied ({user: id}) or removed ({user: null}): sign-in, same-tab
 *                replacement, sign-out or a rejected session
 *
 * Scope: one journey belongs to one session and one connection attempt.
 *   - An attempt is the add-account sheet's own flow-state object (the app makes a new one each time the sheet opens)
 *     at the moment its token is submitted. 'activated' is accepted only once that same object has finished loading
 *     without an error, so a late answer to an earlier, abandoned attempt can never complete the current one.
 *   - Opening the token step again (a second new connection, after Hide or not) starts a fresh journey; no reload.
 *   - Any change of signed-in identity, or signing out, clears the journey, every remembered sync state and the rail,
 *     so nothing about one user's account can appear in another session.
 *   - After that, sync, history and setup events count only for the attempt's own account key.
 *
 * Rules:
 *   - A refused verification stops the rail at Verify, in red. Nothing after it moves.
 *   - Connected is shown only after the app activates the new account. Sync follows the app's sync state.
 *   - History keeps the server's outcomes distinct: complete, limited, empty, interrupted, failed, plus not started.
 *   - Setup is optional. It shows done only when the server has a saved setup, never just because time passed
 *     or a step was skipped.
 *   - Nothing is announced. The app already announces the form's errors, the connection, the first snapshot and
 *     the import count, so the rail's status line is plain text: no live region, no duplicates.
 *   - Reduced motion, or a hidden tab: no spinners and no drawing. The same states appear at once.
 *   - Without connection-journey.css (it sets --tcj-ready) no rail is ever shown, so a failed stylesheet cannot leave
 *     an unstyled rail on the page.
 */
(function (global) {
  'use strict';
  var doc = global.document;
  if (!doc) return;
  var STATIONS = [['verify', 'Verify'], ['connect', 'Connected'], ['sync', 'First sync'], ['history', 'History'], ['setup', 'Setup']];
  var X = function (i) { return 60 + i * 120; };
  var HISTORY_SUB = { pending: 'not started', active: 'importing', done: 'complete', limited: 'limited', empty: 'no trades', interrupted: 'interrupted', failed: 'failed' };

  function tm() { return global.TaliMotion || null; }
  function fresh() {
    return { shown: false, dismissed: false, verify: 'idle', connect: 'idle', sync: 'idle', history: 'idle', setup: 'idle',
      key: null, name: '', trades: null, syncLabel: '', step: null, steps: null, setupOpen: false, attempt: 0, owner: null };
  }
  // ref: the add-account flow-state object of the current attempt (kept outside J so state() never exposes it).
  // owner: "<user>#<session epoch>" from the page (TaliSessionIdentity), so a same-user sign-in is a new session.
  // Read once at load too: the page may have reported its session before this script ran.
  function identity(s) { return !s || s.user == null || s.user === '' ? null : String(s.user) + '#' + (s.epoch == null ? '' : s.epoch); }
  var J = fresh(), ref = null, panel = null, last = {}, seenSync = {}, owner = identity(global.TaliSessionIdentity), seq = 0, styled = false;
  function restart(withRef) { J = fresh(); last = {}; ref = withRef || null; J.attempt = ++seq; J.owner = owner; }
  function stylesReady() {
    if (!styled) styled = getComputedStyle(doc.documentElement).getPropertyValue('--tcj-ready').trim() === '1';
    return styled;
  }

  function build() {
    panel = doc.createElement('section');
    panel.id = 'tcjJourney';
    panel.hidden = true;
    panel.setAttribute('role', 'group');
    panel.setAttribute('aria-labelledby', 'tcjTitle');
    var svg = '<svg class="tcj-rail" viewBox="0 0 600 88" aria-hidden="true" focusable="false">';
    for (var i = 1; i < STATIONS.length; i++) {
      var d = 'M' + (X(i - 1) + 16) + ' 30H' + (X(i) - 16);
      svg += '<path class="tcj-track" d="' + d + '"/><path class="tcj-fill" data-seg="' + (i - 1) + '" pathLength="1" d="' + d + '"/>';
    }
    STATIONS.forEach(function (s, i) {
      svg += '<g class="tcj-st is-idle" data-st="' + s[0] + '" transform="translate(' + X(i) + ' 30)">' +
        '<circle class="tcj-ring" r="14"/><circle class="tcj-prog" r="14" pathLength="1" transform="rotate(-90)"/>' +
        '<path class="tcj-spin" pathLength="1" d="M0 -14a14 14 0 0 1 14 14"/>' +
        '<path class="tcj-check" pathLength="1" d="M-6 0.5l4 4 8-9"/><path class="tcj-x" pathLength="1" d="M-5 -5l10 10m0 -10l-10 10"/>' +
        '<path class="tcj-dash" d="M-6 0h12"/>' +
        '<text class="tcj-label" y="34" text-anchor="middle">' + s[1] + '</text><text class="tcj-sub" y="49" text-anchor="middle"></text></g>';
    });
    svg += '</svg>';
    panel.innerHTML = '<div class="tcj-head"><span class="tcj-title" id="tcjTitle">Connecting your account</span>' +
      '<button type="button" class="tcj-hide">Hide<span class="tcj-sr"> connection progress</span></button></div>' + svg + '<p class="tcj-status"></p>';
    panel.querySelector('.tcj-hide').addEventListener('click', function () {
      // Hiding the rail moves focus out of it, to the sheet it sat in, or else the page's main heading.
      var host = panel.parentElement;
      J.dismissed = true; panel.hidden = true;
      var next = host && host.closest && host.closest('[role="dialog"]');
      var target = (next && next.querySelector('button, [href], input, select, textarea')) || doc.querySelector('main h1, h1');
      if (target && target.focus) { if (!target.hasAttribute('tabindex') && !/BUTTON|A|INPUT|SELECT|TEXTAREA/.test(target.tagName)) target.setAttribute('tabindex', '-1'); target.focus(); }
    });
    return panel;
  }
  function st(id) { return panel.querySelector('.tcj-st[data-st="' + id + '"]'); }

  // Docked above the form of an open sheet; otherwise a compact strip under the page header.
  function dock() {
    var setup = doc.querySelector('#setup-sheet.open'), add = doc.querySelector('#add-acct-sheet.open');
    var anchor = (setup && setup.querySelector('#setupMotion')) || (add && add.querySelector('#addAcctFlowBody'));
    if (anchor) {
      if (panel.nextElementSibling !== anchor) anchor.parentNode.insertBefore(panel, anchor);
      panel.classList.add('tcj-docked'); panel.classList.remove('tcj-strip');
    } else {
      if (panel.parentNode !== doc.body) doc.body.appendChild(panel);
      panel.classList.add('tcj-strip'); panel.classList.remove('tcj-docked');
    }
  }

  function accountName() { return J.name || 'your account'; }
  function statusText() {
    if (J.verify === 'failed') return 'Not connected. The reason is shown in the form.';
    if (J.verify === 'active') return 'Verifying your token with Match-Trader…';
    if (J.connect !== 'done') return 'Paste your read-only token to start.';
    var parts = ['Connected: ' + accountName() + '.'];
    if (J.sync === 'failed') parts.push('First sync failed.');
    else if (J.sync === 'done') parts.push(J.syncLabel === 'partial' ? 'First sync partly completed.' : 'First sync completed.');
    else if (J.sync === 'queued') parts.push('First sync queued.');
    else if (J.sync === 'active') parts.push('First sync running.');
    var h = {
      pending: 'History import not started.',
      active: J.trades != null ? 'Importing history: ' + J.trades + ' closed trades so far.' : 'Importing history.',
      done: 'History imported.',
      limited: 'History imported with limits.',
      empty: 'History checked: no closed trades found.',
      interrupted: 'History import interrupted. It continues on retry.',
      failed: 'History import failed.'
    }[J.history];
    if (h) parts.push(h);
    if (J.setup === 'done') parts.push('Setup saved.');
    else if (J.setup === 'active' && J.step) parts.push('Setup (optional): step ' + J.step + ' of ' + J.steps + '.');
    else parts.push('Setup is optional.');
    return parts.join(' ');
  }
  function subText(id, state) {
    if (id === 'sync') return state === 'queued' ? 'queued' : state === 'active' ? 'running' : state === 'failed' ? 'failed' : state === 'done' && J.syncLabel === 'partial' ? 'partial' : '';
    if (id === 'history') return state === 'active' && J.trades != null ? J.trades + ' trades' : HISTORY_SUB[state] || '';
    if (id === 'setup') return state === 'active' && J.step ? J.step + ' of ' + J.steps : state === 'done' ? 'saved' : J.connect === 'done' ? 'optional' : '';
    return '';
  }
  // Visual class for a station: 'done' is a completed requirement; outcomes that are final but not a full success
  // (limited, empty, interrupted) get their own look, so they are never shown as a plain check.
  function look(id, state) {
    if (id === 'history' && (state === 'limited' || state === 'empty' || state === 'interrupted')) return 'partial';
    if (id === 'history' && state === 'pending') return 'idle';
    return state;
  }

  function paint() {
    var T = tm();
    if (!T || !panel || !J.shown || J.dismissed || !stylesReady()) { if (panel) panel.hidden = true; return; }
    dock();
    panel.hidden = false;
    var still = T.reduced() || doc.hidden;
    STATIONS.forEach(function (s, i) {
      var id = s[0], state = J[id], cls = 'tcj-st is-' + look(id, state), g = st(id), was = last[id];
      if (g.getAttribute('class') !== cls) g.setAttribute('class', cls);
      var sub = g.querySelector('.tcj-sub'), text = subText(id, state);
      if (sub.textContent !== text) sub.textContent = text;
      var prog = g.querySelector('.tcj-prog'), dash = id === 'setup' && state === 'active' && J.steps ? ((J.step - 1) / J.steps) + ' 1' : '0 1';
      if (prog.style.strokeDasharray !== dash) prog.style.strokeDasharray = dash;
      if (state !== was && !still) {
        if (look(id, state) === 'done') T.play('journey:check:' + id, g.querySelector('.tcj-check'), [{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { duration: 320, delay: 80, easing: T.tokens.easeOut, fill: 'backwards' });
        if (state === 'failed') T.play('journey:x:' + id, g.querySelector('.tcj-x'), [{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { duration: 240, easing: T.tokens.easeOut, fill: 'backwards' });
      }
      last[id] = state;
      if (i > 0) {
        var seg = panel.querySelector('.tcj-fill[data-seg="' + (i - 1) + '"]'), prev = J[STATIONS[i - 1][0]];
        var on = state !== 'idle' && (prev === 'done' || look(STATIONS[i - 1][0], prev) === 'partial');
        var had = seg.classList.contains('on');
        seg.classList.toggle('on', on);
        if (on && !had && !still) T.play('journey:seg:' + i, seg, [{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { duration: 420, easing: T.tokens.easeOut });
      }
    });
    var p = panel.querySelector('.tcj-status'), t = statusText();
    if (p.textContent !== t) p.textContent = t;
    panel.classList.toggle('is-failed', J.verify === 'failed');
  }

  function adoptSync(s) {
    if (!s) return;
    var label = String(s.label || '');
    if (s.status === 'failed') J.sync = 'failed';
    else if (s.status === 'success') J.sync = 'done';
    else if (s.status === 'syncing') J.sync = label === 'queued' ? 'queued' : 'active';
    J.syncLabel = label;
  }
  function adoptHistory(body) {
    var s = body && body.state;
    if (typeof body.closed_trades === 'number') J.trades = body.closed_trades;
    J.history = s === 'not_requested' ? 'pending' : s === 'importing' ? 'active' : s === 'imported' ? 'done'
      : s === 'limited' ? 'limited' : s === 'empty' ? 'empty' : s === 'interrupted' ? 'interrupted' : s === 'unavailable' ? 'failed' : J.history;
  }

  function report(kind, data) {
    if (!tm()) return;
    if (!panel) build();
    data = data || {};
    switch (kind) {
      case 'session': {
        var who = identity(data);
        if (who === owner) return;
        owner = who;
        restart(null); seenSync = {};
        break;
      }
      case 'flow': {
        // Only a new Match-Trader connection, on its token step. A token replacement is not a new journey.
        if (data.path !== 'matchtraderApi' || data.step !== 2 || data.rotating) return;
        var same = !!data.ref && data.ref === ref;
        if (data.loading) {
          // A submit from another sheet opening, or a resubmit after a refusal, is a new attempt. The first submit
          // from the opening whose token step is showing continues that opening's journey.
          if (!same || J.verify === 'failed' || J.verify === 'done') restart(data.ref);
          J.shown = true; J.verify = 'active';
        } else if (!same) {
          // The token step of a new sheet opening: a fresh journey, whatever the previous one reached.
          restart(data.ref); J.shown = true;
        } else if (J.verify === 'active' && data.error) J.verify = 'failed';
        else if (J.verify === 'idle') J.shown = true;
        break;
      }
      case 'flowClosed':
        if (J.connect !== 'done') J.shown = false;   // nothing connected: nothing to follow on the dashboard
        break;
      case 'activated':
        // Only the answer to this attempt: its own flow state has finished loading, without an error, in this session.
        if (J.verify !== 'active' || !ref || ref.loading || ref.error || J.owner !== owner || !/^mtapi:/.test(String(data.key || ''))) return;
        if (data.ref != null && data.ref !== ref) return;   // the answer to another sheet opening's submit
        J.verify = 'done'; J.connect = 'done'; J.key = data.key; J.name = String(data.name || ''); J.shown = true;
        if (seenSync[data.key]) adoptSync(seenSync[data.key]);
        break;
      case 'sync':
        seenSync[data.key] = data.state;
        if (data.key !== J.key) return;
        adoptSync(data.state);
        break;
      case 'history':
        if (data.key !== J.key || !data.status) return;
        adoptHistory(data.status);
        break;
      case 'historyError':
        if (data.key !== J.key) return;
        J.history = 'failed';
        break;
      case 'setupSheet':
        J.setupOpen = !!data.open;
        break;
      case 'setupStep':
        if (data.key !== J.key || J.setup === 'done') return;
        if (data.steps) { J.setup = 'active'; J.step = data.step; J.steps = data.steps; }
        break;
      case 'setupSaved':
        if (data.key !== J.key) return;
        if (data.status === 'saved') J.setup = 'done';
        break;
      default: return;
    }
    paint();
  }

  global.TaliConnectionJourney = Object.freeze({ report: report, state: function () { return JSON.parse(JSON.stringify(J)); } });
})(typeof window !== 'undefined' ? window : globalThis);

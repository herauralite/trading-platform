// Prototype 3: connection journey. Isolated prototype; not loaded by the product.
//
// A small SVG rail (Verify → Connected → First sync → History → Setup) that follows a Match-Trader connection.
// It only ever OBSERVES the app; it never calls the API, never decides an outcome and never moves ahead of the app:
//   Verify      addAcctFlowState.loading (the app is waiting on the server), then .error (refused) or success
//   Connected   TaliMatchTrader.submitToken() settled with no error and the app activated the new mtapi: account
//   First sync  the app's own setManualSyncState() for that account: queued / running / completed / failed
//   History     the app's own snapshot reads: history.coverage_status (pending / in_progress / complete), and
//               the closed-trade count from the app's own history-import reads, when the app makes them
//   Setup       the setup sheet's own "i of n" step line, and a saved answer (the app's own PUT succeeding)
// A station turns done only when its source says so. A refused token stops the rail at Verify, in red, with the
// app's own message. Indeterminate spinners run only while the app is actually waiting, and stop with it.
// Reduced motion: no drawing, no spinners; the same states, shown at once, with the same text.
(function () {
  'use strict'
  const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches
  const STATIONS = [['verify', 'Verify'], ['connect', 'Connected'], ['sync', 'First sync'], ['history', 'History'], ['setup', 'Setup']]
  const X = (i) => 60 + i * 120
  const J = { shown: false, verify: 'idle', connect: 'idle', sync: 'idle', history: 'idle', setup: 'idle', key: null, error: '', syncText: '', trades: null, step: null, steps: null }
  window.__protoJourney = J   // read by check.mjs

  // ── panel ──
  const panel = document.createElement('section')
  panel.id = 'pjJourney'; panel.setAttribute('aria-label', 'Connection progress'); panel.hidden = true
  panel.innerHTML = `<div class="pj-head"><span class="pj-title">Connecting your account</span><button type="button" class="pj-hide" aria-label="Hide connection progress">Hide</button></div>
  <svg class="pj-rail" viewBox="0 0 600 88" aria-hidden="true">
    ${STATIONS.slice(1).map((_, i) => `<path class="pj-track" d="M${X(i) + 16} 30H${X(i + 1) - 16}"/><path class="pj-fill" data-seg="${i}" pathLength="1" d="M${X(i) + 16} 30H${X(i + 1) - 16}"/>`).join('')}
    ${STATIONS.map(([id, label], i) => `<g class="pj-st" data-st="${id}" transform="translate(${X(i)} 30)">
      <circle class="pj-ring" r="14"/><circle class="pj-prog" r="14" pathLength="1" transform="rotate(-90)"/>
      <path class="pj-spin" pathLength="1" d="M0 -14a14 14 0 0 1 14 14"/>
      <path class="pj-check" pathLength="1" d="M-6 0.5l4 4 8-9"/><path class="pj-x" pathLength="1" d="M-5 -5l10 10m0 -10l-10 10"/>
      <text class="pj-label" y="34" text-anchor="middle">${label}</text><text class="pj-sub" y="49" text-anchor="middle"></text></g>`).join('')}
  </svg>
  <p class="pj-status" role="status" aria-live="polite"></p>`
  document.body.appendChild(panel)
  panel.querySelector('.pj-hide').addEventListener('click', () => { panel.hidden = true; J.shown = false })
  const st = (id) => panel.querySelector(`.pj-st[data-st="${id}"]`)

  // Where the rail lives: inside the open connection sheet (under its header, so it never covers the app's own
  // dialog, and screen readers inside the modal hear it), otherwise as a strip under the page header.
  function dock() {
    const host = document.querySelector('#setup-sheet.open') || document.querySelector('#add-acct-sheet.open')
    const anchor = host && (host.id === 'setup-sheet' ? host.querySelector('#setupMotion') : host.querySelector('#addAcctFlowBody'))
    if (anchor) { if (panel.nextElementSibling !== anchor) anchor.before(panel); if (!panel.classList.contains('pj-docked')) panel.classList.add('pj-docked') }
    else if (panel.parentElement !== document.body) { document.body.appendChild(panel); panel.classList.remove('pj-docked') }
  }
  new MutationObserver((records) => { if (J.shown && !records.every((r) => panel.contains(r.target))) dock() }).observe(document.body, { attributes: true, attributeFilter: ['class'], subtree: true })

  function statusText() {
    if (J.verify === 'failed') return 'Not connected. The reason is shown in the form.'   // the form already announces the app's own message
    if (J.verify === 'active') return 'Verifying your token with Match-Trader…'
    if (J.verify === 'idle') return 'Paste your read-only token to start.'
    const a = typeof ACCOUNTS !== 'undefined' && ACCOUNTS[J.key], name = (a && (a.displayId || a.label)) || J.key   // eslint-disable-line no-undef -- app.html top-level let
    const parts = [`Connected: ${name}.`]
    if (J.sync === 'failed') parts.push('First sync failed. ' + J.syncText)
    else if (J.sync === 'done') parts.push('First sync completed.')
    else if (J.sync !== 'idle') parts.push(`First sync ${J.sync}.`)
    if (J.history === 'active') parts.push(J.trades != null ? `Importing history: ${J.trades} closed trades so far.` : 'Importing history.')
    else if (J.history === 'done') parts.push('History imported.')
    if (J.setup === 'active' && J.step) parts.push(`Setup: step ${J.step} of ${J.steps}.`)
    else if (J.setup === 'done') parts.push('Setup saved.')
    return parts.join(' ')
  }
  const last = {}
  function paint() {
    if (!J.shown) return
    dock()
    panel.hidden = false
    STATIONS.forEach(([id], i) => {
      const g = st(id), state = J[id], was = last[id]
      if (g.getAttribute('class') !== 'pj-st is-' + state) g.setAttribute('class', 'pj-st is-' + state)
      const sub = g.querySelector('.pj-sub')
      const text = id === 'sync' && state !== 'idle' && state !== 'done' ? state
        : id === 'history' && state === 'active' && J.trades != null ? J.trades + ' trades'
          : id === 'history' && state === 'pending' ? 'waiting'
            : id === 'setup' && state === 'active' && J.step ? `${J.step} of ${J.steps}` : ''
      if (sub.textContent !== text) sub.textContent = text
      const prog = g.querySelector('.pj-prog')
      const dash = id === 'setup' && state === 'active' && J.steps ? `${(J.step - 1) / J.steps} 1` : '0 1'
      if (prog.style.strokeDasharray !== dash) prog.style.strokeDasharray = dash
      if (state !== was && !reduced()) {
        if (state === 'done') g.querySelector('.pj-check').animate([{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { duration: 320, easing: 'ease-out', fill: 'backwards', delay: 80 })
        if (state === 'failed') g.querySelector('.pj-x').animate([{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { duration: 240, easing: 'ease-out', fill: 'backwards' })
      }
      last[id] = state
      if (i > 0) {
        const seg = panel.querySelector(`.pj-fill[data-seg="${i - 1}"]`), on = state !== 'idle' && J[STATIONS[i - 1][0]] === 'done'
        const prev = seg.classList.contains('on'); seg.classList.toggle('on', on)
        if (on && !prev && !reduced()) seg.animate([{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { duration: 420, easing: 'cubic-bezier(.2,.8,.2,1)' })
      }
    })
    const s = panel.querySelector('.pj-status'), t = statusText()
    if (s.textContent !== t) s.textContent = t
    if (panel.classList.contains('is-failed') !== (J.verify === 'failed')) panel.classList.toggle('is-failed')
  }

  // ── sources ──
  const origRender = window.renderAddAccountFlow
  window.renderAddAccountFlow = function () {
    const out = origRender.apply(this, arguments)
    const f = addAcctFlowState   // eslint-disable-line no-undef -- app.html global
    if (f.path === 'matchtraderApi' && f.step === 2 && J.verify !== 'done') {
      J.shown = true
      if (f.loading) { J.verify = 'active'; J.error = '' } else if (J.verify === 'active' && f.error) { J.verify = 'failed'; J.error = f.error }
      paint()
    }
    return out
  }
  const mt = window.TaliMatchTrader, origSubmit = mt.submitToken
  mt.submitToken = function () {
    const before = activeAcct   // eslint-disable-line no-undef
    return Promise.resolve(origSubmit.apply(this, arguments)).then((v) => {
      const f = addAcctFlowState, now = activeAcct   // eslint-disable-line no-undef
      if (!f.error && /^mtapi:/.test(now) && now !== before && ACCOUNTS[now]) {   // eslint-disable-line no-undef
        Object.assign(J, { shown: true, verify: 'done', connect: 'done', key: now })
        if (seen[now]) adoptSync(seen[now])   // the app may have set the first sync state before this promise settled
        paint()
      }
      return v
    })
  }
  const seen = {}   // latest sync state the app set, per account
  function adoptSync(next) {
    const l = String(next.label || '')
    J.sync = next.status === 'failed' ? 'failed' : l === 'completed' || l === 'partial' ? 'done' : l === 'running' ? 'running' : l === 'queued' ? 'queued' : J.sync
    J.syncText = next.message || ''
  }
  const origSync = window.setManualSyncState
  window.setManualSyncState = function (id, next) {
    const out = origSync.apply(this, arguments)
    if (next) seen[id] = next
    if (id === J.key && next) { adoptSync(next); paint() }
    return out
  }
  const origFetch = window.fetch
  window.fetch = function (input, init) {
    const p = origFetch.apply(this, arguments)
    const u = String(typeof input === 'string' ? input : input && input.url || '')
    const id = J.key && J.key.split(':')[1]
    if (!id) return p
    const snap = u.includes(`/connections/${id}/snapshot`), imp = u.includes(`/connections/${id}/history-import`)
    const save = u.includes(`/account-setup/connections/${id}`) && init && /PUT/i.test(init.method || '')
    if (snap || imp || save) p.then((r) => (r && r.ok ? r.clone().json() : null)).then((b) => {
      if (!b) return
      if (snap && b.history) { const c = b.history.coverage_status; J.history = c === 'pending' ? 'pending' : c === 'in_progress' ? 'active' : c ? 'done' : J.history }
      if (imp) {
        if (typeof b.closed_trades === 'number') J.trades = b.closed_trades
        // the app's own import states: importing/interrupted are running; imported, empty and limited are finished
        if (b.state === 'importing' || b.state === 'interrupted') J.history = 'active'
        else if (b.state === 'imported' || b.state === 'empty' || b.state === 'limited') J.history = 'done'
      }
      if (save && b.version >= 1) J.setup = 'done'
      paint()
    }).catch(() => {})
    return p
  }
  // Watches the setup sheet's own step line. Mutations inside this panel are ignored, and it repaints only when the
  // step actually changes (a repaint itself mutates the page).
  new MutationObserver((records) => {
    if (records.every((r) => panel.contains(r.target))) return
    const line = document.getElementById('setupStep'); const m = line && /(\d+) of (\d+)/.exec(line.textContent || '')
    if (J.key && m && J.setup !== 'done' && (J.setup !== 'active' || J.step !== +m[1] || J.steps !== +m[2])) { J.setup = 'active'; J.step = +m[1]; J.steps = +m[2]; paint() }
  }).observe(document.body, { childList: true, subtree: true, characterData: true })
})()

// Prototype 1: account sheet selection feedback. Isolated prototype; not loaded by the product.
//
// What it adds to the existing sheet (the sheet, its rows and switchAccount() are unchanged):
//   - rows enter with a short stagger when the sheet opens;
//   - one selection ring that glides from the previous account's row to the chosen one;
//   - the chosen row's check mark is drawn;
//   - press feedback on the row.
// What it never does:
//   - delay the switch: switchAccount() runs first and in full (active account, header, data reset, refetch);
//   - animate a number: balances are each account's own cached figure and are never tweened between accounts;
//   - move anything under prefers-reduced-motion (the sheet then behaves exactly as today).
// Variant (founder decision): ?exit=hold keeps the sheet on screen for 220 ms after the switch so the glide is
// seen; the default closes it at once, exactly as today, and the glide plays during the sheet's exit.
(function () {
  'use strict'
  const qs = new URLSearchParams(location.search)
  const HOLD_MS = qs.get('exit') === 'hold' ? 220 : 0
  const EASE = 'cubic-bezier(.2,.8,.2,1)'
  const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches
  const sheet = () => document.getElementById('acct-sheet')
  const list = () => document.getElementById('acctSheetBody')
  const isOpen = () => !!sheet() && sheet().classList.contains('open')
  // The prototype's own main-thread time, excluding the app functions it wraps (read by check.mjs).
  const cost = window.__protoCost = { ms: 0, max: 0 }
  const own = (t) => { const d = performance.now() - t; cost.ms += d; cost.max = Math.max(cost.max, d) }

  function ring() {
    let r = list().querySelector(':scope > .pa-ring')
    if (!r) { r = document.createElement('div'); r.className = 'pa-ring'; r.setAttribute('aria-hidden', 'true'); list().prepend(r) }
    return r
  }
  function place(r, row) {
    if (!row) { r.style.display = 'none'; return null }
    const g = { x: row.offsetLeft, y: row.offsetTop, w: row.offsetWidth, h: row.offsetHeight }
    Object.assign(r.style, { display: '', width: g.w + 'px', height: g.h + 'px', transform: `translate(${g.x}px,${g.y}px)` })
    return g
  }
  const activeRow = () => list().querySelector('.as-acct.active-acct')
  function glide(r, frames, ms) {
    r.classList.add('pa-gliding')
    r.animate(frames, { duration: ms, easing: EASE }).finished.catch(() => {}).then(() => r.classList.remove('pa-gliding'))
  }

  // ── open: stagger the rows in ──
  let entering = false
  const origOpen = window.openAcctSheet
  window.openAcctSheet = function () { entering = true; try { return origOpen.apply(this, arguments) } finally { entering = false } }

  const origRender = window.renderAcctSheet
  window.renderAcctSheet = function () {
    // A balance or status update re-renders the list mid-glide; the glide carries on from where the ring is.
    let t = performance.now()
    const old = list() && list().querySelector(':scope > .pa-ring.pa-gliding')
    const midway = old && !reduced() ? getComputedStyle(old).transform : null
    own(t)
    const out = origRender.apply(this, arguments)
    t = performance.now()
    list().classList.add('pa-on')
    const r0 = ring(), g0 = place(r0, activeRow())
    if (midway && midway !== 'none' && g0) glide(r0, [{ transform: midway }, { transform: `translate(${g0.x}px,${g0.y}px)` }], 180)
    if (entering && !reduced()) {
      list().querySelectorAll('.as-acct').forEach((row, i) => row.animate(
        [{ opacity: 0, transform: 'translateY(10px)' }, { opacity: 1, transform: 'none' }],
        { duration: 260, delay: 60 + i * 38, easing: EASE, fill: 'backwards' }))
      const r = ring()
      r.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 200, delay: 140, fill: 'backwards' })
    }
    own(t)
    return out
  }

  // ── close: optionally held so the selection is seen ──
  let holdNext = false, holdTimer = 0
  const origClose = window.closeAcctSheet
  window.closeAcctSheet = function () {
    if (holdNext && HOLD_MS && !reduced()) {
      holdNext = false
      sheet().style.pointerEvents = 'none'   // no second tap while the selection settles
      // Timed by an (empty) animation rather than a timer, so it follows the page's animation clock.
      if (holdTimer) holdTimer.cancel()
      const h = holdTimer = sheet().animate([], { duration: HOLD_MS })
      h.finished.then(() => { if (holdTimer !== h) return; holdTimer = 0; sheet().style.pointerEvents = ''; origClose() }, () => {})
      return
    }
    holdNext = false; if (holdTimer) { holdTimer.cancel(); holdTimer = 0 } if (sheet()) sheet().style.pointerEvents = ''
    return origClose.apply(this, arguments)
  }

  // ── switch: the real switch first, then the visual follow-through ──
  const origSwitch = window.switchAccount
  window.switchAccount = function (id) {
    let t = performance.now()
    const wasOpen = isOpen()
    const fromRow = wasOpen ? activeRow() : null
    const from = fromRow ? { y: fromRow.offsetTop, h: fromRow.offsetHeight } : null
    const changing = wasOpen && id !== activeAcct   // eslint-disable-line no-undef -- app.html global
    holdNext = changing
    own(t)
    let out
    try { out = origSwitch.apply(this, arguments) } finally { holdNext = false }
    t = performance.now()
    try { if (changing && from) follow(id, from) } finally { own(t) }
    return out
  }
  function follow(id, from) {

    // The switch is done. Mirror the new selection in the (closing) sheet: classes, aria and the check only.
    const rows = [...list().querySelectorAll('.as-acct')]
    const to = rows.find((r) => r.dataset.acct === String(id))
    if (!to) return
    rows.forEach((r) => {
      const on = r === to
      r.classList.toggle('active-acct', on)
      const b = r.querySelector('.as-acct-switch'); if (b) on ? b.setAttribute('aria-current', 'true') : b.removeAttribute('aria-current')
      const bal = r.querySelector('.as-acct-bal'); if (bal) bal.style.color = on ? 'var(--green)' : 'var(--t2)'
      if (!on) r.querySelector('.as-check')?.remove()
    })
    if (!to.querySelector('.as-check')) {
      const c = document.createElement('div'); c.className = 'as-check'
      c.innerHTML = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>'
      to.appendChild(c)
    }
    const r = ring(), g = place(r, to)
    if (reduced() || !g) return
    glide(r, [
      { transform: `translate(${g.x}px,${from.y}px) scale(1,${from.h / g.h})` },
      { transform: `translate(${g.x}px,${g.y}px)` },
    ], 280)
    to.querySelector('.as-check polyline')?.animate(
      [{ strokeDashoffset: 24 }, { strokeDashoffset: 0 }], { duration: 220, delay: 110, easing: 'ease-out', fill: 'backwards' })
  }
})()

// Prototype 2: notification drawer. Isolated prototype; not loaded by the product.
//
// Adds to the existing drawer (its markup, data, ordering, read state and handlers are unchanged):
//   - a tab indicator that slides between All / Risk alerts / News (red on Risk alerts, as today);
//   - list entrance on open and on tab change: news rows settle in with a short stagger;
//   - acknowledgement: rows that were unread when you looked keep their tint and dot for a moment, then settle,
//     so you can see what was new (the app marks them read at once, as before);
//   - drag to dismiss on touch: the drawer follows the finger and returns or closes from where it is.
// Never:
//   - animates or delays a risk alert of any level: alert rows are present and fully visible in the same frame as
//     the drawer content, on open, on tab change and when one arrives while the drawer is open;
//   - moves anything under prefers-reduced-motion (the acknowledgement then changes once, without a fade).
(function () {
  'use strict'
  const EASE = 'cubic-bezier(.2,.8,.2,1)'
  const ACK_HOLD = 1200, ACK_FADE = 600
  const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches
  const drawer = document.getElementById('notif-drawer')
  const overlay = document.getElementById('notif-overlay')
  const tabs = drawer.querySelector('.drawer-tabs')
  const body = document.getElementById('drawerBody')
  const isOpen = () => drawer.classList.contains('open')
  const isAlertRow = (row) => (row.dataset.readKey || '').startsWith('alert|')
  const cost = window.__protoCost = { ms: 0, max: 0 }
  const own = (t) => { const d = performance.now() - t; cost.ms += d; cost.max = Math.max(cost.max, d) }

  // ── tab indicator: one element; its clip moves between the tabs (paint only, no layout) ──
  tabs.classList.add('pn-on')
  const ind = document.createElement('div'); ind.className = 'pn-ind'; ind.setAttribute('aria-hidden', 'true'); tabs.prepend(ind)
  let shown = null
  function geometry() {
    const all = [...tabs.querySelectorAll('.drawer-tab')], first = all[0], last = all[all.length - 1]
    const sel = tabs.querySelector('.drawer-tab.active, .drawer-tab.red-active') || first
    const left = first.offsetLeft, width = last.offsetLeft + last.offsetWidth - left
    return { box: { left, top: first.offsetTop, width, height: first.offsetHeight }, l: sel.offsetLeft - left, r: left + width - (sel.offsetLeft + sel.offsetWidth), red: sel.classList.contains('red-active') }
  }
  const clip = (g) => `inset(0px ${g.r}px 0px ${g.l}px round 100px)`
  function placeIndicator(animate) {
    const g = geometry()
    Object.assign(ind.style, { left: g.box.left + 'px', top: g.box.top + 'px', width: g.box.width + 'px', height: g.box.height + 'px', clipPath: clip(g) })
    ind.classList.toggle('pn-red', g.red)
    if (animate && shown && !reduced() && (shown.l !== g.l || shown.r !== g.r)) {
      // The leading edge moves first and the trailing edge follows, so the indicator stretches toward the tab.
      const right = g.l > shown.l
      ind.animate([{ clipPath: clip(shown) }, { clipPath: `inset(0px ${right ? g.r : shown.r}px 0px ${right ? shown.l : g.l}px round 100px)`, offset: 0.45 }, { clipPath: clip(g) }],
        { duration: 300, easing: EASE })
    }
    shown = g
  }

  // ── why the list is being drawn: open, tab, or an update (data arrived) ──
  let reason = ''
  tabs.addEventListener('click', (e) => { if (e.target.closest('.drawer-tab')) reason = 'tab' }, true)
  tabs.addEventListener('click', (e) => { if (!e.target.closest('.drawer-tab')) return; const t = performance.now(); placeIndicator(true); reason = ''; own(t) })

  // ── acknowledgement of what was unread ──
  const pending = new Map()   // read key -> time it was acknowledged, on the animation clock
  const clock = () => document.timeline.currentTime ?? performance.now()
  const unreadKeys = () => getFilteredItems().filter(isDrawerItemUnread).map(getNotifIdentity)   // eslint-disable-line no-undef
  function applyAck() {
    const now = clock()
    body.querySelectorAll('.notif-item[data-read-key]').forEach((row) => {
      const at = pending.get(row.dataset.readKey)
      if (at == null || row.classList.contains('unread') || row.classList.contains('pn-ack')) return
      const left = at + ACK_HOLD + ACK_FADE - now
      if (left <= 0) { pending.delete(row.dataset.readKey); return }
      row.classList.add('pn-ack')
      const meta = row.querySelector('.notif-meta'), dot = document.createElement('span')
      dot.className = 'pn-ackdot'; dot.setAttribute('aria-hidden', 'true'); meta && meta.prepend(dot)
      const done = () => { row.classList.remove('pn-ack'); dot.remove() }
      if (reduced()) { row.animate([], { duration: Math.max(0, left - ACK_FADE) }).finished.then(done, () => {}); return }   // one change, no motion
      const t = { duration: ACK_FADE, delay: at + ACK_HOLD - now, easing: 'ease-in-out', fill: 'both' }
      row.animate([{ backgroundColor: 'rgba(42,171,238,.07)' }, { backgroundColor: 'rgba(42,171,238,0)' }], t)
      dot.animate([{ opacity: 1, transform: 'scale(1)' }, { opacity: 0, transform: 'scale(.2)' }], t).finished.then(done, () => {})
    })
  }
  const origMark = window.markVisibleDrawerItemsRead
  window.markVisibleDrawerItemsRead = function () {
    let t = performance.now(); const now = clock(); unreadKeys().forEach((k) => pending.has(k) || pending.set(k, now)); own(t)
    const out = origMark.apply(this, arguments)
    t = performance.now(); applyAck(); own(t)
    return out
  }
  body.addEventListener('click', (e) => {   // capture: before the app marks the tapped row read
    const row = e.target.closest('.notif-item.unread[data-read-key]')
    if (row) pending.set(row.dataset.readKey, clock() - ACK_HOLD)   // a tap acknowledges at once: fade only
  }, true)

  // ── list entrance ──
  const origRender = window.renderDrawer
  window.renderDrawer = function () {
    const why = reason
    const out = origRender.apply(this, arguments)
    const t = performance.now()
    applyAck()
    if ((why === 'tab' || why === 'open') && !reduced()) {
      let n = 0
      body.querySelectorAll('.notif-item').forEach((row) => {
        if (isAlertRow(row)) return   // risk alerts: present at once, never faded or delayed
        row.animate([{ opacity: 0, transform: 'translateY(6px)' }, { opacity: 1, transform: 'none' }],
          { duration: 240, delay: (why === 'open' ? 120 : 0) + Math.min(n++, 6) * 32, easing: EASE, fill: 'backwards' })
      })
    }
    own(t)
    return out
  }
  const origOpen = window.openDrawer
  window.openDrawer = function () {
    reason = 'open'
    try { return origOpen.apply(this, arguments) } finally { reason = ''; const t = performance.now(); placeIndicator(false); own(t) }
  }
  document.getElementById('btnBell').removeEventListener('click', origOpen)
  document.getElementById('btnBell').addEventListener('click', window.openDrawer)
  const origClose = window.closeDrawer
  window.closeDrawer = function () { pending.clear(); return origClose.apply(this, arguments) }
  ;['drawerClose', 'notif-overlay'].forEach((id) => { const el = document.getElementById(id); el.removeEventListener('click', origClose); el.addEventListener('click', window.closeDrawer) })

  // ── drag to dismiss (touch) ──
  let y0 = null, dy = 0
  drawer.addEventListener('touchstart', (e) => {
    const inList = e.target.closest('.drawer-body')
    y0 = reduced() || (inList && body.scrollTop > 0) ? null : e.touches[0].clientY; dy = 0
  }, { passive: true })
  drawer.addEventListener('touchmove', (e) => {
    if (y0 == null) return
    dy = Math.max(0, e.touches[0].clientY - y0)
    drawer.classList.add('pn-drag'); overlay.classList.add('pn-drag')
    drawer.style.transform = `translateY(${dy}px)`
    overlay.style.opacity = String(Math.max(0, 1 - dy / Math.max(1, drawer.offsetHeight)))
  }, { passive: true })
  drawer.addEventListener('touchend', () => {
    // The app's own touchend (registered first) has already closed the drawer past 60 px. Releasing the inline
    // position lets the drawer's own transition carry it on from where the finger left it, closed or back.
    if (y0 == null) return
    y0 = null
    drawer.classList.remove('pn-drag'); overlay.classList.remove('pn-drag')
    drawer.style.transform = ''; overlay.style.opacity = ''
    if (!isOpen()) pending.clear()
  }, { passive: true })
})()

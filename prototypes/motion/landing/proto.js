// Prototype 4: landing concepts on the existing landing page (copy, layout, brand and sections unchanged).
//   ?concept=precision   A. restrained SVG: an illustrative account panel that draws itself once, copy in step
//   ?concept=ecosystem   B. Match-Trader accounts flowing into one workspace
//   ?concept=cinematic   C. the existing Earth, with entrance choreography, light, depth and pointer parallax
// Shared rules: every figure in a concept is illustrative and labelled so; loops run only while their part is on
// screen and the tab is visible; prefers-reduced-motion shows the finished state with no motion at all (the Earth
// then holds one still frame). Isolated prototype; not part of the product.
(function () {
  'use strict'
  const CONCEPTS = ['precision', 'ecosystem', 'cinematic']
  const concept = CONCEPTS.includes(new URLSearchParams(location.search).get('concept')) ? new URLSearchParams(location.search).get('concept') : 'precision'
  const root = document.documentElement; root.dataset.concept = concept; root.classList.add('pl-on')
  const mq = matchMedia('(prefers-reduced-motion: reduce)'), reduced = () => mq.matches
  const fine = matchMedia('(hover: hover) and (pointer: fine)')
  const EASE = 'cubic-bezier(.2,.8,.2,1)'
  const hero = document.querySelector('.hero'), copy = document.querySelector('.hero-copy'), stage = document.querySelector('.candle-stage')
  const svgNS = 'http://www.w3.org/2000/svg'
  const el = (html) => { const t = document.createElement('template'); t.innerHTML = html.trim(); return t.content.firstChild }
  const anim = (node, frames, opts) => (node && !reduced() ? node.animate(frames, { easing: EASE, fill: 'backwards', ...opts }) : null)

  // ── the Earth loop: held off-screen, under reduced motion, and wherever a concept replaces it ──
  let stageVisible = true, ecoSvg = null
  function orbit() {
    const hold = concept !== 'cinematic' || reduced() || !stageVisible
    if (window.__orbitHold === hold) return
    window.__orbitHold = hold
    document.dispatchEvent(new Event('visibilitychange'))   // the page's own loop re-checks its pause conditions
  }
  new IntersectionObserver((es) => { stageVisible = es[0].isIntersecting; orbit(); loops() }).observe(stage)
  document.addEventListener('visibilitychange', loops)
  mq.addEventListener('change', () => { orbit(); loops(); if (reduced()) document.getAnimations().forEach((a) => a.finish && a.effect && a.effect.getTiming().iterations !== Infinity && a.finish()) })
  orbit()

  // Copy steps in once: eyebrow, headline, intro, detail, actions. Transform and opacity only: no layout shift.
  function copyIn(delay = 0, step = 70, from = 'translateY(14px)') {
    ;[...copy.children].forEach((c, i) => anim(c, [{ opacity: 0, transform: from }, { opacity: 1, transform: 'none' }], { duration: 620, delay: delay + i * step }))
  }

  // ── A. Precision ──
  function precision() {
    stage.classList.add('pl-replaced')
    const meters = [['Daily loss used', 0.42, '$2,100 of $5,000'], ['Overall drawdown used', 0.31, '$3,100 of $10,000'], ['Profit target', 0.64, '$5,120 of $8,000']]
    const eq = [0, 6, 4, 11, 9, 15, 13, 20, 18, 24, 22, 29, 27, 33, 31, 38, 36, 41], W = 520
    const pts = eq.map((v, i) => `${50 + i * (W / (eq.length - 1))},${398 - v * 3.2}`).join(' ')
    const panel = el(`<div class="pl-a"><svg viewBox="0 0 620 470" role="img" aria-label="Illustrative account: daily loss 42% used, overall drawdown 31% used, profit target 64% reached">
      <rect class="pl-card" x="10" y="10" width="600" height="450" rx="18"/>
      <text class="pl-k" x="40" y="52">ILLUSTRATIVE ACCOUNT</text><text class="pl-h" x="40" y="80">$100K evaluation · Phase 1</text>
      <g class="pl-grid">${[0, 1, 2, 3].map((i) => `<path pathLength="1" d="M50 ${290 + i * 36}H570"/>`).join('')}</g>
      ${meters.map(([label, v, sub], i) => `<g class="pl-meter" transform="translate(40 ${112 + i * 62})"><text class="pl-l" y="0">${label}</text><text class="pl-v" x="530" y="0" text-anchor="end">${Math.round(v * 100)}%</text>
        <path class="pl-track" d="M0 16H530"/><path class="pl-fill${i === 2 ? ' pl-good' : ''}" pathLength="1" style="stroke-dasharray:${v} 1" d="M0 16H530"/><path class="pl-limit" d="M${530 * (i === 2 ? 1 : 0.8)} 9v14"/><text class="pl-s" y="38">${sub}</text></g>`).join('')}
      <polyline class="pl-eq" pathLength="1" points="${pts}"/><text class="pl-s" x="50" y="430">Balance, last 18 sessions</text>
    </svg><p class="pl-note">Illustrative figures. Not a real account.</p></div>`)
    stage.appendChild(panel)
    const go = () => {
      copyIn(0, 70)
      anim(panel, [{ opacity: 0, transform: 'translateY(10px)' }, { opacity: 1, transform: 'none' }], { duration: 600, delay: 180 })
      panel.querySelectorAll('.pl-grid path').forEach((p, i) => anim(p, [{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { duration: 700, delay: 380 + i * 60 }))
      panel.querySelectorAll('.pl-meter').forEach((m, i) => {
        const fill = m.querySelector('.pl-fill'), v = parseFloat(fill.style.strokeDasharray)
        anim(fill, [{ strokeDasharray: `0 1` }, { strokeDasharray: `${v} 1` }], { duration: 760, delay: 560 + i * 140 })   // drawn to the figure, never past it
        anim(m.querySelector('.pl-v'), [{ opacity: 0 }, { opacity: 1 }], { duration: 300, delay: 1060 + i * 140 })
      })
      anim(panel.querySelector('.pl-eq'), [{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { duration: 1100, delay: 900, easing: 'cubic-bezier(.4,0,.2,1)' })
    }
    go()
  }

  // ── B. Connected Ecosystem ──
  function ecosystem() {
    stage.classList.add('pl-replaced')
    const src = [['Match-Trader', 'Evaluation · $100K'], ['Match-Trader', 'Funded · $50K'], ['Match-Trader', 'Second evaluation · $25K']]
    const rows = ['Balances', 'Open positions', 'Trade history', 'Challenge progress']
    const Y = [78, 214, 350], IN = [392, 236]
    const paths = Y.map((y) => `M214 ${y + 30} C 300 ${y + 30}, 300 ${IN[1]}, ${IN[0]} ${IN[1]}`)
    const box = el(`<div class="pl-b"><svg viewBox="0 0 640 470" role="img" aria-label="Illustrative: three Match-Trader accounts flowing into one TaliTrade workspace">
      <defs><radialGradient id="plGlow"><stop offset="0" stop-color="#42baff" stop-opacity=".9"/><stop offset="1" stop-color="#42baff" stop-opacity="0"/></radialGradient></defs>
      ${paths.map((d, i) => `<path id="plP${i}" class="pl-wire" pathLength="1" d="${d}"/>`).join('')}
      ${src.map(([a, b], i) => `<g class="pl-src" transform="translate(20 ${Y[i]})"><rect width="194" height="60" rx="14"/><circle cx="26" cy="30" r="9"/><text x="46" y="26" class="pl-sa">${a}</text><text x="46" y="44" class="pl-sb">${b}</text></g>`).join('')}
      <g class="pl-ws" transform="translate(392 104)"><rect width="228" height="264" rx="18"/><text x="22" y="38" class="pl-sa">Your TaliTrade workspace</text><text x="22" y="58" class="pl-sb">3 accounts · one place</text>
        ${rows.map((r, i) => `<g class="pl-row" style="--i:${i}" transform="translate(16 ${84 + i * 42})"><rect width="196" height="32" rx="9"/><circle cx="16" cy="16" r="4"/><text x="30" y="21">${r}</text></g>`).join('')}</g>
      <g class="pl-packets">${paths.map((_, i) => [0, 1].map((k) => `<circle r="3.2" class="pl-pk"><animateMotion dur="3.2s" begin="-${(i * 0.55 + k * 1.6).toFixed(2)}s" repeatCount="indefinite" keyPoints="0;1" keyTimes="0;1" calcMode="spline" keySplines=".4 0 .2 1"><mpath href="#plP${i}"/></animateMotion></circle>`).join('')).join('')}</g>
      <circle class="pl-inlet" cx="${IN[0]}" cy="${IN[1]}" r="16" fill="url(#plGlow)"/>
    </svg><p class="pl-note">Illustrative accounts and sizes. Match-Trader is the platform TaliTrade connects today.</p></div>`)
    stage.appendChild(box); ecoSvg = box.querySelector('svg')
    copyIn(0, 70)
    anim(box, [{ opacity: 0 }, { opacity: 1 }], { duration: 500, delay: 150 })
    box.querySelectorAll('.pl-src').forEach((g, i) => anim(g, [{ opacity: 0, transform: `translate(-6px, ${Y[i]}px)` }, { opacity: 1, transform: `translate(20px, ${Y[i]}px)` }], { duration: 620, delay: 260 + i * 110 }))
    box.querySelectorAll('.pl-wire').forEach((p, i) => anim(p, [{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { duration: 800, delay: 600 + i * 110 }))
    anim(box.querySelector('.pl-ws'), [{ opacity: 0, transform: 'translate(406px,112px) scale(.96)' }, { opacity: 1, transform: 'translate(392px,104px)' }], { duration: 700, delay: 760 })
    ecoSvg.pauseAnimations(); ecoSvg.setCurrentTime(0)
    if (!reduced()) setTimeout(loops, 1350); else loops()
  }

  // ── C. Cinematic ──
  function cinematic() {
    const light = el('<div class="pl-c-light" aria-hidden="true"></div>'); hero.prepend(light)
    copyIn(120, 110, 'translateY(26px)')
    anim(copy.querySelector('h1 .blue'), [{ backgroundPosition: '0% 0' }, { backgroundPosition: '100% 0' }]   /* the highlight is off the word at both ends */, { duration: 1400, delay: 900, easing: 'ease-in-out', fill: 'none' })
    anim(stage, [{ opacity: 0, transform: 'scale(.94)' }, { opacity: 1, transform: 'none' }], { duration: 1300, delay: 0, easing: 'cubic-bezier(.16,1,.3,1)' })
    anim(light, [{ opacity: 0 }, { opacity: 1 }], { duration: 1600, delay: 300 })
    // Pointer depth: only on a fine pointer with hover, never under reduced motion; updated once per frame at most,
    // only while the pointer moves.
    let raf = 0, px = 0, py = 0
    hero.addEventListener('pointermove', (e) => {
      if (reduced() || !fine.matches || e.pointerType !== 'mouse') return
      const r = hero.getBoundingClientRect(); px = (e.clientX - r.left) / r.width - 0.5; py = (e.clientY - r.top) / r.height - 0.5
      if (!raf) raf = requestAnimationFrame(() => { raf = 0; hero.style.setProperty('--px', px.toFixed(3)); hero.style.setProperty('--py', py.toFixed(3)) })
    })
    hero.addEventListener('pointerleave', () => { hero.style.setProperty('--px', '0'); hero.style.setProperty('--py', '0') })
  }

  // Loops (B's packets and row pulses) run only while the figure is on screen, the tab is visible and motion is allowed.
  function loops() {
    const on = !reduced() && stageVisible && !document.hidden
    root.classList.toggle('pl-loops', on)
    if (ecoSvg) on ? ecoSvg.unpauseAnimations() : ecoSvg.pauseAnimations()
  }

  ;({ precision, ecosystem, cinematic })[concept]()
  loops()
  if (window.__orbitUnpatched) console.warn('landing prototype: the Earth loop could not be given its pause hook; it runs as on main')
})()

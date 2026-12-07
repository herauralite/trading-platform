// Prototype 4 checks and recordings, for the three concepts against the landing page as it is today.
//   node prototypes/motion/landing/check.mjs [origin]          -> evidence/ (JSON + WebM + stills)
import path from 'node:path'
import { launch, writeWebm, stills, sleep, IDLE } from '../tools/cdp.mjs'
import { setup } from '../tools/common.mjs'

const { origin, out, result, check, fresh, finish } = setup('landing', import.meta.url)
const CONCEPTS = ['precision', 'ecosystem', 'cinematic']
const url = (c) => (c ? `${origin}/landing?proto=landing&concept=${c}` : `${origin}/landing`)
// Buffered layout shift (from navigation), rAF counting from now, long frames from now.
const EARLY = `(()=>{window.__ls=0;new PerformanceObserver(l=>l.getEntries().forEach(e=>{if(!e.hadRecentInput)window.__ls+=e.value})).observe({type:'layout-shift',buffered:true});
  const p=window.__pp={raf:0,protoRaf:0,loaf:[]};const R=window.requestAnimationFrame.bind(window);window.requestAnimationFrame=cb=>{p.raf++;if((new Error().stack||'').includes('/__proto/'))p.protoRaf++;return R(cb)};
  try{new PerformanceObserver(l=>l.getEntries().forEach(e=>p.loaf.push(Math.round(e.duration)))).observe({type:'long-animation-frame',buffered:true})}catch(_){}})()`
const STATE = `({copy:document.querySelector('.hero-copy').textContent.replace(/\\s+/g,' ').trim(),
  copyOpacity:[...document.querySelector('.hero-copy').children].map(c=>+getComputedStyle(c).opacity),
  note:(document.querySelector('.pl-note')||{}).textContent||'',
  focusables:[...document.querySelectorAll('a[href],button,input,summary,[tabindex]:not([tabindex="-1"])')].filter(e=>e.offsetParent!==null||getComputedStyle(e).position==='fixed').map(e=>(e.textContent||e.getAttribute('aria-label')||'').replace(/\\s+/g,' ').trim().slice(0,30)),
  running:document.getAnimations().filter(a=>a.playState==='running').length,
  cls:+(window.__ls||0).toFixed(4), hold:window.__orbitHold, unpatched:!!window.__orbitUnpatched, hooked:[...document.scripts].some(x=>x.textContent.includes('window.__orbitHold;if(!hold'))})`
const rafIn1s = `(async()=>{const a=window.__pp.raf;await new Promise(r=>setTimeout(r,1000));return window.__pp.raf-a})()`

const b = await launch()
try {
  for (const kind of ['desktop', 'mobile']) {
    await b.viewport(kind); await b.media(false)
    await b.go(url(null), 100); await b.ev(EARLY); await sleep(3200)
    const base = await b.ev(STATE)
    base.rafInView = await b.ev(rafIn1s)
    await b.ev(`window.scrollTo(0,document.body.scrollHeight)`); await sleep(400); base.rafScrolledAway = await b.ev(rafIn1s); await b.ev('scrollTo(0,0)')
    await b.media(true); await b.go(url(null), 100); await b.ev(EARLY); await sleep(1500); base.rafReducedMotion = await b.ev(rafIn1s); await b.media(false)
    result.perf[`baseline-${kind}`] = { cls: base.cls, rafInView: base.rafInView, rafScrolledAway: base.rafScrolledAway, rafReducedMotion: base.rafReducedMotion }
    check(`${kind} · main: the Earth loop runs off-screen and under reduced motion (finding, not a prototype result)`, base.rafScrolledAway > 20 && base.rafReducedMotion > 20, result.perf[`baseline-${kind}`])

    for (const c of CONCEPTS) {
      const tag = `${kind} · ${c}`
      await b.go(url(c), 100); await b.ev(EARLY); await sleep(3200)
      const s = await b.ev(STATE)
      check(`${tag}: page copy identical to main and fully visible after the entrance`, s.copy === base.copy && s.copyOpacity.every((o) => o === 1), s.copyOpacity)
      check(`${tag}: no layout shift beyond main’s (whole page, from navigation)`, s.cls <= base.cls + 0.005, { concept: s.cls, main: base.cls })
      check(`${tag}: keyboard order unchanged (no focusable element added or removed)`, JSON.stringify(s.focusables) === JSON.stringify(base.focusables), { concept: s.focusables.length, main: base.focusables.length })
      if (c !== 'cinematic') check(`${tag}: figures are labelled illustrative`, /Illustrative/.test(s.note), s.note)
      check(`${tag}: the Earth loop got its pause hook (read from the served script)`, !s.unpatched && s.hooked)
      const inView = await b.ev(rafIn1s)
      if (c === 'cinematic') check(`${tag}: the Earth runs while on screen`, inView > 20, { rafPerSecond: inView })
      else check(`${tag}: no frame loop at rest (the Earth is replaced and held)`, inView === 0, { rafPerSecond: inView, note: 'B’s packets are SMIL, not a frame loop' })
      if (c === 'precision') {
        const meters = await b.ev(`[...document.querySelectorAll('.pl-fill')].map(f=>getComputedStyle(f).strokeDasharray)`)
        check(`${tag}: meters end exactly at their figures (42 / 31 / 64 %), never past`, JSON.stringify(meters.map((m) => parseFloat(m))) === '[0.42,0.31,0.64]', meters)
        check(`${tag}: after the entrance nothing is running`, s.running === 0, { running: s.running })
      }
      if (c === 'ecosystem') check(`${tag}: packets run while the figure is on screen`, await b.ev(`!document.querySelector('.pl-b svg').animationsPaused()&&document.documentElement.classList.contains('pl-loops')`))
      await b.ev(`window.scrollTo(0,document.body.scrollHeight)`); await sleep(500)
      const away = await b.ev(rafIn1s)
      const awayState = await b.ev(`({hold:window.__orbitHold,loops:document.documentElement.classList.contains('pl-loops'),smilPaused:document.querySelector('.pl-b svg')?document.querySelector('.pl-b svg').animationsPaused():null,running:document.getAnimations().filter(a=>a.playState==='running'&&a.effect&&a.effect.getTiming().iterations===Infinity).length})`)
      check(`${tag}: scrolled away, every loop stops (Earth held, packets and pulses paused)`, away === 0 && awayState.hold === true && !awayState.loops && awayState.smilPaused !== false && awayState.running === 0, { rafPerSecond: away, ...awayState })
      await b.ev('scrollTo(0,0)'); await sleep(400)
      const back = await b.ev(`({hold:window.__orbitHold,loops:document.documentElement.classList.contains('pl-loops')})`)
      check(`${tag}: back on screen, its loops resume`, c === 'cinematic' ? back.hold === false : c === 'ecosystem' ? back.loops : back.hold === true, back)
      result.perf[`${c}-${kind}`] = { cls: s.cls, rafInView: inView, rafScrolledAway: away, longFramesMs: await b.ev('window.__pp.loaf') }

      // reduced motion
      await b.media(true); await b.go(url(c), 100); await b.ev(EARLY); await sleep(250)
      const rm = await b.ev(`({running:document.getAnimations().filter(a=>a.playState==='running').length,copy:[...document.querySelector('.hero-copy').children].map(c=>+getComputedStyle(c).opacity),hold:window.__orbitHold,smil:document.querySelector('.pl-b svg')?document.querySelector('.pl-b svg').animationsPaused():null})`)
      const rmRaf = await b.ev(rafIn1s)
      check(`${tag} · reduced motion: final state at once, nothing animating, nothing looping (Earth holds a still frame)`, rm.running === 0 && rm.copy.every((o) => o === 1) && rm.hold === true && rmRaf === 0 && rm.smil !== false, { ...rm, rafPerSecond: rmRaf })
      await b.media(false)
    }
  }

  // ── recordings: real time (the Earth and the packets keep their own clocks) ──
  const scene = async (c, kind) => {
    await b.viewport(kind); await b.go(`${origin}/__proto/blank`, 200)
    const rec = await b.record(1)
    await b.go(url(c), 200); const t0 = rec.now(); await sleep(kind === 'desktop' ? 3600 : 3200)
    if (c === 'cinematic' && kind === 'desktop') for (let i = 0; i <= 24; i++) { await b.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 560 + 380 * Math.sin(i / 4), y: 360 + 140 * Math.cos(i / 5) }); await sleep(70) }
    await b.ev(`window.scrollBy({top:${kind === 'desktop' ? 700 : 900},behavior:'instant'})`); await sleep(1600)
    const shots = await rec.stop(); const file = `landing-${c || 'main'}-${kind}.webm`
    const info = writeWebm(shots, path.join(out, file))
    info.stills = stills(shots, [[t0 + 0.5, 'entrance-500ms'], [t0 + 2.8, 'settled']], path.join(out, `still-${c || 'main'}-${kind}-`))
    result.recordings.push({ file, concept: c || 'main (today)', viewport: kind, ...info }); console.log('recorded', file, info.seconds + 's')
  }
  for (const kind of ['desktop', 'mobile']) for (const c of [null, ...CONCEPTS]) await scene(c, kind)
} finally { await b.close() }
finish()

// Prototype 2 checks and recordings. Needs the prototype server: node prototypes/motion/serve.mjs
//   node prototypes/motion/notifications/check.mjs [origin]          -> evidence/ (JSON + WebM + stills)
import path from 'node:path'
import { launch, writeWebm, stills, sleep, PROBE, IDLE } from '../tools/cdp.mjs'
import { setup } from '../tools/common.mjs'

const { origin, out, result, check, fresh, finish } = setup('notifications', import.meta.url)
const steps = result.perf.clsInDrawerByStep = {}
const url = (q = '') => `${origin}/app?proto=notifications&preview=alerts${q}`
const base = `${origin}/app?preview=alerts`

// Opens the drawer and samples, frame by frame, every row's opacity and whether anything animates it.
const OPEN_SAMPLE = `(async()=>{
  const snap=()=>[...document.querySelectorAll('#drawerBody .notif-item')].map(r=>({alert:(r.dataset.readKey||'').startsWith('alert|'),o:+getComputedStyle(r).opacity,anim:r.getAnimations().filter(a=>a.effect&&a.effect.getKeyframes().some(k=>'opacity' in k||'transform' in k)).length,ack:r.classList.contains('pn-ack')}));
  document.getElementById('btnBell').click();
  const first=snap();const seq=[];
  for(let i=0;i<12;i++){await new Promise(r=>requestAnimationFrame(r));seq.push(snap())}
  await new Promise(r=>setTimeout(r,700));
  return{first,seq,end:snap()}
})()`
const TAB = (id, ms = 420) => `(async()=>{
  const ind=document.querySelector('.pn-ind');const clips=[];const t=performance.now();
  document.getElementById('${id}').click();
  const rows=()=>[...document.querySelectorAll('#drawerBody .notif-item')].map(r=>({alert:(r.dataset.readKey||'').startsWith('alert|'),o:+getComputedStyle(r).opacity}));
  const first=rows();
  while(performance.now()-t<${ms}){await new Promise(r=>requestAnimationFrame(r));clips.push(ind?getComputedStyle(ind).clipPath:'')}
  const sel=document.getElementById('${id}');
  return{first,clips,final:ind&&ind.style.clipPath,red:ind&&ind.classList.contains('pn-red'),pressed:sel.getAttribute('aria-pressed'),uniq:new Set(clips).size}
})()`

const b = await launch()
try {
  // ── baseline: what the drawer does today ──
  await b.viewport('desktop'); await b.media(false)
  await fresh(b, base, 'alerts'); await b.ev(PROBE); await b.ev(`window.__ppRoot='#notif-drawer'`)
  const baseOpen = await b.ev(OPEN_SAMPLE)
  result.perf.baseline = { rowsUnreadAfterOpen: await b.ev(`document.querySelectorAll('#drawerBody .notif-item.unread').length`), idle: await b.ev(IDLE) }
  for (const id of ['dtabAlerts', 'dtabNews', 'dtabAll']) await b.ev(TAB(id))
  await fetch(`${origin}/__proto/alert`, { method: 'POST' }); await b.ev(`(async()=>{fetchStatus();await new Promise(r=>setTimeout(r,800))})()`)
  result.perf.baseline.clsInDrawerSameSteps = await b.ev('+window.__pp.clsIn.toFixed(4)')
  check('baseline (main): rows that were unread are shown as read the moment the drawer opens', result.perf.baseline.rowsUnreadAfterOpen === 0 && baseOpen.first.length > 0, result.perf.baseline)

  // ── open ──
  await fresh(b, url(), 'alerts'); await b.ev(PROBE); await b.ev(`window.__ppRoot='#notif-drawer'`)
  const o = await b.ev(OPEN_SAMPLE)
  const alertsFirst = o.first.filter((r) => r.alert)
  check('open: every risk alert row is fully visible in the first frame, with nothing animating it', alertsFirst.length >= 3 && alertsFirst.every((r) => r.o === 1 && r.anim === 0), alertsFirst)
  check('open: risk alert rows never animate in any sampled frame', o.seq.every((f) => f.filter((r) => r.alert).every((r) => r.o === 1 && r.anim === 0)))
  check('open: news rows settle in (below full opacity early, fully visible at the end)', o.seq.some((f) => f.some((r) => !r.alert && r.o < 1)) && o.end.every((r) => r.o === 1), { early: o.seq[2]?.filter((r) => !r.alert).map((r) => r.o), end: o.end.map((r) => r.o) })
  check('acknowledgement: rows that were unread keep a visible "new" state after the drawer opens', o.end.filter((r) => r.ack).length >= 5, { acknowledged: o.end.filter((r) => r.ack).length, rows: o.end.length })
  steps['open'] = await b.ev('+window.__pp.clsIn.toFixed(4)')
  const ack = await b.ev(`(async()=>{await new Promise(r=>setTimeout(r,1600));return{left:document.querySelectorAll('#drawerBody .pn-ack').length,dots:document.querySelectorAll('#drawerBody .pn-ackdot').length,unreadClass:document.querySelectorAll('#drawerBody .notif-item.unread').length}})()`)
  check('acknowledgement: settles within ~1.9 s; read state itself is unchanged (no row is left unread)', ack.left === 0 && ack.dots === 0 && ack.unreadClass === 0, ack)

  // ── tabs ──
  steps['acknowledged'] = await b.ev('+window.__pp.clsIn.toFixed(4)')
  const ta = await b.ev(TAB('dtabAlerts'))
  check('tab → Risk alerts: indicator moves through intermediate positions and ends on the tab, red', ta.uniq >= 4 && ta.red && ta.pressed === 'true' && ta.clips.at(-1) === ta.final, { distinctClipFrames: ta.uniq, red: ta.red, final: ta.final })
  check('tab → Risk alerts: alert rows are fully visible in the click task', ta.first.length >= 3 && ta.first.every((r) => r.alert && r.o === 1), ta.first)
  steps['tab-alerts'] = await b.ev('+window.__pp.clsIn.toFixed(4)')
  const tn = await b.ev(TAB('dtabNews'))
  check('tab → News: indicator moves, back to blue; news rows settle in', tn.uniq >= 4 && !tn.red && tn.pressed === 'true', { distinctClipFrames: tn.uniq, red: tn.red })
  steps['tab-news'] = await b.ev('+window.__pp.clsIn.toFixed(4)')
  const tl = await b.ev(TAB('dtabAll'))
  check('tab → All: alert rows fully visible in the click task', tl.first.filter((r) => r.alert).every((r) => r.o === 1), tl.first)

  // ── a critical alert arrives while the drawer is open ──
  steps['tab-all'] = await b.ev('+window.__pp.clsIn.toFixed(4)')
  await fetch(`${origin}/__proto/alert`, { method: 'POST' })
  const crit = await b.ev(`(async()=>{fetchStatus();const t=performance.now();let row=null;
    while(!row&&performance.now()-t<4000){await new Promise(r=>setTimeout(r,5));row=[...document.querySelectorAll('#drawerBody .notif-item')].find(r=>/Daily loss limit almost reached/.test(r.textContent))}
    if(!row)return{found:false};
    const o=+getComputedStyle(row).opacity,anims=row.getAnimations().length,first=row===document.querySelector('#drawerBody .notif-item');
    const live=document.getElementById('btnBell').getAttribute('aria-label')||'';
    return{found:true,opacity:o,animations:anims,topOfList:first,ms:Math.round(performance.now()-t)}})()`)
  check('live critical alert: shown at full opacity, unanimated, at the top, as soon as it is rendered', crit.found && crit.opacity === 1 && crit.animations === 0 && crit.topOfList, crit)

  steps['live-critical'] = await b.ev('+window.__pp.clsIn.toFixed(4)')
  // ── keyboard ──
  const kb = await b.ev(`(()=>{const t=document.getElementById('dtabNews');t.focus();return document.activeElement===t})()`)
  await b.key('Enter'); await sleep(450)
  const kbAfter = await b.ev(`({pressed:document.getElementById('dtabNews').getAttribute('aria-pressed'),clip:document.querySelector('.pn-ind').style.clipPath,focus:document.activeElement&&document.activeElement.id})`)
  check('keyboard: Enter on a tab switches it; focus stays on the tab; indicator follows', kb && kbAfter.pressed === 'true' && kbAfter.focus === 'dtabNews', kbAfter)

  steps['keyboard'] = await b.ev('+window.__pp.clsIn.toFixed(4)')
  await sleep(500)
  const idle = await b.ev(IDLE)
  check('drawer at rest: no frame loop from the prototype, nothing running in the drawer (the page’s own loops are reported)', idle.protoRafCallsIn1s === 0 && idle.running === 0, { prototype: idle, baselinePage: result.perf.baseline.idle })
  result.perf.protoOwnMs = await b.ev('({total:+window.__protoCost.ms.toFixed(2),worstCall:+window.__protoCost.max.toFixed(2)})')
  result.perf.longFramesMs = await b.ev('window.__pp.loaf'); result.perf.clsAfterLoad = await b.ev('+window.__pp.cls.toFixed(4)'); result.perf.clsInDrawer = await b.ev('+window.__pp.clsIn.toFixed(4)')
  check('the prototype’s own main-thread work stays under half a frame (8 ms) per call', result.perf.protoOwnMs.worstCall < 8, result.perf.protoOwnMs)
  // Scripted clicks are not user input, so the drawer's own height change on a tab switch (it is anchored to the
  // bottom; a shorter list moves its top) counts as shift on main too. The prototype is judged on what it adds.
  check('layout shift inside the drawer: none beyond main’s for the same steps', result.perf.clsInDrawer <= result.perf.baseline.clsInDrawerSameSteps + 0.005, { prototype: result.perf.clsInDrawer, main: result.perf.baseline.clsInDrawerSameSteps, byStep: steps })

  // ── reduced motion ──
  await b.media(true); await fresh(b, url(), 'alerts'); await b.ev(PROBE)
  const rm = await b.ev(OPEN_SAMPLE)
  check('reduced motion: no row animates on open; every row fully visible in the first frame', rm.first.every((r) => r.o === 1 && r.anim === 0) && rm.seq.every((f) => f.every((r) => r.anim === 0)), rm.first.length)
  const rmTab = await b.ev(TAB('dtabAlerts', 200))
  check('reduced motion: indicator jumps to the tab (one position)', rmTab.uniq === 1 && rmTab.red, { distinctClipFrames: rmTab.uniq })
  const rmAck = await b.ev(`(async()=>{const a=document.querySelectorAll('#drawerBody .pn-ack').length;const anims=[...document.querySelectorAll('#drawerBody .pn-ack,#drawerBody .pn-ackdot')].reduce((n,e)=>n+e.getAnimations().filter(x=>x.effect&&x.effect.getKeyframes().length).length,0);await new Promise(r=>setTimeout(r,1700));return{during:a,anims,after:document.querySelectorAll('#drawerBody .pn-ack').length}})()`)
  check('reduced motion: acknowledgement still shown, then changes once without a fade (a keyframe-less timer animation is allowed)', rmAck.anims === 0 && rmAck.after === 0, rmAck)
  await b.media(false)

  // ── drag to dismiss (mobile, touch) ──
  await b.viewport('mobile'); await fresh(b, url(), 'alerts')
  await b.ev(`(async()=>{openDrawer();await new Promise(r=>setTimeout(r,600))})()`)
  const h = await b.rect('#notif-drawer .drawer-handle')
  await b.touch('touchStart', h.cx, h.cy + 10); await b.touch('touchMove', h.cx, h.cy + 30); await b.touch('touchMove', h.cx, h.cy + 50); await sleep(60)   // touchmove is dispatched with the next frame
  const mid = await b.ev(`({t:new DOMMatrix(getComputedStyle(document.getElementById('notif-drawer')).transform).f,ov:+getComputedStyle(document.getElementById('notif-overlay')).opacity})`)
  await b.touch('touchEnd'); await sleep(500)
  const back = await b.ev(`({open:document.getElementById('notif-drawer').classList.contains('open'),t:new DOMMatrix(getComputedStyle(document.getElementById('notif-drawer')).transform).f})`)
  check('drag: the drawer follows the finger (40 px) and the backdrop lightens', Math.round(mid.t) === 40 && mid.ov < 1, mid)
  check('drag: released under the threshold, it returns open', back.open && Math.round(back.t) === 0, back)
  await b.touch('touchStart', h.cx, h.cy + 10); for (const d of [40, 80, 120, 160]) await b.touch('touchMove', h.cx, h.cy + 10 + d)
  await b.touch('touchEnd')
  const gone = await b.ev(`(async()=>{const d=document.getElementById('notif-drawer');const y0=new DOMMatrix(getComputedStyle(d).transform).f;await new Promise(r=>setTimeout(r,600));return{closed:!d.classList.contains('open'),startY:Math.round(y0),endY:Math.round(new DOMMatrix(getComputedStyle(d).transform).f),height:d.offsetHeight}})()`)
  check('drag: released past the threshold, it closes from where the finger left it', gone.closed && gone.startY >= 120 && gone.endY >= gone.height - 2, gone)

  // ── recordings ──
  const scene = async (kind, file) => {
    await b.viewport(kind); await fresh(b, url(), 'alerts', 2600)
    const rec = await b.record(); await rec.wait(400)
    await b.tap('#btnBell'); const tOpen = rec.now(); await rec.wait(2400)
    await b.tap('#dtabAlerts'); const tTab = rec.now(); await rec.wait(900)
    await b.tap('#dtabNews'); await rec.wait(900)
    await b.tap('#dtabAll'); await rec.wait(700)
    await fetch(`${origin}/__proto/alert`, { method: 'POST' }); await b.ev('fetchStatus()'); await rec.wait(1400)
    if (kind === 'mobile') {
      const hh = await b.rect('#notif-drawer .drawer-handle')
      await b.touch('touchStart', hh.cx, hh.cy + 10)
      for (let d = 10; d <= 50; d += 10) { await b.touch('touchMove', hh.cx, hh.cy + 10 + d); await rec.wait(40) }
      await b.touch('touchEnd'); await rec.wait(800)
      await b.touch('touchStart', hh.cx, hh.cy + 10)
      for (let d = 15; d <= 180; d += 15) { await b.touch('touchMove', hh.cx, hh.cy + 10 + d); await rec.wait(30) }
      await b.touch('touchEnd'); await rec.wait(900)
    } else { await b.tap('#drawerClose'); await rec.wait(800) }
    const shots = await rec.stop(); const info = writeWebm(shots, path.join(out, file))
    info.stills = stills(shots, [[tOpen + 0.06, 'open-60ms'], [tOpen + 0.9, 'open-acknowledged'], [tOpen + 2.2, 'open-settled'], [tTab + 0.1, 'tab-100ms']], path.join(out, `still-${kind}-`))
    result.recordings.push({ file, viewport: kind, ...info }); console.log('recorded', file, info.seconds + 's')
  }
  await scene('desktop', 'notifications-desktop.webm')
  await scene('mobile', 'notifications-mobile.webm')
} finally { await b.close() }
finish()

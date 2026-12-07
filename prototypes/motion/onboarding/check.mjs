// Prototype 3 checks and recordings. Needs the prototype server: node prototypes/motion/serve.mjs
//   node prototypes/motion/onboarding/check.mjs [origin]          -> evidence/ (JSON + WebM + stills)
// The journey scenario's server is the ground truth: a station may never show a state the server has not reached
// and the app has not read.
import path from 'node:path'
import { launch, writeWebm, stills, sleep, PROBE, IDLE } from '../tools/cdp.mjs'
import { setup } from '../tools/common.mjs'

const { origin, out, result, check, fresh, finish } = setup('onboarding', import.meta.url)
const url = `${origin}/app?proto=onboarding&preview=journey`
const API = '/__preview/api/journey/connectors/matchtrader-api/connections'

const START = `(async()=>{openAddAccountFlow();await new Promise(r=>setTimeout(r,700));const before={shown:!document.getElementById('pjJourney').hidden};
  setAddAccountPath('matchtraderApi','matchtraderApi');await new Promise(r=>setTimeout(r,200));return{before,after:{shown:!document.getElementById('pjJourney').hidden,verify:__protoJourney.verify}}})()`
const SUBMIT = (token) => `(()=>{document.getElementById('mtApiTokenInput').value=${JSON.stringify(token)};document.querySelector('#add-acct-sheet .btn-blue').click();return true})()`
// Samples the journey against the app's own state (in the page) and the server's (read from Node, so the page's
// fetch, which the prototype observes, sees none of the check's reads), every ~100 ms.
const PAGE = `(()=>{const j=__protoJourney,f=addAcctFlowState,k=j.key,app=k&&manualSyncStateByAccount[k];
  return{verify:j.verify,loading:!!f.loading,connect:j.connect,key:k,known:!!(k&&ACCOUNTS[k]),active:activeAcct,sync:j.sync,appSync:app&&app.label,history:j.history,trades:j.trades,setup:j.setup,step:j.step,
    spinning:[...document.querySelectorAll('#pjJourney *')].reduce((n,e)=>n+e.getAnimations().filter(a=>a.playState==='running'&&a.effect.getTiming().iterations===Infinity).length,0)}})()`
async function watch(b, ms) {
  const rows = [], t0 = Date.now()
  while (Date.now() - t0 < ms) {
    const r = await b.ev(PAGE)
    if (r.key) {
      const id = r.key.split(':')[1]
      const [s, h, im] = await Promise.all(['sync', 'snapshot', 'history-import'].map((x) => fetch(`${origin}${API}/${id}/${x}`).then((y) => y.json())))
      r.server = { sync: s.request && s.request.state, coverage: h.history && h.history.coverage_status, importState: im.state }
    }
    rows.push({ t: Date.now() - t0, ...r }); await sleep(100)
  }
  return rows
}

const b = await launch()
try {
  await b.viewport('desktop'); await b.media(false)

  // ── refused token ──
  await fresh(b, url, 'journey'); await b.ev(PROBE)
  const s0 = await b.ev(START)
  check('panel appears only when the token step opens, starting at "idle"', !s0.before.shown && s0.after.shown && s0.after.verify === 'idle', s0)
  await b.ev(SUBMIT('decline-this-token-aaaaaaaaaaaa'))
  const dec = await watch(b, 3500)
  const verifying = dec.filter((r) => r.loading)
  check('verify spins exactly while the app is waiting on the server', verifying.length >= 10 && dec.every((r) => (r.verify === 'active') === r.loading), { samplesWaiting: verifying.length })
  const end = dec.at(-1)
  check('refused token: rail stops at Verify in red; nothing after it moves; no account is added', end.verify === 'failed' && dec.every((r) => r.connect === 'idle' && r.sync === 'idle' && r.history === 'idle' && r.setup === 'idle' && !r.known), end)
  check('refused token: status line says "Not connected" without repeating the form’s own alert', await b.ev(`document.querySelector('.pj-status').textContent`) === 'Not connected. The reason is shown in the form.')
  check('refused token: no spinner keeps running after the refusal', end.spinning === 0, { spinning: end.spinning })

  // ── retry with a valid token: the real lifecycle ──
  await b.ev(SUBMIT('proto-read-only-token-aaaaaaaaaa'))
  const ok = await watch(b, 14000)
  const firstDone = ok.find((r) => r.verify === 'done')
  check('retry: verify goes active again, then done only once the app has activated the new account', ok.some((r) => r.verify === 'active') && firstDone && firstDone.known && /^mtapi:/.test(firstDone.active), firstDone)
  check('sync never runs ahead of the app: the station equals the app’s own sync label', ok.filter((r) => r.appSync).every((r) => r.sync === ({ completed: 'done', partial: 'done', failed: 'failed' }[r.appSync] || r.appSync)), ok.filter((r) => r.appSync).map((r) => r.sync + '/' + r.appSync).filter((x, i, a) => a.indexOf(x) === i))
  check('sync is never shown completed before the server completed it', ok.every((r) => r.sync !== 'done' || r.server?.sync === 'completed'))
  check('history is never shown imported before the server finished it (coverage complete or import finished)', ok.every((r) => r.history !== 'done' || (r.server && ((r.server.coverage !== 'pending' && r.server.coverage !== 'in_progress') || ['imported', 'empty', 'limited'].includes(r.server.importState)))))
  const seq = ok.map((r) => r.sync).filter((x, i, a) => a.indexOf(x) === i)
  check('sync moved through the server’s states in order', JSON.stringify(seq.filter((x) => x !== 'idle')) === JSON.stringify(['queued', 'running', 'done'].filter((x) => seq.includes(x))) && seq.includes('done'), seq)
  check('history shows the server’s own closed-trade count while importing', ok.some((r) => r.history === 'active' && typeof r.trades === 'number'), ok.filter((r) => r.trades != null).map((r) => r.trades).filter((x, i, a) => a.indexOf(x) === i))

  // ── setup: the rail follows the setup sheet's own step line ──
  const su = await b.ev(`(async()=>{const tap=s=>{const e=document.querySelector(s);if(e)e.click();return!!e};
    const t=performance.now();while(!document.querySelector('#setup-sheet [data-act="import"],#setup-sheet [data-act="continueSetup"]')&&performance.now()-t<8000)await new Promise(r=>setTimeout(r,100));
    tap('#setup-sheet [data-act="import"]');await new Promise(r=>setTimeout(r,900));
    const t2=performance.now();while(!document.querySelector('#setup-sheet [data-act="continueSetup"]')&&performance.now()-t2<8000)await new Promise(r=>setTimeout(r,100));
    tap('#setup-sheet [data-act="continueSetup"]');await new Promise(r=>setTimeout(r,1500));
    return{line:(document.getElementById('setupStep')||{}).textContent,setup:__protoJourney.setup,step:__protoJourney.step,steps:__protoJourney.steps}})()`)
  const m = /(\d+) of (\d+)/.exec(su.line || '')
  check('setup station shows the sheet’s own step (i of n), not a timer', m && su.setup === 'active' && su.step === +m[1] && su.steps === +m[2], su)

  // ── at rest ──
  await b.ev(`(async()=>{const c=document.querySelector('#setup-sheet [data-act="later"]');if(c)c.click();await new Promise(r=>setTimeout(r,600))})()`)
  await b.ev(`window.__ppRoot='#pjJourney'`)
  const idle = await b.ev(IDLE)
  check('at rest: no frame loop from the prototype and no spinner in the panel', idle.protoRafCallsIn1s === 0 && idle.running === 0, idle)
  result.perf.idle = idle; result.perf.longFramesMs = await b.ev('window.__pp.loaf')

  // ── accessibility ──
  const a11y = await b.ev(`(()=>{const p=document.getElementById('pjJourney');const btn=p.querySelector('.pj-hide');btn.focus();
    return{region:p.getAttribute('aria-label'),status:p.querySelector('[role="status"]')?.getAttribute('aria-live'),svgHidden:p.querySelector('svg').getAttribute('aria-hidden'),hideFocus:document.activeElement===btn,hideName:btn.getAttribute('aria-label')}})()`)
  check('panel: labelled region, polite status line, decorative SVG hidden, focusable named Hide button', a11y.region && a11y.status === 'polite' && a11y.svgHidden === 'true' && a11y.hideFocus && a11y.hideName, a11y)

  // ── reduced motion ──
  await b.media(true); await fresh(b, url, 'journey')
  await b.ev(START); await b.ev(SUBMIT('proto-read-only-token-aaaaaaaaaa'))
  const rm = await watch(b, 6500)
  check('reduced motion: same states, no spinner, no drawing', rm.some((r) => r.verify === 'active') && rm.some((r) => r.verify === 'done') && rm.every((r) => r.spinning === 0)
    && await b.ev(`[...document.querySelectorAll('#pjJourney *')].every(e=>e.getAnimations().length===0)`), rm.map((r) => r.verify + '/' + r.sync).filter((x, i, a) => a.indexOf(x) === i))
  await b.media(false)

  // ── recordings (real time: the server's timing is part of what is shown) ──
  const scene = async (kind, file, token, seconds) => {
    await b.viewport(kind); await fresh(b, url, 'journey', 2600)
    const rec = await b.record(1); await sleep(500)
    await b.ev(START); await sleep(600)
    const tGo = rec.now(); await b.ev(SUBMIT(token)); await sleep(seconds * 1000)
    if (!/decline/.test(token)) {
      await b.tap('#setup-sheet [data-act="import"]').catch(() => null); await sleep(2500)
      await b.tap('#setup-sheet [data-act="continueSetup"]').catch(() => null); await sleep(2000)
    }
    const shots = await rec.stop(); const info = writeWebm(shots, path.join(out, file))
    info.stills = stills(shots, [[tGo + 0.8, 'verifying'], [tGo + 2.6, 'connected'], [tGo + 5, 'sync'], [tGo + seconds - 0.3, 'later']], path.join(out, `still-${kind}-${/decline/.test(token) ? 'refused' : 'ok'}-`))
    result.recordings.push({ file, viewport: kind, token: /decline/.test(token) ? 'refused' : 'accepted', ...info }); console.log('recorded', file, info.seconds + 's')
  }
  await scene('desktop', 'onboarding-desktop.webm', 'proto-read-only-token-aaaaaaaaaa', 11)
  await scene('desktop', 'onboarding-desktop-refused.webm', 'decline-this-token-aaaaaaaaaaaa', 3)
  await scene('mobile', 'onboarding-mobile.webm', 'proto-read-only-token-aaaaaaaaaa', 11)
} finally { await b.close() }
finish()

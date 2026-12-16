// Synthetic preview only. See docs/design/VISUAL_IDENTITY_PRESERVATION.md.
// Canonical entry point. Claude's v2 scans and controls share one rendering pass
// with component-specific checks. Only the exact audit can classify exceptions.
import { createRequire } from 'node:module'
import { spawnSync } from 'node:child_process'
const require = createRequire(import.meta.url)
const __dirname = import.meta.dirname
const { chromium, webkit } = require('playwright')
const fs = require('node:fs')
const path = require('node:path')
const { createHash } = require('node:crypto')
const assert = require('node:assert/strict')
const [fonts, output, ...heads] = process.argv.slice(2)
if (!output || heads.length < 2 || heads.some(h => !/^[a-f0-9]{40}$/.test(h))) {
  throw Error('Expected @fontsource directory, new output directory, full baseline and candidate SHAs')
}
assert(['chromium','webkit'].includes(process.env.VISUAL_ENGINE || 'chromium'))
const isWebKit = process.env.VISUAL_ENGINE === 'webkit'
const engine = isWebKit ? webkit : chromium
const hash = value => createHash('sha256').update(value).digest('hex')
// Claude v2 asset set. Capture and audit are a single run of visual_state_gate.py.
const manifest = fs.readFileSync(path.join(__dirname, '../../docs/qa-evidence/hybrid-ui-integration/gate/font-assets.json'), 'utf8')
const pinned = JSON.parse(manifest)
const assets = new Map()
let css = ''
for (const [pkg,version] of Object.entries(pinned.packages)) {
  const family = pkg.split('/')[1]
  const dir = path.join(fonts, family)
  assert.equal(JSON.parse(fs.readFileSync(path.join(dir, 'package.json'))).version, version)
  for (const [file,digest] of Object.entries(pinned.files)) {
    if (!file.startsWith(family + '-')) continue
    const bytes = fs.readFileSync(path.join(dir,'files',file))
    assert.equal(hash(bytes),digest,file)
    assets.set(file,bytes)
    const name = family === 'inter' ? 'Inter' : 'JetBrains Mono'
    const weight = file.split('-').at(-2)
    css += `@font-face{font-family:'${name}';font-weight:${weight};src:url(https://fonts.gstatic.com/${file}) format('woff2')}`
  }
}
assert.equal(assets.size,8)
assets.set('fonts.css',Buffer.from(css))
const clock = '2026-12-12T16:00:00.000Z'
const sizes = [[360, 800], [390, 844], [834, 1112], [1440, 900]]
const selectors = {
  body: 'body', account: '#tbAcctName', identifier: '#tbAcctId', sync: '#tb-status',
  switcher: '#btnAccounts', bell: '#btnBell', avatar: '.tb-profile-inner', icon: '#btnBell svg',
  card: '#challengeBlock', heading: '#challengeTitle', disclosure: '#apiAlertCapability',
  symbol: '#mtApiPositions tbody td', lot: '#mtApiPositions tbody td.opt',
  status: '#guardianPill', summary: '#guardianSummary', sub: '#challengeSubTitle',
  nav: '.bnav-item', chart: '#equityPath', fill: '#equityFill'
}
for (const [key, selector] of Object.entries({amount:'.meter-value', badge:'.meter-status', bar:'.meter-bar', progress:'.meter-bar > span'})) {
  for (let i = 1; i <= 3; i++) selectors[key+i] = '#challengeBody .meters > .meter:nth-child(' + i + ') ' + selector
}
const NEGATIVE_CONTROLS = [
  ['token: --red lightened', ':root{--red:#f28b8b}', 'tokens'],
  ['component colour: meter figure', '.meter-value{color:#ffffff}', 'look'],
  ['existing pill look moved onto the unrelated check-time text', '.challenge-meta{border:1px solid currentColor;border-radius:999px;padding:3px 9px;font-weight:600}', 'look'],
  ['font swap: figures in generic monospace', '.meter-value{font-family:monospace}', 'look'],
  ['unlisted layout change: card padding', '.challenge{padding:24px}', 'layout'],
  ['C2 last-known dimming re-applied', '.meter-value{color:var(--t2)}.meter-bar{opacity:.55}', 'look']
]
function inspect(selectors) {
  // Adapted from Claude's visible-element scanner. Bind each occurrence to its DOM path.
  const LOOK = ['font-family', 'font-size', 'font-weight', 'font-style', 'color', 'letter-spacing', 'text-transform', 'text-decoration-line', 'background-color', 'background-image',
  'border-top-width', 'border-top-style', 'border-top-color', 'border-radius', 'box-shadow', 'opacity', 'filter', 'stroke', 'stroke-width', 'fill']
const LAYOUT = ['display', 'position', 'padding-top', 'padding-right', 'padding-bottom', 'padding-left', 'margin-top', 'margin-bottom', 'gap', 'order', 'flex-wrap']

  const looks = {}, boxes = {}
  const pathOf = el => {
    if (el.id) return '#' + el.id
    if (!el.parentElement) return el.localName
    return pathOf(el.parentElement) + '/' + el.localName + ':' + [...el.parentElement.children].indexOf(el)
  }
  for (const el of document.querySelectorAll('body, body *')) {
    const rect = el.getBoundingClientRect(), style = getComputedStyle(el)
    if (!rect.width || !rect.height || style.visibility === 'hidden' || style.display === 'none') continue
    const id = pathOf(el)
    for (const pseudo of ['', '::before', '::after']) {
      const cs = pseudo ? getComputedStyle(el, pseudo) : style
      if (pseudo && (!cs.content || ['none','normal'].includes(cs.content))) continue
      const key = id + pseudo
      if (key in looks) throw Error('Duplicate component path ' + key)
      const read = props => Object.fromEntries(props.map(p => [p,cs.getPropertyValue(p)]))
      looks[key] = read(LOOK)
      boxes[key] = read(LAYOUT)
      if (!pseudo) boxes[key].bounds = [rect.x,rect.y,rect.width,rect.height]
    }
  }

  const props = 'fontFamily fontSize fontWeight lineHeight letterSpacing textTransform color backgroundColor backgroundImage border borderRadius boxShadow padding fill stroke strokeWidth strokeLinecap opacity display'.split(' ')
  const styles = {}, layout = {}
  function read(key, el, pseudo) {
    const css = getComputedStyle(el, pseudo)
    styles[key] = Object.fromEntries(props.map(prop => [prop, css[prop]]))
    if (!pseudo) {
      const { x, y, width, height } = el.getBoundingClientRect()
      layout[key] = [x, y, width, height]
    }
  }
  for (const [key, selector] of Object.entries(selectors)) {
    const el = document.querySelector(selector)
    if (el) read(key, el)
  }
  read('indicator', document.querySelector('#tb-status'), '::before')
  const label = document.querySelector(selectors.lot)
  if (label) read('lotLabel', label, '::before')
  const root = getComputedStyle(document.documentElement)
  const tokens = Object.fromEntries([...root].filter(k => k.startsWith('--')).sort().map(k => [k,root.getPropertyValue(k)]))
  return { tokens, styles, layout, looks, boxes, overflow: document.documentElement.scrollWidth - innerWidth,
    dpr: devicePixelRatio, clock: new Date().toISOString(),
    header: document.querySelector('#tb-status').textContent,
    guardian: document.querySelector('#guardianPill')?.textContent,
    message: document.querySelector('#guardianSummary')?.innerText,
    meterText: [...document.querySelectorAll('#challengeBody .meter')].map(el => el.innerText),
    amounts: [...document.querySelectorAll('#challengeBody .meter-value')].map(el => el.textContent),
    disclosure: document.querySelector('#apiAlertCapability').textContent }
}
async function exercise(browser, side, size, scenario) {
  const origin = side !== 'pair' ? 'http://127.0.0.1:5360' : 'http://127.0.0.1:5361'
  const [width,height] = size
  const page = await browser.newPage({viewport:{width,height}, deviceScaleFactor:1, locale:'en-US',
    timezoneId:'UTC', reducedMotion:'reduce', serviceWorkers:'block'})
  const errors = [], payloads = {}
  let offline = false, disconnected = false, stale = false, successes = 0, failures = 0
  page.on('pageerror', e => errors.push(e.message))
  await page.clock.setFixedTime(new Date(clock))
  // Static snapshots drive refresh explicitly. A live five-second poll can replace
  // the measured nodes between DOM.querySelector and CSS.getPlatformFontsForNode.
  await page.addInitScript(() => {
    const interval = window.setInterval.bind(window)
    window.setInterval = (fn, ms, ...args) => interval(fn, ms >= 5000 ? 2147483647 : ms, ...args)
  })
  await page.route('**/*', async route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) {
      const file = url.hostname === 'fonts.googleapis.com' ? 'fonts.css' : url.hostname === 'fonts.gstatic.com' ? path.basename(url.pathname) : ''
      return assets.has(file) ? route.fulfill({body:assets.get(file), contentType:file.endsWith('css')?'text/css':'font/woff2',
        headers:{'access-control-allow-origin':'*'}}) : route.abort()
    }
    const kind = path.basename(url.pathname)
    if (!['progress','snapshot','connections'].includes(kind)) return route.continue()
    if (offline && kind === 'snapshot') { failures++; return route.abort() }
    const response = await route.fetch({maxRedirects:0})
    const json = await response.json()
    if (kind === 'snapshot') {
      assert(response.ok())
      successes++
      if (stale) {
        const ago = minutes => new Date(Date.parse(clock) - minutes*60000).toISOString()
        for (const item of Object.values(json.freshness)) {
          Object.assign(item,{status:'stale',is_stale:true,last_success_at:ago(14),last_attempt_at:ago(1)})
        }
        json.summary.fetched_at = ago(14)
      }
    }
    if (disconnected) {
      if (json.connection) json.connection.status = 'needs_reauth'
      for (const item of json.connections || []) if (item.card) item.card.status = 'needs_reauth'
    }
    // An explicit synthetic server fixture. The product must consume the status unchanged.
    if (scenario === 'critical' && kind === 'progress') {
      const daily = json.rows.find(r => r.id === 'daily_loss')
      Object.assign(daily, { status:'breached', status_label:'Breached', tone:'red', limit:'1500.00',
        remaining:'-140.25', ratio_percent:'109.4', fraction:1.0935 })
      daily.entered.value = '3'
    }
    payloads[kind] = hash(JSON.stringify(json))
    return route.fulfill({response,json})
  })
  const fixture = scenario === 'critical' ? 'positions' : scenario
  await page.goto(origin + '/app?preview=' + fixture)
  await page.waitForSelector(fixture === 'empty' ? '.overview-empty-title' : '#challengeBody .meter-status')
  await page.addStyleTag({content:'*,*::before,*::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}'})
  await page.evaluate(async () => { document.querySelector('#taliPreviewSwitcher').hidden = true; await document.fonts.ready })
  const cdp = isWebKit ? null : await page.context().newCDPSession(page)
  await cdp?.send('DOM.enable')
  await cdp?.send('CSS.enable')
  const refresh = () => page.evaluate(() => TaliMatchTrader.refreshSnapshot(activeAcct,{force:true}))
  async function record(state, label) {
    await page.waitForTimeout(450)
    await page.evaluate(async () => { await document.fonts.ready; window.scrollTo(0,0) })
    // Let the compositor paint the loaded faces before collecting either image.
    await page.screenshot({animations:"disabled"})
    const observed = await page.evaluate(inspect, selectors)
    assert.equal(observed.clock, clock)
    assert(observed.overflow <= 0)
    assert.deepEqual(errors, [])
    assert(payloads.connections)
    if (state !== 'empty') assert(payloads.progress && payloads.snapshot)
    if (state === 'empty') {
      assert.match(observed.header,/No account connected/i)
      assert.equal(observed.layout.card[2],0)
    }
    if (state === 'analytics') assert(observed.layout.chart[2] > 0)
    if (state === 'disconnected') assert.match(observed.header,/reconnect/i)
    if (stale) assert.match(observed.header,/delayed|14m/i)
    if (side === 'pair') {
      if (label) assert.match(observed.guardian,label)
      if (state === 'positions' || state === 'normal') {
        assert.match(observed.header,/synced/)
        assert.match(observed.meterText[1],/can still be lost today/)
        assert.match(observed.meterText[2],/before the account floor/)
      }
      if (state === 'critical' || state === 'critical-outage') {
        assert.match(observed.meterText[1], /Over today’s loss limit[.]/)
        assert.doesNotMatch(observed.meterText[1], /can still be lost today/)
      }
      if (stale || disconnected) assert.match(observed.message,/last known/i)
      if (state === 'positions' && width < 480) {
        const th = await page.locator('#mtApiPositions th').first().evaluate(el => {
          const s = getComputedStyle(el)
          return [s.fontFamily,s.fontSize,s.fontWeight,s.color]
        })
        const l = observed.styles.lotLabel
        assert.deepEqual([l.fontFamily,l.fontSize,l.fontWeight,l.color],th)
      }
      if (offline) {
        assert.equal(observed.header,'connection error')
        assert.equal(observed.styles.indicator.backgroundColor,'rgb(239, 118, 118)')
        assert.match(observed.message,/last known.*4417.*40s ago/i)
      }
    }
    const glyphs = {}
    const faces = await page.evaluate(() => [...document.fonts].filter(f => f.status === 'loaded').map(f => f.family+' '+f.weight).sort())
    assert(faces.some(name => name.startsWith('Inter')))
    if (observed.amounts.length && state !== 'analytics') assert(faces.some(name => name.includes('JetBrains')))
    if (cdp) {
      const {root} = await cdp.send('DOM.getDocument')
      for (const key of ['account','heading','sync','amount1','amount2','amount3','status','summary','disclosure','lot']) {
        const {nodeId} = await cdp.send('DOM.querySelector',{nodeId:root.nodeId,selector:selectors[key]})
        if (!nodeId || !observed.layout[key][2]) continue
        const {fonts} = await cdp.send('CSS.getPlatformFontsForNode',{nodeId})
        glyphs[key] = fonts.map(f => [f.postScriptName, f.glyphCount]).sort()
        assert(fonts.every(f => f.glyphCount > 0), key)
        assert(fonts.length && fonts.every(f => f.isCustomFont && /^(Inter|JetBrainsMono)-/.test(f.postScriptName)), key)
      }
      assert(glyphs.account && Object.keys(observed.tokens).length)
      if (!['empty','analytics'].includes(state)) assert(glyphs.heading)
      if (state !== 'analytics') assert.equal(Object.keys(glyphs).filter(k => k.startsWith('amount')).length, observed.amounts.length)
    }
    const stem = path.join(output, [width,state,side].join('-'))
    const png = await page.screenshot({path:stem+'.png',animations:'disabled'})
    const full = await page.screenshot({path:stem+'-full.png',fullPage:true,animations:'disabled'})
    const conditions = {width,height,scenario,state,engine:engine.name(),browser:browser.version(),clock,dpr:observed.dpr,
      fontManifest:hash(manifest),payloads:{...payloads},offline,disconnected,stale}
    fs.writeFileSync(stem+'.json',JSON.stringify({...observed,conditions,glyphs,faces,png:hash(png),full:hash(full)},null,2))
    console.log(width,state,side,observed.header,observed.guardian || '-')
    if (side === 'main' && width === 390 && state === 'positions') {
      const checks = []
      const probes = [['--red'],['amount2','color'],['#challengeMeta','border-radius'],
        ['amount2','fontFamily'],['card','padding'],['bar2','opacity']]
      for (const [i,[name,rule]] of NEGATIVE_CONTROLS.entries()) {
        const style = await page.addStyleTag({content:rule})
        const changed = await page.evaluate(inspect,selectors)
        const [key,prop] = probes[i]
        const get = x => i === 0 ? x.tokens[key] : i === 2 ? x.looks[key][prop] : x.styles[key][prop]
        assert.notDeepEqual(get(changed),get(observed),name)
        checks.push({name,key,prop,before:get(observed),after:get(changed)})
        await style.evaluate(el=>el.remove())
      }
      fs.writeFileSync(path.join(output,'mutations.json'),JSON.stringify(checks,null,2))
    }
    return observed
  }
  if (scenario === 'empty') await record('empty')
  else if (scenario === 'unconfirmed') await record('unknown',/^(Partly measured|Not measured)$/)
  else if (scenario === 'challenge') await record('normal',/^Within limits$/)
  else {
    const critical = scenario === 'critical'
    const initial = await record(critical?'critical':'positions',critical?/^Critical$/:/^Caution$/)
    const priorFailures = failures
    offline = true
    await refresh()
    const delayed = await record(critical?'critical-outage':'delayed',critical?/^Critical · last known$/:/^Caution · last known$/)
    assert(failures > priorFailures)
    assert.deepEqual(delayed.amounts,initial.amounts)
    for (const key of ['amount1','amount2','amount3','bar1','bar2','bar3']) {
      assert.deepEqual(delayed.styles[key],initial.styles[key],key)
    }
    if (!critical) {
      const before = successes
      offline = false
      await refresh()
      const recovered = await record('recovered',/^Caution$/)
      assert.deepEqual(recovered.amounts,initial.amounts)
      assert(successes > before)
      assert.match(recovered.header,/synced/)
      stale = true
      await refresh()
      await record('stale',/^Caution · last known$/)
      stale = false
      disconnected = true
      await page.evaluate(() => TaliMatchTrader.loadConnections())
      await refresh()
      await record('disconnected',/^Reconnect needed$/)
      disconnected = false
      await page.evaluate(()=>TaliMatchTrader.loadConnections())
      await refresh()
      await page.locator('.bnav-item[data-page=analytics]').evaluate(el=>el.click())
      await page.waitForSelector('#curveLabel')
      await page.waitForTimeout(850)
      await record('analytics')
    }
  }
  await page.close()
}
;(async () => {
  fs.mkdirSync(output)
  const browser = await engine.launch(isWebKit ? {executablePath:process.env.WEBKIT_EXECUTABLE} :
    {args:['--disable-partial-raster','--num-raster-threads=1','--disable-gpu']})
  try {
    const jobs = sizes.flatMap(size => ['positions','critical','challenge','unconfirmed','empty'].map(s => [size,s]))
    await Promise.all([1,2,3].map(async () => {
      while (jobs.length) {
        const [size,scenario] = jobs.shift()
        for (const side of ['main','repeat','pair']) await exercise(browser,side,size,scenario)
      }
    }))
  } finally { await browser.close() }
  const audit = spawnSync('python3',[path.join(__dirname,'visual_state_gate.py'),output,...heads],{stdio:'inherit'})
  if (audit.error) throw audit.error
  process.exitCode = audit.status ?? 1
})().catch(error => { console.error(error); process.exitCode = 1 })

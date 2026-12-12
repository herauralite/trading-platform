// Synthetic preview only. See docs/design/VISUAL_IDENTITY_PRESERVATION.md.
const { chromium } = require('playwright')
const fs = require('node:fs')
const path = require('node:path')
const { createHash } = require('node:crypto')
const assert = require('node:assert/strict')
const [fonts, output] = process.argv.slice(2)
const hash = value => createHash('sha256').update(value).digest('hex')
const manifest = fs.readFileSync(path.join(__dirname, '../../docs/qa-evidence/hybrid-ui-integration/gate/fonts.sha256'), 'utf8')
const assets = new Map()
for (const line of manifest.trim().split('\n')) {
  const [digest, file] = line.split(/\s+/)
  const bytes = fs.readFileSync(path.join(fonts, file))
  assert.equal(hash(bytes), digest, file)
  assets.set(file, bytes)
}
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
function inspect(selectors) {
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
  return { tokens, styles, layout, overflow: document.documentElement.scrollWidth - innerWidth,
    dpr: devicePixelRatio, clock: new Date().toISOString(),
    header: document.querySelector('#tb-status').textContent,
    guardian: document.querySelector('#guardianPill')?.textContent,
    message: document.querySelector('#guardianSummary')?.innerText,
    meterText: [...document.querySelectorAll('#challengeBody .meter')].map(el => el.innerText),
    amounts: [...document.querySelectorAll('#challengeBody .meter-value')].map(el => el.textContent),
    disclosure: document.querySelector('#apiAlertCapability').textContent }
}
async function exercise(browser, side, size, scenario) {
  const origin = side === 'main' ? 'http://127.0.0.1:5360' : 'http://127.0.0.1:5361'
  const [width,height] = size
  const page = await browser.newPage({viewport:{width,height}, deviceScaleFactor:1, locale:'en-US',
    timezoneId:'UTC', reducedMotion:'reduce', serviceWorkers:'block'})
  const errors = [], payloads = {}
  let offline = false, disconnected = false
  page.on('pageerror', e => errors.push(e.message))
  await page.clock.setFixedTime(new Date(clock))
  await page.route('**/*', async route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) {
      const file = url.hostname === 'fonts.googleapis.com' ? 'fonts.css' : url.hostname === 'fonts.gstatic.com' ? path.basename(url.pathname) : ''
      return assets.has(file) ? route.fulfill({body:assets.get(file), contentType:file.endsWith('css')?'text/css':'font/ttf',
        headers:{'access-control-allow-origin':'*'}}) : route.abort()
    }
    const kind = path.basename(url.pathname)
    if (!['progress','snapshot','connections'].includes(kind)) return route.continue()
    if (offline && kind === 'snapshot') return route.abort()
    const response = await route.fetch({maxRedirects:0})
    const json = await response.json()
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
  await page.waitForSelector('#challengeBody .meter-status')
  await page.evaluate(async () => { document.querySelector('#taliPreviewSwitcher').hidden = true; await document.fonts.ready })
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('DOM.enable')
  await cdp.send('CSS.enable')
  const refresh = () => page.evaluate(() => TaliMatchTrader.refreshSnapshot(activeAcct,{force:true}))
  async function record(state, label) {
    await page.waitForTimeout(450)
    await page.evaluate(async () => { await document.fonts.ready; window.scrollTo(0,0) })
    const observed = await page.evaluate(inspect, selectors)
    assert.equal(observed.clock, clock)
    assert.equal(observed.overflow, 0)
    assert.deepEqual(errors, [])
    assert(payloads.progress && payloads.snapshot && payloads.connections)
    if (side === 'pair') {
      assert.match(observed.guardian,label)
      if (offline) {
        assert.equal(observed.header,'connection error')
        assert.equal(observed.styles.indicator.backgroundColor,'rgb(239, 118, 118)')
        assert.match(observed.message,/last known.*4417.*40s ago/i)
      }
    }
    const {root} = await cdp.send('DOM.getDocument')
    const glyphs = {}
    for (const key of ['account','heading','sync','amount1','amount2','amount3','status','summary','disclosure','lot']) {
      const {nodeId} = await cdp.send('DOM.querySelector',{nodeId:root.nodeId,selector:selectors[key]})
      if (!nodeId || !observed.layout[key][2]) continue
      const {fonts} = await cdp.send('CSS.getPlatformFontsForNode',{nodeId})
      glyphs[key] = fonts.map(f => f.postScriptName).sort()
      assert(fonts.length && fonts.every(f => f.isCustomFont && /^(Inter|JetBrainsMono)-/.test(f.postScriptName)), key)
    }
    assert(glyphs.heading && glyphs.account && Object.keys(observed.tokens).length)
    assert.equal(Object.keys(glyphs).filter(k => k.startsWith('amount')).length, observed.amounts.length)
    const stem = path.join(output, [width,state,side].join('-'))
    const png = await page.screenshot({path:stem+'.png',animations:'disabled'})
    const conditions = {width,height,scenario,state,browser:browser.version(),clock,dpr:observed.dpr,
      fontManifest:hash(manifest),payloads:{...payloads},offline,disconnected}
    fs.writeFileSync(stem+'.json',JSON.stringify({...observed,conditions,glyphs,png:hash(png)},null,2))
    console.log(width,state,side,observed.header,observed.guardian || '-')
    return observed
  }
  if (scenario === 'unconfirmed') await record('unknown',/^(Partly measured|Not measured)$/)
  else if (scenario === 'challenge') await record('normal',/^Within limits$/)
  else {
    const critical = scenario === 'critical'
    const initial = await record(critical?'critical':'positions',critical?/^Critical$/:/^Caution$/)
    offline = true
    await refresh()
    const delayed = await record(critical?'critical-outage':'delayed',critical?/^Critical · last known$/:/^Caution · last known$/)
    if (side === 'pair') assert.deepEqual(delayed.amounts,initial.amounts)
    if (!critical) {
      offline = false
      await refresh()
      const recovered = await record('recovered',/^Caution$/)
      assert.deepEqual(recovered.amounts,initial.amounts)
      disconnected = true
      await page.evaluate(() => TaliMatchTrader.loadConnections())
      await refresh()
      await record('disconnected',/^Reconnect needed$/)
    }
  }
  await page.close()
}
;(async () => {
  fs.mkdirSync(output,{recursive:true})
  const browser = await chromium.launch()
  try {
    const jobs = sizes.flatMap(size => ['positions','critical','challenge','unconfirmed'].map(s => [size,s]))
    await Promise.all([1,2,3].map(async () => {
      while (jobs.length) {
        const [size,scenario] = jobs.shift()
        for (const side of ['main','pair']) await exercise(browser,side,size,scenario)
      }
    }))
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode = 1 })

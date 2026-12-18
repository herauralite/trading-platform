// Browser-flow test for Telegram Mini App sign-in on the served dashboard (dist/app.html).
//
// Loads the BUILT page in jsdom at https://www.talitrade.com/app with Telegram's launch fragment
// (#tgWebAppData=…&tgWebAppVersion=…&tgWebAppPlatform=…) and a scripted fake backend. The launch data
// is synthetic: its hash is not a real Telegram signature (the client never verifies it; the server
// does, see backend/tests/test_telegram_webapp_auth.py). No network, Telegram or real identities.
//
// What this is not: a real Telegram client or WebView. Real Mini App acceptance needs a test bot.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import jsdomPkg from 'jsdom'
const { JSDOM, VirtualConsole } = jsdomPkg

const dist = path.resolve(process.argv[2] || path.join(path.dirname(fileURLToPath(import.meta.url)), '../dist'))
const rawHtml = fs.readFileSync(path.join(dist, 'app.html'), 'utf8')
const html = rawHtml
  .replace(/<script src="(\/tali-[a-z-]+\.js)"><\/script>/g, (_m, src) => `<script>${fs.readFileSync(path.join(dist, src), 'utf8')}</script>`)
  .replace(/<script[^>]*src="https?:[^"]*"[^>]*><\/script>/g, '')

const USER_A = '900000201'
const USER_B = '900000202'
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const results = []
function check(name, cond, detail = '') {
  results.push(!!cond)
  console.log((cond ? 'PASS ' : 'FAIL ') + name + (cond ? '' : '  [' + String(detail).slice(0, 300) + ']'))
}
function section(title) { console.log('\n== ' + title + ' ==') }

function initData(userId = USER_A) {
  const p = new URLSearchParams({ query_id: 'AAEsynthetic', user: JSON.stringify({ id: Number(userId), first_name: 'Synthetic' }),
    auth_date: String(Math.floor(Date.now() / 1000)), signature: 'c3ludGhldGlj', hash: 'ab'.repeat(32) })
  return p.toString()
}
function launchFragment(data, extra = 'tgWebAppVersion=8.0&tgWebAppPlatform=ios') {
  return '#tgWebAppData=' + encodeURIComponent(data) + (extra ? '&' + extra : '')
}

function makeBackend(opts = {}) {
  const db = { requests: [], exchange: opts.exchange || 'ok', exchanges: 0, sessions: { 'session-A': USER_A, 'session-B': USER_B } }
  const json = (status, body) => ({ ok: status < 300, status, headers: { get: () => 'application/json' }, json: async () => body, text: async () => JSON.stringify(body) })
  async function handle(url, init = {}) {
    const u = new URL(url); const p = u.pathname; const method = init.method || 'GET'
    const auth = (init.headers || {}).Authorization || ''
    db.requests.push({ method, path: p + u.search, url: String(url), auth, body: init.body || null })
    if (p === '/auth/telegram/config') return json(200, { authMode: 'oidc', oidcEnabled: true, oidcClientId: '123456', oidcAuthorizeUrl: 'https://oauth.telegram.org/auth',
      botUsername: 'TaliTradeBot', canonicalBotUsername: 'TaliTradeBot', loginDomain: 'www.talitrade.com', canonicalLoginDomain: 'www.talitrade.com', hasBotToken: true, webAppAuth: true })
    if (p === '/auth/telegram/webapp') {
      db.exchanges++
      const mode = await (typeof db.exchange === 'function' ? db.exchange(db.exchanges) : db.exchange)
      if (mode === 'network') throw new TypeError('Failed to fetch')
      if (mode === 'replayed') return json(401, { detail: 'Telegram Mini App sign-in was not accepted', reason: 'webapp_replayed' })
      if (mode === 'signature') return json(401, { detail: 'Telegram Mini App sign-in was not accepted', reason: 'webapp_signature' })
      const uid = JSON.parse(new URLSearchParams(JSON.parse(init.body).init_data).get('user')).id
      return json(200, { ok: true, founderBeta: !!opts.founderBeta, access_token: 'session-' + (String(uid) === USER_A ? 'A' : 'B'), token_type: 'bearer',
        user: { telegramUserId: String(uid), firstName: 'Synthetic' }, accounts: [] })
    }
    const token = auth.replace(/^Bearer /, '')
    if (p === '/discipline/founder-access') return json(opts.gate || 404, { allowed: opts.gate === 200 })
    if (p === '/auth/telegram' && opts.interrupt) throw new TypeError('offline')
    if (p === '/auth/telegram') return json(200, { ok: true, access_token: 'session-A', user: { telegramUserId: USER_A } })
    if (p === '/auth/me') {
      if (opts.meDown) throw new TypeError('Failed to fetch')
      const uid = db.sessions[token]
      if (!uid) return json(401, { detail: 'Session token expired' })
      return json(200, { user: { telegram_user_id: uid, first_name: uid === USER_A ? 'Synthetic' : 'Zebulonprior' }, accounts: [] })
    }
    if (p === '/extension/news') return json(200, { events: [] })
    if (p.startsWith('/connectors/matchtrader-api/connections')) return json(200, { service: { accepting_connections: false }, connections: [] })
    return json(404, { detail: 'Not Found' })
  }
  return { db, handle }
}

async function boot(backend, { fragment = '', stored = null, wait = 1200, sdk = null, extraStorage = {}, missingHelper = false } = {}) {
  const errors = []
  const vc = new VirtualConsole()
  vc.on('jsdomError', (e) => errors.push(String(e.message || e).slice(0, 200)))
  const dom = new JSDOM(missingHelper ? html.replace(/<script>\/\* Telegram Mini App launch handling[\s\S]*?<\/script>/,'') : html, { url: 'https://www.talitrade.com/app' + fragment, runScripts: 'dangerously', virtualConsole: vc, pretendToBeVisual: true,
    beforeParse(window) {
      window.__TALI_CONFIG__ = { apiBase: 'https://api.talitrade.com' }
      window.fetch = backend.handle
      if (sdk) window.Telegram = { WebApp: sdk }
      if (stored) {
        window.localStorage.setItem('tali_session_token_v1', stored.token)
        window.localStorage.setItem('tali_user_v1', JSON.stringify({ telegramUserId: stored.uid, telegram_user_id: stored.uid, firstName: 'Zebulonprior' }))
        window.sessionStorage.setItem('tali_tg_done', '1')
      }
      for (const [k, v] of Object.entries(extraStorage)) window.localStorage.setItem(k, v)
      window.matchMedia = window.matchMedia || (() => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} }))
      window.scrollTo = () => {}
      window.ResizeObserver = window.ResizeObserver || class { observe() {} disconnect() {} }
      window.LightweightCharts = { CrosshairMode: { Normal: 0 }, createChart: () => ({ addLineSeries: () => ({ setData() {}, update() {}, setMarkers() {}, applyOptions() {} }),
        addCandlestickSeries: () => ({ setData() {}, update() {}, setMarkers() {}, applyOptions() {} }), applyOptions() {}, timeScale: () => ({ getVisibleLogicalRange: () => null, setVisibleLogicalRange() {}, fitContent() {} }) }) }
    } })
  await sleep(wait)
  const w = dom.window
  const el = (id) => w.document.getElementById(id)
  return {
    w, errors, db: backend.db,
    gateShown: () => el('gate').style.display !== 'none',
    token: () => w.localStorage.getItem('tali_session_token_v1'),
    error: () => (el('gate-tg-error').style.display !== 'none' ? el('gate-tg-error').textContent : ''),
    visible: (id) => !!el(id) && el(id).style.display !== 'none',
    storageDump: () => JSON.stringify({ l: Object.entries(w.localStorage), s: Object.entries(w.sessionStorage) }),
  }
}
const visibleText = (w) => { const b = w.document.body.cloneNode(true); b.querySelectorAll('script,style').forEach((n) => n.remove()); return b.textContent }
const exchangeCalls = (p) => p.db.requests.filter((r) => r.path === '/auth/telegram/webapp')
const privateCalls = (p, token) => p.db.requests.filter((r) => r.auth === 'Bearer ' + token && r.path !== '/auth/me')
const noLaunchDataLeaked = (p, data) => {
  const urls = p.db.requests.map((r) => r.url).join(' ')
  return !p.w.location.href.includes('tgWebAppData') && !urls.includes('tgWebAppData') && !urls.includes(encodeURIComponent(data).slice(0, 40)) &&
    !p.storageDump().includes('ababab') && !p.storageDump().includes('tgWebAppData')
}

section('fresh Mini App launch signs in automatically')
{
  const data = initData(USER_A)
  const p = await boot(makeBackend(), { fragment: launchFragment(data) })
  const calls = exchangeCalls(p)
  check('launch data is exchanged once with the API', calls.length === 1 && calls[0].method === 'POST', calls.length)
  check('the exact signed launch string is sent in the request body only', calls[0] && JSON.parse(calls[0].body).init_data === data && !calls[0].url.includes('?'))
  check('the workspace opens without a sign-in tap', !p.gateShown())
  check('the session issued for this Telegram user is stored', p.token() === 'session-A')
  check('launch parameters are removed from the address bar', p.w.location.hash === '' && p.w.location.pathname === '/app', p.w.location.href)
  check('launch data is not written to storage, URLs or requests other than the exchange', noLaunchDataLeaked(p, data), p.storageDump())
  check('no page errors', p.errors.length === 0, p.errors.join(' | '))
}

section('a prior session is never used on a Telegram launch, even for the same user')
for (const [label, prior] of [['another user', { token: 'session-B', uid: USER_B }], ['the same user', { token: 'session-A-old', uid: USER_A }]]) {
  const data = initData(USER_A)
  let release
  const backend = makeBackend({ exchange: () => new Promise((r) => { release = r }).then(() => 'ok') })
  const p = await boot(backend, { fragment: launchFragment(data), stored: prior, wait: 600,
    extraStorage: { tali_pref_active_acct: 'acct-of-B', 'tali_payout_acct-of-B': '{"target":1}', tali_pref_history: '{"filter":"all"}', tali_pref_compact: '1' } })
  check(`${label}: the prior session is removed before any request`, !p.db.requests.some((r) => r.auth === 'Bearer ' + prior.token), p.db.requests.map((r) => r.path + ' ' + r.auth).join(' | '))
  check(`${label}: no /auth/me or private read happens before the server verifies the launch`, !p.db.requests.some((r) => r.auth), p.db.requests.map((r) => r.path).join(' '))
  check(`${label}: while verifying, the gate covers the workspace and no name is shown`, p.gateShown() && !visibleText(p.w).includes('Zebulonprior'))
  check(`${label}: stored session and user are gone while verifying`, !p.token() && p.w.localStorage.getItem('tali_user_v1') === null)
  release()
  await sleep(800)
  check(`${label}: the server-issued session for the verified user opens the workspace`, exchangeCalls(p).length === 1 && p.token() === 'session-A' && !p.gateShown())
  if (prior.uid === USER_B) {
    check(`${label}: the previous user's remembered account choices are removed`, p.w.localStorage.getItem('tali_pref_active_acct') !== 'acct-of-B' && p.w.localStorage.getItem('tali_payout_acct-of-B') === null && p.w.localStorage.getItem('tali_pref_history') === null)
    check(`${label}: display preferences that are not account data stay`, p.w.localStorage.getItem('tali_pref_compact') === '1')
  } else {
    check(`${label}: the same user's remembered choices are kept`, p.w.localStorage.getItem('tali_payout_acct-of-B') === '{"target":1}')
  }
}

section('unusable launch data with a prior session: nothing restored, scrubbed, clear way forward')
{
  const big = 'user=' + encodeURIComponent(JSON.stringify({ id: Number(USER_A) })) + '&pad=' + 'x'.repeat(4200) + '&hash=' + 'ab'.repeat(32)
  const cases = [
    ['missing tgWebAppData', '#tgWebAppVersion=8.0&tgWebAppPlatform=ios'],
    ['malformed tgWebAppData only', '#tgWebAppData=' + encodeURIComponent('user=%7B%7D&hash=nothex')],
    ['duplicate tgWebAppData', '#tgWebAppData=' + encodeURIComponent(initData(USER_A)) + '&tgWebAppData=' + encodeURIComponent(initData(USER_B)) + '&tgWebAppVersion=8.0'],
    ['duplicate hash inside', '#tgWebAppData=' + encodeURIComponent(initData(USER_A) + '&hash=' + 'cd'.repeat(32))],
    ['oversized tgWebAppData', '#tgWebAppData=' + encodeURIComponent(big)],
    ['empty tgWebAppData', '#tgWebAppData=&keep=1'],
  ]
  for (const [label, fragment] of cases) {
    const p = await boot(makeBackend(), { fragment, stored: { token: 'session-B', uid: USER_B }, wait: 900 })
    check(`${label}: no request uses the prior session and nothing is exchanged`, !p.db.requests.some((r) => r.auth) && exchangeCalls(p).length === 0, p.db.requests.map((r) => r.path).join(' '))
    check(`${label}: the prior session is removed and the gate stays closed`, !p.token() && p.w.localStorage.getItem('tali_user_v1') === null && p.gateShown())
    check(`${label}: every tgWebApp parameter is scrubbed from the address bar`, !p.w.location.href.includes('tgWebApp'), p.w.location.href)
    check(`${label}: reopen-from-Telegram guidance and browser sign-in are shown, no resend`, /open it again from the TaliTrade bot/.test(p.error()) && !!p.w.document.getElementById('tgOidcBtn') && !p.visible('gate-miniapp-retry'), p.error())
  }
  const kept = await boot(makeBackend(), { fragment: '#tgWebAppData=' + encodeURIComponent('bad') + '&keep=1' })
  check('other fragment content is kept when launch parameters are scrubbed', kept.w.location.hash === '#keep=1', kept.w.location.hash)
}

section('a failed exchange never brings back the prior session')
{
  const p = await boot(makeBackend({ exchange: 'signature' }), { fragment: launchFragment(initData(USER_A)), stored: { token: 'session-B', uid: USER_B } })
  check('rejected: gate closed, no session, no request with the prior session', p.gateShown() && !p.token() && !p.db.requests.some((r) => r.auth))
  check('rejected: the reason is stated and browser sign-in is offered', /could not confirm/i.test(p.error()) && !!p.w.document.getElementById('tgOidcBtn'), p.error())
  const reload = await boot(makeBackend(), { stored: null })
  check('a reload after the scrubbed launch shows ordinary sign-in, with no session to restore', reload.gateShown() && !reload.token())
}

section('replayed or stale launch data is refused with a clear way forward')
{
  const p = await boot(makeBackend({ exchange: 'replayed' }), { fragment: launchFragment(initData(USER_A)) })
  check('the gate stays closed and no session is stored', p.gateShown() && !p.token())
  check('the message explains how to continue', /expired/i.test(p.error()) && /open it again from Telegram/i.test(p.error()), p.error())
  check('resending the same launch is not offered', !p.visible('gate-miniapp-retry'))
  check('browser sign-in is offered as the alternative', !!p.w.document.getElementById('tgOidcBtn'))
}

section('a network failure during the exchange can be retried')
{
  const backend = makeBackend({ exchange: (n) => (n === 1 ? 'network' : 'ok') })
  const p = await boot(backend, { fragment: launchFragment(initData(USER_A)), stored: { token: 'session-B', uid: USER_B } })
  check('the prior session is not used while the retry is offered', !p.token() && !p.db.requests.some((r) => r.auth))
  check('the gate stays closed with a retry and browser sign-in', p.gateShown() && p.visible('gate-miniapp-retry') && /could not be reached/i.test(p.error()) && !!p.w.document.getElementById('tgOidcBtn'), p.error())
  p.w.document.getElementById('gate-miniapp-retry').click()
  await sleep(900)
  check('retry signs in', exchangeCalls(p).length === 2 && p.token() === 'session-A' && !p.gateShown())
}

section('launch data from telegram-web-app.js is used when present')
{
  const data = initData(USER_A)
  const p = await boot(makeBackend(), { fragment: '#tgWebAppVersion=8.0&tgWebAppPlatform=android', sdk: { initData: data, platform: 'android' } })
  check('Telegram.WebApp.initData is exchanged', exchangeCalls(p).length === 1 && JSON.parse(exchangeCalls(p)[0].body).init_data === data && !p.gateShown())
}

section('blocked launch asset')
{
  const p=await boot(makeBackend(),{missingHelper:true,fragment:launchFragment(initData(USER_A)),stored:{token:'session-B',uid:USER_B}})
  check('missing helper prevents session restore and scrubs launch data',p.gateShown()&&!p.token()&&!p.w.location.hash&&!p.db.requests.some(r=>r.auth)&&exchangeCalls(p).length===0)
}

section('founder handoff')
{
  const p = await boot(makeBackend({ founderBeta: true }), { fragment: launchFragment(initData(USER_A)) })
  check('persist only verified session and keep legacy dashboard closed during handoff', p.token() === 'session-A' && p.gateShown() && !p.db.requests.some(r => r.auth))
}

section('founder fallback after reload')
{
  const stored = { token: 'session-A', uid: USER_A }
  const routed = (p) => p.gateShown() && p.db.requests.some(r => r.path === '/discipline/founder-access' && r.auth === 'Bearer session-A') &&
    !p.db.requests.some(r => r.path.startsWith('/connectors/') || r.path === '/extension/status')
  const r = await boot(makeBackend({ gate: 200 }), { stored })
  check('restored founder stays behind gate through handoff', routed(r))
  const w = await boot(makeBackend({ gate: 200 }))
  await w.w.onTelegramAuth({ id: Number(USER_A), hash: 'ab'.repeat(32), auth_date: 1 })
  check('widget login after reload uses founder gate before classic data', routed(w))
  const interrupted = await boot(makeBackend({ interrupt: true }))
  await interrupted.w.onTelegramAuth({ id: Number(USER_A), hash: 'ab'.repeat(32), auth_date: 1 })
  check('interrupted Telegram auth offers in-place retry', interrupted.visible('gate-tg-retry') && !interrupted.token())
  interrupted.w.document.getElementById('gate-tg-retry').click()
  await sleep(50)
  check('retry restores sign-in without reload', !interrupted.visible('gate-tg-retry') && !!interrupted.w.document.getElementById('tgOidcBtn'))
  const down = await boot(makeBackend({ gate: 503 }), { stored })
  check('gate outage allows retry without legacy data', routed(down) && down.visible('gate-session-retry'))
  const draft = await boot(makeBackend({ gate: 200 }), { stored, fragment: '?view=classic' })
  check('old setup draft still accessible', !draft.gateShown() && !draft.db.requests.some(r => r.path === '/discipline/founder-access'))
}

section('ordinary browser visits are unchanged')
{
  const p = await boot(makeBackend())
  check('no Mini App exchange and the normal sign-in is shown', exchangeCalls(p).length === 0 && p.gateShown() && !!p.w.document.getElementById('tgOidcBtn') && p.error() === '', p.error())
  const r = await boot(makeBackend(), { stored: { token: 'session-A', uid: USER_A } })
  check('a stored browser session is restored as before', exchangeCalls(r).length === 0 && !r.gateShown())
}

const failed = results.filter((x) => !x).length
console.log(`\n${results.length - failed}/${results.length} checks passed`)
process.exit(failed ? 1 : 0)

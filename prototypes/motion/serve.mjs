// Local server for the isolated motion prototypes. Nothing here is deployed or part of the product.
//
//   node prototypes/motion/serve.mjs                   -> http://127.0.0.1:5400/
//   PROTO_PORT=5401 node prototypes/motion/serve.mjs
//
// It serves the real, unmodified frontend/public/app.html and landing.html (one exception, landing prototypes only:
// the Earth loop's pause hook, see /landing below) and, only for a page opened with
// ?proto=<name>, adds that prototype's proto.css and proto.js from prototypes/motion/<name>/. The API is the local
// dashboard preview (frontend/preview/fixtures.mjs: synthetic accounts only) plus three prototype scenarios:
//   accounts  four synthetic accounts from the preview fixtures, for the account sheet
//   alerts    one synthetic extension account with risk alerts and upcoming news, for the notification drawer
//   journey   no account until a token is submitted; then a scripted server lifecycle (verify, sync queued,
//             running, completed, history import, setup) so the real onboarding code moves through real states.
//             A token containing "decline" is refused, to show the failure path.
// Listens on 127.0.0.1 only. No broker, Telegram or production API is contacted.
import http from 'node:http'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { SCENARIOS, createPreviewBackend } from '../../frontend/preview/fixtures.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const pub = path.resolve(here, '../../frontend/public')
const port = Number(process.env.PROTO_PORT || 5400)
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png', '.ico': 'image/x-icon', '.json': 'application/json', '.webmanifest': 'application/manifest+json', '.webm': 'video/webm', '.jpg': 'image/jpeg' }
const protos = () => fs.readdirSync(here).filter((d) => fs.existsSync(path.join(here, d, 'proto.js')))
const iso = (ms) => new Date(ms).toISOString()
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const ok = (body, status = 200) => ({ status, body })

// ── accounts: several preview accounts behind one sign-in ──
function accountsScenario() {
  const parts = ['challenge', 'positions', 'reset-confirm'].map((n) => createPreviewBackend(n))
  const owner = new Map(); parts.forEach((b) => b.accounts.forEach((a) => owner.set(a.id, b)))
  return {
    async handle(method, pq, body) {
      const p = new URL(pq, 'http://x').pathname
      if (p === '/connectors/matchtrader-api/connections' && method === 'GET') {
        const lists = await Promise.all(parts.map((b) => b.handle('GET', pq, '')))
        return ok({ ...lists[0].body, connections: lists.flatMap((l) => l.body.connections || []) })
      }
      if (p === '/account-setup/profiles') {
        const lists = await Promise.all(parts.map((b) => b.handle('GET', pq, '')))
        return ok({ profiles: lists.flatMap((l) => l.body.profiles || []) })
      }
      const m = /\/(?:connections)\/(\d+)/.exec(p)
      if (m && owner.has(Number(m[1]))) return owner.get(Number(m[1])).handle(method, pq, body)
      return parts[0].handle(method, pq, body)
    },
  }
}

// ── alerts: one extension (legacy) account with risk alerts, plus upcoming economic events ──
function alertsScenario() {
  const t0 = Date.now(), acct = 'PROTO-4417'
  let extra = []   // alerts added later with POST /__proto/alert (to show a critical alert arriving live)
  const row = (pct, limit) => ({ pct, used: pct * limit / 100, combined: pct * limit / 100, limit, remaining: limit - pct * limit / 100, applicable: true })
  const status = () => ({ count: 1, stale_accounts: {}, accounts: { [acct]: {
    accountId: acct, accountType: '2step_eval', accountSize: 50000, balance: 50840.25, equity: 50612.1, profit: -228.15, hasPositions: true, openPositionCount: 2,
    freshness: { age_seconds: 4, ttl_seconds: 600 }, last_sync: iso(Date.now() - 4000),
    riskPerTradeIdea: row(62, 500), dailyLoss: row(84, 2500), overallLoss: row(41, 5000),
    alerts: [{ id: 'a-daily', level: 'warn', message: 'Daily loss at 84% of the limit', detail: '$2,100 of $2,500 used today', updated_at: iso(t0 - 6 * 60000) },
      { id: 'a-news', level: 'info', message: 'Open position into a high-impact release', detail: 'XAUUSD is open into US CPI', symbol: 'XAUUSD', updated_at: iso(t0 - 22 * 60000) }, ...extra] } } })
  const news = () => ({ events: [
    { id: 'n1', title: 'US CPI (YoY)', currency: 'USD', impact: 'High', start_at: iso(Date.now() + 12 * 60000), time: '13:30', forecast: '2.9%' },
    { id: 'n2', title: 'FOMC Member Speaks', currency: 'USD', impact: 'Medium', start_at: iso(Date.now() + 48 * 60000), time: '14:15' },
    { id: 'n3', title: 'ECB Press Conference', currency: 'EUR', impact: 'High', start_at: iso(Date.now() + 190 * 60000), time: '16:45', forecast: '' },
    { id: 'n4', title: 'UK GDP (MoM)', currency: 'GBP', impact: 'Medium', start_at: iso(Date.now() + 26 * 60 * 60000), time: '07:00', forecast: '0.1%' }] })
  return {
    addCritical() { extra = [{ id: 'a-crit-' + Date.now(), level: 'critical', message: 'Daily loss limit almost reached', detail: '$2,410 of $2,500 used (96%)', updated_at: iso(Date.now()) }, ...extra] },
    async handle(method, pq) {
      const p = new URL(pq, 'http://x').pathname
      if (p === '/auth/me') return ok({ user: { telegram_user_id: '424242', first_name: 'Preview' }, accounts: [{ accountId: acct, accountType: '2step_eval', accountSize: 50000, label: '$50K 2-Step (synthetic)', is_primary: true, is_active: true }] })
      if (p === '/extension/status') return ok(status())
      if (p === '/extension/news') return ok(news())
      if (p.startsWith('/connectors/matchtrader-api/connections')) return ok({ service: { connect_enabled: true, accepting_connections: true, worker: true, secure_storage: true }, connections: [] })
      if (p === '/account-setup/profiles') return ok({ profiles: [] })
      return createPreviewBackend('empty').handle(method, pq, '')
    },
  }
}

// ── journey: a scripted server lifecycle for connecting an account ──
function journeyScenario() {
  const inner = createPreviewBackend('challenge')   // account 7, used once "connected"
  const id = 7
  let connectedAt = null, profile = { version: 0, profile: null }
  const since = () => (connectedAt == null ? -1 : Date.now() - connectedAt)
  const syncReq = () => {
    const t = since(), base = { id: 9, resources: {}, requested_at: iso(connectedAt) }
    if (t < 2200) return { ...base, state: 'queued', pending: true }
    if (t < 5200) return { ...base, state: 'running', pending: true, started_at: iso(connectedAt + 2200) }
    return { ...base, state: 'completed', pending: false, started_at: iso(connectedAt + 2200), finished_at: iso(connectedAt + 5200) }
  }
  return {
    async handle(method, pq, bodyText) {
      const u = new URL(pq, 'http://x'), p = u.pathname
      const BASE = '/connectors/matchtrader-api/connections'
      if (p === BASE && method === 'GET') {
        const r = await inner.handle('GET', pq, '')
        if (connectedAt == null) return ok({ ...r.body, connections: [] })
        if (since() < 5200) r.body.connections.forEach((c) => { c.card.last_synced_at = null; c.card.balance = null })
        return r
      }
      if (p === BASE && method === 'POST') {
        const token = String(JSON.parse(bodyText || '{}').token || '')
        await sleep(1700)                                            // the server verifies the token with the broker
        if (/decline/i.test(token)) return ok({ detail: 'The broker did not accept this token. Check that it is a read-only Trader API token and try again. (Prototype: refused on purpose.)' }, 422)
        connectedAt = Date.now()
        const card = (await inner.handle('GET', BASE, '')).body.connections[0].card
        return ok({ connection: { id, status: 'active' }, card: { ...card, last_synced_at: null, balance: null }, sync_request: syncReq(), initial_backfill: { resources: ['closed_positions'] }, timings: { verify_ms: 1700 } }, 201)
      }
      if (connectedAt == null && p.startsWith(BASE + '/')) return ok({ detail: 'Connection not found' }, 404)
      if (p === `${BASE}/${id}/sync`) return ok(method === 'POST' ? { accepted: true, already_pending: true, request: syncReq() } : { request: syncReq() }, method === 'POST' ? 202 : 200)
      if (p === `${BASE}/${id}/history-import`) {
        const r = await inner.handle('GET', pq, ''), t = since() - 5200
        if (t < 7000) { const f = Math.max(0, t) / 7000; return ok({ ...r.body, state: 'importing', closed_trades: Math.floor(f * r.body.closed_trades) }) }
        return r
      }
      if (p === `${BASE}/${id}/snapshot`) {
        const r = await inner.handle('GET', pq, '')
        r.body.sync_request = syncReq()
        if (since() < 5200) { r.body.summary = { ...r.body.summary, balance: null, equity: null, fetched_at: null }; r.body.positions = []; r.body.history.coverage_status = 'pending' }
        else if (since() < 12200) r.body.history.coverage_status = 'in_progress'
        return r
      }
      if (p === '/account-setup/profiles') return ok({ profiles: connectedAt == null ? [] : [{ connection_id: id, version: profile.version, profile: profile.profile }] })
      if (p === `/account-setup/connections/${id}`) {
        if (method === 'PUT') {
          const b = JSON.parse(bodyText || '{}')
          if (b.base_version !== profile.version) return ok({ detail: 'These answers were changed in another tab or on another device.', version: profile.version, profile: profile.profile }, 409)
          profile = { version: profile.version + 1, profile: b.profile }
          return ok({ version: profile.version, profile: profile.profile, replayed: false })
        }
        const r = await inner.handle('GET', pq, '')
        return ok({ ...r.body, version: profile.version, profile: profile.profile })
      }
      return inner.handle(method, pq, bodyText)
    },
  }
}

const CUSTOM = { accounts: accountsScenario, alerts: alertsScenario, journey: journeyScenario }
const backends = {}
const backend = (name) => backends[name] || (backends[name] = (CUSTOM[name] || ((n) => createPreviewBackend(n)))(name))
const NAMES = [...Object.keys(CUSTOM), ...Object.keys(SCENARIOS)]

const BOOT = (scenario, proto) => `(function(){
  // Prototype only (added by prototypes/motion/serve.mjs, never part of the built site).
  var pick=${JSON.stringify(scenario)};
  if(localStorage.getItem('tali_preview_scenario')!==pick){Object.keys(localStorage).forEach(function(k){if(/^tali_/.test(k))localStorage.removeItem(k);});localStorage.setItem('tali_preview_scenario',pick);}
  window.__TALI_CONFIG__={apiBase:location.origin+'/__preview/api/'+pick};
  window.__TALI_PROTO__=${JSON.stringify(proto)};
  localStorage.setItem('tali_session_token_v1','preview-session-'+pick);
  localStorage.setItem('tali_user_v1',JSON.stringify({telegramUserId:'424242',telegram_user_id:'424242',firstName:'Preview'}));
  sessionStorage.setItem('tali_tg_done','1');sessionStorage.setItem('tali_pw_ok','1');
})();`
const BADGE = (proto) => `<div id="protoBadge" aria-hidden="true" style="position:fixed;left:10px;bottom:10px;z-index:99999;font:600 10px/1 Inter,system-ui,sans-serif;letter-spacing:.04em;color:#e8924a;background:rgba(11,21,32,.86);border:1px dashed rgba(232,146,74,.6);border-radius:6px;padding:6px 8px;pointer-events:none">PROTOTYPE · ${proto} · synthetic data</div>`

function indexPage() {
  const rows = [
    ['account-sheet', '/app?proto=account-sheet&preview=accounts', 'Account switching: selection indicator, continuous transitions'],
    ['notifications', '/app?proto=notifications&preview=alerts', 'Notification drawer: tab indicator, drawer motion, unread acknowledgement'],
    ['onboarding', '/app?proto=onboarding&preview=journey', 'Account connection journey: state-driven SVG (type any 20+ character token; include "decline" to see the failure path)'],
    ['landing A', '/landing?proto=landing&concept=precision', 'Landing concept A: Precision'],
    ['landing B', '/landing?proto=landing&concept=ecosystem', 'Landing concept B: Connected Ecosystem'],
    ['landing C', '/landing?proto=landing&concept=cinematic', 'Landing concept C: Cinematic'],
  ].filter(([n]) => protos().includes(n.split(' ')[0]))
  return `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>TaliTrade motion prototypes</title>
<style>body{font:15px/1.5 Inter,system-ui,sans-serif;background:#17212b;color:#e8f4fd;margin:0;padding:32px 20px}main{max-width:760px;margin:0 auto}ul{list-style:none;padding:0;display:grid;gap:10px}li{background:#1e2c3a;border:1px solid #2b3a4d;border-radius:12px;padding:14px 16px}a{color:#2aabee}span{color:#a3c0d4;display:block}</style>
<main><h1>TaliTrade motion prototypes (local, synthetic)</h1><p>Isolated prototypes over the real pages. Not part of the product.</p><ul>${rows.map(([n, h, d]) => `<li><a href="${h}">${n}</a><span>${d}</span></li>`).join('')}</ul></main>`
}

function inject(html, proto, scenario) {
  const assets = proto ? `<link rel="stylesheet" href="/__proto/${proto}/proto.css">\n<script src="/__proto/${proto}/proto.js" defer></script>` : ''
  return html.replace(/<meta charset="UTF-8">/i, (m) => `${m}\n${scenario ? `<script>${BOOT(scenario, proto)}</script>` : ''}`)
    .replace('</head>', `${assets}\n</head>`).replace('</body>', `${BADGE(proto || 'baseline')}\n</body>`)
}

const server = http.createServer(async (req, res) => {
  try {
    const u = new URL(req.url, 'http://localhost')
    const send = (status, type, body) => { res.writeHead(status, { 'Content-Type': type, 'Cache-Control': 'no-store' }); res.end(body) }
    const api = /^\/__preview\/api\/([a-z-]+)(\/.*)$/.exec(u.pathname)
    if (api) {
      if (!NAMES.includes(api[1])) return send(404, TYPES['.json'], JSON.stringify({ detail: 'Unknown scenario' }))
      const chunks = []; for await (const c of req) chunks.push(c)
      const out = await backend(api[1]).handle(req.method, api[2] + u.search, Buffer.concat(chunks).toString('utf8'))
      return send(out.status, TYPES['.json'], JSON.stringify(out.body))
    }
    if (u.pathname === '/__proto/reset') { delete backends[u.searchParams.get('scenario')]; return send(200, TYPES['.json'], '{"reset":true}') }
    if (u.pathname === '/__proto/alert' && req.method === 'POST') { backend('alerts').addCritical(); return send(200, TYPES['.json'], '{"added":true}') }
    if (u.pathname.startsWith('/__proto/')) {
      const file = path.normalize(path.join(here, decodeURIComponent(u.pathname.slice('/__proto/'.length))))
      if (!file.startsWith(here) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return send(404, 'text/plain', 'Not found')
      return send(200, TYPES[path.extname(file)] || 'application/octet-stream', fs.readFileSync(file))
    }
    if (u.pathname === '/' || u.pathname === '/index.html') return send(200, TYPES['.html'], indexPage())
    const proto = protos().includes(u.searchParams.get('proto')) ? u.searchParams.get('proto') : null
    if (u.pathname === '/app' || u.pathname === '/app.html') {
      const scenario = NAMES.includes(u.searchParams.get('preview')) ? u.searchParams.get('preview') : 'challenge'
      const html = fs.readFileSync(path.join(pub, 'app.html'), 'utf8')
      return send(200, TYPES['.html'], inject(html, proto, scenario))
    }
    if (u.pathname === '/landing' || u.pathname === '/landing.html') {
      const html = fs.readFileSync(path.join(pub, 'landing.html'), 'utf8')
      if (!proto) return send(200, TYPES['.html'], html)   // baseline landing: untouched
      // Prototype only: the hero Earth's frame loop (inline script) gets one extra pause condition,
      // window.__orbitHold, so a concept can stop it off-screen, under reduced motion, or when it replaces the Earth.
      // On main the loop pauses only for a hidden tab. If the string ever changes, the concept still loads and says so.
      const LOOP = 'function schedule(){if(!document.hidden&&!frame)frame=requestAnimationFrame(tick);else if(document.hidden){'
      const patched = html.includes(LOOP) ? html.replace(LOOP, 'function schedule(){const hold=document.hidden||window.__orbitHold;if(!hold&&!frame)frame=requestAnimationFrame(tick);else if(hold){') : html.replace('</head>', '<script>window.__orbitUnpatched=true</script></head>')
      return send(200, TYPES['.html'], inject(patched, proto, null))
    }
    const file = path.normalize(path.join(pub, decodeURIComponent(u.pathname)))
    if (!file.startsWith(pub) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return send(404, 'text/plain', 'Not found')
    return send(200, TYPES[path.extname(file)] || 'application/octet-stream', fs.readFileSync(file))
  } catch (e) {
    res.writeHead(500, { 'Content-Type': 'text/plain' }); res.end('Prototype server error: ' + (e && e.message))
  }
})
server.listen(port, '127.0.0.1', () => console.log(`TaliTrade motion prototypes: http://127.0.0.1:${server.address().port}/  (${protos().join(', ') || 'no prototypes found'})`))

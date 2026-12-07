// QA-only server for the connection journey (motion/connection-journey.*). Not deployed and not part of the site.
// It serves frontend/public as the dashboard preview does, with a scripted, synthetic connect lifecycle:
//   POST connect   ~1.2 s to "verify". A token containing "decline" is refused (422); "pending" gives pending_review
//   first sync     queued for 1.5 s, running until 3.5 s, then completed ("failsync" in the token: failed)
//   history        importing for 4 s after the sync, then the outcome set by the token:
//                  "limited", "empty", "interrupted", "unavailable", otherwise imported
//   setup          the preview's own account-setup PUT/GET
//   second account a token containing "acct8" connects synthetic account 8 (a copy of 7 under another id and label)
//   held answers   a token containing "hold-<tag>" is answered only after POST /__qa/release?tag=<tag>, so a check can
//                  decide the order two connect answers arrive in
//
//   node scripts/qa/journey_preview_server.mjs [port=5366]
//
// Synthetic only. Nothing is sent to a broker, Telegram or api.talitrade.com. Listens on 127.0.0.1 only.
import http from 'node:http'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createPreviewBackend } from '../../frontend/preview/fixtures.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const pub = path.resolve(here, '../../frontend/public')
const port = Number(process.argv[2] || 5366)
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png', '.json': 'application/json', '.woff2': 'font/woff2' }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const iso = (t) => new Date(t).toISOString()
const ok = (body, status = 200) => ({ status, body })
const held = new Map()   // tag -> release()
const holdFor = (tag) => new Promise((r) => held.set(tag, r))
const SECOND = 8
// Account 8 is account 7's synthetic data under another id, login and label.
const asSecond = (v) => JSON.parse(JSON.stringify(v).replaceAll('"mtapi:7', '"mtapi:' + SECOND).replace(/"(id|connection_id)":7\b/g, '"$1":' + SECOND)
  .replace(/"external_login":"[^"]*"/g, '"external_login":"QA80000008"').replace(/"display_label":"[^"]*"/g, '"display_label":"Second synthetic account"'))

function journey() {
  const inner = createPreviewBackend('challenge')   // its account 7 becomes the connected one
  const id = 7, BASE = '/connectors/matchtrader-api/connections'
  let at = null, mode = '', profile = { version: 0, profile: null }, second = false
  const since = () => (at == null ? -1 : Date.now() - at)
  const syncReq = () => {
    const t = since(), base = { id: 9, resources: {}, requested_at: iso(at) }
    if (t < 1500) return { ...base, state: 'queued', pending: true }
    if (t < 3500) return { ...base, state: 'running', pending: true, started_at: iso(at + 1500) }
    if (/failsync/.test(mode)) return { ...base, state: 'failed', pending: false, error_code: 'broker_unavailable', started_at: iso(at + 1500), finished_at: iso(at + 3500) }
    return { ...base, state: 'completed', pending: false, started_at: iso(at + 1500), finished_at: iso(at + 3500) }
  }
  const outcome = () => ['limited', 'empty', 'interrupted', 'unavailable'].find((s) => mode.includes(s)) || 'imported'
  return {
    async handle(method, pq, bodyText) {
      const p = new URL(pq, 'http://x').pathname
      if (p.startsWith(`${BASE}/${SECOND}/`) || p === `/account-setup/connections/${SECOND}`) {
        if (!second) return ok({ detail: 'Connection not found' }, 404)
        const r = await this.handle(method, pq.replace(`/${SECOND}`, '/7'), bodyText)
        return { status: r.status, body: asSecond(r.body) }
      }
      if (p === BASE && method === 'GET') {
        const r = await inner.handle('GET', pq, '')
        if (at == null) return ok({ ...r.body, connections: [] })
        if (since() < 3500) r.body.connections.forEach((c) => { c.card.last_synced_at = null; c.card.balance = null })
        if (second) r.body.connections = r.body.connections.concat(r.body.connections.filter((c) => c.id === 7).map(asSecond))
        if (!mode.length && second) r.body.connections = r.body.connections.filter((c) => c.id === SECOND)
        return r
      }
      if (p === BASE && method === 'POST') {
        const token = String(JSON.parse(bodyText || '{}').token || '').toLowerCase()
        const tag = /hold-([a-z0-9]+)/.exec(token)
        if (tag) await holdFor(tag[1]); else await sleep(1200)
        if (token.includes('decline')) return ok({ detail: 'The broker did not accept this token. Check that it is a read-only Trader API token. (QA: refused on purpose.)' }, 422)
        if (token.includes('pending')) return ok({ connection: { id, status: 'pending_review' } }, 201)
        if (at == null) at = Date.now()
        const card = (await inner.handle('GET', BASE, '')).body.connections[0].card
        const answer = { connection: { id, status: 'active' }, card: { ...card, last_synced_at: null, balance: null }, sync_request: syncReq(), initial_backfill: { resources: ['closed_positions'] } }
        if (token.includes('acct8')) { second = true; return ok(asSecond(answer), 201) }
        mode = token || 'connected'
        return ok(answer, 201)
      }
      if (at == null && p.startsWith(BASE + '/')) return ok({ detail: 'Connection not found' }, 404)
      if (p === `${BASE}/${id}/sync`) return ok(method === 'POST' ? { accepted: true, already_pending: true, request: syncReq() } : { request: syncReq() }, method === 'POST' ? 202 : 200)
      if (p === `${BASE}/${id}/history-import`) {
        const r = await inner.handle('GET', pq, ''), t = since() - 3500
        if (t < 4000) return ok({ ...r.body, state: 'importing', reason: null, closed_trades: Math.floor(Math.max(0, t) / 4000 * r.body.closed_trades) })
        const s = outcome()
        if (s === 'empty') return ok({ ...r.body, state: 'empty', closed_trades: 0 })
        if (s === 'limited') return ok({ ...r.body, state: 'limited', reason: 'saturated_millisecond', gaps: [[r.body.target_from, r.body.target_from]] })
        if (s === 'interrupted') return ok({ ...r.body, state: 'interrupted', reason: 'stalled', closed_trades: Math.floor(r.body.closed_trades / 2) })
        if (s === 'unavailable') return ok({ ...r.body, state: 'unavailable', reason: 'not_permitted', closed_trades: 0 })
        return r
      }
      if (p === `${BASE}/${id}/snapshot`) {
        const r = await inner.handle('GET', pq, '')
        r.body.sync_request = syncReq()
        if (since() < 3500) { r.body.summary = { ...r.body.summary, balance: null, equity: null, fetched_at: null }; r.body.positions = []; r.body.history.coverage_status = 'pending' }
        return r
      }
      if (p === '/account-setup/profiles') return ok({ profiles: at == null ? [] : [{ connection_id: id, version: profile.version, profile: profile.profile }] })
      if (p === `/account-setup/connections/${id}`) {
        if (method === 'PUT') {
          const b = JSON.parse(bodyText || '{}')
          if (b.base_version !== profile.version) return ok({ detail: 'Changed elsewhere.', version: profile.version, profile: profile.profile }, 409)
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

let backend = journey()
const BOOT = String.raw`(function(){
  // QA only (scripts/qa/journey_preview_server.mjs). Points the page at the synthetic backend and signs in a synthetic user.
  Object.keys(localStorage).forEach(function (k) { if (/^tali_/.test(k)) localStorage.removeItem(k); });
  window.__TALI_CONFIG__ = { apiBase: location.origin + '/__qa/api' };
  window.__TALI_PREVIEW__ = 'journey';
  localStorage.setItem('tali_session_token_v1', 'preview-session-journey');
  localStorage.setItem('tali_user_v1', JSON.stringify({ telegramUserId: '424242', telegram_user_id: '424242', firstName: 'Preview' }));
  sessionStorage.setItem('tali_tg_done', '1'); sessionStorage.setItem('tali_pw_ok', '1');
})();`

http.createServer(async (req, res) => {
  try {
    const u = new URL(req.url, 'http://localhost')
    if (u.pathname === '/__qa/reset' && req.method === 'POST') { backend = journey(); held.clear(); res.writeHead(200); return res.end('{}') }
    if (u.pathname === '/__qa/release' && req.method === 'POST') {
      const r = held.get(u.searchParams.get('tag')); held.delete(u.searchParams.get('tag'))
      res.writeHead(r ? 200 : 404); if (r) r(); return res.end(JSON.stringify({ released: !!r }))
    }
    if (u.pathname === '/__qa/held' && req.method === 'GET') { res.writeHead(200, { 'Content-Type': 'application/json' }); return res.end(JSON.stringify([...held.keys()])) }
    const api = /^\/__qa\/api(\/.*)$/.exec(u.pathname)
    if (api) {
      const chunks = []; for await (const c of req) chunks.push(c)
      const out = await backend.handle(req.method, api[1] + u.search, Buffer.concat(chunks).toString('utf8'))
      res.writeHead(out.status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }); return res.end(JSON.stringify(out.body))
    }
    if (u.pathname === '/__qa/boot.js') { res.writeHead(200, { 'Content-Type': TYPES['.js'], 'Cache-Control': 'no-store' }); return res.end(BOOT) }
    if (u.pathname === '/app' || u.pathname === '/app.html') {
      const html = fs.readFileSync(path.join(pub, 'app.html'), 'utf8').replace('<meta charset="UTF-8">', '<meta charset="UTF-8">\n<script src="/__qa/boot.js"></script>')
      res.writeHead(200, { 'Content-Type': TYPES['.html'], 'Cache-Control': 'no-store' }); return res.end(html)
    }
    const file = path.normalize(path.join(pub, decodeURIComponent(u.pathname)))
    if (!file.startsWith(pub) || !fs.existsSync(file) || !fs.statSync(file).isFile()) { res.writeHead(404); return res.end('Not found') }
    res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'application/octet-stream', 'Cache-Control': 'no-store' })
    fs.createReadStream(file).pipe(res)
  } catch (e) { res.writeHead(500); res.end('QA server error: ' + (e && e.message)) }
}).listen(port, '127.0.0.1', () => console.log(`journey QA server: http://127.0.0.1:${port}/app`))

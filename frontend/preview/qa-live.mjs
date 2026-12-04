// Local LIVE QA frontend: serves the real /app page (public/app.html, as edited) on loopback and points it
// at the local QA API started by backend/scripts/qa_live_stack.py (real FastAPI + local PostgreSQL).
//
//   node frontend/preview/qa-live.mjs                      -> http://127.0.0.1:5320/
//   QA_SESSIONS=path/to/sessions.json QA_PUBLIC=path/to/frontend/public node frontend/preview/qa-live.mjs
//
// Unlike preview/server.mjs (in-memory fixtures), every request here reaches the real backend and database.
// Identity is chosen per tab with ?as=owner|ordinary|new|returning (synthetic QA users only). Listens on
// 127.0.0.1 only and refuses an API that is not loopback. Never put this behind a tunnel or proxy.
import http from 'node:http'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const repo = path.resolve(here, '../..')
const pub = fs.realpathSync(process.env.QA_PUBLIC || path.join(here, '../public'))
if (path.basename(pub) !== 'public' || path.basename(path.dirname(pub)) !== 'frontend') {
  throw new Error('QA_PUBLIC must be a checkout frontend/public directory')
}
if (!process.env.QA_SESSIONS) throw new Error('Set QA_SESSIONS to the active private launcher run')
const sessionsFile = path.resolve(process.env.QA_SESSIONS)
const runtimeRoot = path.join(repo, 'qa/.local')
const within = (file, root) => file === root || file.startsWith(root + path.sep)
const run = path.dirname(sessionsFile)
if (path.dirname(run) !== runtimeRoot || !path.basename(run).startsWith('run-') ||
    path.basename(sessionsFile) !== 'sessions.json') {
  throw new Error('QA_SESSIONS must name a launcher run under qa/.local')
}
function resolvedSessions () {
  const canonical = fs.realpathSync(sessionsFile)
  if (canonical !== sessionsFile || !fs.statSync(canonical).isFile()) {
    throw new Error('QA session artifact must be a canonical regular file')
  }
  return canonical
}
const port = Number(process.env.QA_PORT || 5320)
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png', '.ico': 'image/x-icon', '.json': 'application/json', '.webmanifest': 'application/manifest+json' }
const ROLES = ['owner', 'ordinary', 'new', 'returning']

function sessions () {
  const s = JSON.parse(fs.readFileSync(resolvedSessions(), 'utf8'))
  const api = new URL(s.api)
  if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(s.api) || !api.port) throw new Error('QA API must be loopback')
  return s
}

function boot (role) {
  const s = sessions(), who = s[role]
  // Inline, per request: the token of a synthetic QA user against the local API only.
  return `(function(){
  window.__TALI_CONFIG__ = { apiBase: ${JSON.stringify(s.api)} };
  var role = ${JSON.stringify(role)};
  if (localStorage.getItem('tali_qa_role') !== role) {
    Object.keys(localStorage).forEach(function (k) { if (/^tali_/.test(k)) localStorage.removeItem(k); });
    localStorage.setItem('tali_qa_role', role);
  }
  localStorage.setItem('tali_session_token_v1', ${JSON.stringify(who.token)});
  localStorage.setItem('tali_user_v1', ${JSON.stringify(JSON.stringify(who.user))});
  sessionStorage.setItem('tali_tg_done', '1'); sessionStorage.setItem('tali_pw_ok', '1');
  document.addEventListener('DOMContentLoaded', function () {
    var b = document.createElement('div'); b.id = 'taliQaBadge';
    b.textContent = 'LOCAL QA · ' + role + ' · real API';
    b.setAttribute('style', 'position:fixed;left:8px;bottom:84px;z-index:1200;background:#0b1520;border:1px dashed #4dcd8a;color:#4dcd8a;font:11px Inter,sans-serif;padding:4px 8px;border-radius:8px;pointer-events:none');
    document.body.appendChild(b);
  });
})();`
}

function index () {
  let ok = true, note = ''
  try { sessions() } catch (e) { ok = false; note = e.message }
  const rows = ROLES.map((r) => `<li><a href="/app?as=${r}"><b>${r}</b></a></li>`).join('')
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>TaliTrade local live QA</title>
<style>body{font:15px/1.5 Inter,system-ui,sans-serif;background:#17212b;color:#e8f4fd;padding:32px 20px}main{max-width:640px;margin:0 auto}a{color:#2aabee}p{color:#a3c0d4}</style></head>
<body><main><h1>TaliTrade · local live QA</h1>${ok ? `<p>Real API and database on this computer, synthetic QA identities. Discipline is enabled for <b>owner</b> and <b>returning</b> only.</p><ul>${rows}</ul>` : `<p>No QA sessions yet: start <code>backend/scripts/qa_live_stack.py</code> first. (${note.replace(/</g, '&lt;')})</p>`}</main></body></html>`
}

// Only the loopback names this server is opened by. Refusing any other Host header defeats DNS rebinding
// (a web page whose own hostname resolves to 127.0.0.1 would otherwise read the session-bearing boot.js).
const hostAllowed = (host) => /^(127\.0\.0\.1|localhost|\[::1\]):\d+$/.test(String(host || '')) && Number(String(host).split(':').pop()) === server.address().port

function publicFile (requested) {
  if (requested.split(/[\\/]/).some((component) => component.length > 1 && component.startsWith('.'))) return null
  const candidate = path.resolve(pub, requested)
  if (!within(candidate, pub)) return null
  try {
    const canonical = fs.realpathSync(candidate)
    if (within(canonical, runtimeRoot) || within(canonical, path.dirname(sessionsFile))) return null
    if (fs.existsSync(sessionsFile) && within(canonical, path.dirname(resolvedSessions()))) return null
    return within(canonical, pub) && fs.statSync(canonical).isFile() ? canonical : null
  } catch {
    return null
  }
}

function pagePolicy (api) {
  return ["default-src 'none'", "script-src 'self' 'unsafe-inline'", "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:", "font-src 'self' data:", "media-src 'self' blob:", "worker-src 'none'",
    `connect-src 'self' ${api}`, "frame-ancestors 'none'", "base-uri 'none'", "form-action 'none'"].join('; ')
}

const server = http.createServer((req, res) => {
  try {
    if (!hostAllowed(req.headers.host)) { res.writeHead(421, { 'Content-Type': 'text/plain' }); return res.end('Loopback host only') }
    if (req.method !== 'GET') { res.writeHead(405); return res.end() }
    res.setHeader('X-Content-Type-Options', 'nosniff')
    res.setHeader('Cross-Origin-Resource-Policy', 'same-origin')
    res.setHeader('X-Frame-Options', 'DENY')
    const u = new URL(req.url, 'http://127.0.0.1')
    if (u.pathname === '/' || u.pathname === '/index.html') { res.writeHead(200, { 'Content-Type': TYPES['.html'], 'Cache-Control': 'no-store' }); return res.end(index()) }
    if (u.pathname === '/__qa/boot.js') {
      const role = u.searchParams.get('as')
      if (!ROLES.includes(role)) { res.writeHead(404, { 'Content-Type': 'text/plain' }); return res.end('Unknown QA identity') }
      // The script carries a session token: only the QA page itself may load it. Another site including it
      // as <script src> (cross-site script inclusion) would otherwise capture the token in its own storage.
      const site = req.headers['sec-fetch-site']
      if (site !== 'same-origin' || req.headers['sec-fetch-dest'] !== 'script') { res.writeHead(403, { 'Content-Type': 'text/plain' }); return res.end('Same-origin only') }
      const body = boot(role)          // build first: a refusal must become a 500, never a half-sent 200
      res.writeHead(200, { 'Content-Type': TYPES['.js'], 'Cache-Control': 'no-store' }); return res.end(body)
    }
    if (u.pathname === '/app' || u.pathname.startsWith('/app/') || u.pathname === '/app.html') {
      const role = ROLES.includes(u.searchParams.get('as')) ? u.searchParams.get('as') : 'owner'
      const appFile = publicFile('app.html')
      if (!appFile) { res.writeHead(404); return res.end('Not found') }
      res.setHeader('Content-Security-Policy', pagePolicy(sessions().api))
      const html = fs.readFileSync(appFile, 'utf8').replace('<meta charset="UTF-8">', `<meta charset="UTF-8">\n<script src="/__qa/boot.js?as=${role}"></script>`)
      res.writeHead(200, { 'Content-Type': TYPES['.html'], 'Cache-Control': 'no-store' }); return res.end(html)
    }
    const file = publicFile('.' + decodeURIComponent(u.pathname))
    if (!file) { res.writeHead(404, { 'Content-Type': 'text/plain' }); return res.end('Not found') }
    res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'application/octet-stream', 'Cache-Control': 'no-store' })
    fs.createReadStream(file).pipe(res)
  } catch (e) {
    if (res.headersSent) return res.destroy()
    res.writeHead(500, { 'Content-Type': 'text/plain' }); res.end('QA server error: ' + (e && e.message))
  }
})
server.listen(port, '127.0.0.1', () => console.log(`TaliTrade local live QA ready: http://127.0.0.1:${server.address().port}/  (serving ${pub})`))

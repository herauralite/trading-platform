// Local preview of the served /app dashboard with synthetic accounts.
//
//   npm run preview:dashboard            -> http://127.0.0.1:5199/
//   PREVIEW_PORT=6000 npm run preview:dashboard
//
// Serves public/app.html (as edited, no build step) at /app and the fake backend from
// fixtures.mjs at /__preview/api/<scenario>/... on the same origin. A small boot script, added
// only by this server, points the page at that backend and signs in a synthetic preview user.
// Nothing here is deployed, contacts a broker, Telegram, or api.talitrade.com, or uses a real
// account. Listens on 127.0.0.1 only.
import http from 'node:http'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { SCENARIOS, createPreviewBackend } from './fixtures.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const pub = path.resolve(here, '../public')
const port = Number(process.env.PREVIEW_PORT || 5199)
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png', '.ico': 'image/x-icon', '.json': 'application/json', '.webmanifest': 'application/manifest+json' }
const backends = {}
const backend = (name) => backends[name] || (backends[name] = createPreviewBackend(name))

const BOOT = String.raw`(function(){
  // Local preview only (added by frontend/preview/server.mjs, never part of the built site).
  var q = new URLSearchParams(location.search), names = ${JSON.stringify(Object.keys(SCENARIOS))};
  var pick = q.get('preview'); if (names.indexOf(pick) < 0) pick = localStorage.getItem('tali_preview_scenario');
  if (names.indexOf(pick) < 0) pick = 'challenge';
  if (localStorage.getItem('tali_preview_scenario') !== pick) {
    // A new state starts clean: no setup prompt dismissals or saved filters carried over from another one.
    Object.keys(localStorage).forEach(function (k) { if (/^tali_/.test(k)) localStorage.removeItem(k); });
    localStorage.setItem('tali_preview_scenario', pick);
  }
  window.__TALI_CONFIG__ = { apiBase: location.origin + '/__preview/api/' + pick };
  window.__TALI_PREVIEW__ = pick;
  localStorage.setItem('tali_session_token_v1', 'preview-session-' + pick);
  localStorage.setItem('tali_user_v1', JSON.stringify({ telegramUserId: '424242', telegram_user_id: '424242', firstName: 'Preview' }));
  sessionStorage.setItem('tali_tg_done', '1'); sessionStorage.setItem('tali_pw_ok', '1');
  document.addEventListener('DOMContentLoaded', function () {
    var d = document.createElement('details'); d.id = 'taliPreviewSwitcher';
    d.innerHTML = '<summary>Preview: ' + pick + '</summary><nav aria-label="Preview states">' + names.map(function (n) {
      return '<a href="/app?preview=' + n + '"' + (n === pick ? ' aria-current="page"' : '') + '>' + n + '</a>'; }).join('') + '<a href="/">All states…</a></nav>';
    var st = document.createElement('style');
    st.textContent = '#taliPreviewSwitcher{position:fixed;right:10px;bottom:84px;z-index:1200;background:#0b1520;border:1px dashed #e8924a;border-radius:10px;color:#e8f4fd;font:12px Inter,sans-serif;max-width:220px}' +
      '#taliPreviewSwitcher summary{cursor:pointer;padding:8px 12px;min-height:36px;color:#e8924a;font-weight:600}#taliPreviewSwitcher nav{display:flex;flex-direction:column;padding:0 8px 8px}' +
      '#taliPreviewSwitcher a{color:#a3c0d4;padding:8px;border-radius:6px;text-decoration:none;min-height:36px}#taliPreviewSwitcher a[aria-current]{color:#2aabee;font-weight:700}#taliPreviewSwitcher a:hover{background:#1e2c3a}' +
      '#taliPreviewSwitcher *{cursor:pointer!important}';
    document.head.appendChild(st); document.body.appendChild(d);
  });
})();`

function indexPage() {
  const rows = Object.entries(SCENARIOS).map(([k, v]) => `<li><a href="/app?preview=${k}"><b>${v.title}</b></a><span>${v.blurb}</span><code>/app?preview=${k}</code></li>`).join('')
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>TaliTrade dashboard preview</title>
<style>body{font:15px/1.5 Inter,system-ui,sans-serif;background:#17212b;color:#e8f4fd;margin:0;padding:32px 20px}main{max-width:760px;margin:0 auto}h1{font-size:22px}p{color:#a3c0d4}
ul{list-style:none;padding:0;display:grid;gap:10px}li{background:#1e2c3a;border:1px solid #2b3a4d;border-radius:12px;padding:14px 16px;display:grid;gap:4px}a{color:#2aabee}span{color:#a3c0d4}code{font-size:12px;color:#86a3b8}</style></head>
<body><main><h1>TaliTrade dashboard · local preview</h1><p>Synthetic accounts only. No broker, Telegram or production API is contacted. Each link opens the real <code>/app</code> page with one preview state; switch states with the “Preview” box at the bottom right of the page.</p><ul>${rows}</ul></main></body></html>`
}

const server = http.createServer(async (req, res) => {
  try {
    const u = new URL(req.url, 'http://localhost')
    const api = /^\/__preview\/api\/([a-z-]+)(\/.*)$/.exec(u.pathname)
    if (api) {
      if (!Object.hasOwn(SCENARIOS, api[1])) {
        res.writeHead(404, { 'Content-Type': TYPES['.json'], 'Cache-Control': 'no-store' });
        return res.end(JSON.stringify({ detail: 'Unknown preview scenario' }))
      }
      const chunks = []; for await (const c of req) chunks.push(c)
      const out = await backend(api[1]).handle(req.method, api[2] + u.search, Buffer.concat(chunks).toString('utf8'))
      res.writeHead(out.status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', 'Access-Control-Allow-Origin': 'null' })
      return res.end(JSON.stringify(out.body))
    }
    if (u.pathname === '/__preview/boot.js') { res.writeHead(200, { 'Content-Type': TYPES['.js'], 'Cache-Control': 'no-store' }); return res.end(BOOT) }
    if (u.pathname === '/' || u.pathname === '/index.html') { res.writeHead(200, { 'Content-Type': TYPES['.html'] }); return res.end(indexPage()) }
    if (u.pathname === '/app' || u.pathname.startsWith('/app/') || u.pathname === '/app.html') {
      const html = fs.readFileSync(path.join(pub, 'app.html'), 'utf8').replace('<meta charset="UTF-8">', '<meta charset="UTF-8">\n<script src="/__preview/boot.js"></script>')
      res.writeHead(200, { 'Content-Type': TYPES['.html'], 'Cache-Control': 'no-store' }); return res.end(html)
    }
    const file = path.normalize(path.join(pub, decodeURIComponent(u.pathname)))
    if (!file.startsWith(pub) || !fs.existsSync(file) || !fs.statSync(file).isFile()) { res.writeHead(404, { 'Content-Type': 'text/plain' }); return res.end('Not found') }
    res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'application/octet-stream', 'Cache-Control': 'no-store' })
    fs.createReadStream(file).pipe(res)
  } catch (e) {
    res.writeHead(500, { 'Content-Type': 'text/plain' }); res.end('Preview server error: ' + (e && e.message))
  }
})
server.listen(port, '127.0.0.1', () => console.log(`TaliTrade dashboard preview ready: http://127.0.0.1:${server.address().port}/  (states: ${Object.keys(SCENARIOS).join(', ')})`))

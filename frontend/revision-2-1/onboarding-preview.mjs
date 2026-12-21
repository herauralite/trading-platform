// Local, synthetic, interactive preview of Revision 2.1 rules onboarding.
//
//   node revision-2-1/onboarding-preview.mjs            -> http://127.0.0.1:5288/founder-beta
//   PREVIEW_PORT=6001 node revision-2-1/onboarding-preview.mjs
//
// Serves the candidate page from source with three changes made in memory only: the canonical-host
// check is skipped, the API base points at this server's fake backend (/__preview/api), and a
// banner marks the page as synthetic. Every account, broker fact and save is invented and lives in
// this process. Nothing contacts Telegram, a broker or api.talitrade.com. Listens on 127.0.0.1 only.
// The preview accepts only the sample token shown in the "Show me how" guide; never paste a real key.
import http from 'node:http'
import fs from 'node:fs'
import path from 'node:path'
import {fileURLToPath} from 'node:url'

const dir = path.dirname(fileURLToPath(import.meta.url))
const port = Number(process.env.PREVIEW_PORT || 5288)
const SAMPLE_TOKEN = 'SAMPLE-0000-NOT-A-REAL-KEY'
export const SCENARIOS = {
  charts: 'Populated account, charts and paged trade history',
  new: 'FundingPips login just linked, no rules yet',
  draft: 'FundingPips 2 Step Standard draft saved earlier (Finish later)',
  saved: 'FundingPips 2 Step Pro rules already confirmed',
  other: 'Another firm, nothing published to suggest',
  empty: 'No accounts yet: try Add account and Show me how',
}

export function page() {
  let html = fs.readFileSync(path.join(dir, 'index.html'), 'utf8')
  const swap = (a, b) => { if (!html.includes(a)) throw Error('preview anchor missing: ' + a.slice(0, 60)); html = html.replace(a, b) }
  swap("const canonicalEntry=()=>TaliRevisionEntry.canonical(location);", 'const canonicalEntry=()=>true;')
  swap("const API_BASE='https://api.talitrade.com';", "const API_BASE=location.origin+'/__preview/api';")
  html = html.replace(/content="default-src 'none';[^"]*"/, "content=\"default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-src 'none'; form-action 'none'; base-uri 'none'\"")
  const picker = Object.entries(SCENARIOS).map(([k, v]) => `<a href="/founder-beta?scenario=${k}" style="color:#ffe7b2;margin:0 6px" title="${v}">${k}</a>`).join('·')
  swap('<body>', `<body><div role="status" style="position:sticky;top:0;z-index:10000;background:#422d13;color:#ffe7b2;padding:8px 12px;text-align:center;font:600 12px system-ui">SYNTHETIC PREVIEW · invented accounts and saves · never enter a real key · scenario: ${picker}</div>`)
  // Seed a synthetic session for the chosen scenario before the candidate script reads storage.
  swap('<script src="./entry-data.js"></script>', `<script>(function(){var s=new URLSearchParams(location.search).get('scenario')||localStorage.getItem('tali_preview_scenario')||'new';if(!${JSON.stringify(Object.keys(SCENARIOS))}.includes(s))s='new';if(localStorage.getItem('tali_preview_scenario')!==s){fetch('/__preview/reset?scenario='+s,{method:'POST'});localStorage.setItem('tali_preview_scenario',s)}localStorage.setItem('tali_session_token_v1','preview-'+s)})();</script><script src="./entry-data.js"></script>`)
  return html
}

export function createBackend(name) {
  const now = () => new Date().toISOString()
  const fundingpips = {id: 7, account_key: 'mtapi:7', masked_login: '…4821', broker_name: 'FundingPips', currency: 'USD', status: 'active'}
  const other = {id: 7, account_key: 'mtapi:7', masked_login: '…3307', broker_name: 'Example Markets', currency: 'USD', status: 'active'}
  const s = {cards: name === 'empty' ? [] : [name === 'other' ? other : fundingpips], version: 0, profile: null, nextId: 8}
  if (name === 'draft') { s.version = 1; s.profile = {schema_version: 1, status: 'in_progress', draft: {stage: '1', count: '2', firm: 'fundingpips', program: '2step_standard'}, done: {}, resume: {flow: 'basics', step: 'account'}} }
  if (name === 'saved'||name==='charts') {
    s.version = 2
    s.profile = {schema_version: 1, status: 'saved', type: 'evaluation', size: {amount: '100000', currency: 'USD'},
      evaluation: {phaseCount: 2, currentPhase: 1, phaseTarget: {unit: 'percent', value: '6', base: 'starting'}},
      firmRules: {dailyLoss: {unit: 'percent', value: '3', base: 'sod_higher'}, overall: {unit: 'percent', value: '6', base: 'starting'}, overallMode: 'static'},
      preset: {firm: 'fundingpips', program: '2step_pro', version: '2026-12-18'}, done: {basics: true, firm: true, phase: true}, draft: {}}
  }
  const fills=name==='charts'?Array.from({length:38},(_,i)=>{
    const close=Date.now()-3600000-i*48600000;
    return {entry_key:'mtapi:7:example'+i,position_id:String(i+1),symbol:['DJI30','EURUSD','XAUUSD','US100'][i%4],
      side:i%3?'BUY':'SELL',volume:'0.2',open_time:new Date(close-720000).toISOString(),close_time:new Date(close).toISOString(),
      net_profit:[-45,112,63,-85,37,98,-24,-12,-18,150][i%10]};
  }):[];
  const detected = c => ({source: 'Synthetic preview', broker: c.broker_name, platform_host: c.broker_name === 'FundingPips' ? 'mtr.fundingpips.example' : 'mtr.example', masked_login: c.masked_login,
    currency: c.currency, reported_account_type: 'DEMO', balance: '101234.56', equity: '101180.10', observed_at: now(), not_supplied: ['starting_size', 'evaluation_phase', 'loss_limits']})
  return function handle(method, p, body) {
    if (p === '/auth/me') return [200, {user: {telegram_user_id: '900000001', first_name: 'Preview'}, accounts: []}]
    if (p === '/discipline/founder-access') return [200, {allowed: true}]
    if (p === '/connectors/matchtrader-api/connections' && method === 'GET') return [200, {service: {accepting_connections: true}, connections: s.cards.map(card => ({id: card.id, card}))}]
    if (p === '/connectors/matchtrader-api/connections' && method === 'POST') {
      if (body?.token !== SAMPLE_TOKEN) return [422, {detail: 'This preview accepts only the sample token from the guide: ' + SAMPLE_TOKEN}]
      const card = {...fundingpips, id: s.nextId, account_key: 'mtapi:' + s.nextId, masked_login: '…' + (5000 + s.nextId)}
      s.nextId++; s.cards.push(card); s.version = 0; s.profile = null
      return [200, {ok: true, card, connection: {id: card.id, status: 'active'}}]
    }
    const setup = p.match(/^\/account-setup\/connections\/(\d+)$/)
    if (setup) {
      const card = s.cards.find(c => c.id === Number(setup[1]))
      if (!card) return [404, {detail: 'Account not found'}]
      if (method === 'PUT') {
        if (body.base_version !== s.version) return [409, {detail: 'changed elsewhere', version: s.version, profile: s.profile}]
        s.version++; s.profile = body.profile
        return [200, {version: s.version, profile: s.profile, updated_at: now()}]
      }
      return [200, {connection_id: card.id, version: s.version, profile: s.profile, updated_at: null, detected: detected(card)}]
    }
    if (p === '/account-setup/profiles') return [200, {profiles: s.cards.map(c => ({connection_id: c.id, version: s.version, profile: s.profile}))}]
    const snap = p.match(/^\/connectors\/matchtrader-api\/connections\/(\d+)\/snapshot$/)
    if (snap) {
      const card = s.cards.find(c => c.id === Number(snap[1])), f = {status: 'fresh', is_stale: false, last_success_at: now(), last_error: null}
      return [200, {connection: card, summary: {balance: '101234.56', equity: '101180.10', fetched_at: now()}, server_time: now(), background_refresh: {enabled: true},
        positions: [], pending_orders: [], freshness: {summary: f, positions: f, pending_orders: f, closed_positions: f},
        history: {coverage_status: 'complete_for_requested_range', closed_entry_count: card.id===7?fills.length:0, period_stats: {net_profit: card.id===7?fills.reduce((sum,t)=>sum+t.net_profit,0):0}}}]
    }
    if (/\/trades$/.test(p)) return [200, {has_more: false, trades: p.endsWith('/7/trades')?fills:[]}]
    if (p === '/extension/news') return [200, {available: false}]
    if (p === '/discipline/today') return [404, {}]
    return [404, {detail: 'Not in this preview'}]
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const backends = {}
  const TYPES = {'.js': 'text/javascript; charset=utf-8', '.html': 'text/html; charset=utf-8'}
  http.createServer((req, res) => {
    const u = new URL(req.url, 'http://127.0.0.1')
    const send = (code, body, type = 'application/json') => { res.writeHead(code, {'Content-Type': type, 'Cache-Control': 'no-store'}); res.end(type === 'application/json' ? JSON.stringify(body) : body) }
    if (u.pathname === '/' ) { res.writeHead(302, {Location: '/founder-beta?scenario=new'}); return res.end() }
    if (u.pathname === '/landing/scenes.js') return send(200, fs.readFileSync(path.join(dir,'../public/landing/scenes.js')), TYPES['.js'])
    if (u.pathname === '/founder-beta') return send(200, page(), TYPES['.html'])
    if (u.pathname === '/__preview/reset') { backends[u.searchParams.get('scenario')] = null; return send(200, {ok: true}) }
    if (['/entry-data.js', '/workspace-data.js','/protection.js','/membership.js','/visual-data.js', '/review-data.js'].includes(u.pathname)) return send(200, fs.readFileSync(path.join(dir, u.pathname.slice(1))), TYPES['.js'])
    if (u.pathname.startsWith('/__preview/api/')) {
      const scenario = String(req.headers.authorization || '').replace(/^Bearer preview-/, '')
      if (!SCENARIOS[scenario]) return send(401, {detail: 'no preview session'})
      let raw = ''
      req.on('data', c => { raw += c; if (raw.length > 65536) req.destroy() })
      req.on('end', () => {
        let body = null; try { body = raw ? JSON.parse(raw) : null } catch { return send(400, {detail: 'bad json'}) }
        const backend = backends[scenario] || (backends[scenario] = createBackend(scenario))
        setTimeout(() => { const [code, out] = backend(req.method, u.pathname.slice('/__preview/api'.length), body); send(code, out) }, 250)
      })
      return
    }
    send(404, {detail: 'Not found'})
  }).listen(port, '127.0.0.1', () => console.log(`Synthetic onboarding preview: http://127.0.0.1:${port}/founder-beta?scenario=new  (scenarios: ${Object.keys(SCENARIOS).join(', ')})`))
}

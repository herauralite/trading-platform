// Browser-flow test for Discipline Phase 1 on the BUILT page (dist/app.html), with the synthetic
// preview backend (preview/fixtures.mjs + preview/discipline-fake.mjs). Real page code, real clicks.
// jsdom is not a real browser: layout is checked by hand in the preview (npm run preview:dashboard).
//   node browser-flow/discipline-flow.mjs dist
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import jsdomPkg from 'jsdom'
import { createPreviewBackend } from '../preview/fixtures.mjs'
const { JSDOM, VirtualConsole } = jsdomPkg

const dist = path.resolve(process.argv[2] || path.join(path.dirname(fileURLToPath(import.meta.url)), '../dist'))
const html = fs.readFileSync(path.join(dist, 'app.html'), 'utf8')
  .replace(/<script (?:defer )?src="(\/tali-[a-z-]+\.js)"( defer)?><\/script>/g, (_m, src) => `<script>${fs.readFileSync(path.join(dist, src), 'utf8')}</script>`)
  .replace(/<script[^>]*src="https?:[^"]*"[^>]*><\/script>/g, '')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
let pass = 0, fail = 0
function check (name, cond, detail = '') { if (cond) pass++; else fail++; console.log((cond ? 'PASS ' : 'FAIL ') + name + (cond ? '' : '  [' + String(detail).slice(0, 300) + ']')) }
function section (t) { console.log('\n== ' + t + ' ==') }
const until = async (fn, ms = 8000) => { const t = Date.now(); while (Date.now() - t < ms) { try { if (fn()) return true } catch { /* not yet */ } await sleep(50) } return false }
function rendered (w, el) {
  if (!el || !el.isConnected) return false
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
    if (n.hidden) return false
    const cs = w.getComputedStyle(n)
    if (cs.display === 'none' || cs.visibility === 'hidden') return false
  }
  return true
}

async function boot (scenario, { discipline = true } = {}) {
  const backend = createPreviewBackend(scenario, { discipline }), errors = [], requests = []
  const vc = new VirtualConsole()
  vc.on('jsdomError', (e) => { const t = String(e.message || e); if (!/Could not load|Not implemented|Could not parse CSS/.test(t)) errors.push(t.slice(0, 200)) })
  vc.on('error', (...a) => errors.push('console.error: ' + a.map(String).join(' ').slice(0, 200)))
  const dom = new JSDOM(html, { url: 'http://localhost:5199/app', runScripts: 'dangerously', virtualConsole: vc, pretendToBeVisual: true,
    beforeParse (w) {
      w.__TALI_CONFIG__ = { apiBase: 'http://localhost:5199/__preview/api/' + scenario }
      w.fetch = async (url, init = {}) => {
        const u = new URL(url); requests.push({ method: init.method || 'GET', path: u.pathname.replace(/^\/__preview\/api\/[a-z-]+/, ''), body: init.body || '' })
        if (!u.pathname.startsWith('/__preview/api/')) throw new TypeError('blocked: ' + u.href)
        const out = await backend.handle(init.method || 'GET', u.pathname.replace(/^\/__preview\/api\/[a-z-]+/, '') + u.search, init.body || '')
        return { ok: out.status < 300, status: out.status, headers: { get: () => 'application/json' }, json: async () => out.body, text: async () => JSON.stringify(out.body) }
      }
      w.localStorage.setItem('tali_session_token_v1', 'preview-session')
      w.localStorage.setItem('tali_user_v1', JSON.stringify({ telegramUserId: '424242', telegram_user_id: '424242', firstName: 'Preview' }))
      w.sessionStorage.setItem('tali_tg_done', '1'); w.sessionStorage.setItem('tali_pw_ok', '1')
      w.matchMedia = () => ({ matches: false, addListener () {}, removeListener () {}, addEventListener () {}, removeEventListener () {} })
      w.scrollTo = () => {}; w.Element.prototype.scrollIntoView = () => {}
      w.ResizeObserver = w.ResizeObserver || class { observe () {} disconnect () {} }
    } })
  const w = dom.window, $ = (q) => w.document.querySelector(q)
  await until(() => w.eval('typeof activeAcct') === 'string' && w.eval('taliSessionAccepted'))
  await sleep(500)
  const page = () => w.document.getElementById('page-discipline')
  const submit = async (kind) => { $(`form[data-form="${kind}"]`).dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true })); await sleep(250) }
  const choose = (name, value) => { const r = $(`#page-discipline input[name="${name}"][value="${value}"]`); r.click(); return r }
  return { w, $, errors, requests, backend, page, submit, choose, text: () => page().textContent.replace(/\s+/g, ' ') }
}

section('rollout off: no Discipline anywhere, dashboard unchanged')
{
  const p = await boot('challenge', { discipline: false })
  const nav = p.$('.bnav-item[data-page="challenges"]')
  nav.click(); await sleep(300)
  check('Review opens with the private routine hidden', rendered(p.w, nav) && !rendered(p.w, p.page()))
  p.$('.bnav-item[data-page="dash"]').click()
  check('the four workspace destinations still render', ['dash', 'accounts', 'analytics', 'challenges'].every((id) => rendered(p.w, p.$(`.bnav-item[data-page="${id}"]`))))
  check('the API limit-alert disclosure is still visible on the dashboard', rendered(p.w, p.$('#apiAlertCapability')))
  check('no page errors', !p.errors.length, p.errors.join(' | '))
}

section('new user, no account: the whole rest-day routine without trading')
{
  const p = await boot('empty')
  const nav = p.$('.bnav-item[data-page="challenges"]')
  check('Review remains available before the private routine loads', rendered(p.w, nav))
  nav.click(); await until(() => /steps done/.test(p.text()))
  check('Review renders the private routine after server authorization', rendered(p.w, p.page()))
  check('Discipline page is shown and the dashboard is not', rendered(p.w, p.page()) && !rendered(p.w, p.$('#page-dash')))
  check('nav marks Review as the current page', nav.getAttribute('aria-current') === 'page')
  check('new user: 0 of 4, no account needed, no invented history', /0 of 4 steps done/.test(p.text()) && /No account connected/.test(p.text()) && /Every step of your routine works without an account/.test(p.text()) &&
    [...p.page().querySelectorAll('.dsc-cal li')].every((li) => /s-before_start|s-today/.test(li.className)))
  check('Pace (the existing turtle) appears, decorative only', !!p.$('#page-discipline .dsc-pace .pace') && p.$('#page-discipline .dsc-pace').getAttribute('aria-hidden') === 'true')

  p.choose('emotion', 'tired')
  check('a tired check-in suggests a lighter session or rest', /A lighter session or a rest day may be the right choice/.test(p.$('[data-guidance]').textContent) && rendered(p.w, p.$('[data-guidance]')))
  await p.submit('prepare')
  check('preparation completes the first step', /1 of 4 steps done/.test(p.text()))

  p.choose('day_type', 'rest')
  check('rest day hides trading boundaries', !rendered(p.w, p.$('[data-trading-fields]')))
  await p.submit('plan')
  check('rest day completes the plan step', /2 of 4 steps done/.test(p.text()) && /Rest day/.test(p.$('.dsc-plan').textContent))
  const planPut = p.requests.filter((r) => r.path === '/discipline/today/plan').pop()
  check('no trading fields were sent for a rest day', !/max_trades|risk_per_trade|daily_stop/.test(planPut.body), planPut.body)

  p.$('[data-learn]').click(); await sleep(400)
  check('the lesson button opens the existing Challenges page', rendered(p.w, p.$('#page-challenges')))
  await until(() => p.$('[data-quiz="daily"]'))
  const xpBefore = p.$('.quest .qstats h2').textContent
  p.$('[data-quiz="daily"][data-option="1"]').click(); await sleep(400)
  const xpAfter = p.$('.quest .qstats h2').textContent
  check('Challenges awards its XP once, as before', xpBefore === '140 XP' && xpAfter === '160 XP', xpBefore + ' -> ' + xpAfter)
  await until(() => /3 of 4 steps done/.test(p.text()))
  check('the answered quiz completes the learning step in Discipline', /3 of 4 steps done/.test(p.text()) && /answered in Challenges/.test(p.text()))
  check('Discipline does not award XP', !/\+\d+ XP/.test(p.text()) && p.$('.quest .qstats h2').textContent === '160 XP')

  await p.submit('reflect')
  check('an empty reflection is not accepted', /at least one question/.test(p.$('form[data-form="reflect"]').textContent) && /3 of 4/.test(p.text()))
  p.choose('followed_plan', 'not_applicable'); p.choose('feeling', 'calm')
  await p.submit('reflect')
  check('reflection completes the routine', /Routine complete/.test(p.text()) && /See you tomorrow/.test(p.text()))
  check('consistency counts the rest-day routine', /1\s*day in a row/.test(p.text()) && /s-today t-complete/.test(p.$('.dsc-cal li:last-child').className))
  check('the completed day never urges trading', !/open a (trade|position)|trade now|keep your streak/i.test(p.text()))
  const dayPuts = p.requests.filter((r) => r.method === 'PUT' && r.path.startsWith('/discipline/'))
  check('every write targets the server day and carries a request id', dayPuts.every((r) => { const b = JSON.parse(r.body); return b.date && /^[A-Za-z0-9_-]{8,}$/.test(b.request_id) }))
  check('no page errors', !p.errors.length, p.errors.join(' | '))
}

section('existing user with an API account: Guardian read-out and partial routine')
{
  const p = await boot('positions')
  p.$('.bnav-item[data-page="challenges"]').click(); await until(() => /steps done/.test(p.text()))
  await until(() => /Confirmed/.test(p.$('.dsc-guardian').textContent), 6000)
  const g = p.$('.dsc-guardian').textContent.replace(/\s+/g, ' ')
  check('yesterday was reflected on the day, so no late-reflection prompt', !p.$('.dsc-reflect-prev'))
  check('partial routine restored from the server', /2 of 4 steps done/.test(p.text()) && /Wait for high-quality setups/.test(p.text()))
  check('Guardian figures show with their confidence label', /Daily loss room/.test(g) && /\$359\.75 left/.test(g) && /Confirmed/.test(g), g)
  check('limit alerts are disclosed as not available', /Limit alerts: not available for this account/.test(g))
  check('the read-out is not used to judge the routine', /not used to judge your routine/.test(g))
  check('consistency shows the existing run', /3\s*days in a row/.test(p.text()) && /3\s*longest run/.test(p.text()))
  const plan = p.$('.dsc-plan').textContent
  check('the personal plan is labelled as personal boundaries', /do not change broker settings, block or close trades/.test(plan))
  p.$('[data-guardian]').click(); await sleep(400)
  check('Review in Guardian opens the dashboard and records the optional review', rendered(p.w, p.$('#page-dash')) && p.requests.some((r) => r.path === '/discipline/today/activity'))
  check('the dashboard still shows its meters and the alert disclosure', rendered(p.w, p.$('#challengeBlock')) && rendered(p.w, p.$('#apiAlertCapability')))
  check('no page errors', !p.errors.length, p.errors.join(' | '))
}

section('unconfirmed Guardian data and a returning user')
{
  const p = await boot('unconfirmed')
  p.$('.bnav-item[data-page="challenges"]').click(); await until(() => /steps done/.test(p.text()))
  await until(() => /Unavailable/.test(p.$('.dsc-guardian').textContent) && !/Checking/.test(p.$('.dsc-guardian').textContent), 6000)
  const g = p.$('.dsc-guardian').textContent.replace(/\s+/g, ' ')
  check('missing figures read Unavailable, never a number', /Unavailable/.test(g) && !/Confirmed/.test(g), g)
  check('the routine stays usable', !!p.$('form[data-form="reflect"]') && /3 of 4 steps done/.test(p.text()))
  const prevDetails = p.$('.dsc-prev-details')
  check('the late reflection starts as a compact prompt, not a full form', prevDetails && !prevDetails.open && /Reflect on /.test(prevDetails.querySelector('summary').textContent))
  prevDetails.querySelector('summary').click(); await sleep(100)
  const prev = p.$('form[data-form="reflect-prev"]')
  check('yesterday (started, not reflected) offers a clearly labelled late reflection', prevDetails.open && rendered(p.w, prev) && /Yesterday’s reflection/.test(p.$('.dsc-reflect-prev').textContent) && /marked as reflected late/.test(p.$('.dsc-reflect-prev').textContent))
  prev.querySelector('input[name="followed_plan"][value="partly"]').click()
  prev.dispatchEvent(new p.w.Event('submit', { bubbles: true, cancelable: true })); await sleep(300)
  const latePut = p.requests.filter((r) => r.path === '/discipline/today/reflect').pop()
  check('the late reflection is filed to yesterday, not today', latePut && JSON.parse(latePut.body).date !== p.w.TaliDiscipline.state().date && /3 of 4 steps done/.test(p.text()) && p.w.TaliDiscipline.state().reflect === null)
  check('it is shown as reflected late and completes yesterday', /Reflected late, on/.test(p.$('.dsc-reflect-prev').textContent) && p.w.TaliDiscipline.state().previous_day.status === 'complete')
  const r = await boot('challenge')
  r.$('.bnav-item[data-page="challenges"]').click(); await until(() => /steps done/.test(r.text()))
  check('a returning user is welcomed back without shame', /Welcome back\. Today is another opportunity to practice\./.test(r.text()) && !/missed|failed|broke/i.test(r.$('.dsc-bubble').textContent))
  check('days without a routine are labelled neutrally', [...r.page().querySelectorAll('.dsc-cal li.s-no_routine')].length > 0 && /No routine recorded/.test(r.page().querySelector('.dsc-cal li.s-no_routine').textContent))
}

console.log(`\n${pass}/${pass + fail} browser-flow checks passed`)
process.exit(fail ? 1 : 0)

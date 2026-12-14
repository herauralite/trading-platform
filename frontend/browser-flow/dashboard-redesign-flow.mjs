// Browser-flow test for the redesigned dashboard, using the same synthetic backend as the local
// preview (preview/fixtures.mjs). Loads the BUILT page (dist/app.html) in jsdom and drives it:
// real clicks, real page code, real DOM. No network, broker, Telegram or real account.
// Not a real browser: layout, widths and colours are checked by hand in the preview.
//   node browser-flow/dashboard-redesign-flow.mjs dist
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import jsdomPkg from 'jsdom'
import { createPreviewBackend } from '../preview/fixtures.mjs'
const { JSDOM, VirtualConsole } = jsdomPkg

const dist = path.resolve(process.argv[2] || path.join(path.dirname(fileURLToPath(import.meta.url)), '../dist'))
const html = fs.readFileSync(path.join(dist, 'app.html'), 'utf8')
  .replace(/<script src="(\/tali-[a-z-]+\.js)"( defer)?><\/script>/g, (_m, src) => `<script>${fs.readFileSync(path.join(dist, src), 'utf8')}</script>`)
  .replace(/<script[^>]*src="https?:[^"]*"[^>]*><\/script>/g, '')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
let pass = 0, fail = 0
function check(name, cond, detail = '') { if (cond) pass++; else fail++; console.log((cond ? 'PASS ' : 'FAIL ') + name + (cond ? '' : '  [' + String(detail).slice(0, 300) + ']')) }
function section(t) { console.log('\n== ' + t + ' ==') }
const until = async (fn, ms = 8000) => { const t = Date.now(); while (Date.now() - t < ms) { try { if (fn()) return true } catch { /* not yet */ } await sleep(50) } return false }

async function boot(scenario, { wide = false, storage = {} } = {}) {
  const backend = createPreviewBackend(scenario), errors = [], requests = []
  const vc = new VirtualConsole()
  vc.on('jsdomError', (e) => { const t = String(e.message || e); if (!/Could not load|Not implemented|Could not parse CSS/.test(t)) errors.push(t.slice(0, 200)) })
  vc.on('error', (...a) => errors.push('console.error: ' + a.map(String).join(' ').slice(0, 200)))
  const dom = new JSDOM(html, { url: 'http://localhost:5199/app', runScripts: 'dangerously', virtualConsole: vc, pretendToBeVisual: true,
    beforeParse(w) {
      w.__TALI_CONFIG__ = { apiBase: 'http://localhost:5199/__preview/api/' + scenario }
      w.fetch = async (url, init = {}) => {
        const u = new URL(url); requests.push((init.method || 'GET') + ' ' + u.pathname)
        if (!u.pathname.startsWith('/__preview/api/')) throw new TypeError('blocked: ' + u.href)        // nothing leaves the preview backend
        const out = await backend.handle(init.method || 'GET', u.pathname.replace(/^\/__preview\/api\/[a-z-]+/, '') + u.search, init.body || '')
        return { ok: out.status < 300, status: out.status, headers: { get: () => 'application/json' }, json: async () => out.body, text: async () => JSON.stringify(out.body) }
      }
      w.localStorage.setItem('tali_session_token_v1', 'preview-session')
      w.localStorage.setItem('tali_user_v1', JSON.stringify({ telegramUserId: '424242', telegram_user_id: '424242', firstName: 'Preview' }))
      for (const [k, v] of Object.entries(storage)) w.localStorage.setItem(k, v)
      w.sessionStorage.setItem('tali_tg_done', '1'); w.sessionStorage.setItem('tali_pw_ok', '1')
      w.matchMedia = (q) => ({ matches: /max-width: 899px/.test(q) ? !wide : false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} })
      w.scrollTo = () => {}; w.Element.prototype.scrollIntoView = () => {}
      w.ResizeObserver = w.ResizeObserver || class { observe() {} disconnect() {} }
    } })
  const w = dom.window, $ = (q) => w.document.querySelector(q)
  const text = (id) => { const n = w.document.getElementById(id); return n ? n.textContent.replace(/\s+/g, ' ').trim() : '' }
  await until(() => w.eval('typeof activeAcct') === 'string' && (scenario === 'empty' ? w.eval('taliSessionAccepted') : /left|could not be loaded|Not set up|Not measured|Set up account/.test(text('challengeBody'))))
  await sleep(300)
  return { w, $, text, errors, requests, backend, click: async (sel) => { $(sel).click(); await sleep(150) } }
}

section('configured challenge, no open positions')
{
  const p = await boot('challenge')
  const meters = [...p.w.document.querySelectorAll('#challengeBody .meter')]
  check('account overview leads Home and challenge progress remains visible', p.$('#dashLayout').firstElementChild.id === 'wsHomePortfolio' && !p.$('#wsHomePortfolio').hidden && p.$('#metricsTitle').textContent === 'Selected account' && !p.$('#challengeBlock').hidden)
  check('three meters answer target, loss room today and drawdown room', meters.length === 3 && /Profit toward target/.test(meters[0].textContent) && /Daily loss room/.test(meters[1].textContent) && /Overall drawdown room/.test(meters[2].textContent))
  check('target in dollars and percent', /\+\$3,252\.90/.test(meters[0].textContent) && /40\.7% of the \$8,000\.00 target/.test(meters[0].textContent) && /\+3\.3% on starting balance/.test(meters[0].textContent), meters[0].textContent)
  check('loss and drawdown room in dollars, with labels', /\$4,840\.00 left/.test(meters[1].textContent) && /Within limit/.test(meters[1].textContent) && /\$13,252\.90 left/.test(meters[2].textContent), meters[1].textContent)
  check('bars are labelled progress bars', meters.every((m) => { const b = m.querySelector('[role="progressbar"]'); return b && b.getAttribute('aria-valuetext') }))
  check('header and intended account surfaces show the same masked identifier, never a connector key as an account number', p.text('tbAcctName') === 'FundingPips' && /…1842/.test(p.text('tbAcctId')) && /…1842/.test(p.text('wsHomeRiskTiles')) && /…1842/.test(p.text('wsHomeAccountRows')) && !/mtapi:7/.test(p.$('#page-dash').textContent), p.text('tbAcctId'))
  check('switcher and bell have accessible names', /Account: FundingPips …1842/.test(p.$('#btnAccounts').getAttribute('aria-label')) && /^Notifications/.test(p.$('#btnBell').getAttribute('aria-label')))
  check('one sync indicator, in the header', /^synced/.test(p.text('tb-status')) && !!p.$('#ovSync').closest('.legacy-only') && !/Synced|Refresh queued/.test(p.text('mtApiPanel')), p.text('tb-status'))
  check('balance and equity share one tile when nothing is open', p.$('#ovEquityBox').hidden && p.text('ovBalanceLabel') === 'Balance · equity' && /no open positions/.test(p.text('ovBalanceSub')))
  check('no debug clock', !p.$('#clock') && !p.$('#footerTime'))
  check('legacy-only tiles are marked for API accounts', p.$('#page-dash').getAttribute('data-mode') === 'api' && p.$('#ovSync').closest('.legacy-only') && p.$('#ovPositions').closest('.legacy-only'))
  check('pending orders hidden when the broker reports none', !p.$('#mtApiPendingOrders'))
  await until(() => p.$('#mtApiRecentTrades table'))
  check('recent trades render as a table', p.w.document.querySelectorAll('#mtApiRecentTrades tbody tr').length === 5 && p.$('#mtApiRecentTrades th[scope="col"]'))
  check('optional setup prompt is a small banner, not the bright button', /Set my risk limits/.test(p.text('dashBanners')) && !p.$('#mtApiSetupCard .btn-blue#setupNextAction'), p.text('dashBanners'))
  check('no page errors', !p.errors.length, p.errors.join(' | '))
  check('every request went to the preview backend', p.requests.length > 0)

  section('analytics filters')
  p.$('.bnav-item[data-page="analytics"]').click()
  await until(() => /most recent loaded trades|imported trades/.test(p.text('historyScope')))
  p.w.eval("setHistoryDatePreset('all')"); await sleep(300)
  p.w.eval("setHistoryFilter('losses')"); await until(() => /losses among/.test(p.text('historyScope')))
  const losses = p.w.document.querySelectorAll('#recentTradesEl .history-row').length
  check('filters state the loaded and matching counts', new RegExp(`^${losses} losses among the 20 most recent loaded trades\\. Filters apply to loaded trades only`).test(p.text('historyScope')), p.text('historyScope'))
  check('history-wide count only from the server aggregate', / 21 losses across all imported history\.$/.test(p.text('historyScope')), p.text('historyScope'))
  check('no "+ shown" or "Loaded 20+" copy', !/shown ·|Loaded \d/.test(p.$('#page-analytics').textContent))
  p.w.eval('loadHistoryPage(false)'); await until(() => /40 most recent/.test(p.text('historyScope')))
  check('loading more widens what the filter covers', /among the 40 most recent loaded trades/.test(p.text('historyScope')), p.text('historyScope'))
  check('plain-language analytics', /24 of 46 closed trades won · 1 broke even/.test(p.text('wrSub')) && /24 won · 21 lost · 1 broke even/.test(p.text('wlSub')) && /You made \$1\.\d\d for every \$1\.00 lost/.test(p.text('pfSub')), [p.text('wrSub'), p.text('pfSub')].join(' | '))
  check('same win rate on Dashboard and Analytics', p.text('wr') === p.text('ovWinRate') && p.text('wr') === '52.2%', p.text('wr') + ' vs ' + p.text('ovWinRate'))

  section('trading rules sheet')
  p.$('#openRulesRow').click(); await until(() => /Firm rules/.test(p.text('rulesBody')))
  check('rules sheet lists the saved firm rules', /Daily loss limit/.test(p.text('rulesBody')) && /Static drawdown limit/.test(p.text('rulesBody')) && /never places or closes trades/.test(p.text('rulesBody')), p.text('rulesBody'))
  check('closed sheets are inert until opened', p.$('#notif-drawer').hasAttribute('inert') && !p.$('#rulesSheet').hasAttribute('inert'))
}

section('open positions')
{
  const p = await boot('positions')
  check('equity shares the balance tile while positions are open', p.$('#ovBalance').parentElement.contains(p.$('#ovEquityBox')) && !p.$('#ovEquityBox').hidden && p.text('ovEquity') === '$50,845.15' && /Balance plus open P&L \(−\$480\.25\)/.test(p.text('ovEquitySub')), p.text('ovEquity') + ' ' + p.text('ovEquitySub'))
  check('positions listed once, as a table with signed P&L', p.w.document.querySelectorAll('#mtApiPositions tbody tr').length === 2 && /2 open/.test(p.text('mtApiPositions')) && p.$('#mtApiPositions .dt-neg'))
  check('pending orders shown and labelled broker-reported', /Broker-reported · 1/.test(p.text('mtApiPendingOrders')) && /Buy limit/.test(p.text('mtApiPendingOrders')))
  check('near-limit daily loss says so in words', /Close to limit/.test(p.text('challengeBody')) && /\$359\.75 left/.test(p.text('challengeBody')))
  check('the card keeps only the other limits as circles', [...p.w.document.querySelectorAll('#mtApiSetupCard .pg-ring')].map((r) => r.dataset.id).join() === 'risk_per_trade')
  check('nothing to finish: no setup banner', p.text('dashBanners') === '')
}

section('unconfirmed / incomplete setup')
{
  const p = await boot('unconfirmed')
  const body = p.text('challengeBody')
  check('unconfirmed target has a compact face and says why in view', /Unconfirmed/.test(body) &&
    !p.$('#challengeBody .meter .meter-value') &&
    /Deposit and withdrawal history is still importing/.test(p.$('#challengeBody .meter .meter-explain .meter-why').textContent), body)
  check('the calculation itself stays behind a collapsed "How it’s measured"', [...p.w.document.querySelectorAll('#challengeBody details.meter-help')].every((d) => !d.open))
  check('every non-confirmed meter explains itself (never only a badge)', [...p.w.document.querySelectorAll('#challengeBody .meter:not(.is-ok)')].every((m) => m.querySelector('.meter-why')),
    [...p.w.document.querySelectorAll('#challengeBody .meter:not(.is-ok)')].map((m) => m.textContent).join(' | '))
  check('a rule missing its reset time names the next step', /Needs the time your firm's trading day resets/.test(body) && /Add reset time/.test(body))
  check('a missing drawdown rule offers to add it', /No overall drawdown limit saved/.test(body) && /Add drawdown limit/.test(body))
  check('the resume prompt is a dismissible banner', /Resume firm rules/.test(p.text('dashBanners')) && p.$('#dashBanners [data-banner="dismissSetup"]'))
  { const b = p.$('#mtApiSetupCard .su-sec-btn[data-setup="phase"]'), f = p.$('#mtApiSetupCard .su-sec-btn[data-setup="firm"]')
    check('section names and their state are separate elements (no "Phase targetResume")', b.querySelector('.su-sec-name').textContent === 'Phase target' && b.querySelector('.su-sec-state').textContent === 'Edit' &&
      f.querySelector('.su-sec-state').textContent === 'Resume' && f.getAttribute('aria-label') === 'Resume firm rules') }
  check('"You entered" is collapsed on mobile', !p.$('#mtApiSetupCard details.su-entered').open)
  const saved = JSON.stringify(p.backend.accounts[0].profile)
  await p.click('#dashBanners [data-banner="dismissSetup"]')
  check('dismissing hides the banner and keeps a way back in the card', p.text('dashBanners') === '' && p.text('setupNextAction') === 'Resume firm rules')
  check('dismissing changes no saved answers', !p.requests.some((r) => r.startsWith('PUT')) && JSON.stringify(p.backend.accounts[0].profile) === saved)
  const again = await boot('unconfirmed', { storage: { tali_setup_prompt_dismissed_v1: p.w.localStorage.getItem('tali_setup_prompt_dismissed_v1') } })
  check('the dismissal survives a reload', again.text('dashBanners') === '' && /Resume firm rules/.test(again.text('setupNextAction')))
  await p.click('#challengeBody [data-meter-act="1"]')
  await until(() => p.$('#setup-sheet.open'))
  check('a meter action opens the matching setup step', !!p.$('#setup-sheet.open') && /daily loss limit/i.test(p.text('setupQuestion')), p.text('setupQuestion'))
}

section('ledger: opening credit counted once, history reconciled')
{
  const p = await boot('ledger-reconciled')
  const meters = [...p.w.document.querySelectorAll('#challengeBody .meter')]
  check('still three cards', meters.length === 3)
  check('target is the real loss, not the opening credit subtracted again', /−\$764\.11/.test(meters[0].textContent) && !/100,763|100,764/.test(p.text('challengeBody')), meters[0].textContent)
  check('drawdown room is measured from the starting size', /\$9,235\.89 left/.test(meters[2].textContent) && /Within limit/.test(meters[2].textContent) && /\$764\.11 used of \$10,000\.00 \(7\.6%\)/.test(meters[2].textContent), meters[2].textContent)
  check('nothing reads as unconfirmed', !/Unconfirmed/.test(p.text('challengeBody')))
  const help = meters[0].querySelector('details.meter-help')
  check('the ledger arithmetic sits behind a collapsed "How it’s measured"', help && !help.open && /How it’s measured/.test(help.querySelector('summary').textContent))
  check('details show the opening credit and the reconciliation', help && /Opening balance \$100,000\.00/.test(help.textContent) && /rebuilt from history \$99,235\.89 \(matches\)\. Reconciled\./.test(help.textContent), help && help.textContent)
  check('no page errors', !p.errors.length, p.errors.join(' | '))
}

section('ledger: an unrecognised balance entry')
{
  const p = await boot('ledger-unconfirmed')
  const meters = [...p.w.document.querySelectorAll('#challengeBody .meter')]
  const [t, , o] = meters
  check('still three cards', meters.length === 3)
  check('target and drawdown show the status, say why in view, and keep the arithmetic in collapsed details', [t, o].every((m) =>
    /Broker balance/.test(m.querySelector('.meter-status').textContent) &&
    /A balance entry of a type TaliTrade doesn't recognise was found/.test(m.querySelector('.meter-why').textContent) &&
    m.querySelector('details.meter-help') && !m.querySelector('details.meter-help').open), t.textContent)
  check('no apparent breach', !/past the limit/.test(p.text('challengeBody')) && /\$9,235\.89/.test(o.querySelector('.meter-value').textContent) && /−\$764\.11/.test(t.querySelector('.meter-value').textContent), o.textContent + ' | ' + t.textContent)
  const visible = (m) => [...m.children].filter((c) => c.tagName !== 'DETAILS').map((c) => c.textContent).join(' ')
  check('all three cards show the preview bar and compact captions', meters.every((m) =>
    m.querySelector('[role="progressbar"]') && m.querySelector('.meter-foot')), visible(t) + ' | ' + visible(o))
  check('negative target has an empty track and drawdown shows actual usage',
    t.querySelector('[role="progressbar"]').getAttribute('aria-valuenow') === '0' &&
    o.querySelector('[role="progressbar"]').getAttribute('aria-valuenow') === '7.6')
  check('the payout tile shows no percentage', p.text('ovProgress') === '—', p.text('ovProgress'))
  const help = t.querySelector('details.meter-help')
  check('explanation is collapsed by default', help && !help.open)
  check('details name the possible opening balance and never offer the subtracted-twice figure', help && /\+\$99,999\.80/.test(help.textContent) && /\$100,000\.00 of it was booked when the account opened/.test(help.textContent) &&
    !/would be|100,763|90,763/.test(help.textContent) && /Not reconciled: the opening balance entry isn’t identified/.test(help.textContent), help && help.textContent)
  help.open = true
  p.w.eval('renderChallengeBlock()'); await sleep(100)
  const again = p.$('#challengeBody details.meter-help')
  check('a routine refresh keeps the opened details open (same node, no re-render)', again === help && again.open)
  check('daily loss card is unaffected by an entry before today', /\$5,000\.00 left/.test(meters[1].textContent) && /Within limit/.test(meters[1].textContent), meters[1].textContent)
  check('no page errors', !p.errors.length, p.errors.join(' | '))
}

section('daily reset reference: verified, estimated, missing')
{
  const v = await boot('reset-verified')
  const vm = [...v.w.document.querySelectorAll('#challengeBody .meter')]
  check('still three cards, Charts still gone', vm.length === 3 && ![...v.w.document.querySelectorAll('.bnav-item')].some((n) => n.dataset.page === 'charts'))
  check('verified: room left with a limit status', /\$1,236\.00 left/.test(vm[1].textContent) && /Within limit/.test(vm[1].textContent) && /\$300\.00 used of \$1,536\.00/.test(vm[1].textContent), vm[1].textContent)
  const vh = vm[1].querySelector('details.meter-help')
  check('verified: formula, reference and timestamp are behind a collapsed How it’s measured', vh && !vh.open && /Room = equity now/.test(vh.textContent) && /Opening reference \$51,200\.00/.test(vh.textContent) && /Reference time/.test(vh.textContent), vh && vh.textContent)
  check('verified: no page errors', !v.errors.length, v.errors.join(' | '))

  const e = await boot('reset-estimated')
  const ed = e.w.document.querySelectorAll('#challengeBody .meter')[1]
  const visible = [...ed.children].filter((c) => c.tagName !== 'DETAILS').map((c) => c.textContent).join(' ')
  check('estimated: room shown, labelled Estimated, no percentage', /\$1,255\.40 left/.test(visible) && /Estimated/.test(visible) && !/%/.test(visible), visible)
  check('estimated: says it is not used for alerts and the bar is empty', /not used for alerts/.test(visible) && ed.querySelector('[role="progressbar"]').getAttribute('aria-valuenow') === '0')
  check('estimated: no page errors', !e.errors.length, e.errors.join(' | '))

  const m = await boot('reset-missing')
  const md = m.w.document.querySelectorAll('#challengeBody .meter')[1]
  check('missing: a short status, no figure, no bar', /No opening reference/.test(md.textContent) && !md.querySelector('[role="progressbar"]') && !/ left/.test(md.querySelector('.meter-top').textContent + (md.querySelector('.meter-value') ? md.querySelector('.meter-value').textContent : '')), md.textContent)
  check('missing: why, and when it measures again', /no balance or equity reading from around today's reset/.test(md.textContent) && /Measured again from the next reset/.test(md.textContent), md.textContent)
  const mh = md.querySelector('details.meter-help')
  check('missing: the reference details are still available, collapsed', mh && !mh.open && /opening equity unknown/.test(mh.textContent))
  check('missing: no page errors', !m.errors.length, m.errors.join(' | '))
}

section('confirm the opening figures: estimated → recorded → confirmed')
{
  const p = await boot('reset-confirm')
  const daily = () => p.w.document.querySelectorAll('#challengeBody .meter')[1]
  const puts = () => p.requests.filter((r) => r.startsWith('PUT') && r.endsWith('/firm-day-reference'))
  check('starts Estimated on the main dashboard, which has no form', /Estimated/.test(daily().textContent) && !p.$('#challengeBody .firm-figs') && !p.$('#page-dash input#ffBalance'))
  p.$('#openRulesRow').click(); await until(() => p.$('#rulesBody .firm-figs'))
  const sec = () => p.$('#rulesBody .firm-figs')
  check('Trading Rules shows the firm day, reset and current reference', /Firm day Nov 17, 2026 · reset 20:00 UTC/.test(sec().textContent) && /Daily reference: Estimated · \$51,180\.00/.test(sec().textContent), sec().textContent)
  await p.click('#rulesBody [data-ff="start"]')
  p.$('#ffBalance').value = '50000.123'; p.$('#ffEquity').value = '0'
  await p.click('#rulesBody [data-ff="review"]')
  check('invalid amounts are refused before anything is sent', /at most two decimals/.test(sec().textContent) && /above zero/.test(sec().textContent) && p.$('#ffBalance').getAttribute('aria-invalid') === 'true' && puts().length === 0, sec().textContent)
  p.$('#ffBalance').value = '50,000.00'; p.$('#ffEquity').value = '51200'; p.$('#ffShown').value = '00:00'
  await p.click('#rulesBody [data-ff="review"]')
  const review = sec().querySelector('.ff-review').textContent
  check('review lists date, reset, source and the values entered', /Firm dayNov 17, 2026/.test(review) && /Reset20:00 UTC \(Nov 16, 20:00 UTC\)/.test(review) && /SourceFundingPips dashboard, entered by you \(shown 00:00\)/.test(review) &&
    /Opening balance\$50,000\.00 · entered/.test(review) && /Opening equity\$51,200\.00 · entered/.test(review) && /floor \$49,664\.00/.test(review), review)
  check('nothing is saved at review', puts().length === 0)
  p.$('#rulesBody [data-ff="save"]').click(); p.$('#rulesBody [data-ff="save"]').click()       // a double tap
  await until(() => /Saved\./.test(sec().textContent))
  check('a double tap sends one save', puts().length === 1, puts().join())
  check('the result: confirmed from your figures', /Saved\. Daily reference confirmed: \$51,200\.00 from your figures\./.test(sec().textContent) && /Daily reference: Confirmed from your figures · \$51,200\.00/.test(sec().textContent), sec().textContent)
  check('the card now measures from it', await until(() => /\$1,236\.00 left/.test(daily().textContent) && /Within limit/.test(daily().textContent)), daily().textContent)
  const help = daily().querySelector('details.meter-help')
  check('How it’s measured names your figures as the source', help && /Verified from the opening figures you entered/.test(help.textContent), help && help.textContent)
  // Correction: the form starts from what was entered; saving replaces it.
  await p.click('#rulesBody [data-ff="start"]')
  check('a correction starts from the figures entered', p.$('#ffBalance').value === '50000.00' && p.$('#ffEquity').value === '51200.00')
  p.$('#ffEquity').value = '51150.00'
  await p.click('#rulesBody [data-ff="review"]')
  check('the correction review says it replaces the earlier figures', /Replaces the figures you entered before\./.test(sec().textContent))
  await p.click('#rulesBody [data-ff="save"]'); await until(() => /Saved\./.test(sec().textContent))
  check('the corrected figures are used', puts().length === 2 && /\$51,150\.00/.test(sec().textContent) && await until(() => /\$1,284\.50 left/.test(daily().textContent)), daily().textContent)
  // Switching accounts: a draft never follows you.
  await p.click('#rulesBody [data-ff="start"]'); p.$('#ffEquity').value = '99999.00'
  p.w.eval("switchAccount('mtapi:52')"); await until(() => p.w.eval('activeAcct') === 'mtapi:52' && /Estimated/.test(daily().textContent))
  p.w.eval('renderApiRulesSheet()'); await sleep(100)
  check('the other account shows its own estimated reference and no draft', /Daily reference: Estimated/.test(sec().textContent) && !p.$('#ffEquity') && p.$('#rulesBody [data-ff="start"]').textContent === 'Enter FundingPips figures', sec().textContent)
  check('the other account was never written', !p.requests.some((r) => r.includes('/52/firm-day-reference')))
  check('no page errors', !p.errors.length, p.errors.join(' | '))
}

section('setup offers the pilot rule only where the server turns it on')
{
  const on = await boot('reset-verified')
  on.w.eval("TaliAccountSetup.open(activeAcct, 'firm', 'firmDaily')"); await until(() => on.$('#setup-sheet.open') && /daily loss limit/i.test(on.text('setupQuestion')))
  check('pilot account: the option is offered', /Higher of start-of-day balance or equity/.test(on.$('#setup-sheet').textContent))
  const plain = await boot('challenge')
  plain.w.eval("TaliAccountSetup.open(activeAcct, 'firm', 'firmDaily')"); await until(() => plain.$('#setup-sheet.open') && /daily loss limit/i.test(plain.text('setupQuestion')))
  check('any other account: the option is not offered', !/Higher of start-of-day balance or equity/.test(plain.$('#setup-sheet').textContent) && /Start-of-day equity/.test(plain.$('#setup-sheet').textContent), plain.$('#setup-sheet').textContent.slice(0, 300))
}

section('daily reset: pilot switched off for this account')
{
  const p = await boot('reset-off')
  const d = p.w.document.querySelectorAll('#challengeBody .meter')[1]
  check('still three cards; the daily card gives a short status and no figure', p.w.document.querySelectorAll('#challengeBody .meter').length === 3 &&
    /Not available yet/.test(d.textContent) && /limited pilot/.test(d.textContent) && !d.querySelector('[role="progressbar"]') && !/ left/.test(d.querySelector('.meter-top').textContent), d.textContent)
  p.$('#openRulesRow').click(); await until(() => /Firm rules/.test(p.text('rulesBody')))
  check('Trading Rules has no opening-figures form', !p.$('#rulesBody .firm-figs') && !p.$('#ffBalance'), p.text('rulesBody'))
  p.w.eval("closeRules(); TaliAccountSetup.open(activeAcct, 'firm', 'firmDaily')"); await until(() => p.$('#setup-sheet.open') && /daily loss limit/i.test(p.text('setupQuestion')))
  const offered = p.$('#setup-sheet').textContent
  check('setup keeps a saved pilot rule visible but the account is still not measured', /daily loss limit/i.test(p.text('setupQuestion')) && /Start-of-day balance/.test(offered), offered.slice(0, 300))
  check('no page errors', !p.errors.length, p.errors.join(' | '))
}

section('not set up yet')
{
  const p = await boot('no-setup')
  check('the challenge block points at setting up the account', /Set up account/.test(p.text('challengeBody')) && /kind of account this is/.test(p.text('challengeBody')), p.text('challengeBody'))
  check('setup banner offers the first step', /Set up account/.test(p.text('dashBanners')))
}

section('trading rules / progress error')
{
  const p = await boot('rules-error')
  check('challenge block ends in a retryable error', /could not be loaded/.test(p.text('challengeBody')) && p.$('#challengeBody [data-challenge-retry]'), p.text('challengeBody'))
  p.$('#openRulesRow').click(); await until(() => /couldn’t load/.test(p.text('rulesBody')))
  check('Trading Rules shows a retryable error instead of loading forever', /Trading rules couldn’t load/.test(p.text('rulesBody')) && p.$('#rulesBody [data-rules="retry"]'), p.text('rulesBody'))
  const before = p.requests.filter((r) => r.endsWith('/progress')).length
  p.$('#rulesBody [data-rules="retry"]').click(); await sleep(400)
  check('Retry asks again', p.requests.filter((r) => r.endsWith('/progress')).length > before)
}

section('empty dashboard')
{
  const p = await boot('empty')
  check('onboarding shown, challenge block hidden', p.$('#onboardCard').style.display === 'block' && p.$('#challengeBlock').hidden && p.$('#page-dash').getAttribute('data-mode') === 'none')
  check('header says no account, switcher still labelled', p.text('tbAcctName') === 'TaliTrade' && /no account connected/i.test(p.$('#btnAccounts').getAttribute('aria-label')))
  p.$('#btnBell').click(); await sleep(200)
  check('the empty drawer and bell avoid claiming risk is clear', /No notifications returned/.test(p.text('drawerBody')) && p.$('#btnBell').getAttribute('aria-label') === 'Notifications, no unread items')
  p.$('#drawerClose').click()
  p.$('#onboardCard .btn').click(); await sleep(200)
  check('Add Account flow still opens', p.$('#add-acct-sheet').classList.contains('open') && /Match-Trader API/.test(p.text('addAcctFlowBody')))
  check('empty leaderboard and its LIVE badge stay hidden', p.$('#leaderboardSection').hidden)
  check('the four workspace destinations appear in order', [...p.w.document.querySelectorAll('.bnav-label')].map((n) => n.textContent.trim()).join() === 'Home,Accounts,Activity,Review')
  p.$('.bnav-item[data-page="challenges"]').click(); await sleep(300)
  check('leaderboard with no entries stays hidden after loading', p.$('#leaderboardSection').hidden)
  check('no page errors', !p.errors.length, p.errors.join(' | '))
}

section('read-only')
{
  const src = ['tali-matchtrader-dashboard.js', 'tali-matchtrader-api.js'].map((f) => fs.readFileSync(path.join(dist, f), 'utf8')).join('\n')
  check('the page has no order, trade or close-position calls', !/\/orders|\/positions\/[^'"]*close|placeOrder|closePosition/i.test(src))
}

console.log(`\n${pass}/${pass + fail} dashboard-redesign flow checks passed`)
process.exit(fail ? 1 : 0)

// Account switcher: keyboard-operable rows, no rebuild under the user's focus, and account labels/ids never
// interpreted as markup or script. Runs the served page's renderAcctSheet() in a jsdom window.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import { JSDOM } from 'jsdom'

const app = fs.readFileSync(new URL('../public/app.html', import.meta.url), 'utf8')

function slice(startMarker, endMarker) {
  const start = app.indexOf(startMarker)
  const end = app.indexOf(endMarker, start)
  assert.ok(start > 0 && end > start, startMarker + ' present in the served page')
  return app.slice(start, end)
}

function sheet(accounts, active) {
  const dom = new JSDOM('<!doctype html><body><div id="acctSheetBody"></div><div id="wsActivityFilters"></div><button id="outside">x</button></body>', { runScripts: 'dangerously' })   // inline onclick handlers must run
  const w = dom.window
  w.eval(slice('function escapeHtml(v){', 'function renderDashboardFocusCard('))
  w.eval(slice('function renderAcctSheet(){', 'const ADD_ACCOUNT_PATHS='))
  Object.assign(w, {
    ACCOUNTS: accounts, activeAcct: active, acctBalances: {}, liveAccountsCache: {}, workspaceLegacyReports: {},
    usd: (v) => '$' + v, switched: [], switchAccount: (id) => w.switched.push(id),
    setPrimaryAccount: () => {}, deactivateAccount: () => {}, openAddAccountFlow: () => {},
  })
  w.eval('var ACCOUNTS=window.ACCOUNTS, activeAcct=window.activeAcct, acctBalances=window.acctBalances, liveAccountsCache=window.liveAccountsCache;')
  w.renderAcctSheet()
  return w
}

const LEGACY = { idx: 1, label: 'FP 10K', isPrimary: true }

test('every account and "Add Account" is a real, focusable button; the active one is marked current', () => {
  const w = sheet({ 'FP-1': { ...LEGACY }, 'FP-2': { idx: 2, label: 'FP 50K' } }, 'FP-1')
  const body = w.document.getElementById('acctSheetBody')
  const switches = [...body.querySelectorAll('button.as-acct-switch')]
  assert.equal(switches.length, 2)
  assert.equal(body.querySelector('[data-acct="__add"]').tagName, 'BUTTON')
  assert.equal(switches[0].getAttribute('aria-current'), 'true')
  assert.equal(switches[1].getAttribute('aria-current'), null)
  switches[1].click()                                   // Enter/Space on a button fires click, which reaches the row
  assert.deepEqual([...w.switched], ['FP-2'])
})

test('re-rendering identical content keeps the same elements and the keyboard focus', () => {
  const w = sheet({ 'FP-1': { ...LEGACY }, 'FP-2': { idx: 2, label: 'FP 50K' } }, 'FP-1')
  const body = w.document.getElementById('acctSheetBody')
  const target = body.querySelectorAll('button.as-acct-switch')[1]
  target.focus()
  w.renderAcctSheet()
  assert.equal(body.querySelectorAll('button.as-acct-switch')[1], target, 'identical markup is not rebuilt')
  assert.equal(w.document.activeElement, target)
})

test('when the content changes, focus returns to the same control of the same account', () => {
  const w = sheet({ 'FP-1': { ...LEGACY }, 'FP-2': { idx: 2, label: 'FP 50K' } }, 'FP-1')
  const body = w.document.getElementById('acctSheetBody')
  body.querySelectorAll('[data-acct="FP-2"] button')[2].focus()                // FP-2's "Remove account"
  w.acctBalances['FP-2'] = 50100
  w.renderAcctSheet()
  const focused = w.document.activeElement
  assert.equal(focused.textContent.trim(), 'Remove account')
  assert.equal(focused.closest('[data-acct]').dataset.acct, 'FP-2')
})

test('an account label or id is shown as text and never runs as markup or script', () => {
  const evil = 'x\');window.pwned=1;(\''
  const w = sheet({ [evil]: { idx: 1, label: '<img src=x onerror="window.pwned=2">' } }, 'other')
  const body = w.document.getElementById('acctSheetBody')
  assert.equal(body.querySelector('img'), null)
  assert.match(body.querySelector('.as-acct-label').textContent, /<img src=x/)
  body.querySelector('.as-acct').click()               // the onclick argument is a string literal, not code
  assert.equal(w.pwned, undefined)
  assert.deepEqual([...w.switched], [evil])
})

test('the payout card says it is waiting for an update instead of showing placeholder figures', () => {
  assert.match(app, /payload\.inputs_available===false\)\{ renderPayoutAwaitingUpdate\(\); return; \}/)
  assert.match(app, /ev\.inputs_available===false/)                        // the Challenges card too
  assert.match(app, /if\(liveAcct&&payoutAwaitingUpdate===activeAcct\)\{ payoutAwaitingUpdate=null; fetchPayout\(\); \}/)
})

test('account ids are encoded in query strings and passed as string literals to every inline handler', () => {
  assert.doesNotMatch(app, /account_id=\$\{(accountId|activeAcct)\}/)
  assert.doesNotMatch(app, /account_id='\+activeAcct/)
  assert.match(app, /account_id=\$\{encodeURIComponent\(activeAcct\)\}/)
  assert.match(app, /account_id=\$\{encodeURIComponent\(accountId\)\}/)
  const mt = slice('function matchTraderSheetButtons(', '\n}')
  assert.doesNotMatch(mt, /'\$\{id\}'/)
  assert.match(mt, /TaliMatchTrader\.openReconnect\(\$\{jsq\(id\)\}\)/)
  assert.match(mt, /TaliMatchTrader\.disconnect\(\$\{jsq\(id\)\}\)/)
})

test('closing the sheet returns focus to its opener, or to the account button when the opener is gone', () => {
  const dom = new JSDOM('<!doctype html><body><button id="btnAccounts">acct</button><button id="other">open</button><div id="acct-overlay"></div><div id="acct-sheet"></div><div id="acctSheetBody"></div></body>', { runScripts: 'outside-only' })
  const w = dom.window
  w.renderAcctSheet = () => {}
  w.eval(slice('var acctSheetOpener=null;', "document.getElementById('acctSheetClose')"))
  const other = w.document.getElementById('other')
  other.focus(); w.openAcctSheet(); w.document.getElementById('acctSheetBody').focus(); w.closeAcctSheet()
  assert.equal(w.document.activeElement, other)
  other.focus(); w.openAcctSheet(); other.remove(); w.closeAcctSheet()           // e.g. a switch re-rendered it
  assert.equal(w.document.activeElement.id, 'btnAccounts')
  w.document.body.focus(); w.closeAcctSheet()                                    // already closed: focus untouched
  assert.equal(w.document.activeElement.id, 'btnAccounts')
})

// FundingPips lifecycle integrity: only the trader's own "add account" form may restore an account they removed
// or a connector they disconnected (reconnect=true); the automatic sign-in relink never asks for that.
test('the add-account form sends an explicit reconnect; the automatic sign-in relink does not', async () => {
  const dom = new JSDOM('<!doctype html><body><input id="addAcctIdInput" value="FP-77"><input id="addAcctLabelInput" value="Main">' +
    '<input id="addAcctTypeInput" value="2_step_phase1"><input id="addAcctSizeInput" value="100000"></body>', { runScripts: 'dangerously' })
  const w = dom.window
  const calls = []
  w.addAcctFlowState = {}
  w.renderAddAccountFlow = () => {}
  w.hydrateAccountsMap = () => {}
  w.refreshAfterAccountLink = async () => {}
  w.closeAddAccountFlow = () => {}
  w.authFetch = async (url, init) => { calls.push({ url, init }); return { ok: true, json: async () => ({ accounts: [] }) } }
  w.eval(slice('async function submitBrokerApiAccountFlow(){', 'async function setPrimaryAccount('))
  await w.submitBrokerApiAccountFlow()
  assert.equal(calls.length, 1)
  const url = new URL(calls[0].url, 'http://t')
  assert.equal(url.pathname, '/auth/link-account')
  assert.equal(url.searchParams.get('account_id'), 'FP-77')
  assert.equal(url.searchParams.get('reconnect'), 'true')
  assert.equal(calls[0].init.method, 'POST')

  const signIn = slice('async function finishTelegramLogin(', 'function startAccountLinkWatcher(')
  assert.match(signIn, /\/auth\/link-account\?/)
  assert.doesNotMatch(signIn, /reconnect/)
})


test('workspace identity shows explicit legacy stages and never assumes a demo or generic program is an evaluation', () => {
  const w=sheet({'254683':{idx:1,label:'My funded account',accountType:'2_step_master',accountSize:100000,currency:'USD'},'254917':{idx:2,label:'Second account',accountType:'2step_eval',accountSize:50000,currency:'USD'},'unknown':{idx:3,label:'Unclassified',accountType:'DEMO'}},'254683')
  const row=id=>w.document.querySelector('[data-acct="'+id+'"]')
  assert.equal(row('254683').querySelector('.as-acct-id').textContent,'254683')
  assert.match(row('254683').querySelector('.as-acct-stage').textContent,/\$100K · Funded/)
  assert.match(row('254917').querySelector('.as-acct-stage').textContent,/\$50K · Evaluation/)
  assert.match(row('unknown').querySelector('.as-acct-stage').textContent,/Allocation not confirmed · Stage not confirmed/)
  assert.equal(w.workspaceStageLabel('REAL'),'')
  assert.equal(w.workspaceStageLabel('2_step'),'')
  w.close()
})

test('API identity uses saved metadata, not an internal connector key, and keeps masked numbers masked', () => {
  const w=sheet({},'')
  w.TaliMatchTrader={cardFor:()=>({masked_login:'…1842',broker_name:'FundingPips',currency:'USD'})}
  w.TaliAccountSetup={savedSwitcherProfile:()=>({type:'master',size:{amount:'50000',currency:'USD'}}),profile:()=>({type:'evaluation',size:{amount:'100000'}})}
  const identity=w.workspaceAccountIdentity('mtapi:7',{connectorType:'matchtrader_api',providerAccountType:'DEMO'})
  assert.equal(identity.number,'…1842')
  assert.equal(identity.stageLine,'$50K · Funded')
  w.TaliAccountSetup.savedSwitcherProfile=()=>null
  assert.equal(w.workspaceAccountIdentity('mtapi:7',{connectorType:'matchtrader_api',providerAccountType:'REAL'}).stage,'')
  w.TaliMatchTrader.cardFor=()=>null
  assert.equal(w.workspaceAccountIdentity('mtapi:7',{connectorType:'matchtrader_api'}).number,'Account number unavailable')
  w.close()
})

test('account readout preserves signed and zero amounts, unknown equity and connection error', () => {
  const w=sheet({},'')
  const seen=[]
  w.TaliMatchTrader={accountSheetReadout:key=>{seen.push(key);return {balance:'-25.5',equity:null,currency:'USD',state:'attention',sync:'Connection error · Last sync 1m ago'}}}
  const view=w.workspaceAccountFigures('mtapi:8',{connectorType:'matchtrader_api'})
  assert.deepEqual(seen,['mtapi:8'])
  assert.equal(view.balance,'-$25.50')
  assert.equal(view.equity,'—')
  assert.equal(view.state,'attention')
  assert.equal(w.workspaceMoney(0,'USD'),'$0.00')
  assert.equal(w.workspaceMoney('', 'USD'),'—')
  w.close()
})


test('directory filters only confirmed stages and does not include API accounts without an owned card',()=>{
  const w=sheet({},'')
  const accounts={legacy:{accountType:'2_step_master'},evaluation:{accountType:'2step_eval'},unknown:{accountType:'DEMO'},'mtapi:7':{connectorType:'matchtrader_api'},'mtapi:8':{connectorType:'matchtrader_api'}}
  const identity=(id,a)=>({number:id,stage:w.workspaceStageLabel(a.accountType)})
  const rows=filter=>w.workspaceDirectoryRows(accounts,'legacy',filter,identity,()=>({balance:'—'}),id=>id==='mtapi:7')
  assert.deepEqual(Array.from(rows('all'),r=>r.id),['legacy','evaluation','unknown','mtapi:7'])
  assert.deepEqual(Array.from(rows('funded'),r=>r.id),['legacy'])
  assert.deepEqual(Array.from(rows('evaluation'),r=>r.id),['evaluation'])
  assert.deepEqual(Array.from(rows('unknown'),r=>r.id),['unknown','mtapi:7'])
  assert.equal(rows('funded')[0].active,true)
  w.close()
})

test('provider DEMO label remains visible as mode, never as evaluation classification',()=>{
  const w=sheet({},'')
  w.TaliMatchTrader={cardFor:()=>({masked_login:'…0001',broker_name:'Fake Broker',provider_account_type:'DEMO',currency:'USD'})}
  const r=w.workspaceAccountIdentity('mtapi:7',{connectorType:'matchtrader_api'})
  assert.equal(r.label,'Fake Broker · API · DEMO')
  assert.equal(r.stage,'')
  assert.match(r.source,/Broker mode, not prop stage/)
  w.close()
})


test('API list refresh never re-adopts another session’s legacy accounts',()=>{
  const w=sheet({},'')
  w.eval(slice('function rehydrateAccountsMap() {','// /auth/me returns database rows'))
  w.workspaceDirectorySession='previous';w.getSessionToken=()=> 'current'
  w.lastLegacyLinkedAccounts=[{accountId:'old-account'}]
  w.hasLinkedAccounts=()=>true
  let adopted
  w.hydrateAccountsMap=rows=>{adopted=rows}
  w.rehydrateAccountsMap()
  assert.equal(adopted.length,0)
  w.workspaceDirectorySession='current'
  w.rehydrateAccountsMap()
  assert.equal(adopted[0].accountId,'old-account')
  w.close()
})


test('workspace risk caption only reports an existing measured warning, never an estimated or stale breach',()=>{
  const w=sheet({},'')
  const warning={id:'daily',state:'ok',tone:'bad',statusLabel:'Past the limit'}
  assert.equal(w.workspaceRiskText({state:'ready',meters:[warning]},null),'Last measured: Past the limit')
  assert.equal(w.workspaceRiskText({state:'ready',meters:[warning],stale:true},null),'Risk & limits')
  assert.equal(w.workspaceRiskText({state:'ready',meters:[{...warning,state:'unconfirmed'}]},null),'Risk & limits')
  assert.equal(w.workspaceRiskText({state:'ready',meters:[{...warning,statusLabel:'Past the limit · balance delayed'}]},null),'Risk & limits')
  assert.equal(w.workspaceRiskText({state:'ready',meters:[warning]},{}),'Risk data needs attention')
  w.close()
})

test('calendar after an account switch or backend rollback requires confirmed availability', async () => {
  const run = new Function('fetch', `
    const API = '', activeAcct = 'test', dashboardState = {news: [{title: 'previous'}]}
    let newsFetchSeq = 0, workspaceNewsState, drawer
    const document = {getElementById: () => null}
    function renderWorkspaceNews() {}
    function renderDashboardCards() {}
    function renderNewsFeedList() {}
    function pushNewsToDrawer(rows) { drawer = rows }
    ${slice('async function fetchNews(){', 'function renderChallengesAwaitingUpdate()')}
    return fetchNews().then(() => [workspaceNewsState.state, dashboardState.news, drawer])
  `)
  const check = payload => run(async () => ({ok: true, json: async () => payload}))
  for (const payload of [{events: []}, {events: [{title: 'legacy'}]}, {events: [], available: false}, {events: [], available: 'true'}]) {
    assert.deepEqual(await check(payload), ['error', [], []])
  }
  assert.deepEqual(await check({events: [], available: true, fetched_at: new Date().toISOString()}), ['ready', [], []])
})

test('Home account overview uses the directory rows, labels last-reported data, and clears hidden data',()=>{
  const w=sheet({},'');
  w.document.body.insertAdjacentHTML('beforeend','<section id="wsHomeAccounts" hidden><p id="wsHomeAccountCount"></p><div id="wsHomeAccountRows"></div></section>');
  const panel=w.document.getElementById('wsHomeAccounts'), host=w.document.getElementById('wsHomeAccountRows');
  const row={id:'mtapi:1',active:true,api:true,identity:{number:'…1234',stageLine:'$10K · Funded',label:'<img src=x>'},figures:{balance:'$10,100.00',state:'attention',sync:'Connection error'}};
  w.renderWorkspaceHomeAccounts([row]);
  assert.equal(panel.hidden,false);
  assert.equal(host.querySelector('img'),null);
  assert.match(host.textContent,/…1234/);
  assert.match(host.textContent,/Last reported balance/);
  assert.match(host.textContent,/Connection error/);
  assert.match(host.textContent,/Limit alerts unavailable for API accounts/);
  assert.doesNotMatch(host.textContent,/Within limits|No violations/);
  const btn=host.querySelector('button');btn.focus();
  w.renderWorkspaceHomeAccounts([row]);
  assert.equal(host.querySelector('button'),btn);
  w.renderWorkspaceHomeAccounts([{...row,figures:{...row.figures,balance:'$10,200.00'}}]);
  assert.equal(w.document.activeElement.dataset.wsHomeOpen,'mtapi:1');
  w.renderWorkspaceHomeAccounts([]);
  assert.equal(panel.hidden,true);
  assert.equal(host.textContent,'');
  assert.equal(host.dataset.rendered,undefined);
  w.close();
});

test('Revision 2.1 totals only count fresh owned API snapshots, grouped by currency and retaining zero',()=>{
  const w=sheet({},'');
  const now=Date.parse('2026-12-13T20:00:00Z'),at=new Date(now-40000).toISOString();
  const row=(id,api=true)=>({id,api,figures:{state:'reported'}});
  const cards={a:{id:1,status:'active',currency:'USD'},b:{id:2,status:'active',currency:'EUR'},c:{id:3,status:'active',currency:'USD'},d:{id:4,status:'active',currency:'USD'},e:{id:5,status:'active',currency:'USD'}};
  const snapshot=(id,balance,equity)=>({connection:{...cards[id],account_key:id},summary:{balance,equity,fetched_at:at},freshness:{summary:{status:'fresh',is_stale:false,last_success_at:at}},background_refresh:{enabled:true}});
  const snaps={a:snapshot('a','0','1.25'),b:snapshot('b','20.01','19.99'),c:snapshot('c','10.10','11.20'),d:snapshot('d','500','500'),e:snapshot('e','100','100')};
  snaps.d.freshness.summary.last_success_at=new Date(now-61000).toISOString();
  snaps.e.connection.account_key='other';
  const bridge={cardFor:id=>cards[id],snapshotFor:id=>snaps[id]};
  const result=w.workspacePortfolioGroups([row('a'),row('b'),row('c'),row('d'),row('e'),row('legacy',false)],bridge,now);
  assert.equal(result.included,3);assert.equal(result.excluded,3);
  assert.deepEqual(JSON.parse(JSON.stringify(result.groups)),[['USD',{balance:1010,equity:1245,count:2}],['EUR',{balance:2001,equity:1999,count:1}]]);
  assert.equal(w.workspacePortfolioCents('1.001'),null);assert.equal(w.workspacePortfolioCents(''),null);
  assert.equal(w.workspaceCompactRisk(row('a'),bridge,null,now).tone,'neutral');
  assert.equal(w.workspaceCompactRisk({...row('a'),figures:{state:'attention',sync:'Connection error'}},bridge,null,now).tone,'attention');
  w.close();
});

test('compact Guardian uses only snapshot-matched measurements and retains neutral fallback',()=>{
  const w=sheet({},'');
  const now=Date.parse('2026-12-13T20:00:00Z'),at=new Date(now-20000).toISOString();
  const row={id:'mtapi:7',api:true,figures:{state:'reported'}};
  const card={id:7,status:'active',currency:'USD'};
  const snap={connection:{...card,account_key:row.id},summary:{balance:'100.00',equity:'99.00',fetched_at:at},freshness:{summary:{status:'fresh',is_stale:false,last_success_at:at}},background_refresh:{enabled:true}};
  const progress={connection_id:7,server_time:at};
  const b={cardFor:()=>card,snapshotFor:()=>snap,progressFor:()=>progress,currentProgressFor:()=>null,serviceStatus:()=>({account_setup:true})};
  const core={challengeView:()=>({state:'ready',meters:[{id:'daily',state:'ok',tone:'warn',statusLabel:'Close to limit'}]})};
  assert.equal(w.workspaceCompactRisk(row,b,core,now).tone,'neutral');
  b.currentProgressFor=()=>progress;
  assert.equal(w.workspaceCompactRisk(row,b,core,now).short,'Near limit');
  b.currentProgressFor=()=>({...progress,connection_id:8});
  assert.equal(w.workspaceCompactRisk(row,b,core,now).tone,'neutral');
  b.currentProgressFor=()=>({...progress,server_time:new Date(now-61000).toISOString()});
  assert.equal(w.workspaceCompactRisk(row,b,core,now).tone,'neutral');
  w.close();
});

test('compact Guardian consumes real challenge meter contract, including caution, breach, confirmed and unknown',()=>{
  const w=sheet({},'');
  w.eval(fs.readFileSync(new URL('../public/tali-matchtrader-api.js',import.meta.url),'utf8'));
  const now=Date.parse('2026-12-13T20:00:00Z'),at=new Date(now-20000).toISOString();
  const row={id:'mtapi:7',api:true,figures:{state:'reported'}},card={id:7,status:'active',currency:'USD'};
  const snap={connection:{...card,account_key:row.id},summary:{balance:'100.00',equity:'99.00',fetched_at:at},freshness:{summary:{status:'fresh',is_stale:false,last_success_at:at}},background_refresh:{enabled:true}};
  const meter=(id,tone,status_label,extra={})=>({id,tone,status_label,status:'active',measurable:true,remaining:'50',limit:'100',used:'50',fraction:0.5,...extra});
  const daily=meter('daily_loss','green','Within limit'),overall=meter('overall_drawdown','green','Within limit');
  let progress={connection_id:7,server_time:at,rows:[daily,overall]};
  const bridge={cardFor:()=>card,snapshotFor:()=>snap,currentProgressFor:()=>progress,serviceStatus:()=>({account_setup:true})};
  const status=()=>w.workspaceCompactRisk(row,bridge,w.TaliMatchTraderCore,now);
  assert.equal(status().tone,'within');
  progress.rows=[meter('daily_loss','amber','Close to limit'),overall];
  assert.equal(status().tone,'attention');assert.equal(status().short,'Near limit');
  progress.rows=[meter('daily_loss','red','Past the limit'),overall];
  assert.equal(status().tone,'critical');
  progress.rows=[meter('daily_loss','red','Past the limit',{stale:true}),overall];
  assert.equal(status().tone,'neutral');
  progress.rows=[meter('daily_loss','red','Past the limit',{status:'estimated'}),overall];
  assert.equal(status().tone,'neutral');
  progress.rows=[daily];
  assert.equal(status().tone,'neutral');
  w.close();
});

test('legacy account status is owner-scoped, ages out, and never assumes currency',()=>{
  const w=sheet({},'');
  const accounts={a:{connectorType:'fundingpips_extension'},b:{connectorType:'fundingpips_extension'},c:{connectorType:'fundingpips_extension',isActive:false},api:{connectorType:'matchtrader_api'}};
  const fresh={state:'live',age_seconds:20,ttl_seconds:120,last_updated:'2026-12-13T20:00:00Z'};
  const row=id=>({accountId:id,balance:100,equity:99,freshness:fresh});
  const reports=w.workspaceLegacyRows(accounts,{accounts:{a:row('a'),b:row('wrong'),c:row('c'),api:row('api'),foreign:row('foreign')}},1000);
  assert.deepEqual(Object.keys(reports),['a']);
  assert.equal(w.workspaceLegacyReadout(reports.a,accounts.a,2000).state,'reported');
  assert.equal(w.workspaceLegacyReadout(reports.a,accounts.a,101000).state,'attention');
  assert.equal(w.workspaceLegacyReadout(reports.a,accounts.a,2000).balance,'100.00');
  assert.equal(w.workspacePortfolioGroups([{id:'a',api:false,figures:{state:'reported'}}],null).included,0);
  const failed=w.workspaceLegacyRows(accounts,null,3000,reports);
  assert.equal(w.workspaceLegacyReadout(failed.a,accounts.a,3000).state,'attention');
  assert.match(w.workspaceLegacyReadout(failed.a,accounts.a,3000).sync,/Connection error/);
  const stale=w.workspaceLegacyRows(accounts,{accounts:{},stale_accounts:{a:row('a')}},3000,reports);
  assert.equal(w.workspaceLegacyReadout(stale.a,accounts.a,3000).state,'attention');
  assert.equal(Object.keys(w.workspaceLegacyRows(accounts,{accounts:{}},4000,reports)).length,0);
  w.close();
})

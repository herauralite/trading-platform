// Account archive, restore, disconnect and selection on the actual candidate DOM.
// Synthetic owners, logins and amounts only; every request is answered in-process.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import jsdom from 'jsdom'
const {JSDOM,requestInterceptor}=jsdom
const html=fs.readFileSync(new URL('./index.html',import.meta.url),'utf8')
const scripts=new Set(['visual-data.js','workspace-data.js','review-data.js','entry-data.js'])
const resources=requestInterceptor(req=>{
 const u=new URL(req.url),name=u.pathname.split('/').pop()
 if(u.origin==='https://www.talitrade.com'&&scripts.has(name))return new Response(fs.readFileSync(new URL('./'+name,import.meta.url)),{headers:{'Content-Type':'application/javascript'}})
 return new Response('',{status:404})
})
const OWNER='synthetic-owner',OTHER='synthetic-other'
const pause=ms=>new Promise(r=>setTimeout(r,ms))
async function until(fn,what='candidate state'){for(let i=0;i<200;i++){if(fn())return;await pause(15)}assert.fail('Timed out waiting for '+what)}
const q=(w,s)=>w.document.querySelector(s),qa=(w,s)=>[...w.document.querySelectorAll(s)]
const title=w=>q(w,'#dialogTitle')?.textContent
const click=(w,s)=>{const b=q(w,s);assert.ok(b,s);b.click()}
const main=w=>q(w,'#main').textContent

// Stateful synthetic backend: owner 900000001 has an old login (3) that needs its key replaced and
// two working logins (7, 9). Owner 900000002 has one login (11). Archive state is per owner.
function backend({prefs=true,legacy=false,risk=null,sameFirm=false}={}){
 const now=()=>new Date().toISOString()
 const b={calls:[],writes:[],failArchive:0,holdArchive:null,holdState:null,failSelection:0,selectionStatus:503,holdSelection:null,prefs,
  cards:{'900000001':{3:{masked_login:'…0042',broker_name:'Old Broker',status:'needs_reauth'},7:{masked_login:'…1234',broker_name:'Sample Broker',status:'active'},9:{masked_login:'…5678',broker_name:'Example Prop',status:'active'}},
         '900000002':{11:{masked_login:'…9999',broker_name:'Other Owner Broker',status:'active'}}},
  archived:{'900000001':new Set(),'900000002':new Set()},selected:{'900000001':null,'900000002':null}}
 // Two logins from one firm, B (5) listed before A (6), plus the old login that needs a new key.
 if(sameFirm)b.cards['900000001']={3:{masked_login:'…0042',broker_name:'Old Broker',status:'needs_reauth'},5:{masked_login:'…0005',broker_name:'Same Firm',status:'active'},6:{masked_login:'…0006',broker_name:'Same Firm',status:'active'}}
 const owner=h=>({['Bearer '+OWNER]:'900000001',['Bearer '+OTHER]:'900000002'})[h]
 const owned=u=>[...Object.keys(b.cards[u]).map(i=>'mtapi:'+i),...(legacy&&u==='900000001'?['legacy:LEG77']:[])]
 const state=u=>({archived:[...b.archived[u]].filter(k=>owned(u).includes(k)).sort(),selected:owned(u).includes(b.selected[u])&&!b.archived[u].has(b.selected[u])?b.selected[u]:null})
 b.fetch=async(url,opts={})=>{
  const u=new URL(url),path=u.pathname,method=opts.method||'GET'
  assert.equal(u.origin,'https://api.talitrade.com')
  const reply=(body,status=200)=>({ok:status<300,status,json:async()=>body})
  if(path==='/discipline/founder-access')return reply({allowed:true})
  const user=owner(opts.headers?.Authorization)
  b.calls.push({path,method,user,body:opts.body?JSON.parse(opts.body):undefined})
  if(!user)return reply({},401)
  if(path==='/auth/me')return reply({user:{telegram_user_id:user,first_name:'Synthetic'},accounts:legacy&&user==='900000001'?[{account_id:'LEG77',broker:'Legacy Firm',connector_type:'fundingpips_extension'}]:[]})
  if(path==='/extension/status')return reply({accounts:{},stale_accounts:{}})
  if(path==='/connectors/matchtrader-api/connections'&&method==='GET')return reply({service:{accepting_connections:true},connections:Object.entries(b.cards[user]).map(([i,c])=>({card:{id:+i,account_key:'mtapi:'+i,currency:'USD',...c}}))})
  if(path==='/account-setup/profiles')return reply({profiles:[]})
  if(path==='/extension/news')return reply({available:false})
  if(path.startsWith('/account-workspace')){
   if(!b.prefs)return reply({detail:'Not Found'},404)
   if(path==='/account-workspace/state'){const s=state(user);if(b.holdState)await b.holdState();return reply(s)}
   const body=JSON.parse(opts.body);b.writes.push({path,user,body})
   if(path==='/account-workspace/archive'){
    if(b.holdArchive)await b.holdArchive()
    if(b.failArchive){b.failArchive--;return reply({detail:'unavailable'},503)}
    if(!owned(user).includes(body.account))return reply({detail:'Account not found'},404)
    b.archived[user][body.archived?'add':'delete'](body.account)
    if(body.archived&&b.selected[user]===body.account)b.selected[user]=null
    return reply({ok:true,...state(user)})
   }
   if(path==='/account-workspace/selection'){
    if(b.holdSelection)await b.holdSelection(body)
    if(b.failSelection){b.failSelection--;return reply({detail:'unavailable'},b.selectionStatus)}
    if(body.account!==null&&(!owned(user).includes(body.account)||b.archived[user].has(body.account)))return reply({detail:'Account not found'},404)
    b.selected[user]=body.account;return reply({ok:true,...state(user)})
   }
  }
  if(/^\/connectors\/matchtrader-api\/connections\/\d+\/rotate$/.test(path)&&method==='POST')return reply({detail:'login mismatch'},409)
  const m=path.match(/^\/connectors\/matchtrader-api\/connections\/(\d+)(\/snapshot|\/trades)?$/)
  if(m&&b.cards[user][m[1]]){
   const id=+m[1],c=b.cards[user][id]
   if(!m[2]&&method==='DELETE'){delete b.cards[user][id];return reply({ok:true})}
   if(m[2]===undefined&&method==='POST')return reply({},404)
   if(m[2]==='/trades')return reply({has_more:false,trades:[]})
   if(m[2]==='/snapshot'&&c.status==='active'){
    const t=now(),fresh={status:'fresh',is_stale:false,last_success_at:t},end=new Date(Date.now()+3600e3).toISOString()
    const guardian=risk?.[id]?{guardian_progress:{connection_id:id,currency:'USD',server_time:t,daily_pnl:{day_end:end,status:'verified',value:-100},rows:[{id:'daily_loss',status:risk[id],measurable:true,stale:false,remaining:risk[id]==='breached'?-20:200,limit:1000},{id:'overall_drawdown',status:'within',measurable:true,stale:false,remaining:4000,limit:5000}]}}:{}
    return reply({connection:{id,account_key:'mtapi:'+id,currency:'USD',status:'active'},summary:{balance:id*10000,equity:id*10000,fetched_at:t},server_time:t,background_refresh:{enabled:true},positions:[],pending_orders:[],
     freshness:{summary:fresh,positions:fresh,pending_orders:fresh,closed_positions:fresh},history:{coverage_status:'complete_for_requested_range',closed_entry_count:0,period_stats:{net_profit:0}},...guardian})
   }
   return reply({},503)
  }
  return reply({},404)
 }
 return b
}
async function boot(b,{token=OWNER,path='/founder-beta',wait=true}={}){
 const dom=new JSDOM(html,{url:'https://www.talitrade.com'+path,runScripts:'dangerously',pretendToBeVisual:true,resources:{interceptors:[resources]},beforeParse(w){
  w.fetch=b.fetch;w.scrollTo=()=>{};w.HTMLElement.prototype.scrollIntoView=()=>{};
  if(token)w.localStorage.setItem('tali_session_token_v1',token)
 }})
 await new Promise(r=>dom.window.addEventListener('load',r))
 const w=dom.window
 if(wait)await until(()=>w.eval('workspaceAccepted&&!workspaceBusy'),'workspace')
 return w
}
const visible=w=>JSON.parse(w.eval('JSON.stringify(accounts.map(a=>a.id))')),archived=w=>JSON.parse(w.eval('JSON.stringify(archivedAccounts.map(a=>a.id))')),selected=w=>w.eval('selected')
const go=(w,page)=>{w.eval(`page=${JSON.stringify(page)};render()`)}
const refresh=async w=>{w.eval('workspaceRetryAt=0;refreshWorkspace()');await until(()=>w.eval('!workspaceBusy'),'refresh')}
const noDeleteOrKeyChange=b=>{
 assert.ok(!b.calls.some(c=>c.method==='DELETE'),'archive never calls DELETE')
 assert.ok(!b.calls.some(c=>/\/(rotate|credentials)|\/connections$/.test(c.path)&&c.method!=='GET'),'archive never sends or rotates a key')
}
function manage(w,id){
 const wallet=q(w,`#main [data-wallet="${id}"]`)
 if(wallet){wallet.click();click(w,`#dialog [data-manage="${id}"]`)}
 else click(w,`#main [data-manage="${id}"]`)
}
async function archiveFromMenu(w,id){
 manage(w,id);await until(()=>title(w)==='Manage account','manage menu')
 click(w,`#dialog [data-archive="${id}"]`)
 await until(()=>!archived(w).length||archived(w).includes(id),'archived')
 await until(()=>q(w,'#overlay').hidden,'menu closed')
}

test('startup shows loading, never a false "No accounts connected", then picks a working login over a stale one',async()=>{
 const b=backend();let release;const gate=new Promise(r=>release=r);b.holdState=()=>gate
 const w=await boot(b,{wait:false})
 try{
  await until(()=>main(w).includes('Loading your accounts'),'loading state')
  assert.doesNotMatch(main(w),/No accounts connected|Connect your first account/)
  assert.equal(q(w,'#main [aria-busy="true"] [role="status"]')?.textContent,'Loading your accounts…')
  assert.match(q(w,'#top').textContent,/Loading…/)
  release()
  await until(()=>w.eval('workspaceAccepted&&!workspaceBusy'),'workspace')
  assert.deepEqual(visible(w),['mtapi:3','mtapi:7','mtapi:9'])
  assert.equal(selected(w),'mtapi:7','old login needing a key is not auto-selected first')
 }finally{w.close()}
})

test('Home shows one reconnect prompt per login, not three',async()=>{
 const b=backend(),w=await boot(b)
 try{
  w.eval("select('mtapi:3')");await until(()=>!w.eval('workspaceBusy'))
  assert.equal(qa(w,'#main [data-link-id="mtapi:3"]').length,1,'one Reconnect button for the login on Home')
  assert.equal(qa(w,'#main .reconnectNotice').length,1)
  assert.equal(q(w,'#main .priority'),null,'urgent notice does not repeat the reconnect prompt')
  go(w,'accounts');assert.equal(qa(w,'#main [data-link-id="mtapi:3"]').length,1,'Accounts card keeps its own action')
 }finally{w.close()}
})

test('Manage account is on every card, the switcher and account details; archive hides, keeps monitoring, and never touches keys',async()=>{
 const b=backend(),w=await boot(b)
 try{
  for(const page of ['home','accounts','guardian']){go(w,page);assert.ok(q(w,'#main [data-manage],#main [data-wallet]'),'manage on '+page)}
  go(w,'home');for(const id of ['mtapi:3','mtapi:7','mtapi:9'])assert.ok(q(w,`#main [data-wallet="${id}"]`),'manage for '+id+' including the reconnect-needed login')
  click(w,'[data-open="switch"]');assert.ok(q(w,'#dialog [data-manage="mtapi:7"]'),'switcher reaches Manage');click(w,'#dialog [data-close]')
  click(w,'[data-manage="mtapi:3"]')
  const menu=q(w,'#dialog').textContent
  assert.match(menu,/…0042/);assert.match(menu,/Saved keys, history, rules, journal and monitoring settings are retained/)
  assert.match(menu,/Disconnect.*Separate from archiving: stops syncing and deletes the saved key/s)
  assert.ok(q(w,'#dialog [data-archive="mtapi:3"]')&&q(w,'#dialog [data-remove-login="mtapi:3"]'),'archive and disconnect are separate actions')
  click(w,'#dialog [data-archive="mtapi:3"]')
  await until(()=>archived(w).includes('mtapi:3'))
  assert.deepEqual(visible(w),['mtapi:7','mtapi:9'])
  assert.equal(q(w,'#main [data-link-id="mtapi:3"]'),null,'no reconnect clutter for an archived login')
  assert.match(q(w,'#archiveUndo').textContent,/Archived #…0042/);assert.equal(w.document.activeElement,q(w,'#archiveUndo button'),'focus moves to Undo')
  click(w,'[data-open="switch"]');assert.doesNotMatch(q(w,'#dialog').textContent,/…0042/,'not in the normal switcher');assert.match(q(w,'#dialog').textContent,/Archived · 1/);click(w,'#dialog [data-close]')
  noDeleteOrKeyChange(b)
  assert.deepEqual(b.writes.map(x=>x.body),[{account:'mtapi:3',archived:true}])
  // Archived logins still load: their snapshot requests continue (monitoring is not stopped).
  const before=b.calls.filter(c=>c.path.endsWith('/9/snapshot')).length
  await archiveFromMenu(w,'mtapi:9');await refresh(w)
  assert.ok(b.calls.filter(c=>c.path.endsWith('/9/snapshot')).length>before,'archived login keeps syncing')
  go(w,'accounts')
  assert.match(q(w,'#archivedAccounts').textContent,/Archived · 2.*#…0042.*Old Broker.*Reconnect needed.*#…5678/s)
  click(w,'#archivedAccounts [data-restore="mtapi:3"]');await until(()=>!archived(w).includes('mtapi:3'))
  assert.deepEqual(visible(w),['mtapi:3','mtapi:7']);noDeleteOrKeyChange(b)
 }finally{w.close()}
})

test('Undo restores, the last archived account shows Restore and Add account, and reload keeps the choice across devices',async()=>{
 const b=backend(),w=await boot(b)
 try{
  await archiveFromMenu(w,'mtapi:3');click(w,'#archiveUndo [data-undo]');await until(()=>!archived(w).length)
  assert.equal(q(w,'#archiveUndo'),null)
  for(const id of ['mtapi:3','mtapi:7','mtapi:9'])await archiveFromMenu(w,id)
  go(w,'home')
  assert.match(main(w),/All accounts archived/);assert.doesNotMatch(main(w),/Welcome|Link my first account|No accounts connected/)
  assert.equal(qa(w,'#main .welcome [data-restore]').length,3);assert.ok(q(w,'#main [data-open="add"]'))
  assert.equal(selected(w),null)
  const second=await boot(b)   // another device, same owner
  try{assert.deepEqual(visible(second),[]);assert.deepEqual(archived(second),['mtapi:3','mtapi:7','mtapi:9'])}finally{second.close()}
  click(w,'#main [data-restore="mtapi:9"]');await until(()=>visible(w).includes('mtapi:9'))
  assert.equal(selected(w),'mtapi:9')
  noDeleteOrKeyChange(b)
 }finally{w.close()}
})

test('failed archive save changes nothing and says so',async()=>{
 const b=backend(),w=await boot(b);b.failArchive=1
 try{
  manage(w,'mtapi:7');click(w,'#dialog [data-archive="mtapi:7"]')
  await until(()=>/not saved/.test(q(w,'#manageNotice')?.textContent||''))
  assert.match(q(w,'#manageNotice').textContent,/Archive not saved. Nothing changed/)
  assert.deepEqual(archived(w),[]);assert.ok(visible(w).includes('mtapi:7'));assert.equal(q(w,'#dialog [data-archive="mtapi:7"]').disabled,false)
  click(w,'#dialog [data-archive="mtapi:7"]');await until(()=>archived(w).includes('mtapi:7'))
 }finally{w.close()}
})

test('a refresh that read preferences before an archive finished cannot resurface the account',async()=>{
 const b=backend(),w=await boot(b)
 try{
  let releaseState;b.holdState=()=>new Promise(r=>releaseState=r)
  w.eval('workspaceRetryAt=0;refreshWorkspace()')
  await until(()=>releaseState,'refresh in flight')
  b.holdState=null
  await archiveFromMenu(w,'mtapi:9')    // archive completes while the older refresh is still waiting
  releaseState()                         // stale state ({archived:[]}) arrives afterwards
  await until(()=>!w.eval('workspaceBusy'))
  assert.deepEqual(archived(w),['mtapi:9'],'stale read did not resurface it')
  await refresh(w);assert.deepEqual(archived(w),['mtapi:9'],'and polling keeps it archived')
 }finally{w.close()}
})

test('explicit selection stays through freshness changes and is remembered per owner, in order',async()=>{
 const b=backend(),w=await boot(b)
 try{
  w.eval("select('mtapi:9')");w.eval("select('mtapi:3')");w.eval("select('mtapi:9')")
  await until(()=>b.selected['900000001']==='mtapi:9'&&!w.eval('workspaceBusy'),'selection write')
  await w.eval('selectionChain')
  const sel=b.writes.filter(x=>x.path.endsWith('/selection')).map(x=>x.body.account)
  assert.equal(sel.at(-1),'mtapi:9','writes go out in order; superseded choices are skipped');assert.equal(b.selected['900000001'],'mtapi:9')
  b.cards['900000001'][9].status='needs_reauth';await refresh(w)
  assert.equal(selected(w),'mtapi:9','no silent switch when freshness changes')
  b.cards['900000001'][9].status='active'
  const again=await boot(b)
  try{assert.equal(selected(again),'mtapi:9','remembered on reload')}finally{again.close()}
  const other=await boot(b,{token:OTHER})
  try{assert.equal(selected(other),'mtapi:11');assert.deepEqual(visible(other),['mtapi:11'])}finally{other.close()}
 }finally{w.close()}
})

test('owner isolation: a session change clears archive state and never sends one owner\'s accounts with another\'s session',async()=>{
 const b=backend(),w=await boot(b)
 try{
  await archiveFromMenu(w,'mtapi:3');w.eval("select('mtapi:9')")
  await until(()=>b.selected['900000001']==='mtapi:9')
  w.localStorage.setItem('tali_session_token_v1',OTHER)
  w.dispatchEvent(new w.StorageEvent('storage',{key:'tali_session_token_v1'}))
  await until(()=>w.eval('workspaceAccepted&&!workspaceBusy')&&visible(w).includes('mtapi:11'),'other owner workspace')
  assert.deepEqual(visible(w),['mtapi:11']);assert.deepEqual(archived(w),[]);assert.equal(selected(w),'mtapi:11')
  assert.doesNotMatch(w.document.body.textContent,/…0042|…1234|…5678/,'no first-owner logins on screen')
  for(const x of b.writes)assert.ok(x.user==='900000001'?/mtapi:(3|7|9)$/.test(x.body.account):x.body.account==='mtapi:11','writes stay with their owner')
  assert.deepEqual([...b.archived['900000002']],[])
  // The UI cannot even offer the other owner's accounts.
  w.eval("manageDialog('mtapi:3')");assert.notEqual(title(w),'Manage account')
  await w.eval("setArchived('mtapi:7',true)");assert.ok(!b.writes.some(x=>x.user==='900000002'&&x.body.account==='mtapi:7'))
 }finally{w.close()}
})

test('archived safety alerts still show; routine reconnect does not',async()=>{
 const b=backend({risk:{9:'breached'}}),w=await boot(b)
 try{
  await archiveFromMenu(w,'mtapi:9');await archiveFromMenu(w,'mtapi:3')
  go(w,'home');assert.match(q(w,'#main .priority')?.textContent||'',/Limit breached.*Archived/s,'urgent notice kept for an archived login')
  click(w,'#main [data-ack="mtapi:9"]')
  assert.equal(q(w,'#main [data-ack="mtapi:9"]'),null)
  click(w,'[data-open="notifications"]')
  const n=q(w,'#dialog').textContent
  assert.match(n,/Limit breached.*#…5678.*Archived.*Restore to view/s);assert.doesNotMatch(n,/…0042/,'archived reconnect-only login adds no clutter')
  click(w,'#dialog [data-restore="mtapi:9"]');await until(()=>visible(w).includes('mtapi:9'))
  assert.ok(q(w,'#overlay').hidden)
 }finally{w.close()}
})

test('disconnect stays separate: cancel changes nothing, and it is reachable from Home through Manage account',async()=>{
 const b=backend(),w=await boot(b)
 try{
  go(w,'home');assert.equal(q(w,'#main [data-remove-login]'),null,'no destructive link on Home cards')
  click(w,'[data-manage="mtapi:3"]');click(w,'#dialog [data-remove-login="mtapi:3"]')
  await until(()=>title(w)==='Remove account?')
  assert.match(q(w,'#dialog').textContent,/Old Broker · …0042.*delete its saved API token.*won’t close broker positions/s)
  click(w,'#dialog [data-close]');assert.ok(!b.calls.some(c=>c.method==='DELETE'))
  click(w,'[data-manage="mtapi:3"]');click(w,'#dialog [data-remove-login="mtapi:3"]');click(w,'[data-confirm-remove]')
  await until(()=>b.calls.some(c=>c.method==='DELETE'))
  assert.deepEqual(b.calls.filter(c=>c.method==='DELETE').map(c=>c.path),['/connectors/matchtrader-api/connections/3'])
  await until(()=>!visible(w).includes('mtapi:3'));assert.ok(!b.writes.some(x=>x.path.endsWith('/archive')),'disconnect does not archive')
 }finally{w.close()}
})

test('legacy accounts archive by owner; unavailable preferences keep the last known state and disable Archive',async()=>{
 const b=backend({legacy:true}),w=await boot(b)
 try{
  assert.ok(visible(w).includes('legacy:LEG77'))
  await archiveFromMenu(w,'legacy:LEG77');assert.deepEqual(archived(w),['legacy:LEG77'])
  manage(w,'mtapi:7');assert.equal(q(w,'#dialog [data-remove-login="mtapi:7"]')?.textContent,'Disconnect account…');click(w,'#dialog [data-close]')
  b.prefs=false;await refresh(w)
  assert.deepEqual(archived(w),['legacy:LEG77'],'unavailable is not "nothing archived"')
  const fresh=await boot(b)
  try{
   assert.ok(visible(fresh).includes('legacy:LEG77'))
   manage(fresh,'mtapi:7');assert.equal(q(fresh,'#dialog [data-archive="mtapi:7"]').disabled,true);assert.match(q(fresh,'#dialog').textContent,/Archiving is unavailable right now/)
  }finally{fresh.close()}
 }finally{w.close()}
})

test('keyboard: Manage account opens a focused dialog, Escape returns focus',async()=>{
 const b=backend(),w=await boot(b)
 try{
  const opener=q(w,'#main [data-wallet="mtapi:7"]');opener.focus();opener.click()
  click(w,'#dialog [data-manage="mtapi:7"]')
  assert.equal(title(w),'Manage account');assert.ok(q(w,'#dialog').contains(w.document.activeElement))
  assert.equal(opener.getAttribute('aria-label'),'Account actions for #…1234')
  w.document.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}))
  assert.ok(q(w,'#overlay').hidden);assert.equal(w.document.activeElement,opener)
 }finally{w.close()}
})

// ── Review findings (FOCUS.md): failed selection saves, archive of the selected login, inspection,
// reconnect, sign-out and owner isolation. Two synthetic logins from one firm: B (mtapi:5) is listed
// first, A (mtapi:6) second. "Shown" is the in-memory selection; "remembered" is the server's.
const B='mtapi:5',A='mtapi:6'
const remembered=b=>b.selected['900000001']
const selectionWrites=b=>b.writes.filter(x=>x.path==='/account-workspace/selection').map(x=>x.user+':'+x.body.account)
const settle=async w=>{await w.eval('selectionChain');await pause(5)}

test('a failed selection save is reported with a retry, the session stays usable, and retry saves the latest choice',async()=>{
 const b=backend({sameFirm:true}),w=await boot(b)
 try{
  assert.equal(selected(w),B,'fresh login shows B, listed first');assert.equal(remembered(b),null)
  b.failSelection=1;w.eval(`select('${A}')`);await settle(w)
  const n=q(w,'#selectionNotice')
  assert.ok(n,'failure is visible, not silent');assert.equal(n.getAttribute('role'),'alert')
  assert.match(n.textContent,/not saved.*keep working/s)
  assert.equal(selected(w),A,'shown account stays A');assert.equal(remembered(b),null)
  go(w,'accounts');assert.ok(q(w,'#selectionNotice'),'notice follows across pages');go(w,'home')
  click(w,'#selectionNotice [data-retry-selection]');await settle(w)
  assert.equal(remembered(b),A);assert.equal(q(w,'#selectionNotice'),null)
  // A failure that a newer choice has superseded is never reported and never retried.
  let release;const gate=new Promise(r=>release=r);b.holdSelection=()=>gate;b.failSelection=1
  w.eval(`select('${B}')`);await until(()=>selectionWrites(b).length===3,'B in flight')
  w.eval(`select('${A}')`);b.holdSelection=null;release();await settle(w)
  assert.equal(q(w,'#selectionNotice'),null);assert.equal(selected(w),A);assert.equal(remembered(b),A)
  // Choosing another account clears an old failure notice.
  b.failSelection=1;w.eval(`select('${B}')`);await settle(w);assert.ok(q(w,'#selectionNotice'))
  w.eval(`select('${A}')`);await settle(w);assert.equal(q(w,'#selectionNotice'),null)
 }finally{w.close()}
})

test('a 401 on a selection save signs out instead of showing a retry',async()=>{
 const b=backend({sameFirm:true}),w=await boot(b)
 try{
  b.failSelection=1;b.selectionStatus=401;w.eval(`select('${A}')`);await settle(w)
  await until(()=>!w.eval('workspaceAccepted'),'signed out')
  assert.equal(q(w,'#selectionNotice'),null);assert.equal(w.localStorage.getItem('tali_session_token_v1'),null)
 }finally{w.close()}
})

test('sign-out cancels queued selection saves and drops a late failure',async()=>{
 const b=backend({sameFirm:true}),w=await boot(b)
 try{
  let release;const gate=new Promise(r=>release=r);b.holdSelection=()=>gate;b.failSelection=1
  w.eval(`select('${A}')`);await until(()=>selectionWrites(b).length===1,'A in flight')
  w.eval(`select('${B}')`)                                     // queued behind A
  w.eval('signOut()');await until(()=>!w.eval('workspaceAccepted'),'signed out')
  b.holdSelection=null;release();await pause(60)
  assert.deepEqual(selectionWrites(b),['900000001:'+A],'queued B never sent after sign-out')
  assert.equal(q(w,'#selectionNotice'),null);assert.equal(w.eval('selectionFailed'),null);assert.equal(w.eval('rememberedId'),null)
  assert.doesNotMatch(main(w),/…0005|…0006/)
 }finally{w.close()}
})

test('archive the selected B, restore B, reload: A stays shown and remembered; B cannot silently take over',async()=>{
 const b=backend({sameFirm:true});let w=await boot(b)
 try{
  w.eval(`select('${B}')`);await settle(w);assert.equal(remembered(b),B)
  await archiveFromMenu(w,B)
  assert.equal(selected(w),A,'shown falls back to A');await settle(w)
  assert.equal(remembered(b),A,'fallback A is saved, not only held in memory')
  click(w,`#archiveUndo [data-restore="${B}"]`);await until(()=>visible(w).includes(B),'B restored')
  assert.equal(selected(w),A,'restore leaves the current choice intact');await settle(w);assert.equal(remembered(b),A)
  w.close();w=await boot(b)
  assert.equal(selected(w),A,'after reload A is shown');assert.match(q(w,'#top').textContent,/…0006/)
  assert.equal(remembered(b),A)
 }finally{w.close()}
})

test('a failed fallback save after archiving is visible, and archiving an inspected login returns to the remembered one',async()=>{
 const b=backend({sameFirm:true}),w=await boot(b)
 try{
  w.eval(`select('${B}')`);await settle(w)
  b.failSelection=1;await archiveFromMenu(w,B);await settle(w)
  assert.equal(selected(w),A);assert.ok(q(w,'#selectionNotice'),'fallback save failure is not silent')
  click(w,'#selectionNotice [data-retry-selection]');await settle(w);assert.equal(remembered(b),A)
  click(w,`#archiveUndo [data-restore="${B}"]`);await until(()=>visible(w).includes(B))
  // Inspect B through Review (temporary), then archive it: the remembered A comes back with no new write.
  go(w,'home');click(w,`#main [data-wallet="${B}"]`);click(w,`#dialog [data-lens-id="${B}"]`);await until(()=>selected(w)===B,'inspecting B')
  const before=selectionWrites(b).length;await settle(w)
  assert.equal(selectionWrites(b).length,before,'inspection is not saved');assert.equal(remembered(b),A)
  go(w,'home');await archiveFromMenu(w,B);await settle(w)
  assert.equal(selected(w),A);assert.equal(selectionWrites(b).length,before,'returning to the remembered login needs no write')
 }finally{w.close()}
})

test('all archived: nothing selected or saved; restoring one selects and remembers it; reload agrees',async()=>{
 const b=backend({sameFirm:true});let w=await boot(b)
 try{
  w.eval(`select('${A}')`);await settle(w)
  for(const id of [A,B,'mtapi:3'])await archiveFromMenu(w,id)
  await settle(w);assert.equal(selected(w),null);assert.equal(remembered(b),null)
  assert.match(main(w),/All accounts archived/);assert.ok(q(w,`#main .welcome [data-restore="${B}"]`))
  click(w,`#main .welcome [data-restore="${B}"]`);await until(()=>visible(w).includes(B))
  assert.equal(selected(w),B);await settle(w);assert.equal(remembered(b),B)
  w.close();w=await boot(b);assert.equal(selected(w),B);assert.deepEqual(visible(w),[B])
 }finally{w.close()}
})

test('switching persists only explicit choices; inspection, cancel and a mismatched reconnect keep B',async()=>{
 const b=backend({sameFirm:true});let w=await boot(b)
 try{
  click(w,'[data-open="switch"]');click(w,`#dialog [data-select="${B}"]`);await settle(w)
  assert.equal(remembered(b),B,'switcher choice is saved')
  click(w,`#main [data-wallet="${A}"]`);click(w,`#dialog [data-lens-id="${A}"]`);await until(()=>selected(w)===A);await settle(w)
  assert.equal(remembered(b),B,'Review inspection is temporary')
  w.close();w=await boot(b);assert.equal(selected(w),B,'reload returns to the explicit choice')
  // Reconnect the old login with a key for another login: stop before replacing anything.
  const writes=b.writes.length
  click(w,'#main [data-link-id="mtapi:3"]');await until(()=>q(w,'#dialog form'),'reconnect form')
  q(w,'#dialog form').elements.token.value='synthetic-read-only-token-for-another-login';click(w,'#dialog form [type="submit"]')
  await until(()=>/another login\. Nothing changed/.test(q(w,'#connectNotice')?.textContent||''),'mismatch message')
  assert.equal(selected(w),B);assert.equal(remembered(b),B);assert.equal(b.writes.length,writes,'no preference writes')
  assert.equal(b.cards['900000001'][3].status,'needs_reauth','credentials untouched')
  click(w,'#dialog [data-close]');assert.equal(selected(w),B,'cancel returns to B')
 }finally{w.close()}
})

test('sign out, then a second owner: no previous names, selection or notice, even while loading',async()=>{
 const b=backend({sameFirm:true});let w=await boot(b)
 try{
  w.eval(`select('${A}')`);await settle(w);b.failSelection=1;w.eval(`select('${B}')`);await settle(w);assert.ok(q(w,'#selectionNotice'))
  w.eval('signOut()');await until(()=>!w.eval('workspaceAccepted'))
  let release;const gate=new Promise(r=>release=r);b.holdState=()=>gate
  w.localStorage.setItem('tali_session_token_v1',OTHER);w.dispatchEvent(new w.StorageEvent('storage',{key:'tali_session_token_v1'}))
  await until(()=>main(w).includes('Loading your accounts'),'second owner loading')
  assert.doesNotMatch(w.document.body.textContent,/…0005|…0006|…0042|Same Firm/,'nothing of the first owner while loading');assert.equal(q(w,'#selectionNotice'),null)
  assert.equal(w.eval('rememberedId'),null);assert.equal(selected(w),null)
  b.holdState=null;release();await until(()=>w.eval('workspaceAccepted&&!workspaceBusy'),'second owner workspace')
  assert.deepEqual(visible(w),['mtapi:11']);assert.equal(selected(w),'mtapi:11')
  assert.doesNotMatch(w.document.body.textContent,/…0005|…0006|…0042|Same Firm/)
  assert.equal(b.selected['900000002'],null,'auto-choice for the second owner is not saved')
  for(const x of b.writes)assert.ok(x.user==='900000001'?/mtapi:(3|5|6)$/.test(x.body.account):x.body.account==='mtapi:11','writes stay with their owner')
  w.close();w=await boot(b);assert.equal(selected(w),A,'first owner still has A remembered')
 }finally{w.close()}
})

test('archived snapshots expire while refresh is unavailable',async()=>{
 const b=backend(),w=await boot(b)
 try{
  await archiveFromMenu(w,'mtapi:7')
  w.eval("workspaceRetryAt=Date.now()+15000;archivedAccounts.find(a=>a.id==='mtapi:7').validUntil=Date.now()-1")
  await until(()=>w.eval("archivedAccounts.find(a=>a.id==='mtapi:7').freshness==='delayed'"),'archive stale')
 }finally{w.close()}
})

test('Guardian review link opens selected login read-only, supports ephemeral switching, consumed once',async()=>{
 const b=backend()
 b.selected['900000001']='mtapi:9'
 const w=await boot(b,{path:'/founder-beta#guardian-review'})
 try{
  assert.equal(w.location.hash,'')
  assert.match(main(w),/Trade review/)
  assert.match(main(w),/5678/)
  assert.match(main(w),/Choose the account/)
  assert.equal(q(w,'.guardianReplay'),null)
  click(w,'#main [data-select="mtapi:9"]')
  await until(()=>w.eval('!workspaceBusy'))
  assert.match(main(w),/selected account/)
  assert.match(main(w),/No matching sequence/)
  click(w,'#main [data-open="switch"]')
  click(w,'#dialog [data-select="mtapi:7"]')
  await until(()=>w.eval('!workspaceBusy'))
  assert.match(main(w),/1234/)
  assert.doesNotMatch(main(w),/5678/)
  assert.equal(b.selected['900000001'],'mtapi:9')
  assert.ok(b.calls.every(c=>c.method==='GET'&&!c.path.startsWith('/discipline/')&&!c.path.startsWith('/challenges/')))
  click(w,'#main [data-page="home"]')
  await refresh(w)
  assert.equal(w.eval('page'),'home')
 }finally{w.close()}
})

test('Guardian link fails closed before founder verification and ignores account parameters',async()=>{
 const b=backend(),request=b.fetch
 b.fetch=(url,opts)=>new URL(url).pathname==='/discipline/founder-access'?Promise.resolve({ok:true,status:200,json:async()=>({allowed:false})}):request(url,opts)
 const denied=await boot(b,{path:'/founder-beta#guardian-review',wait:false})
 try{
  await until(()=>!denied.eval('workspaceBusy'))
  assert.equal(denied.eval('workspaceAccepted'),false)
  assert.doesNotMatch(main(denied),/Trade review|1234|5678/)
  assert.equal(b.calls.length,0)
 }finally{denied.close()}
 for(const path of ['/founder-beta#guardian-review?account=9','/app#guardian-review']){
  const w=await boot(backend(),{path})
  try{assert.equal(w.eval('page'),'home')}finally{w.close()}
 }
})

test('Guardian link rechecks live session, replays verified closes and clears delayed evidence',async()=>{
 const b=backend(),request=b.fetch
 const time=seconds=>new Date(Date.now()-seconds*1000).toISOString()
 const trades=[180,120,60].map((s,i)=>({entry_key:'mtapi:7:'+i,position_id:String(i+1),symbol:'INDEX',side:'BUY',volume:'1',open_time:time(s+20),close_time:time(s),net_profit:'-1'}))
 let delayed=false,total=-3
 b.fetch=async(url,opts)=>{
  const reply=await request(url,opts)
  if(!new URL(url).pathname.includes('/connections/7/'))return reply
  const obj=await reply.json()
  if(obj.history){
   obj.history.closed_entry_count=3
   obj.history.period_stats.net_profit=total
   if(delayed)obj.freshness.positions={...obj.freshness.positions,is_stale:true}
  }else obj.trades=trades
  return {...reply,json:async()=>obj}
 }
 const w=await boot(b,{path:'/founder-beta#guardian-review'})
 try{
  assert.doesNotMatch(main(w),/INDEX/)
  click(w,'#main [data-select="mtapi:7"]')
  await until(()=>w.eval('!workspaceBusy'))
  assert.match(main(w),/INDEX/)
  assert.equal(qa(w,'.guardianReplay li').length,3)
  const chart=q(w,'.grChart')
  assert.match(chart.getAttribute('aria-label'),/Cumulative net/)
  assert.deepEqual(qa(w,'.grAxis b').map(x=>x.textContent),['-$1.00','-$2.00','-$3.00'])
  assert.match(q(w,'.grPrompt').textContent,/40s/)
  const details=q(w,'.guardianReplay details')
  assert.equal(details.open,false)
  click(w,'.guardianReplay summary')
  assert.equal(details.open,true)
  assert.match(details.textContent,/1 lot closed/)
  q(w,'.guardianReplay summary').focus()
  await refresh(w)
  assert.equal(q(w,'.guardianReplay details').open,true)
  assert.equal(w.document.activeElement,q(w,'.guardianReplay summary'))
  // Half cents must round only after the original decimals have been accumulated.
  total='-0.095'
  trades.forEach((t,k)=>t.net_profit=['-0.01','-0.075','-0.01'][k])
  await refresh(w)
  assert.deepEqual(qa(w,'.grAxis b').map(x=>x.textContent),['-$0.01','-$0.09','-$0.10'])
  assert.equal(q(w,'.grValues strong').textContent,'-$0.10')
  trades[2].close_time=time(40)
  await refresh(w)
  assert.equal(q(w,'.guardianReplay details').open,false)
  assert.equal(b.writes.length,0)
  delayed=true
  await refresh(w)
  assert.doesNotMatch(main(w),/INDEX/)
  assert.match(main(w),/fresh positions/)
  click(w,'#main [data-page="home"]')
  w.location.hash='guardian-review'
  await until(()=>w.eval("page==='guardianReview'&&!workspaceBusy"))
  assert.equal(w.location.hash,'')
  assert.ok(b.calls.every(c=>c.method==='GET'))
 }finally{w.close()}
})

// Both logins have the same instrument and exit times. Each also has a later
// qualifying streak. The sign-in default and newest streak are both wrong.
const ref='r'.repeat(24), exactPath='/founder-beta#guardian-review='+ref
function alertWorkspace(){
 const b=backend(), base=b.fetch
 b.selected['900000001']='mtapi:9'
 const now=Date.now(),stamp=age=>new Date(now-age*1000).toISOString()
 const ledger=id=>[910,900,840,780,180,120,60].map((age,i)=>({
   entry_key:'mtapi:'+id+':'+i,position_id:String(Math.max(i,1)),symbol:'INDEX',side:'BUY',volume:'1',
   open_time:stamp(i<2?930:age+20),close_time:stamp(age),net_profit:id==='9'?'-5':i>3?'-2':'-1'
  }))
 const [a,c,d,e]=ledger('7')
 b.target={account:'mtapi:7',legs:[[a,c],[d],[e]],expires:stamp(-3600)}
 b.lookups=[]
 b.fetch=async(url,opts={})=>{
  if(new URL(url).pathname==='/guardian/review'){
   b.lookups.push({url,opts})
   if(b.block)await b.block
   return {ok:!b.rejected,status:b.rejected||200,json:async()=>structuredClone(b.target)}
  }
  const response=await base(url,opts)
  const id=/\/connections\/(7|9)\//.exec(url)?.[1]
  if(!id)return response
  const obj=await response.json()
  const trades=ledger(id)
  if(b.correction)trades[0].net_profit='-91'
  if(obj.history){
   obj.history.closed_entry_count=b.large?1001:trades.length
   obj.history.period_stats.net_profit=(id==='9'?-35:-10)-(b.correction?90:0)
   if(b.stale)obj.freshness.closed_positions.is_stale=true
  }else obj.trades=trades
  return {...response,json:async()=>obj}
 }
 return b
}

test('Telegram opens only the original account and grouped exits, preserves preference and follows explicit switches',async()=>{
 const b=alertWorkspace(),w=await boot(b,{path:exactPath})
 try{
  assert.equal(w.location.hash,'')
  assert.equal(b.lookups.length,2)
  const {url,opts}=b.lookups[0]
  assert.equal(url,'https://api.talitrade.com/guardian/review')
  assert.equal(opts.method,'POST')
  assert.equal(opts.cache,'no-store')
  assert.equal(opts.redirect,'error')
  assert.deepEqual(JSON.parse(opts.body),{ref})
  assert.equal(opts.headers.Authorization,'Bearer '+OWNER)
  assert.equal(selected(w),'mtapi:7')
  assert.match(main(w),/1234/)
  assert.doesNotMatch(main(w),/5678|Choose the account|Earlier sequences/)
  assert.equal(qa(w,'.grCase').length,1)
  assert.equal(q(w,'.grValues strong').textContent,'-$4.00')
  click(w,'.grSummary')
  await refresh(w)
  assert.ok(q(w,'.guardianReplay details').open)
  click(w,'#main [data-open="switch"]')
  click(w,'#dialog [data-select="mtapi:7"]')
  assert.equal(q(w,'.grValues strong').textContent,'-$4.00')
  click(w,'#main [data-open="switch"]')
  click(w,'#dialog [data-select="mtapi:9"]')
  await until(()=>w.eval('!workspaceBusy'))
  assert.equal(selected(w),'mtapi:9')
  assert.match(main(w),/5678/)
  assert.doesNotMatch(main(w),/1234/)
  assert.equal(b.lookups.length,3)
  assert.equal(b.writes.length,0)
 }finally{w.close()}
})

test('Unresolved, archived, mismatched, expired and incomplete links never select a substitute',async()=>{
 const b=alertWorkspace()
 b.rejected=404
 const w=await boot(b,{path:exactPath})
 try{
  const hidden=()=>{assert.equal(q(w,'.guardianReplay'),null);assert.doesNotMatch(main(w),/INDEX|Earlier sequences/)}
  hidden()
  b.rejected=0
  const original=structuredClone(b.target)
  for(const changed of [{account:'mtapi:9'},{expires:new Date(0).toISOString()},{legs:[[],[],[]]},
    {legs:[[original.legs[0][0]],...original.legs.slice(1)]},{legs:[...original.legs].reverse()}]){
   b.target={...original,...changed}
   await refresh(w)
   hidden()
  }
  b.target=original
  b.archived['900000001'].add('mtapi:7')
  await refresh(w);hidden()
  b.archived['900000001'].clear()
  await refresh(w)
  assert.equal(qa(w,'.grCase').length,1)
  b.correction=true
  await refresh(w);hidden()
  b.correction=false
  b.stale=true
  await refresh(w);hidden()
  b.stale=false
  b.rejected=404
  await refresh(w);hidden()
  assert.equal(b.writes.length,0)
 }finally{w.close()}
})

test('An older response cannot take over after navigation or a session change',async()=>{
 for(const action of ['done','logout']){
  const b=alertWorkspace(),w=await boot(b,{path:exactPath})
  let release
  try{
   b.block=new Promise(resolve=>release=resolve)
   w.eval('refreshWorkspace()')
   await until(()=>b.lookups.length===3)
   if(action==='done')click(w,'#main [data-page="home"]')
   else {
    w.localStorage.removeItem('tali_session_token_v1')
    w.dispatchEvent(new w.StorageEvent('storage',{key:'tali_session_token_v1'}))
   }
   release()
   await until(()=>w.eval('!workspaceBusy'))
   assert.equal(q(w,'.guardianReplay'),null)
   assert.doesNotMatch(main(w),/Trade review/)
   if(action==='logout')assert.doesNotMatch(main(w),/1234|5678/)
   assert.equal(b.writes.length,0)
  }finally{release?.();w.close()}
 }
})

test('An unlinked test never implies a real trigger, even with one account',async()=>{
 const b=alertWorkspace()
 delete b.cards['900000001'][9]
 delete b.cards['900000001'][3]
 const w=await boot(b,{path:'/founder-beta#guardian-review'})
 try{
  assert.match(main(w),/No trade is linked/)
  assert.equal(q(w,'.guardianReplay'),null)
  assert.equal(b.lookups.length,0)
 }finally{w.close()}
})

test('A second link while the profile is open never falls back to a newer sequence',async()=>{
 for(const hash of ['guardian-review='+'x'.repeat(24),'guardian-review=malformed']){
  const b=alertWorkspace()
  delete b.cards['900000001'][9]
  delete b.cards['900000001'][3]
  const w=await boot(b,{path:exactPath})
  try{
   assert.equal(q(w,'.grValues strong').textContent,'-$4.00')
   click(w,'[data-open="profile"]')
   b.rejected=404
   w.location.hash=hash
   await until(()=>w.location.hash===''&&!w.eval('workspaceBusy'))
   if(!q(w,'#overlay').hidden)click(w,'#dialog [data-close]')
   assert.equal(q(w,'.guardianReplay'),null)
   assert.match(main(w),/review is unavailable/)
   assert.equal(b.writes.length,0)
  }finally{w.close()}
 }
})

test('A large ledger uses only verified alert evidence, without populating aggregate charts',async()=>{
 const b=alertWorkspace()
 b.large=true
 const w=await boot(b,{path:exactPath})
 try{
  assert.equal(q(w,'.grValues strong').textContent,'-$4.00')
  assert.equal(w.eval('current().closed'),null)
  assert.equal(w.eval('current().net'),null)
  b.stale=true
  await refresh(w)
  assert.equal(q(w,'.guardianReplay'),null)
 }finally{w.close()}
})

test('A withdrawn review is removed even behind an open dialog',async()=>{
 const b=alertWorkspace(),w=await boot(b,{path:exactPath})
 try{
  click(w,'[data-open="profile"]')
  b.rejected=404
  await refresh(w)
  assert.equal(q(w,'.guardianReplay'),null)
  click(w,'#dialog [data-close]')
  assert.match(main(w),/review is unavailable/)
 }finally{w.close()}
})

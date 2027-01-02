import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'
const html=fs.readFileSync(new URL('./index.html',import.meta.url),'utf8')
const js=fs.readFileSync(new URL('./workspace-data.js',import.meta.url),'utf8')
const context=vm.createContext({});vm.runInContext(js,context)
const D=context.TaliRevisionData
const now=Date.parse('2026-12-14T12:00:00Z'),stamp=new Date(now-10000).toISOString()
const card={id:7,account_key:'mtapi:7',masked_login:'…1234',broker_name:'Example',currency:'USD',status:'active',provider_account_type:'DEMO'}
const profile={status:'saved',type:'master',size:{currency:'USD',amount:'50000'}}
const f={status:'fresh',is_stale:false,last_success_at:stamp,last_error:null}
const snap={connection:{...card},summary:{balance:'50000',equity:'49900',fetched_at:stamp},server_time:stamp,background_refresh:{enabled:true},freshness:{summary:f,positions:f,pending_orders:f,closed_positions:f},history:{coverage_status:'complete_for_requested_range',closed_entry_count:1,period_stats:{net_profit:'10'}},positions:[],pending_orders:[],guardian_progress:{connection_id:7,currency:'USD',server_time:stamp,daily_pnl:{day_end:'2026-12-15T00:00:00Z',status:'verified',value:'10'},rows:[{id:'daily_loss',status:'near',measurable:true,stale:false,remaining:'100',limit:'2000'},{id:'overall_drawdown',status:'within',measurable:true,stale:false,remaining:'4000',limit:'5000'}]}}
const closed={has_more:false,trades:[{entry_key:'mtapi:7:abc',symbol:'EURUSD',net_profit:'10',side:'BUY',volume:'0.1',open_price:'1.2',close_price:'1.3',close_time:stamp}]}
test('read adapter maps confirmed identity, coherent risk, and complete history',()=>{
 const a=D.fromApi(card,profile,snap,closed,now)
 assert.equal(a.type,'Funded');assert.equal(a.balance,50000);assert.equal(a.rules[0].status,'caution');assert.equal(a.closed.length,1);assert.equal(a.today,10);assert.equal(a.freshness,'fresh')
})
test('unknown stage, stale readings, and mismatched snapshots fail closed',()=>{
 assert.equal(D.fromApi(card,null,snap,closed,now).type,'Unclassified')
 assert.equal(D.fromApi(card,profile,{...snap,connection:{...card,id:8}},closed,now).balance,null)
 const stale=D.fromApi(card,profile,snap,closed,now+120000)
 assert.equal(stale.freshness,'delayed');assert.equal(stale.rules[0].status,'unknown');assert.equal(stale.closed,null)
 assert.equal(D.fromApi(card,profile,{...snap,guardian_progress:{...snap.guardian_progress,server_time:'2020-01-01'}},closed,now).rules[0].status,'unknown')
 assert.equal(D.fromApi(card,profile,snap,{...closed,trades:[{...closed.trades[0],entry_key:'mtapi:8:abc'}]},now).closed,null)
})
test('legacy currency is never guessed and mismatched telemetry rejected',()=>{
 const legacy={account_id:'1001',is_active:true,broker:'Example'}
 assert.equal(D.fromLegacy(legacy,{accountId:'1002',balance:1234},now).balance,null)
 assert.equal(D.fromLegacy(legacy,{accountId:'1001',balance:1234},now).currency,null)
})
test('no account reads before accepted session and no broker actions',async()=>{
 const calls=[];await assert.rejects(D.readWorkspace(async p=>{calls.push(p);throw Object.assign(Error('unauthorized'),{status:401})}))
 assert.deepEqual(calls,['/auth/me'])
 const next=await D.readWorkspace(async p=>{if(p==='/auth/me')return {user:{telegram_user_id:'1',first_name:'Example'},accounts:[]};if(p.endsWith('?view=cards'))return {connections:[{card}]};if(p==='/account-setup/profiles')return {profiles:[{connection_id:7,profile}]};if(p.includes('/snapshot?'))return snap;if(p.includes('/trades?'))return closed;if(p==='/extension/news')return {available:false};throw Error(p)},{now:()=>now})
 assert.equal(next.accounts.length,1);assert.equal(next.accounts[0].balance,50000);assert.equal(next.news.available,false)
})
test('replacement shell contains no fixture injection, legacy UI assets or mascot',()=>{
 assert.ok(html.includes('compact-guardian'))
 const markupAndCode=html.replace(/<style>[\s\S]*?<\/style>/g,'') // Original stylesheet intentionally retains unused selectors.
 assert.ok(!/turtle|tali-discipline\.js|tali-premium\.css|const fixtures=|profileFile|discoveryForm|data-plan-event/.test(markupAndCode))
 assert.ok(html.includes('workspace-data.js'))
 const inline=[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)]
 assert.equal(inline.length,1)
 new vm.Script(inline[0][1])
})

vm.runInContext(fs.readFileSync(new URL('./review-data.js',import.meta.url),'utf8'),context)
const R=context.TaliRevisionReview
const routine={enabled:true,date:'2026-12-14',activities:{prepare:{at:stamp},plan:null,learn:null,reflect:null},prepare:{revision:2,data:{emotion:'focused',intention:'Stay patient'}},plan:{revision:1,account_ref:'mtapi:7',data:{day_type:'trading',risk_per_trade_pct:0.5,instruments:'EURUSD'}},consistency:{history:[]}}
test('Review reflects only gated server-confirmed routine completion',()=>{
 assert.equal(R.valid({enabled:false}),false)
 assert.equal(R.completion(null),0)
 assert.equal(R.completion(routine),1)
 assert.equal(R.project(routine).prepare.emotion,'Focused')
 assert.equal(R.project(routine).learn,null)
 assert.equal(R.project({...routine,activities:{...routine.activities,learn:{at:stamp}}}).learn.recorded,true)
})
test('Review preserves revision and request identity, including undisplayed plan fields',()=>{
 const p=R.payload('plan',{dayType:'trading',risk:'0.7',maxTrades:'3',dailyStop:'2',dailyUnit:'percent',notes:'Wait'},routine,'stable-request-1')
 assert.equal(p.expected_revision,1);assert.equal(p.date,routine.date);assert.equal(p.request_id,'stable-request-1')
 assert.equal(p.risk_per_trade_pct,0.7);assert.equal(p.instruments,'EURUSD');assert.equal(p.account_ref,'mtapi:7')
 assert.equal(p.daily_stop_value,2)
 const rest=R.payload('plan',{dayType:'rest',risk:'0.7',maxTrades:'3',dailyStop:'2',dailyUnit:'percent'},routine,'stable-request-2')
 assert.equal(rest.day_type,'rest');assert.ok(!Object.hasOwn(rest,'risk_per_trade_pct'));assert.ok(!Object.hasOwn(rest,'account_ref'));assert.ok(!Object.hasOwn(rest,'instruments'))
 assert.throws(()=>R.payload('plan',{dayType:'trading',maxTrades:'101'},routine,'stable-request-3'))
 assert.throws(()=>R.payload('reflect',{followed:'',lesson:''},routine,'stable-request-4'))
})
test('learning only submits real current daily question; no client-side completion',()=>{
 const response={revision:4,quizzes:{daily:{period:routine.date,item:['q1','Question',['A','B','C']]}}}
 const q=R.lesson(routine,response)
 assert.equal(q.result,null)
 assert.equal(R.quizPayload(q,'1',routine).question,'q1')
 assert.equal(R.quizPayload(q,'1',routine).revision,4)
 assert.equal(R.lesson({...routine,date:'2026-12-15'},response),null)
 assert.throws(()=>R.quizPayload({...q,result:{completed:true}},'1',routine))
 assert.throws(()=>R.quizPayload(q,'1',{...routine,activities:{learn:{at:stamp}}}))
})

test('same-session sync failure preserves last known amounts but removes unsupported live claims',()=>{
 const old=D.fromApi(card,profile,snap,closed,now);
 const delayed=D.fromApi(card,profile,null,null,now);
 const recovered=D.reconcileAccounts([old],[delayed],true)[0];
 assert.equal(recovered.balance,50000);assert.equal(recovered.equity,49900);
 assert.equal(recovered.freshness,'delayed');assert.equal(recovered.closed,null);assert.equal(recovered.today,null);
 const missing=D.reconcileAccounts([old],[],false)[0];
 assert.equal(missing.age,'at 2026-12-14 11:59:50 UTC');
 assert.equal(recovered.age,missing.age);
 assert.equal(D.reconcileAccounts([old],[{...delayed,balance:49000}],true)[0].equity,null);
 assert.equal(missing.balance,50000);assert.equal(missing.freshness,'delayed');assert.equal(missing.rules[0].status,'unknown');
 assert.equal(D.reconcileAccounts([old],[],true).length,0);
 assert.equal(D.reconcileAccounts([old],[{...delayed,currency:'EUR'}],true)[0].balance,null);
 assert.equal(D.reconcileAccounts([old],[{...delayed,id:'mtapi:8'}],true)[0].balance,null);
 assert.equal(D.reconcileAccounts([old],[old],true)[0].freshness,'fresh');
})
test('rejected or missing identity stops before account reads',async()=>{
 for(const status of [401,403,404]){
  const calls=[];await assert.rejects(D.readWorkspace(async p=>{calls.push(p);throw Object.assign(Error('rejected'),{status})}),e=>e.status===401);
  assert.deepEqual(calls,['/auth/me']);
 }
 await assert.rejects(D.readWorkspace(async()=>({user:{}})),e=>e.status===401);
})

const entryContext=vm.createContext({URL,URLSearchParams})
vm.runInContext(fs.readFileSync(new URL('./entry-data.js',import.meta.url),'utf8'),entryContext)
const E=entryContext.TaliRevisionEntry
test('entry contracts restrict Telegram to canonical app and validate callback state and nonce',()=>{
 const loc={origin:'https://www.talitrade.com',pathname:'/app'}
 const cfg={canonicalLoginDomain:'www.talitrade.com',loginDomain:'www.talitrade.com',authMode:'oidc',oidcEnabled:true,oidcAuthorizeUrl:'https://oauth.telegram.org/auth',oidcClientId:'12345'}
 assert.throws(()=>E.authConfig(cfg,{...loc,origin:'https://preview.example'}))
 assert.throws(()=>E.authConfig({...cfg,oidcAuthorizeUrl:'https://oauth.telegram.org.attacker.example/auth'},loc))
 const url=new URL(E.oidcUrl(E.authConfig(cfg,loc),'state','nonce'))
 assert.equal(url.searchParams.get('redirect_uri'),'https://www.talitrade.com/app')
 assert.throws(()=>E.callback('#id_token=synthetic&state=wrong','state','nonce'))
 assert.throws(()=>E.callback('#id_token=synthetic&state=state','state',''))
 assert.equal(E.callback('#id_token=synthetic&state=state','state','nonce').nonce,'nonce')
 assert.throws(()=>E.sessionToken({ok:false,access_token:'synthetic'}))
})
test('connection contract honors explicit service availability and verified account identity',()=>{
 assert.equal(E.canConnect({accepting_connections:true}),true)
 assert.equal(E.canConnect({accepting_connections:'true'}),false)
 assert.throws(()=>E.connectionPayload('short'))
 assert.throws(()=>E.connectionPayload('synthetic invalid token with spaces'))
 assert.equal(E.connectionPayload('x'.repeat(20)).token.length,20)
 assert.throws(()=>E.connectionResult({ok:true,card:{id:7,account_key:'mtapi:8',status:'active'}}))
 assert.equal(E.connectionResult({ok:true,card:{id:7,account_key:'mtapi:7',status:'pending_review'}}).active,false)
})

test('late reflection targets only a started immediately preceding server day',()=>{
 const yesterday={date:'2026-12-13',reflect_open_until:routine.date,activities:{prepare:{at:stamp}},reflect:{revision:2,data:{lesson:'prior lesson'}}};
 const state={...routine,previous_day:yesterday};
 assert.equal(R.previous(state).date,yesterday.date);
 assert.equal(R.target(state,'prepare',yesterday.date),null);
 assert.equal(R.target(state,'late-reflect',routine.date),null);
 const target=R.target(state,'late-reflect',yesterday.date);
 const p=R.payload('reflect',{followed:'No',boundaries:'Partly',impulsive:'some',feeling:'calm',lesson:'reflection',wentWell:'waited',improve:'patience'},target,'late-request');
 assert.equal(p.date,yesterday.date);assert.equal(p.expected_revision,2);assert.equal(p.respected_boundaries,'partly');assert.equal(p.impulsive,'some');
 assert.equal(R.previous({...state,previous_day:{...yesterday,date:'2026-12-12'}}),null);
 assert.equal(R.previous({...state,previous_day:{...yesterday,activities:{guardian_review:{at:stamp}}}}),null);
 assert.equal(R.previous({...state,previous_day:{...yesterday,reflect_open_until:'2026-12-13'}}),null);
})
test('personal plan preserves optional fields and records zero trade limits',()=>{
 const p=R.payload('plan',{dayType:'observation',risk:'0.5',maxTrades:'0',dailyStop:'',accountRef:'mtapi:7',session:'Morning',instruments:'EURUSD',setups:'Wait',stopConditions:'Stop',notes:'Observe'},routine,'plan-request');
 assert.equal(p.max_trades,0);assert.equal(p.account_ref,'mtapi:7');assert.equal(p.stop_conditions,'Stop');
 const rest=R.payload('plan',{dayType:'rest',maxTrades:'0',accountRef:'mtapi:7',session:'Morning',instruments:'EURUSD',setups:'Wait',stopConditions:'Stop',notes:'Rest'},routine,'rest-request');
 for(const k of ['max_trades','account_ref','session','instruments','setups','stop_conditions'])assert.ok(!Object.hasOwn(rest,k));
})

test('closed history follows its own polling interval while respecting stale and failed reads',()=>{
 const history=seconds=>({...f,last_success_at:new Date(now-seconds*1000).toISOString()})
 const read=resource=>D.fromApi(card,profile,{...snap,background_refresh:{enabled:true,history_interval_seconds:120},freshness:{...snap.freshness,closed_positions:resource}},closed,now)
 assert.equal(read(history(100)).closed.length,1)
 assert.equal(read(history(361)).closed,null)
 assert.equal(read({...history(100),is_stale:true}).closed,null)
 assert.equal(read({...history(100),last_error:'failed'}).closed,null)
})

test('next close uses timestamp order, filters by period and keeps the selected account isolated',()=>{
 const list=[20,-5,-30,100].map((pnl,i)=>({...closed.trades[0],entry_key:'mtapi:7:'+i,net_profit:pnl,close_time:new Date(now-(i+1)*86400000).toISOString()}));
 const snapshot={...snap,history:{...snap.history,closed_entry_count:4,period_stats:{net_profit:85}}};
 const a=D.fromApi(card,profile,snapshot,{has_more:false,trades:list},now);
 assert.deepEqual(Array.from(D.reviewCloses(a,7,now).after,t=>t.pnl),[-5,20]);
 for(const bad of [D.staleAccount(a),{...a,historyUntil:now},{...a,connectionStatus:'needs_reauth'},{...a,closed:null},
   {...a,closed:[a.closed[0],a.closed[0]]},{...a,closed:[{...a.closed[0],closeTime:'not a time'}]},
   D.fromApi(card,profile,snapshot,{has_more:true,trades:list},now),
   D.fromApi(card,profile,snapshot,{has_more:false,trades:[{...list[0],entry_key:'mtapi:8:0'},...list.slice(1)]},now)])
   assert.equal(D.reviewCloses(bad,30,now),null);
 assert.equal(D.reviewCloses(a,365,now),null);
})

test('same-count inconsistent fills never reach Review or export',()=>{
 const project=(net,pnl,stats={})=>D.fromApi(card,profile,
   {...snap,history:{...snap.history,requested_to:null,closed_entry_count:2,period_stats:{net_profit:net,...stats}}},
   {has_more:false,trades:pnl.map((n,i)=>({...closed.trades[0],entry_key:'mtapi:7:'+i,net_profit:n,close_time:new Date(now-(2-i)*60000).toISOString()}))},now)
 for(const a of [project('-200',['-50','100']),project(undefined,['-50','100']),project('50',['-50','100'],{winning_entries:2}),project('50',['-50','100.00000000000000001'])]){
  assert.equal(a.closed,null)
  assert.equal(D.reviewCloses(a,30,now),null)
 }
 assert.equal(D.reviewCloses(project('0.3',['0.1','0.2']),30,now).all.length,2)
 assert.equal(D.reviewCloses(project('-0.1',['-0.2','0.1']),30,now).after.length,1)
})

test('Guardian separates rapid re-entry from partial exits, overlaps and delayed history',()=>{
 const iso=s=>new Date(now-900000+s*1000).toISOString()
 const fill=(id,start,end,pnl=-5)=>({entry_key:'mtapi:7:'+end,position_id:String(id),symbol:'TEST',side:'BUY',volume:'1',open_time:iso(start),close_time:iso(end),net_profit:pnl})
 const run=(trades,positions=[],changes={})=>{
   const s={...snap,positions,history:{...snap.history,closed_entry_count:trades.length,period_stats:{net_profit:trades.reduce((sum,t)=>sum+t.net_profit,0)}}}
   return D.guardianReplay({...D.fromApi(card,profile,s,{has_more:false,trades},now),...changes},30,now)
 }
 const flat=[fill(1,10,30,'-0.10'),fill(1,10,40,'-0.20'),fill(1,10,50,'0.30'),fill(2,86,149),fill(3,215,310)]
 assert.equal(run(flat.map(t=>({...t,net_profit:Number(t.net_profit)}))).length,0)
 const sequence=[fill(1,10,50),fill(2,86,149),fill(3,215,310)]
 const result=run([...sequence,fill(4,319,609),fill(4,319,736),fill(5,624,850)].reverse())
 assert.equal(result.length,1)
 assert.equal(result[0].at,Date.parse(iso(310)))
 assert.equal(result[0].intervals.length,3)
 assert.equal(run([fill(1,20,60),fill(1,20,65),fill(2,40,66)]).length,0)
 assert.equal(run([fill(1,10,50),fill(2,141,149),fill(3,215,310)]).length,0)
 assert.equal(run([fill(1,10,50),fill(2,86,149,1),fill(3,215,310)]).length,0)
 assert.equal(run(sequence,[{id:'9',symbol:'TEST',side:'BUY',volume:'1',open_time:iso(30)}]).length,0)
 assert.equal(run(sequence,[],{positionsUntil:now}),null)
 assert.equal(run(sequence,[],{historyUntil:now}),null)
 assert.equal(run(sequence,[],{positions:null}),null)
 for(const field of ['open_time','position_id','volume'])assert.equal(run(sequence.map(t=>({...t,[field]:null}))),null)
 assert.equal(run(sequence.map(t=>({...t,entry_key:'mtapi:8:'+t.position_id}))),null)
})

test('matched cursor pages enable aggregate visuals for simultaneous fills without claiming sequence',async()=>{
 const list=Array.from({length:101},(_,i)=>({...closed.trades[0],entry_key:'mtapi:7:'+i}))
 const read=async(tail,more=true,total='1010')=>{
  const result=await D.readWorkspace(async path=>{
   if(path==='/auth/me')return {user:{id:1}}
   if(path.endsWith('?view=cards'))return {connections:[{card}]}
   if(path.includes('/snapshot?'))return {...snap,history:{...snap.history,closed_entry_count:list.length,period_stats:{net_profit:total}}}
   if(path.endsWith('/7/trades?limit=100'))return {trades:list.slice(0,100),has_more:more,next_cursor:'a+/='}
   if(path.endsWith('/7/trades?limit=100&cursor=a%2B%2F%3D'))return tail
   return {}
  },{now:()=>now,selected:card.account_key})
  return result.accounts[0]
 }
 const end={has_more:false,trades:list.slice(-1)},a=await read(end)
 assert.equal(D.performanceCloses(a,0,now).all.length,101)
 assert.equal(D.performanceCloses(a,30,now).ordered,false)
 assert.equal(D.reviewCloses(a,30,now),null)
 for(const bad of [await read(end,false),await read(end,true,'999'),await read({...end,has_more:true}),
    await read({...end,trades:[list[0]]}),await read({...end,trades:[{...list[0],entry_key:'mtapi:9:x'}]})]){
   assert.equal(bad.closed,null)
 }
})

test('only fresh, settled evaluation targets from the selected Guardian snapshot are projected',()=>{
 const target={id:'phase_target',status:'in_progress',measurable:true,stale:false,current:'100',target:'500',remaining:'400'}
 const read=(row,progress={})=>D.fromApi(card,{...profile,type:'evaluation'},{...snap,guardian_progress:{...snap.guardian_progress,rows:[row],...progress}},closed,now)
 assert.equal(read(target).phaseTarget.remaining,400)
 assert.equal(D.staleAccount(read(target)).phaseTarget,null)
 assert.equal(read(target,{connection_id:99}).phaseTarget,null)
 for(const extra of [{status:'unconfirmed'},{stale:true},{remaining:null},{measurable:false}])assert.equal(read({...target,...extra}).phaseTarget,null)
})

test('First-visit summary only combines one eligible selected login and preserves unknown P&L',()=>{
 const a={id:'mtapi:1',name:'Sample',number:'…01',currency:'USD',freshness:'fresh',balance:1000,equity:980,today:null}
 const ctx=vm.createContext({accounts:[a],a,portfolio:()=>'<portfolio>',selectedOverview:()=>'<selected>',
  section:x=>x,esc:String,metric:(label,value,detail)=>[label,value,detail].join(' '),
  amount:(a,k)=>a[k],money:String,color:()=>'',accountLabel:()=>'',freshness:()=>'',phaseProgress:()=>'',
  guardianLabel:x=>x,btn:()=>'',icon:()=>''})
 for(const [start,end] of [['guardianState','priorityFor'],['portfolioNote','refinedHome']]){
  vm.runInContext(html.slice(html.indexOf('function '+start+'('),html.indexOf('function '+end+'(')),ctx)
 }
 const render=()=>vm.runInContext('homeBalances(a)',ctx)
 assert.match(render(),/Equity − balance -20/)
 assert.match(render(),/Today’s P&L — Unavailable/)
 assert.match(render(),/data-guardian="mtapi:1"/)
 a.today=0
 assert.match(render(),/Today’s P&L 0 /)
 for(const change of [{freshness:'delayed'},{freshness:'disconnected'},{equity:null},{currency:null}]){
  ctx.accounts=[ctx.a={...a,...change}]
  assert.equal(render(),'<portfolio><selected>')
 }
 ctx.accounts=[a,{...a,id:'mtapi:2',currency:'EUR'}];ctx.a=a
 assert.equal(render(),'<portfolio><selected>')
})

test('Home only explains actual exclusions or separate currency totals and hides stale daily results',()=>{
 const ctx=vm.createContext({metric:(...args)=>args.join(' '),amount:()=>{throw Error('stale amount read')}})
 vm.runInContext(html.slice(html.indexOf('function portfolioNote('),html.indexOf('function homeBalances(')),ctx)
 assert.equal(ctx.portfolioNote({USD:{}},0),'')
 assert.match(ctx.portfolioNote({},1),/1 account excluded/)
 assert.match(ctx.portfolioNote({USD:{},EUR:{}},0),/Currencies are never combined/)
 assert.doesNotMatch(ctx.portfolioNote({USD:{},EUR:{}},0),/0 accounts/)
 for(const freshness of ['disconnected','delayed'])assert.match(ctx.todayMetric({freshness,today:500}),/— Unavailable/)
})

test('account cards show daily use only for fresh, measured limits',()=>{
 const ctx=vm.createContext({esc:String})
 vm.runInContext(html.slice(html.indexOf('function walletLimit('),html.indexOf('function accountCard(')),ctx)
 const daily={name:'Daily loss',limit:3000,remaining:2766,status:'within'}
 const a={freshness:'fresh',validUntil:Date.now()+60000,currency:'USD',setupDetail:'complete',rules:[daily]}
 assert.match(ctx.walletLimit(a),/7\.8%/)
 for(const invalid of [{freshness:'delayed'},{validUntil:0},{setupDetail:'unverified'},{currency:null},{rules:[]}]){
  assert.equal(ctx.walletLimit({...a,...invalid}),'')
 }
 for(const invalid of [{limit:0},{remaining:null},{status:'unknown'}]){
  assert.equal(ctx.walletLimit({...a,rules:[{...daily,...invalid}]}),'')
 }
 assert.match(ctx.walletLimit({...a,rules:[{...daily,status:'breached',remaining:-100}]}),/Over limit/)
})

test('daily limit display expires exactly at provider reset, before the next poll',()=>{
 const cutoff=now+1000
 const sample=structuredClone(snap)
 sample.guardian_progress.daily_pnl.day_end=new Date(cutoff).toISOString()
 const a=D.fromApi(card,profile,sample,closed,now)
 a.setupDetail='complete'
 assert.equal(a.validUntil,cutoff)
 const ctx=vm.createContext({esc:String,Date:{now:()=>cutoff-1}})
 vm.runInContext(html.slice(html.indexOf('function walletLimit('),html.indexOf('function accountCard(')),ctx)
 assert.match(ctx.walletLimit(a),/95\.0%/)
 ctx.Date.now=()=>cutoff
 assert.equal(ctx.walletLimit(a),'')
 assert.equal(D.fromApi(card,profile,sample,closed,cutoff).rules[0].status,'unknown')
})

test('missing reset preserves fresh activity and independent overall measurements',()=>{
 const ctx=vm.createContext({esc:String,money:String,Date:{now:()=>now}})
 vm.runInContext(html.slice(html.indexOf('function walletLimit('),html.indexOf('function accountCard(')),ctx)
 const s=structuredClone(snap)
 s.guardian_progress.rows[0]={id:'daily_loss',measurable:false}
 const a=D.fromApi(card,{...profile,firmRules:{dailyLoss:{base:'sod_balance'},overall:{base:'starting'},overallMode:'static',overallRef:'equity'}},s,closed,now)
 assert.equal(a.freshness,'fresh');assert.equal(a.balance,50000)
 assert.equal(a.positions.length,0);assert.equal(a.closed.length,1)
 assert.equal(a.rules[0].status,'unknown');assert.equal(a.limitAlerts,false)
 assert.match(ctx.walletLimit(a),/Overall drawdown remaining.*4000/)
 assert.equal(ctx.walletLimit({...a,freshness:'delayed'}),'')
})

test('ambiguous and estimated daily limits cannot turn into a confirmed risk meter',()=>{
 const [daily,overall]=snap.guardian_progress.rows
 for(const inputs of [[daily,daily],[{...daily,reference:{status:'estimated'}}],
    [{...daily,reference:{status:'verified',reset_conflict:true}}],
    [{...daily,reference:{reset_uncertain:true}}],[{...daily,counted_from:'sod_higher'}],
    [{...daily,unconfirmed_reason:'Deposit history missing'}]]){
   const a=D.fromApi(card,profile,{...snap,guardian_progress:{...snap.guardian_progress,rows:[...inputs,overall]}},closed,now)
   assert.equal(a.rules[0].status,'unknown')
   assert.equal(a.rules[0].remaining,null)
   assert.equal(a.rules[1].status,'within')
 }
})
test('missing or repeated tickets do not look like an empty or covered book',()=>{
 const item={id:'a',side:'BUY',symbol:'EURUSD',sl_price:'1.12',current_price:'1.15'}
 const read=positions=>D.fromApi(card,profile,{...snap,positions},closed,now).positions
 assert.equal(read([item,{...item,id:'b'}]).length,2)
 assert.equal(read([item,{...item,sl_price:null}]),null)
 assert.equal(read([{...item,id:''}]),null)
 assert.equal(read([]).length,0)
})
test('a repeated account or profile cannot double the portfolio during recovery',async()=>{
 const saved={connection_id:7,profile},old=D.fromApi(card,profile,snap,closed,now)
 for(const [cards,profiles] of [[[card,card],[saved]],[[card],[saved,saved]]]){
   const request=async path=>{
     if(path==='/auth/me')return {user:{id:'test'},accounts:[]}
     if(path.endsWith('?view=cards'))return {connections:cards.map(card=>({card}))}
     if(path==='/account-setup/profiles')return {profiles}
     return null
   }
   await assert.rejects(D.readWorkspace(request,{now:()=>now}),/Ambiguous account list/)
 }
 const stale=D.staleAccount(old)
 assert.equal(stale.balance,old.balance)
 assert.equal(stale.positions,null)
 assert.equal(stale.today,null)
})

test('risk cards explain independent failures without exporting broker text or estimates',()=>{
 const ctx=vm.createContext({esc:String,pill:()=>'',money:String})
 vm.runInContext(html.slice(html.indexOf('function rule(a,r)'),html.indexOf('function phaseProgress(')),ctx)
 const [daily,overall]=snap.guardian_progress.rows
 const read=(rows,meta={})=>D.fromApi(card,profile,{...snap,guardian_progress:{...snap.guardian_progress,rows,...meta}},closed,now)
 const reset={...daily,measurable:false,status:'unavailable',measurement_issue:'reset_missing'}
 const ledger={...overall,status:'unconfirmed',measurement_issue:'not_imported',unconfirmed_reason:'<private>'}
 const a=read([reset,ledger])
 assert.match(ctx.rule(a,a.rules[0]),/Confirm the daily reset/)
 assert.match(ctx.rule(a,a.rules[1]),/full account period/)
 assert.doesNotMatch(JSON.stringify(a.rules),/private|4000|2000/)
 assert.ok(a.rules.every(r=>r.status==='unknown'&&r.remaining===null&&r.limit===null))
 assert.equal(a.limitAlerts,false)
 assert.equal(read([reset,overall]).rules[1].remaining,4000)
 assert.equal(read([daily,ledger]).rules[0].remaining,100)
 for(const [code,match] of [['not_permitted',/linked key/],['opening_unknown',/opening date/],
   ['ledger_delayed',/catch up/],['opening_unidentified',/opening deposit/],['<private>',/history could not/]]){
   const b=read([daily,{...ledger,measurement_issue:code}])
   assert.match(ctx.rule(b,b.rules[1]),match)
   assert.doesNotMatch(ctx.rule(b,b.rules[1]),/private|4000/)
 }
 const late={...ledger,measurement_issue:'opening_unidentified',funding_issue:'cash_entries'}
 for(const [code,match] of [['cash_entries',/other balance entries/],['chronology',/funding before trading/],
   ['equity',/different drawdown/],['deposit_type',/standard deposit/],['balance',/closed trade results/],
   ['<private>',/opening deposit/],['matched',/opening deposit/]]){
   const b=read([daily,{...late,funding_issue:code}])
   assert.match(ctx.rule(b,b.rules[1]),match)
   assert.doesNotMatch(ctx.rule(b,b.rules[1]),/private|4000/)
   assert.equal(b.rules[1].remaining,null)
 }
 assert.doesNotMatch(read([daily,{...late,stale:true}]).rules[1].note,/other balance entries/)
 assert.doesNotMatch(read([daily,late],{connection_id:8}).rules[1].note||'',/other balance entries/)
 assert.equal(read([daily,{...overall,measurement_issue:'unknown'}]).rules[1].remaining,null)
 assert.match(read([{...daily,reference:{reset_conflict:true}},overall]).rules[0].note,/Check the reset/)
 assert.match(read([{...reset,measurement_issue:'daily_disabled'},overall]).rules[0].note,/unavailable/)
 for(const b of [read([reset,ledger],{connection_id:1}),read([reset,ledger],{server_time:'expired'}),
   read([reset,reset,ledger,ledger]),D.staleAccount(a)]){
   assert.ok(b.rules.every(r=>!r.note&&r.remaining===null))
 }
 assert.doesNotMatch(ctx.rule({...a,freshness:'delayed'},a.rules[1]),/full account period/)
})

test('earlier history is offered only for a current matched account with a bounded import',()=>{
 const s=structuredClone(snap)
 s.history.account_created_at='2026-11-01T00:00:00Z'
 s.history.requested_from='2026-12-01T00:00:00Z'
 s.guardian_progress.features={firm_reset:false}
 s.guardian_progress.rows[0]={id:'daily_loss',measurement_issue:'reset_missing'}
 const p={...profile,firmRules:{dailyLoss:{base:'sod_higher'}}}
 const read=(x=s,pr=p)=>D.fromApi(card,pr,x,closed,now)
 assert.equal(read().historyRecovery,'available')
 assert.match(read().rules[0].note,/reset is unconfirmed.*tracking is off/)
 assert.equal(read().rules[1].remaining,4000)
 assert.equal(D.staleAccount(read()).historyRecovery,null)
 assert.equal(read(s,{...p,type:'trial'}).historyRecovery,null)
 for(const patch of [{connection:{...card,id:8}},{connection:{...card,capabilities:{ledgers:false}}},
  {guardian_progress:{...s.guardian_progress,connection_id:8}},{history:{...s.history,account_created_at:null}},
  {history:{...s.history,coverage_status:'partial_gaps'}},{summary:{...s.summary,fetched_at:'stale'}}]){
   assert.equal(read({...s,...patch}).historyRecovery,null)
 }
 s.history.requested_from=s.history.account_created_at
 assert.equal(read().historyRecovery,null)
 s.guardian_progress.rows[1].measurement_issue='not_imported'
 assert.equal(read().historyRecovery,'available')
 s.guardian_progress.rows[1].measurement_issue='importing'
 assert.equal(read().historyRecovery,'pending')
})


test('entered daily threshold expires independently and never passes for automated evidence',()=>{
 const rec={...snap.guardian_progress.rows[0],dashboard_day:'2026-12-14',expires_at:'2026-12-14T20:00:00Z',
  counted_from:'sod_higher',equity_at:stamp,reference:{kind:'dashboard',source:'entered_threshold',status:'confirmed_manual'},
  alert_eligible:false,remaining:'1400',used:'100',floor:'48500',limit:'1500'}
 const read=(over={},meta={},account_alerts)=>D.fromApi(card,{...profile,type:'evaluation'},{...snap,account_alerts,guardian_progress:{
  ...snap.guardian_progress,features:{firm_reset:false},rows:[{...rec,...over},snap.guardian_progress.rows[1]],...meta}},closed,now)
 const a=read()
 const active={state:'personal',expires:new Date(Date.parse(stamp)+50000).toISOString()}
 const on=read({},{},active)
 assert.equal(on.limitAlerts,true)
 assert.equal(on.alertCoverage,'personal')
 assert.equal(D.staleAccount(on).limitAlerts,false)
 assert.equal(read({},{},{state:'off'}).alertCoverage,'off')
 assert.equal(read({},{},{...active,state:'verified'}).limitAlerts,false)
 assert.equal(read({},{},{...active,expires:stamp}).limitAlerts,false)
 assert.equal(read({},{connection_id:19},active).limitAlerts,false)
 assert.equal(read({stale:true},{},active).limitAlerts,false)
 assert.equal(a.rules[0].manual,true)
 assert.equal(a.rules[0].remaining,1400)
 assert.equal(D.staleAccount(a).rules[0].remaining,null)
 for(const b of [read({expires_at:stamp}),read({equity_at:'old'}),read({stale:true}),read({alert_eligible:true}),
   read({reference:{status:'verified'}}),read({},{connection_id:19}),read({},{features:{firm_reset:true}})]){
   assert.equal(b.rules[0].remaining,null)
 }
})

test('automatic display is scoped, expires at reset and never authorizes an alert',()=>{
 const ctx=vm.createContext({esc:String,pill:String,money:String,Date:class extends Date{static now(){return now}}})
 vm.runInContext(html.slice(html.indexOf('function rule(a,r)'),html.indexOf('function phaseProgress(')),ctx)
 const view={connection_id:7,server_time:stamp,currency:'USD',daily:'53.50',overall:'-20',clocks:[{label:'Account reset',at:new Date(now+61000).toISOString()}]}
 const read=(v,rows=[])=>D.fromApi(card,profile,{...snap,risk_snapshot:v,guardian_progress:{...snap.guardian_progress,rows}},closed,now)
 const a=read(view)
 assert.match(ctx.resetClocks(a),/00:01:01/)
 assert.match(ctx.rule(a,a.rules[0]),/53.5 left/)
 assert.match(ctx.rule(a,a.rules[1]),/20 past limit/)
 assert.equal(a.rules[0].remaining,null)
 assert.ok(!a.limitAlerts)
 assert.equal(D.staleAccount(a).riskSnapshot,null)
 for(const change of [{connection_id:9},{currency:'GBP'},{server_time:'wrong'}])assert.equal(read({...view,...change}).riskSnapshot,null)
 assert.equal(read({...view,clocks:[{label:'Reset',at:stamp}]}).riskSnapshot.daily,null)
 const trial=D.fromApi(card,{...profile,type:'trial'},{...snap,risk_snapshot:{...view,dynamic:true}},closed,now)
 assert.match(ctx.rule(trial,trial.rules[1]),/highest closed balance/)
 assert.ok(!trial.limitAlerts)
 const verified=read(view,snap.guardian_progress.rows)
 assert.match(ctx.rule(verified,verified.rules[0]),/100 left/)
})

test('advisory coverage requires explicit current server evidence and never verifies a limit',()=>{
 const at=new Date(now+50000).toISOString()
 const risk_snapshot={connection_id:7,server_time:stamp,currency:'USD',daily:'10',clocks:[{label:'Reset',at}]}
 const read=(over={},expires=at)=>D.fromApi(card,{...profile,type:'evaluation'},{...snap,
   account_alerts:{state:'advisory',expires},risk_snapshot:{...risk_snapshot,...over},
   guardian_progress:{...snap.guardian_progress,rows:[]}},closed,now)
 const a=read()
 assert.equal(a.alertCoverage,'advisory')
 assert.equal(a.limitAlerts,false)
 assert.equal(a.rules[0].remaining,null)
 assert.equal(D.staleAccount(a).alertCoverage,'waiting')
 for(const x of [{connection_id:8},{daily:null},{multiple_windows:true}])assert.equal(read(x).alertCoverage,'waiting')
 assert.equal(read({},stamp).alertCoverage,'waiting')
})

test('one published clock survives the earlier daily estimate expiry',()=>{
 const ctx=vm.createContext({esc:String,pill:String,money:String,Date:class extends Date{static now(){return now}}})
 vm.runInContext(html.slice(html.indexOf('function rule(a,r)'),html.indexOf('function phaseProgress(')),ctx)
 const view={connection_id:7,currency:'USD',server_time:stamp,daily:'297.15',overall:'504.99',
   reconciled_start:true,multiple_windows:true,clocks:[{label:'FundingPips published reset',at:'2026-12-14T22:00:00Z'}]}
 const read=end=>D.fromApi(card,profile,{...snap,risk_snapshot:{...view,daily_valid_until:end},
   guardian_progress:{...snap.guardian_progress,rows:[]}},closed,now)
 const a=read('2026-12-14T20:00:00Z')
 assert.match(ctx.rule(a,a.rules[0]),/297.15 left/)
 assert.match(ctx.rule(a,a.rules[1]),/504.99 left.*reconciled/)
 assert.equal((ctx.resetClocks(a).match(/data-risk-end/g)||[]).length,1)
 assert.doesNotMatch(ctx.resetClocks(a),/20:00 UTC/)
 for(const end of [stamp,'invalid',new Date(now).toISOString()]){
   const expired=read(end)
   assert.equal(expired.riskSnapshot.daily,null)
   assert.equal(expired.riskSnapshot.overall,504.99)
   assert.match(ctx.resetClocks(expired),/22:00 UTC/)
 }
})

test('FundingPips holds override otherwise fresh amounts, clocks and notifications',()=>{
 const view={connection_id:7,currency:'USD',server_time:stamp,clocks:[{label:'Reset',at:new Date(now+3600000).toISOString()}],daily:'200',overall:'999'}
 for(const evaluation_hold of ['not_passed','review','weekend']){
   const a=D.fromApi(card,{...profile,type:'evaluation'},{...snap,risk_snapshot:{...view,evaluation_hold},
     account_alerts:{state:'advisory',expires:new Date(now+10000).toISOString()}},closed,now)
   assert.equal(a.riskSnapshot.clocks.length,0)
   assert.equal(a.riskSnapshot.daily,null)
   assert.equal(a.riskSnapshot.overall,evaluation_hold==='weekend'?999:null)
   assert.equal(a.rules[0].remaining,null)
   assert.match(a.rules[0].note,/FundingPips/)
   assert.equal(a.alertCoverage,'waiting')
   assert.equal(a.limitAlerts,false)
   assert.equal(a.closed.length,1)
 }
})

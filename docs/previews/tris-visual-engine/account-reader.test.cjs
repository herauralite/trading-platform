const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const {createTRISReader,engine,workspace}=vm.runInNewContext([
 '../../../frontend/revision-2-1/workspace-data.js','visual-engine.js','account-reader.js'
].map(f=>fs.readFileSync(path.resolve(__dirname,f),'utf8')).join('\n')+'\n;({createTRISReader,engine:TRISVisualEngine,workspace:TaliRevisionData})');
const t=Date.UTC(2026,11,17,15),iso=n=>new Date(t-n).toISOString();
function fixture(){
 const card={id:3,account_key:'mtapi:3',masked_login:'••03',currency:'USD',status:'active'};
 const fresh={status:'fresh',is_stale:false,last_success_at:iso(0)};
 const history={requested_from:iso(62*86400000),requested_to:iso(0),coverage_status:'complete_for_requested_range',closed_entry_count:2,period_stats:{net_profit:'15.00'}};
 const snapshot={connection:{...card},history,background_refresh:{enabled:true,history_interval_seconds:120},summary:{fetched_at:iso(0)},freshness:{summary:fresh,closed_positions:{...fresh}}};
 const ledger={has_more:false,trades:[20,-5].map((net_profit,i)=>({entry_key:'mtapi:3:'+i,uid:String(i),side:'buy',symbol:i?'A':'B',net_profit,close_time:iso(60000+i*86400000)}))};
 const f={snapshot,history,ledger,card,time:t,key:card.account_key,epoch:1,ids:['1','1'],calls:[]};
 f.reader=createTRISReader({workspace,epoch:()=>f.epoch,selected:()=>f.key,now:()=>f.time,request:async url=>{
   f.calls.push(url);
   if(url==='/auth/me')return {user:{id:f.ids.shift()}};
   if(url.endsWith('?view=cards'))return {connections:[{card}]};
   if(url.endsWith('/3/snapshot?guardian=true&tz=UTC'))return snapshot;
   if(url.endsWith('/3/trades?limit=100'))return ledger;
   throw Error('unexpected request');
 }});
 return f;
}
test('authenticated contract, aggregate parity, UTC, expiry and all renderer envelopes',async()=>{
 const f=fixture(),get=await f.reader.load(),c=get(7);
 assert.equal(c.net,15);assert.equal(c.count,2);assert.equal(c.daily.at(-1).value,20);
 for(const id of Object.keys(engine.registry)){
   const v=engine.render(id,c);
   assert.ok(v.status==='ready'?v.scope===c.scope:!!v.reason,id);
 }
 assert.equal(engine.render('parallel',c).status,'unavailable');
 assert.equal(engine.render('payout',c).status,'unavailable');
 f.time+=60001;assert.throws(()=>get(7));
});
for(const [label,alter] of Object.entries({
 'no identity':f=>f.ids=[], 'rotated user':f=>f.ids[1]='2','wrong account':f=>f.snapshot.connection.id=4,
 'foreign row':f=>f.ledger.trades[1].entry_key='mtapi:4:1','unsupported currency':f=>f.card.currency='EUR',
 'stale history':f=>f.snapshot.freshness.closed_positions.is_stale=true,'stale snapshot':f=>f.snapshot.summary.fetched_at=iso(61000),
 'partial page':f=>f.ledger.has_more=true,'coverage gap':f=>f.history.coverage_status='partial_gaps',
 'duplicate':f=>f.ledger.trades[1]=f.ledger.trades[0], 'invalid close':f=>f.ledger.trades[1].close_time='bad',
 'missing net':f=>f.ledger.trades[0].net_profit=null,'wrong total':f=>f.history.period_stats.net_profit=200,
 'future':f=>f.history.requested_to=iso(-1000)
}))test(label,async()=>{const f=fixture();alter(f);await assert.rejects(f.reader.load());if(label==='no identity')assert.equal(f.calls.length,1)});
test('reject switched, invalidated and racing sessions',async()=>{
 for(const change of [f=>f.key='mtapi:4',f=>f.epoch++,f=>f.reader.invalidate()]){
  const f=fixture(),get=await f.reader.load();change(f);assert.throws(()=>get(7));
  const race=fixture(),pending=race.reader.load();change(race);await assert.rejects(pending);
 }
});
test('no implied zero for unverified earlier window',async()=>{
 const f=fixture();f.history.requested_from=iso(8*86400000);
 const get=await f.reader.load();assert.throws(()=>get(30));
 assert.equal(engine.render('dumbbell',get(7)).status,'unavailable');
});
test('compose multiple intents and resolve each title',()=>{
 assert.deepEqual([...engine.route('Compare my win rate by asset')],['horizontal-bar','comparison-table','donut','waffle']);
 for(const v of Object.values(engine.registry))assert.ok(engine.route('Show '+v.title).includes(v.id),v.id);
});

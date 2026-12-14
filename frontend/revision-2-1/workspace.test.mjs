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

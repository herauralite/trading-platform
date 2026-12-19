// Builds an offline, visibly synthetic review of the actual candidate renderer.
// Never copy the output into public/, dist/, a deployment or an authenticated website.
import fs from 'node:fs'
import path from 'node:path'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
const dir=path.dirname(fileURLToPath(import.meta.url))
const source=fs.readFileSync(path.join(dir,'index.html'),'utf8')
const out=process.argv[2]
if(!out)throw Error('Specify a private artifact output path')
const target=path.resolve(out)
if(/(?:^|[\\/])(public|dist)(?:[\\/]|$)/.test(target))throw Error('Never publish an offline review')
function offlineHarness(){
 const mem=new Map([['tali_session_token_v1','offline-review-session']])
 window.reviewStorage={getItem:k=>mem.get(k)??null,setItem:(k,v)=>mem.set(k,String(v)),removeItem:k=>mem.delete(k)}
 const date=new Date().toISOString().slice(0,10)
 const copy=x=>JSON.parse(JSON.stringify(x))
 const cards=[
 {id:7,account_key:'mtapi:7',masked_login:'…1001',broker_name:'Example funded',currency:'USD',status:'active'},
 {id:8,account_key:'mtapi:8',masked_login:'…1002',broker_name:'Example evaluation',currency:'USD',status:'active'}
 ]
 const profile=c=>({connection_id:c.id,profile:{status:'saved',firmRules:{dailyLoss:{base:'sod_balance'},dailyReset:'17:00',dailyResetZone:'America/New_York',overall:{base:'starting'},overallMode:'static',overallRef:'balance'},type:c.id===7?'master':'evaluation',size:{currency:'USD',amount:c.id===7?'10000':'50000'}}})
 let routine={enabled:true,date,activities:{prepare:null,plan:null,learn:null,reflect:null},consistency:{history:Array.from({length:28},(_,i)=>({date:new Date(Date.parse(date)-(27-i)*86400000).toISOString().slice(0,10),state:i===27?'today':'past',status:i===27||i%8===0?'none':i%5===0?'partial':'complete'}))}}
 let answer=null
 const preferences={archived:[],selected:null}
 // Keep the same fills throughout a preview session, including during simulated polls.
 const now=Date.now()
 const results=[80,-20,92,68,-25,132,-21,-34,121,13,94,-49,25,-10,92,65,-18,78,-53,-380]
 function trades(id){return results.map((v,i)=>{
   const symbol=['EURUSD','XAUUSD','US30'][i%3],entry=[1.1040,2500,42800][i%3],sign=i%2?-1:1
   const end=now-(results.length-1-i)*86400000
   return {entry_key:'mtapi:'+id+':example-'+i,position_id:String(i+1),symbol,side:sign===1?'BUY':'SELL',
    volume:id===7?'0.10':'0.20',open_price:String(entry),close_price:(entry+sign*v/[10000,10,1][i%3]).toFixed(i%3?2:5),
    net_profit:String(id===7?v:v*2),open_time:new Date(end-900000).toISOString(),close_time:new Date(end).toISOString()}
 })}
 function snapshot(id){
  const card=cards.find(c=>c.id===id),stamp=new Date().toISOString(),f={status:'fresh',is_stale:false,last_success_at:stamp,last_error:null},ts=trades(id)
  return {connection:card,summary:{balance:id===7?'10250':'50500',equity:id===7?'10250':'50500',fetched_at:stamp},server_time:stamp,background_refresh:{enabled:true},freshness:{summary:f,positions:f,pending_orders:f,closed_positions:f},history:{coverage_status:'complete_for_requested_range',closed_entry_count:ts.length,period_stats:{net_profit:String(ts.reduce((n,t)=>n+Number(t.net_profit),0))}},positions:[],pending_orders:[],guardian_progress:{connection_id:id,currency:'USD',server_time:stamp,daily_pnl:{day_end:new Date(Date.now()+86400000).toISOString(),status:'verified',value:id===7?'-380':'-760'},rows:[{id:'daily_loss',status:id===7?'near':'within',measurable:true,stale:false,remaining:id===7?'120':'1740',limit:id===7?'500':'2500'},{id:'overall_drawdown',status:'within',measurable:true,stale:false,remaining:id===7?'1000':'5000',limit:id===7?'1000':'5000'}]}}
 }
 const quiz=()=>({revision:answer?2:1,quizzes:{daily:{period:date,item:['example-lesson','Which action supports an intentional no-trade day?',['Increase position size','Respect the planned rest day','Trade to protect a streak']],...(answer?{result:answer}:{})}}})
 window.reviewFetch=async(url,opts={})=>{
  const u=new URL(url),p=u.pathname,m=opts.method||'GET',response=(body,status=200)=>({ok:status<300,status,json:async()=>copy(body)})
  if(u.origin!=='https://offline.invalid')return response({},403)
  if(opts.headers?.Authorization!=='Bearer offline-review-session')return response({},401)
  if(p==='/discipline/founder-access')return response({allowed:true})
  if(p==='/account-workspace/state')return response(preferences)
  if(m==='PUT'&&['/account-workspace/archive','/account-workspace/selection'].includes(p)){
   const {account,archived}=JSON.parse(opts.body)
   if(!cards.some(c=>c.account_key===account))return response({},404)
   if(p.endsWith('/archive')){
    preferences.archived=preferences.archived.filter(k=>k!==account)
    if(archived)preferences.archived.push(account)
    if(archived&&preferences.selected===account)preferences.selected=null
   }else if(!preferences.archived.includes(account))preferences.selected=account
   return response(preferences)
  }
  if(p==='/auth/me')return response({user:{telegram_user_id:'900000001',first_name:'Tali'},accounts:[]})
  if(p==='/connectors/matchtrader-api/connections'&&m==='GET')return response({service:{accepting_connections:false},connections:cards.map(card=>({card}))})
  if(p==='/account-setup/profiles')return response({profiles:cards.map(profile)})
  const match=p.match(/^\/connectors\/matchtrader-api\/connections\/(7|8)\/(snapshot|trades)$/)
  if(match)return response(match[2]==='snapshot'?snapshot(Number(match[1])):{has_more:false,trades:trades(Number(match[1]))})
  if(p==='/extension/news')return response({available:true,source:'Sample calendar',fetched_at:new Date().toISOString(),events:[{title:'Example economic release',time_et:'08:30 ET',currency:'USD',impact:'High'}]})
  if(p==='/discipline/today'){
   const done=Object.values(routine.activities).filter(Boolean).length
   routine.consistency.history.at(-1).status=done===4?'complete':done?'partial':'none'
   return response(routine)
  }
  if(p==='/challenges/companion'){
   if(m==='POST'){if(answer)return response({},409);const b=JSON.parse(opts.body);answer={correct:b.value==='1',why:'Rest days support the process. No trade is necessary.'};routine.activities.learn={at:new Date().toISOString()}}
   return response(quiz())
  }
  const step=p.match(/^\/discipline\/today\/(prepare|plan|reflect)$/)
  if(step&&m==='PUT'){const k=step[1],b=JSON.parse(opts.body),rev=routine[k]?.revision??0;if(b.date!==date||b.expected_revision!==rev)return response({},409);const {date:ignored,request_id,expected_revision,...data}=b;routine[k]={revision:rev+1,data};routine.activities[k]={at:new Date().toISOString()};return response(routine)}
  return response({},404)
 }
}
let html=source
html=html.replace(/content="default-src 'none';[^"]*"/, "content=\"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; frame-src 'none'; form-action 'none'; base-uri 'none'\"")
for(const file of ['workspace-data.js','review-data.js','visual-data.js']){
 const code=fs.readFileSync(path.join(dir,file),'utf8')
 html=html.replace('<script src="./'+file+'"></script>',()=>'<script>'+code+'</script>')
}
html=html.replace('<script src="./entry-data.js"></script>',()=>'<script>('+offlineHarness.toString()+')();</script>')
html=html.replace(/<title>[^<]*<\/title>/,'<title>TaliTrade — Revision 2.1 OFFLINE SAMPLE REVIEW</title>')
html=html.replace('<body>','<body><div role="status" style="background:#112131;color:#bed5e7;padding:7px 14px;text-align:center;font:500 12px system-ui"><b style="color:#ffc479">OFFLINE SAMPLE REVIEW</b> · Simulated accounts and saves · Never enter credentials · Reload to reset</div>')
const pattern=/<script>\n(\/\* TaliTrade adaptive workspace[\s\S]*?)<\/script>/
assert.ok(pattern.test(html),'candidate inline script not found')
html=html.replace(pattern,(_,code)=>{
 // The offline renderer has neither Telegram launch handling nor access to device sessions.
 const launch=code.indexOf('let verifiedLaunchSession=null;')
 const launchEnd=code.indexOf('\nif(founderPilot){',launch)
 assert.ok(launch>=0&&launchEnd>launch,'Mini App capture boundary changed')
 code=code.slice(0,launch)+'const telegramLaunch={recognized:false},verifiedLaunchSession=null;'+code.slice(launchEnd)
 const start=code.indexOf('function showSignInRequired('),end=code.indexOf('let syncBehindDialog=',start)
 const gate=code.indexOf('function denyFounder('),auth=code.indexOf('async function startSignIn(')
 assert.ok(start<gate&&gate<auth&&auth<end,'Founder request boundary changed')
 assert.ok(start>=0&&end>start,'entry functions changed')
 code=code.slice(0,start)+code.slice(gate,auth)+`function beginProfile(){openDialog('Offline review','<p>Editing provider rules is disabled in the offline preview.</p>')}
function showSignInRequired(){openDialog('Offline review','<p>This is a local sample. Reload the file to reset it.</p>')}
function startSignIn(){showSignInRequired()}
function beginOidc(){showSignInRequired()}
function restoreEntry(){return refreshWorkspace()}
function signOut(){reviewStorage.removeItem('tali_session_token_v1');invalidateWorkspace(null);showSignInRequired()}
function openConnectionForm(){openDialog('Add account','<p>Live onboarding is intentionally disabled in this offline sample. The candidate includes the gated Match-Trader form.</p>')}
`+code.slice(end)
 code=code.replace("const canonicalEntry=()=>TaliRevisionEntry.canonical(location);","const canonicalEntry=()=>true;")
 .replace("const founderPilot=location.pathname==='/founder-beta'||location.pathname==='/founder-beta/';","const founderPilot=true;")
 .replace("globalThis.TaliRevisionEntry?.initialPage(location.pathname)||'home'","'home'")
 .replace("const API_BASE='https://api.talitrade.com';","const API_BASE='https://offline.invalid';")
 .replace(/\blocalStorage\b|\bsessionStorage\b/g,'reviewStorage').replace(/\bfetch\(/g,'reviewFetch(')
 .replaceAll('navigator.onLine===false','false').replaceAll('navigator.onLine!==false','true')
 .replace('REPLACEMENT · QA','OFFLINE SAMPLE')
 .replace(/const canRemove=a=>.*?;/,'const canRemove=()=>false;')
 assert.ok(!/tgWebApp|window\.Telegram|TaliRevisionEntry|https:\/\/api\.talitrade\.com|telegram\.org|\bfetch\(/.test(code),'unexpected live path')
 return '<script>\n'+code+'</script>'
})
assert.ok(html.includes('const founderPilot=true;')&&html.includes('async function verifyFounder('))
assert.equal(html.match(/<style>[\s\S]*?<\/style>/)[0],source.match(/<style>[\s\S]*?<\/style>/)[0])
assert.ok(!/<script\s+src=|https:\/\/api\.talitrade\.com|https:\/\/telegram\.org|https:\/\/oauth\.telegram\.org/.test(html))
assert.ok(html.includes("connect-src 'none'")&&html.includes('OFFLINE SAMPLE REVIEW'))
fs.mkdirSync(path.dirname(target),{recursive:true})
fs.writeFileSync(target,html)
console.log('Built isolated review:',target)

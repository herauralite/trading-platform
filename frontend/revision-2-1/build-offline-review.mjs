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
 const profile=c=>({connection_id:c.id,profile:{status:'saved',type:c.id===7?'master':'evaluation',size:{currency:'USD',amount:c.id===7?'10000':'50000'}}})
 let routine={enabled:true,date,activities:{prepare:null,plan:null,learn:null,reflect:null},consistency:{history:[{date,state:'today',status:'partial'}]}}
 let answer=null
 function trades(id){return [120,-55,80,-35,65].map((v,i)=>({entry_key:'mtapi:'+id+':example-'+i,symbol:['EURUSD','XAUUSD','US30'][i%3],side:i%2?'SELL':'BUY',volume:'0.10',open_price:'1.1000',close_price:'1.1010',net_profit:String(id===7?v:v*2),close_time:new Date(Date.now()-(5-i)*86400000).toISOString()}))}
 function snapshot(id){
  const card=cards.find(c=>c.id===id),stamp=new Date().toISOString(),f={status:'fresh',is_stale:false,last_success_at:stamp,last_error:null},ts=trades(id)
  return {connection:card,summary:{balance:id===7?'10250':'50500',equity:id===7?'10240':'50520',fetched_at:stamp},server_time:stamp,background_refresh:{enabled:true},freshness:{summary:f,positions:f,pending_orders:f,closed_positions:f},history:{coverage_status:'complete_for_requested_range',closed_entry_count:ts.length,period_stats:{net_profit:String(ts.reduce((n,t)=>n+Number(t.net_profit),0))}},positions:[],pending_orders:[],guardian_progress:{connection_id:id,currency:'USD',server_time:stamp,daily_pnl:{day_end:new Date(Date.now()+86400000).toISOString(),status:'verified',value:id===7?'65':'130'},rows:[{id:'daily_loss',status:id===7?'near':'within',measurable:true,stale:false,remaining:id===7?'120':'2200',limit:id===7?'500':'2500'},{id:'overall_drawdown',status:'within',measurable:true,stale:false,remaining:id===7?'900':'4700',limit:id===7?'1000':'5000'}]}}
 }
 const quiz=()=>({revision:answer?2:1,quizzes:{daily:{period:date,item:['example-lesson','Which action supports an intentional no-trade day?',['Increase position size','Respect the planned rest day','Trade to protect a streak']],...(answer?{result:answer}:{})}}})
 window.reviewFetch=async(url,opts={})=>{
  const u=new URL(url),p=u.pathname,m=opts.method||'GET',response=(body,status=200)=>({ok:status<300,status,json:async()=>copy(body)})
  if(u.origin!=='https://offline.invalid')return response({},403)
  if(opts.headers?.Authorization!=='Bearer offline-review-session')return response({},401)
  if(p==='/auth/me')return response({user:{telegram_user_id:'900000001',first_name:'Sample trader'},accounts:[]})
  if(p==='/connectors/matchtrader-api/connections'&&m==='GET')return response({service:{accepting_connections:false},connections:cards.map(card=>({card}))})
  if(p==='/account-setup/profiles')return response({profiles:cards.map(profile)})
  const match=p.match(/^\/connectors\/matchtrader-api\/connections\/(7|8)\/(snapshot|trades)$/)
  if(match)return response(match[2]==='snapshot'?snapshot(Number(match[1])):{has_more:false,trades:trades(Number(match[1]))})
  if(p==='/extension/news')return response({available:true,source:'Sample calendar',fetched_at:new Date().toISOString(),events:[{title:'Example economic release',time_et:'08:30 ET',currency:'USD',impact:'High'}]})
  if(p==='/discipline/today')return response(routine)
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
for(const file of ['workspace-data.js','protection.js','membership.js','review-data.js','visual-data.js']){
 const code=fs.readFileSync(path.join(dir,file),'utf8')
 html=html.replace('<script src="./'+file+'"></script>',()=>'<script>'+code+'</script>')
}
html=html.replace('<script src="./entry-data.js"></script>',()=>'<script>('+offlineHarness.toString()+')();</script>')
html=html.replace('<title>TaliTrade — Revision 2.1 replacement candidate</title>','<title>TaliTrade — Revision 2.1 OFFLINE SAMPLE REVIEW</title>')
html=html.replace('<body>','<body><div role="status" style="position:sticky;top:0;z-index:10000;background:#422d13;color:#ffe7b2;padding:10px 16px;text-align:center;font:600 13px system-ui">OFFLINE SAMPLE REVIEW · All accounts, trades, lessons and saves are simulated · Never enter real credentials · Refresh resets the sample</div>')
const pattern=/<script>\n(\/\* TaliTrade adaptive workspace[\s\S]*?)<\/script>/
assert.ok(pattern.test(html),'candidate inline script not found')
html=html.replace(pattern,(_,code)=>{
 // The offline renderer has neither Telegram launch handling nor access to device sessions.
 const launch=code.indexOf('let verifiedLaunchSession=null;')
 const launchEnd=code.indexOf('\nif(founderPilot){',launch)
 assert.ok(launch>=0&&launchEnd>launch,'Mini App capture boundary changed')
 code=code.slice(0,launch)+'const telegramLaunch={recognized:false},verifiedLaunchSession=null;'+code.slice(launchEnd)
 const start=code.indexOf('function showSignInRequired('),end=code.indexOf('function renderSync(',start)
 assert.ok(start>=0&&end>start,'entry functions changed')
 code=code.slice(0,start)+`function showSignInRequired(){openDialog('Offline review','<p>This is a local sample. Reload the file to reset it.</p>')}
let syncBehindDialog=false;
function telegramAvatar(photo,initials){return initials}
async function entryRequest(path,{token,method,body}){const r=await reviewFetch(API_BASE+path,{headers:{Authorization:'Bearer '+token},method,body:JSON.stringify(body)});if(!r.ok)throw Object.assign(Error(),{status:r.status});return r.json()}
function startSignIn(){showSignInRequired()}
function beginOidc(){showSignInRequired()}
function restoreEntry(){return refreshWorkspace()}
function signOut(){reviewStorage.removeItem('tali_session_token_v1');invalidateWorkspace(null);showSignInRequired()}
function openConnectionForm(){openDialog('Add account','<p>Live onboarding is intentionally disabled in this offline sample. The candidate includes the gated Match-Trader form.</p>')}
`+code.slice(end)
 code=code.replace("const canonicalEntry=()=>TaliRevisionEntry.canonical(location);","const canonicalEntry=()=>true;")
 .replace("globalThis.TaliRevisionEntry?.initialPage(location.pathname)||'home'","'home'")
 .replace("const API_BASE='https://api.talitrade.com';","const API_BASE='https://offline.invalid';")
 .replace(/\blocalStorage\b|\bsessionStorage\b/g,'reviewStorage').replace(/\bfetch\(/g,'reviewFetch(')
 .replaceAll('navigator.onLine===false','false').replaceAll('navigator.onLine!==false','true')
 .replace('REPLACEMENT · QA','OFFLINE SAMPLE')
 assert.ok(!/tgWebApp|window\.Telegram|TaliRevisionEntry|https:\/\/api\.talitrade\.com|telegram\.org|\bfetch\(/.test(code),'unexpected live path')
 return '<script>\n'+code+'</script>'
})
assert.equal(html.match(/<style>[\s\S]*?<\/style>/)[0],source.match(/<style>[\s\S]*?<\/style>/)[0])
assert.ok(!/<script\s+src=|https:\/\/api\.talitrade\.com|https:\/\/telegram\.org|https:\/\/oauth\.telegram\.org/.test(html))
assert.ok(html.includes("connect-src 'none'")&&html.includes('OFFLINE SAMPLE REVIEW'))
fs.mkdirSync(path.dirname(target),{recursive:true})
fs.writeFileSync(target,html)
console.log('Built isolated review:',target)

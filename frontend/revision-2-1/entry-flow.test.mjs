// Actual candidate DOM, synthetic network only. No live auth or broker requests.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import jsdom from 'jsdom'
const {JSDOM,requestInterceptor}=jsdom
const html=fs.readFileSync(new URL('./index.html',import.meta.url),'utf8')
const scripts=new Set(['workspace-data.js','review-data.js','entry-data.js'])
const resources=requestInterceptor(req=>{
 const u=new URL(req.url),name=u.pathname.split('/').pop()
 if(u.origin==='https://www.talitrade.com'&&scripts.has(name))return new Response(fs.readFileSync(new URL('./'+name,import.meta.url)),{headers:{'Content-Type':'application/javascript'}})
 return new Response('',{status:404})
})
const config={canonicalLoginDomain:'www.talitrade.com',loginDomain:'www.talitrade.com',authMode:'oidc',oidcEnabled:true,oidcAuthorizeUrl:'https://oauth.telegram.org/auth',oidcClientId:'12345'}
const session='synthetic-session',brokerInput='x'.repeat(24)
const pause=ms=>new Promise(r=>setTimeout(r,ms))
async function until(fn){for(let i=0;i<150;i++){if(fn())return;await pause(20)}assert.fail('Timed out waiting for candidate state')}
function api(){
 const a={calls:[],allowed:true,connected:false,expired:false,balance:50000}
 a.fetch=async(url,opts={})=>{
  const u=new URL(url),path=u.pathname,method=opts.method||'GET'
  assert.equal(u.origin,'https://api.talitrade.com')
  a.calls.push({path,method})
  const reply=(body,status=200)=>({ok:status<300,status,json:async()=>body})
  if(path==='/auth/telegram/config')return reply(config)
  if(path==='/auth/telegram/oidc'){const b=JSON.parse(opts.body);assert.equal(b.nonce,'fixture-nonce');return reply({ok:true,access_token:session})}
  assert.equal(opts.headers.Authorization,'Bearer '+session)
  if(a.expired)return reply({},401)
  if(path==='/auth/me')return reply({user:{telegram_user_id:'900000001',first_name:'Synthetic'},accounts:[]})
  if(path==='/connectors/matchtrader-api/connections'){
   if(method==='POST'){assert.equal(JSON.parse(opts.body).token,brokerInput);a.connected=true;return reply({ok:true,card:{id:7,account_key:'mtapi:7',status:'active'}})}
   return reply({service:{accepting_connections:a.allowed},connections:a.connected?[{card:{id:7,account_key:'mtapi:7',masked_login:'1234',currency:'USD',status:'active',broker_name:'Synthetic'}}]:[]})
  }
  if(path.endsWith('/snapshot'))return reply({},503)
  if(path==='/account-setup/profiles')return reply({profiles:[]})
  if(path==='/extension/news')return reply({available:false})
  if(path==='/discipline/today')return reply({},404)
  return reply({},404)
 }
 return a
}
async function boot(a,{token=null,url='https://www.talitrade.com/app',callback=false}={}){
 const dom=new JSDOM(html,{url,runScripts:'dangerously',pretendToBeVisual:true,resources:{interceptors:[resources]},beforeParse(w){
  w.fetch=a.fetch;w.scrollTo=()=>{};w.HTMLElement.prototype.scrollIntoView=()=>{};
  if(token)w.localStorage.setItem('tali_session_token_v1',token)
  if(callback){w.sessionStorage.setItem('tali_revision_oidc_state','fixture-state');w.sessionStorage.setItem('tali_revision_oidc_nonce','fixture-nonce')}
 }})
 await new Promise(r=>dom.window.addEventListener('load',r))
 return dom.window
}
const q=(w,s)=>w.document.querySelector(s)
const title=w=>q(w,'#dialogTitle')?.textContent
const click=(w,s)=>{const b=q(w,s);assert.ok(b,s);b.click()}
test('unpublished noncanonical candidate cannot read stored credentials or contact API',async()=>{
 const a=api(),w=await boot(a,{token:session,url:'https://www.talitrade.com/revision-2-1/index.html'})
 try{await until(()=>title(w)==='Sign in required');assert.equal(a.calls.length,0);assert.equal(q(w,'[data-sign-in]'),null);assert.equal(q(w,'#connectAccountForm'),null)}finally{w.close()}
})
test('canonical entry loads configured Telegram button and no account calls before authentication',async()=>{
 const a=api(),w=await boot(a)
 try{await until(()=>q(w,'[data-sign-in]'));click(w,'[data-sign-in]');await until(()=>q(w,'[data-oidc-start]'));assert.deepEqual(a.calls.map(c=>c.path),['/auth/telegram/config'])}finally{w.close()}
})
test('OIDC callback exchanges once, removes fragment and validates issued session',async()=>{
 const a=api(),w=await boot(a,{callback:true,url:'https://www.talitrade.com/app#id_token=fixture-id&state=fixture-state'})
 try{await until(()=>w.eval('workspaceAccepted'));assert.equal(w.location.hash,'');assert.equal(w.sessionStorage.getItem('tali_revision_oidc_nonce'),null);assert.equal(w.localStorage.getItem('tali_session_token_v1'),session);assert.equal(a.calls.filter(c=>c.path==='/auth/telegram/oidc').length,1);assert.equal(a.calls[1].path,'/auth/me')}finally{w.close()}
})
test('OIDC mismatch clears fragment and never sends authentication request',async()=>{
 const a=api(),w=await boot(a,{callback:true,url:'https://www.talitrade.com/app#id_token=fixture-id&state=wrong'})
 try{await until(()=>q(w,'[data-sign-in]'));assert.equal(w.location.hash,'');assert.equal(a.calls.length,0);assert.equal(w.sessionStorage.getItem('tali_revision_oidc_state'),null)}finally{w.close()}
})
test('account form gate, explicit submission, server-owned account refresh and sign-out',async()=>{
 const a=api(),w=await boot(a,{token:session})
 try{
  await until(()=>w.eval('workspaceAccepted')&&!w.eval('workspaceBusy'));
  w.eval("page='accounts';render()");a.allowed=false;click(w,'[data-open="add"]');await until(()=>q(w,'#dialog').textContent.includes('unavailable for this session'));assert.equal(q(w,'#connectAccountForm'),null)
  a.allowed=true;w.eval("closeDialog();discoveryDialog()");await until(()=>q(w,'#connectAccountForm'));
  const form=q(w,'#connectAccountForm');form.elements.token.value=brokerInput;form.dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}))
  await until(()=>w.eval('accounts.some(a=>a.id==="mtapi:7")'));assert.equal(a.calls.filter(c=>c.method==='POST').length,1);
  assert.equal(form.elements.token.value,'');assert.ok(!w.document.documentElement.innerHTML.includes(brokerInput));
  assert.ok(!Object.values(w.localStorage).includes(brokerInput))
  w.eval('profileDialog()');click(w,'[data-sign-out]');await until(()=>q(w,'[data-sign-in]'));assert.equal(w.localStorage.getItem('tali_session_token_v1'),null);assert.equal(w.eval('accounts.length'),0);
 }finally{w.close()}
})

test('Discipline complete loop, rest day, private late reflection and concurrent draft protection',async()=>{
 const a=api(),base=a.fetch, date='2026-12-14', prior='2026-12-13';
 const state={enabled:true,date,timezone:'UTC',activities:{prepare:null,plan:null,learn:null,reflect:null},consistency:{history:[]},previous_day:{date:prior,reflect_open_until:date,activities:{prepare:{at:prior+'T10:00:00Z'},plan:{at:prior+'T11:00:00Z'},learn:{at:prior+'T12:00:00Z'},reflect:null},reflect:null}};
 let answer=null,denied=false;
 const clone=x=>JSON.parse(JSON.stringify(x));
 const quiz=()=>({revision:1,quizzes:{daily:{period:date,item:['daily-one','Choose a planned rest day',['One','Two','Three']],result:answer}}});
 a.fetch=async(url,opts={})=>{
  const path=new URL(url).pathname,method=opts.method||'GET',reply=(body,status=200)=>({ok:status<300,status,json:async()=>clone(body)});
  if(!path.startsWith('/discipline/')&&path!=='/challenges/companion')return base(url,opts);
  assert.equal(opts.headers.Authorization,'Bearer '+session);
  if(denied)return reply({},404);
  if(path==='/discipline/today')return reply(state);
  if(path==='/challenges/companion'){if(method==='POST'){assert.equal(JSON.parse(opts.body).period,date);answer={correct:false,why:'Learning participation counts.'};state.activities.learn={at:date+'T12:00:00Z'};}return reply(quiz());}
  const kind=path.split('/').pop(),body=JSON.parse(opts.body),target=body.date===date?state:state.previous_day;
  assert.ok(target===state||kind==='reflect');assert.equal(body.expected_revision,target[kind]?.revision??0);
  const {date:unused,request_id,expected_revision,...data}=body;
  target[kind]={revision:expected_revision+1,data};target.activities[kind]={at:date+'T13:00:00Z',source:target===state?'user':'user_late'};
  if(target!==state)target.reflected_late=true;
  return reply(state)
 };
 const w=await boot(a,{token:session});
 try{
  await until(()=>w.eval('workspaceAccepted&&!!routineState&&!workspaceBusy'));
  w.eval("page='discipline';render();loadReview({lesson:true})");await until(()=>w.eval('!!lessonState'));
  const form=k=>q(w,'form[data-routine="'+k+'"]');
  const put=(k,name,value)=>{const field=form(k).elements[name];field.value=value;field.dispatchEvent(new w.Event('input',{bubbles:true}));};
  const submit=async(k,done)=>{form(k).dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await until(()=>done()&&!w.eval('reviewBusy'))};
  put('prepare','intention','Wait for my setup');await submit('prepare',()=>!!state.activities.prepare);
  put('plan','dayType','rest');put('plan','notes','Intentional rest');await submit('plan',()=>!!state.activities.plan);
  form('learn').querySelector('input[value="0"]').checked=true;await submit('learn',()=>!!state.activities.learn);
  put('reflect','followed','Not applicable');put('reflect','lesson','Rest was intentional');await submit('reflect',()=>!!state.activities.reflect);
  assert.equal(w.eval('progress()'),4);assert.equal(state.plan.data.day_type,'rest');assert.equal(answer.correct,false);
  put('late-reflect','lesson','Yesterday was different');await submit('late-reflect',()=>!!state.previous_day.activities.reflect);
  assert.equal(state.previous_day.reflect.data.lesson,'Yesterday was different');assert.equal(state.reflect.data.lesson,'Rest was intentional');
  put('reflect','lesson','Unsaved local edit');state.reflect={revision:2,data:{lesson:'Other tab edit'}};
  await w.eval('loadReview({lesson:true})');assert.equal(w.eval('reviewConflict'),true);
  denied=true;await w.eval('loadReview({lesson:true})');assert.equal(w.eval('routineState'),null);assert.ok(!q(w,'#main').textContent.includes('Other tab edit'));assert.ok(!q(w,'#main').textContent.includes('Unsaved local edit'));
 }finally{w.close()}
})

test('founder beta denies non-owner before any account data and preserves normal session',async()=>{
 const a=api();a.fetch=async(url,opts={})=>{const path=new URL(url).pathname;a.calls.push({path});assert.equal(path,'/discipline/founder-access');return {ok:false,status:404,json:async()=>({})}};
 const w=await boot(a,{token:session,url:'https://www.talitrade.com/founder-beta'});
 try{await until(()=>title(w)==='Founder access unavailable');assert.equal(w.eval('accounts.length'),0);assert.equal(w.localStorage.getItem('tali_session_token_v1'),session);assert.deepEqual(a.calls.map(c=>c.path),['/discipline/founder-access'])}finally{w.close()}
})
test('founder beta revocation clears workspace without signing out ordinary app',async()=>{
 const a=api(),base=a.fetch;let allowed=true;
 a.connected=true;
 a.fetch=async(url,opts={})=>{const path=new URL(url).pathname;if(path==='/discipline/founder-access'){assert.equal(opts.headers.Authorization,'Bearer '+session);return {ok:allowed,status:allowed?200:404,json:async()=>({allowed})}}return base(url,opts)};
 const w=await boot(a,{token:session,url:'https://www.talitrade.com/founder-beta'});
 try{await until(()=>w.eval('workspaceAccepted&&accounts.length===1&&!workspaceBusy'));allowed=false;await w.eval('refreshWorkspace()');assert.equal(w.eval('accounts.length'),0);assert.equal(w.eval('routineState'),null);assert.equal(title(w),'Founder access unavailable');assert.equal(w.localStorage.getItem('tali_session_token_v1'),session)}finally{w.close()}
})

// Actual candidate DOM, synthetic network only. No live auth or broker requests.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import jsdom from 'jsdom'
const {JSDOM,requestInterceptor}=jsdom
const html=fs.readFileSync(new URL('./index.html',import.meta.url),'utf8')
const scripts=new Set(['workspace-data.js','protection.js','membership.js','visual-data.js','review-data.js','entry-data.js'])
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
async function boot(a,{token=null,url='https://www.talitrade.com/app',callback=false,fixture=html,sdk=null,returnUntil=null}={}){
 const dom=new JSDOM(fixture,{url,runScripts:'dangerously',pretendToBeVisual:true,resources:{interceptors:[resources]},beforeParse(w){
  w.fetch=a.fetch;w.scrollTo=()=>{};w.HTMLElement.prototype.scrollIntoView=()=>{};
  if(token)w.localStorage.setItem('tali_session_token_v1',token)
  if(sdk)w.Telegram={WebApp:{initData:sdk}}
  if(returnUntil)w.sessionStorage.setItem("tali_guardian_review_until",returnUntil)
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
 try{await until(()=>q(w,'[data-oidc-start]'));assert.equal(title(w),'Sign in with Telegram')
  assert.ok(q(w,'#shell').inert);assert.ok(q(w,'.portalPrivacy a[href="/privacy"]'))
  assert.equal(q(w,'#dialog [data-close]'),null)
  assert.deepEqual(a.calls.map(c=>c.path),['/auth/telegram/config'])}finally{w.close()}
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
  w.eval('profileDialog()');click(w,'[data-sign-out]');await until(()=>q(w,'[data-oidc-start]'));assert.equal(w.localStorage.getItem('tali_session_token_v1'),null);assert.equal(w.eval('accounts.length'),0);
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
  if(path==='/discipline/founder-access')return reply({allowed:true});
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
  const put=(k,name,value)=>{const field=form(k).querySelector('[name="'+name+'"][value="'+value+'"]')||form(k).elements[name];if(field.type==='radio')field.checked=true;else field.value=value;field.dispatchEvent(new w.Event('input',{bubbles:true}));};
  const submit=async(k,done)=>{form(k).dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await until(()=>done()&&!w.eval('reviewBusy'))};
  put('prepare','intention','No new positions');await submit('prepare',()=>!!state.activities.prepare);
  put('plan','dayType','rest');await submit('plan',()=>!!state.activities.plan);
  form('learn').querySelector('input[value="0"]').checked=true;await submit('learn',()=>!!state.activities.learn);
  put('reflect','followed','Not applicable');put('reflect','lesson','Observe only');await submit('reflect',()=>!!state.activities.reflect);
  assert.equal(w.eval('progress()'),4);assert.equal(state.plan.data.day_type,'rest');assert.equal(answer.correct,false);
  put('late-reflect','lesson','Yesterday was different');await submit('late-reflect',()=>!!state.previous_day.activities.reflect);
  assert.equal(state.previous_day.reflect.data.lesson,'Yesterday was different');assert.equal(state.reflect.data.lesson,'Observe only');
  put('reflect','lesson','Check limits first');state.reflect={revision:2,data:{lesson:'Other tab edit'}};
  await w.eval('loadReview({lesson:true})');assert.equal(w.eval('reviewConflict'),true);
  denied=true;await w.eval('loadReview({lesson:true})');assert.equal(w.eval('routineState'),null);assert.ok(!q(w,'#main').textContent.includes('Other tab edit'));assert.equal(w.eval('Object.keys(routineDrafts).length'),0);assert.equal(q(w,'#routine-reflect [name=lesson]:checked'),null);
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

async function founderSetup(status,options={}){
 const a=api(),base=a.fetch,puts=[],posts=[];
 let state=status;
 const card=()=>({id:7,account_key:'mtapi:7',masked_login:'…1234',currency:'USD',status:state,broker_name:options.cardBroker??options.detected?.broker??'Fixture'});
 a.fetch=async(url,opts={})=>{
  const path=new URL(url).pathname;
  const reply=(body,status=200)=>({ok:status<300,status,json:async()=>body});
  if(options.ordinary&&opts.method==='DELETE'){
   assert.equal(path,'/connectors/matchtrader-api/connections/7')
   assert.equal(opts.headers.Authorization,'Bearer '+session)
   options.removed=true;state=null;return reply({ok:true})
  }
  if(path==='/auth/me/avatar'&&options.avatar)return options.avatar(opts,reply)
  if(path==='/auth/me'&&options.photo)return reply({user:{telegram_user_id:'900000001',first_name:'Test',photo_url:options.photo},accounts:[]})
  if(path==='/discipline/founder-access')return options.ordinary||options.revoked?reply({},404):reply({allowed:true});
  if(path.endsWith('/connections')&&(opts.method||'GET')==='GET')return reply({service:{accepting_connections:true,async_rotation:!!options.jobs},connections:state?[{card:card(),pending_rotation_id:options.pending}]:[]});
  if(path==='/account-setup/profiles')return reply({profiles:options.listed?[{connection_id:7,version:1,profile:options.listed}]:[]});
  if(options.jobs&&path.endsWith('/rotate')){
    posts.push(path);
    const {token,rotation_id}=JSON.parse(opts.body);
    options.correct=token===brokerInput;
    options.pending=rotation_id;
    if(options.lost)throw Error('response lost');
    return reply({rotation_id,connection_id:7,status:'pending'},202)
  }
  if(options.jobs&&path.includes('/rotations/')){
    options.reads.push([path,opts.method,opts.body]);
    const status=options.jobs.shift()??'pending';
    if(options.wait)await options.wait;
    return reply({rotation_id:options.mismatch?'other':options.pending,connection_id:options.other?8:7,status,connection:{id:7,status:options.paused?'paused':'active'}})
  }
  if(path.endsWith('/connections')||path.endsWith('/rotate')){
    posts.push(path);assert.deepEqual(JSON.parse(opts.body),{token:brokerInput});
    if(options.reject)return reply({},409);
    state='active';
    return reply(path.endsWith('/rotate')?{ok:true,connection:{id:options.wrong?8:7,status:state}}:{ok:true,card:card()});
  }
  if(path==='/account-setup/connections/7'){
   if(opts.method==='PUT'){
    const body=JSON.parse(opts.body);puts.push(body);
    if(options.loseFirst&&puts.length===1)throw Error('response lost');
    if(options.conflict)return reply({},409);
    return reply({version:body.base_version+1,profile:body.profile});
   }
   if(options.profile)return reply({connection_id:7,version:options.version??1,profile:options.profile,detected:options.detected});
   return reply({connection_id:7,version:options.saved?1:0,profile:options.saved?{status:'saved'}:null,detected:options.detected});
  }
  return base(url,opts);
 };
 const w=await boot(a,{token:session,url:'https://www.talitrade.com'+(options.ordinary?'/app':'/founder-beta')});
 await until(()=>w.eval('workspaceAccepted&&!workspaceBusy'));
 return {w,posts,puts};
}
async function sendKey(w,s){
 click(w,s);await until(()=>q(w,'#connectAccountForm'));
 const f=q(w,'#connectAccountForm');
 if(q(w,'[data-firm-guide]')){
  assert.equal(w.document.querySelectorAll('[data-firm-guide]').length,5)
  f.elements.token.value=brokerInput
  click(w,'[data-firm-guide=other]')
  assert.equal(f.elements.token.value,'')
 }
 f.elements.token.value=brokerInput;f.requestSubmit();
 assert.equal(f.elements.token.value,'');
}
test('founder reconnect rotates the selected account, preserving an existing setup',async()=>{
 const {w,posts,puts}=await founderSetup('needs_reauth',{saved:true});
 try{
  await sendKey(w,'[data-link-id="mtapi:7"]');
  await until(()=>q(w,'#dialog').textContent.includes('Existing setup preserved'));
  assert.deepEqual(posts,['/connectors/matchtrader-api/connections/7/rotate']);assert.equal(puts.length,0);
  assert.ok(!w.document.documentElement.innerHTML.includes(brokerInput));
  assert.ok(!Object.values(w.localStorage).includes(brokerInput));
 }finally{w.close()}
});
for(const [name,opts,msg] of [['other login',{reject:true},'another login'],['wrong response',{wrong:true},'not confirmed']]){
 test('founder reconnect refuses '+name,async()=>{
  const {w,puts}=await founderSetup('needs_reauth',opts);
  try{await sendKey(w,'[data-link-id]');await until(()=>q(w,'#connectNotice')?.textContent.includes(msg));assert.equal(puts.length,0);assert.equal(q(w,'#linkRules'),null)}finally{w.close()}
 });
}
for(const funded of [false,true])test('first visit, reviewed '+(funded?'funded profile conflict':'evaluation rules'),async()=>{
 const {w,posts,puts}=await founderSetup(null,{conflict:funded});
 try{
  await sendKey(w,'[data-open="add"]');await until(()=>q(w,'#linkRules'));
  assert.deepEqual(posts,['/connectors/matchtrader-api/connections']);
  const f=q(w,'#linkRules'),fill=data=>{for(const [k,v] of Object.entries(data)){f.elements.namedItem(k).value=v;f.elements.namedItem(k).dispatchEvent(new w.Event('change',{bubbles:true}))}};
  fill({stage:funded?'funded':'2',size:'50000',count:'1'});
  if(!funded){f.requestSubmit();assert.match(f.textContent,/within your evaluation/);fill({count:'2'})}
  f.requestSubmit();assert.equal(title(w),'Set your limits');
  fill({target:'8',daily:'5',basis:'sod_higher',reset:'00:00',zone:'America/New_York',overall:'10',mode:'static',ref:'equity'});
  f.requestSubmit();assert.equal(title(w),'Review account');assert.equal(puts.length,0);
  assert.match(q(w,'#ruleSummary').textContent,/5,000/);
  // Compact summary: both groups are editable; the reset basis is spelled out.
  assert.ok(q(w,'#ruleSummary [data-edit-step="0"]')&&q(w,'#ruleSummary [data-edit-step="1"]'));
  assert.match(q(w,'#ruleSummary .resetBasis').textContent,/higher opening balance or equity at each reset, 00:00 America\/New_York/);
  click(w,'#ruleSummary [data-edit-step="1"]');assert.equal(title(w),'Set your limits');assert.equal(f.elements.daily.value,'5');
  f.requestSubmit();assert.equal(title(w),'Review account');
  click(w,'#linkRules [data-back]');assert.equal(title(w),'Set your limits');f.requestSubmit();assert.equal(title(w),'Review account');
  // Save is refused until the trader confirms limits and reset basis.
  f.requestSubmit();await pause(60);assert.equal(puts.length,0);assert.match(f.querySelector('[role=alert]').textContent,/Confirm that these limits/);
  assert.equal(w.document.activeElement,f.elements.confirmRules);
  f.elements.confirmRules.checked=true;
  f.requestSubmit();f.requestSubmit();await until(()=>puts.length===1);await pause(60);assert.equal(puts.length,1);
  const {profile,base_version}=puts[0];assert.equal(base_version,0);
  assert.equal(profile.type,funded?'master':'evaluation');assert.equal(profile.evaluation?.currentPhase,funded?undefined:2);
  assert.equal(profile.firmRules.dailyLoss.base,'sod_higher');assert.equal(profile.firmRules.overall.value,'10');
  assert.equal(puts[0].profile.status,'saved');assert.deepEqual(puts[0].profile.draft,{});
  if(funded){await until(()=>q(w,'#dialog').textContent.includes('changed elsewhere'));await pause(60);assert.equal(puts.length,1);assert.equal(q(w,'#linkRules'),null)}
  else{await until(()=>q(w,'#overlay').hidden);assert.equal(puts.length,1)
   assert.equal(w.eval('page'),'home');assert.equal(w.eval('selected'),'mtapi:7')
  }
 }finally{w.close()}
});
test('revoked founder access prevents token submission even with the reconnect sheet open',async()=>{
 const options={}, {w,posts,puts}=await founderSetup('needs_reauth',options);
 try{
  click(w,'[data-link-id]');await until(()=>q(w,'#connectAccountForm'));
  options.revoked=true;
  const form=q(w,'#connectAccountForm');form.elements.token.value=brokerInput;form.requestSubmit();
  await until(()=>title(w)==='Founder access unavailable');
  assert.equal(form.elements.token.value,'');assert.equal(posts.length,0);assert.equal(puts.length,0);
  assert.equal(w.eval('accounts.length'),0);
 }finally{w.close()}
});

test('refined founder course completes both paths locally without mutating the daily routine',async()=>{
 const a=api(),base=a.fetch,posts=[];
 a.fetch=async(url,opts={})=>{
  if(opts.method&&opts.method!=='GET')posts.push(new URL(url).pathname);
  if(new URL(url).pathname==='/discipline/founder-access')return {ok:true,status:200,json:async()=>({allowed:true})};
  return base(url,opts)
 };
 // Expose course data only in this synthetic DOM for the answer driver.
 const fixture=html.replace('return {curve:(data,c,i)=>','window.practiceFixture={course,getQuestion,round:()=>round};return {curve:(data,c,i)=>');
 const w=await boot(a,{token:session,url:'https://www.talitrade.com/founder-beta',fixture});
 const errors=[];w.addEventListener('error',e=>errors.push(e.message));
 try{
  await until(()=>w.eval('workspaceAccepted&&!workspaceBusy'));
  click(w,'#rail [data-page=learn]');
  const study=x=>click(w,'[data-study="'+x+'"]');
  const {course,getQuestion,round}=w.practiceFixture;
  assert.equal(course.length,14);
  let answers=0;
  for(let i=0;i<course.length;i++){
   if(i===7)study('chapter:1');
   study('start:'+i);
   while(round().queue.length){
    const key=round().queue[0],question=getQuestion(key);
    assert.ok(q(w,'.exercise'),key);
    if(question.kind==='dial'){
     const field=q(w,'#exerciseDial');field.value=String(question.answer);
     field.dispatchEvent(new w.Event('input',{bubbles:true}));
    }else if(question.kind==='order')question.order.forEach(k=>study('tile:'+k));
    else if(question.kind==='pair')question.pairs.forEach((_,k)=>{study('pair:0:'+k);study('pair:1:'+k)});
    else if(question.kind==='multi')question.answer.forEach(k=>study('pick:'+k));
    else{
     if(question.kind==='replay')for(let n=0;n<question.answer;n++)study('nextFrame');
     study('pick:'+question.answer);
    }
    study('grade');assert.equal(round().correct,true,key+' '+JSON.stringify(errors));
    study('advance');answers++;
   }
   assert.ok(q(w,'.results'),String(i));
   study('exit');
  }
  assert.equal(answers,60);
  assert.deepEqual(posts,[]);
  assert.deepEqual(errors,[]);
  w.eval('invalidateWorkspace(null)');
  assert.equal(q(w,'.school'),null)
 }finally{w.close()}
})

// ── Telegram Mini App launches (synthetic launch data; only the server can verify the signature) ──
const launchData=(id)=>new URLSearchParams({query_id:'AAEsynthetic',user:JSON.stringify({id,first_name:'Synthetic'}),auth_date:String(Math.floor(Date.now()/1000)),hash:'cd'.repeat(32)}).toString()
const launchUrl=(path,id)=>'https://www.talitrade.com'+path+'#tgWebAppData='+encodeURIComponent(launchData(id))+'&tgWebAppVersion=8.0&tgWebAppPlatform=ios'
function miniApi({founder=true,exchange='ok',me={}}={}){
 const a={calls:[]}
 a.fetch=async(url,opts={})=>{
  const u=new URL(url),path=u.pathname,auth=opts.headers?.Authorization||''
  a.calls.push({path,auth,body:opts.body||null,url:String(url)})
  const reply=(body,status=200)=>({ok:status<300,status,json:async()=>body})
  if(path==='/auth/telegram/config')return reply(config)
  if(path==='/auth/telegram/webapp'){
   if(exchange==='replayed')return reply({reason:'webapp_replayed'},401)
   const uid=JSON.parse(new URLSearchParams(JSON.parse(opts.body).init_data).get('user')).id
   return reply({ok:true,access_token:'mini-'+uid})
  }
  if(path==='/auth/me'){const uid=me[auth.replace('Bearer ','')]??(auth.startsWith('Bearer mini-')?auth.slice(12):null);return uid?reply({user:{telegram_user_id:uid,first_name:'Synthetic'},accounts:[]}):reply({},401)}
  if(path==='/discipline/founder-access')return founder?reply({allowed:true}):reply({},404)
  if(path==='/connectors/matchtrader-api/connections')return reply({service:{accepting_connections:false},connections:[]})
  if(path==='/extension/news')return reply({available:false})
  return reply({},404)
 }
 return a
}
const noLaunchLeak=(w,a)=>!w.location.href.includes('tgWebApp')&&!a.calls.some(c=>c.url.includes('tgWebApp')||c.url.includes('cdcdcd')||c.url.includes('init_data'))&&!JSON.stringify(Object.entries(w.localStorage)).includes('cdcdcd')&&!JSON.stringify(Object.entries(w.sessionStorage)).includes('cdcdcd')
test('founder Mini App launch signs in automatically and still requires the founder gate',async()=>{
 const a=miniApi(),w=await boot(a,{url:launchUrl('/founder-beta',900000001)})
 try{
  await until(()=>w.eval('workspaceAccepted'));
  assert.equal(w.localStorage.getItem('tali_session_token_v1'),'mini-900000001')
  const paths=a.calls.map(c=>c.path);assert.equal(paths.filter(p=>p==='/auth/telegram/webapp').length,1)
  assert.ok(paths.indexOf('/discipline/founder-access')>paths.indexOf('/auth/telegram/webapp'))
  assert.ok(noLaunchLeak(w,a))
 }finally{w.close()}
})
test('non-founder Mini App launch is denied by the server gate with no workspace data',async()=>{
 const a=miniApi({founder:false}),w=await boot(a,{url:launchUrl('/founder-beta',900000002)})
 try{await until(()=>title(w)==='Founder access unavailable');assert.equal(w.eval('accounts.length'),0);assert.ok(!a.calls.some(c=>c.path.startsWith('/connectors/')));assert.ok(noLaunchLeak(w,a))}finally{w.close()}
})
for(const [who,prior] of [['another user','900000003'],['the same user','900000001']])test('Mini App launch never uses a prior session ('+who+') before server verification',async()=>{
 let release;const a=miniApi({me:{[session]:prior}}),base=a.fetch
 a.fetch=async(url,opts={})=>{if(new URL(url).pathname==='/auth/telegram/webapp'&&!release){const held=new Promise(r=>{release=r});a.calls.push({path:'/auth/telegram/webapp',auth:opts.headers?.Authorization||'',url:String(url)});await held;a.calls.pop()}return base(url,opts)}
 const w=await boot(a,{token:session,url:launchUrl('/founder-beta',900000001)})
 try{
  await until(()=>typeof release==='function');
  assert.equal(w.localStorage.getItem('tali_session_token_v1'),null);assert.equal(w.eval('workspaceAccepted'),false);assert.equal(w.eval('accounts.length'),0)
  assert.deepEqual(a.calls.map(c=>c.path),['/auth/telegram/webapp']);assert.ok(!a.calls.some(c=>c.auth))
  assert.equal(title(w),'Sign in required');assert.ok(!w.location.href.includes('tgWebApp'))
  release();await until(()=>w.eval('workspaceAccepted'))
  assert.equal(w.localStorage.getItem('tali_session_token_v1'),'mini-900000001');assert.ok(!a.calls.some(c=>c.auth==='Bearer '+session))
 }finally{w.close()}
})
const big='user='+encodeURIComponent('{"id":900000001}')+'&pad='+'x'.repeat(4200)+'&hash='+'cd'.repeat(32)
for(const path of ['/founder-beta','/app'])for(const [label,fragment] of [
 ['missing data','#tgWebAppVersion=8.0&tgWebAppPlatform=ios'],
 ['malformed data only','#tgWebAppData='+encodeURIComponent('user=%7B%7D&hash=nothex')],
 ['duplicate data','#tgWebAppData='+encodeURIComponent(launchData(900000001))+'&tgWebAppData='+encodeURIComponent(launchData(900000003))],
 ['duplicate hash','#tgWebAppData='+encodeURIComponent(launchData(900000001)+'&hash='+'ab'.repeat(32))],
 ['oversized data','#tgWebAppData='+encodeURIComponent(big)],
])test(path+' '+label+' with a prior session: nothing restored, scrubbed, reopen guidance',async()=>{
 const a=miniApi({me:{[session]:'900000003'}}),w=await boot(a,{token:session,url:'https://www.talitrade.com'+path+fragment})
 try{
  await until(()=>q(w,'#dialog')?.textContent.includes('open it again from the TaliTrade bot'))
  await pause(150)
  assert.deepEqual(a.calls,[]);assert.equal(w.localStorage.getItem('tali_session_token_v1'),null);assert.equal(w.eval('workspaceAccepted'),false)
  assert.ok(!w.location.href.includes('tgWebApp'),w.location.href);assert.equal(q(w,'[data-miniapp-retry]'),null)
  if(path==='/founder-beta')assert.ok(q(w,'#dialog a[href="/app"]'));else{assert.ok(q(w,'[data-sign-in]'));click(w,'[data-sign-in]');await until(()=>q(w,'[data-oidc-start]'));assert.deepEqual(a.calls.map(c=>c.path),['/auth/telegram/config'])}
 }finally{w.close()}
})
test('Mini App network failure offers a safe retry and never restores the prior session',async()=>{
 let n=0;const a=miniApi({me:{[session]:'900000003'}}),base=a.fetch
 a.fetch=async(url,opts={})=>{if(new URL(url).pathname==='/auth/telegram/webapp'&&++n===1){a.calls.push({path:'/auth/telegram/webapp',auth:'',url:String(url)});throw new TypeError('Failed to fetch')}return base(url,opts)}
 const w=await boot(a,{token:session,url:launchUrl('/founder-beta',900000001)})
 try{
  await until(()=>q(w,'[data-miniapp-retry]'));assert.equal(w.localStorage.getItem('tali_session_token_v1'),null);assert.ok(!a.calls.some(c=>c.auth))
  click(w,'[data-miniapp-retry]');await until(()=>w.eval('workspaceAccepted'));assert.equal(w.localStorage.getItem('tali_session_token_v1'),'mini-900000001')
 }finally{w.close()}
})
test('replayed Mini App launch shows a clear way forward and no data',async()=>{
 const a=miniApi({exchange:'replayed'}),w=await boot(a,{url:launchUrl('/founder-beta',900000001)})
 try{await until(()=>q(w,'#dialog')?.textContent.includes('open it again from Telegram'));assert.equal(w.localStorage.getItem('tali_session_token_v1'),null);assert.equal(q(w,'[data-miniapp-retry]'),null);assert.ok(q(w,'#dialog a[href="/app"]'));assert.ok(!a.calls.some(c=>c.path.startsWith('/connectors/')||c.path==='/discipline/founder-access'))}finally{w.close()}
})
test('Mini App launch helpers reject malformed data and strip only Telegram parameters',()=>{
 const E=globalThis.TaliRevisionEntry??(()=>{const ctx={};new Function('globalThis',fs.readFileSync(new URL('./entry-data.js',import.meta.url),'utf8'))(ctx);return ctx.TaliRevisionEntry})()
 assert.equal(E.telegramLaunch('#tgWebAppData='+encodeURIComponent('user=%7B%7D&hash=zz')).initData,'')
 assert.equal(E.telegramLaunch('#tgWebAppData=a&tgWebAppData=b').initData,'')
 assert.equal(E.telegramLaunch('#tgWebAppVersion=6.0').recognized,true);assert.equal(E.telegramLaunch('#tgWebAppData=bad').recognized,true);assert.equal(E.telegramLaunch('#other=1').recognized,false)
 assert.equal(E.withoutTelegramLaunch('#tgWebAppData=x&tgWebAppVersion=8&keep=1'),'#keep=1')
 assert.equal(E.webAppFailure(401,'webapp_stale').retry,false);assert.equal(E.webAppFailure(0).retry,true)
})

// ── Revision 2.1 onboarding: returning traders, verified facts, deferral, motion, mobile ──
const detected={source:'Match-Trader',broker:'Fixture Broker',masked_login:'…1234',currency:'USD',reported_account_type:'DEMO',balance:'50123.45',equity:'50100.00',observed_at:new Date().toISOString(),not_supplied:['starting_size','evaluation_or_funded','evaluation_phase','profit_target','loss_limits','payout_rules']}
const draft={schema_version:1,status:'in_progress',draft:{stage:'2',count:'2',size:'100000',daily:'4'},done:{},resume:{flow:'basics',step:'account'}}
const savedProfile={schema_version:1,status:'saved',type:'evaluation',size:{amount:'100000',currency:'USD'},evaluation:{phaseCount:2,currentPhase:1,phaseTarget:{unit:'percent',value:'8',base:'starting'}},
 firmRules:{dailyLoss:{unit:'percent',value:'5',base:'sod_balance'},dailyReset:'17:00',dailyResetZone:'America/New_York',overall:{unit:'percent',value:'10',base:'starting'},overallMode:'static',overallRef:'balance'},personal:{style:'Swing'},done:{basics:true,firm:true,phase:true}}
test('first visit shows verified broker facts and asks only what the broker cannot supply, with no assumed rules',async()=>{
 const {w}=await founderSetup('active',{profile:null,version:0,detected});
 try{
  w.eval('page="accounts";render()');click(w,'[data-profile-id="mtapi:7"]');await until(()=>q(w,'#linkRules'));
  const v=q(w,'.verifiedCard');assert.match(v.textContent,/Verified by Match-Trader/);assert.match(v.textContent,/Fixture Broker/);assert.match(v.textContent,/…1234/);assert.match(v.textContent,/Demo/);assert.match(v.textContent,/50,123\.45/)
  assert.match(v.querySelector('summary').textContent,/Provider Fixture Broker.*Login …1234.*Currency USD.*Account kind Demo/)
  assert.equal(v.open,false)
  assert.match(v.textContent,/does not report your starting size, stage, target or loss limits/)
  const f=q(w,'#linkRules');for(const k of ['stage','count','size','target','daily','basis','reset','zone','overall','mode','ref'])assert.equal(f.elements.namedItem(k).value,'',k+' is never prefilled')
  f.requestSubmit();assert.equal(title(w),'Where are you now?');assert.equal(f.elements.stage.getAttribute('aria-invalid'),'true');assert.match(f.querySelector('[role=alert]').textContent,/Finish later/)
  assert.match(q(w,'#setupLive').textContent,/Step 2 of 4/)
 }finally{w.close()}
})
test('unsaved accounts are clearly marked as without limit protection',async()=>{
 for(const [listed,label,action] of [[null,'Rules not set','Set up account'],[draft,'Setup in progress','Continue setup']]){
  const {w}=await founderSetup('active',{listed});
  try{w.eval('page="accounts";render()');const card=q(w,'.accountcard');assert.match(card.textContent,new RegExp(label));assert.match(card.textContent,/Limit protection unavailable/);assert.equal(q(w,'[data-profile-id="mtapi:7"]').textContent,action)}finally{w.close()}
 }
 const {w}=await founderSetup('active',{listed:savedProfile});
 try{w.eval('page="accounts";render()');assert.doesNotMatch(q(w,'.accountcard').textContent,/Limit protection unavailable/);assert.equal(q(w,'[data-profile-id="mtapi:7"]').textContent,'Review rules')}finally{w.close()}
})
test('returning trader resumes a saved draft at the first missing step with earlier answers kept',async()=>{
 const {w,puts}=await founderSetup('active',{profile:draft,version:3,detected,listed:draft});
 try{
  w.eval('page="accounts";render()');click(w,'[data-profile-id="mtapi:7"]');await until(()=>q(w,'#linkRules'));
  const f=q(w,'#linkRules');assert.equal(title(w),'Set your limits');assert.equal(f.elements.daily.value,'4');assert.equal(f.elements.size.value,'100000');
  assert.equal(f.elements.basis.value,'');assert.equal(f.elements.zone.value,'')
  f.elements.target.value='8';f.elements.target.dispatchEvent(new w.Event('input',{bubbles:true}))
  click(w,'[data-defer]');await until(()=>puts.length===1);
  assert.equal(puts[0].base_version,3);assert.equal(puts[0].profile.status,'in_progress');assert.deepEqual(puts[0].profile.draft,{stage:'2',count:'2',size:'100000',target:'8',daily:'4'})
  assert.ok(!JSON.stringify(puts[0]).includes(brokerInput));assert.equal(puts[0].profile.firmRules,undefined)
  await until(()=>q(w,'#overlay').hidden)
  assert.ok(!JSON.stringify(Object.entries(w.localStorage)).includes('100000'),'progress is not written to browser storage')
 }finally{w.close()}
})
test('finish later with nothing entered saves nothing',async()=>{
 const {w,puts}=await founderSetup('active',{profile:null,version:0});
 try{w.eval('page="accounts";render()');click(w,'[data-profile-id="mtapi:7"]');await until(()=>q(w,'#linkRules'));click(w,'[data-defer]');await until(()=>q(w,'#overlay').hidden);await pause(60);assert.equal(puts.length,0)}finally{w.close()}
})
test('deferral conflict and failure keep answers and never overwrite',async()=>{
 const {w,puts}=await founderSetup('active',{profile:draft,version:3,conflict:true});
 try{w.eval('page="accounts";render()');click(w,'[data-profile-id="mtapi:7"]');await until(()=>q(w,'#linkRules'));click(w,'[data-defer]');await until(()=>q(w,'#dialog').textContent.includes('changed elsewhere'));assert.equal(puts.length,1)}finally{w.close()}
})
test('saved rules open as a compact summary; editing keeps other saved details and needs confirmation',async()=>{
 const {w,puts}=await founderSetup('active',{profile:savedProfile,version:5,detected,listed:savedProfile});
 try{
  w.eval('page="accounts";render()');click(w,'[data-profile-id="mtapi:7"]');await until(()=>q(w,'[data-setup-edit]'));
  assert.equal(title(w),'Account rules');assert.match(q(w,'#dialog').textContent,/Phase 1 of 2/);assert.match(q(w,'#dialog').textContent,/17:00 · America\/New_York/);assert.doesNotMatch(q(w,'#dialog').textContent,/Not set/)
  click(w,'[data-setup-edit]');await until(()=>q(w,'#linkRules'));assert.equal(title(w),'Review account');
  const f=q(w,'#linkRules');assert.equal(q(w,'[data-defer]').textContent,'Cancel');
  click(w,'#ruleSummary [data-edit-step="1"]');f.elements.daily.value='4';f.elements.daily.dispatchEvent(new w.Event('input',{bubbles:true}));f.requestSubmit();
  assert.match(q(w,'#ruleSummary').textContent,/4%/);f.requestSubmit();await pause(40);assert.equal(puts.length,0)
  f.elements.confirmRules.checked=true;f.requestSubmit();await until(()=>puts.length===1)
  const {profile,base_version}=puts[0];assert.equal(base_version,5);assert.equal(profile.firmRules.dailyLoss.value,'4');assert.deepEqual(profile.personal,{style:'Swing'});assert.equal(profile.status,'saved');assert.equal(profile.resume,undefined)
 }finally{w.close()}
})
test('cancel while editing saved rules changes nothing',async()=>{
 const {w,puts}=await founderSetup('active',{profile:savedProfile,version:5});
 try{w.eval('page="accounts";render()');click(w,'[data-profile-id="mtapi:7"]');await until(()=>q(w,'[data-setup-edit]'));click(w,'[data-setup-edit]');await until(()=>q(w,'#linkRules'));click(w,'[data-defer]');await pause(60);assert.equal(puts.length,0);assert.ok(q(w,'#overlay').hidden)}finally{w.close()}
})
test('reconnect shows the same-login identity and resumes setup progress afterwards',async()=>{
 const {w,posts}=await founderSetup('needs_reauth',{profile:draft,version:2,listed:draft});
 try{
  click(w,'[data-link-id="mtapi:7"]');await until(()=>q(w,'#connectAccountForm'));
  assert.match(q(w,'#dialog').textContent,/Same login only/);assert.match(q(w,'#dialog').textContent,/setup progress stay in place/)
  const f=q(w,'#connectAccountForm');
 if(q(w,'[data-firm-guide]')){
  assert.equal(w.document.querySelectorAll('[data-firm-guide]').length,5)
  f.elements.token.value=brokerInput
  click(w,'[data-firm-guide=other]')
  assert.equal(f.elements.token.value,'')
 }
 f.elements.token.value=brokerInput;f.requestSubmit();
  await until(()=>q(w,'#linkRules'));assert.deepEqual(posts,['/connectors/matchtrader-api/connections/7/rotate']);assert.equal(title(w),'Set your limits')
  assert.ok(!w.document.documentElement.innerHTML.includes(brokerInput));assert.ok(!Object.values(w.localStorage).includes(brokerInput))
 }finally{w.close()}
})
test('onboarding motion is subtle and fully disabled for reduced motion',()=>{
 const css=[...html.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map(m=>m[1]).join('\n')
 const block=css.slice(css.indexOf('#linkRules [aria-invalid'),css.indexOf('#tv-studio'))
 const outside=block.replace(/@media\(prefers-reduced-motion:no-preference\)\{(?:[^{}]|\{[^{}]*\})*\}/g,'')
 assert.doesNotMatch(outside,/animation|transition/,'every onboarding animation sits behind prefers-reduced-motion: no-preference')
 for(const m of block.matchAll(/animation:stepIn ([.\d]+)s/g))assert.ok(Number(m[1])<=0.3)
 assert.match(block,/@media\(max-width:420px\)\{#linkRules \.linkFoot/)
})

test('editing saved limits preserves unrelated resumable work',async()=>{
 const {w}=await founderSetup('active',{profile:savedProfile,version:5})
 try{
  const S=w.TaliRevisionEntry.setup,p={...savedProfile,draft:{cycleAfter:'next'},resume:{flow:'cycle',step:'when'}}
  const out=S.profile(S.values(p,'USD'),'USD',p)
  assert.deepEqual(out.resume,p.resume);assert.deepEqual(out.draft,p.draft)
 }finally{w.close()}
})
test('legacy work in progress is never replaced by the smaller rules form',async()=>{
 const {w,puts}=await founderSetup('active',{profile:{...draft,personal:{style:'Swing'}},version:3})
 try{w.eval('page="accounts";render()');click(w,'[data-profile-id="mtapi:7"]');await until(()=>q(w,'#dialog').textContent.includes('original dashboard'));assert.equal(q(w,'#linkRules'),null);assert.equal(puts.length,0)}finally{w.close()}
})
test('a lost deferral response retries with the same save identifier',async()=>{
 const {w,puts}=await founderSetup('active',{profile:draft,version:3,loseFirst:true})
 try{w.eval('page="accounts";render()');click(w,'[data-profile-id="mtapi:7"]');await until(()=>q(w,'#linkRules'));click(w,'[data-defer]');await until(()=>q(w,'#dialog').textContent.includes('Progress not saved'));click(w,'[data-defer]');await until(()=>puts.length===2);assert.deepEqual(puts[1],puts[0])}finally{w.close()}
})

test('a stale launch helper and a later cross-tab token cannot restore another account',async()=>{
 const a=miniApi(),fixture=html.replace('const telegramLaunch=(()=>{','window.TaliRevisionEntry={canonical:()=>true};const telegramLaunch=(()=>{')
 const w=await boot(a,{fixture,url:launchUrl('/founder-beta',900000001),token:session})
 try{
  assert.equal(w.location.hash,'');assert.equal(w.localStorage.getItem('tali_session_token_v1'),null)
  w.localStorage.setItem('tali_session_token_v1','foreign')
  w.dispatchEvent(new w.StorageEvent('storage',{key:'tali_session_token_v1'}))
  w.dispatchEvent(new w.Event('online'));await pause(100)
  assert.equal(w.eval('workspaceAccepted'),false);assert.deepEqual(a.calls,[])
 }finally{w.close()}
})

// ── Published firm rules, quick choices and the simulated key guide (synthetic data only) ──
const fpDetected={source:'Match-Trader',broker:'FundingPips',masked_login:'…1234',currency:'USD',reported_account_type:'DEMO',balance:'101234.56',equity:'101200.00',observed_at:new Date().toISOString()}
const tap=(w,s)=>{click(w,'#linkRules '+s)}
const visibleFields=w=>[...w.document.querySelectorAll('#linkRules .linkGrid:not([hidden]) label:not([hidden]) :is(input,select)')].filter(e=>!e.disabled).map(e=>e.name)
async function openSetup(opts={}){
 const r=await founderSetup('active',{profile:null,version:0,detected:fpDetected,...opts});
 r.w.eval('page="accounts";render()');click(r.w,'[data-profile-id="mtapi:7"]');await until(()=>q(r.w,'#linkRules #quickRules button'));
 return r
}
test('published presets are sourced, dated and keep Standard and Pro apart',()=>{
 const ctx={};new Function('globalThis',fs.readFileSync(new URL('./entry-data.js',import.meta.url),'utf8'))(ctx);const S=ctx.TaliRevisionEntry.setup
 const fp=S.presets.fundingpips,st=fp.programs['2step_standard'],pro=fp.programs['2step_pro']
 assert.equal(fp.checked,'2026-12-19');assert.match(st.source,/^https:\/\/help\.fundingpips\.com\//);assert.match(pro.source,/^https:\/\/help\.fundingpips\.com\//);assert.notEqual(st.source,pro.source)
 assert.deepEqual([st.targets,st.daily,st.overall,st.mode,st.basis],[{1:'8',2:'5'},['3','5'],'10','static','sod_higher'])
 assert.deepEqual([pro.targets,pro.daily,pro.overall,pro.mode,pro.basis],[{1:'6',2:'6'},['3'],'6','static','sod_higher'])
 const base={stage:'1',size:'100000',firm:'fundingpips',program:'2step_pro',reset:'',zone:'',ref:''}
 const p=S.applyPreset(base);assert.deepEqual([p.target,p.daily,p.overall,p.count],['6','3','6','2']);assert.equal(p.reset,'');assert.equal(p.zone,'');assert.equal(p.ref,'lower');assert.deepEqual(S.unverified(p),['reset'])
 const s1=S.applyPreset({...base,program:'2step_standard'});assert.equal(s1.daily,'','Standard daily depends on the checkout choice');assert.deepEqual(S.presetQuestions({...base,program:'2step_standard'}),['variant'])
 assert.equal(S.applyPreset({...base,program:'2step_standard',variant:'daily_5',stage:'2'}).target,'5')
 const funded=S.applyPreset({...base,stage:'funded'});assert.equal(funded.daily,undefined);assert.equal(funded.overall,undefined)
 assert.equal(S.presetMatches({...p,reset:'17:00',zone:'UTC',ref:'equity'}),null)
 assert.equal(S.presetMatches({...p,daily:'4'}),null,'edited values are the trader’s own')
 assert.equal(S.firmHint({broker_name:'Funding Pips Ltd'},{}),'fundingpips');assert.equal(S.firmHint({broker_name:'Other'},{platform_host:'mtr.example'}),'')
 const saved=S.profile({...p,reset:'17:00',zone:'UTC',ref:'lower'},'USD',null)
 assert.deepEqual(saved.preset,{firm:'fundingpips',program:'2step_pro',version:'2026-12-19'});assert.equal(saved.size.amount,'100000')
 const back=S.values(saved,'USD');assert.equal(back.program,'2step_pro');assert.equal(back.firm,'fundingpips')
})
test('FundingPips Pro: suggested firm, three taps, only missing essentials, explicit confirmation, one save',async()=>{
 const {w,puts}=await openSetup()
 try{
  assert.equal(q(w,'#linkRules [data-firm="fundingpips"]').getAttribute('aria-pressed'),'true','firm suggested from the reported broker name')
  assert.match(q(w,'#quickRules p:not(.srLive)').textContent,/Suggested from the broker name/)
  assert.equal(q(w,'#linkRules [name=size]').value,'','balance is never used as the starting size')
  assert.equal(q(w,'#linkRules [data-program=""]').getAttribute('aria-pressed'),'false','no program is chosen for the trader')
  const art=q(w,'.wizardArt[data-step="2"]')
  assert.ok(art?.querySelector('.skyArt'))
  tap(w,'[data-program="2step_pro"]');tap(w,'[data-stage="1"]');tap(w,'[data-size="100000"]')
  assert.equal(q(w,'.wizardArt'),art,'choosing a size does not restart the scene')
  assert.match(q(w,'.presetSource').textContent,/checked/);assert.ok(q(w,'.presetSource a[href^="https://help.fundingpips.com/"][rel~=noopener]'))
  q(w,'#linkRules').requestSubmit();await until(()=>title(w)==='Set your limits')
  assert.equal(w.document.querySelectorAll('.wizardArt[data-step="3"] .stepPips .fill').length,3)
  for(const k of ['target','daily','overall','basis','mode'])assert.ok(!visibleFields(w).includes(k),k+' comes from the published rules')
  assert.equal(q(w,'#advancedRules').open,false,'technical details stay optional and closed')
  q(w,'#advancedRules').open=true
  const card=q(w,'.presetRules').textContent
  assert.match(card,/Phase 1 of 2.*Profit target6%.*Daily loss3%.*Maximum loss6%/s)
  for(const jargon of [/Higher opening/i,/Fixed/i,/reset/i,/time zone/i])assert.doesNotMatch(card,jargon,'upfront card has phase and three percentages only')
  assert.match(q(w,'#advPreset').textContent,/higher opening balance or equity.*fixed · starting balance.*lower of balance and equity.*reset unconfirmed/s,'formula and reset wording live in Advanced')
  const f=q(w,'#linkRules');f.elements.reset.value='20:00';tap(w,'[data-zone="UTC"]');f.elements.ref.value='lower'
  f.requestSubmit();await until(()=>title(w)==='Review account')
  assert.equal(w.document.querySelectorAll('.wizardArt[data-step="4"] .stepPips .fill').length,4)
  const text=q(w,'#ruleSummary').textContent
  assert.equal(q(w,'#ruleSummary details.summaryDetail').open,false,'measurement rows are collapsed on review')
  for(const want of ['Phase 1 of 2','$100,000.00','6% · $6,000.00','3%','Higher opening balance or equity','20:00 · UTC','Fixed · starting balance · Lower of balance and equity'])assert.ok(text.includes(want),want)
  assert.match(q(w,'#ruleSummary .presetSource').textContent,/Percentages match FundingPips 2 Step Pro rules, checked 2026-12-19/)
  f.requestSubmit();await pause(20);assert.equal(puts.length,0,'nothing saved before the trader confirms')
  f.elements.confirmRules.checked=true;f.requestSubmit();f.requestSubmit();await until(()=>puts.length===1&&q(w,'#overlay').hidden);await pause(30)
  assert.equal(puts.length,1)
  const p=puts[0].profile
  assert.deepEqual(p.preset,{firm:'fundingpips',program:'2step_pro',version:'2026-12-19'})
  assert.deepEqual([p.type,p.size,p.evaluation.phaseCount,p.evaluation.currentPhase,p.evaluation.phaseTarget.value],['evaluation',{amount:'100000',currency:'USD'},2,1,'6'])
  assert.deepEqual(p.firmRules.dailyLoss,{unit:'percent',value:'3',base:'sod_higher'})
  assert.deepEqual([p.firmRules.overall.value,p.firmRules.overallMode,p.firmRules.overallRef,p.firmRules.dailyReset,p.firmRules.dailyResetZone],['6','static','lower','20:00','UTC'])
 }finally{w.close()}
})
test('FundingPips Standard asks for the checkout daily limit and keeps Phase 2 target separate',async()=>{
 const {w,puts}=await openSetup()
 try{
  tap(w,'[data-program="2step_standard"]');tap(w,'[data-stage="2"]');tap(w,'[data-size="50000"]')
  q(w,'#linkRules').requestSubmit();await pause(20)
  assert.equal(title(w),'Where are you now?');assert.match(q(w,'#linkRules [role=alert]').textContent,/daily loss limit you picked at checkout/)
  tap(w,'[data-variant="daily_5"]');q(w,'#linkRules').requestSubmit();await until(()=>title(w)==='Set your limits')
  assert.match(q(w,'.presetRules').textContent,/5%.*5%.*10%/s)
  const f=q(w,'#linkRules');f.elements.reset.value='00:00';f.elements.zone.value='Europe/Athens';f.elements.ref.value='lower'
  f.requestSubmit();await until(()=>title(w)==='Review account');f.elements.confirmRules.checked=true;f.requestSubmit();await until(()=>puts.length===1)
  assert.deepEqual(puts[0].profile.preset,{firm:'fundingpips',program:'2step_standard',version:'2026-12-19',variant:'daily_5'})
  assert.equal(puts[0].profile.evaluation.phaseTarget.value,'5');assert.equal(puts[0].profile.firmRules.overall.value,'10')
 }finally{w.close()}
})
test('different rules, funded accounts and other firms are custom and never preset',async()=>{
 const {w,puts}=await openSetup()
 try{
  tap(w,'[data-program="2step_pro"]');tap(w,'[data-stage="1"]');tap(w,'[data-size="25000"]');q(w,'#linkRules').requestSubmit();await until(()=>title(w)==='Set your limits')
  tap(w,'[data-custom-rules]');assert.ok(visibleFields(w).includes('daily')&&visibleFields(w).includes('overall'))
  const f=q(w,'#linkRules');f.elements.daily.value='2';f.elements.reset.value='20:00';f.elements.zone.value='UTC';f.elements.ref.value='equity'
  f.requestSubmit();await until(()=>title(w)==='Review account');assert.match(q(w,'#ruleSummary').textContent,/Your own values/)
  f.elements.confirmRules.checked=true;f.requestSubmit();await until(()=>puts.length===1);assert.equal(puts[0].profile.preset,undefined)
 }finally{w.close()}
 const second=await openSetup()
 try{
  const w2=second.w;tap(w2,'[data-program="2step_pro"]');tap(w2,'[data-stage="funded"]');tap(w2,'[data-size="100000"]')
  q(w2,'#linkRules').requestSubmit();await until(()=>title(w2)==='Set your limits')
  assert.match(q(w2,'#presetCard').textContent,/not taken from a preset/)
  for(const k of ['daily','overall','basis','mode'])assert.equal(q(w2,'#linkRules').elements[k].value,'',k)
  tap(w2,'[data-firm=""]');assert.equal(q(w2,'#linkRules [data-program]'),null)
 }finally{second.w.close()}
})
test('finish later keeps quick choices server-side and a returning trader resumes on the next question',async()=>{
 const {w,puts}=await openSetup()
 try{
  tap(w,'[data-program="2step_standard"]');tap(w,'[data-stage="1"]')
  click(w,'#linkRules [data-defer]');await until(()=>puts.length===1)
  assert.deepEqual(puts[0].profile.draft,{stage:'1',count:'2',firm:'fundingpips',program:'2step_standard',target:'8',basis:'sod_higher',overall:'10',mode:'static',ref:'lower'})
  assert.equal(w.localStorage.getItem('tali_setup_draft'),null)
 }finally{w.close()}
 const r=await openSetup({profile:{schema_version:1,status:'in_progress',draft:{stage:'1',count:'2',firm:'fundingpips',program:'2step_standard'},done:{},resume:{flow:'basics',step:'account'}},version:1})
 try{
  assert.equal(r.w.eval("document.querySelector('#linkRules [data-program=\"2step_standard\"]').getAttribute('aria-pressed')"),'true')
  assert.equal(title(r.w),'Where are you now?','size and checkout limit still needed')
 }finally{r.w.close()}
})
test('Inline guidance keeps the real form available and never submits or modifies the key',async()=>{
 const {w,puts,posts}=await founderSetup('active',{profile:null,version:0})
 try{
  w.eval('page="accounts";render()');w.eval("open('add')");await until(()=>q(w,'#connectAccountForm #keyGuide'))
  const field=q(w,'#linkToken')
  assert.equal(field.value,'')
  field.value='sample'
  assert.equal(q(w,'#keyGuide input,[data-show-how],[data-play]'),null)
  for(const label of ['Copy','Paste','Verify']){
    assert.equal(q(w,'#keyGuide [aria-pressed=true]').textContent,label)
    assert.equal(q(w,'#connectAccountForm').hidden,false)
    click(w,'#keyGuide [data-next]')
  }
  assert.equal(w.document.activeElement,field)
  assert.equal(field.value,'sample')
  assert.equal(posts.length,0);assert.equal(puts.length,0)
 }finally{w.close()}
})

test('a novice can save only phase, target, daily loss and maximum loss: saved as unverified, no room or alerts',async()=>{
 const {w,puts}=await openSetup({detected:{...fpDetected,broker:'Example Markets'}})
 try{
  assert.equal(q(w,'#linkRules [data-firm=""]').getAttribute('aria-pressed'),'true','no firm suggested for another broker')
  const f=q(w,'#linkRules');f.elements.stage.value='1';f.elements.count.value='2';f.elements.size.value='50000'
  f.requestSubmit();await until(()=>title(w)==='Set your limits')
  assert.equal(q(w,'#advancedRules').open,false)
  f.elements.target.value='8';f.elements.daily.value='5';f.elements.overall.value='10'
  f.requestSubmit();await until(()=>title(w)==='Review account')
  assert.match(q(w,'.unverifiedNote').textContent,/Partial rules.*Account sync.*alerts stay off/s)
  assert.equal(q(w,'#ruleSummary .protectionOff'),null,'one status line, not stacked disclaimers');assert.equal(q(w,'#setupHint').hidden,true)
  assert.equal(q(w,'.resetBasis'),null)
  f.elements.confirmRules.checked=true;f.requestSubmit();await until(()=>puts.length===1)
  const fr=puts[0].profile.firmRules
  assert.deepEqual(fr,{dailyLoss:{unit:'percent',value:'5'},overall:{unit:'percent',value:'10'}})
  assert.equal(puts[0].profile.preset,undefined)
 }finally{w.close()}
})
test('published Pro rules after clearing the suggested clock: provenance kept, still unverified, card says so',async()=>{
 const {w,puts}=await openSetup()
 try{
  tap(w,'[data-program="2step_pro"]');tap(w,'[data-stage="2"]');tap(w,'[data-size="50000"]')
  q(w,'#linkRules').requestSubmit();await until(()=>title(w)==='Set your limits')
  const fields=q(w,'#linkRules').elements
  assert.equal(fields.reset.value,'00:00')
  fields.reset.value='';fields.zone.value=''
  q(w,'#linkRules').requestSubmit();await until(()=>title(w)==='Review account')
  assert.match(q(w,'.unverifiedNote').textContent,/Daily reset pending.*daily loss room.*alerts stay off/s)
  const f=q(w,'#linkRules');f.elements.confirmRules.checked=true;f.requestSubmit();await until(()=>puts.length===1)
  const p=puts[0].profile;assert.deepEqual(p.preset,{firm:'fundingpips',program:'2step_pro',version:'2026-12-19'})
  assert.deepEqual(p.firmRules,{dailyLoss:{unit:'percent',value:'3',base:'sod_higher'},overall:{unit:'percent',value:'6',base:'starting'},overallMode:'static',overallRef:'lower'})
  const ctx={};new Function('globalThis',fs.readFileSync(new URL('./workspace-data.js',import.meta.url),'utf8'))(ctx)
  const card={id:7,account_key:'mtapi:7',masked_login:'…1234',currency:'USD',status:'active',broker_name:'FundingPips'}
  assert.equal(ctx.TaliRevisionData.fromApi(card,p,null,null).setupDetail,'unverified')
  w.eval('accounts=accounts.map(a=>({...a,setupStatus:"saved",setupDetail:"unverified"}));page="accounts";render()')
  assert.match(q(w,'.accountcard').textContent,/Limit details needed.*Account sync.*Add limit details/s)
 }finally{w.close()}
})
test('invalid optional details are refused, valid ones make the setup measurable',async()=>{
 const {w,puts}=await openSetup()
 try{
  tap(w,'[data-program="2step_pro"]');tap(w,'[data-stage="1"]');tap(w,'[data-size="10000"]')
  q(w,'#linkRules').requestSubmit();await until(()=>title(w)==='Set your limits')
  const f=q(w,'#linkRules');f.elements.zone.value='Mars/Olympus';f.requestSubmit();await pause(20)
  assert.equal(title(w),'Set your limits');assert.equal(q(w,'#advancedRules').open,true);assert.equal(w.document.activeElement,f.elements.zone)
  f.elements.zone.value='UTC';f.elements.reset.value='20:00';f.elements.ref.value='equity';f.requestSubmit();await until(()=>title(w)==='Review account')
  assert.equal(q(w,'.unverifiedNote'),null);assert.ok(q(w,'.resetBasis'))
  f.elements.confirmRules.checked=true;f.requestSubmit();await until(()=>puts.length===1)
  const ctx={};new Function('globalThis',fs.readFileSync(new URL('./workspace-data.js',import.meta.url),'utf8'))(ctx)
  assert.equal(ctx.TaliRevisionData.fromApi({id:7,account_key:'mtapi:7',masked_login:'…1',currency:'USD',status:'active'},puts[0].profile,null,null).setupDetail,'complete')
 }finally{w.close()}
})

test('Accounts uses labeled Guardian shields for cards, health and table including stale data',async()=>{
 const a=api();a.connected=true
 const w=await boot(a,{token:session})
 try{
  await until(()=>w.eval('workspaceAccepted && accounts.length===1'))
  for(const [freshness,status,tone,label] of [
   ['fresh','within','green','Within monitored limits'],['fresh','caution','amber','Approaching a limit'],
   ['fresh','breached','red','Limit breached'],['fresh','unknown','neutral','Not fully measured'],
   ['delayed','within','amber','Data delayed'],['disconnected','within','red','Reconnect needed']
  ]){
   w.eval(`page='accounts';view='Cards';accounts[0].freshness='${freshness}';accounts[0].rules=[{status:'${status}'}];render()`)
   assert.ok(q(w,'.accountcard .guardian-mark.'+tone))
   assert.equal(q(w,'.accountcard .guardian-label').textContent,label)
   assert.equal(q(w,'.accountcard .avatar,.accountcard .dot'),null)
   assert.ok(q(w,'.risk-inline .guardian-mark.'+tone))
   assert.equal(w.document.querySelectorAll('.guardian-label .guardian-mark').length,4)
   click(w,'[data-view="Table"]')
   assert.equal(q(w,'td .guardian-label.'+tone).textContent,label)
   assert.ok(q(w,'td .guardian-mark.'+tone))
  }
 }finally{w.close()}
})

test('custom limits survive deferral and editing the resumed draft',async()=>{
 const {w,puts}=await openSetup()
 try{
  tap(w,'[data-program="2step_pro"]');tap(w,'[data-stage="1"]');tap(w,'[data-size="25000"]')
  q(w,'#linkRules').requestSubmit();tap(w,'[data-custom-rules]')
  q(w,'#linkRules').elements.daily.value='2'
  tap(w,'[data-defer]');await until(()=>puts.length===1)
  const resumed=await openSetup({profile:puts[0].profile,version:1})
  try{
   const r=resumed.w;tap(r,'[data-edit-step="1"]')
   assert.ok(visibleFields(r).includes('daily'))
   assert.equal(q(r,'#linkRules').elements.daily.value,'2')
   assert.equal(q(r,'.presetRules'),null)
  }finally{resumed.w.close()}
 }finally{w.close()}
})

test('rule save invalidates a pending refresh before rendering any old green shield',async()=>{
 const {w}=await openSetup()
 try{
  tap(w,'[data-program="2step_pro"]');tap(w,'[data-stage="1"]');tap(w,'[data-size="25000"]')
  const form=q(w,'#linkRules');form.requestSubmit();form.requestSubmit()
  form.elements.confirmRules.checked=true
  await until(()=>!w.eval('workspaceBusy'))
  const original=w.fetch,reads=[]
  w.fetch=(url,opts)=>new URL(url).pathname==='/auth/me'?new Promise(resolve=>reads.push(()=>resolve(original(url,opts)))):original(url,opts)
  w.eval("accounts[0].freshness='fresh';accounts[0].phaseTarget={reached:true,current:500,amount:500,remaining:0};accounts[0].rules=[{status:'within',remaining:500}];void refreshWorkspace()")
  await until(()=>reads.length===1)
  form.requestSubmit();await until(()=>reads.length===2)
  assert.equal(w.eval('accounts[0].rules[0].status'),'unknown')
  assert.equal(w.eval('accounts[0].phaseTarget'),null)
  assert.equal(q(w,'.phaseProgress'),null)
  reads[0]();await pause(30)
  assert.equal(w.eval('accounts[0].rules[0].remaining'),null)
  assert.equal(w.eval('workspaceBusy'),true)
  reads[1]();await until(()=>!w.eval('workspaceBusy'))
 }finally{w.close()}
})

test('a pending rule save blocks dismissal until it can invalidate the previous shield',async()=>{
 const {w}=await openSetup()
 try{
  tap(w,'[data-program="2step_pro"]');tap(w,'[data-stage="1"]');tap(w,'[data-size="25000"]')
  const form=q(w,'#linkRules');form.requestSubmit();form.requestSubmit()
  form.elements.confirmRules.checked=true
  const original=w.fetch
  let finish
  w.fetch=(url,opts)=>opts?.method==='PUT'?new Promise(resolve=>{finish=()=>resolve(original(url,opts))}):original(url,opts)
  form.requestSubmit();await until(()=>finish)
  assert.ok(q(w,'#dialog [data-close]').disabled)
  w.document.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}))
  click(w,'#overlay')
  assert.equal(title(w),'Review account')
  finish();await until(()=>q(w,'#overlay').hidden)
 }finally{w.close()}
})


test('preset size uses a single choice or a custom amount and the guide remains optional',async()=>{
 const {w}=await openSetup()
 try{
  tap(w,'[data-program="2step_pro"]');tap(w,'[data-stage="1"]')
  tap(w,'[data-size="50000"]')
  assert.ok(!visibleFields(w).includes('size'))
  tap(w,'[data-size=""]')
  assert.ok(visibleFields(w).includes('size'))
  assert.equal(w.document.activeElement,q(w,'#linkRules [name=size]'))
  assert.equal(q(w,'#linkRules [name=size]').value,'')
  assert.equal(q(w,'.verifiedCard').open,false)
 }finally{w.close()}
})

test('FundingPips account type collapses, can change, and never reuses Pro limits on a manual model',async()=>{
 const {w}=await openSetup()
 try{
  tap(w,'[data-program="2step_pro"]');tap(w,'[data-stage="1"]')
  assert.equal(q(w,'[data-program="2step_standard"]'),null)
  assert.equal(q(w,'#linkRules [name=target]').value,'6')
  for(const [model,count,stage,target,overall] of [['flex1','1','1','12','12'],['labs','1','1','',''],['flex2','2','','',''],['zero','','funded','','']]){
    tap(w,'.models [aria-pressed=true]')
    tap(w,'[data-model="'+model+'"]')
    for(const [k,v] of Object.entries({count,stage,target,daily:'',overall,program:''}))assert.equal(q(w,'#linkRules [name='+k+']').value,v,k)
    if(model==='flex2'){
      const f=q(w,'#linkRules')
      f.elements.stage.value='2';f.elements.stage.dispatchEvent(new w.Event('change',{bubbles:true}))
      tap(w,'[data-split="80"]')
      assert.deepEqual(['target','daily','overall'].map(k=>f.elements[k].value),['8','4','12'])
      tap(w,'[data-split="95"]')
      f.requestSubmit()
      assert.equal(f.elements.target.value,'')
      assert.match(q(w,'#linkRules [role=alert]').textContent,/Profitable-day/)
    }
  }
 }finally{w.close()}
})

test('Finish later resumes assisted models and enforces a profitable-day plan after reopening',async()=>{
 for(const model of ['flex1','labs','zero','flex2']){
  const {w,puts}=await openSetup()
  try{
   tap(w,'[data-model="'+model+'"]')
   const f=q(w,'#linkRules')
   f.elements.size.value='50000'
   if(model==='flex2'){
    f.elements.stage.value='1'
    f.elements.stage.dispatchEvent(new w.Event('change',{bubbles:true}))
    tap(w,'[data-split="95"]')
   }
   click(w,'#linkRules [data-defer]');await until(()=>puts.length===1)
  }finally{w.close()}
  const resumed=await openSetup({profile:puts[0].profile,version:1})
  try{
   const page=resumed.w
   assert.equal(q(page,'[data-model="'+model+'"]').getAttribute('aria-pressed'),'true')
   if(model==='flex2'){
    assert.equal(title(page),'Where are you now?')
    q(page,'#linkRules').requestSubmit()
    assert.match(q(page,'#linkRules [role=alert]').textContent,/Profitable-day/)
    assert.equal(resumed.puts.length,0)
   }
  }finally{resumed.w.close()}
 }
})

test('firm suggestions use an explicit broker or trusted host and fail closed on lookalikes',()=>{
 const ctx={}
 new Function('globalThis',fs.readFileSync(new URL('./entry-data.js',import.meta.url),'utf8'))(ctx)
 const S=ctx.TaliRevisionEntry.setup
 assert.deepEqual(S.firmSuggestion({}, {broker:' Fundingpips '}),{firm:'fundingpips',source:'broker name'})
 assert.deepEqual(S.firmSuggestion({}, {platform_host:'mtr.fundingpips.com'}),{firm:'fundingpips',source:'platform domain'})
 for(const broker of ['Other Firm','Not FundingPips','FundingPipsLookalike','FundingPips.com.evil','<b>FundingPips</b>'])
   assert.equal(S.firmHint({broker_name:'FundingPips'},{broker,platform_host:'mtr.fundingpips.com'}),'')
 for(const host of ['fundingpips.com.fake','notfundingpips.com','fundingpips','https://fundingpips.com',''])
   assert.equal(S.firmHint({},{platform_host:host}),'')
 const f=S.verified({},{observed_at:'2026-01-01',balance:' '})
 assert.equal(f.balance,null)
 assert.ok(f.rows.every(([,v])=>v==='Not reported'))
})

test('unknown broker keeps its reported name visible and defaults to manual rules',async()=>{
 const {w}=await openSetup({detected:{...fpDetected,broker:'Example <b>Markets</b>'}})
 try{
  assert.match(q(w,'.brokerFacts').textContent,/Example <b>Markets<\/b>/)
  assert.equal(q(w,'.brokerFacts b b'),null)
  assert.equal(q(w,'[data-program]'),null)
  assert.equal(q(w,'#linkRules [name=firm]').value,'')
  assert.doesNotMatch(q(w,'#quickRules').textContent,/Suggested/)
 }finally{w.close()}
})

test('closing a detail redraws Activity after a background snapshot changed row order',async()=>{
 const {w}=await openSetup()
 try{
  await until(()=>!w.eval('workspaceBusy'))
  w.eval(`closeDialog();page='trade';activity='Closed';
    const sampleFill={symbol:'BEFORE',pnl:1,side:'BUY',lots:'1',entry:'1',exit:'2',day:'2026-12-01',closeTime:'2026-12-01T00:00:00Z'};
    accounts[0].closed=[sampleFill];accounts[0].freshness='fresh';accounts[0].historyUntil=Date.now()+60000;
    render();openDialog('Details','<p>BEFORE</p>');accounts[0].closed=[{...sampleFill,symbol:'AFTER'}];renderSync();`)
  assert.match(q(w,'.historyArea').textContent,/BEFORE/)
  w.eval('closeDialog()')
  assert.match(q(w,'.historyArea').textContent,/AFTER/)
  assert.doesNotMatch(q(w,'.historyArea').textContent,/BEFORE/)
 }finally{w.close()}
})

test('First visit shortcuts keep the selected connection and gated setup flow',async()=>{
 const {w,posts,puts}=await founderSetup('active')
 try{
  const profile=()=>click(w,'button.profile-avatar')
  profile()
  assert.deepEqual(Array.from(w.document.querySelectorAll('#dialog .menurow b'),b=>b.textContent),
   ['Phase & limits','Guardian Pro','Add account','Membership','Workspace settings','Sign out on this browser'])
  assert.match(q(w,'.menurow[data-profile-id="mtapi:7"]').textContent,/1234/)
  click(w,'.menurow[data-profile-id]')
  await until(()=>q(w,'#linkRules'))
  click(w,'[data-close]')
  profile();click(w,'.menurow[data-open=add]')
  await until(()=>q(w,'#connectAccountForm'))
  assert.deepEqual(posts,[]);assert.deepEqual(puts,[])
 }finally{w.close()}
})

test('Profile shortcuts open working preferences, check-ins, motion and daily review',async()=>{
 const {w}=await founderSetup('active')
 try{
  for(const [attr,heading] of [['data-course','Your learning plan'],['data-open="checkins"','Private check-ins'],['data-open="settings"','Workspace settings']]){
   click(w,'button.profile-avatar');click(w,'.menurow[data-open=settings]')
   if(heading!=='Workspace settings')click(w,'.menurow['+attr+']')
   assert.equal(title(w),heading)
   if(heading==='Workspace settings'){
    click(w,'[data-motion]');assert.equal(q(w,'[data-motion]').getAttribute('aria-pressed'),'true')
   }
   click(w,'[data-close]')
  }
  click(w,'[data-page="discipline"]')
  assert.ok(q(w,'.dayWork'));assert.ok(q(w,'.rhythm'))
 }finally{w.close()}
})

test('An empty workspace offers linking without a phantom selected account',async()=>{
 const {w}=await founderSetup(null)
 try{
  click(w,'button.profile-avatar')
  assert.equal(q(w,'.menurow[data-open="switch"]'),null)
  assert.equal(q(w,'.menurow[data-profile-id]'),null)
  assert.ok(q(w,'.menurow[data-open="add"]'))
 }finally{w.close()}
})

test('Open P&L uses fresh distinct observations and resets across accounts, position sets and missing evidence',async()=>{
 const {w}=await founderSetup('active')
 try{
  const observe=(i,rows,id='mtapi:7')=>w.eval(`observePositions({id:${JSON.stringify(id)},currency:'USD',connectionStatus:'active',freshness:'fresh',positionsUntil:${i},validUntil:500,positions:${JSON.stringify(rows)}},100)`)
  const rows=[{positionId:'a',pnl:14},{positionId:'b',pnl:-6}]
  observe(200,rows);observe(200,rows);observe(210,[rows[1],{positionId:'a',pnl:17}])
  assert.deepEqual(Array.from(w.eval('openTrace.values')),[8,11])
  observe(220,[rows[0]]);assert.deepEqual(Array.from(w.eval('openTrace.values')),[14])
  for(const [i,v,id] of [[90,rows],[240,rows,'mtapi:8'],[240,[{positionId:'a',pnl:null}]],[240,[rows[0],rows[0]]],[240,[]]]){
   observe(225,rows);observe(i,v,id);assert.equal(w.eval('openTrace'),null)
  }
 }finally{w.close()}
})

test('Open net P&L never aggregates gross fallback values from Match-Trader',async()=>{
 const {w}=await founderSetup('active')
 try{
  const card={id:7,account_key:'mtapi:7',status:'active',currency:'USD'}
  const now=Date.now(),stamp=new Date(now).toISOString()
  const f={status:'fresh',is_stale:false,last_error:null,last_success_at:stamp}
  const read=net=>w.TaliRevisionData.fromApi(card,null,{
   connection:card,summary:{fetched_at:stamp},freshness:{summary:f,positions:f},
   positions:[{id:'a',profit:'10',net_profit:'7'},{id:'b',profit:'-8',net_profit:net}]
  },null,now)
  w.sample=read('-9')
  w.eval('observePositions(sample)')
  assert.deepEqual(Array.from(w.eval('openTrace.values')),[-2])
  for(const v of [null,undefined,'','invalid']){
   w.sample=read(v)
   assert.equal(w.sample.positions[1].pnl,null)
   w.eval('observePositions(sample)')
   assert.equal(w.eval('openTrace'),null)
   assert.equal(w.eval('positionChart(sample)'),'')
  }
 }finally{w.close()}
})

test('First visit Review restores the selected boundary and moves keyboard focus into Journal',async()=>{
 const {w}=await founderSetup('active')
 try{
  w.eval("page='discipline';render()")
  q(w,'#routine-prepare fieldset').disabled=false
  click(w,'.picks input[value="One instrument"]')
  click(w,'.steps [data-step="plan"]')
  click(w,'.steps [data-step="prepare"]')
  assert.equal(w.document.activeElement.value,'One instrument')
  const button=w.document.createElement('button')
  button.dataset.journal=''
  w.document.body.append(button)
  button.click()
  assert.equal(w.document.activeElement.id,'journal')
 }finally{w.close()}
})

test('founder Telegram SDK preserves only exact review intent through sanitization',async()=>{
 for(const hash of ['#guardian-review','#guardian-review=','#guardian-review&login=7']){
  const a=miniApi(),w=await boot(a,{url:'https://www.talitrade.com/founder-beta'+hash,sdk:launchData(900000001)})
  try{
   await until(()=>w.eval('workspaceAccepted'))
   assert.equal(w.eval('page'),hash==='#guardian-review'?'guardianReview':'home')
   assert.ok(noLaunchLeak(w,a))
  }finally{w.close()}
 }
})
test('sign-in detour keeps only short-lived review intent until one founder return',async()=>{
 const url='https://www.talitrade.com/founder-beta',key='tali_guardian_review_until'
 const first=await boot(api(),{url:url+'#guardian-review'})
 let untilMs
 try{
  const link=q(first,'#dialog a[href="/app"]')
  link.addEventListener('click',e=>e.preventDefault())
  link.click()
  untilMs=first.sessionStorage.getItem(key)
  assert.match(untilMs,/^\d+$/)
 }finally{first.close()}
 for(const expires of [untilMs,'1']){
  const w=await boot(miniApi({me:{[session]:'900000001'}}),{url,token:session,returnUntil:expires})
  try{
   await until(()=>w.eval('workspaceAccepted'))
   assert.equal(w.eval('page'),expires===untilMs?'guardianReview':'home')
   assert.equal(w.sessionStorage.getItem(key),null)
  }finally{w.close()}
 }
})

test('preset evidence is scoped to the current edition, variant, measurement and size',()=>{
 const ctx={};new Function('globalThis',fs.readFileSync(new URL('./entry-data.js',import.meta.url),'utf8'))(ctx)
 const S=ctx.TaliRevisionEntry.setup
 const v=S.applyPreset({firm:'fundingpips',program:'2step_standard',size:'50000',stage:'2',variant:'daily_3',zone:'',reset:''})
 assert.equal(S.presetMatches(v,'USD').variant,'daily_3')
 for(const changes of [{variant:'3'},{variant:'daily_5'},{stage:'3'},{ref:'balance'},{size:'200000'},{basis:'starting'},{mode:'trailing'}])
  assert.equal(S.presetMatches({...v,...changes},'USD'),null)
 assert.equal(S.profile(v,'EUR').preset,undefined)
 const saved=S.profile(v,'USD');saved.preset.version='2025-01-01'
 const restored=S.values(saved,'USD')
 assert.equal(restored.program,'');assert.equal(restored.daily,'3');assert.equal(S.presetMatches(restored),null)
})
test('funded setup can be completed by tapping with a separate gross minimum',async()=>{
 const {w,puts}=await openSetup()
 try{
  tap(w,'[data-firm=""]')
  const pick=(k,n)=>tap(w,'[data-pick="'+k+'"][data-answer="'+n+'"]')
  pick('stage','funded');tap(w,'[data-size="25000"]')
  const f=q(w,'#linkRules');f.requestSubmit();await until(()=>title(w)==='Set your limits')
  pick('minimum',1);pick('daily',3);pick('overall',6)
  f.requestSubmit();await until(()=>title(w)==='Review account')
  assert.match(q(w,'#ruleSummary').textContent,/Minimum gross profit.*250\.00/)
  f.elements.confirmRules.checked=true;f.requestSubmit();await until(()=>puts.length===1)
  assert.deepEqual(puts[0].profile.master.firmMin,{unit:'percent',value:'1',base:'starting'})
  assert.equal(puts[0].profile.preset,undefined)
 }finally{w.close()}
})
test('exposure check groups all live symbols and distinguishes empty orders from stale data',async()=>{
 const {w}=await openSetup()
 try{
  const brief=w.eval('accountBrief')
  const a={connectionStatus:'active',number:'masked',freshness:'fresh',validUntil:12,positionsUntil:9,pendingUntil:11,positions:[{symbol:'A'},{symbol:'A'},{symbol:'<B>'}],pending:[]}
  assert.match(brief(a,8),/A × 2 · &lt;B&gt;.*Pending orders.*None/s)
  assert.match(brief(a,9),/Awaiting sync.*Pending orders.*None/s)
  assert.equal(brief(a,11).match(/Awaiting sync/g).length,2)
  assert.equal(brief({...a,connectionStatus:'needs_reauth'},8),'')
 }finally{w.close()}
})

test('Pipster program suggestions use the selected phase and never write FundingPips provenance',async()=>{
 for(const [program,stage,size,target,daily,max] of [
  ['pip1','1',1000,'10','4','8'],['pip2','1',2500,'8','5','10'],['pip2','2',50000,'5','5','10'],
  ['pip1','funded',50000,'','4','8'],['pip2','funded',25000,'','5','10'],
  ['pipInstant','funded',5000,'','3','10'],['pipEntry','funded',5000,'','3','6']
 ]){
  const {w,puts}=await openSetup({detected:{...fpDetected,broker:'Pipster'}})
  try{
   assert.equal(q(w,'[data-firm="pipster"]').getAttribute('aria-pressed'),'true')
   tap(w,'[data-pip="'+program+'"]');tap(w,'[data-stage="'+stage+'"]');tap(w,'[data-size="'+size+'"]')
   const f=q(w,'#linkRules')
   f.requestSubmit();await until(()=>title(w)==='Set your limits')
   assert.deepEqual(['target','daily','overall'].map(k=>f.elements[k].value),[target,daily,max])
   if(stage==='funded')assert.equal(f.elements.minimum.value,'100')
   f.requestSubmit();await until(()=>title(w)==='Review account')
   assert.match(q(w,'#ruleSummary').textContent,/Selected Pipster terms/)
   f.elements.confirmRules.checked=true;f.requestSubmit();await until(()=>puts.length===1)
   const p=puts[0].profile
   assert.equal(p.preset,undefined)
   assert.equal(p.firmRules.dailyReset,'17:00')
   assert.equal(p.firmRules.dailyResetZone,'America/New_York')
   assert.equal(p.firmRules.dailyLoss.base,'sod_equity')
   assert.equal(p.firmRules.overallMode,['pipInstant','pipEntry'].includes(program)?'trailing':'static')
   assert.equal(p.firmRules.overallRef,'equity')
   if(stage==='funded'){
    assert.deepEqual(p.master.firmMin,{unit:'amount',value:'100'})
    const S=w.TaliRevisionEntry.setup,v=S.values(p,'USD')
    assert.equal(v.minimumUnit,'amount')
    assert.deepEqual(JSON.parse(JSON.stringify(S.profile(v,'USD',p))).master.firmMin,p.master.firmMin)
   }else assert.equal(p.evaluation.currentPhase,Number(stage))
  }finally{w.close()}
 }
})
test('Pipster Entry evaluation requires an edition and brand changes clear terms',async()=>{
 const {w,puts}=await openSetup({detected:{...fpDetected,broker:'Pipster Ltd'}})
 try{
  tap(w,'[data-pip="pipEntry"]');tap(w,'[data-stage="1"]');tap(w,'[data-size="50000"]')
  const f=q(w,'#linkRules');f.requestSubmit()
  assert.match(f.querySelector('[role=alert]').textContent,/target on your Entry/)
  assert.equal(puts.length,0)
  tap(w,'[data-firm="fundingpips"]');tap(w,'[data-program="2step_pro"]');tap(w,'[data-stage="1"]')
  assert.equal(f.elements.daily.value,'3')
  tap(w,'[data-firm="pipster"]')
  for(const k of ['target','daily','overall','minimum','ref','mode','basis','stage','program'])assert.equal(f.elements[k].value,'')
 }finally{w.close()}
})
test('Pipster does not match spoofed operator names or unsupported sizes',async()=>{
 const {w}=await openSetup({detected:{...fpDetected,broker:'Pipster replica'}})
 try{
  assert.equal(q(w,'[data-firm="pipster"]').getAttribute('aria-pressed'),'false')
  tap(w,'[data-firm="pipster"]');tap(w,'[data-pip="pip2"]');tap(w,'[data-stage="1"]');tap(w,'[data-size=""]')
  const f=q(w,'#linkRules');f.elements.size.value='1000';f.requestSubmit()
  await until(()=>title(w)==='Set your limits')
  assert.equal(f.elements.target.value,'');assert.equal(f.elements.daily.value,'')
 }finally{w.close()}
})


test('Entry evaluations round-trip without a fictitious daily rule or reset',async()=>{
 for(const [edition,target] of [['standard','6'],['addon','3']]){
  const {w,puts}=await openSetup({detected:{...fpDetected,broker:'Pipster'}})
  try{
   tap(w,'[data-pip="pipEntry"]');tap(w,'[data-stage="1"]');tap(w,'[data-size="50000"]');tap(w,'[data-edition="'+edition+'"]')
   const f=q(w,'#linkRules');f.requestSubmit();await until(()=>title(w)==='Set your limits')
   assert.ok(f.elements.daily.disabled);assert.equal(f.elements.target.value,target)
   f.requestSubmit();await until(()=>title(w)==='Review account')
   assert.match(q(w,'#ruleSummary').textContent,/None · Entry evaluation/)
   f.elements.confirmRules.checked=true;f.requestSubmit();await until(()=>puts.length===1)
   const profile=puts[0].profile
   assert.deepEqual(profile.programChoice,{firm:'pipster',program:'pipEntry',edition})
   assert.deepEqual(profile.firmRules,{overall:{unit:'percent',value:'6',base:'starting'},overallMode:'static',overallRef:'equity'})
   assert.equal(w.TaliRevisionEntry.setup.noDaily(w.TaliRevisionEntry.setup.values(profile,'USD')),true)
  }finally{w.close()}
 }
})

test('E8 selected terms, both stages, no daily option, no preset authority',async()=>{
 for(const [program,target,daily,overall,minimum] of [
   ['e8One4','6','3','4',''],['e8One6','9','4','6',''],['e8Pro','8','2.5','8','1'],
   ['e8Classic','8','2','4','100'],['e8NoDaily','8','','4','100']
 ])for(const stage of ['1','funded']){
  const {w,puts}=await openSetup({detected:{...fpDetected,broker:'E8 Markets'}})
  try{
   tap(w,'[data-pip="'+program+'"]');tap(w,'[data-stage="'+stage+'"]');tap(w,'[data-size="50000"]')
   const form=q(w,'#linkRules');form.requestSubmit();await until(()=>title(w)==='Set your limits')
   assert.equal(form.elements.daily.value,daily)
   assert.equal(form.elements.overall.value,overall)
   if(stage==='1')assert.equal(form.elements.target.value,target)
   else assert.equal(form.elements.minimum.value,minimum)
   form.requestSubmit();await until(()=>title(w)==='Review account')
   assert.match(q(w,'#ruleSummary').textContent,/Selected E8 terms/)
   form.elements.confirmRules.checked=true;form.requestSubmit();await until(()=>puts.length===1)
   const profile=puts[0].profile
   assert.deepEqual(profile.programChoice,{firm:'e8',program})
   assert.equal(profile.preset,undefined)
   assert.equal(w.TaliRevisionEntry.setup.values(profile,'USD').program,program)
   if(!daily){
    assert.equal(profile.firmRules.dailyLoss,undefined)
    assert.equal(profile.firmRules.dailyReset,undefined)
   }else{
    assert.equal(profile.firmRules.dailyReset,'00:00')
    assert.equal(profile.firmRules.dailyResetZone,'Europe/Athens')
    assert.equal(profile.firmRules.dailyLoss.base,'starting')
    assert.equal(profile.firmRules.dailyFrom,'sod_balance')
   }
  }finally{w.close()}
 }
})

test('E8 trial requires a matching login and explicit confirmation, then saves only trial terms',async()=>{
 const detected={...fpDetected,broker:'E8 Markets'}
 const {w,puts}=await openSetup({detected,loseFirst:true})
 try{
  tap(w,'[data-e8-trial]');tap(w,'[data-trial-size="100000"]')
  const form=q(w,'#linkRules')
  for(const [k,x] of Object.entries({target:6,daily:4,overall:6}))form.elements[k].value=x
  form.requestSubmit();assert.equal(puts.length,0)
  form.elements.agree.checked=true;form.requestSubmit();await until(()=>q(w,'#trialNotice')?.textContent.includes('Retry'))
  form.requestSubmit();await until(()=>puts.length===2)
  assert.deepEqual(puts[0],puts[1])
  assert.deepEqual(puts[0].profile,{schema_version:1,status:'saved',type:'trial',size:{currency:'USD',amount:'100000'},trial:{target:'6',daily:'4',overall:'6'}})
 }finally{w.close()}
 const mismatch=await openSetup({detected,cardBroker:'Different broker'})
 try{
  assert.equal(q(mismatch.w,'[data-e8-trial]'),null)
  assert.equal(mismatch.w.eval("selectedE8({firm:'e8',size:'50000',program:'e8One4',stage:'1',count:'1'},'USD',{card:{status:'active',broker_name:'Different broker'}})"),null)
 }finally{mismatch.w.close()}
})

test('authenticated Home keeps the selected scene and sky through refresh',async()=>{
 const {w}=await founderSetup('active')
 try{
  click(w,'[data-scene-open]')
  assert.equal(w.document.querySelectorAll('.sceneChoice').length,6)
  click(w,'[data-phase="3"]');click(w,'[data-land="arctic"]')
  const svg=q(w,'.horizon[data-scene="arctic"][data-light="3"]>.skyArt')
  assert.ok(svg);w.eval('render(true)')
  assert.equal(q(w,'.horizon>.skyArt'),svg)
 }finally{w.close()}
})

test('resume E8 founder draft into trial, reopen saved terms',async()=>{
 const detected={...fpDetected,broker:'E8 Markets'}
 const profile={...draft,draft:{firm:'e8'}}
 const {w,puts}=await openSetup({detected,profile,version:3,listed:profile})
 try{
  tap(w,'[data-e8-trial]');tap(w,'[data-trial-size]')
  const form=q(w,'#linkRules')
  for(const [k,x] of Object.entries({target:6,daily:4,overall:6}))form.elements[k].value=x
  form.elements.agree.checked=true;form.requestSubmit();await until(()=>puts.length===1)
  assert.equal(puts[0].base_version,3)
 }finally{w.close()}
 const saved=puts[0].profile
 const next=await founderSetup('active',{detected,profile:saved,version:4,listed:saved})
 try{
  next.w.eval('page="accounts";render()');click(next.w,'[data-profile-id="mtapi:7"]')
  await until(()=>q(next.w,'#trialPreview'))
  assert.match(q(next.w,'#trialPreview').textContent,/Your saved terms/)
  assert.equal(next.puts.length,0)
 }finally{next.w.close()}
})

test('Founder Home retains Check panels, Telegram avatar restrictions and plan isolation',async()=>{
 const {w}=await founderSetup('active')
 try{
  assert.deepEqual(Array.from(w.document.querySelectorAll('[data-desk]'),b=>b.dataset.desk),['Performance','Trades','News','Routine','Portfolio'])
  assert.ok(q(w,'.horizon [data-check-session]'))
  for(const url of ['https://t.me/i/userpic/320/test.jpg','https://cdn1.cdn-telegram.org/file/test.jpg','https://t.me.example.org/i/userpic/invalid','http://t.me/i/userpic/invalid','https://t.me/other']){
   const allowed=url.endsWith('.jpg')
   w.eval('workspaceUser.photo='+JSON.stringify(url)+';render()')
   const img=q(w,'button.profile-avatar img')
   assert.equal(!!img,allowed)
   if(img){assert.equal(img.getAttribute('referrerpolicy'),'no-referrer');img.dispatchEvent(new w.Event('load'));assert.equal(img.hidden,false)}
  }
  w.eval("routineState={date:'2026-12-19',timezone:'UTC'};routine={plan:{accountRef:'abc',dayType:'trading',maxTrades:0}}")
  assert.equal(w.eval("accountPlan({id:'mtapi:7'})"),null)
  assert.equal(w.eval("sessionData({id:'legacy:abc',currency:'USD',freshness:'fresh',connectionStatus:'active',historyUntil:Date.now()+1000,validUntil:Date.now()+1000,closed:[]}).cap"),0)
 }finally{w.close()}
})
test('A different connected firm pauses before any rules can be applied',async()=>{
 const {w,puts}=await founderSetup(null,{cardBroker:'FundingPips'})
 try{
  click(w,'[data-open=add]');await until(()=>q(w,'#connectAccountForm'))
  click(w,'[data-firm-guide=e8]')
  const f=q(w,'#connectAccountForm');f.elements.token.value=brokerInput;f.requestSubmit()
  await until(()=>title(w)==='Check your login')
  assert.equal(q(w,'#linkRules'),null)
  assert.deepEqual(puts,[])
  assert.ok(q(w,'#dialog [data-profile-id="mtapi:7"]'))
 }finally{w.close()}
})

test('returning traders can fill a missing reset directly, preserving their saved amounts',async()=>{
 for(const broker of ['Fixture','Pipster','E8 Markets']){
  const profile=structuredClone(savedProfile)
  delete profile.firmRules.dailyReset;delete profile.firmRules.dailyResetZone
  if(broker==='Pipster')profile.programChoice={firm:'pipster',program:'pip2'}
  if(broker==='E8 Markets'){
   profile.programChoice={firm:'e8',program:'e8Classic'}
   profile.evaluation.phaseCount=1;profile.size.amount='50000'
  }
  const {w,puts}=await founderSetup('active',{profile,listed:profile,detected:{...fpDetected,broker}})
  try{
   click(w,'button.profile-avatar');click(w,'.menurow[data-profile-id]')
   await until(()=>q(w,'[data-setup-edit]'))
   assert.doesNotMatch(q(w,'#dialog').textContent,/Monitoring off|No room to trade/i)
   click(w,'[data-setup-edit]')
   const f=q(w,'#linkRules')
   assert.equal(title(w),'Set your limits')
   assert.equal(q(w,'#advancedRules').open,true)
   assert.equal(f.elements.reset.disabled,false)
   assert.equal(f.elements.reset.value,broker==='Fixture'?'':broker==='Pipster'?'17:00':'00:00')
   assert.equal(f.elements.basis.value,'sod_balance')
   assert.equal(puts.length,0)
   f.elements.reset.value='14:30';f.elements.zone.value='UTC'
   f.requestSubmit();await until(()=>title(w)==='Review account')
   f.elements.confirmRules.checked=true;f.requestSubmit();await until(()=>puts.length===1)
   assert.equal(puts[0].profile.firmRules.dailyReset,'14:30')
   assert.equal(puts[0].profile.firmRules.dailyResetZone,'UTC')
   assert.equal(puts[0].profile.firmRules.dailyLoss.value,'5')
  }finally{w.close()}
 }
})

test('FundingPips suggests the published winter clock only on a matched login and allows a dashboard override',async()=>{
 for(const masked_login of ['…1234','…4321']){
  const {w,puts}=await openSetup({detected:{...fpDetected,masked_login}})
  try{
   tap(w,'[data-program="2step_pro"]');tap(w,'[data-stage="1"]');tap(w,'[data-size="50000"]')
   const f=q(w,'#linkRules');f.requestSubmit();await until(()=>title(w)==='Set your limits')
   assert.equal(f.elements.reset.value,masked_login==='…1234'?'00:00':'')
   if(masked_login==='…1234'){
    assert.equal(f.elements.zone.value,'Europe/Athens')
    assert.equal(f.elements.mode.value,'static')
    assert.equal(q(w,'[data-dashboard-clock]'),null)
    f.elements.reset.value='20:00';f.elements.zone.value='UTC'
    f.elements.zone.dispatchEvent(new w.Event('input',{bubbles:true}))
    assert.equal(f.elements.reset.value,'20:00');assert.equal(f.elements.zone.value,'UTC')
   }else assert.equal(q(w,'[data-use-clock]'),null)
   assert.equal(puts.length,0)
  }finally{w.close()}
 }
})

test('missing and failed Telegram URLs use one session-only avatar request, never after logout',async()=>{
 for(const photo of [null,'https://t.me/i/userpic/320/missing.jpg']){
  let calls=0,finish
  const {w}=await founderSetup('active',{photo,avatar:(opts,reply)=>{
    calls++;assert.equal(opts.headers.Authorization,'Bearer '+session)
    return new Promise(resolve=>{finish=()=>resolve(reply({jpeg:'/9j/AA=='}))})
  }})
  try{
   if(photo)q(w,'button.profile-avatar img').dispatchEvent(new w.Event('error'))
   await until(()=>!!finish)
   click(w,'button.profile-avatar')
   if(photo)w.eval('clearWorkspace()')
   finish();await pause(30)
   assert.equal(calls,1)
   assert.equal(w.document.querySelectorAll('.profile-avatar img[src^="data:image/jpeg"]').length,photo?0:2)
   assert.doesNotMatch(JSON.stringify(w.localStorage),/9j\//)
  }finally{w.close()}
 }
})

test('Add limit details on the card opens the missing reset without a review loop',async()=>{
 const profile=structuredClone(savedProfile)
 delete profile.firmRules.dailyReset;delete profile.firmRules.dailyResetZone
 const {w,puts}=await founderSetup('active',{profile,listed:profile,detected})
 try{
  click(w,'[data-page=accounts]')
  click(w,'.walletCard [data-fill-limits]')
  await until(()=>title(w)==='Set your limits')
  assert.equal(q(w,'#advancedRules').open,true)
  assert.equal(w.document.activeElement.name,'reset')
  assert.equal(puts.length,0)
 }finally{w.close()}
})

test('ordinary /app supports manual setup with no owner grants or program presets',async()=>{
 const {w,puts}=await openSetup({ordinary:true})
 try{
  assert.equal(q(w,'[data-firm], [data-program], [data-trial-size], #mobile [data-page="discipline"]'),null)
  tap(w,'[data-pick="stage"][data-answer="1"]');tap(w,'[data-pick="count"][data-answer="2"]');tap(w,'[data-size="50000"]')
  const f=q(w,'#linkRules');f.requestSubmit()
  await until(()=>title(w)==='Set your limits')
  assert.equal(f.elements.ref.querySelector('[value="lower"]').disabled,true)
  for(const [name,n] of [['daily',5],['overall',10],['target',8]])tap(w,`[data-pick="${name}"][data-answer="${n}"]`)
  f.requestSubmit();await until(()=>title(w)==='Review account')
  f.elements.confirmRules.checked=true;f.requestSubmit();await until(()=>puts.length===1&&q(w,'#overlay').hidden)
  const {profile}=puts[0]
  assert.equal(profile.status,'saved');assert.equal(profile.firmRules.dailyLoss.value,'5')
  assert.equal(profile.preset,undefined);assert.equal(profile.programChoice,undefined)
 }finally{w.close()}
})
test('ordinary /app can disconnect its own key only after confirmation, without archive privileges',async()=>{
 const opts={ordinary:true}
 const {w}=await founderSetup('active',opts)
 try{
  w.eval('page="accounts";render()');click(w,'[data-wallet="mtapi:7"]')
  assert.equal(q(w,'[data-archive],[data-manage]'),null)
  click(w,'[data-remove-login="mtapi:7"]');assert.ok(q(w,'[data-confirm-remove]'));assert.ok(!opts.removed)
  click(w,'[data-close]');assert.ok(!opts.removed)
  w.eval('open("switch")');click(w,'[data-remove-login="mtapi:7"]');click(w,'[data-confirm-remove]')
  await until(()=>opts.removed&&w.eval('accounts.length===0')&&q(w,'#overlay').hidden)
 }finally{w.close()}
})

async function legacyWidget(){
 const a=api(),base=a.fetch,posts=[]
 a.fetch=async(url,opts={})=>{
  const path=new URL(url).pathname,ok=body=>({ok:true,status:200,json:async()=>body})
  if(path==='/auth/telegram/config')return ok({loginDomain:config.loginDomain,canonicalLoginDomain:config.loginDomain,
    authMode:'legacy_widget',botUsername:'TaliTradeBot',canonicalBotUsername:'TaliTradeBot',hasBotToken:true})
  if(path==='/auth/telegram'){
   posts.push(JSON.parse(opts.body))
   assert.equal(opts.method,'POST');assert.equal(opts.credentials,'omit')
   return ok({ok:true,access_token:session})
  }
  return base(url,opts)
 }
 const w=await boot(a)
 const frame=()=>q(w,'#telegramWidget iframe')
 await until(frame)
 const data={id:123,auth_date:1730000000,hash:'b'.repeat(64),first_name:'Test'}
 const send=(source,origin='https://oauth.telegram.org',body={event:'auth_user',auth_data:data})=>{
  w.dispatchEvent(new w.MessageEvent('message',{origin,source,data:JSON.stringify(body)}))
 }
 return {w,posts,frame,send,data}
}

test('legacy login accepts a single signed payload only from the active Telegram frame under strict CSP',async()=>{
 const {w,posts,frame,send,data}=await legacyWidget()
 try{
  const src=new URL(frame().src),source=frame().contentWindow
  assert.equal(src.origin,'https://oauth.telegram.org');assert.equal(src.pathname,'/embed/TaliTradeBot')
  assert.equal(src.searchParams.get('origin'),w.location.origin)
  assert.equal(src.searchParams.get('return_to'),w.location.origin+'/app')
  assert.ok(!html.includes('unsafe-eval')&&!html.includes('data-onauth'))
  send(source,'https://oauth.telegram.org.invalid');send(w);send(source,'null')
  send(source,undefined,{event:'auth_user',init:true,auth_data:data})
  assert.equal(posts.length,0)
  assert.equal(title(w),'Sign in with Telegram')
  assert.equal(q(w,'[data-sign-in]').hidden,true)
  click(w,'#overlay');assert.equal(frame().contentWindow,source);assert.ok(q(w,'#shell').inert)
  send(source,undefined,{event:'unauthorized'})
  assert.ok(!frame()&&q(w,'[data-sign-in]')&&!q(w,'[data-sign-in]').hidden)
  click(w,'[data-sign-in]');await until(()=>frame()&&frame().contentWindow!==source)
  send(source);assert.equal(posts.length,0)
  const fresh=frame().contentWindow
  send(fresh);send(fresh)
  await until(()=>w.eval('workspaceAccepted'))
  assert.deepEqual(posts,[data]);assert.equal(frame(),null)
  assert.equal(w.localStorage.getItem('tali_session_token_v1'),session)
  assert.ok(!w.location.href.includes(data.hash))
 }finally{w.close()}
})
test('closing the login prompt invalidates a pending callback, malformed data never reaches the API',async()=>{
 const {w,posts,frame,send}=await legacyWidget()
 try{
  const first=frame().contentWindow
  send(first,undefined,{event:'auth_user',auth_data:{id:123,hash:'bad'}})
  await until(()=>q(w,'[data-sign-in]')&&!frame())
  click(w,'[data-sign-in]');await until(frame)
  const second=frame().contentWindow
  w.document.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}))
  assert.equal(frame(),null);assert.ok(q(w,'#shell').inert);send(second);send(first)
  assert.equal(posts.length,0);assert.equal(w.localStorage.getItem('tali_session_token_v1'),null)
 }finally{w.close()}
})

test('portal handles configuration failure without opening the workspace or retrying automatically',async()=>{
 const a=api(),base=a.fetch
 let attempts=0
 a.fetch=async(...args)=>{if(!attempts++)throw Error('offline');return base(...args)}
 const w=await boot(a)
 try{
  await until(()=>q(w,'#portalAction [role=alert]'))
  assert.equal(attempts,1);assert.ok(q(w,'#shell').inert)
  click(w,'[data-sign-in]');await until(()=>q(w,'[data-oidc-start]'))
  assert.equal(attempts,2);assert.equal(q(w,'#portalAction [role=alert]'),null)
 }finally{w.close()}
})

const oidcVisit={callback:true,url:'https://www.talitrade.com/app#id_token=fixture-id&state=fixture-state'}
test('fresh Telegram entry opens the first firm chooser once, offers setup later and never connects silently',async()=>{
 const a=api(),w=await boot(a,oidcVisit)
 try{
  await until(()=>q(w,'#linkWelcome'))
  assert.equal(q(w,'#linkWelcome h2').textContent,'Choose your firm')
  assert.equal(q(w,'#connectAccountForm [name=token]').value,'')
  const later=[...w.document.querySelectorAll('#dialog [data-close]')].find(b=>b.textContent==='Set up later')
  assert.ok(later);later.click()
  await w.eval('refreshWorkspace()')
  assert.ok(q(w,'#overlay').hidden);assert.ok(q(w,'#main .welcome [data-open=add]'))
  assert.deepEqual(a.calls.filter(c=>c.method==='POST').map(c=>c.path),['/auth/telegram/oidc'])
 }finally{w.close()}
})
for(const reason of ['restored','connected','missing listing','provider closed','archived','unknown legacy','invalid card']){
 test('skip automatic account setup for '+reason,async()=>{
  const a=api(),base=a.fetch
  a.connected=reason==='connected';a.allowed=reason!=='provider closed'
  a.fetch=async(url,opts={})=>{
   const path=new URL(url).pathname,ok=data=>({ok:true,status:200,json:async()=>data})
   if(path==='/account-workspace/state'&&reason==='archived')return ok({archived:['mtapi:7']})
   if(path==='/auth/me'&&reason==='unknown legacy')return ok({user:{telegram_user_id:'900000001'},accounts:[{connector_type:'other'}]})
   if(path==='/connectors/matchtrader-api/connections'){
    if(reason==='missing listing')return ok({service:{accepting_connections:true}})
    if(reason==='invalid card')return ok({service:{accepting_connections:true},connections:[{card:{}}]})
   }
   return base(url,opts)
  }
  const w=await boot(a,reason==='restored'?{token:session}:oidcVisit)
  try{
   await until(()=>w.eval('workspaceAccepted&&!workspaceBusy'))
   assert.ok(q(w,'#overlay').hidden);assert.equal(q(w,'#connectAccountForm'),null)
   assert.equal(w.eval('welcomePending'),false)
  }finally{w.close()}
 })
}

test('risk center imports earlier records only after confirming the current login',async()=>{
 const a=api(),base=a.fetch,requests=[]
 a.connected=true
 let replyMode='failed'
 a.fetch=async(url,opts={})=>{
  const path=new URL(url).pathname
  if(!path.endsWith('/backfill'))return base(url,opts)
  requests.push({path,method:opts.method,body:JSON.parse(opts.body),auth:opts.headers.Authorization})
  return {ok:replyMode==='success',status:replyMode==='success'?200:409,json:async()=>({
    ok:true,lower_bound:'account_created_at',queued:['closed_positions','ledgers'],already_requested:[],background_refresh_enabled:true})}
 }
 const w=await boot(a,{token:session})
 try{
  await until(()=>w.eval('workspaceAccepted&&accounts.length===1&&!workspaceBusy'))
  const show=()=>w.eval("Object.assign(accounts[0],{historyRecovery:'available',freshness:'fresh',validUntil:Date.now()+60000});page='guardian';render()")
  show()
  click(w,'[data-history-offer]')
  assert.equal(requests.length,0)
  click(w,'#cancelHistory')
  assert.equal(requests.length,0)
  click(w,'[data-history-offer]')
  w.eval('accounts[0].validUntil=0')
  click(w,'#confirmHistory')
  assert.equal(requests.length,0)
  click(w,'#cancelHistory')
  show()
  click(w,'[data-history-offer]')
  click(w,'#confirmHistory')
  await until(()=>/unconfirmed/.test(q(w,'#historyResult')?.textContent))
  assert.equal(requests.length,1)
  click(w,'#cancelHistory')
  replyMode='success'
  show()
  click(w,'[data-history-offer]')
  click(w,'#confirmHistory')
  click(w,'#confirmHistory')
  await until(()=>/import queued/.test(q(w,'#historyResult')?.textContent))
  assert.equal(requests.length,2)
  assert.deepEqual(requests[1],{path:'/connectors/matchtrader-api/connections/7/backfill',method:'POST',body:{range:'all'},auth:'Bearer '+session})
 }finally{w.close()}
})


test('dashboard opening needs a fresh selected account and an explicit single save',async()=>{
 const a=api(),base=a.fetch,requests=[]
 a.connected=true
 a.fetch=async(url,opts={})=>{
  const path=new URL(url).pathname
  if(!path.endsWith('/dashboard-opening'))return base(url,opts)
  requests.push({path,method:opts.method,body:JSON.parse(opts.body)})
  return {ok:true,status:200,json:async()=>({saved:true,connection_id:7,firm_day:'2026-11-20'})}
 }
 const w=await boot(a,{token:session})
 try{
  await until(()=>w.eval('workspaceAccepted&&accounts.length===1&&!workspaceBusy'))
  const show=()=>w.eval("Object.assign(accounts[0],{type:'Evaluation',freshness:'fresh',validUntil:Date.now()+60000});Object.assign(accounts[0].rules[0],{dashboardDay:'2026-11-20',expiry:Date.now()+60000});page='guardian';render()")
  show()
  click(w,'[data-dashboard-day]')
  click(w,'#saveFirmDay')
  assert.equal(requests.length,0)
  q(w,'#firmOpen').value='50,000.00';q(w,'#firmFloor').value='48500'
  w.eval('accounts[0].validUntil=0')
  click(w,'#saveFirmDay')
  assert.equal(requests.length,0)
  w.eval('closeDialog()');show()
  click(w,'[data-dashboard-day]')
  q(w,'#firmOpen').value='50,000.00';q(w,'#firmFloor').value='48500'
  click(w,'#saveFirmDay');click(w,'#saveFirmDay')
  await until(()=>requests.length===1&&q(w,'#overlay').hidden)
  assert.deepEqual(requests,[{path:'/connectors/matchtrader-api/connections/7/dashboard-opening',method:'PUT',
   body:{firm_day:'2026-11-20',opening_equity:'50000.00',threshold:'48500'}}])
 }finally{w.close()}
})


// Two independent synthetic identities. A disconnected view must never retain
// the on state, and a reconnect must use a fresh, matching subscription.
for(const [state,label] of [
 ['verified','Telegram daily loss alerts on.'],
 ['off','Account alerts off.'],
 ['waiting','Daily loss alerts paused.'],
 [null,'Daily loss alerts unavailable.']
])test('Telegram coverage after reconnect for '+(state||'control'),async()=>{
 const a=api();a.connected=true
 const base=a.fetch
 const reply=async body=>({ok:true,status:200,json:async()=>body})
 a.fetch=async(url,opts)=>{
  const path=new URL(url).pathname
  if(path!=='/auth/telegram/config')assert.equal(opts?.headers?.Authorization,'Bearer '+session)
  if(path==='/auth/me')return reply({user:{telegram_user_id:state==='verified'?'101001':'202002',first_name:'Fixture'},accounts:[]})
  if(path==='/account-setup/profiles')return reply({profiles:[{connection_id:7,profile:{status:'saved',type:'evaluation',size:{amount:'50000',currency:'USD'}}}]})
  if(path.endsWith('/snapshot')){
   if(a.offline)throw new Error('Offline')
   const stamp=new Date().toISOString()
   const f={status:'fresh',is_stale:false,last_success_at:stamp,last_error:null}
   return reply({connection:{id:7,account_key:'mtapi:7',currency:'USD',status:'active'},summary:{balance:50000,equity:48800,fetched_at:stamp},freshness:{summary:f,positions:f,pending_orders:f,closed_positions:f},positions:[],pending_orders:[],history:{coverage_status:'complete_for_requested_range',closed_entry_count:0,period_stats:{net_profit:0}},background_refresh:{enabled:true},server_time:stamp,account_alerts:state&&{state,expires:new Date(Date.now()+55000).toISOString()},guardian_progress:{connection_id:7,currency:'USD',server_time:stamp,features:{firm_reset:true},daily_pnl:{day_end:new Date(Date.now()+86400000).toISOString(),status:'verified',value:0},rows:[{id:'daily_loss',stale:false,measurable:true,alert_eligible:true,counted_from:'sod_higher',reference:{status:'verified'},status:'near',remaining:'300',limit:'1500'},{id:'overall_drawdown',stale:false,measurable:true,status:'within',remaining:'2500',limit:'3000'}]}})
  }
  return base(url,opts)
 }
 const w=await boot(a,{token:session})
 try{
  await until(()=>w.eval('workspaceAccepted && !workspaceBusy && accounts.length===1'))
  const msg=()=>w.eval('telegramLabel(current())')
  assert.equal(w.eval('current().alertCoverage'),state)
  assert.ok(msg().startsWith(label))
  assert.ok(w.eval('notificationContent()').includes(label))
  assert.equal(w.eval('current().limitAlerts'),state==='verified')
  a.offline=true;await w.eval('refreshWorkspace()')
  assert.ok(!w.eval('current()?.limitAlerts'))
  a.offline=false;await w.eval('refreshWorkspace()')
  assert.equal(w.eval('current().alertCoverage'),state)
  assert.equal(w.eval('current().limitAlerts'),state==='verified')
  assert.ok(msg().startsWith(label))
 }finally{w.close()}
})

test('active login key replacement uses rotate once, retains setup and never arms protection',async()=>{
 const {w,posts,puts}=await founderSetup('active',{ordinary:true,saved:true});
 try{
  await w.eval("openConnectionForm()");
  click(w,'[data-existing-accounts]');
  assert.ok(q(w,'[data-existing-pro="mtapi:7"]'));
  click(w,'[data-existing-key="mtapi:7"]');
  await until(()=>q(w,'#connectAccountForm'));
  const f=q(w,'#connectAccountForm');
  f.elements.token.value=brokerInput;
  f.requestSubmit();
  assert.deepEqual(posts,[]);
  assert.match(f.textContent,/Keep Trading off/);
  f.elements.confirmReplacement.click();f.requestSubmit();
  assert.equal(f.elements.token.value,'');
  await until(()=>title(w)==='API key replaced');
  assert.deepEqual(posts,['/connectors/matchtrader-api/connections/7/rotate']);
  assert.equal(puts.length,0);
  assert.ok(!w.document.documentElement.innerHTML.includes(brokerInput));
  assert.ok(!Object.values(w.localStorage).includes(brokerInput));
 }finally{w.close()}
});
test('duplicate connect offers existing Guardian account without silently rotating or retaining a key',async()=>{
 const {w,posts}=await founderSetup('active',{ordinary:true,reject:true});
 try{
  await w.eval("openConnectionForm()");
  const f=q(w,'#connectAccountForm');
  f.elements.token.value=brokerInput;f.requestSubmit();
  await until(()=>title(w)==='Use a linked account');
  assert.equal(f.elements.token.value,'');
  assert.equal(q(w,'#linkToken'),null);
  assert.ok(q(w,'[data-existing-pro="mtapi:7"]'));
  assert.deepEqual(posts,['/connectors/matchtrader-api/connections']);
 }finally{w.close()}
});

for(const [label,settings,expected] of [
 ['lost acknowledgment',{lost:true},'API key replaced'],
 ['paused',{paused:true},'Sync remains paused'],
 ['starts paused',{paused:true,initial:'paused'},'Sync remains paused'],
 ['deferred',{jobs:['deferred']},'Verification was deferred'],
 ['failed',{jobs:['failed']},'Verification failed'],
 ['cancelled',{jobs:['cancelled']},'Replacement was cancelled'],
 ['foreign connection',{other:true},'Replacement not confirmed'],
 ['foreign job',{mismatch:true},'Replacement not confirmed'],
 ['unknown state',{jobs:['unexpected']},'Replacement not confirmed'],
 ['delayed',{jobs:['pending','succeeded']},'API key replaced'],
 ['resume',{pending:'12345678-1234-4321-8123-123456789012'},'API key replaced'],
 ['closed',{},'closed']
]){
 test('async replacement · '+label,async()=>{
  const opt={ordinary:true,saved:true,jobs:['succeeded'],reads:[],...settings};
  let release;
  if(label==='closed')opt.wait=new Promise(resolve=>{release=resolve});
  const {w,posts,puts}=await founderSetup(opt.initial||'active',opt);
  try{
   await w.eval('openConnectionForm()');
   click(w,'[data-existing-accounts]');
   click(w,'[data-existing-key="mtapi:7"]');
   if(settings.initial)await until(()=>q(w,'#dialog').textContent.includes('stay paused'));
   if(!settings.pending){
    await until(()=>q(w,'#connectAccountForm'));
    const f=q(w,'#connectAccountForm');
    f.elements.token.value=brokerInput;
    f.elements.confirmReplacement.click();
    f.requestSubmit();
    assert.equal(f.elements.token.value,'');
   }
   await until(()=>opt.reads.length);
   if(release){
    w.eval('closeDialog()');release();await pause(30);
    assert.equal(q(w,'#overlay').hidden,true)
   }else await until(()=>q(w,'#dialog').textContent.includes(expected));
   if(!settings.pending)assert.equal(opt.correct,true);
   assert.equal(posts.length,settings.pending?0:1);
   assert.equal(opt.reads.length,label==='delayed'?2:1);
   for(const read of opt.reads)assert.deepEqual(read,['/connectors/matchtrader-api/connections/7/rotations/'+opt.pending,'GET',undefined]);
   assert.equal(puts.length,0);
   assert.ok(!w.document.documentElement.innerHTML.includes(brokerInput));
   assert.ok(!Object.values(w.localStorage).includes(brokerInput));
  }finally{w.close()}
 })
}

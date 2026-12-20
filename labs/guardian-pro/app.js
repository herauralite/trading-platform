/* The offline browser is an interactive paper client, never an authority for paid access. */
'use strict'
const $=id=>document.getElementById(id)
const bind=(id,fn)=>$(id).onclick=fn
const {cases,defaults,config,tick}=Examples, engine=GuardianEngine
const num=v=>v.toLocaleString('en-US'), money=v=>(v<0?'−':'')+'$'+num(Math.abs(v)/100)
const signed=v=>(v>0?'+':'')+money(v)
const choice=id=>$(id).selectedOptions[0].textContent
const icons={
  trail:'<path d="M3 17 9 11l4 4L22 5M15 5h7v7M3 21h7v-2h6v-2h5"/>',
  protect:'<path d="M12 2 3 6v6q0 7 9 10 9-3 9-10V6Z"/><path d="m8 12 3 3 5-6"/>'}
function icon(k){return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[k]}</svg>`}
$('art').innerHTML=arctic()
$('scenario').innerHTML=Object.entries(cases).map(([k,[label]])=>`<option value="${k}">${label}</option>`).join('')
// The optional host supplies a frozen, sanitized baseline. It can never grant consent.
const importedRules=/* PAPER_DRAFT */null
const captured=/* ACCOUNT_SAMPLE */null
const linkedRoom=captured?captured.balance-Math.max(captured.dayFloor,captured.totalFloor):0
const linkedBuffer=Math.min(defaults.buffer,Math.max(100,Math.floor(linkedRoom/500)*100))
const originalFoot=$('assumptions').textContent
const key='tt.pro.paper.v1'
let memory
try{memory=JSON.parse(localStorage.getItem(key))}catch{}
function readRules(id){
 const r=memory?.[id]
 return r&&typeof r.trail==='boolean'&&typeof r.protect==='boolean'&&(r.trail||r.protect)&&
   [['distance',2,30],['activation',5,40],['buffer',5000,35000]].every(([k,min,max])=>Number.isInteger(r[k])&&r[k]>=min&&r[k]<=max)?
   {activation:r.activation,distance:r.distance,buffer:r.buffer,trail:r.trail,protect:r.protect}:{...defaults}
}
const storedRules={alpine:readRules('alpine'),summit:readRules('summit')}
let killed=memory?.killed===true, paid=false, example=!killed&&!memory, consent=false, armed=example
if(captured){
 const label=captured.sample?'TaliTrade sample · ':'Snapshot · '
 const option=new Option(label+money(captured.balance),'linked')
 $('account').appendChild(option)
 if(!captured.sample)$('account').value='linked'
 storedRules.linked={...defaults,buffer:linkedBuffer}
}
let account=$('account').value, side='long', name='rally', rules={...storedRules[account]}
function configuration(r,pro){
 const cfg=config(account,side,r,pro)
 if(account==='linked')Object.assign(cfg,{balance:captured.balance,dayFloor:captured.dayFloor,totalFloor:captured.totalFloor})
 return cfg
}
if(importedRules){
 storedRules[account]=rules={...importedRules}
}
let frame=0,frames,quotes,free,states,timer=null,speed=1,expanded=false,notes=[],draft
function save(){
 try{
   localStorage.setItem(key,JSON.stringify({alpine:storedRules.alpine,summit:storedRules.summit,killed}))
   return account!=='linked'
 }catch{return false}
}
function note(text){notes.push({seq:frame,kind:'control',text})}
function pausePlayback(){clearInterval(timer);timer=null}
function reset(n=0){
 pausePlayback()
 frame=0;expanded=false;notes=[]
 const cfg=configuration(rules,example||paid)
 $('assumptions').textContent=account==='linked'?originalFoot.replace('All limits are examples.',captured.sample?
   'Sample account limits. No live data.':'Frozen starting equity and limits. Refresh to start over with an updated snapshot. No live orders.'):originalFoot
 cfg.consent=example||consent
 frames=cases[name][2].length;quotes=[]
 states=[engine.create(cfg)];free=[engine.create({...cfg,pro:false,consent:false})]
 note(example?'Preset Pro example. No account permissions granted.':armed?'Paper automation armed for this account.':'Monitoring only. No new automated actions.')
 while(frame<n) advance()
 render()
}
function advance(){
 if(frame>=frames)return
 const s=states[frame],f=free[frame]
 const q=tick(name,frame+1,s.config,!!s.remaining&&armed&&!killed&&(example||(paid&&consent)))
 if(!s.pending)delete q.reconcile
 const ns=engine.step(s,q)
 quotes.push(q); states.push(ns)
 free.push(engine.step(f,{...q,armed:false,reconcile:undefined}))
 frame++
 if((ns.status==='stale'||!ns.verified)&&armed){armed=false;note('Data interrupted. Resume manually after a fresh quote.')}
}
function play(){
 if(timer){pausePlayback();render();return}
 if(frame>=frames)reset()
 timer=setInterval(()=>{advance();if(frame>=frames)pausePlayback();render()},540/speed)
 render()
}
function seek(i){
 pausePlayback()
 if(i<frame){
  quotes.length=i;states.length=i+1;free.length=i+1
  notes=notes.filter(e=>e.seq<=i)
  frame=i
  note('Replay rewound. Current permission controls still apply.')
 }
 while(frame<i)advance()
 render()
}
function newExample(){
 if(killed)return unlock()
 paid=false;example=true;consent=false;armed=true;rules={...defaults,buffer:account==='linked'?linkedBuffer:defaults.buffer}
 name='rally';side='long';$('scenario').value=name;closeDialog();reset(0);play();focusReplay()
}
function focusReplay(){document.querySelector('.workspace').scrollIntoView({block:'start'})}
function enabled(s,k){
 return armed&&!killed&&(example||(paid&&consent))&&rules[k]&&s.remaining>0&&!s.pending
}
function draw(){
 const s=states[frame],c=s.config
 const w=Math.max(230,$('chart').clientWidth),h=$('chart').clientHeight||190,pad=13,right=w-53
 const bullish=side==='long',dir=bullish?1:-1
 const boundary=c.entry+dir*(s.floor+(enabled(s,"protect")?c.buffer:0)-c.balance+c.fee)/c.pointValue
 const onChart=Math.abs(boundary-c.entry)<=130
 const visibleBoundary=onChart?boundary:c.entry
 const max= Math.max(c.entry+18,visibleBoundary,c.initialStop,...quotes.map(q=>q.ask))+5
 const min= Math.min(c.entry-18,visibleBoundary,c.initialStop,...quotes.map(q=>q.bid))-5
 const x=i=>8+(right-16)*i/frames, y=p=>pad+(max-p)/(max-min)*(h-2*pad)
 const cut=frame<1?0:Math.min(frame,s.seq)
 let svg='',path=`M${x(0)} ${y(c.initialStop)}`,prev=c.entry
 const rule=(p,col,dash='',txt=num(Math.round(p)))=>`<path d="M0 ${y(p)}H${right}" stroke="${col}" stroke-dasharray="${dash}"/><text x="${w-1}" y="${y(p)+4}" fill="${col==='#273b50'?'#95abc3':col}" text-anchor="end">${txt}</text>`
 const labels=[s.stop,boundary]
 for(let i=1;i<=5;i++){
  let v=Math.round((min+(max-min)*i/6)/5)*5
  if(labels.every(l=>Math.abs(y(v)-y(l))>16)){svg+=rule(v,'#273b50');labels.push(v)}
 }
 if(onChart)svg+=`<rect x="0" y="${bullish?y(boundary):0}" height="${bullish?h-y(boundary):y(boundary)}" width="${right}" fill="#f4966b" opacity=".045"/>`
 if(onChart)svg+=rule(boundary,'#f5be76','4 5')
 const bw=Math.max(2,Math.min(12,(right-16)/frames*.62))
 for(let i=1;i<=frame;i++){
   const q=quotes[i-1],v=bullish?q.bid:q.ask
   if(q.ageMs>3000){svg+=`<rect x="${x(i)-bw/2}" width="${bw}" height="${h}" opacity=".06" fill="#ffcb92"/>`;continue}
   const col=v>=prev?'#64e5bb':'#f58991', b=Math.min(y(v),y(prev)),size=Math.max(2,Math.abs(y(v)-y(prev)))
   svg+=`<g opacity="${i>cut?.38:1}"><path d="M${x(i)} ${b-3}v${size+6}" stroke="${col}" stroke-width="1.3"/><rect x="${x(i)-bw/2}" y="${b}" width="${bw}" height="${size}" rx="1.3" fill="${col}"><title>Quote ${i} · ${num(v)}</title></rect></g>`
   prev=v
 }
 for(let i=1;i<=cut;i++)path+=`H${x(i)}V${y(states[i].stop)}`
 svg+=`<path d="${path} H${cut===0?right:x(cut)+3}" stroke="#66caff" stroke-width="2.2" stroke-linejoin="round" fill="none"/>`
 if(Math.abs(y(s.stop)-y(boundary))>14)svg+=`<text x="${w-1}" y="${y(s.stop)+4}" text-anchor="end" fill="#66caff">${num(s.stop)}</text>`
 if(s.status==='closed')svg+=`<circle cx="${x(cut)}" cy="${y(s.exit)}" r="5" stroke="#e2f9ff" stroke-width="2" fill="#147eb2"><title>Filled at ${num(s.exit)}</title></circle>`
 $('chart').innerHTML=`<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="US30 ${side}. Quote ${frame} of ${frames}. Last stop ${s.stop}." font-size="11">${svg}</svg>`
}
function render(){
 const s=states[frame],f=free[frame],c=s.config
 const active=enabled(s,'trail')||enabled(s,'protect')
 const state=s.pending?'Confirmation pending':s.status==='stale'?'Stale quote':!s.remaining?'Closed':s.status==='rejected'?'Rejected':s.status==='partial'?'Partial fill':active?(example&&account==='linked'?'Preview':'Armed'):paid||example?'Paused':'Read only'
 $('mode').textContent=(example?'Pro example':paid?'Paper Pro':'Free')+' · '+state
 $('kill').textContent=killed?'Reset pause':'Pause all'
 $('plan').textContent=paid?'Paper Pro':'View plans'
 $('start').innerHTML=(paid?'Review my rules':'Set up protection')+' <span>→</span>'
 for(const id of ['long','short'])$(id).setAttribute('aria-pressed',side===id)
 $('pnlLabel').textContent=s.pending||s.status==='stale'?'Last net P&L':s.remaining?'Net P&L':'Realized P&L'
 $('pnl').textContent=signed(s.pnl);$('pnl').className=s.pnl<0?'red':'green'
 $('stop').textContent=num(s.stop)
 $('room').textContent=money(s.room);$('room').className=s.room<=0?'red':s.room<=c.buffer?'gold':''
 $('side').textContent=(side==='long'?'Bid ':'Ask ')+num(s.price)
 $('stopLegend').textContent=enabled(s,'trail')?'Trailing stop':'Venue stop'
 $('lineLegend').textContent=(enabled(s,'protect')?'Exit buffer':'Loss floor')+(Math.abs((s.floor+(enabled(s,'protect')?c.buffer:0)-c.balance+c.fee)/c.pointValue)>130?' · off chart':'')
 $('play').textContent=timer?'Pause':frame===frames?'Replay':'▶ Play'
 $('step').disabled=frame>=frames
 $('scrub').max=frames;$('scrub').value=frame
 $('speed').textContent=speed+'×'
 const guide=!active?'Monitoring only. The last accepted stop remains in place.':
  !rules.protect&&name!=='rally'?'Limit exit off. Only an accepted stop can close this trade.':
  !rules.trail&&name==='rally'?'Trailing off. The venue stop stays at the original price.':cases[name][1]
 const alert=s.breached?'Equity reached the loss floor. A stop cannot guarantee the exit price.':s.pending?'Waiting for confirmation. No duplicate request will be sent.':s.status==='stale'?'Feed delayed. Values frozen until a fresh quote arrives.':!s.remaining?'Filled at '+num(s.exit)+' on quote '+s.seq+'. Later prices show what happened next.':s.status==='partial'?'Partially filled. '+100*s.remaining+'% remains open.':s.status==='rejected'?'Request rejected. The position is still open.':guide
 $('caption').innerHTML=`<b class="${s.breached?'red':'sky'}">${frame} / ${frames}</b> &nbsp; ${alert}`
 $('compare').innerHTML=`<span>Free · initial stop <b>${signed(f.pnl)}</b></span>${example||paid?`<span>With Pro <b>${signed(s.pnl)}</b></span><span>Difference <b>${signed(s.pnl-f.pnl)}</b></span>`:'<span>Free monitors only</span>'}`
 $('rules').innerHTML=['trail','protect'].map(k=>`<div class="rule"><div class="row">${icon(k)}<b>${k==='trail'?'Trailing stop':'Limit exit'}</b><span class="spacer"></span><span class="${active&&rules[k]?'green':'fine'}">${!rules[k]?'Off':!s.remaining?'Ended':s.pending?'Pending':active?'On':'Inactive'}</span></div><p>${k==='trail'?`Activate at +${rules.activation} points. Follow the best price by ${rules.distance} points. Never loosen the stop.`:`Pro can request an exit with ${money(rules.buffer)} left before the stricter equity floor.`}</p></div>`).join('')
 $('bound').textContent=(c.dayFloor>=c.totalFloor?'Daily':'Overall')+' · equity'
 $('equity').textContent=money(s.equity)
 const base=c.balance-s.floor
 $('fill').style.width=Math.max(0,Math.min(100,s.room/base*100))+'%'
 $('fill').style.background=s.breached?'var(--red)':s.room<c.buffer?'var(--gold)':'var(--green)'
 $('threshold').style.left=c.buffer/base*100+'%';$('threshold').hidden=!enabled(s,'protect')
 $('floor').textContent='Floor '+money(s.floor)
 $('trigger').textContent=enabled(s,'protect')?'Request at '+money(s.floor+c.buffer):!s.remaining?'Trade closed':s.pending?'Awaiting fill':'Auto-exit off'
 $('toggle').textContent=killed?'Reset pause':!consent&&!example?'Set up Pro':!s.remaining?'New replay':armed?'Pause rules':'Resume rules'
 $('toggle').disabled=!killed&&!armed&&(s.pending!==null||s.status==='stale')
 const ev=[...s.events,...notes].sort((a,b)=>a.seq-b.seq).reverse()
 $('events').innerHTML=ev.slice(0,expanded?ev.length:4).map(e=>`<div class="event"><small>Tick ${String(e.seq).padStart(2,'0')}</small><b class="${['breach','rejected','stale'].includes(e.kind)?'red':e.kind==='fill'?'green':'sky'}">${e.kind}</b><span>${e.text}</span></div>`).join('')
 $('more').hidden=ev.length<=4;$('more').textContent=expanded?'Show less':'Show all events'
 $('count').textContent=ev.length
 draw()
}

const modal=$('dialog')
function closeDialog(){if(modal.open)modal.close()}
function panel(title,inner){
 pausePlayback();render()
 modal.innerHTML=`<div class="between"><h2 id="title">${title}</h2><button class="close" id="cancel" aria-label="Close">×</button></div>${inner}`
 bind('cancel',closeDialog)
 if(!modal.open)modal.showModal()
 $('cancel').focus()
}
function plans(){
 panel('Choose a plan',`<p>Try either plan with a simulated trade. No checkout, charges or broker actions.</p>
 <div class="block ${paid?'':'selected'}"><div class="between"><h3>Free</h3><span class="tag">Read only</span></div>
 <p>Account monitoring, reports, alerts and education stay free. The original stop stays at the paper venue.</p>
 <button class="link" id="free">${paid?'End paper Pro and revoke access':'Run in Free mode'} →</button></div>
 <div class="block ${paid?'selected':''}"><div class="between"><h3>Guardian <em>Pro</em></h3><span class="tag">Paid tier</span></div>
 <p>Everything in Free, plus trailing stops and early exits. Choose permissions separately for each account.</p><p>Pricing is undecided. This trial is simulated.</p></div>
 <div class="bottom"><button id="try" class="primary">${paid?'Configure rules':'Try Pro with paper funds'} →</button></div>${!paid?'<button id="sample" class="link">Play preset example</button>':''}`)
 bind('free',()=>{
   const drop=paid
   paid=false;consent=false;example=false;armed=false;closeDialog()
   if(drop){deauthorize('Plan ended. Rules disarmed and permissions removed.');return}
   reset();focusReplay()
 })
 bind('try',setup);if($('sample'))bind('sample',newExample)
}
function setup(){
 if(killed)return unlock()
 draft={...(example?storedRules[account]:rules)}
 edit()
}
// Evaluate both sides of the same tape while the user edits. The preview
// never mutates playback, stored settings, a pending fill or a grant.
function previewRun(pro){
 const cfg=configuration(draft,pro)
 let s=engine.create(cfg),armed=pro
 for(let i=1;i<=cases[name][2].length;i++){
  const q=tick(name,i,cfg,armed)
  if(!s.pending)delete q.reconcile
  s=engine.step(s,q)
  if(!s.verified)armed=false
 }
 return s
}
function edit(){
 const box=(key,label)=>`<label class="row"><input type="checkbox" id="d-${key}" ${draft[key]?'checked':''}>${label}</label>`
 const slider=(k,label,min,max,step)=>`<label class="range"><span class="between">${label} <output id="o-${k}"></output></span><input type="range" id="d-${k}" min="${min}" max="${max}" step="${step}" value="${draft[k]}"></label>`
 panel('1 · Choose your rules',`<p>${choice('account')} · US30 ${side} · Paper Pro</p>
 <div class="block">${box('trail','Trail the stop')}
 ${slider('activation','Activate after',5,40,1)}${slider('distance','Trail by',2,30,1)}
 <p id="offset"></p></div>
 <div class="block">${box('protect','Exit near the loss limit')}${account==='linked'?slider('buffer','Exit buffer',100,Math.min(1000000,Math.floor((linkedRoom-401)/100)*100),100):slider('buffer','Exit buffer',5000,35000,1000)}<p id="thresholdText"></p></div>
 <div id="whatIf" class="block"></div>
 <div class="bottom"><button class="outline" id="back">Plans</button><button class="primary" id="next">Review permissions →</button></div>`)
 function preview(){
  for(const k of ['trail','protect'])draft[k]=$('d-'+k).checked
  for(const k of ['activation','distance','buffer']){
   draft[k]=+$('d-'+k).value;$('d-'+k).disabled=k==='buffer'?!draft.protect:!draft.trail
   $('o-'+k).textContent=k==='buffer'?money(draft[k]):draft[k]+' pts'
  }
  const s=states[0],c=s.config,move=draft.activation-draft.distance
  const p=c.entry+(side==='long'?move:-move)
  $('offset').textContent=draft.trail?'First target stop at '+num(p)+' if activation hits exactly. Net at that stop before slippage '+signed(move*c.pointValue-c.fee)+'.':'The initial stop stays at '+num(c.initialStop)+'.'
  $('thresholdText').textContent=draft.protect?`Request an exit at ${money(s.floor+draft.buffer)} equity. The ${c.dayFloor>=c.totalFloor?'daily':'overall'} floor is ${money(s.floor)}.`:'Only the venue stop can exit this trade.'
  const planned=previewRun(true),original=previewRun(false),delta=planned.pnl-original.pnl
  $('whatIf').innerHTML=`<div class="between"><b>${choice('scenario')}</b><b class="${delta<0?'red':delta>0?'green':'sky'}">${signed(delta)} vs Free</b></div><p>Final paper P&L with these rules <b>${signed(planned.pnl)}</b> · Original stop <b>${signed(original.pnl)}</b></p>${planned.breached?'<p class="gold">The replay still reaches the loss floor.</p>':''}`
  $('next').disabled=!draft.trail&&!draft.protect
 }
 for(const el of modal.querySelectorAll('input'))el.oninput=preview
 preview();bind('back',plans);bind('next',review)
}
function review(){
 const c=states[0].config
 panel('2 · Review access',`<p>${choice('account')} · ${choice('scenario')} · ${side} · US30</p>
 <div class="block selected"><h3>Paper Pro · No charge</h3>
 <p>${draft.trail?`Move stops after +${draft.activation} points, trailing by ${draft.distance}.`:''}
 ${draft.protect?`Close the open position at ${money(states[0].floor+draft.buffer)} equity or below.`:''}</p>
 <p>Daily floor ${money(c.dayFloor)} · Overall floor ${money(c.totalFloor)}</p></div>
 <p>These permissions apply to all long and short replays on this paper account until you switch accounts, reload, revoke or leave Pro. They cannot open trades or withdraw funds.</p>
 ${draft.trail?'<p><label class="row"><input id="move" type="checkbox">Allow tightening my simulated stop.</label></p>':''}
 ${draft.protect?'<p><label class="row"><input id="exit" type="checkbox">Allow closing simulated positions on this account.</label></p>':''}
 <p class="gold">Gaps, slippage or a delayed order can still cause a loss or a limit breach. Applying these settings starts a new replay.</p>
 <div class="bottom"><button class="outline" id="prev">Back</button><button class="primary" id="confirm" disabled>Arm paper rules & play</button></div>`)
 const checks=[...modal.querySelectorAll('input')]
 checks.forEach(el=>el.onchange=()=>{$('confirm').disabled=!checks.every(e=>e.checked)})
 bind('prev',edit)
 bind('confirm',()=>{
   if(killed||!checks.every(e=>e.checked))return
   rules=storedRules[account]={...draft};paid=true;consent=true;example=false;armed=true
   closeDialog();reset()
   note(save()?'Settings saved on this device. Permissions end on reload.':'Settings are held for this session only.')
   play();focusReplay()
 })
}
function deauthorize(text){
 armed=consent=example=false
 note(text)
 render()
}
function access(){
 panel('Account permissions',`<p>${choice('account')} · ${example?'Preset replay only':paid?'Paper Pro':'Free'}</p>
 <div class="block"><b>Read prices and equity</b><p>Always available in simulation.</p></div>
 <div class="block"><b>Change stops · ${consent&&rules.trail?'Allowed':'Off'}</b><p>Only tighten the existing stop.</p>
 <b>Close exposure · ${consent&&rules.protect?'Allowed':'Off'}</b><p>Only reduce this position near a verified limit.</p></div>
 <p>Pausing or revoking access leaves the last accepted stop in place. An outstanding order can still fill.</p>
 <div class="bottom">${consent?'<button id="revoke" class="kill">Revoke</button>':''}<button id="change" class="primary">Configure permissions</button></div>`)
 if(consent)bind('revoke',()=>{closeDialog();deauthorize('Access revoked. Existing stops stay active.')})
 bind('change',setup)
}
function unlock(){
 panel('All rules paused',`<p>No new stop changes or limit exits will be sent. The last accepted stop and pending requests stay at the paper venue.</p><p>Resetting the pause keeps automation off until you resume manually.</p><div class="bottom"><button id="lift" class="primary">Reset pause</button></div>`)
 bind('lift',()=>{killed=false;armed=false;save();closeDialog();note('Global pause reset. Manual resume required.');render()})
}
bind('kill',()=>{
 if(killed)return unlock()
 pausePlayback();killed=true;armed=false;save();note('All automated actions paused. The last stop stays active.');render()
})
bind('plan',plans);bind('edit',setup);bind('start',setup);bind('access',access)
bind('toggle',()=>{
 pausePlayback()
 if(killed)return unlock()
 if(!example&&!consent)return setup()
 if(!states[frame].remaining){reset();return}
 if(!armed&&['pending','stale'].includes(states[frame].status))return
 armed=!armed;note(armed?'Paper automation resumed manually.':'Rules paused. The accepted stop remains in place.');render()
})
bind('more',()=>{expanded=!expanded;render()})
bind('play',play);bind('restart',()=>reset());bind('step',()=>seek(frame+1))
bind('speed',()=>{const running=timer;pausePlayback();speed=speed===1?2:speed===2?4:1;if(running)play();else render()})
$('scrub').oninput=e=>seek(+e.target.value)
$('account').onchange=e=>{
 account=e.target.value;example=consent=armed=false;rules=storedRules[account];reset()
 note('Account switched. Confirm permissions separately for this account.');render()
}
$('scenario').onchange=e=>{name=e.target.value;reset()}
for(const dir of ['long','short'])bind(dir,()=>{if(side!==dir){side=dir;reset()}})
bind('export',()=>{
 const payload={format:'TaliTrade paper replay v1',account,name,side,example,paid,rules,frames:frame,
  quotes,events:[...states[frame].events,...notes].sort((a,b)=>a.seq-b.seq),
  netCents:states[frame].pnl,freeNetCents:free[frame].pnl}
 const link=document.createElement('a')
 link.href=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:'application/json'}))
 link.download='Guardian-'+account+'-'+name+'.json';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),2000)
})
window.addEventListener('resize',draw)
document.addEventListener('visibilitychange',()=>{if(document.hidden){pausePlayback();render()}})
reset(example?22:0)

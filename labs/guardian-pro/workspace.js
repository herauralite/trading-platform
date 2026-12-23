// Runs only inside the isolated 2.1 sample renderer. All account state is session-local.
const proDesk=(()=>{
 const P=GuardianPlans, $p=s=>document.querySelector(s)
 const sessions=new Map()
 let playing=null,review=null,killed=false,chosen=null,fast=false

 const fields={
  breakeven:[['beAt','Activate at',5,30,1],['lock','Offset',0,4,1]],
  scale:[['scaleAt','Take profit at',10,60,1],['scalePct','Close',25,75,25]],
  trail:[['activation','Activate at',10,55,1],['distance','Trail by',5,30,1]],
  protect:[['buffer','Exit buffer',15,95,5]],
  profit:[['profitAt','Activate at',50,350,10],['giveback','Allow back',10,150,5]]
 }
 const cash=k=>['buffer','profitAt','giveback'].includes(k)
 const usd=(v,signed=false)=>String(signed&&v>0?'+':v<0?'−':'')+'$'+(Math.abs(v)/100).toLocaleString('en-US',{minimumFractionDigits:v%100?2:0,maximumFractionDigits:2})
 const cls=v=>v>0?'gp-pos':v<0?'gp-neg':''
 const tag=(text,style='')=>`<span class="gp-tag ${style}">${esc(text)}</span>`
 const button=(action,label,style='',extra='')=>`<button type="button" class="gp-btn ${style}" data-gp="${action}" ${extra}>${label}</button>`
 const go=(text='Open Pro')=>`<button class="gp-btn gp-sky" data-page="pro">${text} ${icon('arrow')}</button>`
 const info=(label,v,c='')=>`<div><small>${label}</small><strong class="${c}">${v}</strong></div>`
 const ok=a=>workspaceAccepted&&founderPilot&&P.context(a)
 const openId=()=>ok(current())?.accountId
 function stop(){clearInterval(playing);playing=null}
 function log(w,text){w.history.unshift({text,id:w.path,i:w.i});w.history.length=Math.min(40,w.history.length)}
 function switchTo(id){
  if(id===chosen)return
  stop();review=null
  const prior=sessions.get(chosen)
  if(prior&&prior.granted){
   prior.granted=false;prior.enabled=false;prior.commands={};prior.i=0;prior.mode='free'
   log(prior,'Account switch cleared access.')
  }
  chosen=id
 }
 function get(a){
  const ctx=ok(a)
  if(!ctx)return null
  const stamp=JSON.stringify(ctx)
  let w=sessions.get(ctx.accountId)
  if(!w||w.stamp!==stamp){
    w={ctx,stamp,tab:'replay',path:'reversal',i:23,mode:'preview',granted:false,enabled:false,
      rules:P.preset(ctx,'balanced'),preset:'balanced',commands:{},history:[],expanded:false}
    if(killed)w.mode='free'
    sessions.set(ctx.accountId,w)
  }
  return w
 }
 const planName=w=>P.profiles[w.preset]?.label||'Custom'
 const count=w=>P.keys.filter(k=>w.rules[k]).length
 function mode(w){return killed?'All paused':w.mode==='preview'?'Preview only':w.granted?view(w).s.status==='closed'?'Paper run closed':w.enabled?'Paper Pro on':'Rules paused':'Free · read only'}
 function view(w){
  const cfg=P.setup(w.ctx,w.rules)
  const plan=P.run(cfg,w.path,w.mode!=='free',w.commands)
  const free=P.run(cfg,w.path,false)
  w.i=Math.min(plan.ticks.length,w.i)
  return {cfg,plan,free,s:plan.states[w.i],f:free.states[w.i],end:plan.ticks.length}
 }
 function headline(a){
  const w=get(a)
  if(!w)return ''
  return `<div class="gp gp-ribbon span12"><div class="gp-icon">${icon('guardian')}</div><div><b>Guardian <em>Pro</em></b>
   <small>${w.granted||killed?mode(w)+' · '+planName(w):'Test five exit rules on two positions before turning them on.'}</small></div>${go('Try a replay')}</div>`
 }
 function art(){
  return arctic().replaceAll('id="','id="gpart-').replaceAll('url(#','url(#gpart-')
 }
 function renderPage(){
  const w=get(current())
  if(!w)return `<section class="card">${section('Guardian Pro')}<p>We need a fresh account and both confirmed floors before a paper rehearsal.</p><button class="btn" data-page="guardian">Check limits</button></section>`
  const {ctx}=w
  return `<div class="gp" id="gp-root">
  <section class="gp-hero"><div class="gp-art">${art()}</div>
    <div class="gp-kicker">${icon('guardian')} PAPER AUTOMATION &nbsp;·&nbsp; ${esc(accountIdentity(current()))}</div>
    <h1>Guardian <em>Pro</em></h1>
    <p>${usd(ctx.room)} to your tighter floor. Rehearse exits on a simulated US30 long and NAS100 short.</p>
    <div class="gp-line">${button('access',w.granted?w.enabled?'Manage permissions':'Review pause':'Review paper access','gp-sky')}${w.mode==='free'&&!killed?button('preview','Preview plan','gp-dark'):''}${button('kill',killed?'Reset pause':'Pause all','gp-dark')}${tag(mode(w),'gp-light')}</div>
  </section>
  <nav class="gp-tabs" aria-label="Guardian Pro views">${Object.entries({replay:'Replay',rules:'My rules',test:'Stress test',history:'Activity'}).map(([k,label])=>button('tab-'+k,label,'',`aria-pressed="${k===w.tab}"`)).join('')}</nav>
  <div id="gp-panel">${panel(w)}</div>
  <p class="gp-foot">Paper trades only. The replay starts from the selected sample account’s equity and measured room. Fixed floors, simulated quotes and immediate fills. A stop can fill past its target, and losses can exceed a limit. Reloading clears all paper settings and permissions.</p></div>`
 }
 function panel(w){return ({replay, rules:editor, test:stress, history})[w.tab](w)}
 function refresh(w,top=false){
  if(!w||openId()!==w.ctx.accountId||page!=='pro')return
  const root=$p('#gp-root')
  if(!root)return
  root.outerHTML=renderPage()
  if(top)$p('.gp-tabs')?.scrollIntoView({block:'start'})
 }
 function chart(w,v){
  const {plan,free,s,end}=v
  const x=i=>12+568*i/end
  const lo=Math.min(-w.ctx.room,...[...plan.states,...free.states].map(t=>t.pnl))
  const hi=Math.max(5000,...[...plan.states,...free.states].map(t=>t.pnl))
  const y=n=>16+166*(hi-n)/(hi-lo)
  const curve=r=>r.states.map((t,i)=>(i?'L':'M')+x(i).toFixed(1)+' '+y(t.pnl).toFixed(1)).join(' ')
  const line=curve(plan),base=curve(free)
  const guides=[hi,0,-w.ctx.room]
  const labels=guides.map((n,i)=>`<path d="M12 ${y(n)}H580" stroke="${i===2?'#f69f87':'#7faacc'}" stroke-opacity="${i===2?.68:.23}" stroke-dasharray="${i===2?'4 4':'0'}"/><text x="588" y="${y(n)+5}" fill="${i===2?'#ffb299':'#a4bed3'}" font-size="15">${i===2?'Floor':usd(n)}</text>`).join('')
  const seen=new Set(),marks=s.events.filter(e=>['breakeven','scale','profit','limit','breach','stop'].includes(e.kind)&&!seen.has(e.seq)&&seen.add(e.seq))
  return `<svg class="gp-plot" viewBox="0 0 670 202" role="img" aria-label="Net profit and loss comparison at quote ${w.i}. ${usd(s.pnl)} against ${usd(v.f.pnl)}."><defs>
  <linearGradient id="gpWash" x2="0" y2="1"><stop stop-color="#51cbff" stop-opacity=".32"/><stop offset="1" stop-color="#3496e6" stop-opacity=".02"/></linearGradient>
  <clipPath id="gpClip"><rect width="${x(w.i)+1}" height="202"/></clipPath></defs>
  ${labels}
  <g fill="none" stroke-width="2.5" stroke-linejoin="round"><path d="${base}" stroke="#b4c5d9" stroke-dasharray="5 6" opacity=".4"/><path d="${line}" stroke="#49bdfa" opacity=".23"/>
  <g clip-path="url(#gpClip)"><path d="${line}L580 196H12Z" fill="url(#gpWash)"/><path d="${base}" stroke="#c0d1e3" stroke-dasharray="5 6"/>
  <path d="${line}" stroke="#58ccff" stroke-width="3.6"/></g></g>
  ${marks.map(e=>`<circle cx="${x(e.seq)}" cy="${y(plan.states[e.seq].pnl)}" r="4.5" fill="#ffc66f" stroke="#172534" stroke-width="2"><title>${esc(e.text)}</title></circle>`).join('')}
  <path d="M${x(w.i)} 10V193" stroke="#9adfff" stroke-opacity=".52"/>
  <circle cx="${x(w.i)}" cy="${y(s.pnl)}" r="6" fill="#72daff" stroke="#123552" stroke-width="2"/></svg>`
 }
 function positions(s){
  return s.positions.map(p=>`<div class="gp-posrow"><div><b>${p.symbol}</b><small>${p.side} · ${p.entry.toLocaleString('en-US')}</small></div>
  <div><small>${p.remaining?'Stop':'Exit'}</small><b>${(p.exit??p.stop).toLocaleString('en-US')}</b></div><div><small>Open</small><b>${100*p.remaining}%</b></div>
  <div><small>${p.remaining&&!p.fresh&&s.seq?'Last net':'Net'}</small><b class="${cls(p.pnl)}">${usd(p.pnl,true)}</b></div></div>`).join('')
 }
 function explain(w,v){
  const {s,f,end}=v,delta=s.pnl-f.pnl
  if(s.breached)return 'The account touched its floor. An exit cannot undo that breach.'
  if(!s.verified&&s.seq)return 'Quote or rule check missing. Values may be stale. New automated actions are paused.'
  if(killed)return 'All paper permissions are off. This replay only models the original stops.'
  if(w.mode==='free')return 'Original stops only. Preview a plan to compare how the five rules change the outcome.'
  if(w.i===end)return (delta>0?'The plan finished '+usd(delta)+' ahead.':delta<0?'The original stops finished '+usd(-delta)+' ahead.':'Both paths finished together.')+' '+P.paths[w.path][1]
  if(!s.seq)return P.paths[w.path][1]
  if(s.status==='closed')return 'All positions closed. The comparison continues with the original stops.'
  if(!count(w))return 'No rules selected. Original stops only.'
  if(w.granted&&!w.enabled||!v.plan.active[w.i]&&w.commands[w.i]!=='resume')return 'Monitoring only. Resume manually after a fresh check. Accepted stops stay in place.'
  return s.events.at(-1).text
 }
 function figures(w,v){
  const {s,f}=v,delta=s.pnl-f.pnl
  return `<div class="gp-stats">${info(!s.verified&&s.seq?'Last net P&L':s.status==='closed'?'Realized net':'Net P&L',usd(s.pnl,true),cls(s.pnl))}
   ${info('Original stops',usd(f.pnl,true))}${info('Difference',usd(delta,true),cls(delta))}</div>
   ${chart(w,v)}
   <div class="gp-key"><span>${w.mode==='free'?'Monitoring':'Your plan'}</span><span>Original stops</span><span>Exit or adjustment</span></div>`
 }
 function controls(w,v){
  return `<div class="gp-controls">${button('play',playing?'Pause':w.i===v.end?'Replay':'▶ Play','gp-sky')}${button('step','+1','', 'aria-label="Next quote"')}
  <input type="range" id="gp-seek" aria-label="Inspect quote" value="${w.i}" min="0" max="${v.end}">
  ${button('speed',fast?'3×':'1×')}${button('restart','↺','','aria-label="Restart"')}</div>`
 }
 function snapshot(w,v){
  const {s}=v
  return `<div class="gp-head"><h3>Positions</h3>${tag(!s.seq?'Start':s.status==='closed'?'Closed':!s.verified?'Delayed':w.mode==='preview'?'Preview':w.enabled?'Paper Pro':'Read only')}</div>
   ${positions(s)}<div class="gp-cap"><div class="gp-head"><small>${s.verified||!s.seq?'Equity':'Last equity'}</small><b>${usd(s.equity)}</b></div>
   <div class="gp-meter"><i style="width:${Math.max(0,Math.min(100,s.room/w.ctx.room*100))}%;background:${s.breached?'var(--red)':'#58dcb3'}"></i></div>
   <div class="gp-head"><small>Floor ${usd(s.floor)}</small><small>${usd(s.room)} remaining</small></div></div>
   <div class="gp-head"><h3>${planName(w)}</h3>${button('tab-rules','Edit rules','gp-link')}</div>
   ${P.keys.map(k=>`<div class="gp-check"><span>${P.names[k]}</span><b>${w.rules[k]?summary(w,k):'Off'}</b></div>`).join('')}`
 }
 function attribution(w){
  const rows=P.compare(w.ctx,w.rules),base=rows.find(t=>t.id===w.path)
  const scores=P.keys.filter(k=>w.rules[k]).map(k=>{
   const without=P.compare(w.ctx,{...w.rules,[k]:false})
   const impacts=rows.map((row,i)=>row.plan.pnl-without[i].plan.pnl)
   return {k,net:impacts[rows.indexOf(base)],gain:impacts.filter(v=>v>0).length,cost:impacts.filter(v=>v<0).length}
  })
  if(!scores.length)return ''
  const max=Math.max(1,...scores.map(x=>Math.abs(x.net)))
  return `<section class="gp-card gp-impact"><div class="gp-head"><h3>Which rules made a difference?</h3>${tag(P.paths[w.path][0])}</div>
   <p>We ran the full draft again with one rule removed at a time. Each bar shows how much that rule changed the final result. Effects overlap, so the bars don’t add up.</p>
   ${scores.map(({k,net,gain,cost})=>`<div class="gp-effect"><div><b>${P.names[k]}</b><small>Ahead on ${gain} of 8 · Behind on ${cost}</small></div>
    <span aria-hidden="true"><i style="width:${Math.abs(net)*50/max}%;${net<0?'right':'left'}:50%;background:var(${net<0?'--red':'--green'})"></i></span>
    <b class="${cls(net)}">${net?usd(net,true):'Even'}</b></div>`).join('')}
   <div class="gp-head"><small>Full draft from the first quote, independent of playback or permissions.</small>${button('tab-rules','Adjust my rules →','gp-link')}</div></section>`
 }
 function replay(w){
  const v=view(w)
  return `<div class="gp-grid"><section class="gp-card"><div class="gp-head"><h2>Trade replay</h2><select id="gp-case" aria-label="Market scenario">${Object.entries(P.paths).map(([k,[label]])=>`<option value="${k}" ${w.path===k?'selected':''}>${label}</option>`).join('')}</select></div>
   <div id="gp-figures">${figures(w,v)}</div>${controls(w,v)}
   <div id="gp-why" class="gp-why"><b>${w.i} / ${v.end}</b> ${esc(explain(w,v))}</div>
   <div class="gp-head">${button('tab-history','See decisions →','gp-link')}${button('tab-test','All 8 scenarios →','gp-link')}</div>
   </section><section class="gp-card" id="gp-summary">${snapshot(w,v)}</section></div>
   ${attribution(w)}<div class="gp-note">${w.mode==='preview'?'A preview can run every rule without granting access.':'Only the selected paper account is affected.'} Each point is worth ${usd(v.cfg.positions[0].pointValue)} on US30 and ${usd(v.cfg.positions[1].pointValue)} on NAS100. Net includes ${usd(v.cfg.positions.reduce((sum,p)=>sum+p.fee,0))} in fees, a two-point spread and ${w.path==='gap'?'three points':'one point'} of exit slippage. Open trades are marked at the executable price.</div>`
 }
 function summary(w,k){
  const r=w.rules
  return {breakeven:`+${r.lock} after ${r.beAt} pts`,scale:`${r.scalePct}% at ${r.scaleAt} pts`,trail:`${r.distance} after ${r.activation} pts`,protect:usd(r.buffer)+' left',profit:usd(r.giveback)+' off peak after '+usd(r.profitAt)}[k]
 }
 const copy={
  breakeven:'Move each stop past entry after a favorable move. Costs can still leave a loss.',
  scale:'Close part of each position once. The rest keeps its stop.',
  trail:'Follow the best price on each side. Never loosen an accepted stop.',
  protect:'Close both trades when room to either account floor reaches the buffer.',
  profit:'After combined net profit hits the target, exit on a pullback from the session high.'
 }
 function field(w,k,[key,label,min,max,step]){
  const unit=cash(key)?100*w.ctx.unit:1
  return `<label><span>${label} <b id="gp-${key}">${format(key,w.rules[key])}</b></span>
   <input type="range" data-field="${key}" min="${min}" max="${max}" step="${step}" value="${w.rules[key]/unit}" ${w.rules[k]?'':'disabled'}></label>`
 }
 const format=(key,v)=>cash(key)?usd(v):v+(key==='scalePct'?'%':' pts')
 function instant(w){
  const cfg=P.setup(w.ctx,w.rules),plan=P.run(cfg,w.path).last,free=P.run(cfg,w.path,false).last,difference=plan.pnl-free.pnl
  return `<div class="gp-head"><h3>${P.paths[w.path][0]} · final net</h3>${tag(plan.breached?'Floor hit':'Above floor',plan.breached?'gp-neg':'gp-pos')}</div>
   <div class="gp-stats">${info('Draft plan',usd(plan.pnl,true))}${info('Original stops',usd(free.pnl,true))}${info('Difference',usd(difference,true),cls(difference))}</div>`
 }
 function editor(w){
  return `<div class="gp-presets">${Object.entries(P.profiles).map(([id,p])=>button('preset-'+id,`<b>${p.label}</b><small>${p.desc}</small>`,'',`aria-pressed="${w.preset===id}"`)).join('')}</div>
   <div class="gp-grid"><div class="gp-stack">${P.keys.map((k,i)=>`<section class="gp-card gp-rule">
    <div class="gp-head"><h3><span>0${i+1}</span>${P.names[k]}</h3><button class="gp-toggle" role="switch" aria-label="${P.names[k]}" aria-checked="${w.rules[k]}" data-gp="toggle-${k}"></button></div>
    <small>${copy[k]}</small><div class="gp-fields">${fields[k].map(f=>field(w,k,f)).join('')}</div></section>`).join('')}</div>
    <section class="gp-card gp-pin"><div class="gp-head"><h2 id="gp-name">${planName(w)}</h2>${tag(count(w)+' of 5 on')}</div>
    <p>Editing creates a new preview and clears access to the previous plan. Your draft stays with this sample account.</p>
    <div id="gp-instant">${instant(w)}</div>
    <p>${w.ctx.dayFloor>=w.ctx.totalFloor?'Daily loss':'Overall drawdown'} is tighter. The simulation starts with ${usd(w.ctx.room)} of room before fees.</p>
    <div class="gp-line">${button('tab-test','Stress test','gp-sky')}${button('tab-replay','Replay')}${button('access','Paper permissions','gp-link')}</div></section></div>`
 }
 function stress(w){
  const results=P.compare(w.ctx,w.rules),ahead=results.filter(x=>x.difference>0).length,behind=results.filter(x=>x.difference<0).length
  const hits=k=>results.filter(x=>x[k].breached).length
  return `<section class="gp-card"><div class="gp-head"><h2>${planName(w)} · 8 scenarios</h2>${button('tab-rules','Tune rules →','gp-link')}</div>
   <div class="gp-stats">${info('Ahead / behind',ahead+' / '+behind)}${info('Floor hits · plan',hits('plan')+' of 8')}${info('Original stops',hits('free')+' of 8')}</div>
   <small>Each run starts fresh with the draft enabled. These hand-built scenarios illustrate tradeoffs. They don’t estimate your odds or returns. ${killed?'Reset the global pause to inspect a replay.':'Choosing a result clears paper access and opens a fresh preview.'}</small></section>
   <div class="gp-cases">${results.map(({id,plan,free,difference})=>button('case-'+id,`<div class="gp-head"><h3>${P.paths[id][0]} ↗</h3>${tag(plan.breached?'Floor hit':free.breached?'Breach avoided':'Above floor',plan.breached?'gp-neg':free.breached?'gp-pos':'')}</div>
    <small>${P.paths[id][1]}</small><div class="gp-stats">${info('Plan',usd(plan.pnl,true))}${info('Original stops',usd(free.pnl,true))}${info('Difference',usd(difference,true),cls(difference))}</div>`,'gp-card',killed?'disabled':'')).join('')}</div>`
 }
 function history(w){
  const {s}=view(w)
  return `<div class="gp-grid"><section class="gp-card"><div class="gp-head"><h2>${P.paths[w.path][0]}</h2>${button('export','Export JSON')}</div>
   <p>${mode(w)} · Decisions through quote ${w.i}. Tap a row to inspect that moment.</p>
   ${s.events.slice().reverse().map(e=>button('jump-'+e.seq,`<b>#${e.seq}</b><span>${esc(e.text)}</span>`,'gp-event')).join('')}</section>
   <section class="gp-card"><h3>Account activity</h3><p>${esc(accountIdentity(current()))} · This session</p>${w.history.map(h=>`<div class="gp-record">${esc(h.text)}<small>${P.paths[h.id][0]} · Quote ${h.i}</small></div>`).join('')||'<small>No changes yet. Edit a plan or review paper access to get started.</small>'}${button('tab-replay','Back to replay','gp-link')}</section></div>`
 }
 function access(w){
  stop();refresh(w)
  review={w,plan:JSON.stringify(w.rules)}
  const {s}=view(w)
  const blocked=killed?'Reset the global pause before reviewing access.':!count(w)?'Select at least one rule in My rules first.':''
  openDialog('Guardian Pro · Paper access',`<div class="gp gp-access"><h3>${esc(accountIdentity(current()))} · ${planName(w)}</h3>
   <p>The free tier keeps monitoring. This session simulates the paid tier on two sample trades. No charge, real credentials or live orders.</p>
   ${blocked?`<p>${blocked}</p>`:w.granted?`<p>${mode(w)}. ${s.status==='closed'?'Restart the replay before resuming.':'Pausing keeps accepted stops.'} Revoking starts a new free replay.</p>`:'<p>Approve each action for this account only. Enabling starts a new replay.</p>'}
   ${P.keys.filter(k=>w.rules[k]).map(k=>`<label>${w.granted||blocked?'':`<input type="checkbox" data-approve="${k}">`}<span><b>${P.names[k]} · ${summary(w,k)}</b><small>${copy[k]}</small></span></label>`).join('')}
   <div class="gp-line">${w.granted?button(w.enabled?'hold':'resume',w.enabled?'Pause rules':'Resume rules','gp-sky',s.status==='closed'||!w.enabled&&w.i&&!s.verified?'disabled':'')+button('revoke','Revoke access','gp-neg'):!blocked?button('enable','Enable paper Pro','gp-sky','disabled'):''}${button('dismiss','Done')}</div></div>`)
 }
 function approved(w){
  return review?.w===w&&review.plan===JSON.stringify(w.rules)&&!killed&&count(w)>0&&P.keys.every(k=>!w.rules[k]||$p('[data-approve="'+k+'"]')?.checked)
 }
 function reset(w,mode='preview'){
  stop();w.i=0;w.commands={};w.mode=killed?'free':mode;w.enabled=w.granted=w.mode==='pro'
 }
 function edit(w){
  if(w.granted)log(w,'Plan changed. Prior permissions cleared.')
  reset(w);w.preset='custom'
 }
 function restart(w){
  stop();w.i=0;w.commands=w.granted&&!w.enabled?{0:'pause'}:{}
 }
 function move(w,i){
  if(i<w.i){
   for(const k of Object.keys(w.commands))if(+k>=i)delete w.commands[k]
   if(w.granted)w.commands[i]=w.enabled?'resume':'pause'
  }
  w.i=i
  const v=view(w)
  if(w.granted&&v.s.status==='closed'){
   if(w.enabled){
    w.enabled=false
    log(w,v.plan.states.slice(1,w.i+1).some(t=>!t.verified)?'Paper run closed after a data interruption. Rules off.':'Paper run closed. Rules off.')
   }
  }else if(w.enabled&&w.i&&!v.plan.active[w.i]&&(!v.s.verified||w.commands[w.i]!=='resume')){
   w.enabled=false;log(w,'Rules paused. Check data before resuming.')
   if(playing)stop()
   refresh(w);return
  }
  if(w.granted){
   $p('.gp-hero .gp-tag').textContent=mode(w)
   $p('[data-gp=access]').textContent=w.enabled?'Manage permissions':'Review pause'
  }
  if(w.i>=v.end)stop()
  $p('#gp-seek').value=w.i
  $p('#gp-figures').innerHTML=figures(w,v)
  $p('#gp-summary').innerHTML=snapshot(w,v)
  $p('#gp-why').innerHTML=`<b>${w.i} / ${v.end}</b> ${esc(explain(w,v))}`
  $p('[data-gp=play]').textContent=playing?'Pause':w.i===v.end?'Replay':'▶ Play'
 }
 function play(w){
  if(playing){stop();move(w,w.i);return}
  if(w.i===view(w).end)restart(w)
  playing=setInterval(()=>{
   if(document.hidden||page!=='pro'||get(current())!==w||!$p('#gp-seek')){stop();render();return}
   move(w,w.i+1)
  },fast?135:405)
  move(w,w.i)
 }
 function action(w,key){
  if(key==='play')return play(w)
  if(key==='speed'){fast=!fast;const running=!!playing;stop();refresh(w);if(running)play(w);return}
  stop()
  if(key==='step')return move(w,w.i+1)
  if(key==='access')return access(w)
  if(key==='dismiss'){closeDialog();return}
  if(key==='export'){
   const a=document.createElement('a')
   a.href=URL.createObjectURL(new Blob([JSON.stringify({paperOnly:true,path:w.path,mode:mode(w),quote:w.i,snapshot:view(w).s,activity:w.history},null,2)],{type:'application/json'}))
   a.download='guardian-paper-'+w.path+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);return
  }
  if(key==='kill'){
   killed=!killed
   for(const t of sessions.values()){
    if(killed){log(t,'Global pause cleared permissions. New monitoring replay started.');reset(t,'free')}
    else log(t,'Global pause reset. Permissions remain off.')
   }
  }
  if(['enable','resume','hold','revoke'].includes(key)){
   if(review?.w!==w||killed)return
   if(key==='enable'){
    if(!approved(w))return
    reset(w,'pro');w.tab='replay';log(w,'Approved '+count(w)+' paper rules for '+planName(w)+'.')
   }else if(w.granted){
    if(key==='revoke'){log(w,'Revoked paper access.');reset(w,'free')}
    else {
     const resume=key==='resume',s=view(w).s
     if(s.status==='closed'||resume&&w.i&&!s.verified)return
     w.enabled=resume;w.commands[w.i]=resume?'resume':'pause'
     log(w,resume?'Resumed the paper plan.':'Paused rules. Existing stops stay in place.')
    }
   }
   review=null;closeDialog()
  }
  if(key==='preview'&&!killed)reset(w)
  if(key==='restart')restart(w)
  const [type,arg]=key.split('-')
  if(type==='tab')w.tab=arg
  if(type==='preset'){edit(w);w.rules=P.preset(w.ctx,arg);w.preset=arg;log(w,'Selected '+planName(w)+'.')}
  if(type==='toggle'){edit(w);w.rules[arg]=!w.rules[arg];log(w,P.names[arg]+(w.rules[arg]?' on.':' off.'))}
  if(type==='case'){
   if(w.tab==='test'){
    if(killed)return
    if(w.granted)log(w,'Opened a stress test preview. Cleared paper permissions.')
    reset(w)
   }
   w.path=arg;w.tab='replay';restart(w)
  }
  if(type==='jump'){w.tab='replay';refresh(w,true);move(w,Number(arg));return}
  refresh(w,['tab','case','enable'].includes(type))
 }
 document.addEventListener('click',e=>{
  const b=e.target.closest('[data-gp]')
  if(!b)return
  e.stopPropagation()
  const w=get(current())
  if(w&&page==='pro'&&chosen===w.ctx.accountId)action(w,b.dataset.gp)
  else {closeDialog();render()}
 },true)
 document.addEventListener('input',e=>{
  const b=e.target,w=get(current())
  if(page!=='pro'||!w)return
  if(b.id==='gp-seek'){stop();move(w,+b.value)}
  const k=b.dataset.field
  if(k){
   edit(w);w.rules[k]=Number(b.value)*(cash(k)?100*w.ctx.unit:1)
   $p('#gp-'+k).textContent=format(k,w.rules[k])
   $p('#gp-name').textContent=planName(w)
   $p('#gp-instant').innerHTML=instant(w)
   $p('.gp-hero .gp-tag').textContent=mode(w)
   $p('[data-gp=access]').textContent='Review paper access'
   $p('[data-gp=preview]')?.remove()
   document.querySelectorAll('.gp-presets button').forEach(el=>el.setAttribute('aria-pressed','false'))
  }
 })
 document.addEventListener('change',e=>{
  const b=e.target,w=get(current())
  if(page!=='pro'||!w)return
  if(b.dataset.approve)$p('[data-gp=enable]').disabled=!approved(w)
  if(b.dataset.field)log(w,'Changed '+b.closest('.gp-rule').querySelector('h3').textContent.slice(2)+' to '+format(b.dataset.field,w.rules[b.dataset.field])+'.')
  if(b.id==='gp-case')action(w,'case-'+b.value)
 })
 function beforeRender(){
  const old=chosen,id=openId(),before=sessions.get(id)
  switchTo(id)
  if(!id||page!=='pro')stop()
  if(!workspaceAccepted)sessions.clear()
  const same=id&&old===id&&before===get(current())
  if(!same)stop()
  if(!same&&$p('.gp-access')&&!$p('#overlay').hidden)closeDialog()
  return same
 }
 return {renderPage,headline,beforeRender}
})()

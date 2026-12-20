// The account gate, decisions and revision all come from the API. No broker credentials here.
globalThis.createProtection = function ({ context, request, show, replay, escape: e }) {
  const defaults = {breakeven:true,be_at:100,trail:true,trail_at:150,trail_gap:50,
    buffer:true,buffer_usd:100,profit:false,profit_usd:300,giveback_usd:100}
  const labels = {off:'Set up',watching:'Paper watch',paused:'Paused',triggered:'Review exit'}
  const fields = [
    ['breakeven','Move to entry','At the trigger, move the simulated stop to entry before fees.',[['be_at','Trigger','R']]],
    ['trail','Trail the stop','Follow favorable moves in 0.1R steps. Never widen the stop.',[['trail_at','Start at','R'],['trail_gap','Distance','R']]],
    ['buffer','Limit buffer','Simulate closing all positions before the nearest verified loss limit.',[['buffer_usd','Room left','$']]],
    ['profit','Protect session gains','After the equity target, simulate an exit on a pullback from the session high.',[['profit_usd','Gain','$'],['giveback_usd','Pullback','$']]]
  ]
  const dollars = c => Number.isSafeInteger(c) ? new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'}).format(c/100) : '—'
  const stamp = s => Number.isFinite(Date.parse(s)) ? new Date(s).toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',second:'2-digit'}) : '—'
  const match = (a,b) => a && b && a.token===b.token && a.id===b.id
  const eligible = a => a && /^mtapi:[1-9]\d*$/.test(a.id) && a.active
  const path = a => '/guardian-pro/'+a.id.slice(6)
  const q = s => document.querySelector(s)
  let cache, readSeq=0, lastRead=0, panel
  function clear(){
    ++readSeq
    lastRead=0
    cache=panel=null
  }
  function problem(r){
    if(!r || !fields.some(([k])=>r[k])) return 'Choose at least one automation.'
    for(const [k,title,,spec] of fields){
      if(typeof r[k]!=='boolean')return 'Review your rules.'
      for(const [key,label,unit] of spec){
        const isR=unit==='R'
        if(!Number.isInteger(r[key])||r[key]<(isR?10:1)||r[key]>(isR?1000:100000))
          return title+' · '+label+' must be '+(isR?'0.1 to 10R, with up to two decimals.':'1 to 100,000 whole dollars.')
      }
    }
    if(r.trail && r.trail_gap>=r.trail_at)return 'Set the trail distance below its starting trigger.'
    if(r.trail && r.breakeven && r.trail_at<r.be_at)return 'Start trailing at or after the move to entry.'
    if(r.profit && r.giveback_usd>=r.profit_usd)return 'Keep the pullback smaller than your session gain target.'
    return ''
  }
  function check(d){
    if(d?.mode!=='paper'||!Object.hasOwn(labels,d.status)||!Number.isSafeInteger(d.revision)||d.revision<0||
      typeof d.entitled!=='boolean'||!Array.isArray(d.events)||problem(d.rules)||
      (d.entitled&&!(Date.parse(d.expires_at)>Date.now())))throw Error('Unexpected plan state')
    return d
  }
  function label(){
    const value=match(cache,context())&&cache.value
    if(!value)return cache?.failed?'Check status':'Explore'
    if(value.entitled && !(Date.parse(value.expires_at)>Date.now()))return 'Check access'
    if(value.status==='watching' && !(Date.parse(value.checked_at)>Date.now()-60000))return 'Check status'
    return value.entitled||value.status!=='off'?labels[value.status]:'Explore'
  }
  function publish(a,value,failed=false){
    cache={...a,value,failed}
    for(const node of document.querySelectorAll('[data-pro-label]'))node.textContent=label()
  }
  // Refresh only an opted-in status on each workspace sync. A 404 never blocks Free.
  async function sync(){
    const a=context()
    if(!eligible(a)||panel?.busy||Date.now()-lastRead<8000)return
    if(match(a,cache)&&!cache.failed&&(!cache.value||cache.value.status==='off')&&Date.now()-lastRead<60000)return
    const seq=++readSeq
    lastRead=Date.now()
    try{
      const next=check(await request(path(a),{token:a.token,guard:()=>match(a,context())}))
      if(seq!==readSeq||!match(a,context()))return
      publish(a,next)
      if(panel?.mode==='status'&&panel.root.isConnected&&match(a,panel)){
        panel.data=next
        panel.rules={...next.rules}
        updateStatus(panel)
        notice(panel,'')
      }
    }catch(err){
      if(seq===readSeq&&match(a,context())){
        publish(a,null,err.status!==404)
        if(panel?.mode==='status'&&valid(panel)){
          panel.root.querySelector('[data-title]').textContent='Check status'
          notice(panel,'Status unavailable. Refresh to check your paper watch.')
        }
      }
    }
  }
  const button=(key,text,primary=false)=>'<button class="btn '+(primary?'primary':'')+'" type="button" data-pro="'+key+'">'+text+'</button>'
  function valid(p){return panel===p&&p.root.isConnected&&match(context(),p)}
  function notice(p,text){if(valid(p))p.root.querySelector('[data-notice]').textContent=text}
  function paint(p,mode,body){
    if(!valid(p))return
    p.mode=mode
    p.root.dataset.step=mode
    p.root.innerHTML='<div class="gpIdentity"><span>'+e(p.name)+'</span><b>Paper only</b></div>'+body+'<div class="gpError" data-notice role="alert"></div>'
    const dialog=q('#dialog')
    dialog.scrollTop=0
    p.root.focus({preventScroll:true})
  }
  function sourceAges(d){
    const src=d.summary?.sources
    if(!src)return ''
    const names=[['positions_at','Positions'],['equity_at','Equity'],['history_at','History']]
    const fields=names.filter(([key])=>key in src).map(([key,name])=>{
      const age=Math.floor((Date.parse(d.checked_at)-Date.parse(src[key]))/1000)
      return name+' '+(Number.isFinite(age)&&age>=0?age+'s':'unknown')
    })
    return fields.length?'<div><small>Data age at check</small><br><small>'+fields.join(' · ')+'</small></div>':''
  }
  function statusContent(d){
    const s=d.summary, date=stamp(d.checked_at)
    const history=d.events.slice(0,15).map(x=>'<li><time>'+e(stamp(x.at))+'</time>'+e(x.message)+'</li>').join('')
    const stops=(s?.positions||[]).map(x=>'<li><strong>'+e(x.symbol)+' · '+e(x.side)+'</strong><span>'+e(x.reason)+'</span><b>'+e(x.stop??'—')+'</b></li>').join('')
    return '<p>'+e(d.reason)+'</p><small>Last check · '+e(date)+'</small>'+sourceAges(d)+
      (s?.profit_cents!=null?'<div class="gpStats">'+[['Limit room',s.room_cents],['Session',s.profit_cents],['Peak',s.peak_cents]].map(([name,n])=>'<div><small>'+name+'</small><b>'+dollars(n)+'</b></div>').join('')+'</div>':'')+
      (stops?'<h3>Simulated stops</h3><ul class="gpStops">'+stops+'</ul>':'')+
      (history?'<h3>Decision history</h3><ol class="gpLog">'+history+'</ol>':'')
  }
  function updateStatus(p){
    const n=p.root.querySelector('[data-record]')
    if(!n)return
    n.innerHTML=statusContent(p.data)
    p.root.querySelector('[data-summary]').innerHTML=describe(p.data.rules)
    p.root.querySelector('[data-title]').textContent=label()
    const active=p.data.status==='watching'
    p.root.querySelector('[data-pro="pause"]').hidden=!active
    p.root.querySelector('[data-pro="edit"]').hidden=active
  }
  function planAction(p){
    const action=p.plan?.action
    return p.plan?.mode==='sandbox' && ['checkout','portal'].includes(action) ?
      '<div class="gpPlan">'+button(action,action==='checkout'?'Try test checkout':'Manage test plan')+'<small>Stripe test mode · No real charges</small></div>':''
  }
  function status(p){
    paint(p,'status','<div class="gpLead"><h3 data-title></h3><small>Simulation only. Your broker stops and positions are unchanged.</small></div>'+
      '<div class="gpActions">'+button('pause','Pause paper watch',true)+button('edit','Review rules',true)+button('reload','Refresh')+'</div>'+
      '<div data-record></div><details><summary>Account rules</summary><div data-summary></div></details>'+planAction(p))
    updateStatus(p)
  }
  function scenario(r){
    if(!r.breakeven&&!r.trail){
      return '<div class="gpFigure"><small>Example · Account exit</small>'+
        (r.buffer?'<p>With $'+r.buffer_usd+' left before the nearest limit, simulate closing open positions.</p>':'')+
        (r.profit?'<p>After a $'+r.profit_usd+' peak, a drop to $'+(r.profit_usd-r.giveback_usd)+' would trigger an exit.</p>':'')+'</div>'
    }
    const move=r.breakeven?r.be_at/100:null, start=r.trail?r.trail_at/100:null
    const peak=Math.max(2.5,move||0,start?start+0.5:0)
    const stop=x=>start&&x>=start?(r.trail_at+10*Math.floor((x*100-r.trail_at+1e-7)/10)-r.trail_gap)/100:move&&x>=move?0:-1
    const y=v=>88-75*(v+1)/(peak+1)
    // In this illustration a pullback never crosses the active stop.
    const points=[0,.12,.06,.2,.34,.23,.39,.51,.46,.67,.61,.84,.79,1]
    let prior=0
    for(let i=0;i<points.length;i++){
      points[i]=Math.max(points[i],(stop(prior)+.04)/peak)
      prior=Math.max(prior,points[i]*peak)
    }
    const price=points.map((n,i)=>[8+i*20,y(n*peak)])
    let high=0,track='M8 '+y(-1)
    points.forEach((n,i)=>{high=Math.max(high,n*peak);track+=' H'+(8+i*20)+' V'+y(stop(high))})
    const end=stop(peak)
    return '<div class="gpFigure"><div><small>Example · Long trade</small><b>Peak +'+Number(peak.toFixed(2))+'R</b></div>'+
      '<svg viewBox="0 0 280 99" aria-hidden="true"><defs><linearGradient id="gpFill" x2="0" y2="1"><stop stop-color="currentColor" stop-opacity=".25"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs>'+
      '<path d="M8 '+y(0)+' H272" stroke="var(--muted)" opacity=".45" stroke-dasharray="3 4"/>'+
      '<polygon style="stroke:none" fill="url(#gpFill)" points="8,96 '+price.join(' ')+' 268,96"/><polyline points="'+price.join(' ')+'" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linejoin="round"/>'+
      '<path class="gpStep" d="'+track+'" pathLength="1" fill="none" stroke="var(--green)" stroke-width="2" stroke-linejoin="round"/><circle cx="268" cy="'+y(end)+'" r="3" fill="var(--green)"/></svg>'+
      '<div><small>Initial stop −1R</small><strong>Paper stop '+(end>0?'+':'')+Number(end.toFixed(2))+'R</strong></div></div>'
  }
  function describe(r){
    const lines=[]
    if(r.breakeven)lines.push('Move the stop to entry at +'+r.be_at/100+'R.')
    if(r.trail)lines.push('From +'+r.trail_at/100+'R, trail by '+r.trail_gap/100+'R.')
    if(r.buffer)lines.push('Exit all positions at $'+r.buffer_usd+' or less of verified room.')
    if(r.profit)lines.push('After +$'+r.profit_usd+', exit all on a $'+r.giveback_usd+' pullback from the observed peak.')
    return '<ul class="gpSummary">'+lines.map(l=>'<li>'+l+'</li>').join('')+'</ul>'
  }
  function edit(p){
    const r=p.rules
    const rows=fields.map(([key,title,help,spec])=>{
      const inputs=spec.map(([name,label,unit])=>'<label>'+label+' ('+unit+')<input inputmode="'+(unit==='R'?'decimal':'numeric')+'" type="text" maxlength="6" data-rule="'+name+'" value="'+(unit==='R'?r[name]/100:r[name])+'"></label>').join('')
      return '<div class="gpRule"><label class="gpToggle"><span>'+title+'</span><input type="checkbox" role="switch" data-rule="'+key+'" '+(r[key]?'checked':'')+'></label><div class="gpOptions" '+(r[key]?'':'hidden')+'><p>'+help+'</p><div>'+inputs+'</div></div></div>'
    }).join('')
    paint(p,'edit','<div class="gpLead"><h3>Set your guardrails</h3><p>'+ (p.data?.entitled?
      'Test these rules against synced positions. Your broker stays read-only.':
      'Free includes Guardian alerts and Intelligence. Pro previews how your rules would act.')+'</p></div>'+
      '<div class="gpEditor"><div class="gpGuide"><div data-example>'+scenario(r)+'</div><small>1R is the distance from entry to the first protective stop Guardian observes. Entry excludes fees.</small></div>'+
      '<div class="gpRules">'+rows+'</div></div><div class="gpActions">'+button('review','Review rules',true)+button('replay','Trade replay')+'</div>'+
      (p.data?.events.length?button('status','Decision history'):'')+
      (p.problem?'<p>'+e(p.problem)+'</p>'+button('reload','Check again'):'')+planAction(p))
  }
  function readEditor(p){
    const r={...p.rules}
    for(const input of p.root.querySelectorAll('[data-rule]')){
      const k=input.dataset.rule
      if(input.type==='checkbox'){
        r[k]=input.checked
        input.closest('.gpRule').querySelector('.gpOptions').hidden=!r[k]
      }else if(!input.closest('.gpOptions').hidden){
        const v=input.value.trim()
        r[k]=k.endsWith('_usd')?(/^\d+$/.test(v)?Number(v):NaN):
          (/^(?:\d+(?:\.\d{1,2})?|\.\d{1,2})$/.test(v)?Math.round(Number(v)*100):NaN)
      }
    }
    return r
  }
  function review(p){
    const r=readEditor(p), error=problem(r)
    if(error){notice(p,error);p.root.querySelector('[data-notice]').scrollIntoView?.({block:'nearest'});return}
    p.rules=r
    const allowed=p.data?.entitled&&Date.parse(p.data.expires_at)>Date.now()
    const foot=allowed?
      '<p>Runs on server syncs until paused, stopped or access expires. A new session can require a fresh start. Test access ends '+e(new Date(p.data.expires_at).toLocaleDateString())+'.</p>'+
      (p.data.fresh_history&&(r.buffer||r.profit)?'<p>During this watch, TaliTrade may sync trade history more often.</p>':'')+
      '<label class="gpConsent"><input type="checkbox" data-consent><span>Simulate these rules on this account, including new positions, while I’m away. No orders will be sent.</span></label>':
      '<p>'+e(p.problem||'This account has no active Pro test plan. You can still explore the original trade replay.')+'</p>'
    paint(p,'review','<div class="gpLead"><h3>Review paper watch</h3></div>'+scenario(r)+describe(r)+
      (r.trail||r.breakeven?'<p>Trades without a usable initial stop skip stop management.</p>':'')+
      (r.buffer||r.profit?'<p>Account exits require verified USD limits and reset data. Near a daily limit, TRIS pauses the watch if trade history is 60 seconds old.</p>':'')+
      '<small>Prices can gap between checks. A simulated stop is not a fill or a guarantee against losses.</small>'+foot+
      '<div class="gpActions">'+(allowed?button('arm','Start paper watch',true):button('replay','Trade replay',true))+button('edit','Edit rules')+'</div>'+planAction(p))
    const start=p.root.querySelector('[data-pro="arm"]')
    if(start)start.disabled=true
  }
  async function write(p,action){
    const arm=action==='arm'
    if(arm&&!(Date.parse(p.data?.expires_at)>Date.now())){notice(p,'Test access expired. Reopen to check your plan.');return}
    if(!valid(p)||p.busy||!p.data|| (arm&&(!p.root.querySelector('[data-consent]')?.checked||!p.data.entitled||Date.parse(p.data.expires_at)<=Date.now())))return
    p.busy=true
    ++readSeq
    const body={action,revision:p.data.revision,...(arm?{rules:p.rules,consent:true}:{})}
    p.root.querySelectorAll('button,input').forEach(b=>b.disabled=true)
    notice(p,'Saving…')
    try{
      const d=check(await request(path(p),{token:p.token,method:'PUT',body,guard:()=>valid(p)}))
      if(!match(p,context()))return
      publish(p,d)
      if(!valid(p))return
      p.data=d
      p.rules={...d.rules}
      status(p)
    }catch(err){
      if(!valid(p))return
      publish(p,null,true)
      paint(p,'failed','<p role="alert">'+(err.status===409?'These rules changed elsewhere.':err.status===403?'Test access expired.':err.status===422?'The server could not accept these rules.':'Could not confirm your change.')+' Check the latest status before trying again.</p>'+button('reload','Reload status',true))
    }finally{p.busy=false}
  }
  async function checkout(p,action){
    if(p.plan?.mode!=='sandbox'||p.plan.action!==action||p.busy)return
    p.busy=true
    notice(p,'Opening test mode…')
    try{
      const d=await request('/guardian-pro/plan/'+action,{method:'POST',token:p.token,guard:()=>valid(p)})
      const url=new URL(d.url)
      if(d.mode!=='sandbox'||url.username||url.password||url.origin!==(action==='checkout'?'https://checkout.stripe.com':'https://billing.stripe.com'))throw Error()
      if(valid(p))location.assign(url.href)
    }catch{notice(p,'Test plan unavailable. Reopen Guardian Pro to refresh access.')}
    finally{p.busy=false}
  }
  async function open(){
    const a=context()
    if(!a)return
    ++readSeq
    lastRead=Date.now()
    show('Guardian Pro','<div id="gp" tabindex="-1"><p role="status">Checking paper access…</p></div>')
    const p=panel={...a,root:q('#gp'),rules:{...defaults}}
    const guard=()=>valid(p)
    p.root.addEventListener('input',event=>{
      if(!valid(p))return
      if(event.target.matches('[data-consent]'))p.root.querySelector('[data-pro="arm"]').disabled=!event.target.checked
      if(event.target.matches('[data-rule]')){
        const r=readEditor(p)
        notice(p,'')
        p.root.querySelector('[data-example]').innerHTML=problem(r)?'<p>'+e(problem(r))+'</p>':scenario(r)
      }
    })
    p.root.addEventListener('click',event=>{
      const key=event.target.closest('button')?.dataset.pro
      if(!key||!valid(p)||p.busy)return
      event.stopPropagation()
      if(key==='replay')return replay()
      if(key==='review')return review(p)
      if(key==='edit')return edit(p)
      if(key==='status')return status(p)
      if(key==='reload')return open()
      if(key==='arm'||key==='pause')return write(p,key)
      if(key==='checkout'||key==='portal')return checkout(p,key)
    })

    try{
      // A checkout return is never a grant. Refresh the server record first.
      try{p.plan=await request('/guardian-pro/plan/status',{token:a.token,guard,timeout:5000})}catch(err){
        if(err.status!==404)p.problem='Plan refresh unavailable. Check status before relying on this simulation.'
      }
      if(!valid(p))return
      if(!eligible(a)){
        if(p.plan?.action!=='portal')p.plan=null
        p.problem='Connect an active Match-Trader account to use a paper watch.'
        return edit(p)
      }
      const d=check(await request(path(a),{token:a.token,guard}))
      if(!valid(p))return
      p.data=d
      p.rules={...d.rules}
      publish(a,d)
    }catch(err){
      if(!valid(p))return
      publish(a,null,err.status!==404)
      if(p.plan?.action!=='portal')p.plan=null
      p.problem=err.status===404?'Paper watch is unavailable on this account. Explore the rules or try a replay.':'Could not verify access. Existing watches may still be running.'
    }
    if(p.data&&p.data.status!=='off')status(p)
    else edit(p)
  }
  return {open,sync,clear,label}
}

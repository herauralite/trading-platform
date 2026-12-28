// The account gate, decisions and revision all come from the API. Demo identity checks and live consent use separate, single-use forms.
globalThis.createProtection = function ({ context, request, show, replay, escape: e, membership, replaceKey }) {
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
  const linked = a => a && /^mtapi:[1-9]\d*$/.test(a.id)
  const eligible = a => linked(a) && a.active
  const path = a => '/guardian-pro/'+a.id.slice(6)
  const q = s => document.querySelector(s)
  const monitoring = live => live?.status==='active'||live?.status==='review'
  function reviewed(l){
    const r=l?.review
    return typeof r?.scope==='string'&&/^[0-9a-f]{64}$/.test(r.scope)&&
      Array.isArray(r.positions)&&r.positions.length>0&&r.positions.length<=5&&
      r.positions.every(x=>x&&['BUY','SELL'].includes(x.side)&&typeof x.symbol==='string'&&x.symbol&&
        [x.volume,x.open_price].every(v=>typeof v==='string'&&/^\d+(\.\d+)?$/.test(v))&&
        (x.sl_price===null||typeof x.sl_price==='string'&&/^\d+(\.\d+)?$/.test(x.sl_price)))
  }
  // Only an explicit grant and confirmed faster history checks permit account exits.
  const mayExit = d => d?.live?.review?.allow_exits===true && d.fresh_history===true
  const canArm = d => d?.live?.eligible===true && reviewed(d.live) && !monitoring(d.live) && d.status!=='watching'
  // Mirror the live worker's stale cutoff and minimum settlement interval.
  const idleMs=45000
  const reviewAt=l=>Date.parse(l.checked_at)+idleMs
  const liveLabels={active:'Live protection',review:'Check broker',off:'Live setup',stopped:'Live stopped'}
  let cache, readSeq=0, lastRead=0, panel, staleTimer
  function wipe(p){
    const input=p?.root.querySelector('[data-broker-token]')
    if(input)input.value=''
    p?.observer?.disconnect()
    clearTimeout(p?.reviewTimer)
  }
  window.addEventListener('pagehide',()=>wipe(panel))
  function clear(){
    ++readSeq
    lastRead=0
    clearTimeout(staleTimer)
    wipe(panel)
    panel?.root.replaceChildren()
    cache=panel=null
    refreshCheck()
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
  function checkLive(l){
    if(!l||typeof l.status!=='string'||!Object.hasOwn(liveLabels,l.status)||typeof l.eligible!=='boolean'||
        !Number.isSafeInteger(l.revision)||l.revision<0||typeof l.reason!=='string'||
        !Array.isArray(l.events)||l.events.some(ev=>typeof ev?.message!=='string')||
        (l.rules!=null && problem(l.rules)))throw Error('Unexpected live status')
    return l
  }
  function check(d){
    if(d?.live!=null)checkLive(d.live)
    if(d?.mode!=='paper'||!Object.hasOwn(labels,d.status)||!Number.isSafeInteger(d.revision)||d.revision<0||
      typeof d.entitled!=='boolean'||!Array.isArray(d.events)||problem(d.rules)||
      (d.entitled&&!d.live&&!(Date.parse(d.expires_at)>Date.now())))throw Error('Unexpected plan state')
    return d
  }
  // Inspect only the selected signed account's current snapshot. A reported
  // stop is not evidence of a fill. The monitor never submits broker requests.
  let checkTimer
  function refreshCheck(){
    clearTimeout(checkTimer)
    const a=context(), now=Date.now(), d=match(a,cache)&&!cache.failed&&cache.value
    const account=a?.account, positions=account?.positions
    const allowed=eligible(a)&&account?.id===a.id&&d?.entitled&&Date.parse(d.expires_at)>now
    const until=Math.min(account?.positionsUntil,account?.validUntil,Date.parse(d?.expires_at))
    let title='',detail='',warning=false
    if(allowed){
      if(account.freshness!=='fresh'||!Array.isArray(positions)||!(until>now)){
        title='Stop check unavailable'
        detail='Waiting for fresh positions. Check Match-Trader directly.'
      }else{
        // Compare the broker's decimal strings exactly, including sub-cent tick differences.
        const price=x=>{
          if(typeof x!=='string'&&typeof x!=='number')return null
          const raw=String(x)
          if(!/^[0-9]{1,24}(?:[.][0-9]{1,24})?$/.test(raw))return null
          const [units,fraction='']=raw.split('.')
          return BigInt(units+fraction.padEnd(24,'0'))
        }
        const risks=[]
        for(const item of positions){
          const stop=price(item.stop), mark=price(item.mark)
          const side=String(item.side).toUpperCase()
          const problem=item.stop===null||stop===0n?'no stop reported':
            !(stop>0n&&mark>0n)||!['BUY','SELL'].includes(side)?'stop unverified':
            (side==='BUY'?mark<=stop:mark>=stop)?'price at or past stop':''
          if(problem)risks.push((item.symbol||'Position')+' · '+problem)
        }
        warning=risks.length>0
        title=warning?'Check Match-Trader now':positions.length?'Stops reported · '+positions.length:'No open positions'
        detail=warning?risks.slice(0,4).join(' / ')+(risks.length>4?' and '+(risks.length-4)+' more':'')+'. Verify at the broker.':
          'Last synced positions · Read-only stop check'
        checkTimer=setTimeout(refreshCheck,Math.min(60001,until-now+1))
      }
    }
    const shield=q('#top .proShield')
    if(shield){
      shield.toggleAttribute('data-warning',warning)
      shield.title=warning?'Guardian Pro · Check stops':'Guardian Pro'
      shield.setAttribute('aria-label',shield.title)
    }
    const slot=valid(panel)&&panel.root.querySelector('[data-stop-check]')
    if(slot){
      const html=title?'<div class="gpCheck"'+(warning?' data-warning':'')+'><strong>'+e(title)+'</strong><small>'+e(detail)+'</small></div>':''
      if(slot.innerHTML!==html)slot.innerHTML=html
    }
  }
  function label(){
    const value=match(cache,context())&&cache.value
    if(!value)return match(cache,context())&&cache.failed?'Check status':'Explore'
    if(value.live?.status==='review')return liveLabels.review
    if(value.live?.status==='active'){
      const checked=Date.parse(value.live.checked_at)
      return !cache.failed && Date.parse(value.live.expires_at)>Date.now() && checked>Date.now()-idleMs && checked<=Date.now()+5000?
        (value.live.pending_confirmation?'Confirming with broker':liveLabels.active):'Check live status'
    }
    if(value.status!=='watching' && value.live?.status==='stopped')return liveLabels.stopped
    if(canArm(value))return 'Set up'
    if(value.entitled && !(Date.parse(value.expires_at)>Date.now()))return 'Check access'
    if(value.status==='watching' && !(Date.parse(value.checked_at)>Date.now()-60000))return 'Check status'
    return value.entitled||value.status!=='off'?labels[value.status]:'Explore'
  }
  function publish(a,value,failed=false){
    // Never cache the dialog or any of its inputs.
    cache={id:a.id,token:a.token,value,failed}
    clearTimeout(staleTimer)
    const refreshLabel=()=>{
      for(const node of document.querySelectorAll('[data-pro-label]'))node.textContent=label()
      if(valid(panel)&&panel.mode==='live')panel.root.querySelector('[data-title]').textContent=label()
    }
    refreshLabel()
    refreshCheck()
    if(value?.live?.status==='active'&&[liveLabels.active,'Confirming with broker'].includes(label())){
      const until=Math.min(Date.parse(value.live.checked_at)+idleMs,Date.parse(value.live.expires_at))
      staleTimer=setTimeout(refreshLabel,Math.max(0,until-Date.now()+1))
    }
  }
  function applyRead(p,d){
    const before=p.data
    p.data=d
    if(d.live)p.plan=null
    if(p.mode==='entry'&&!monitoring(d.live)&&entryGuard(p))return
    if(monitoring(d.live)||d.live?.status==='stopped'&&p.mode==='live'){
      if(p.mode==='live' && before?.live?.status===d.live.status && before.live.revision===d.live.revision){
        updateLive(p)
        notice(p,'')
      }else liveStatus(p)
    }else if(p.mode==='status'||d.status==='watching'){
      p.rules={...d.rules}
      if(p.mode==='status')updateStatus(p)
      else status(p)
      notice(p,'')
    }else if(p.mode==='failed'||p.mode==='live'||before?.live?.revision!==d.live?.revision||
        before?.live?.key_check_scope!==d.live?.key_check_scope||before?.live?.eligible!==d.live?.eligible||before?.live?.review?.scope!==d.live?.review?.scope||
        before?.live?.review?.allow_exits!==d.live?.review?.allow_exits||before?.revision!==d.revision||p.live&&before?.fresh_history!==d.fresh_history){
      start(p)
      notice(p,'Account status changed. Review the latest rules.')
    }
  }
  // Refresh live decisions even when the paper watch is off.
  async function sync(force=false){
    const a=context()
    const prior=match(a,cache)&&cache.value
    if(!linked(a)||!a.active&&!monitoring(prior?.live)||panel?.busy||(!force&&Date.now()-lastRead<8000))return
    if(!force&&match(a,cache)&&!cache.failed&&!prior?.live&&(!prior||prior.status==='off')&&Date.now()-lastRead<60000)return
    const seq=++readSeq
    lastRead=Date.now()
    try{
      const next=check(await request(path(a),{token:a.token,guard:()=>match(a,context())}))
      if(seq!==readSeq||!match(a,context()))return
      if(monitoring(prior?.live)&&!next.live)throw Error('Live status missing')
      publish(a,next)
      if(valid(panel)&&panel.data)applyRead(panel,next)
    }catch(err){
      if(seq===readSeq&&match(a,context())){
        const known=monitoring(prior?.live)
        publish(a,known?prior:null,known||err.status!==404)
        if(!valid(panel))return
        if(panel.mode==='live'){
          panel.root.querySelector('[data-title]').textContent='Check live status'
          notice(panel,'Latest status unavailable. Check Match-Trader before relying on protection.')
        }else if(panel.mode==='status'){
          panel.root.querySelector('[data-title]').textContent='Check status'
          notice(panel,'Status unavailable. Refresh to check your paper watch.')
        }else if(panel.mode==='key-check')return open()
        else if(panel.live)uncertain(panel)
      }
    }
  }
  const button=(key,text,primary=false)=>'<button class="btn '+(primary?'primary':'')+'" type="button" data-pro="'+key+'">'+text+'</button>'
  function valid(p){return !!p&&panel===p&&p.root.isConnected&&match(context(),p)}
  function notice(p,text){if(valid(p))p.root.querySelector('[data-notice]').textContent=text}
  function paint(p,mode,body){
    if(!valid(p))return
    wipe(p)
    p.mode=mode
    p.root.dataset.step=mode
    if(entryGuard(p)&&['edit','status','live'].includes(mode)&&!monitoring(p.data.live)){
      body=button('entry','Daily cap & cooldown')+body
    }
    p.root.innerHTML='<div class="gpIdentity"><span>'+e(p.name)+'</span><b>'+(mode==='entry'?(p.data?.entry_provider==='e8'?'E8 web guard':'Web guard'):mode==='key-check'?'Demo · Read only':p.live?(mode==='live'?'Broker account':'Live setup'):'Paper only')+'</b></div><div role="status" data-stop-check></div>'+body+'<div class="gpError" data-notice role="alert"></div>'
    refreshCheck()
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
  function planAction(p,reviewing=false){
    if(p.data?.live)return ''
    const action=p.plan?.action
    if(membership?.mini()||!['sandbox','live','community'].includes(p.plan?.mode))return ''
    if(p.plan.source==='community')return '<div class="gpPlan"><small>Included with your community</small>'+button('portal','Membership')+'</div>'
    if(p.plan.mode==='community')return '<div class="gpPlan"><small>Founding member access</small>'+button('portal','Membership')+'</div>'
    if(action==='portal')return '<div class="gpPlan"><small>'+(p.plan.entitled?'Pro member':'Review billing')+'</small>'+button('portal','Membership')+'</div>'
    if(action!=='checkout'||p.data?.entitled||!reviewing)return ''
    return '<div class="gpPlan"><small>Run paper watches with Pro</small>'+button('checkout','Explore Pro')+'</div>'
  }
  function status(p){
    p.live=false
    paint(p,'status','<div class="gpLead"><h3 data-title></h3><small>Simulation only. Your broker stops and positions are unchanged.</small></div>'+
      '<div class="gpActions">'+button('pause','Pause paper watch',true)+button('edit','Review rules',true)+button('reload','Refresh')+'</div>'+
      accessNote(p)+'<div data-record></div><details><summary>Account rules</summary><div data-summary></div></details>'+planAction(p))
    updateStatus(p)
  }
  function scenario(r,live=false){
    if(!r.breakeven&&!r.trail){
      return '<div class="gpFigure"><small>Example · Account exit</small>'+
        (r.buffer?'<p>With $'+r.buffer_usd+' left before the nearest limit, '+(live?'request a market exit.':'simulate closing open positions.')+'</p>':'')+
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
      '<div><small>Initial stop −1R</small><strong>Example stop '+(end>0?'+':'')+Number(end.toFixed(2))+'R</strong></div></div>'
  }
  function describe(r,live=false){
    const lines=[]
    if(r.breakeven)lines.push('Move the stop to entry at +'+r.be_at/100+'R.')
    if(r.trail)lines.push('From +'+r.trail_at/100+'R, trail by '+r.trail_gap/100+'R.')
    if(r.buffer)lines.push((live?'Request a market exit for covered positions':'Exit all positions')+' at $'+r.buffer_usd+' or less of verified room.')
    if(r.profit)lines.push('After +$'+r.profit_usd+(live?', request a market exit on a $':', exit all on a $')+r.giveback_usd+' pullback from the observed peak.')
    return '<ul class="gpSummary">'+lines.map(l=>'<li>'+l+'</li>').join('')+'</ul>'
  }
  function start(p){
    p.live=false
    p.drafts={}
    if(monitoring(p.data?.live)||p.data?.live?.status==='stopped'&&p.data.status!=='watching')return liveStatus(p)
    if(p.data?.status==='watching'||p.data&&!p.data.live&&p.data.status!=='off')return status(p)
    p.live=canArm(p.data)
    p.rules={...(p.live?p.data.live.rules||defaults:p.draft||p.data?.rules||defaults)}
    // Exit rules need verified history and limits. Preserve any saved choices.
    if(!p.live&&!p.draft&&p.data?.revision===0)p.rules.buffer=false
    edit(p)
  }
  function chooseMode(p,live){
    if(!p.data||live&&!canArm(p.data)||monitoring(p.data.live)||p.data.status==='watching'||p.mode==='edit'&&live===p.live)return
    if(p.mode==='edit'){
      const draft=readEditor(p)
      if(!problem(draft))p.drafts[p.live?'live':'paper']=draft
    }
    p.live=live
    p.rules={...(live?p.drafts.live||p.data.live.rules||defaults:p.drafts.paper||p.data.rules)}
    edit(p)
  }
  function accessNote(p){
    if(!p.data)return ''
    const live=p.data.live
    const firm=String(context()?.account?.firm||p.name||'').toLowerCase().replace(/[^a-z]/g,'')
    const message=live&&!live.eligible?live.reason:!live?
      (firm.includes('fundingpips')?'FundingPips live protection requires firm approval for your login. Execution is off.':'Broker execution is off for this account.')+
      ' Replacing your sync key cannot enable it. Manage stops in Match-Trader.':
      !reviewed(live)?'Refresh to review your current positions before setup.':''
    return message?'<details class="gpGuide" data-access><summary>Live setup unavailable</summary><p>'+e(message)+'</p></details>':''
  }
  function edit(p){
    const r=p.rules
    const restricted=p.live&&p.data.live?.review?.allow_exits!==true
    const stopsOnly=p.live&&!mayExit(p.data)
    if(stopsOnly)r.buffer=r.profit=false
    const rows=fields.map(([key,title,help,spec])=>{
      if(p.live){
        if(key==='breakeven')help='Ask the broker to move the existing stop to entry before fees.'
        if(key==='buffer')help='Request a market exit for covered positions near the nearest verified loss limit.'
        if(key==='profit')help='After the equity target, request a market exit on a pullback from the session high.'
      }
      const disabled=stopsOnly&&(key==='buffer'||key==='profit')
      const inputs=spec.map(([name,label,unit])=>'<label>'+label+' ('+unit+')<input inputmode="'+(unit==='R'?'decimal':'numeric')+'" type="text" maxlength="6" data-rule="'+name+'" value="'+(unit==='R'?r[name]/100:r[name])+'"></label>').join('')
      return '<div class="gpRule"><label class="gpToggle"><span>'+title+'</span><input type="checkbox" role="switch" data-rule="'+key+'" '+(r[key]?'checked':'')+(disabled?' disabled':'')+'></label><div class="gpOptions" '+(r[key]?'':'hidden')+'><p>'+help+'</p><div>'+inputs+'</div></div></div>'
    }).join('')
    const modes=canArm(p.data)?'<div class="gpActions" role="group" aria-label="Choose protection mode">'+
      button('live-mode','Live protection',p.live)+button('paper-mode','Paper mode',!p.live)+'</div>':''
    const intro=p.live?'Use this linked login with a trading key. Review the positions and permissions before you start.':
      p.data?.entitled?'Test these rules against synced positions. Your broker stays read-only.':
      'Free includes Guardian alerts and Intelligence. Pro previews how your rules would act.'
    paint(p,'edit','<div class="gpLead">'+modes+'<h3>Set your guardrails</h3><p>'+intro+'</p></div>'+
      accessNote(p)+demoButton(p)+
      (replaceKey&&eligible(context())&&!monitoring(p.data?.live)&&p.data?.status==='off'?button('replace-key','Replace linked API key'):'')+
      (restricted?'<p class="protectionOff">This login allows stop adjustments only. Guardian cannot close positions.</p>':
       stopsOnly?'<p class="protectionOff">Account exits need faster history checks. You can still use stop rules.</p>':'')+
      '<div class="gpEditor"><div class="gpGuide"><div data-example>'+scenario(r,p.live)+'</div><small>1R is the distance from entry to the first protective stop Guardian observes. Entry excludes fees.</small></div>'+
      '<div class="gpRules">'+rows+'</div></div><div class="gpActions">'+button('review',p.live?'Review live rules':'Review rules',true)+
        button('replay','Trade replay')+'</div>'+
      (p.data?.events.length&&!p.live?button('status','Decision history'):'')+
      (p.problem?'<p>'+e(p.problem)+'</p>'+button('reload','Check again'):'')+planAction(p))
    for(const b of p.root.querySelectorAll('[data-pro$="-mode"]'))b.setAttribute('aria-pressed',String((b.dataset.pro==='live-mode')===!!p.live))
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
    if(p.live)return reviewLive(p)
    const allowed=p.data?.entitled&&Date.parse(p.data.expires_at)>Date.now()
    const foot=allowed?
      '<p>Runs on server syncs until paused, stopped or access expires. A new session can require a fresh start. Watch access is checked regularly.</p>'+
      (p.data.fresh_history&&(r.buffer||r.profit)?'<p>During this watch, TaliTrade may sync trade history more often.</p>':'')+
      '<label class="gpConsent"><input type="checkbox" data-consent><span>Simulate these rules on this account, including new positions, while I’m away. No orders will be sent.</span></label>':
      '<p>'+e(p.problem||'Trade replay is free. A paper watch checks your rules between visits.')+'</p>'
    paint(p,'review','<div class="gpLead"><h3>Review paper watch</h3></div>'+scenario(r)+describe(r)+
      (r.trail||r.breakeven?'<p>Trades without a usable initial stop skip stop management.</p>':'')+
      (r.buffer||r.profit?'<p>Account exits require verified USD limits and reset data. Near a daily limit, TRIS pauses the watch if trade history is 60 seconds old.</p>':'')+
      '<small>Prices can gap between checks. A simulated stop is not a fill or a guarantee against losses.</small>'+foot+
      '<div class="gpActions">'+(allowed?button('arm','Start paper watch',true):button('replay','Trade replay',true))+button('edit','Edit rules')+'</div>'+planAction(p,true))
    const start=p.root.querySelector('[data-pro="arm"]')
    if(start)start.disabled=true
  }
  const permission=(message)=>'<label class="gpConsent"><input type="checkbox" data-live-consent autocomplete="off"><span>'+message+'</span></label>'
  function canCheckKey(p){
    const l=p.data?.live
    return eligible(context())&&['off','stopped'].includes(l?.status)&&p.data.status!=='watching'&&
      typeof l.key_check_scope==='string'&&/^[a-f0-9]{64}$/.test(l.key_check_scope)
  }
  const demoButton=p=>canCheckKey(p)?button('demo-key','Check demo key'):''
  function demoKey(p){
    if(!canCheckKey(p)||!['edit','live'].includes(p.mode))return
    if(p.mode==='edit'){
      const draft=readEditor(p)
      if(!problem(draft))p.rules=draft
    }
    p.scope=p.data.live.key_check_scope
    paint(p,'key-check','<div class="gpLead"><h3>Check demo key</h3>'+
      '<p>Check the linked Match-Trader login and read open positions. No open trade is required.</p></div>'+
      '<p>Your sync key stays unchanged. This check cannot start a watch, move stops or confirm trading permissions. Guardian does not save this key.</p>'+
      '<small>Key checks and watch starts share five attempts per ten minutes. You can always request a stop.</small>'+
      '<div class="gpOptions"><label>Demo API token<input type="password" data-broker-token autocomplete="off" spellcheck="false" autocapitalize="none" maxlength="4096"></label></div>'+
      '<div class="gpActions">'+button('check-key','Check login only',true)+button('back-key','Back')+'</div>')
    observeKey(p)
  }
  function observeKey(p){
    unlockLive(p)
    p.observer=new MutationObserver(()=>{if(!valid(p))wipe(p)})
    p.observer.observe(q('#dialog'),{childList:true})
  }
  async function checkKey(p){
    if(p.mode!=='key-check'||!canCheckKey(p)||p.scope!==p.data.live.key_check_scope)return
    const input=p.root.querySelector('[data-broker-token]')
    if(!input||!validKey(input))return
    const body={action:'check_key',consent:true,revision:p.data.live.revision,scope:p.scope,token:input.value.trim()}
    wipe(p)
    p.busy=true
    const seq=++readSeq
    p.root.querySelectorAll('button,input').forEach(el=>el.disabled=true)
    notice(p,'Checking the demo login…')
    const guard=()=>valid(p)&&eligible(context())&&seq===readSeq
    let matched=false, failure='Check the selected account, key permissions and sync status, then refresh.'
    try{
      const r=await request('/guardian-pro/live/'+p.id.slice(6),{token:p.token,method:'PUT',body,timeout:15000,guard})
      matched=r?.matched===true&&r.write_verified===false&&r.revision===body.revision
    }catch(err){
      // Never display a provider message or echoed input.
      if(err?.status===401)failure='Sign in again before checking the key.'
      else if(err?.status===429)failure='Too many attempts. Wait ten minutes before checking again.'
      else if(err?.status===409)failure='Account status changed. Refresh Guardian before checking again.'
      else if(err?.status>=500||err?.name==='AbortError')failure='Service unavailable. Check your account directly in Match-Trader.'
    }finally{delete body.token;p.busy=false}
    if(!valid(p))return
    if(!guard())return open()
    paint(p,'key-check','<div class="gpLead"><h3 role="status">'+
      (matched?'Demo login matched':'Could not verify demo login')+'</h3><p>'+
      (matched?'Account and position reads passed. Stop update permissions remain unverified.':
        failure)+'</p></div>'+
      '<p>This check started no watch and saved no key. Your sync connection is unchanged.</p>'+
      button('back-key','Back to Guardian',true))
  }
  const validKey=input=>/^[A-Za-z0-9._~-]{20,4096}$/.test(input.value.trim())
  function reviewLive(p){
    if(!canArm(p.data)||!eligible(context()))return uncertain(p)
    const r=p.rules,stops=r.breakeven||r.trail,exits=r.buffer||r.profit
    const review=p.data.live.review
    p.scope=review.scope
    if(exits&&!mayExit(p.data))return edit(p)
    const positions=(review.approval_until?'<small>Approval ends '+e(stamp(review.approval_until))+'</small>':'')+'<h3>Covered positions · '+review.positions.length+'</h3><ul class="gpSummary" data-covered>'+
      review.positions.map(x=>'<li>'+e(x.symbol)+' · '+e(x.side)+' · '+e(x.volume)+' lots<br>Entry '+e(x.open_price)+' · Stop '+e(x.sl_price||'None')+'</li>').join('')+'</ul>'
    const rights=[stops?'update positions':null,exits?'close positions':null].filter(Boolean).join(' and ')
    paint(p,'live-review','<div class="gpLead"><h3>Review live protection</h3>'+
      '<p>These rules can affect real funds, even while you’re away. Only the positions open when you start are covered (up to five). Access ends within 24 hours.</p></div>'+
      positions+describe(r,true)+
      (stops?'<small>Each position needs an initial stop on the loss side of entry.</small>':'')+
      (exits?'<small>Account exits need verified USD limits, reset data and current trade history.</small>':'')+
      '<p class="protectionOff">Delays, price gaps and fees can cause losses or limit breaches. Adding or changing a position or losing sync can stop protection. Stop Guardian and wait for confirmation before editing stops manually. Simultaneous changes can overwrite a tighter stop. Check your broker regularly.</p>'+
      '<div class="gpOptions"><label>Trading API token for this login'+
      '<input type="password" autocomplete="off" autocorrect="off" spellcheck="false" autocapitalize="none" maxlength="4096" data-broker-token></label></div>'+
      '<small>Guardian uses this key only for this watch. Your read-only sync connection stays separate. In API Access, create a custom token for this login. Allow reads for platform details, account, summary and positions'+
      (stops?', plus symbols and quotes':'')+'. Allow it to '+rights+'. Account access alone does not confirm token permissions. TaliTrade stores the token encrypted while active.</small>'+
      (stops?permission('I authorize Guardian to tighten existing stop losses on this account.'):'')+
      (exits?permission('I authorize Guardian to close covered positions at market, including at a loss.'):'')+
      '<div class="gpActions">'+button('live-arm','Start live protection',true)+button('edit','Edit rules')+'</div>')
    observeKey(p)
  }
  function confirmed(p){
    const boxes=[...p.root.querySelectorAll('[data-live-consent]')]
    const r=p.rules
    const required=p.mode==='live-review'?Number(r.trail||r.breakeven)+Number(r.buffer||r.profit):1
    return boxes.length===required&&boxes.every(b=>b.checked)
  }
  function unlockLive(p){
    if(p.mode==='key-check'){
      const submit=p.root.querySelector('[data-pro="check-key"]')
      if(submit)submit.disabled=p.busy||!validKey(p.root.querySelector('[data-broker-token]'))
      return
    }
    const btn=p.root.querySelector('[data-pro="live-arm"],[data-pro="acknowledge"]')
    if(!btn)return
    const input=p.root.querySelector('[data-broker-token]')
    const settling=p.data.live.status==='review'&&!(reviewAt(p.data.live)<=Date.now())
    btn.disabled=p.busy||settling||!confirmed(p)||!!input&&!/^\S{20,4096}$/.test(input.value.trim())
  }
  function updateLive(p){
    const l=p.data.live
    p.root.querySelector('[data-title]').textContent=label()
    const history=l.events.slice(0,15).map(ev=>'<li><time>'+e(stamp(ev.at))+'</time>'+e(ev.message)+'</li>').join('')
    p.root.querySelector('[data-record]').innerHTML='<p>'+e(l.reason)+'</p>'+
      (l.checked_at?'<small>Last check · '+e(stamp(l.checked_at))+'</small>':'')+
      (l.status==='active'&&l.pending_confirmation===true?'<p class="protectionOff">Waiting for broker confirmation. Check Match-Trader before making changes.</p>':'')+
      (l.status==='active'?'<small>Access ends · '+e(stamp(l.expires_at))+'</small>':'')+
      (l.rules?'<h3>Live rules</h3>'+describe(l.rules,true):'')+
      (history?'<h3>Broker activity</h3><ol class="gpLog">'+history+'</ol>':'')
  }
  function liveStatus(p){
    const l=p.data.live,active=l.status==='active',review=l.status==='review'
    p.live=true
    const settling=review&&reviewAt(l)>Date.now()
    const controls=active?button('stop','Stop live protection',true):
      review?button('acknowledge','Confirm broker review',true):
      ((canArm(p.data)?button('live-mode','Set up again',true):'')+button('paper-mode','Paper mode'))
    paint(p,'live','<div class="gpLead"><h3 data-title></h3></div>'+(l.status==='stopped'?accessNote(p)+demoButton(p):'')+
      (review?'<p class="protectionOff">Live actions are on hold. Check positions, fills and stops directly in Match-Trader before continuing.</p>'+
        (settling?'<small data-wait>Allow 45 seconds for pending requests to settle. Review after '+e(stamp(reviewAt(l)))+'.</small>':'')+
        permission('I reviewed this account in Match-Trader. Clear this warning and leave protection off.'):'')+
      '<div class="gpActions">'+controls+button('live-refresh','Refresh')+'</div>'+
      (active?'<small>Stopping prevents future actions. Broker stops and actions already submitted can still take effect.</small>':'')+
      '<div data-record></div>')
    updateLive(p)
    unlockLive(p)
    if(settling){
      const box=p.root.querySelector('[data-live-consent]')
      box.disabled=true
      p.reviewTimer=setTimeout(()=>{
        if(!valid(p)||!box.isConnected)return
        box.disabled=false
        p.root.querySelector('[data-wait]')?.remove()
        unlockLive(p)
      },Math.max(0,reviewAt(l)-Date.now()+1))
    }
  }
  function uncertain(p){
    p.live=true
    paint(p,'failed','<p role="alert">Live status unconfirmed. Check your broker now. Protection may still be running. Revoke the separate token in Match-Trader to prevent future requests.</p>'+
      button('reload','Check live status',true))
  }
  async function writeLive(p,action){
    if(!valid(p)||p.busy||!p.data?.live)return
    const arm=action==='arm', l=p.data.live
    if(action==='stop'&&l.status!=='active')return
    if(action==='acknowledge'&&(l.status!=='review'||!(reviewAt(l)<=Date.now())||!confirmed(p)))return
    const body={action,revision:l.revision}
    if(arm){
      if(!p.live||p.mode!=='live-review'||!canArm(p.data)||!eligible(context())||!confirmed(p)||problem(p.rules))return
      const input=p.root.querySelector('[data-broker-token]')
      if(!input||!/^\S{20,4096}$/.test(input.value.trim()))return
      if((!mayExit(p.data)&&(p.rules.buffer||p.rules.profit))||!p.scope||p.scope!==l.review.scope){wipe(p);return open()}
      Object.assign(body,{scope:p.scope,rules:p.rules,consent:true,token:input.value.trim(),
        permissions:{stops:p.rules.breakeven||p.rules.trail,exits:p.rules.buffer||p.rules.profit}})
      wipe(p)
    }
    p.busy=true
    const seq=++readSeq
    p.root.querySelectorAll('button,input').forEach(el=>el.disabled=true)
    notice(p,arm?'Checking the account with Match-Trader…':'Confirming with Guardian…')
    try{
      const live=checkLive(await request('/guardian-pro/live/'+p.id.slice(6),{
        token:p.token,method:'PUT',body,timeout:20000,guard:()=>valid(p)&&(!arm||eligible(context()))}))
      if(!match(p,context()))return
      if(seq!==readSeq){lastRead=0;return}
      if(live.revision<=l.revision)throw Error('Outdated status')
      const next={...p.data,live}
      publish(p,next)
      if(!valid(p))return
      p.data=next
      liveStatus(p)
    }catch(err){
      if(!match(p,context()))return
      if(seq!==readSeq){lastRead=0;return}
      publish(p,monitoring(l)?p.data:null,true)
      if(!valid(p))return
      if(monitoring(l)){
        liveStatus(p)
        notice(p,'Could not confirm this change. Refresh and check Match-Trader now. Revoke the token there to prevent further requests.')
      }else if(arm&&[403,422].includes(err.status)){
        // Only the dedicated server-sanitized field is suitable for display.
        const reason=err.status===422&&typeof err.liveReason==='string'&&err.liveReason.length<=240&&
          err.liveReason.trim()&&!err.liveReason.includes(body.token)?err.liveReason:
          'Check the account, open positions, rules and token permissions before trying again.'
        paint(p,'failed','<p role="alert">Could not start. '+e(reason)+'</p>'+button('reload','Check live status',true))
      }else uncertain(p)
    }finally{
      delete body.token
      p.busy=false
      if(valid(p))unlockLive(p)
    }
  }
  async function write(p,action){
    const arm=action==='arm'
    if(arm&&!(Date.parse(p.data?.expires_at)>Date.now())){notice(p,'Test access expired. Reopen to check your plan.');return}
    if(!valid(p)||p.live||monitoring(p.data?.live)||p.busy||!p.data|| (arm&&(!p.root.querySelector('[data-consent]')?.checked||!p.data.entitled||Date.parse(p.data.expires_at)<=Date.now())))return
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
      if(monitoring(d.live))liveStatus(p)
      else status(p)
    }catch(err){
      if(!valid(p))return
      publish(p,null,true)
      paint(p,'failed','<p role="alert">'+(err.status===409?'These rules changed elsewhere.':err.status===403?'Test access expired.':err.status===422?'The server could not accept these rules.':'Could not confirm your change.')+' Check the latest status before trying again.</p>'+button('reload','Reload status',true))
    }finally{p.busy=false}
  }
  function membershipView(p){
    if(!membership||p.busy||p.data?.live||membership.mini())return
    const draft=p.mode==='edit'?readEditor(p):p.rules
    membership.present('plan',()=>open(!problem(draft)?draft:null))
  }
  // Each provider has its own extension and grant. An unknown provider has no panel.
  const extensionIds={fundingpips:'aigdpcmfcnnjkbdikpnblooomhjlkcao',e8:'hphdoffoflpicfimmmjhogjjinmjlfln'}
  const entryGuard=p=>p.data?.entry_guard===true&&Object.hasOwn(extensionIds,p.data.entry_provider)?p.data.entry_provider:null
  const entryLabels={off:'No cap set',unverified:'Data unverified · check the browser banner',daily_cap:'Daily cap reached',
    cooldown:'30-minute cooldown',two_losses:'Two losses · done for the day',clear:'No pause reported'}
  function extensionMessage(provider,message){
    return new Promise((resolve,reject)=>{
      if(!window.chrome?.runtime?.sendMessage)return reject(Error())
      const timer=setTimeout(()=>reject(Error()),3000)
      window.chrome.runtime.sendMessage(extensionIds[provider],message,r=>{
        clearTimeout(timer)
        if(window.chrome.runtime.lastError||!r)reject(Error())
        else resolve(r)
      })
    })
  }
  async function entryPanel(p,key){
    const provider=entryGuard(p)
    if(!valid(p)||p.busy||!eligible(context())||!provider||monitoring(p.data.live))return
    const isE8=provider==='e8'
    const save=key==='entry-save'||key==='entry-off',pair=key==='entry-pair'
    if((save||pair)&&(p.mode!=='entry'||!p.entry||!p.root.querySelector('[data-entry-consent]')?.checked))
      return notice(p,'Confirm the browser coverage and limits first.')
    const url='/guardian-pro/entry/'+p.id.slice(6)
    const guard=()=>valid(p)&&eligible(context())&&entryGuard(p)===provider
    let options={token:p.token,guard}
    if(save){
      const raw=p.root.querySelector('[data-entry-cap]').value.trim()
      const off=key==='entry-off'
      if(!off&&(!/^\d{1,7}(?:\.\d{1,2})?$/.test(raw)||Number(raw)<=0||Number(raw)>1000000))
        return notice(p,'Enter a positive dollar cap up to $1,000,000 with at most two decimal places.')
      options={...options,method:'PUT',body:{cap_cents:off?0:Math.round(Number(raw)*100),revision:p.entry.revision,consent:true}}
    }
    p.busy=true
    ++readSeq
    paint(p,'entry','<p role="status">Checking the verified firm day…</p>')
    try{
      if(pair){
        const available=await extensionMessage(provider,{type:'TALI_GUARD_PRESENT'})
        if(!guard())return
        if(available.supported!==true)throw Error()
        options={...options,method:'POST',body:{consent:true}}
      }
      const d=await request(url+(pair?'/pair':''),options)
      if(!guard())return
      if(!Object.hasOwn(entryLabels,d?.state)||!Number.isSafeInteger(d.revision))throw Error()
      if(pair){
        const grant=d.pairing_key
        delete d.pairing_key
        if(!/^\d{1,4}$/.test(d.pairing_label)||typeof grant!=='string'||!/^[A-Za-z0-9_-]{43}$/.test(grant))throw Error()
        const accepted=await extensionMessage(provider,{type:'TALI_GUARD_PAIR',key:grant,label:d.pairing_label})
        if(!guard())return
        if(accepted.paired!==true)throw Error()
      }
      p.entry=d
      const active=d.state!=='off'
      const room=Number.isSafeInteger(d.remaining_cents)?dollars(d.remaining_cents):'Unverified'
      const proposed=d.next_cap===0?'Turn off at reset':d.next_cap?dollars(d.next_cap)+' from next reset':''
      if(isE8){
        const paused=['cooldown','two_losses','daily_cap'].includes(d.state)
        const actionGrid='<div class="gpActions" style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-items:stretch">'
        paint(p,'entry','<div class="gpLead"><h3>Daily cap &amp; cooldown</h3>'+
          '<div role="status" style="border-left:3px solid currentColor;padding:10px 12px;margin:12px 0;border-radius:6px;background:var(--bg);color:'+
          (paused?'var(--amber)': 'var(--text)')+'"><strong>'+(paused?'PAUSE · ':'')+entryLabels[d.state]+'</strong></div></div>'+
          (active?'<div class="gpGuide" style="position:static;margin-bottom:12px"><strong>'+dollars(d.cap_cents)+' daily cap · '+room+' remaining</strong>'+
            (d.until?'<p>Paused until '+e(stamp(d.until))+' at the earliest.</p>':'')+
            (d.reset?'<p>Firm reset · '+e(stamp(d.reset))+'</p>':'')+
            (proposed?'<p>'+e(proposed)+'</p>':'')+'<small>Snapshot only. Refresh to check again.</small></div>':'')+
          '<div class="gpOptions"><label>Daily loss cap (USD)<input data-entry-cap type="text" inputmode="decimal" maxlength="10" placeholder="Enter amount" value="'+
          (Number.isSafeInteger(d.cap_cents)?(d.cap_cents/100).toFixed(2):'')+'"></label></div>'+
          '<p>Guardian uses the tighter of your cap and E8’s limits, including open losses. Lowering your cap takes effect now. Raising it or turning it off waits until reset.</p>'+
          '<details><summary>When entries pause</summary><ul class="gpSummary"><li>One loss → pause for 30 minutes.</li><li>Two losses in a row or the cap → stop until reset. Only a win clears the streak.</li><li>Entries within five seconds count together until a position closes. A loss counts as soon as it closes, even with another position open.</li></ul></details>'+
          '<p class="protectionOff"><strong>Browser only</strong> · Pair a dedicated profile and check the E8 banner. Guardian pauses recognized entry buttons. Removing the pairing, turning off the extension, private windows, other browsers, apps, shortcuts, external charts and pending orders all bypass it. Verify exits and stop edits before use. Open positions and sync delays can take losses past your cap. A brief dip between readings can be missed.</p>'+
          '<small><strong>Temporary pilot limit:</strong> in a paired browser, entries stay paused while any position is open. E8 equity cannot yet be read often enough to check them safely. Exits and stop edits are not paused. Fast monitoring must be running. Stale data, login mismatches and reset also pause entries. Verify the next day and pair again to resume.</small>'+
          '<details><summary>How pairing works</summary><p>The extension receives a status-only key and the last four digits of the account. It checks the full login locally. Pairing replaces this profile’s previous guard. The pause applies to every E8 tab here. Embedded E8 frames stay paused. Remove pairing in the extension.</p></details>'+
          '<label class="gpConsent"><input type="checkbox" data-entry-consent><span>I understand this is a browser restriction and authorize the selected change.</span></label>'+
          '<div class="gpActions">'+button('entry-save',active?'Update cap':'Save cap',true)+'</div>'+
          actionGrid+(active?button('entry-pair','Pair this browser')+button('entry-off','Turn off at reset'):'')+
          button('entry','Refresh')+button('reload','Back to Guardian')+'</div>')
      }else{
        paint(p,'entry','<div class="gpLead"><h3>Daily cap &amp; cooldown</h3><p role="status">'+entryLabels[d.state]+'</p></div>'+
          (active?'<div class="gpGuide"><strong>'+dollars(d.cap_cents)+' daily cap · '+room+' remaining</strong>'+
            (d.until?'<p>Paused until '+e(stamp(d.until))+' at the earliest.</p>':'')+
            (d.reset?'<p>Firm reset · '+e(stamp(d.reset))+'</p>':'')+
            (proposed?'<p>'+e(proposed)+'</p>':'')+'<small>Snapshot only. Refresh to check again.</small></div>':'')+
          '<div class="gpOptions"><label>Daily loss cap (USD)<input data-entry-cap type="text" inputmode="decimal" maxlength="10" placeholder="Enter amount" value="'+
          (Number.isSafeInteger(d.cap_cents)?(d.cap_cents/100).toFixed(2):'')+'"></label></div>'+
          '<p>Uses equity from the verified daily reference, including open P&amp;L. The tighter firm limit applies. Reductions apply now. Increases and turning off wait for the next verified reset.</p>'+
          '<ul class="gpSummary"><li>One losing attempt pauses new entries for 30 minutes.</li><li>Two consecutive losses or the cap pause entries until reset. A win resets the streak, a scratch does not.</li><li>Positions opened together within five seconds count once. A loss counts as soon as it closes, even with another position open. A new entry after a close starts a new attempt.</li></ul>'+
          '<p class="protectionOff"><strong>Browser only</strong> · Pair the extension to block recognized new-order buttons in every FundingPips web tab of this browser profile. Use a dedicated profile for this account. Removing the pairing, turning off the extension, private windows, other browsers, apps, shortcuts, external charts and pending orders all bypass it. Exits and stop edits stay available. Delayed data, gaps and open trades can take losses past the cap.</p>'+
          '<small>Pairing lasts 24 hours. Fast monitoring must be running. Missing or stale data pauses recognized entries. If equity goes unread for 75 seconds with a position open, they stay paused until the next verified reset. Re-pair after expiry. The extension receives a status-only credential and the last four login digits. It checks the full visible demo login locally before allowing recognized entries. A missing or different login keeps entries paused. Pairing replaces the previous guard in this profile. Confirm its banner in FundingPips.</small>'+
          '<label class="gpConsent"><input type="checkbox" data-entry-consent><span>I understand this is a browser restriction and authorize the selected change.</span></label>'+
          '<div class="gpActions">'+button('entry-save',active?'Update cap':'Save cap',true)+
          (active?button('entry-pair','Pair this browser')+button('entry-off','Turn off at reset'):'')+
          button('entry','Refresh')+button('reload','Back to Guardian')+'</div>')
      }
      if(pair)notice(p,'Pairing sent. Verify the Guardian web banner in your '+(isE8?'E8 Match-Trader':'FundingPips')+' tab.')
      else if(save)notice(p,'Settings saved. Browser blocking requires a paired extension.')
    }catch{
      if(!valid(p))return
      paint(p,'entry','<p role="alert">'+(pair?'Pairing unconfirmed. Check the TaliTrade '+(isE8?'E8 ':'')+'extension and refresh.':
        'Could not confirm settings. Check the demo login, firm reset, loss rules and that fast monitoring is running.')+
        ' Verify your broker directly.</p>'+button('entry','Refresh')+button('reload','Back to Guardian'))
    }finally{p.busy=false}
  }
  async function open(draft=null){
    const a=context()
    if(!a)return
    ++readSeq
    lastRead=Date.now()
    wipe(panel)
    show('Guardian Pro','<div id="gp" tabindex="-1"><p role="status">Checking account access…</p></div>')
    const p=panel={...a,draft,root:q('#gp'),rules:{...defaults},drafts:{}}
    const guard=()=>valid(p)
    p.root.addEventListener('input',event=>{
      if(!valid(p))return
      if(event.target.matches('[data-live-consent],[data-broker-token]'))return unlockLive(p)
      if(event.target.matches('[data-consent]'))p.root.querySelector('[data-pro="arm"]').disabled=!event.target.checked
      if(event.target.matches('[data-rule]')){
        const r=readEditor(p)
        notice(p,'')
        p.root.querySelector('[data-example]').innerHTML=problem(r)?'<p>'+e(problem(r))+'</p>':scenario(r,p.live)
      }
    })
    p.root.addEventListener('click',event=>{
      const key=event.target.closest('button')?.dataset.pro
      if(!key||!valid(p)||p.busy)return
      event.stopPropagation()
      if(key==='entry'||key==='entry-save'||key==='entry-pair'||key==='entry-off')return entryPanel(p,key)
      if(key==='demo-key')return demoKey(p)
      if(key==='check-key')return checkKey(p)
      if(key==='back-key'&&p.mode==='key-check')return p.data.live.status==='stopped'?liveStatus(p):edit(p)
      if(key==='replace-key'&&replaceKey&&eligible(context())&&!monitoring(p.data?.live)&&p.data?.status==='off'){
        wipe(p)
        return replaceKey(p.id)
      }
      if(key==='live-mode'||key==='paper-mode')return chooseMode(p,key==='live-mode')
      if(key==='live-arm'||key==='stop'||key==='acknowledge')return writeLive(p,key==='live-arm'?'arm':key)
      if(key==='live-refresh')return sync(true)
      if(key==='replay')return replay()
      if(key==='review')return review(p)
      if(key==='edit')return edit(p)
      if(key==='status')return status(p)
      if(key==='reload')return open()
      if(key==='arm'||key==='pause')return write(p,key)
      if(key==='checkout'||key==='portal')return membershipView(p)
    })

    try{
      // The no-paywall flow reads only the linked account and never contacts billing.
      if(eligible(a)||linked(a)&&match(a,cache)&&monitoring(cache.value?.live)){
        const d=check(await request(path(a),{token:a.token,guard}))
        if(!valid(p))return
        if(monitoring(cache?.value?.live)&&match(cache,a)&&!d.live)throw Error('Live status missing')
        p.data=d
        publish(a,d)
        if(d.live)return start(p)
      }
      // A hosted checkout return is never a grant. Check again after a membership change.
      try{p.plan=membership?await membership.status(a.token):await request('/guardian-pro/plan/status',{token:a.token,guard,timeout:5000})}catch(err){
        if(err.status!==404)p.problem='Plan refresh unavailable. Check status before relying on this simulation.'
      }
      if(!valid(p))return
      if(!eligible(a)){
        if(p.plan?.action!=='portal')p.plan=null
        p.problem='Connect an active Match-Trader account to use a paper watch.'
        return edit(p)
      }
      if(typeof p.plan?.entitled==='boolean'&&p.plan.entitled!==p.data.entitled){
        const d=check(await request(path(a),{token:a.token,guard}))
        if(!valid(p))return
        p.data=d
        publish(a,d)
      }
    }catch(err){
      if(!valid(p))return
      if(match(cache,a)&&monitoring(cache.value?.live)){
        p.data=cache.value
        publish(a,p.data,true)
        liveStatus(p)
        return notice(p,'Status unavailable. Check Match-Trader for pending changes.')
      }
      publish(a,null,err.status!==404)
      if(p.plan?.action!=='portal')p.plan=null
      p.problem=err.status===404?'Paper watch is unavailable on this account. Explore the rules or try a replay.':'Could not verify access. Existing watches may still be running.'
    }
    start(p)
  }
  return {open,sync,clear,label,refreshCheck}
}

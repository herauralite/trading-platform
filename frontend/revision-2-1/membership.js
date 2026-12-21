/* Web plan UI. Only the server grants access, including after a hosted return. */
globalThis.createMembership = function ({session, request, show, openRules, addAccount, art, mini, linked, close}) {
  // Telegram consumes its launch fragment on first entry. Preserve the
  // sales restriction across reloads of the same Mini App tab.
  const inApp=()=>{
    if(mini()){
      try{sessionStorage.setItem('tali_mini_billing','hidden')}catch{}
      return true
    }
    try{return sessionStorage.getItem('tali_mini_billing')==='hidden'}catch{return true}
  }
  const base = '/guardian-pro/plan/'
  const action = (key,label,primary=false) => '<button type="button" data-plan="'+key+'" class="btn '+(primary?'primary':'link')+'">'+label+'</button>'
  const money = q => new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'}).format(q.amount/100)
  const offer = p => ['live','sandbox'].includes(p?.mode) && p.action==='checkout' && p.entitled===false &&
    p.quote?.currency==='usd' && p.quote.interval==='month' && Number.isSafeInteger(p.quote.amount) &&
    p.quote.amount>0 && /^price_[a-zA-Z0-9]+$/.test(p.quote.price_id)
  const canManage = p => ['live','sandbox'].includes(p?.mode) && p.action==='portal'
  const identity = p => p?.source==='community'?'Community access':p?.entitled?'Member':'Free'
  const current = token => !!token && token===session()
  let known, pending, seq=0
  function clear(){seq++;known=pending=null}
  async function status(token){
    if(!current(token))throw Error()
    if(pending?.token===token)return pending.promise
    const order=++seq
    const promise=request(base+'status',{token,guard:()=>current(token),timeout:22000}).then(p=>{
      if(!current(token)||seq!==order||typeof p?.entitled!=='boolean'||!['live','sandbox','community'].includes(p.mode)||
         !['none','checkout','portal'].includes(p.action)||p.entitled&&!['community','stripe'].includes(p.source))throw Error()
      known={token,p}
      const row=document.querySelector('[data-membership] small')
      if(row)row.textContent=label()
      return p
    }).catch(e=>{if(order===seq)known=null;throw e}).finally(()=>{if(order===seq)pending=null})
    pending={token,promise}
    return promise
  }
  function label(){
    const p=current(known?.token)?known.p:null
    if(p?.entitled)return 'Guardian Pro · '+identity(p)
    if(canManage(p))return 'Review subscription'
    return 'Plan and access'
  }
  const hero=(title,detail)=>'<div class="mpSky horizon" data-scene="arctic" data-light="2">'+art()+
    '<span>GUARDIAN <strong>PRO</strong></span><h3>'+title+'</h3><p>'+detail+'</p></div>'
  const included='<ul class="mpList"><li>Check synced positions for missing stops</li><li>Test break-even and trailing rules</li><li>Simulate exits near a loss limit or after a profit pullback</li><li>Review when each rule would have acted</li></ul>'
  const terms='<p class="mpNote">Paper monitoring on active Match-Trader accounts. No live orders or broker access are included. Limits need verified account rules.</p>'
  const validId=id=>typeof id==='string'&&/^[1-9][0-9]{0,15}$/.test(id)&&Number(id)<2**52
  const ownId=p=>validId(p.telegram_id)?'<div class="mpRow"><div>Your Telegram ID<b>'+p.telegram_id+'</b></div><button type="button" data-plan="copy">Copy ID</button></div>':''
  function present(state='plan',back=null){
    const token=session()
    if(!token)return
    show(state==='checkout'?'Review checkout':'Your membership','<div id="mp" aria-live="polite"><p role="status">Checking access…</p></div>')
    const root=document.getElementById('mp')
    const valid=()=>root.isConnected&&current(token)
    const render=html=>{if(valid()){root.innerHTML=html;root.closest('#dialog').scrollTop=0}}
    let plan,busy=false,change,members=[]
    const leave=()=>back?back():close()
    function paint(){
      const p=plan
      const billing=!inApp()
      const sandbox=p.mode==='sandbox'&&billing?'<small class="mpSandbox">Test mode · No real charges</small>':''
      const tools=canManage(p)&&billing?action('portal','Manage subscription'):''
      const end=action('back',back?'Back to rules':'Close')
      const explorer=linked()?action('rules','Open Guardian Pro',true):action('connect','Connect an account',true)
      if(p.entitled){
        const member=p.source==='community'
        render(hero(member?'Welcome to Pro.':'Your plan is active.',member?'Founding community · Lifetime access':'Guardian Pro is ready in your workspace.')+
          (member?'<p>Your Telegram ID includes permanent Pro access. No purchase is needed.</p>':'')+
          (member&&canManage(p)?'<p>You also have a separate Stripe subscription. Community access does not cancel it.</p>':'')+
          (p.billing_unavailable?'<p>Billing could not be checked. Refresh before changing an existing subscription.</p>'+action('refresh','Check again'):'')+
          (p.can_manage_founders===true?action('members','Founding members'):'')+
          included+terms+explorer+ownId(p)+(tools?sandbox+tools:'')+end)
      }else if(state==='success'){
        render(hero('Checking your subscription','Access starts after payment is confirmed.')+
          '<p>Confirmation can take a moment. Check again before starting another checkout.</p>'+action('refresh','Check access',true)+tools+end)
      }else if(canManage(p)){
        render(hero('Plan needs attention','You still have free monitoring and alerts.')+
          '<p>Pro access could not be confirmed. Check your subscription status.</p>'+sandbox+tools+action('refresh','Check access')+end)
      }else if(!billing||!offer(p)){
        render(hero('Free workspace','Monitoring, alerts and trade replay are included.')+
          (p.mode==='community'?'<p>Payments are off. Founding members can share their Telegram ID privately with the founder to unlock Pro.</p>':'<p>We couldn’t confirm a Pro membership for this Telegram account.</p>')+ownId(p)+action('refresh','Check access again')+end)
      }else if(state==='checkout'&&linked()){
        const price=money(p.quote)
        render(hero('Guardian Pro','Monthly membership · USD')+sandbox+
          '<div class="mpTotal"><span>Monthly subscription</span><strong>'+price+'</strong></div>'+
          '<p>Renews monthly at '+price+' until canceled. Stripe shows the final total and any taxes before you confirm. Manage or cancel in Profile → Membership.</p>'+
          terms+action('checkout',p.mode==='sandbox'?'Continue to test checkout':'Continue to Stripe',true)+
          action('overview','Back to membership')+'<small>Payment details stay with Stripe.</small>')
      }else{
        render(hero('See your rules in action.','Keep your alerts. Add a paper watch to your account.')+
          (state==='cancel'?'<p>Checkout canceled. Your free workspace is unchanged.</p>':'')+
          included+terms+sandbox+'<div class="mpTotal"><b>Guardian Pro</b><span><strong>'+money(p.quote)+'</strong> / month</span></div>'+
          (linked()?action('review','Review checkout',true):action('connect','Connect Match-Trader first',true))+
          '<a href="/pro" target="_blank" rel="noopener noreferrer">Compare plans ↗</a>'+action('back',back?'Back to rules':'Stay on Free'))
      }
    }
    function rosterView(message=''){
      change=null
      render(hero('Founding members',members.length+' listed · No recurring charge')+
        '<p>Ask each member for the ID in Profile → Membership. Access stays with that Telegram account until you remove it.</p>'+
        '<label class="mpEntry">Telegram user ID<input data-member inputmode="numeric" autocomplete="off" spellcheck="false" placeholder="Enter digits only"></label>'+
        '<div role="alert">'+message+'</div>'+action('add','Review access',true)+
        members.map(id=>'<div class="mpRow"><b>'+id+'</b><button type="button" data-plan="remove" data-member-id="'+id+'" aria-label="Remove '+id+'">Remove</button></div>').join('')+
        action('overview','Back to membership'))
    }
    async function roster(edit){
      if(plan?.can_manage_founders!==true||busy||!valid())return
      busy=true
      change=null
      render('<p role="status">Checking founding members…</p>')
      try{
        const data=await request(base+'founders',{token,guard:valid,timeout:22000,...(edit?{method:'POST',body:edit}:{})})
        if(!valid())return
        const ids=data.members.map(m=>m.id)
        if(!ids.every(validId)||edit&&ids.includes(edit.id)!==(edit.action==='add'))throw Error()
        members=ids
        rosterView(!edit?'':edit.action==='add'?'Pro granted. Ask the member to check access.':'Founding access removed.')
      }catch(err){
        render('<p role="alert">'+(err.status===409?'This ID is managed separately.':'Could not verify the list. Refresh before making any more changes.')+'</p>'+action('members','Refresh list',true)+action('overview','Back to membership'))
      }finally{busy=false}
    }
    function reviewMember(key,id){
      if(plan?.can_manage_founders!==true)return
      const add=key==='add'
      if(!validId(id)||id===plan.telegram_id||members.includes(id)===add){
        root.querySelector('[role=alert]').textContent=members.includes(id)?'Already on your list.':'Enter another member’s numeric Telegram ID.'
        return
      }
      change={action:key,id}
      render(hero(add?'Grant Pro access?':'Remove access?','Telegram ID · '+id)+
        '<p>'+(add?'Check the exact ID. Access starts immediately, with no payment or permission to place trades.':'This removes founding access and pauses the member’s paper watches. It does not change any broker orders.')+'</p>'+
        action('confirm',add?'Grant Pro':'Remove access',true)+action('cancel','Cancel'))
    }
    function failed(error){
      render('<h3>'+(error.status===404?'Memberships are unavailable':'Access needs another check')+'</h3>'+
        '<p>Your free tools are available. We’ll verify your plan before offering checkout.</p>'+action('refresh','Check again',true)+action('back',back?'Back to rules':'Close'))
    }
    async function refresh(){
      if(busy||!valid())return
      busy=true
      render('<p role="status">Checking your Telegram account and plan…</p>')
      try{plan=await status(token);if(valid())paint()}catch(e){failed(e)}finally{busy=false}
    }
    async function hosted(key){
      if(inApp()||busy||!valid()||!plan||plan.action!==key)return
      const checkout=key==='checkout'
      if(checkout?(!offer(plan)||!linked()||state!=='checkout'):!canManage(plan))return
      busy=true
      render('<p role="status">Verifying access before opening Stripe…</p>')
      try{
        const data=await request(base+key,{token,method:'POST',guard:valid,timeout:30000,
          body:checkout?{quote:plan.quote}:undefined})
        const url=new URL(data.url)
        if(data.mode!==plan.mode||url.username||url.password||url.origin!==(checkout?'https://checkout.stripe.com':'https://billing.stripe.com'))throw Error()
        if(valid()&&!inApp())location.assign(url.href)
      }catch(e){
        state='plan'
        render('<p role="alert">'+(e.status===409?'Access or pricing changed. Review the current plan.':'Stripe could not open. Check your plan before trying again.')+'</p>'+action('refresh','Review plan',true)+action('back','Close'))
      }finally{busy=false}
    }
    root.addEventListener('click',event=>{
      const key=event.target.closest('[data-plan]')?.dataset.plan
      if(!key||busy||!valid())return
      event.stopPropagation()
      if(key==='copy'&&validId(plan?.telegram_id)){
        const btn=event.target.closest('button')
        Promise.resolve().then(()=>navigator.clipboard.writeText(plan.telegram_id)).then(()=>btn.textContent='Copied',()=>btn.textContent='Select ID to copy')
        return
      }
      if(key==='members')return roster()
      if(key==='add')return reviewMember(key,root.querySelector('[data-member]').value.trim())
      if(key==='remove')return reviewMember(key,event.target.closest('button').dataset.memberId)
      if(key==='confirm'&&change)return roster(change)
      if(key==='cancel')return rosterView()
      if(key==='back')return leave()
      if(key==='rules')return back?back(true):openRules()
      if(key==='connect')return addAccount()
      if(key==='refresh')return refresh()
      if(key==='checkout'||key==='portal')return hosted(key)
      if(key==='review'||key==='overview'){
        state=key==='review'?'checkout':'plan'
        paint()
        root.querySelector('button')?.focus()
      }
    })
    void refresh()
  }
  const intents=['checkout','success','cancel','portal','plan']
  let incoming=new URLSearchParams(location.search).get('guardian')
  const saved='tali_plan_intent'
  if(intents.includes(incoming)){
    try{sessionStorage.setItem(saved,JSON.stringify([incoming,Date.now()+600000]))}catch{}
  }
  function login(available,onWelcome){
    const embedded=inApp()
    let view=incoming
    try{
      const [key,deadline]=JSON.parse(sessionStorage.getItem(saved)||'[]')
      if(intents.includes(key)&&deadline>Date.now())view=key
      sessionStorage.removeItem(saved)
    }catch{}
    if(intents.includes(incoming)){
      const url=new URL(location.href)
      url.searchParams.delete('guardian')
      history.replaceState(history.state,'',url.pathname+url.search+url.hash)
    }
    incoming=null
    if(available&&intents.includes(view)&&!embedded)present(view)
    else {
      const token=session()
      void status(token).then(p=>{
        if(!current(token)||known?.p!==p||p.source!=='community'||p.entitled!==true||
           p.lifetime_welcome!==true||p.can_manage_founders===true||!onWelcome)return
        // The welcome is informational. Neither display nor dismissal starts a subscription or watch.
        let sent=false
        onWelcome(()=>{
          if(sent||!current(token))return
          sent=true
          void request(base+'welcome/seen',{method:'POST',token,guard:()=>current(token),timeout:8000})
            .then(()=>{if(current(token)&&known?.p===p)p.lifetime_welcome=false})
            .catch(()=>{}) // Unconfirmed dismissal can be retried on the next visit.
        },canManage(p)||p.billing_unavailable===true)
      }).catch(()=>{})
    }
  }
  return {present,status,clear,login,label,mini:inApp}
}

/* Revision 2.1 replacement — authenticated read contracts only.
 * No imports from the previous visual shell. No fixture identities in this adapter.
 */
(function (global) {
  'use strict';
  const BASE='/connectors/matchtrader-api/connections';
  const number=v=>typeof v==='number'&&Number.isFinite(v)?v:typeof v==='string'&&v.trim()!==''&&/^-?\d+(?:\.\d+)?$/.test(v)&&Number.isFinite(Number(v))?Number(v):null;
  const text=(v,fallback='—')=>String(v??'').replace(/[<>&"'\\\u0000-\u001f\u007f]/g,'').trim().slice(0,180)||fallback;
  const currency=v=>typeof v==='string'&&/^[A-Z]{3}$/.test(v)?v:null;
  const age=(stamp,now)=>{const t=Date.parse(stamp);if(!Number.isFinite(t)||t>now)return 'unknown';const s=Math.floor((now-t)/1000);return s<60?s+'s ago':Math.floor(s/60)+'m ago'};
  const lastSync=stamp=>Number.isFinite(Date.parse(stamp))?'at '+new Date(stamp).toISOString().slice(0,19).replace('T',' ')+' UTC':'time unknown';
  const recent=(stamp,now,limit=60000)=>{const t=Date.parse(stamp);return Number.isFinite(t)&&t<=now&&now-t<=limit};
  const historyTTL=s=>{
    const seconds=s?.background_refresh?.history_interval_seconds;
    return Number.isSafeInteger(seconds)&&seconds>0?Math.max(90,seconds*3)*1000:60000;
  };
  const resources=(s,key,now)=>{
    const f=s?.freshness?.[key];
    // History polls more slowly than live summaries. Match the server's
    // stale threshold only for that resource, and always respect its verdict.
    const ttl=key==='closed_positions'?historyTTL(s):60000;
    return f?.status==='fresh'&&f.is_stale===false&&!f.last_error&&recent(f.last_success_at,now,ttl);
  };
  // Only messages owned by this client may reach the risk card. Never copy broker
  // text, server errors or amounts from an unconfirmed measurement.
  const drawdownIssues=new Map([
    ['not_permitted','The linked key cannot read deposit and withdrawal history.'],
    ['not_imported','Deposit and withdrawal history does not cover the full account period.'],
    ['importing','Deposit and withdrawal history is still importing.'],
    ['pending','Waiting for the first deposit and withdrawal sync.'],
    ['ledger_delayed','Waiting for deposit and withdrawal history to catch up with the balance.'],
    ['gaps','Some deposit or withdrawal history is missing.'],
    ['opening_unknown','The broker did not report the account opening date.'],
    ['opening_unidentified','The opening deposit could not be identified.'],
    ['unknown_type','An account balance entry could not be classified.'],
    ['too_many','The complete deposit and withdrawal history could not be checked.']
  ]);
  const fundingIssues=new Map([
    ['feeds','Waiting for current balance, position and history updates.'],
    ['profile','The saved program or currency does not support this opening deposit check.'],
    ['summary','Waiting for the opening date and a current account summary.'],
    ['deposit_type','The broker did not tag the first credit as a standard deposit.'],
    ['deposit_size','The first deposit differs from the saved starting balance.'],
    ['cash_entries','The ledger does not show just one opening deposit. Check for other balance entries.'],
    ['charge_record','Some commissions or swaps lack complete closed trade details.'],
    ['charge_mismatch','Commission or swap amounts differ from the charges in closed trades.'],
    ['trade_times','The first trade opening time could not be verified.'],
    ['chronology','The deposit and trade dates do not confirm funding before trading.'],
    ['trade_results','The broker has not supplied every closed trade result.'],
    ['balance','The deposit plus closed trade results does not match the broker balance.'],
    ['trades','Closed trade history is incomplete or behind the latest trade.'],
    ['ledger','Deposit history is incomplete or behind the latest trade.'],
    ['positions','Waiting for open positions to sync.'],
    ['position_time','An open position could not be dated after funding.'],
    ['position_result','An open position is missing its net result.'],
    ['equity','The account summary and open positions give different drawdown amounts.']
  ]);
  function missingRule(name,r){
    const result={name,status:'unknown',remaining:null,limit:null};
    if(!r)return result;
    const ref=r.reference;
    if(r.stale===true)result.note='Waiting for a fresh measurement.';
    else if(r.id==='daily_loss'){
      if(r.measurement_issue==='reset_missing')result.note='Confirm the daily reset time and time zone in your account rules.';
      else if(r.measurement_issue==='daily_disabled')result.note='Daily loss tracking is unavailable for this account.';
      else if(ref?.reset_conflict||ref?.reset_uncertain||r.status_label==='Check reset')result.note='Check the reset time with your firm before relying on a daily limit.';
      else if(['estimated','stale','missing'].includes(ref?.status))result.note='The opening balance or equity could not be verified at reset.';
    }else if(r.status==='unconfirmed'||r.unconfirmed_reason){
      const funding=r.measurement_issue==='opening_unidentified'&&fundingIssues.get(r.funding_issue);
      if(funding&&r.funding_issue==='cash_entries'&&Array.isArray(r.extra_entries)){
        const names=new Map([['DEPOSIT','deposit'],['WITHDRAWAL','withdrawal'],['CREDIT_IN','credit in'],['CREDIT_OUT','credit out'],
          ['COMMISSION','commission'],['SWAP','swap'],['AGENT_COMMISSION','agent commission'],['OTHER','unclassified entry']]);
        const kinds=r.extra_entries.map(k=>names.get(k)).filter(Boolean);
        if(kinds.length){result.note='Check other balance entries ('+kinds.join(', ')+').';return result}
      }
      result.note=funding||drawdownIssues.get(r.measurement_issue)||'The account history could not be verified for this drawdown.';
    }
    if(!result.note&&r.status==='pending')result.note='Waiting for the next account update.';
    return result;
  }
  function rules(s,now){
    const p=s?.guardian_progress, ready=p&&p.connection_id===s.connection.id&&p.currency===s.connection.currency&&p.server_time===s.server_time&&recent(p.server_time,now)&&Date.parse(p.daily_pnl?.day_end)>now;
    return [['daily_loss','Daily loss'],['overall_drawdown','Overall drawdown']].map(([id,name])=>{
      const rows=ready&&Array.isArray(p.rows)?p.rows.filter(x=>x?.id===id):[];
      const r=rows.length===1?rows[0]:null;
      const ref=r?.reference;
      if(id==='daily_loss'&&r?.dashboard_day){
        const expiry=Date.parse(r.expires_at);
        if(!/^\d{4}-\d\d-\d\d$/.test(r.dashboard_day)||expiry!==Date.parse(r.dashboard_day+'T20:00:00Z')||
           !(expiry>now&&expiry-now<=22*3600000)||p.features?.firm_reset!==false||p.currency!=='USD'||
           r.alert_eligible!==false||r.counted_from!=='sod_higher')return missingRule(name,null);
        const offer={...missingRule(name,null),dashboardDay:r.dashboard_day,expiry};
        if(r.measurement_issue||r.status==='pending'||r.stale===true)return {...missingRule(name,null),
          note:r.measurement_issue==='dashboard_cash'?'Check balance movements since reset.':'Waiting for updated broker data.'};
        if(!r.measurable)return {...offer,note:'Enter today’s starting equity and daily threshold from FundingPips.'};
        const status=({within:'within',near:'caution',breached:'breached',limit_reached:'reached'})[r.status];
        if(ref?.status!=='confirmed_manual'||ref.source!=='entered_threshold'||ref.kind!=='dashboard'||
           ref.reset_conflict||ref.reset_uncertain||r.equity_at!==s.summary?.fetched_at||
           r.measurable!==true||r.stale!==false||!status||number(r.remaining)===null||
           !(number(r.floor)>0&&number(r.limit)>0&&number(r.used)>=0)||number(r.used)===null)return missingRule(name,null);
        return {...offer,status,manual:true,remaining:number(r.remaining),limit:number(r.limit),floor:number(r.floor),used:number(r.used)};
      }
      if(r?.measurement_issue||r?.unconfirmed_reason||ref?.reset_uncertain||ref?.reset_conflict||
         (ref?.status!=null&&ref.status!=='verified')||
         (r?.counted_from==='sod_higher'&&ref?.status!=='verified'))
        return missingRule(name,r);
      const status=({within:'within',near:'caution',breached:'breached',limit_reached:'reached'})[r?.status];
      const remaining=number(r?.remaining),limit=number(r?.limit);
      return r?.measurable===true&&r.stale===false&&status&&remaining!==null&&limit>0?{name,status,remaining,limit}:missingRule(name,r);
    });
  }
  function trades(items,kind){
    if(!Array.isArray(items))return null;
    if(kind==='open'){
      const ids=items.map(t=>String(t?.id??'').trim());
      if(ids.some(id=>!id)||new Set(ids).size!==ids.length)return null;
    }
    // A gross profit is not interchangeable with net P&L, even for a single position.
    return items.map(t=>({symbol:text(t.symbol),side:text(kind==='pending'?t.type:t.side),lots:text(t.volume),netDecimal:kind==='closed'?String(t.net_profit):null,openTime:t.open_time,positionId:String((kind==='closed'?t.position_id:t.id)??'').trim(),...(kind==='open'?{stop:t.sl_price,mark:t.current_price}:{}),entry:text(kind==='pending'?t.activation_price:t.open_price),exit:kind==='closed'?text(t.close_price):null,
      pnl:kind==='pending'?null:number(t.net_profit),closeTime:kind==='closed'?t.close_time:null,day:kind==='closed'?text(t.close_time).slice(0,10):''}));
  }
  // The aggregate and the fills come from separate reads. Compare their
  // exact decimal values before projecting any numbers for the browser.
  function matchesLedger(trades,stats){
    if(!stats||stats.is_complete_for_requested_range===false)return false;
    const values=[stats.net_profit,...trades.map(t=>t.net_profit)];
    if(values.some(v=>number(v)===null||!/^-?\d{1,16}(?:\.\d{1,24})?$/.test(String(v))))return false;
    const units=v=>{
      const [whole,fraction='']=String(v).split('.');
      return BigInt(whole+fraction.padEnd(24,'0'));
    };
    const pnl=values.slice(1).map(units);
    return pnl.reduce((sum,x)=>sum+x,0n)===units(stats.net_profit)&&
      (stats.closed_entries===undefined||stats.closed_entries===pnl.length)&&
      (stats.winning_entries===undefined||stats.winning_entries===pnl.filter(x=>x>0n).length)&&
      (stats.losing_entries===undefined||stats.losing_entries===pnl.filter(x=>x<0n).length);
  }
  // Saved limits are only measurable when the trader also said how they are measured and when the day resets.
  function measuredRules(fr,profile){
    const d=fr?.dailyLoss,o=fr?.overall;
    const daily=!!d&&(d.base==='sod_higher'||d.base==='sod_balance'||d.base==='sod_equity'||(d.base==='starting'&&!!fr.dailyFrom))&&!!fr.dailyReset&&!!fr.dailyResetZone;
    const overall=!!o&&['static','trailing'].includes(fr.overallMode)&&(['balance','equity'].includes(fr.overallRef)||(fr.overallMode==='static'&&fr.overallRef==='lower'));
    const choice=profile.programChoice;
    const noDaily=choice?.program==='e8NoDaily'||(choice?.program==='pipEntry'&&profile.type==='evaluation');
    const referenceOnly=['e8One4','e8One6'].includes(choice?.program);
    // Keep configured terms distinct from broker measurements and alert eligibility.
    const ruleTerms={};
    const percent=x=>x?.unit==='percent'&&number(x.value)>0&&number(x.value)<=100?number(x.value)+'%':'';
    const reset=/^([01]\d|2[0-3]):[0-5]\d$/.test(fr?.dailyReset)&&typeof fr.dailyResetZone==='string'&&fr.dailyResetZone
      ?'Reset '+fr.dailyReset+' '+fr.dailyResetZone:'Reset unconfirmed';
    const bases={starting:'Starting size',sod_higher:'Higher opening balance or equity',sod_balance:'Opening balance',sod_equity:'Opening equity'};
    if(noDaily)ruleTerms['Daily loss']='No daily limit · Selected program';
    else if(percent(d))ruleTerms['Daily loss']=[percent(d),Object.hasOwn(bases,d.base)?bases[d.base]:'Basis unconfirmed',reset].join(' · ');
    const mode=referenceOnly?'Dynamic · Highest closed balance':fr?.overallMode==='static'?'Fixed · Starting size':
      fr?.overallMode==='trailing'?'Trailing · High water mark':'Method unconfirmed';
    if(percent(o))ruleTerms['Overall drawdown']=percent(o)+' · '+mode;
    return {ruleTerms,dailyConfigured:daily,setupDetail:(daily||noDaily)&&(overall||referenceOnly)?'complete':'unverified'};
  }
  // Trade history and deposits can have different start dates.
  function historyRecovery(s,p,now){
    const h=s.history,cap=s.connection.capabilities;
    const opened=Date.parse(h?.account_created_at),start=Date.parse(h?.requested_from);
    if(!Number.isFinite(opened)||opened<Date.UTC(2000,0,1)||opened>=now||
       cap?.ledgers===false||h.coverage_status==='not_permitted')return null;
    if(h.coverage_status==='in_progress')return 'pending';
    if(h.coverage_status!=='complete_for_requested_range')return null;
    const rows=Array.isArray(p.rows)?p.rows.filter(r=>r?.id==='overall_drawdown'):[];
    if(rows.length!==1)return null;
    const issue=rows[0].measurement_issue;
    if(issue==='importing')return 'pending';
    if(issue==='not_permitted'||issue==='gaps')return null;
    return issue==='not_imported'||(start>opened&&cap?.closed_positions!==false)?'available':null;
  }
  function fromApi(card,profile,s,closed,now=Date.now()){
    if(!Number.isSafeInteger(card?.id)||card.id<=0||card.account_key!=='mtapi:'+card.id) return null;
    const matched=s?.connection?.id===card.id&&s.connection.account_key===card.account_key&&s.connection.currency===card.currency;
    if(!matched)s=null;
    const cur=currency(card.currency),fresh=card.status==='active'&&s?.connection.status==='active'&&s.background_refresh?.enabled!==false&&resources(s,'summary',now)&&recent(s.summary?.fetched_at,now);
    const stage=profile?.status==='saved'?(profile.type==='master'?'Funded':profile.type==='evaluation'?'Evaluation':profile.type==='trial'?'Free trial':null):null;
    const size=profile?.status==='saved'&&profile.size?.currency===cur?number(profile.size.amount):null;
    const p=s?.guardian_progress,day=p?.daily_pnl;
    const dayEnd=fresh&&p?.connection_id===card.id&&p.currency===cur&&p.server_time===s.server_time&&recent(p.server_time,now)?Date.parse(day?.day_end):NaN;
    const validDay=dayEnd>now&&day.status==='verified';
    // Retire the snapshot at the provider's reset even if the next poll is late.
    const summaryUntil=fresh?Math.min(Date.parse(s.summary.fetched_at),Date.parse(s.freshness.summary.last_success_at))+60000:0;
    const target=validDay&&stage==='Evaluation'&&Array.isArray(p.rows)?p.rows.find(r=>r.id==='phase_target'):null;
    const phaseTarget=target?.measurable===true&&target.stale===false&&
      ['in_progress','reached','below_start'].includes(target.status)&&!target.unconfirmed_reason&&
      number(target.target)>0&&number(target.current)!==null&&number(target.remaining)!==null&&number(target.remaining)>=0?
      {amount:number(target.target),current:number(target.current),remaining:number(target.remaining),reached:target.status==='reached'}:null;
    const available=fresh&&resources(s,'closed_positions',now)&&s.history?.coverage_status==='complete_for_requested_range'&&closed?.has_more===false&&Array.isArray(closed.trades)&&closed.trades.length===s.history.closed_entry_count&&closed.trades.every(t=>typeof t?.entry_key==='string'&&t.entry_key.startsWith(card.account_key+':')&&number(t.net_profit)!==null)&&new Set(closed.trades.map(t=>t.entry_key)).size===closed.trades.length&&matchesLedger(closed.trades,s.history.period_stats);
    const measured=fresh&&stage!=='Free trial'?rules(s,now):rules(null,now);
    const checked=dayEnd>now&&profile?.status==='saved'&&stage&&stage!=='Free trial';
    if(checked&&p.features?.firm_reset===false&&profile.firmRules?.dailyLoss?.base==='sod_higher'&&measured[0].status==='unknown'&&!p.rows?.some?.(r=>r?.id==='daily_loss'&&r.dashboard_day)){
      measured[0].note=profile.firmRules.dailyReset&&profile.firmRules.dailyResetZone
        ?'Opening balance and equity tracking is off for this account. Check the daily limit with your firm.'
        :'The reset is unconfirmed and opening balance and equity tracking is off. Check the daily limit with your firm.';
    }
    const state=s?.account_alerts?.state,until=Date.parse(s?.account_alerts?.expires);
    const daily=p?.rows?.find?.(r=>r?.id==='daily_loss');
    const matches=state==='personal'?measured[0].manual===true:
      state==='verified'&&daily?.alert_eligible===true&&daily.reference?.status==='verified'&&p?.features?.firm_reset===true;
    const view=s?.risk_snapshot;
    const coherent=fresh&&cur&&view?.connection_id===card.id&&view.currency===cur&&view.server_time===s.server_time&&recent(view.server_time,now);
    const hold=coherent&&view.evaluation_hold||dayEnd>now&&p?.evaluation_hold;
    const ended=hold==='not_passed',blocked=ended||hold==='review';
    if(hold){
      const note=ended?'FundingPips marked this evaluation Not Passed. History remains available.':
        blocked?'Check the evaluation status in FundingPips. The last session may have reached a loss limit.':
        'Daily warnings paused. The weekend reset is unverified. Check FundingPips.';
      measured[0]={...missingRule('Daily loss',null),note};
      if(blocked)measured[1]={...missingRule('Overall drawdown',null),note};
    }
    const limitAlerts=Boolean(!hold&&checked&&matches&&measured[0].status!=='unknown'&&until>now&&until<=Date.parse(s.server_time)+60000);
    const clocks=!hold&&coherent&&Array.isArray(view.clocks)?view.clocks.map(c=>({label:text(c?.label),end:Date.parse(c?.at)})):null;
    const liveClock=clocks?.length&&clocks.every(c=>c.label&&c.end>now&&c.end<=now+26*3600000);
    const displayReady=checked||Boolean(dayEnd>now&&stage==='Free trial'&&view?.dynamic===true);
    const dailyUntil=liveClock?Math.min(...clocks.map(c=>c.end),view.daily_valid_until===undefined?Infinity:Date.parse(view.daily_valid_until)):0;
    const riskSnapshot=coherent?{dynamic:view.dynamic===true,reconciledStart:view.reconciled_start===true,
      multipleWindows:view.multiple_windows===true,clockUncertain:view.clock_uncertain===true,
      clocks:liveClock?clocks:[],dailyUntil,daily:displayReady&&dailyUntil>now?number(view.daily):null,
      overall:displayReady&&!blocked?number(view.overall):null}:null;
    const advisory=Boolean(checked&&stage==='Evaluation'&&state==='advisory'&&Number.isFinite(riskSnapshot?.daily)&&
      !riskSnapshot.multipleWindows&&until>now&&until<=dailyUntil&&until<=summaryUntil);
    const alertCoverage=advisory?'advisory':limitAlerts?state:state==='off'?'off':state?'waiting':null;
    return {id:card.account_key,connectionStatus:card.status,number:text(card.masked_login),name:text(card.broker_name,'Match-Trader'),firm:text(card.broker_name,'Match-Trader'),type:stage||'Unclassified',classification:stage?'Saved account profile':'Stage not confirmed',newsRule:'unknown',provider:'Match-Trader API',currency:cur,
      phaseTarget:blocked?null:phaseTarget,starting:size>0?size:null,balance:number(s?.summary?.balance),equity:number(s?.summary?.equity),net:available?number(s.history?.period_stats?.net_profit):null,today:validDay?number(day.value):null,
      ...(profile?.status==='saved'?measuredRules(profile.firmRules,profile):{setupDetail:null,dailyConfigured:false}),setupStatus:profile?.status==='saved'?'saved':profile?.status==='in_progress'?'in_progress':'none',limitAlerts,alertCoverage,freshness:card.status!=='active'?'disconnected':fresh?'fresh':'delayed',lastSync:lastSync(s?.summary?.fetched_at),age:age(s?.summary?.fetched_at||card.last_synced_at,now),
      riskSnapshot,validUntil:dayEnd>now?Math.min(summaryUntil,dayEnd,measured[0].expiry??Infinity,(advisory||limitAlerts)?until:Infinity):summaryUntil,rules:measured,historyRecovery:checked&&!hold?historyRecovery(s,p,now):null,positions:fresh&&resources(s,'positions',now)?trades(s.positions,'open'):null,pending:fresh&&resources(s,'pending_orders',now)?trades(s.pending_orders,'pending'):null,
      pendingUntil:fresh&&resources(s,'pending_orders',now)?Date.parse(s.freshness.pending_orders.last_success_at)+60000:0,
      positionsUntil:fresh&&resources(s,'positions',now)?Date.parse(s.freshness.positions.last_success_at)+60000:0,
      historyUntil:available?Date.parse(s.freshness.closed_positions.last_success_at)+historyTTL(s):0,
      closed:available?trades(closed.trades,'closed'):null};
  }
  function fromLegacy(a,report,now){
    const id=String(a.account_id??a.accountId??'');
    if(!/^[A-Za-z0-9_-]{1,64}$/.test(id)||a.is_active===false||a.deactivated===true)return null;
    if(String(report?.accountId??'')!==id)report=null;
    const f=report?.freshness,stamp=f?.last_updated||report?.last_updated;
    const live=f?.state==='live'&&Number.isFinite(f.age_seconds)&&f.age_seconds>=0&&Number.isFinite(f.ttl_seconds)&&f.age_seconds<f.ttl_seconds&&recent(stamp,now,Math.min(f.ttl_seconds*1000,120000));
    // Legacy provider has no verified currency contract. Do not combine or invent currency.
    return {id:'legacy:'+id,number:text(id),name:text(a.label||a.broker,'Legacy account'),firm:text(a.broker,'Legacy'),type:'Unclassified',classification:'Stage not confirmed',newsRule:'unknown',provider:'Legacy connection',currency:null,starting:null,
      balance:number(report?.balance),equity:number(report?.equity),net:null,today:null,limitAlerts:null,freshness:live?'fresh':'delayed',lastSync:lastSync(stamp),age:age(stamp,now),validUntil:live?Math.min(now+1000*(f.ttl_seconds-f.age_seconds),Date.parse(stamp)+120000):0,rules:rules(null,now),positions:null,pending:null,closed:null};
  }
  // Last-known amounts are permitted only within the same accepted session.
  // Never retain live rule, position, pending-order or history claims on a failed read.
  function staleAccount(a){
    return {...a,limitAlerts:a.limitAlerts==null?null:false,alertCoverage:a.alertCoverage==="off"?"off":a.alertCoverage?"waiting":null,freshness:a.freshness==='disconnected'?'disconnected':'delayed',age:a.lastSync||'time unknown',validUntil:0,
      historyRecovery:null,riskSnapshot:null,phaseTarget:null,today:null,net:null,positions:null,pending:null,closed:null,rules:rules(null,0)};
  }
  function reconcileAccounts(previous,next,apiListingAvailable){
    const byId=new Map(previous.map(a=>[a.id,a]));
    const result=next.map(a=>{
      const old=byId.get(a.id);
      if(!old||a.freshness!=='delayed'||old.currency!==a.currency||old.number!==a.number||old.provider!==a.provider)return a;
      if(a.balance!=null||a.equity!=null)return a;
      return {...a,balance:old.balance,equity:old.equity,lastSync:old.lastSync,age:old.lastSync||'time unknown'};
    });
    // A failed list is not an authoritative empty list. A successful empty list is.
    if(!apiListingAvailable)for(const old of previous)if(old.id.startsWith('mtapi:')&&!result.some(a=>a.id===old.id))result.push(staleAccount(old));
    return result;
  }
  // Follow the existing owner-scoped keyset, never join partial or mixed pages.
  // Bound work per refresh. fromApi still checks keys, counts and exact ledger totals.
  async function importedHistory(card,s,optional,allowPages){
    const n=s?.history?.closed_entry_count;
    if(s?.connection?.id!==card.id||s.connection.account_key!==card.account_key||
       s.connection.currency!==card.currency||s.history?.coverage_status!=='complete_for_requested_range'||
       !Number.isSafeInteger(n)||n<0||n>(allowPages?1000:100))return null;
    const path=BASE+'/'+card.id+'/trades?limit=100',seen=new Set(),trades=[];
    let cursor='';
    for(let i=0;i<Math.max(1,Math.ceil(n/100));i++){
      const page=await optional(path+(cursor?'&cursor='+encodeURIComponent(cursor):''));
      if(!Array.isArray(page?.trades)||page.trades.length!==Math.min(100,n-trades.length)||
         !page.trades.every(t=>typeof t?.entry_key==='string'&&t.entry_key.startsWith(card.account_key+':')))return null;
      trades.push(...page.trades);
      if(trades.length===n)return page.has_more===false?{trades,has_more:false}:null;
      cursor=page.next_cursor;
      if(page.has_more!==true||typeof cursor!=='string'||!cursor||cursor.length>2048||seen.has(cursor))return null;
      seen.add(cursor);
    }
    return null;
  }
  async function readWorkspace(request,{now=Date.now,limit=6,selected=null}={}){
    // Auth is required before any account endpoint. The caller verifies session continuity at commit.
    let me;try{me=await request('/auth/me')}catch(e){if([401,403,404].includes(e.status))throw Object.assign(Error('Session rejected'),{status:401});throw e}
    if(!me?.user||!String(me.user.telegram_user_id??me.user.telegramUserId??me.user.id??''))throw Object.assign(Error('Session not accepted'),{status:401});
    const optional=async path=>{try{return await request(path)}catch(e){if(e.status===401)throw e;return null}};
    const listing=await optional(BASE+'?view=cards'),profiles=await optional('/account-setup/profiles');
    const prefs=workspacePrefs(await optional('/account-workspace/state'));
    const cards=(Array.isArray(listing?.connections)?listing.connections:[]).map(x=>x.card).filter(c=>Number.isSafeInteger(c?.id)&&c.id>0&&c.account_key==='mtapi:'+c.id);
    const profileMap=new Map((Array.isArray(profiles?.profiles)?profiles.profiles:[]).map(p=>[p.connection_id,p.profile]));
    const legacy=(Array.isArray(me.accounts)?me.accounts:[]).filter(a=>(a.connector_type??a.connectorType)==='fundingpips_extension');
    // Never combine colliding balances or attach a different setup to a repeated key.
    const keys=[...cards.map(c=>c.account_key),...legacy.map(a=>'legacy:'+String(a.account_id??a.accountId))];
    if(new Set(keys).size!==keys.length||profileMap.size!==(Array.isArray(profiles?.profiles)?profiles.profiles.length:0))
      throw Error('Ambiguous account list');
    const news=await optional('/extension/news');
    const status=legacy.length?await optional('/extension/status'):null;
    // Load the account on screen first, then the remembered one, then other visible accounts. Archived
    // accounts still load (their risk notices stay visible) but never displace a visible one.
    const want=selected||prefs.selected,hidden=new Set(prefs.archived);
    const prioritized=[...cards].sort((a,b)=>Number(b.account_key===want)-Number(a.account_key===want)||Number(hidden.has(a.account_key))-Number(hidden.has(b.account_key)));
    const loaded=new Map();
    for(const card of prioritized.filter(c=>c.status==='active').slice(0,Math.max(1,Math.min(6,limit)))){
      const s=await optional(BASE+'/'+card.id+'/snapshot?guardian=true&tz='+encodeURIComponent(Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC'));
      const closed=await importedHistory(card,s,optional,card.account_key===(selected||cards[0]?.account_key));
      loaded.set(card.id,{s,closed});
    }
    const accounts=cards.map(c=>fromApi(c,profileMap.get(c.id),loaded.get(c.id)?.s,loaded.get(c.id)?.closed,now())).filter(Boolean);
    for(const a of legacy){const id=String(a.account_id??a.accountId);const report=Object.hasOwn(status?.accounts||{},id)?status.accounts[id]:Object.hasOwn(status?.stale_accounts||{},id)?status.stale_accounts[id]:null;const mapped=fromLegacy(a,report,now());if(mapped)accounts.push(mapped)}
    const newsReady=news?.available===true&&recent(news.fetched_at,now(),3600000)&&Array.isArray(news.events);
    const events=newsReady?news.events.slice(0,10).map(e=>({name:text(e.title),time:text(e.time_et),currency:text(e.currency),impact:text(e.impact),state:'Reported calendar event'})):[];
    // Only two explicitly empty account sources qualify for first-account setup.
    // Never infer an empty workspace from missing or filtered-out rows.
    const firstAccount=Array.isArray(me.accounts)&&!me.accounts.length&&Array.isArray(listing?.connections)&&
      !listing.connections.length&&listing.service?.accepting_connections===true&&!prefs.archived.length;
    return {accounts,prefs,firstAccount,apiListingAvailable:Array.isArray(listing?.connections),user:{name:text(me.user.first_name??me.user.firstName,'Trader'),photo:me.user.photo_url??me.user.photoUrl??''},news:{available:newsReady,events,source:text(news?.source,'Calendar'),validUntil:newsReady?Date.parse(news.fetched_at)+3600000:0},partial:!Array.isArray(listing?.connections)||cards.filter(c=>c.status==='active').length>loaded.size||[...loaded.values()].some(x=>!x.s)||!!legacy.length&&!status};
  }
  function performanceCloses(account,days,now=Date.now()){
    if(![0,7,14,30].includes(days)||!account?.currency||account.connectionStatus!=='active'||
       account.freshness!=='fresh'||!(account.validUntil>now&&account.historyUntil>now)||!Array.isArray(account.closed))return null;
    const rows=[];
    for(const t of account.closed){
      if(typeof t.closeTime!=='string'||!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z$/.test(t.closeTime))return null;
      const at=Date.parse(t.closeTime);
      if(!Number.isFinite(at)||at>now||new Date(at).toISOString().slice(0,19)!==t.closeTime.slice(0,19)||!Number.isFinite(t.pnl))return null;
      if(!days||at>=now-days*86400000)rows.push({at,pnl:t.pnl,symbol:t.symbol});
    }
    rows.sort((a,b)=>a.at-b.at);
    return {all:rows,ordered:!rows.some((r,i)=>i&&r.at===rows[i-1].at)};
  }
  function reviewCloses(account,days,now=Date.now()){
    const result=days&&performanceCloses(account,days,now);
    if(!result?.ordered)return null;
    const rows=result.all;
    return {all:rows,after:rows.filter((r,i)=>i>0&&rows[i-1].pnl<0)};
  }
  // Historical only. Count distinct, flat-to-flat intervals per instrument.
  // A split exit or any overlapping position extends an interval, never a streak.
  function guardianReplay(account,days,now=Date.now()){
    const ledger=reviewCloses(account,days,now);
    if(!ledger||!Array.isArray(account.positions)||!(account.positionsUntil>now))return null;
    const bySymbol=new Map(),identities=new Map(),alerts=[];
    for(const t of [...account.closed,...account.positions]){
      const id=t.positionId,start=Date.parse(t.openTime),end=t.closeTime===null?Infinity:Date.parse(t.closeTime);
      if(!id||!t.symbol||t.symbol==='—'||!['BUY','SELL'].includes(t.side.toUpperCase())||
        !(number(t.lots)>0)||typeof t.openTime!=='string'||!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z$/.test(t.openTime)||
        !Number.isFinite(start)||start>now||start>=end||new Date(start).toISOString().slice(0,19)!==t.openTime.slice(0,19))return null;
      if(end!==Infinity&&(!/^-?\d{1,64}(?:\.\d{1,64})?$/.test(t.netDecimal)||Number(t.netDecimal)!==t.pnl))return null;
      const previous=identities.get(id);
      if(previous&&(previous.symbol!==t.symbol||previous.start!==start||previous.side!==t.side))return null;
      identities.set(id,{symbol:t.symbol,start,side:t.side});
      if(!bySymbol.has(t.symbol))bySymbol.set(t.symbol,[]);
      bySymbol.get(t.symbol).push({start,end,side:t.side,lots:t.lots,decimal:t.netDecimal});
    }
    for(const [symbol,fills] of bySymbol){
      const intervals=[];
      for(const fill of fills.sort((a,b)=>a.start-b.start)){
        const last=intervals.at(-1);
        if(!last||fill.start>last.end)intervals.push({...fill,fills:[fill]});
        else{
          last.end=Math.max(last.end,fill.end);
          last.fills.push(fill);
        }
      }
      let streak=[],warned=false;
      for(const interval of intervals){
        if(interval.end===Infinity)break;
        // Align the original broker decimals before adding. A flat split exit
        // must never become a losing interval through binary rounding.
        const parts=interval.fills.map(f=>f.decimal.split('.'));
        const scale=Math.max(...parts.map(([,fraction=''])=>fraction.length));
        const units=parts.reduce((sum,[whole,fraction=''])=>sum+BigInt(whole+fraction.padEnd(scale,'0')),0n);
        interval.pnl=Number(String(units)+'e-'+scale);
        if(units>=0n||interval.start<now-days*86400000){streak=[];warned=false;continue}
        if(streak.length&&interval.start-streak.at(-1).end>90000){streak=[];warned=false}
        streak.push(interval);
        if(streak.length>3)streak.shift();
        if(!warned&&streak.length===3&&interval.end-streak[0].end<=600000){
          alerts.push({symbol,at:interval.end,intervals:streak.slice()});
          warned=true;
        }
      }
    }
    return alerts.sort((a,b)=>b.at-a.at);
  }
  // Archive and remembered selection, as the server reports them for the signed-in owner.
  // Unavailable is not "nothing archived": the caller keeps what it last knew.
  const ACCOUNT_KEY=/^(?:mtapi:[1-9]\d{0,17}|legacy:[A-Za-z0-9_-]{1,64})$/;
  function workspacePrefs(raw){
    if(!raw||!Array.isArray(raw.archived))return {available:false,archived:[],selected:null};
    return {available:true,archived:raw.archived.filter(k=>typeof k==='string'&&ACCOUNT_KEY.test(k)),selected:typeof raw.selected==='string'&&ACCOUNT_KEY.test(raw.selected)?raw.selected:null};
  }
  // Which account to show. An explicit, still-visible selection always stays (freshness changes never
  // move it). Otherwise the owner's remembered account, otherwise a working login before one that
  // needs reconnecting, otherwise the first visible account.
  function chooseSelection(current,remembered,visible){
    const has=id=>id&&visible.some(a=>a.id===id);
    if(has(current))return current;
    if(has(remembered))return remembered;
    const usable=a=>a.connectionStatus==='active'||(!a.connectionStatus&&a.freshness!=='disconnected');
    return (visible.find(a=>usable(a)&&a.freshness==='fresh')||visible.find(usable)||visible[0])?.id??null;
  }
  global.TaliRevisionData=Object.freeze({workspacePrefs,chooseSelection,guardianReplay,performanceCloses,reviewCloses,readWorkspace,fromApi,fromLegacy,rules,number,staleAccount,reconcileAccounts});
})(globalThis);

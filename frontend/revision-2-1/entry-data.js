/* Revision 2.1: canonical web auth and supported read-only connection contracts.
 * Never accept a fixture session or a broker credential in URL/storage.
 * The unpublished candidate must not initiate live auth/onboarding from a preview.
 */
(function(global){
  'use strict';
  const origin='https://www.talitrade.com';
  const routes=Object.freeze({'/app':'home','/app/':'home','/app/accounts':'accounts','/app/accounts/':'accounts','/app/connections':'accounts','/app/connections/':'accounts','/founder-beta':'home','/founder-beta/':'home'});
  function initialPage(path){return Object.hasOwn(routes,path)?routes[path]:null;}
  function canonical(location){return location?.origin===origin&&initialPage(location.pathname)!==null;}
  function authConfig(c,location){
    if(!canonical(location)||c?.canonicalLoginDomain!=='www.talitrade.com'||c.loginDomain!==c.canonicalLoginDomain)throw Error('Sign-in host is not approved');
    if(c.authMode==='oidc'&&c.oidcEnabled===true){
      const u=new URL(c.oidcAuthorizeUrl);
      if(u.origin!=='https://oauth.telegram.org'||u.username||u.password||u.hash||!/^\d+$/.test(String(c.oidcClientId)))throw Error('Invalid Telegram configuration');
      return {mode:'oidc',url:u.href,clientId:String(c.oidcClientId)};
    }
    if(c.authMode==='legacy_widget'&&c.hasBotToken===true&&c.botUsername===c.canonicalBotUsername&&/^[A-Za-z0-9_]{5,64}$/.test(c.botUsername))return {mode:'widget',bot:c.botUsername};
    throw Error('Telegram sign-in unavailable');
  }
  function oidcUrl(config,state,nonce){
    if(config.mode!=='oidc'||!state||!nonce)throw Error('Sign-in unavailable');
    const u=new URL(config.url);
    if(u.origin!=='https://oauth.telegram.org')throw Error('Invalid authorization origin');
    u.search=new URLSearchParams({client_id:config.clientId,response_type:'id_token',scope:'openid profile',redirect_uri:origin+'/app',state,nonce,response_mode:'fragment'}).toString();
    return u.href;
  }
  function callback(hash,expectedState,nonce){
    const p=new URLSearchParams(hash.replace(/^#/,''));
    if(!p.has('id_token')&&!p.has('error'))return null;
    if(p.has('error')||!expectedState||!nonce||p.getAll('state').length!==1||p.get('state')!==expectedState||p.getAll('id_token').length!==1||!p.get('id_token'))throw Error('Telegram sign-in did not complete');
    return {id_token:p.get('id_token'),nonce,redirect_uri:origin+'/app'};
  }
  function widgetPayload(v){
    if(!Number.isSafeInteger(v?.id)||v.id<=0||!Number.isSafeInteger(v.auth_date)||typeof v.hash!=='string'||!/^[a-f0-9]{64}$/i.test(v.hash))throw Error('Invalid Telegram sign-in response');
    const out={id:v.id,auth_date:v.auth_date,hash:v.hash};
    for(const k of ['first_name','last_name','username','photo_url'])if(typeof v[k]==='string')out[k]=v[k];
    return out;
  }
  // Telegram Mini App launch data (tgWebAppData in the fragment, or Telegram.WebApp.initData). Only the
  // server verifies it; the unsigned user id is used solely to tell whether a stored session is someone else's.
  function telegramLaunch(hash,webApp){
    const p=new URLSearchParams(String(hash||'').replace(/^#/,''));
    const sdk=typeof webApp?.initData==='string'?webApp.initData:'';
    const fromUrl=[...p.keys()].some(k=>/^tgWebApp/.test(k)),all=p.getAll('tgWebAppData');
    let initData=sdk||(all.length===1?all[0]:'');
    const hashes=(initData.match(/(^|&)hash=/g)||[]).length;
    if(all.length>1||initData.length>4096||hashes!==1||!/(^|&)hash=[0-9a-f]{64}(&|$)/.test(initData))initData='';
    return {recognized:fromUrl||!!sdk,initData};
  }
  function withoutTelegramLaunch(hash){
    const p=new URLSearchParams(String(hash||'').replace(/^#/,''));
    for(const k of [...p.keys()])if(/^tgWebApp/.test(k))p.delete(k);
    const rest=p.toString();return rest?'#'+rest:'';
  }
  function webAppFailure(status,reason){
    if(status===403)return {retry:false,text:'Automatic sign-in is unavailable for this account. Use the regular dashboard.'};
    if(reason==='launch_unusable')return {retry:false,text:'Telegram did not provide sign-in details for this launch. Close TaliTrade and open it again from the TaliTrade bot.'};
    if(!status)return {retry:true,text:'TaliTrade could not be reached. Check your connection and try again.'};
    if(status===429)return {retry:true,text:'Too many sign-in attempts. Wait a minute, then try again.'};
    if(reason==='webapp_stale'||reason==='webapp_replayed')return {retry:false,text:'This Telegram sign-in has expired. Close TaliTrade and open it again from Telegram.'};
    if(status>=500)return {retry:true,text:'Telegram sign-in is temporarily unavailable. Try again in a moment.'};
    return {retry:false,text:'Telegram could not confirm this sign-in. Close TaliTrade and open it again from Telegram.'};
  }
  function sessionToken(v){if(v?.ok!==true||typeof v.access_token!=='string'||!v.access_token.trim())throw Error('Sign-in not confirmed');return v.access_token;}
  function canConnect(service){return service?.accepting_connections===true;}
  function connectionPayload(input){const token=String(input??'').trim();if(token.length<20||token.length>4096||/\s/.test(token))throw Error('Enter a valid read-only API token');return {token};}
  function connectionResult(v){
    const c=v?.card;
    if(v?.ok!==true||!Number.isSafeInteger(c?.id)||c.id<=0||c.account_key!=='mtapi:'+c.id)throw Error('Connection outcome unconfirmed');
    return {id:c.account_key,active:c.status==='active'};
  }
  // ── Account setup (founder onboarding). Everything here is the trader's own entry; nothing is
  // inferred or defaulted from a firm. The broker supplies only identity, currency, account kind and
  // balances (shown as verified); starting size, stage, targets and limits are always asked.
  const SETUP_FIELDS=['stage','count','size','target','minimum','minimumUnit','daily','basis','fromRef','reset','zone','overall','mode','ref','firm','program','variant'];
  const SETUP_BASES={starting:'Starting balance',sod_balance:'Opening balance',sod_equity:'Opening equity',sod_higher:'Higher opening balance or equity'};
  const SETUP_MODES={static:'Fixed · starting balance',trailing:'Trailing · high water mark'};
  const SETUP_REFS={balance:'Balance',equity:'Equity',lower:'Lower of balance and equity'};
  const pctOf=m=>m&&m.unit==='percent'&&Number(m.value)>0?String(m.value):'';
  const e8Names=Object.freeze({e8One4:'One · 4% max',e8One6:'One · 6% max',e8Pro:'Pro',e8Classic:'Classic v2 · 2% daily',e8NoDaily:'Classic v2 · No daily limit'});
  const e8Choice=v=>v.firm==='e8'&&Object.hasOwn(e8Names,v.program);
  function setupValues(profile,currency,draft){
    const p=profile&&typeof profile==='object'?profile:{},e=p.evaluation||{},r=p.firmRules||{},v={};
    v.stage=p.type==='master'?'funded':p.type==='evaluation'?(e.currentPhase?String(e.currentPhase):e.phaseCount===1?'1':''):'';
    v.count=e.phaseCount?String(e.phaseCount):'';
    v.size=p.size?.currency===currency&&Number(p.size.amount)>0?String(p.size.amount):'';
    v.minimumUnit=p.master?.firmMin?.unit==='amount'?'amount':'';
    v.minimum=v.minimumUnit?String(p.master.firmMin.value):p.master?.firmMin?.base==='starting'?pctOf(p.master.firmMin):'';
    v.target=pctOf(e.phaseTarget);v.daily=pctOf(r.dailyLoss);
    v.basis=Object.hasOwn(SETUP_BASES,r.dailyLoss?.base)?r.dailyLoss.base:'';
    v.fromRef=['sod_balance','sod_equity'].includes(r.dailyFrom)?r.dailyFrom:'';
    v.reset=typeof r.dailyReset==='string'?r.dailyReset:'';v.zone=typeof r.dailyResetZone==='string'?r.dailyResetZone:'';
    v.overall=pctOf(r.overall);v.mode=Object.hasOwn(SETUP_MODES,r.overallMode)?r.overallMode:'';v.ref=Object.hasOwn(SETUP_REFS,r.overallRef)?r.overallRef:'';
    const pre=p.preset&&presetProgram(p.preset)&&p.preset.version===FIRM_PRESETS[p.preset.firm].checked?p.preset:null;
    v.firm=pre?pre.firm:'';v.program=pre?pre.program:'';v.variant=pre&&typeof pre.variant==='string'?pre.variant:'';
    if(p.status==='saved'&&p.programChoice?.firm==='pipster'&&['pip1','pip2','pipInstant','pipEntry'].includes(p.programChoice.program)){
      v.firm='pipster';v.program=p.programChoice.program;v.variant=p.programChoice.edition||'';
    }
    if(p.status==='saved'&&p.programChoice&&e8Choice(p.programChoice)){
      v.firm='e8';v.program=p.programChoice.program;v.variant='';
    }
    const typed=draft&&typeof draft==='object'?draft:p.status==='in_progress'&&p.draft&&typeof p.draft==='object'?p.draft:null;
    if(typed)for(const k of SETUP_FIELDS)if(typeof typed[k]==='string'&&typed[k].length<=64)v[k]=typed[k];
    return v;
  }
  const validZone=z=>{if(!z)return false;try{new Intl.DateTimeFormat('en',{timeZone:z});return true}catch{return false}};
  const validPct=x=>Number(x)>0&&Number(x)<=100;
  const noDaily=v=>(v.firm==='e8'&&v.program==='e8NoDaily')||v.firm==='pipster'&&v.program==='pipEntry'&&v.stage==='1'&&v.count==='1'&&['standard','addon'].includes(v.variant);
  function setupMissing(v){
    const funded=v.stage==='funded',out=[[],[]];
    if(!['1','2','3','funded'].includes(v.stage))out[0].push('stage');
    if(!funded&&!['1','2','3'].includes(v.count))out[0].push('count');
    if(!funded&&v.stage&&v.count&&Number(v.stage)>Number(v.count))out[0].push('stage');
    if(!(Number(v.size)>0&&Number(v.size)<=1e10))out[0].push('size');
    if(!funded&&!validPct(v.target))out[1].push('target');
    if(funded&&v.minimum&&(v.minimumUnit==='amount'?!(Number(v.minimum)>0&&Number(v.minimum)<=1e10):!validPct(v.minimum)))out[1].push('minimum');
    if(!noDaily(v)&&!validPct(v.daily))out[1].push('daily');
    if(!validPct(v.overall))out[1].push('overall');
    // Optional details: only an answer that is present but unusable blocks saving.
    if(v.reset&&!/^([01]\d|2[0-3]):[0-5]\d$/.test(v.reset))out[1].push('reset');
    if((v.zone||'').trim()&&!validZone(v.zone.trim()))out[1].push('zone');
    return out;
  }
  // How each limit is measured. Without these TaliTrade saves the percentages as unverified and shows
  // no room to trade and no alerts for them (the server reports them as not measurable).
  const ADVANCED=['basis','fromRef','reset','zone','mode','ref'];
  function setupUnverified(v){
    const m=[];
    if(!noDaily(v)&&(!v.basis||(v.basis==='starting'&&!v.fromRef)))m.push('basis');
    if(!noDaily(v)&&(!/^([01]\d|2[0-3]):[0-5]\d$/.test(v.reset||'')||!validZone((v.zone||'').trim())))m.push('reset');
    if(!(e8Choice(v)&&v.program.startsWith('e8One'))&&(!v.mode||!v.ref||(v.ref==='lower'&&v.mode!=='static')))m.push('drawdown');
    return m;
  }
  function setupFirstStep(v){const m=setupMissing(v);return m[0].length?0:m[1].length?1:2}
  function setupDraft(v,step){
    const draft={};for(const k of SETUP_FIELDS){const x=String(v[k]??'').trim();if(x&&x.length<=64)draft[k]=x}
    if(!Object.keys(draft).length)return null;
    return {schema_version:1,status:'in_progress',draft,done:{},resume:{flow:step===0?'basics':'firm',step:['account','limits','review'][step]||'account'}};
  }
  function setupProfile(v,currency,existing){
    const m=setupMissing(v);if(m[0].length||m[1].length)throw Error('Setup incomplete');
    const funded=v.stage==='funded',zone=v.zone.trim(),pct=(k,base)=>({unit:'percent',value:String(v[k]),base});
    const overallBase=v.mode==='static'?'starting':v.mode==='trailing'&&v.ref?(v.ref==='equity'?'high_water_equity':'high_water'):undefined;
    const keep=existing?.status==='saved'?existing:{};
    const profile={...keep,schema_version:1,status:'saved',type:funded?'master':'evaluation',size:{amount:String(v.size),currency},
      firmRules:{...(keep.firmRules||{}),dailyLoss:pct('daily',v.basis||undefined),overall:pct('overall',overallBase)},
      done:{...(keep.done||{}),basics:true,firm:true},draft:keep.draft||{}};
    if(!keep.resume)delete profile.resume;
    // Provenance only when the confirmed values are exactly the published ones; edited values are the trader's own.
    delete profile.programChoice;
    if(v.firm==='pipster'&&['pip1','pip2','pipInstant','pipEntry'].includes(v.program)){
      profile.programChoice={firm:v.firm,program:v.program,...(noDaily(v)?{edition:v.variant}:{})};
    }
    if(e8Choice(v))profile.programChoice={firm:'e8',program:v.program};
    const pre=presetMatches(v,currency);
    if(pre)profile.preset=pre;else delete profile.preset;
    // Optional details are written only when answered; a cleared answer is removed, never kept stale.
    const fr=profile.firmRules;
    for(const [k,x] of [['dailyReset',v.reset],['dailyResetZone',zone],['overallMode',v.mode],['overallRef',v.ref]])if(x)fr[k]=x;else delete fr[k];
    if(e8Choice(v)&&v.program.startsWith('e8One')){
      delete fr.overallMode;delete fr.overallRef;delete fr.overall.base;
    }
    if(!fr.dailyLoss.base)delete fr.dailyLoss.base;if(!fr.overall.base)delete fr.overall.base;
    if(v.basis==='starting'&&v.fromRef)fr.dailyFrom=v.fromRef;else delete fr.dailyFrom;
    if(noDaily(v))for(const k of ['dailyLoss','dailyFrom','dailyReset','dailyResetZone'])delete fr[k];
    if(funded&&v.minimum)profile.master={...keep.master,firmMin:v.minimumUnit==='amount'?{unit:'amount',value:String(v.minimum)}:pct('minimum','starting')};
    else if(funded&&keep.master?.firmMin&&(keep.master.firmMin.unit==='amount'||keep.master.firmMin.base==='starting')){
      profile.master={...keep.master};delete profile.master.firmMin;
    }
    if(!funded){profile.evaluation={...(keep.evaluation||{}),phaseCount:Number(v.count),currentPhase:Number(v.stage),phaseTarget:pct('target','starting')};profile.done.phase=true}
    return profile;
  }
  function setupRows(v,currency,money){
    const funded=v.stage==='funded',set=x=>x||'Not set',size=Number(v.size);
    const pct=(k,base)=>validPct(v[k])?v[k]+'%'+(base==='starting'&&size>0?' · '+money(size*Number(v[k])/100,currency):''):'Not set';
    const overallBase=v.mode==='static'?'starting':'';
    const account=[['Stage',!v.stage?'Not set':funded?'Funded':'Phase '+v.stage+(v.count?' of '+v.count:'')],['Starting balance',size>0?money(size,currency):'Not set']];
    if(!funded)account.push(['Profit target',pct('target','starting')]);
    if(funded&&v.minimum)account.push(v.minimumUnit==='amount'?['Minimum payout',money(Number(v.minimum),currency)]:['Minimum gross profit',pct('minimum','starting')]);
    const limits=[['Daily loss',pct('daily',v.basis)],['Daily basis',set(SETUP_BASES[v.basis])]];
    if(v.basis==='starting')limits.push(['Measure from',set(SETUP_BASES[v.fromRef])]);
    limits.push(['Daily reset',v.reset&&v.zone?v.reset+' · '+v.zone.trim():'Not set'],['Maximum loss',pct('overall',overallBase)],['Drawdown',v.mode?SETUP_MODES[v.mode]+(v.ref?' · '+SETUP_REFS[v.ref]:''):'Not set']);
    if(noDaily(v)){
      limits[0][1]=e8Choice(v)?'None · Classic v2':'None · Entry evaluation';
      for(const row of limits)if(['Daily basis','Daily reset'].includes(row[0]))row[1]='Not applicable';
    }
    if(v.firm==='pipster'&&['pip1','pip2','pipInstant','pipEntry'].includes(v.program)){
      account.unshift(['Program','Pipster · '+({pip1:'1-Phase',pip2:'2-Phase',pipEntry:'Entry',pipInstant:'Instant Funded'})[v.program]+(noDaily(v)&&v.variant==='addon'?' · Add-on':'')]);
    }
    if(e8Choice(v))account.unshift(['Program','E8 · '+e8Names[v.program]]);
    return {account,limits};
  }
  function verifiedFacts(card,detected){
    const d=detected&&typeof detected==='object'?detected:{},rows=[];
    const str=(x,n=80)=>typeof x==='string'&&x.trim()?x.trim().slice(0,n):null;
    rows.push(['Provider',str(d.broker)||str(card?.broker_name)||'Not reported']);
    rows.push(['Login',str(d.masked_login,32)||str(card?.masked_login,32)||'Not reported']);
    rows.push(['Currency',/^[A-Z]{3}$/.test(d.currency||'')?d.currency:/^[A-Z]{3}$/.test(card?.currency||'')?card.currency:'Not reported']);
    const kind=String(d.reported_account_type||card?.provider_account_type||'').toUpperCase();
    rows.push(['Account kind',kind==='DEMO'?'Demo':kind==='REAL'?'Real':'Not reported']);
    const bal=Number(d.balance),at=Date.parse(d.observed_at||'');
    return {rows,balance:Number.isFinite(bal)&&typeof d.balance==='string'&&d.balance.trim()!==''&&Number.isFinite(at)?{value:bal,at}:null};
  }
  // ── Published firm rules ─────────────────────────────────────────────────────────────────────
  // Only rules read on the firm's own help center, with the date they were checked. Standard and Pro
  // are separate programs. Funded (Master) limits and the exact UTC reset are
  // not stated precisely enough there, so they stay with the trader. Nothing here is inferred from
  // the broker connection, the balance or the trading history.
  const FIRM_PRESETS=Object.freeze({
    fundingpips:Object.freeze({name:'FundingPips',checked:'2026-12-19',
      programs:Object.freeze({
        '2step_standard':Object.freeze({name:'2 Step Standard',phases:2,targets:{1:'8',2:'5'},daily:['3','5'],dailyNote:'3% or 5%, chosen at checkout',basis:'sod_higher',overall:'10',mode:'static',
          sizes:[5000,10000,25000,50000,100000],source:'https://help.fundingpips.com/hc/en-us/articles/34501809112081'}),
        '2step_pro':Object.freeze({name:'2 Step Pro',phases:2,targets:{1:'6',2:'6'},daily:['3'],dailyNote:'3%',basis:'sod_higher',overall:'6',mode:'static',
          sizes:[5000,10000,25000,50000,100000,200000],source:'https://help.fundingpips.com/hc/en-us/articles/34502027344017'})
      }),
      resetNote:'The lower of balance and equity counts. FundingPips lists midnight platform time. Dashboard times differ, so we leave the reset unconfirmed.'})
  });
  // The broker's reported name and platform host are hints for a suggestion, never proof.
  function firmSuggestion(card,detected){
    const first=(...values)=>values.find(v=>typeof v==='string'&&v.trim())?.trim()||'';
    const broker=first(detected?.broker,card?.broker_name);
    const host=first(detected?.platform_host,card?.platform_host);
    // Match exact known names and legal suffixes only. A different named provider
    // must not silently inherit rules from a shared or inconsistent platform host.
    if(/^e8[ -]?markets$/i.test(broker))return {firm:'e8',source:'broker name'};
    if(/^pipster(?:\.io|,? (?:ltd|limited|corp|llc)\.?)?$/i.test(broker))return {firm:'pipster',source:'broker name'};
    if(/^funding[ -]?pips(?:,? (?:ltd|limited|corp|llc)\.?)?$/i.test(broker))
      return {firm:'fundingpips',source:'broker name'};
    if(!broker&&/^(?:[a-z0-9-]+\.)*fundingpips\.com\.?$/i.test(host))
      return {firm:'fundingpips',source:'platform domain'};
    return {firm:'',source:''};
  }
  function firmHint(card,detected){return firmSuggestion(card,detected).firm}
  function presetProgram(v){
    if(!Object.hasOwn(FIRM_PRESETS,v.firm))return null;
    const programs=FIRM_PRESETS[v.firm].programs;
    return Object.hasOwn(programs,v.program)?programs[v.program]:null;
  }
  // Fill only what the chosen program publishes for this stage. Answers it does not cover are kept.
  function applyPreset(v){
    const pr=presetProgram(v);if(!pr)return {...v};
    const out={...v,count:String(pr.phases)};
    if(v.stage==='funded'||!v.stage)return out;
    out.target=pr.targets[v.stage]||'';
    const daily=pr.daily.length===1?pr.daily[0]:pr.daily.includes(String(v.variant).replace('daily_',''))?String(v.variant).replace('daily_',''):'';
    Object.assign(out,{daily,basis:pr.basis,overall:pr.overall,mode:pr.mode,ref:'lower'});
    if(out.basis!=='starting')out.fromRef='';
    return out;
  }
  // The values the program publishes that are still unanswered by the preset (asked as quick choices).
  function presetQuestions(v){
    const pr=presetProgram(v);if(!pr)return [];
    const q=[];if(!v.stage)q.push('stage');if(!(Number(v.size)>0))q.push('size');
    if(v.stage&&v.stage!=='funded'&&pr.daily.length>1&&!pr.daily.includes(String(v.variant).replace('daily_','')))q.push('variant');
    return q;
  }
  function presetMatches(v,currency='USD'){
    const pr=presetProgram(v);
    if(!pr||currency!=='USD'||!pr.sizes.includes(Number(v.size))||!['1','2'].includes(v.stage))return null;
    if(pr.daily.length>1?!pr.daily.some(n=>v.variant==='daily_'+n):!!v.variant)return null;
    const want=applyPreset(v);
    if(!['count','target','daily','basis','overall','mode','ref'].every(k=>String(v[k])===String(want[k])))return null;
    return {firm:v.firm,program:v.program,version:FIRM_PRESETS[v.firm].checked,...(pr.daily.length>1?{variant:'daily_'+v.daily}:{})};
  }
  const setup=Object.freeze({noDaily,advanced:ADVANCED,unverified:setupUnverified,presets:FIRM_PRESETS,firmHint,firmSuggestion,applyPreset,presetQuestions,presetMatches,presetProgram,fields:SETUP_FIELDS,bases:SETUP_BASES,modes:SETUP_MODES,refs:SETUP_REFS,values:setupValues,missing:setupMissing,firstStep:setupFirstStep,draft:setupDraft,profile:setupProfile,rows:setupRows,verified:verifiedFacts});
  global.TaliRevisionEntry=Object.freeze({canonical,initialPage,authConfig,oidcUrl,callback,widgetPayload,sessionToken,telegramLaunch,withoutTelegramLaunch,webAppFailure,canConnect,connectionPayload,connectionResult,setup});
})(globalThis);

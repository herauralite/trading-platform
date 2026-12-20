/* Revision 2.1 Review: server-confirmed state and existing gated write contracts only.
   No mascot, XP controls, synthetic completion or alternate UI renderer. */
(function(global){
  'use strict';
  const steps=['prepare','plan','learn','reflect'];
  const kinds=['prepare','plan','reflect'];
  const dayTypes={trading:'trading',observation:'observation',rest:'rest','no-trade':'no_trade'};
  const answers={Yes:'yes',Partly:'partly',No:'no','Not applicable':'not_applicable'};
  function valid(state){return state?.enabled===true&&/^\d{4}-\d{2}-\d{2}$/.test(state.date)&&state.activities&&typeof state.activities==='object';}
  function project(state){
    if(!valid(state))return {prepare:null,plan:null,learn:null,reflect:null};
    const a=state.prepare?.data,p=state.plan?.data,r=state.reflect?.data;
    return {
      prepare:a?{emotion:a.emotion?String(a.emotion).replace(/^./,c=>c.toUpperCase()):'',intention:a.intention??''}:null,
      plan:p?{dayType:p.day_type==='no_trade'?'no-trade':p.day_type,risk:p.risk_per_trade_pct??'',maxTrades:p.max_trades??'',dailyStop:p.daily_stop_value??'',dailyUnit:p.daily_stop_unit??'percent',notes:p.notes??'',accountRef:state.plan.account_ref??p.account_ref??'',session:p.session??'',instruments:p.instruments??'',setups:p.setups??'',stopConditions:p.stop_conditions??''}:null,
      reflect:r?{followed:Object.keys(answers).find(k=>answers[k]===r.followed_plan)??'',lesson:r.lesson??'',boundaries:Object.keys(answers).find(k=>answers[k]===r.respected_boundaries)??'',impulsive:r.impulsive??'',feeling:r.feeling??'',wentWell:r.went_well??'',improve:r.improve??''}:null,
      learn:state.activities.learn?{recorded:true}:null
    };
  }
  function previous(state){
    if(!valid(state))return null;
    const p=state.previous_day;
    const d=new Date(state.date+'T00:00:00Z');if(!Number.isFinite(d.getTime()))return null;
    d.setUTCDate(d.getUTCDate()-1);
    return p?.date===d.toISOString().slice(0,10)&&p.reflect_open_until===state.date&&steps.some(k=>!!p.activities?.[k])?{...p,enabled:true}:null;
  }
  function target(state,kind,date){
    if(!valid(state))return null;
    if(kind==='late-reflect'){const p=previous(state);return p?.date===date?p:null;}
    return steps.includes(kind)&&state.date===date?state:null;
  }
  function completion(state){return valid(state)?steps.filter(k=>!!state.activities[k]).length:0;}
  function payload(kind,values,state,requestId){
    if(!valid(state)||!kinds.includes(kind)||!requestId)throw Error('Routine is unavailable');
    // Preserve supported fields from the current revision that this compact form does not edit.
    const previous=state[kind]?.data||{};
    const out={...previous,date:state.date,request_id:requestId,expected_revision:state[kind]?.revision??0};
    const put=(key,value)=>{delete out[key];if(value!==null&&value!==undefined&&String(value).trim()!=='')out[key]=value};
    const num=(key,value,min,max,integer=false)=>{
      delete out[key];if(value==null||String(value).trim()==='')return;
      const n=Number(value);if(!Number.isFinite(n)||n<min||n>max||(integer&&!Number.isInteger(n)))throw Error('Check '+key.replaceAll('_',' '));
      out[key]=n;
    };
    if(kind==='prepare'){
      if(Object.hasOwn(values,'emotion'))put('emotion',String(values.emotion||'').toLowerCase());put('intention',values.intention);
    }else if(kind==='plan'){
      if(!Object.hasOwn(dayTypes,values.dayType))throw Error('Choose a day type');
      out.day_type=dayTypes[values.dayType];if(Object.hasOwn(values,'notes'))put('notes',values.notes);
      // The backend stores account_ref beside data, not inside it.
      if(Object.hasOwn(state.plan||{},'account_ref'))put('account_ref',state.plan.account_ref);
      for(const [field,key] of [['accountRef','account_ref'],['session','session'],['instruments','instruments'],['setups','setups'],['stopConditions','stop_conditions']])if(Object.hasOwn(values,field))put(key,values[field]);
      if(['rest','no_trade'].includes(out.day_type)){
        for(const k of ['risk_per_trade_pct','max_trades','daily_stop_value','daily_stop_unit','account_ref','session','instruments','setups','stop_conditions'])delete out[k];
      }else{
        if(Object.hasOwn(values,'risk'))num('risk_per_trade_pct',values.risk,0.000001,100);num('max_trades',values.maxTrades,0,100,true);
        if(Object.hasOwn(values,'dailyStop')){
        num('daily_stop_value',values.dailyStop,0.000001,values.dailyUnit==='percent'?100:1000000000);
        delete out.daily_stop_unit;
        if(out.daily_stop_value!=null){if(!['percent','amount'].includes(values.dailyUnit))throw Error('Choose a stop unit');out.daily_stop_unit=values.dailyUnit}}
      }
    }else{
      put('followed_plan',answers[values.followed]);put('lesson',values.lesson);
      if(Object.hasOwn(values,'boundaries'))put('respected_boundaries',answers[values.boundaries]);
      for(const [field,key] of [['impulsive','impulsive'],['feeling','feeling'],['wentWell','went_well'],['improve','improve']])if(Object.hasOwn(values,field))put(key,values[field]);
      if(!out.followed_plan&&!String(out.lesson||'').trim()&&!out.respected_boundaries&&!out.impulsive&&!out.feeling&&!out.went_well&&!out.improve)throw Error('Record an answer or lesson');
    }
    return out;
  }
  function lesson(state,response){
    const q=response?.quizzes?.daily;
    if(!valid(state)||q?.period!==state.date||!Number.isSafeInteger(response.revision)||!Array.isArray(q.item)||typeof q.item[0]!=='string'||typeof q.item[1]!=='string'||!Array.isArray(q.item[2])||q.item[2].length!==3||!q.item[2].every(x=>typeof x==='string'))return null;
    return {period:q.period,id:q.item[0],prompt:q.item[1],choices:q.item[2],revision:response.revision,result:q.result?{correct:q.result.correct,why:typeof q.result.why==='string'?q.result.why:'',completed:true}:null};
  }
  function quizPayload(q,answer,state){
    if(!valid(state)||!q||q.result||state.activities.learn||q.period!==state.date||!['0','1','2'].includes(String(answer)))throw Error('Lesson is unavailable or already answered');
    return {kind:'daily',value:String(answer),revision:q.revision,question:q.id,period:q.period};
  }
  global.TaliRevisionReview=Object.freeze({valid,project,previous,target,completion,payload,lesson,quizPayload});
})(globalThis);

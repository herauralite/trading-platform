/* Additive studio adapter: existing modal, navigation and TRIS learning logic remain intact. */
let tvMode='account',tvDays=30,tvIds=['cumulative-pnl'],tvPrompt='',tvParams={},tvLast=[],tvScope=null;
const tvE=TRISVisualEngine.escape;
const tvHypo=new Set(['risk-calculator','position-size','rr-calculator','scenario','sensitivity']);
let tvRead=null;
function tvContext(){
 if(!tvRead&&tvMode==='catalog')return TRISVisualEngine.catalogContext(tvDays);
 if(tvRead)return tvRead(tvDays);
 const a=current();
 return TRISVisualEngine.selectedContext(a,{days:tvDays,paused,routine:[{label:'Today',value:completed()}],signal:personal?signalFor(a):null});
}
function tvOptions(){
 const categories=[...new Set(Object.values(TRISVisualEngine.registry).map(c=>c.category))];
 return '<option value="">Choose a visual…</option>'+categories.map(cat=>'<optgroup label="'+tvE(cat)+'">'+Object.values(TRISVisualEngine.registry).filter(c=>c.category===cat).map(c=>'<option value="'+c.id+'">'+tvE(c.title)+'</option>').join('')+'</optgroup>').join('');
}
function tvOpen(read=null){
 tvRead=read;
 tvMode='account';tvDays=30;tvPrompt='';tvIds=['cumulative-pnl'];tvParams={};tvLast=[];tvScope=current()?.id;
 openDialog('IntelliTrade','<div id="tv-studio"><div class="tv-intro"><div><span class="eyebrow blue">TRIS · Visual engine</span><h2>Explore your trading data</h2><p class="small muted">Ask a question or choose a visual. This offline preview selects charts using local rules—not a live AI service.</p></div>'+pill('Offline sample','blue')+'</div>'+
 '<div class="tv-mode" role="group" aria-label="Visualization data source">'+btn('Selected account','data-act="tvMode:account" aria-pressed="true"','chosen')+btn('Illustrative catalog','data-act="tvMode:catalog" aria-pressed="false"')+'</div>'+
 '<p id="tv-source" class="tv-source small muted"></p>'+
 '<div class="tv-query"><label for="tv-question" class="small muted">Ask about performance, risk or habits</label><div class="tv-queryrow"><input id="tv-question" maxlength="240" placeholder="Why am I losing money?" autocomplete="off">'+action('Ask IntelliTrade','tvAsk','primary')+'</div></div>'+
 '<div class="tv-suggestions" aria-label="Suggested questions">'+[['Performance','performance'],['Win rate','win rate'],['Risk limits','risk limits'],['After a loss','after a loss'],['Compare weeks','compare last week'],['Loss simulator','simulate consecutive losses']].map(([label,q],i)=>btn(label,'data-act="tvPrompt:'+i+'"')).join('')+'</div>'+
 '<div class="tv-selects"><label class="small muted">Visual library · 64 components<select id="tv-component" aria-label="Visual component">'+tvOptions()+'</select></label><label class="small muted">Range<select id="tv-range" aria-label="Date range"><option value="7">7 days</option><option value="14">14 days</option><option value="30" selected>30 days</option></select></label></div>'+
 '<div id="tv-params"></div><div class="tv-between tv-resulthead"><h3>Visual response</h3>'+btn('Export CSV','data-act="tvExport" id="tv-export"','link')+'</div><p id="tv-summary" class="small muted" role="status" aria-live="polite"></p><div id="tv-results"></div><p id="tv-feedback" role="status" class="small muted"></p></div>');
 if(read){
   $('#tv-studio .tv-intro p').textContent='Imported closes · UTC · Read only';
   $('#tv-studio .tv-intro .pill')?.remove();
   $('#tv-studio .tv-mode').style.display='none';
 }
 tvRefresh(true);
}
const tvPrompts=['Show my performance','Show win rate','Show my risk limits','What happens after a loss?','Compare last week','Simulate consecutive losses'];
function tvSetPrompt(q){tvPrompt=String(q??'').slice(0,240);$('#tv-question').value=tvPrompt;tvIds=TRISVisualEngine.route(tvPrompt);if(/\b(?:last week|this week|weeks?|7 days?)\b/i.test(tvPrompt)){tvDays=7;$('#tv-range').value='7'}else if(/\b14 days?\b/i.test(tvPrompt)){tvDays=14;$('#tv-range').value='14'}else if(/\b(?:30 days?|last month)\b/i.test(tvPrompt)){tvDays=30;$('#tv-range').value='30'}tvParams={};$('#tv-component').value='';tvRefresh(true)}
function tvParamUI(c){
 const slider=(key,label,v,min,max,step)=>'<label class="tv-range-label"><span class="tv-between"><span>'+tvE(label)+'</span><b data-tv-output="'+key+'">'+tvE(v)+'</b></span><input type="range" aria-label="'+tvE(label)+'" data-tv-param="'+key+'" min="'+min+'" max="'+max+'" step="'+step+'" value="'+v+'"></label>';
 let out='';
 if(tvIds.some(id=>tvHypo.has(id))){
  out+='<div class="tv-parameters"><p class="small muted">Hypothetical assumptions · no trading or order execution</p>';
  out+=slider('starting','Starting amount ($)',tvParams.starting??10000,1000,100000,1000)+slider('loss','Assumed loss ($)',tvParams.loss??100,10,1000,10);
  if(tvIds.includes('scenario')||tvIds.includes('sensitivity'))out+=slider('count','Consecutive losses',tvParams.count??5,1,20,1);
  if(tvIds.includes('position-size'))out+=slider('stop','Assumed loss per unit ($)',tvParams.stop??10,1,100,1);
  if(tvIds.includes('rr-calculator'))out+=slider('reward','Assumed gain ($)',tvParams.reward??200,0,2000,10);
  out+='</div>';
 }
 if(tvIds.includes('replay')&&c.count)out+='<div class="tv-parameters">'+slider('step','Closed entries replayed',tvParams.step??Math.min(10,c.count),1,c.count,1)+'</div>';
 if(tvIds.includes('walkthrough'))out+='<div class="tv-parameters">'+slider('stage','Walkthrough step',tvParams.stage??1,1,4,1)+'</div>';
 return out;
}
function tvRefresh(rebuild=false){
 if(!$('#tv-studio'))return;
 if(tvScope!==current()?.id){tvLast=[];closeDialog();return}
 let c;
 try{c=tvContext()}catch{
   tvLast=[];$('#tv-results').replaceChildren();$('#tv-params').replaceChildren();
   $('#tv-export').disabled=true;$('#tv-source').textContent='Data unavailable';
   $('#tv-summary').textContent='Refresh your account or choose a shorter verified range.';return
 }
 $('#tv-source').textContent=c.label+' · '+c.status+' · '+tvDays+' days · '+(c.currency??'Currency unknown')+' · '+(tvMode==='account'?'selected snapshot':'fictional fixture');
 $('#tv-studio [data-act="tvMode:account"]').setAttribute('aria-pressed',String(tvMode==='account'));$('#tv-studio [data-act="tvMode:catalog"]').setAttribute('aria-pressed',String(tvMode==='catalog'));
 for(const b of document.querySelectorAll('#tv-studio .tv-mode button'))b.classList.toggle('chosen',b.getAttribute('aria-pressed')==='true');
 if(rebuild)$('#tv-params').innerHTML=tvParamUI(c);
 $('#tv-feedback').textContent='';
 tvLast=tvIds.map(id=>TRISVisualEngine.render(id,c,tvParams));
 const ready=tvLast.filter(v=>v.status==='ready');
 $('#tv-summary').textContent=tvLast.length?(ready.length+' of '+tvLast.length+' visuals available · '+(tvMode==='account'?(c.verified?'imported closes':'sample account evidence'):'illustrative catalog')+'. No investment recommendation.'):'No matching supported question. Choose a visual from the library or try a suggested question.';
 $('#tv-export').disabled=!ready.length;
 $('#tv-results').innerHTML=tvLast.map(v=>'<article class="tv-card" data-tv-id="'+tvE(v.id??'unknown')+'"><div class="tv-between"><h3>'+tvE(v.title??'Unavailable')+'</h3><span class="small muted">'+(v.status==='ready'?tvE(v.category):'Unavailable')+'</span></div>'+
 (v.status==='ready'?(v.summary?'<p class="tv-takeaway">'+tvE(v.summary)+'</p>':'')+v.html+(v.ownTable?'':'<details class="tv-data"><summary>View data</summary>'+TRISVisualEngine.table(v.headers,v.data)+'</details>')+tvInspect(v)+tvDrill(v,c):'<p class="tv-unavailable">'+tvE(v.reason)+'</p>')+'</article>').join('')||'<div class="tv-card"><p class="muted">Choose a component or ask about the current account.</p></div>';
}
function tvCSV(){
 if(!$('#tv-studio'))return;
 tvRefresh();
 const usable=tvLast.filter(v=>v.status==='ready'); if(!usable.length)return;
 const c=tvContext();if(tvScope!==current()?.id||usable.some(v=>v.scope!==c.scope))return;
 const csvCell=x=>{let v=String(x??'');if(/^[\s]*[=+\-@\t\r]/.test(v))v="'"+v;return '"'+v.replace(/"/g,'""')+'"'};
 const csv=usable.flatMap(v=>[['Visual',v.title],['Source',c.label],['Data status',c.status],['Mode',c.mode],['Range days',c.days],['As of',new Date(c.asOf).toISOString()],['Unit/currency',c.currency??'Unknown'],v.headers,...v.data,[]]).map(r=>r.map(csvCell).join(',')).join('\r\n');
 const a=document.createElement('a'),u=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));a.href=u;a.download=c.verified?'TaliTrade-account-visuals.csv':'TaliTrade-illustrative-visuals.csv';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),1000);$('#tv-feedback').textContent='Local CSV prepared. No data was sent.';
}
document.addEventListener('change',e=>{
 if(!$('#tv-studio'))return;
 if(e.target.id==='tv-component'){const id=e.target.value;if(!Object.hasOwn(TRISVisualEngine.registry,id))return;tvIds=[id];tvPrompt='';$('#tv-question').value='';tvParams={};tvRefresh(true)}
 if(e.target.id==='tv-range'){tvDays=Number(e.target.value);tvParams={};tvRefresh(true)}
});
document.addEventListener('input',e=>{const k=e.target.dataset?.tvParam;if(k&&$('#tv-studio')){tvParams[k]=Number(e.target.value);const out=$('[data-tv-output="'+k+'"]');if(out)out.textContent=e.target.value;tvRefresh()}});
document.addEventListener('keydown',e=>{if(e.target.id==='tv-question'&&e.key==='Enter'){e.preventDefault();tvSetPrompt(e.target.value)}});

// Keyboard/touch equivalent to hovering chart values. Only inspect rendered rows.
function tvInspect(v){
 if(v.data.length<2||!v.html.includes('<svg'))return '';
 return '<label class="tv-range-label">Inspect data point<input type="range" data-inspect="'+tvE(v.id)+'" min="1" max="'+v.data.length+'" value="1"><output>'+tvE(tvPoint(v,0))+'</output></label>';
}
function tvPoint(v,i){return v.headers.map((h,j)=>h+' · '+v.data[i][j]).join(' / ')}
document.addEventListener('input',e=>{
 const id=e.target.dataset?.inspect;
 if(!id)return;
 const v=tvLast.find(item=>item.id===id);
 if(v)e.target.nextElementSibling.textContent=tvPoint(v,Number(e.target.value)-1);
});
setInterval(()=>{
 if(!$('#tv-studio')){tvRead=null;tvLast=[];return}
 if(tvScope!==current()?.id){tvLast=[];closeDialog();return}
 if(tvRead){
   try{tvRead(tvDays)}catch{tvRefresh()}
 }
},1000);

// Host entry point for the gated integration. Never fall back to a sample
// after a failed authenticated read. Only the host supplies session state.
async function openTRISAccount({request,epoch,workspace}){
 const selected=()=>current()?.id;
 const reader=createTRISReader({request,epoch,selected,workspace});
 const scope=selected(), revision=entryEpoch;
 const get=await reader.load();
 if(scope!==selected()||revision!==entryEpoch){reader.invalidate();return}
 tvOpen(get);
 return ()=>{reader.invalidate();if(tvRead===get)closeDialog()};
}

function tvDrill(v,c){
 if(!['horizontal-bar','comparison-table'].includes(v.id))return '';
 return c.groups.map(g=>'<details class="tv-data"><summary>'+tvE(g.label)+' · '+g.count+' closes</summary>'+
  TRISVisualEngine.table(['Days ago','Time','Side','Realized USD'],g.items.map(t=>[t.age,t.time,t.side,t.pnl.toFixed(2)]))+'</details>').join('');
}

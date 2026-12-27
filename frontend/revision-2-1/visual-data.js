/* Account visualizations derived from the approved performance, comparison and
 * distribution renderers in 92a1e89:docs/previews/tris-visual-engine/visual-engine.js.
 * No catalog, transport, example fallback, saved selection or credential access. */
(function(global){
  'use strict';
  const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

const number=new Intl.NumberFormat('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
const amount=n=>number.format(n/100);
const blue='#7fceff',red='#ff8e91',green='#5bdcb5',muted='#9db6cf';
const cash=(n,c='USD',sign=true)=> (sign&&n>0?'+':'')+new Intl.NumberFormat('en-US',{currency:c,style:'currency',minimumFractionDigits:2,maximumFractionDigits:2}).format(n/100).replace('-','−');
const when=s=>new Date(s).toLocaleDateString('en-US',{timeZone:'UTC',month:'short',day:'numeric',...(s.length>10?{hour:'2-digit',minute:'2-digit',hour12:false}:{})});
const ink=n=>n>0?green:n<0?red:muted;
const glyph=(path)=>`<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="${path}"/></svg>`;
const symbols={trend:'M2 18l6-8 5 4 8-10M16 4h5v5',daily:'M4 13v6M10 5v14M16 10v9M22 3v16',assets:'M3 5h12M3 12h18M3 19h8',outcomes:'M10 3a9 9 0 1 0 11 11H10ZM14 2v8h8a9 9 0 0 0-8-8Z'};
const memory=new Map(),seenPlots=new Set();let hovering=null;
function series(points,trend,scope,unit,rows,days,account){
 const byDate=new Map();
 for(const r of rows){
  const iso=new Date(r.at).toISOString(),stamp=points[0].label.length>10?iso:iso.slice(0,10);
  const batch=byDate.get(stamp)||[];batch.push(r.symbol);byDate.set(stamp,batch);
 }
 const data=points.map((p,i)=>{
   const fills=byDate.get(p.label)||[],names=[...new Set(fills)];
   return {v:p.value,t:p.label,d:trend?p.value-(points[i-1]?.value||0):p.value,c:fills.length,s:names.slice(0,2).join(' · ')+(names.length>2?` +${names.length-2}`:'')};
 });
 const word=trend?(points[0].label.length>10?'Cumulative P&L · By close':'Cumulative P&L'):'Daily P&L';
 return `<section class="trace" data-trend="${trend}" data-unit="${unit}" data-tag="${account}-${scope}-${days}-${trend}" data-list="${esc(JSON.stringify(data))}">
 <div class="traceTitle"><span>${word} · ${unit}</span><small><span class="mouseCopy">Hover to inspect · Click to pin</span><span class="touchCopy">Drag to inspect</span></small></div>
 <div class="tracePad" role="slider" tabindex="0" aria-label="Inspect ${word}" aria-valuemin="1" aria-valuemax="${data.length}" aria-valuenow="${data.length}"><div class="plotBase"></div>
 <div class="traceHair"><i></i></div><div class="traceOrb"></div><div class="traceTag"></div></div>
 <div class="traceRead"><button type="button" data-hop="-1" aria-label="Previous point">${glyph('M15 6l-6 6 6 6')}</button>
 <div class="readDate"><b></b><small></small></div><div class="readDelta"><small></small><b></b></div>
 ${trend?'<div class="readNet"><small>Running P&L</small><b></b></div>':''}
 <button type="button" data-hop="1" aria-label="Next point">${glyph('M9 6l6 6-6 6')}</button></div></section>`
}
function plot(root){
 const pad=root.querySelector('.tracePad'),base=pad.querySelector('.plotBase'),trend=root.dataset.trend==='true',list=JSON.parse(root.dataset.list),unit=root.dataset.unit,tag=root.dataset.tag;
 const n=list.length,tail=n-1,vals=list.map(p=>p.v);
 let w,h,L,R,T,B,x,y,zero,idx=tail,drag=false,started=null,prevWidth=0,anchored=null;
 const prev=memory.get(tag),resume=list.findIndex(p=>p.t===prev);
 if(resume>=0)idx=anchored=resume;else if(hovering?.tag===tag&&hovering.until>Date.now())idx=Math.min(hovering.i,tail);
 const q=s=>root.querySelector(s);
 function paint(){
   if(!root.isConnected)return;
   w=pad.clientWidth;h=pad.clientHeight;
   if(!w||!h||prevWidth===w)return;
   prevWidth=w;
   const small=w<520;
   L=small?45:62;R=w-(small?14:22);T=31;B=h-35;
   const low=Math.min(0,...vals),high=Math.max(0,...vals),raw=Math.max(1,(high-low)/(small?3.8:5.3)),power=10**Math.floor(Math.log10(raw));
   const step=Math.max(1,Math.ceil(([1,1.5,2,2.5,3,4,5,6,8,10].find(f=>f*power>=raw)||10)*power));
   const min=low===high?-1:Math.floor(low/step)*step,max=low===high?1:Math.ceil(high/step)*step;
   y=v=>T+(max-v)/(max-min)*(B-T);zero=y(0);
   const dx=Math.max(1,R-L)/(trend?Math.max(1,tail):n);
   x=i=>L+dx*(trend?i:i+.5);
   const id='chart'+tag.replace(/[^a-z0-9]/gi,'');
   const axisMoney=new Intl.NumberFormat('en-US',{notation:'compact',maximumFractionDigits:step<100?2:1});
   let grid='', marks='';
   for(let v=min;v<=max;v+=step){
    const tick=y(v);
    grid+=`<text x="${L-11}" y="${tick+4}" text-anchor="end">${axisMoney.format(v/100).replace('-','−')}</text><path d="M${L} ${tick}H${R}" stroke="${v===0?'#66819d':'#385069'}" stroke-opacity="${v===0?.84:.52}" ${v===0?'':'stroke-dasharray="2 5"'}/>`;
   }
   const num=Math.min(n,Math.max(2,Math.min(8,Math.floor((R-L)/(small?78:105))+1)));
   const ticks=Array.from({length:num},(_,i)=>Math.round(i*tail/Math.max(1,num-1)));
   for(const i of ticks){
     let stamp=list[i].t.length>10&&list[0].t.slice(0,10)===list[tail].t.slice(0,10)?list[i].t.slice(11,16):when(list[i].t.slice(0,10));
     const X=x(i);
     grid+=`<text x="${Math.max(L+3,Math.min(w-25,X))}" y="${h-8}" text-anchor="middle">${esc(stamp)}</text>`;
   }
   const gradients=`<defs>
    <linearGradient id="${id}stroke"><stop stop-color="#659dff"/><stop offset=".48" stop-color="#76d5ff"/><stop offset="1" stop-color="#9ae7ff"/></linearGradient>
    <linearGradient id="${id}shade" x2="0" y2="1"><stop stop-color="#47b8ff" stop-opacity=".35"/><stop offset=".6" stop-color="#358cff" stop-opacity=".12"/><stop offset="1" stop-color="#3176d0" stop-opacity=".008"/></linearGradient>
    <linearGradient id="${id}gain" x2="0" y2="1"><stop stop-color="#70e8c4"/><stop offset="1" stop-color="#269b89" stop-opacity=".62"/></linearGradient>
    <linearGradient id="${id}loss" x2="0" y2="1"><stop stop-color="#c65973" stop-opacity=".65"/><stop offset="1" stop-color="#ff9c91"/></linearGradient>
    <clipPath id="${id}cut"><rect class="traceClip" width="${w}" height="${h}"/></clipPath></defs>`;
   if(trend){
     // Monotone interpolation keeps the path inside each pair of measured values.
     const d=vals.map((v,i)=>i?y(v)-y(vals[i-1]):0);
     const slope=vals.map((v,i)=>i===0?d[1]:i===tail?d[i]:d[i]*d[i+1]<=0?0:2*d[i]*d[i+1]/(d[i]+d[i+1]));
     let path=`M${x(0)} ${y(vals[0])}`;
     for(let i=1;i<n;i++)path+=` C${x(i-1)+dx/3} ${y(vals[i-1])+slope[i-1]/3} ${x(i)-dx/3} ${y(vals[i])-slope[i]/3} ${x(i)} ${y(vals[i])}`;
     marks=`<path d="${path} L${R} ${zero} H${L}Z" fill="url(#${id}shade)"/><path d="${path}" stroke="#5ebdff" opacity=".24" stroke-width="2.1"/><g clip-path="url(#${id}cut)"><path d="${path}" stroke="#4aabff" stroke-width="9" opacity=".064"/><path d="${path}" stroke="url(#${id}stroke)" stroke-width="${small?2.4:3}" stroke-linecap="round"/></g>`;
     if(n<10)marks+=vals.map((v,i)=>`<circle cx="${x(i)}" cy="${y(v)}" r="2.6" fill="#a5e6ff"/>`).join('');
   }else{
     const width=Math.min(54,Math.max(1,dx*.65));
     marks=vals.map((v,i)=>{
      const height=Math.max(2,Math.abs(zero-y(v))),Y=v===0?zero-1:v<0?zero:zero-height;
      return `<rect data-column="${i}" x="${x(i)-width/2}" y="${Y}" width="${width}" height="${height}" rx="${Math.min(5,width/3,height/3)}" fill="${v===0?muted:'url(#'+id+(v>0?'gain':'loss')+')'}"/>`
     }).join('');
   }
   base.innerHTML=`<svg preserveAspectRatio="none" viewBox="0 0 ${w} ${h}" aria-hidden="true">${gradients}${grid}<g class="traceInk">${marks}</g></svg>`;
   point(idx,true);
   if(!seenPlots.has(tag)){seenPlots.add(tag);base.classList.add('firstDraw')}
 }
 function point(i,force=false){
   if(!prevWidth||!pad.clientWidth)return;
   i=Math.min(tail,Math.max(0,i));if(i===idx&&!force)return;idx=i;
   const p=list[i],X=x(i),Y=y(p.v),date=when(p.t),value=cash(p.v,unit);
   const col=trend?'#9ae4ff':ink(p.v);
   pad.style.setProperty('--px',X+'px');pad.style.setProperty('--py',Y+'px');pad.style.setProperty('--point',col);
   pad.classList.toggle('fixed',anchored!==null);
   const clip=q('.traceClip');if(clip)clip.setAttribute('width',X+1);
   q('.traceHair').style.height=(B-12)+'px';
   const label=q('.traceTag');label.textContent=value;
   const tw=label.offsetWidth;
   label.style.left=Math.max(0,Math.min(w-tw,X-tw/2))+'px';
   const risesLeft=i>0&&y(vals[i-1])<Y-12,risesRight=i<tail&&y(vals[i+1])<Y-12;
   const down=(trend&&(risesLeft||risesRight))||(!trend&&p.v<0);
   const above=down&&Y+48>B;
   label.style.top=(above?0:down?Y+13:Math.max(0,Y-45))+'px';
   const old=q('[data-column].current');if(old)old.classList.remove('current');
   q('[data-column="'+i+'"]')?.classList.add('current');
   q('.readDate b').textContent=date;
   q('.readDate small').textContent=p.s+(p.c>1?' · '+p.c+' fills':'');
   q('.readDelta small').textContent=trend?(p.t.length>10?'Change':'Day P&L'):'Day P&L';
   q('.readDelta b').textContent=cash(p.d,unit);q('.readDelta b').style.color=ink(p.d);
   if(trend)q('.readNet b').textContent=value;
   q('[data-hop="-1"]').disabled=i===0;q('[data-hop="1"]').disabled=i===tail;
   pad.setAttribute('aria-valuenow',i+1);pad.setAttribute('aria-valuetext',`${date} UTC, ${p.s}, ${value}, change ${cash(p.d,unit)}`);
   q('.traceTitle small').innerHTML=anchored===null?'<span class="mouseCopy">Hover to inspect · Click to pin</span><span class="touchCopy">Drag to inspect</span>':'<button type="button" data-reset-point>Back to latest ↗</button>';
 }
 function pin(i){
  i=Math.max(0,Math.min(tail,i));hovering=null;anchored=i;memory.set(tag,list[i].t);point(i,true)
 }
 function reset(){hovering=null;anchored=null;memory.delete(tag);point(tail,true)}
 function locate(e){
  const pos=(e.clientX-pad.getBoundingClientRect().left-L)/(R-L);
  return Math.max(0,Math.min(tail,trend?Math.round(pos*tail):Math.floor(pos*n)));
 }
 pad.onpointerdown=e=>{if(!e.isPrimary||e.button!==0||!prevWidth)return;drag=true;started=locate(e);pad.setPointerCapture(e.pointerId);point(started)};
 pad.onpointermove=e=>{if(!prevWidth||!e.isPrimary)return;if(drag||(e.pointerType==='mouse'&&anchored===null)){const i=locate(e);hovering={i,tag,until:Date.now()+12000};point(i)}};
 pad.onpointerleave=()=>{hovering=null;if(!drag&&anchored===null)point(tail)};
 pad.onpointerup=e=>{if(!drag||!e.isPrimary)return;drag=false;const i=locate(e);if(anchored===i&&started===i)reset();else pin(i)};
 pad.onpointercancel=pad.onlostpointercapture=()=>{if(drag){drag=false;point(anchored??tail,true)}};
 pad.onkeydown=e=>{
  const targets={ArrowRight:idx+1,ArrowUp:idx+1,ArrowLeft:idx-1,ArrowDown:idx-1,Home:0,End:tail,PageUp:idx+5,PageDown:idx-5};
  if(e.key==='Escape'){reset();return}
  if(Object.hasOwn(targets,e.key)){e.preventDefault();pin(targets[e.key])}
 };

 root.onclick=e=>{
   const b=e.target.closest('button');if(!b)return;
   if(b.hasAttribute('data-hop'))pin(idx+Number(b.dataset.hop));
   if(b.hasAttribute('data-reset-point')){reset();pad.focus({preventScroll:true})}
 };
 paint();
 if(typeof ResizeObserver!=='undefined'){const watcher=new ResizeObserver(paint);watcher.observe(pad);root.stopPlot=()=>watcher.disconnect()}
}


function bars(points,rows,unit,tag){
 const top=points.slice(0,6),scale=Math.max(1,...top.map(p=>Math.abs(p.value)));
 const chosen=Math.max(0,top.findIndex(p=>p.label===memory.get(tag)));
 return `<div class="breakdown ranked" data-tag="${tag}"><div class="rankList">${top.map((p,i)=>{
  return `<button type="button" data-segment="${i}" data-name="${esc(p.label)}" aria-pressed="${i===chosen}" style="--hue:${ink(p.value)}">
  <span class="ticker">${esc(p.label)}</span><span class="diverge"><i style="transform-origin:${p.value<0?'right':'left'};--delay:${i*55}ms;width:${Math.abs(p.value)*50/scale}%;${p.value<0?'right':'left'}:50%"></i></span><b>${cash(p.value,unit)}</b></button>`}).join('')}</div>
 ${top.map((p,i)=>{
  const subset=rows.filter(r=>r.symbol===p.label).sort((a,b)=>a.at-b.at),wins=subset.filter(r=>r.pnl>0).length;
  const best=Math.max(...subset.map(r=>Math.round(r.pnl*100))),worst=Math.min(...subset.map(r=>Math.round(r.pnl*100)));
  return `<div class="rankMeta" data-extra="${i}" ${i===chosen?'':'hidden'}><span><small>Instrument</small><b>${esc(p.label)}</b></span><span><small>Positive closes</small><b>${wins} of ${subset.length}</b></span><span><small>Best close</small><b style="color:${ink(best)}">${cash(best,unit)}</b></span><span><small>Worst close</small><b style="color:${ink(worst)}">${cash(worst,unit)}</b></span></div>`}).join('')}</div>`
}
function donut(points,rows,unit,tag){
 const total=rows.length,chosen=Math.max(0,points.findIndex(p=>p.label===memory.get(tag))),colors=[green,red,muted];
 const pct=p=>(100*p.value/total).toFixed(1)+'%';
 let offset=0;
 const arcs=points.map((p,i)=>{
  const len=100*p.value/total,gap=len===100?0:Math.min(len*.12,1.7),off=offset+gap/2;offset+=len;
  return len?`<circle pathLength="100" fill="none" cx="114" cy="114" r="89" stroke="${colors[i]}" stroke-dasharray="${len-gap} ${100-len+gap}" stroke-dashoffset="${-off}" data-arc="${i}" class="${i===chosen?'on':''}"></circle>`:''
 }).join('');
 return `<div class="breakdown splitRing" data-tag="${tag}"><div class="wheel"><svg viewBox="0 0 228 228" aria-hidden="true"><circle cx="114" cy="114" r="111" stroke="#344b60" stroke-width="1" stroke-dasharray="1 6"/><circle cx="114" cy="114" r="89" stroke="#223649" stroke-width="17"/>${arcs}</svg>
 ${points.map((p,i)=>`<div data-extra="${i}" ${i===chosen?'':'hidden'}><b>${pct(p)}</b><span>${p.label} · ${p.value}/${total}</span></div>`).join('')}</div>
 <div class="wheelChoices">${points.map((p,i)=>{
 const net=rows.reduce((sum,r)=>sum+(Math.sign(r.pnl)===[1,-1,0][i]?Math.round(r.pnl*100):0),0);
 return `<button type="button" data-segment="${i}" data-name="${esc(p.label)}" style="--hue:${colors[i]}" aria-pressed="${i===chosen}"><i></i><span>${p.label}<small>${p.value} ${p.value===1?'close':'closes'} · ${pct(p)}</small></span><b>${cash(net,unit)}</b></button>`}).join('')}</div></div>`
}
function breakdown(root){
 root.onclick=e=>{
 const target=e.target.closest('[data-segment],[data-arc]');if(!target)return;
 const i=target.dataset.segment??target.dataset.arc;
 root.querySelectorAll('[data-segment]').forEach(b=>{const active=b.dataset.segment===i;b.setAttribute('aria-pressed',active);if(active)memory.set(root.dataset.tag,b.dataset.name)});
 root.querySelectorAll('[data-extra]').forEach(el=>el.hidden=el.dataset.extra!==i);
 root.querySelectorAll('[data-arc]').forEach(el=>el.classList.toggle('on',el.dataset.arc===i));
 }
 root.querySelectorAll('.rankList button').forEach(b=>{
   b.onpointerenter=e=>{if(e.pointerType==='mouse')root.onclick(e)};
   b.onfocus=e=>root.onclick(e);
 });
}
let previous=[];
function mount(){
 previous.forEach(el=>el.stopPlot?.());
 previous=[...document.querySelectorAll('.tv-account .trace')];
 previous.forEach(plot);
 document.querySelectorAll('.tv-account .breakdown').forEach(breakdown)
}

  const choicesByAccount=new Map();
  const types=['trend','daily','assets','outcomes'];
  function select(account,scope,chart){
    if(types.includes(chart)&&account?.id)choicesByAccount.set(scope+':'+account.id,chart);
  }
  function route(question){
    const q=String(question).toLowerCase();
    if(/\b(asset|instrument|symbol|pair|market)s?\b/.test(q))return 'assets';
    if(/\b(win|loss|lose|outcome|winner|loser|wins|losses|outcomes|winrate)\b/.test(q))return 'outcomes';
    if(/\b(daily|day|days|weekday|date)\b/.test(q))return 'daily';
    if(/\b(cumulative|performance|trend|profit|realized|p&l|pnl)\b/.test(q))return 'trend';
    return null;
  }
  global.document?.addEventListener('change',event=>{
    const field=event.target,root=field.closest?.('.tv-account');
    if(root&&field.matches('.tv-choice input'))select({id:root.dataset.account},root.dataset.scope,field.value);
  });
  function render(account,scope='home',days=30,chart=null,now=Date.now()){
    if(!['home','review'].includes(scope)||![0,7,14,30].includes(days)||!/^mtapi:[1-9]\d*$/.test(account?.id)||!(/^[A-Z]{3}$/.test(account.currency)))return '';
    const rows=global.TaliRevisionData?.performanceCloses?.(account,days,now)?.all;
    if(!rows?.length||rows.length>1000)return '';
    const daily=new Map(),assets=new Map(),outcomes=[{label:'Wins',value:0,color:green},{label:'Losses',value:0,color:red},{label:'Flat',value:0,color:muted}];
    let gross=0;
    for(const {symbol,at,pnl} of rows){
      const cents=Math.round(pnl*100);
      if(!Number.isFinite(at)||Math.abs(at)>8640000000000000||!Number.isSafeInteger(cents)||cents/100!==pnl||typeof symbol!=='string'||!symbol.trim()||symbol==='—')return '';
      gross+=Math.abs(cents);
      if(!Number.isSafeInteger(gross))return '';
      const date=new Date(at).toISOString().slice(0,10);
      daily.set(date,(daily.get(date)||0)+cents);
      assets.set(symbol,(assets.get(symbol)||0)+cents);
      outcomes[cents>0?0:cents<0?1:2].value++;
    }
    const values=m=>[...m].map(([label,value])=>({label,value}));
    const dates=values(daily).sort((a,b)=>a.label.localeCompare(b.label));
    const grouped=values(assets).sort((a,b)=>Math.abs(b.value)-Math.abs(a.value));
    let running=0;
    const times=new Map();
    for(const row of rows){
      const t=new Date(row.at).toISOString();
      times.set(t,(times.get(t)||0)+Math.round(row.pnl*100));
    }
    // Collapse only simultaneous fills. Daily stays grouped by UTC day.
    const closes=times.size>dates.length?values(times).sort((a,b)=>a.label.localeCompare(b.label)):dates;
    const totals=closes.map(p=>({label:p.label,value:running+=p.value}));
    const views={
      trend:['Trend','Cumulative realized P&L',totals,()=>series(totals,true,scope,account.currency,rows,days,account.id)],
      daily:['Daily','Realized P&L by day',dates,()=>series(dates,false,scope,account.currency,rows,days,account.id)],
      assets:['Assets','Realized P&L by asset'+(grouped.length>6?' · 6 largest moves':''),grouped,()=>bars(grouped,rows,account.currency,account.id+scope+days+'assets')],
      outcomes:['Outcomes','Closed entries',outcomes,()=>donut(outcomes,rows,account.currency,account.id+scope+days+'ring')]
    };
    const preferred=types.includes(chart)?chart:choicesByAccount.get(scope+':'+account.id);
    const selected=preferred==='trend'&&totals.length===1?'daily':preferred||(scope==='review'?'outcomes':totals.length>1?'trend':'daily');
    const choices=[],panels=[];
    for(const [key,[name,title,data,draw]] of Object.entries(views)){
      if(key==='trend'&&totals.length===1)continue;
      choices.push('<label><input type="radio" name="tv-'+scope+'" value="'+key+'"'+(key===selected?' checked':'')+'><span>'+glyph(symbols[key])+name+'</span></label>');
      const count=key==='outcomes';
      const unit=count?'Count':account.currency;
      const table=data.map(p=>'<tr><th scope="row">'+esc(p.label)+'</th><td class="num">'+(count?p.value:amount(p.value))+'</td></tr>').join('');
      panels.push('<div class="tv-panel tv-'+key+'">'+(key==='assets'||count?'<p class="small muted">'+title+' · '+(count?'Net by outcome':unit)+'</p>':'')+draw()+
        (scope==='home'?'':'<details><summary>View figures</summary><div class="tv-rows"><table><caption>'+title+' · '+unit+'</caption><tbody>'+table+'</tbody></table></div></details>')+'</div>');
    }
    return '<div class="tv-account" data-account="'+esc(account.id)+'" data-scope="'+scope+'"><div class="tv-choice" role="radiogroup" aria-label="Chart view">'+choices.join('')+'</div>'+panels.join('')+
      (scope==='home'?'':'<p class="small muted">'+rows.length+' loaded closes · '+(days?days+'D':'All loaded')+' · Active days in UTC</p>')+'</div>';
  }

function filtered(account,data){
 if(!data.length)return '';
 const unit=account.currency,tag=esc(account.id);
 const rows=data.map(t=>({at:Date.parse(t.closeTime),symbol:t.symbol,pnl:t.pnl})).sort((a,b)=>a.at-b.at);
 if(rows.some(r=>!Number.isFinite(r.at)||!Number.isFinite(r.pnl)))return '<p class="span12 muted">Waiting for complete close data.</p>';
 const totals=new Map(),assets=new Map();
 let running=0;
 for(const row of rows){
   const delta=Math.round(row.pnl*100);
   running+=delta;
   totals.set(new Date(row.at).toISOString(),running);
   assets.set(row.symbol,(assets.get(row.symbol)||0)+delta);
 }
 const points=Array.from(totals,([label,value])=>({label,value}));
 const grouped=Array.from(assets,([label,value])=>({label,value})).sort((a,b)=>Math.abs(b.value)-Math.abs(a.value));
 const wrap=(span,title,content)=>`<section class="card span${span}"><h2>${title}</h2><div class="tv-account" data-scope="filtered" data-account="${tag}">${content}</div></section>`;
 return wrap(7,'Cumulative realized P&L',`<p class="small muted">From zero · ${rows.length} filtered closes · UTC</p>`+
  (points.length>1?series(points,true,'filtered',unit,rows,0,tag):`<h2 style="color:${ink(running)}">${cash(running,unit)}</h2><p>${esc(points[0].label.slice(0,16).replace('T',' '))} UTC · One close time</p>`))+
  wrap(5,'Realized P&L by asset',`<p class="small muted">${grouped.length>6?'Top six · ':''}${esc(unit)} · Select a symbol for details</p>`+bars(grouped,rows,unit,tag+'-filtered'));
}

  global.TaliRevisionVisual=Object.freeze({render,route,select,mount,filtered});
})(globalThis);

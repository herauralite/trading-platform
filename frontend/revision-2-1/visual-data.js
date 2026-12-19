/* Account visualizations derived from the approved performance, comparison and
 * distribution renderers in 92a1e89:docs/previews/tris-visual-engine/visual-engine.js.
 * No catalog, transport, example fallback, saved selection or credential access. */
(function(global){
  'use strict';
  const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const blue='var(--action)',green='var(--green)',red='var(--red)',muted='var(--muted)';
  const tone=n=>n<0?red:n>0?green:muted;
  const number=new Intl.NumberFormat('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
  const amount=n=>number.format(n/100);
  const compact=new Intl.NumberFormat('en-US',{notation:'compact',maximumFractionDigits:1});
  const txt=(x,y,s,align='middle',size=11)=>'<text x="'+x+'" y="'+y+'" text-anchor="'+align+'" font-size="'+size+'" fill="'+muted+'">'+esc(s)+'</text>';
  const line=(x1,y1,x2,y2,col='var(--line)')=>'<line x1="'+x1+'" y1="'+y1+'" x2="'+x2+'" y2="'+y2+'" stroke="'+col+'"/>';
  const svg=(title,body,h=170)=>'<svg class="tv-plot" viewBox="0 0 360 '+h+'" role="img" aria-label="'+esc(title)+'">'+body+'</svg>';
  const hint=p=>'<title>'+esc(p.label+' · '+amount(p.value))+'</title>';
  const day=p=>p.label.length>10?p.label.slice(11,16):p.label.slice(5).replace('-','/');
  function series(points,trend,scope){
    const lo=Math.min(0,...points.map(p=>p.value)),hi=Math.max(0,...points.map(p=>p.value));
    const y=v=>hi===lo?75:12+126*(hi-v)/(hi-lo);
    const dx=298/points.length,x=i=>trend&&points.length>1?58+290*i/(points.length-1):54+dx*(i+.5);
    let body=[...new Set([hi,0,lo])].map(n=>line(54,y(n),352,y(n),n===0?muted:'var(--line)')+txt(50,y(n)+4,compact.format(n/100),'end',10)).join('');
    if(trend){
      const d=points.map((p,i)=>(i?'L':'M')+x(i)+' '+y(p.value)).join(' ');
      const fade='netFade-'+scope;
      body+='<defs><linearGradient id="'+fade+'" x1="0" y1="0" x2="0" y2="1"><stop stop-color="'+blue+'" stop-opacity=".32"/><stop offset="1" stop-color="'+blue+'" stop-opacity=".025"/></linearGradient></defs>'+
        '<path d="'+d+' L'+x(points.length-1)+' '+y(0)+' L'+x(0)+' '+y(0)+' Z" fill="url(#'+fade+')"/>'+
        '<path d="'+d+'" fill="none" stroke="'+blue+'" stroke-linejoin="round" stroke-linecap="round" stroke-width="2.2" vector-effect="non-scaling-stroke"/>';
    }
    points.forEach((p,i)=>{
      const w=Math.min(50,dx*.74);
      if(trend||!p.value)body+='<circle data-day="'+i+'" cx="'+x(i)+'" cy="'+y(p.value)+'" r="'+(points.length<24||i===points.length-1?3:1.2)+'" fill="'+(trend?blue:muted)+'">'+hint(p)+'</circle>';
      else body+='<rect x="'+(x(i)-w/2)+'" y="'+Math.min(y(0),y(p.value))+'" width="'+w+'" height="'+Math.abs(y(0)-y(p.value))+'" rx="2" fill="'+tone(p.value)+'">'+hint(p)+'</rect>';
    });
    const ids=[...new Set([0,Math.floor((points.length-1)/2),points.length-1])];
    body+=ids.map(i=>txt(Math.max(73,Math.min(331,x(i))),158,day(points[i]))).join('');
    return svg(trend?'Cumulative realized net in UTC':'Daily realized net by active UTC day',body);
  }
  function bars(points){
    const visible=points.slice(0,6),h=visible.length*27+14,m=Math.max(1,...visible.map(p=>Math.abs(p.value)));
    let body=line(178,4,178,h-6);
    visible.forEach((p,i)=>{
      const y=i*27+9,w=78*Math.abs(p.value)/m;
      body+='<g>'+hint(p)+txt(5,y+12,p.label.length>11?p.label.slice(0,10)+'…':p.label,'start')+
        '<rect x="'+(p.value<0?178-w:178)+'" y="'+(y+1)+'" width="'+w+'" height="14" rx="3" fill="'+tone(p.value)+'"/>'+
        txt(355,y+12,Math.abs(p.value)>99999999?compact.format(p.value/100):amount(p.value),'end')+'</g>';
    });
    return svg('Net realized by instrument',body,h);
  }
  function donut(points,total){
    const full=2*Math.PI*43;
    let offset=0,body='';
    points.forEach((p,i)=>{
      const length=full*p.value/total;
      if(length)body+='<circle cx="104" cy="75" r="43" fill="none" stroke="'+p.color+'" stroke-width="18" stroke-dasharray="'+length+' '+full+'" stroke-dashoffset="'+(-offset)+'" transform="rotate(-90 104 75)"><title>'+p.label+' · '+p.value+'</title></circle>';
      offset+=length;
      body+='<circle cx="199" cy="'+(45+30*i)+'" r="4" fill="'+p.color+'"/>'+txt(212,49+30*i,p.label,'start',13)+txt(306,49+30*i,p.value,'end',13);
    });
    return svg('Closed entries by outcome',body+txt(104,74,total,'middle',19)+txt(104,90,'closes'),150);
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
  global.document?.addEventListener('input',event=>{
    if(!event.target.matches?.('.tv-account .historySlider'))return;
    const panel=event.target.closest('.tv-panel');
    const dot=panel.querySelectorAll('[data-day]')[event.target.valueAsNumber];
    if(!dot)return;
    panel.querySelector('[data-picked]')?.removeAttribute('data-picked');
    dot.setAttribute('data-picked','');
    panel.querySelector('output').textContent=dot.textContent;
    event.target.setAttribute('aria-valuetext',dot.textContent);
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
    if(dates.length===1)for(const row of rows){
      const t=new Date(row.at).toISOString();
      times.set(t,(times.get(t)||0)+Math.round(row.pnl*100));
    }
    const totals=(dates.length===1?values(times):dates).map(p=>({label:p.label,value:running+=p.value}));
    const views={
      trend:['Trend','Cumulative realized P&L',totals,()=>series(totals,true,scope)],
      daily:['Daily','Realized P&L by day',dates,()=>series(dates,false)],
      assets:['Assets','Realized P&L by asset'+(grouped.length>6?' · 6 largest moves':''),grouped,()=>bars(grouped)],
      outcomes:['Outcomes','Closed entries',outcomes,()=>donut(outcomes,rows.length)]
    };
    const preferred=types.includes(chart)?chart:choicesByAccount.get(scope+':'+account.id);
    const selected=preferred==='trend'&&totals.length===1?'daily':preferred||(scope==='review'?'outcomes':totals.length>1?'trend':'daily');
    const choices=[],panels=[];
    for(const [key,[name,title,data,draw]] of Object.entries(views)){
      if(key==='trend'&&totals.length===1)continue;
      choices.push('<label><input type="radio" name="tv-'+scope+'" value="'+key+'"'+(key===selected?' checked':'')+'><span>'+name+'</span></label>');
      const count=key==='outcomes';
      const unit=count?'Count':account.currency;
      const table=data.map(p=>'<tr><th scope="row">'+esc(p.label)+'</th><td class="num">'+(count?p.value:amount(p.value))+'</td></tr>').join('');
      const last=data.at(-1);
      const slider=key==='trend'?'<input class="historySlider" type="range" min="0" max="'+(data.length-1)+'" value="'+(data.length-1)+'" aria-label="Inspect cumulative realized P&L" aria-valuetext="'+last.label+' · '+amount(last.value)+'"><output aria-live="polite">'+last.label+' · '+amount(last.value)+'</output>':'';
      panels.push('<div class="tv-panel tv-'+key+'"><p class="small muted">'+title+' · '+unit+'</p>'+draw()+slider+
        '<details><summary>View figures</summary><div class="tv-rows"><table><caption>'+title+' · '+unit+'</caption><tbody>'+table+'</tbody></table></div></details></div>');
    }
    return '<div class="tv-account" data-account="'+esc(account.id)+'" data-scope="'+scope+'"><div class="tv-choice" role="radiogroup" aria-label="Chart view">'+choices.join('')+'</div>'+panels.join('')+
      '<p class="small muted">'+rows.length+' loaded closes · '+(days?days+'D':'All loaded')+' · Active days in UTC</p></div>';
  }
  global.TaliRevisionVisual=Object.freeze({render,route,select});
})(globalThis);

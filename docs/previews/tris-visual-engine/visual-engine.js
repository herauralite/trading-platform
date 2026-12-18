/* TRIS Visual Engine v1 — offline preview, no network, credentials, AI provider,
   order execution or persistent storage. Approved renderer registry only. */
const TRISVisualEngine=(()=>{
'use strict';
const version='tris-visual-preview/1';
const E=s=>String(s??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
const finite=Number.isFinite, sum=x=>x.reduce((s,n)=>s+n,0), avg=x=>x.length?sum(x)/x.length:null;
const clamp=(n,a,b)=>Math.max(a,Math.min(b,n)), round=n=>Math.round(n*100)/100;
const fmt=n=>finite(n)?new Intl.NumberFormat('en-US',{maximumFractionDigits:2}).format(n):'—';
const money=n=>finite(n)?(n<0?'−$':'$')+fmt(Math.abs(n)):'—';
const percent=n=>finite(n)?fmt(n)+'%':'—';
const C={blue:'var(--action)',green:'var(--green)',red:'var(--red)',gold:'var(--gold)',purple:'var(--purple)',muted:'var(--muted)',line:'var(--line)',track:'var(--track)'};
const palette=[C.blue,C.green,C.purple,C.gold,C.red];
const tone=n=>n<0?C.red:n>0?C.green:C.muted;
const str=x=>typeof x==='string'&&x.length>0&&x.length<=100;
const hhmm=s=>typeof s==='string'&&/^(?:[01]?\d|2[0-3]):[0-5]\d$/.test(s)?Number(s.split(':')[0])*60+Number(s.split(':')[1]):null;
const group=(rows,key)=>{let m=new Map();for(const r of rows){let k=key(r);if(!m.has(k))m.set(k,[]);m.get(k).push(r)}return [...m].map(([label,items])=>({label,items,value:round(sum(items.map(r=>r.pnl))),count:items.length,wins:items.filter(r=>r.pnl>0).length,losses:items.filter(r=>r.pnl<0).length,flat:items.filter(r=>r.pnl===0).length}))};
const quant=(a,p)=>{let x=[...a].sort((a,b)=>a-b);let i=(x.length-1)*p;return x.length?x[Math.floor(i)]+(x[Math.ceil(i)]-x[Math.floor(i)])*(i-Math.floor(i)):null};
const point=(label,value,extra={})=>({label:String(label),value,...extra});
const rowsFrom=(a,days,offset=0)=>{
 if(!Array.isArray(a?.closed))return null;
 const ids=new Set();
 const all=[];
 for(const r of a.closed){
   if(!r||!str(r.symbol)||!str(r.side)||!finite(r.pnl)||!Number.isInteger(r.age)||r.age<0||r.age>10000||!Number.isSafeInteger(r.key)||ids.has(r.key)||hhmm(r.time)===null||hhmm(r.time)<0||hhmm(r.time)>=1440)return null;
   ids.add(r.key);
   all.push({key:r.key,symbol:r.symbol,side:r.side,pnl:round(r.pnl),age:r.age,time:r.time,opened:r.opened,position:r.position,lots:finite(Number(r.lots))&&Number(r.lots)>0?Number(r.lots):null});
 }
 return all.filter(r=>r.age>=offset&&r.age<offset+days).sort((a,b)=>b.age-a.age||hhmm(a.time)-hhmm(b.time)||a.key-b.key);
};
const dateLabel=(age,date)=>{const x=new Date(date);x.setUTCDate(x.getUTCDate()-age);return x.toLocaleDateString('en-US',{month:'short',day:'numeric',timeZone:'UTC'})};
function selectedContext(a,{days=30,paused=false,now=Date.now(),routine=null,signal=null}={}){
 days=[7,14,30].includes(days)?days:30;
 const scope='account:'+String(a?.id??'none')+':'+String(a?.scenarioID??'base');
 const label='Sample '+String(a?.number??'—');
 const fresh=str(a?.id)&&a.currency==='USD'&&!paused&&a.freshness==='fresh',archive=!!a?.passed,partial=a?.scenarioID===4;
 const rows=rowsFrom(a,days),previous=rowsFrom(a,days,days);
 const history=!!rows&&!partial&&fresh;
 const recent=history?rows:[],date=Number.isFinite(a?.last)?a.last:now;
 const daily=Array.from({length:days},(_,i)=>{const age=days-i-1,rs=recent.filter(r=>r.age===age);return {label:dateLabel(age,date),age,value:round(sum(rs.map(r=>r.pnl))),count:rs.length,wins:rs.filter(r=>r.pnl>0).length,losses:rs.filter(r=>r.pnl<0).length,flat:rs.filter(r=>r.pnl===0).length}});
 let running=0;
 const cumulative=daily.map(d=>point(d.label,running=round(running+d.value)));
 const rules=fresh&&!archive&&!a.missing&&!a.basis&&Array.isArray(a.rules)?a.rules.filter(r=>r&&['within','caution','breached'].includes(r.status)&&str(r.name)&&finite(r.limit)&&r.limit>0&&finite(r.remaining)).map(r=>({...r,used:round((r.limit-r.remaining)/r.limit*100)})):[];
 const positions=fresh&&!archive&&Array.isArray(a.positions)?a.positions.filter(p=>str(p.symbol)&&finite(p.pnl)).map(p=>({symbol:p.symbol,pnl:p.pnl,lots:Number(p.lots)})):[];
 const observations=fresh&&!archive&&Array.isArray(a.samples)?a.samples.filter(s=>finite(s.t)&&finite(s.eq)&&finite(s.v)).map(s=>({label:new Date(s.t).toLocaleTimeString('en-US',{hour:'numeric',minute:'2-digit'}),equity:s.eq,open:s.v})):[];
 const groups=group(recent,r=>r.symbol),count=recent.length,net=round(sum(recent.map(r=>r.pnl))),wins=recent.filter(r=>r.pnl>0).length,losses=recent.filter(r=>r.pnl<0).length;
 const reportStatus=partial?'History incomplete':!rows?'Invalid history':archive?'Archived snapshot':!fresh?'Data paused or unavailable':count?'Sample snapshot':'No closes in range';
 const durations=recent.every(r=>finite(hhmm(r.opened))&&hhmm(r.opened)<=hhmm(r.time))?recent.map(r=>point(r.symbol,hhmm(r.time)-hhmm(r.opened))):[];
 // Decisions, initial risk, equity loss rules and payout eligibility require separate verified inputs.
 // The existing TRIS signal is accepted only for the selected replay/scope, never inferred from closed P&L.
 return {version,mode:'account',scope,label,asOf:date,days,currency:a?.currency==='USD'?'USD':null,fresh,archive,history,status:reportStatus,
   reason:!history?reportStatus+'; aggregate visualizations are withheld.':null,rows:recent,previous:history?previous??[]:[],daily,cumulative,groups,count,net,wins,losses,flat:count-wins-losses,
   rules,positions,observations,balance:fresh&&finite(a.balance)?a.balance:null,equity:fresh&&finite(a.equity)?a.equity:null,starting:fresh&&finite(a.starting)&&a.starting>0?a.starting:null,
   target:fresh&&!archive&&a.phase&&finite(a.target)&&!a.missing&&!a.basis?a.target:null,durations,signal:fresh?signal:null, routine:fresh&&Array.isArray(routine)?routine:[],
   // No historical complete equity path, original risk, live OHLC, firm payout rules or cohorts in account fixtures.
   candles:[],equityHistory:[],funnel:[],cohorts:[],payout:null,riskExamples:[],sim:false};
}
function catalogContext(days=30){
 const symbols=['XAUUSD','EURUSD','NAS100','US30'];
 const r=[120,-65,45,88,-120,95,160,-40,26,-80,175,60,-90,130,70,-30,105,-50,52,25,-82,110,40,-35];
 const closed=r.map((pnl,i)=>({key:i,symbol:symbols[i%4],side:i%3?'Buy':'Sell',pnl,age:Math.floor((23-i)/3),time:(10+i%3)+':'+String(24+i%20).padStart(2,'0'),opened:(10+i%3)+':05',position:'D'+i,lots:.1+i%3*.1}));
 const a={id:'catalog',number:'catalog',currency:'USD',freshness:'fresh',last:Date.UTC(2026,11,17,20),closed,starting:10000,balance:10000+sum(r),equity:10000+sum(r)+20,phase:1,target:8,rules:[{name:'Daily loss',limit:500,remaining:140,status:'caution'},{name:'Overall drawdown',limit:1000,remaining:750,status:'within'}],positions:[{symbol:'XAUUSD',lots:.1,pnl:45},{symbol:'EURUSD',lots:.2,pnl:-25}],samples:[]};
 const c=selectedContext(a,{days,now:a.last,routine:Array.from({length:14},(_,i)=>({label:'Day '+(i+1),value:i%5===0?0:i%3===0?2:4}))});
 const prices=[100,103,102,106,104,108,110,107,111,109,113,115];
 return {...c,mode:'catalog',scope:'catalog',label:'Illustrative catalog',status:'Synthetic example only',sim:true,
  candles:prices.slice(1).map((close,i)=>({label:'Bar '+(i+1),open:prices[i],close,high:Math.max(prices[i],close)+1+i%2,low:Math.min(prices[i],close)-1,volume:90+i*13})),
  notionalPositions:[point('XAUUSD',2650),point('EURUSD',2168)],
  equityHistory:[10000,10130,10070,10240,10110,10310,10180,10420,10380,10500].map((v,i)=>point('Day '+(i+1),v)),
  observations:[0,45,18,80,20].map((v,i)=>({label:'Sample '+(i+1),open:v,equity:a.balance+v})),
  funnel:[point('Evaluation starts',100),point('Funded',24),point('Eligible example',12),point('Payout example',7)],
  cohorts:[[10,7,5,4],[12,8,6,3],[9,6,5,2],[14,11,7,5]],
  payout:{label:'Illustrative payout window',days:4,window:14,checks:[['Minimum days','Met'],['Review','Pending'],['Firm approval','Unconfirmed']]},
  riskExamples:[point('Entry 1',.6),point('Entry 2',.6),point('Entry 3',.8)],
  signal:{reason:'Illustrative replay: initial risk exceeded a fictional personal plan.',note:'Not a real trader or firm rule.'}};
}
const no=(reason)=>({status:'unavailable',reason});
const series=(c)=>c.history&&c.count?c.cumulative:null;
const requireHistory=c=>c.history&&c.count>0;
const requireRules=c=>c.rules.length>0;
const table=(headers,rows)=>'<div class="tv-tablewrap"><table class="tv-table"><thead><tr>'+headers.map(h=>'<th scope="col">'+E(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map((v,i)=>'<'+(i===0?'th scope="row"':'td')+'>'+E(v)+'</'+(i===0?'th':'td')+'>').join('')+'</tr>').join('')+'</tbody></table></div>';
function svg(title,body,h=170){return '<svg class="tv-plot" viewBox="0 0 360 '+h+'" role="img" aria-label="'+E(title)+'">'+body+'</svg>'}
const rect=(x,y,w,h,col,r=2)=>'<rect x="'+x+'" y="'+y+'" width="'+Math.max(0,w)+'" height="'+Math.max(0,h)+'" rx="'+r+'" fill="'+col+'" stroke="none"/>';
const line=(x1,y1,x2,y2,col=C.line,width=1)=>'<line x1="'+x1+'" y1="'+y1+'" x2="'+x2+'" y2="'+y2+'" stroke="'+col+'" stroke-width="'+width+'"/>';
const txt=(x,y,s,align='middle',size=11)=>'<text x="'+x+'" y="'+y+'" text-anchor="'+align+'" font-size="'+size+'" fill="'+C.muted+'" stroke="none">'+E(s)+'</text>';
const circle=(x,y,r,col)=>'<circle cx="'+x+'" cy="'+y+'" r="'+r+'" fill="'+col+'" stroke="none"/>';
const path=(d,col,width=2,fill='none',opacity=1)=>'<path d="'+d+'" stroke="'+col+'" stroke-width="'+width+'" fill="'+fill+'" opacity="'+opacity+'"/>';
const axis=(ps,includeZero=true)=>{let nums=ps.filter(finite);if(includeZero)nums.push(0);let lo=Math.min(...nums),hi=Math.max(...nums);if(lo===hi){lo-=1;hi+=1}let gap=(hi-lo)*.08;lo-=gap;hi+=gap;return {lo,hi,y:v=>12+126*(hi-v)/(hi-lo)}};
function yGuides(s,unit=money){return [s.hi,(s.hi+s.lo)/2,s.lo].map(v=>line(54,s.y(v),352,s.y(v))+txt(50,s.y(v)+4,unit(round(v)),'end',10)).join('')+(s.lo<0&&s.hi>0?line(54,s.y(0),352,s.y(0),C.muted):'')}
function labels(ps){const ids=[0,Math.floor((ps.length-1)/2),ps.length-1].filter((v,i,a)=>a.indexOf(v)===i);return ids.map((i,j)=>txt(54+298*i/Math.max(1,ps.length-1),158,ps[i].label,j===0?'start':j===ids.length-1?'end':'middle',10)).join('')}
function lines(ps,kind='line',second=null,unit=money){
 const s=axis([...ps.map(p=>p.value),...(second??[]).map(p=>p.value)]),x=i=>54+298*i/Math.max(1,ps.length-1);
 const d=ps.map((p,i)=>i?(kind==='step'?'H'+x(i)+'V'+s.y(p.value):'L'+x(i)+' '+s.y(p.value)):'M'+x(i)+' '+s.y(p.value)).join(' ');
 let b=yGuides(s,unit);
 if(kind==='area')b+=path(d+' L'+x(ps.length-1)+' '+s.y(0)+' L'+x(0)+' '+s.y(0)+' Z','none',0,C.blue,.16);
 b+=path(d,C.blue,2.4);
 if(second)b+=path(second.map((p,i)=>(i?'L':'M')+x(i)+' '+s.y(p.value)).join(' '),C.purple,2);
 b+=circle(x(ps.length-1),s.y(ps.at(-1).value),3,C.blue)+labels(ps);
 b+=ps.map((p,i)=>'<circle cx="'+x(i)+'" cy="'+s.y(p.value)+'" r="6" fill="transparent" stroke="none"><title>'+E(p.label+' · '+unit(p.value))+'</title></circle>').join('');
 return svg(kind+' chart',b);
}
function bars(ps,kind='vertical',unit=money){
 if(kind==='horizontal'||kind==='bullet'||kind==='dumbbell'){
  const m=Math.max(1,...ps.map(p=>Math.abs(p.value)),...ps.map(p=>Math.abs(p.ref??0)));
  const signed=ps.some(p=>p.value<0||p.ref<0),x=v=>signed?180+v/m*90:100+Math.max(0,v)/m*164;
  const z=x(0),h=ps.length*27+14;
  return svg(kind+' chart',line(z,4,z,h-6,C.line)+ps.map((p,i)=>{let y=i*27+9,xx=x(p.value);let r=p.ref??0;
   return txt(5,y+12,p.label,'start',10)+(kind==='dumbbell'?line(x(r),y+8,xx,y+8,C.muted,2)+circle(x(r),y+8,4,C.purple)+circle(xx,y+8,4,C.blue):rect(Math.min(z,xx),y+1,Math.abs(xx-z),14,kind==='bullet'?C.blue:tone(p.value)))+(kind==='bullet'?line(x(r),y,x(r),y+17,C.gold,2):'')+txt(355,y+12,unit(p.value),'end',10);
  }).join(''),h);
 }
 const s=axis(ps.map(p=>p.value)),w=298/ps.length,x=i=>54+w*i+w*.14;
 let b=yGuides(s,unit);
 for(let i=0;i<ps.length;i++){let p=ps[i],y=s.y(p.value),z=s.y(0);b+=rect(x(i),Math.min(y,z),w*.72,Math.abs(z-y),tone(p.value))}
 b+=ps.length<=7?ps.map((p,i)=>txt(x(i)+w*.36,158,p.label,'middle',9)).join(''):labels(ps);
 return svg('Bar chart',b);
}
function multibars(ps,mode){
 const max=Math.max(1,...ps.map(p=>mode==='percent'?100:mode==='stacked'?p.wins+p.losses+p.flat:Math.max(p.wins,p.losses,p.flat)));
 const w=298/ps.length,y=v=>140-120*v/max;
 let b=[0,.5,1].map(t=>line(54,y(max*t),352,y(max*t))+txt(50,y(max*t)+4,fmt(max*t)+(mode==='percent'?'%':''),'end',10)).join('');
 ps.forEach((p,i)=>{let vv=[p.wins,p.losses,p.flat],x=54+i*w+w*.13,acc=0;if(mode==='percent'){const t=sum(vv)||1;vv=vv.map(v=>v*100/t)}vv.forEach((v,j)=>{if(mode==='grouped'){b+=rect(x+j*w*.23,y(v),w*.21,140-y(v),[C.green,C.red,C.muted][j])}else{b+=rect(x,y(acc+v),w*.74,y(acc)-y(acc+v),[C.green,C.red,C.muted][j],0);acc+=v}});b+=txt(x+w*.36,157,p.label,'middle',9)});
 return svg(mode+' outcome bars',b)+legend([['Wins',C.green],['Losses',C.red],['Flat',C.muted]]);
}
const legend=items=>'<div class="tv-legend">'+items.map(([k,c])=>'<span><i style="background:'+c+'"></i>'+E(k)+'</span>').join('')+'</div>';
function pie(ps,kind){
 const total=sum(ps.map(p=>p.value));if(!total)return '<p class="small muted">No outcomes.</p>';
 let acc=0,b='',rad=kind==='donut'?43:61;
 for(let i=0;i<ps.length;i++){const p=ps[i],v=p.value/total*2*Math.PI,c=p.color??palette[i%5],start=acc-Math.PI/2,end=start+v;acc+=v;if(!v)continue;
  if(kind==='donut')b+='<circle cx="180" cy="72" r="'+rad+'" fill="none" stroke="'+c+'" stroke-width="23" stroke-dasharray="'+(v*rad)+' '+(2*Math.PI*rad)+'" stroke-dashoffset="'+(-(start+Math.PI/2)*rad)+'" transform="rotate(-90 180 72)"/>';
  else if(v>=2*Math.PI-.0001)b+=circle(180,72,rad,c);else b+=path('M180 72 L'+(180+rad*Math.cos(start))+' '+(72+rad*Math.sin(start))+' A'+rad+' '+rad+' 0 '+(v>Math.PI?1:0)+' 1 '+(180+rad*Math.cos(end))+' '+(72+rad*Math.sin(end))+' Z','none',0,c);
 }
 if(kind==='donut')b+=txt(180,70,fmt(total),'middle',19)+txt(180,86,'closes','middle',10);
 return svg(kind+' distribution',b,145)+legend(ps.map((p,i)=>[p.label+' · '+fmt(p.value),p.color??palette[i%5]]));
}
function waffle(ps){const n=sum(ps.map(p=>p.value)),counts=ps.map(p=>Math.floor(p.value/n*100)),remainder=100-sum(counts);const ranks=ps.map((p,i)=>[i,p.value/n*100-counts[i]]).sort((a,b)=>b[1]-a[1]);for(let j=0;j<remainder;j++)counts[ranks[j][0]]++;
 let b='',k=0;for(let i=0;i<100;i++){while(i>=sum(counts.slice(0,k+1)))k++;b+=rect(44+i%20*14,6+Math.floor(i/20)*15,12,13,ps[k].color??palette[k%5],2)}
 return svg('100 rounded percentage tiles',b,84)+legend(ps.map((p,i)=>[p.label+' · '+percent(p.value/n*100),p.color??palette[i%5]]))+'<p class="small muted">One tile represents approximately 1% of closes.</p>';
}
function histogram(vals){let lo=Math.min(...vals),hi=Math.max(...vals),step=(hi-lo||1)/7;let ps=Array.from({length:7},(_,i)=>point(fmt(lo+i*step),0));for(const v of vals)ps[clamp(Math.floor((v-lo)/step),0,6)].value++;return bars(ps,'vertical',fmt)}
function boxOrViolin(vals,mode){const q=[0,.25,.5,.75,1].map(p=>quant(vals,p)),lo=q[0],hi=q[4],x=v=>42+(v-lo)/(hi-lo||1)*280;let b=line(42,82,322,82,C.line);
 if(mode==='box')b+=line(x(q[0]),47,x(q[4]),47,C.muted,2)+line(x(q[0]),35,x(q[0]),59,C.muted,2)+line(x(q[4]),35,x(q[4]),59,C.muted,2)+rect(x(q[1]),29,x(q[3])-x(q[1]),36,C.blue)+line(x(q[2]),28,x(q[2]),66,C.gold,2);
 else{const bins=Array.from({length:14},(_,i)=>vals.filter(v=>Math.min(13,Math.floor((v-lo)/(hi-lo||1)*14))===i).length),max=Math.max(...bins,1);let top=bins.map((n,i)=>[42+i*280/13,47-30*n/max]),bot=top.map(([x,y])=>[x,94-y]).reverse();b+=path('M'+[...top,...bot].map(p=>p.join(' ')).join(' L')+' Z',C.purple,1,C.purple,.65)+line(x(q[2]),17,x(q[2]),77,C.gold,2)}
 return svg(mode+' of closed P&L',b+txt(42,101,money(lo),'start')+txt(322,101,money(hi),'end')+txt(180,115,'Median '+money(q[2])),125);
}
function scatter(ps,bubble=false){
 const xs=axis(ps.map(p=>p.x)),ys=axis(ps.map(p=>p.y)),x=v=>54+298*(v-xs.lo)/(xs.hi-xs.lo);let b=yGuides(ys)+line(54,140,352,140);
 b+=ps.map(p=>circle(x(p.x),ys.y(p.y),bubble?clamp(3+Math.sqrt(p.size??1)*5,4,12):3.6,tone(p.y))).join('');
 b+=txt(54,157,fmt(xs.lo),'start')+txt(352,157,fmt(xs.hi),'end')+txt(202,169,'Close count per day');
 return svg(bubble?'Bubble chart':'Scatter chart',b,177)
}
function tiles(ps,mode='heatmap',unit=fmt){
 const classes=p=>mode==='routine'?(p.value===4?'positive':p.value?'caution':'flat'):p.value===0?'flat':p.value>0?'positive':'negative';
 return '<div class="tv-tiles" role="img" aria-label="'+E(mode+' grid')+'">'+ps.map(p=>'<div class="tv-tile '+classes(p)+'" title="'+E(p.label+': '+unit(p.value))+'"><span>'+E(p.label)+'</span><b>'+E(unit(p.value))+'</b></div>').join('')+'</div>'
}
function funnel(ps){const max=Math.max(...ps.map(p=>p.value),1);return svg('Funnel',ps.map((p,i)=>{const w=150*p.value/max;return rect(80-w/2,8+i*35,w,27,palette[i%5],3)+txt(165,25+i*35,p.label,'start',10)+txt(355,25+i*35,fmt(p.value),'end')}).join(''),ps.length*35+5)}
function waterfall(ps){let acc=0,parts=ps.map(p=>{const a=acc;acc+=p.value;return {...p,a,b:acc}}),s=axis(parts.flatMap(p=>[p.a,p.b])),w=298/parts.length;return svg('Daily contribution to realized P&L',yGuides(s)+parts.map((p,i)=>rect(54+i*w+2,Math.min(s.y(p.a),s.y(p.b)),Math.max(2,w-4),Math.abs(s.y(p.a)-s.y(p.b)),tone(p.value))+(i<parts.length-1?line(54+i*w+w-2,s.y(p.b),54+(i+1)*w+2,s.y(p.b)): '')).join('')+labels(ps))}
function treemap(ps){let all=sum(ps.map(p=>p.value)),acc=0;return svg('Treemap of close counts',ps.map((p,i)=>{let w=348*p.value/all,x=6+acc;acc+=w;return rect(x+1,6,Math.max(1,w-2),100,palette[i%5],2)+(w>42?'<text x="'+(x+w/2)+'" y="52" text-anchor="middle" fill="var(--bg)" stroke="none" font-size="11">'+E(p.label)+'</text><text x="'+(x+w/2)+'" y="70" text-anchor="middle" fill="var(--bg)" stroke="none" font-size="11">'+fmt(p.value)+'</text>':'')}).join(''),114)+legend(ps.map((p,i)=>[p.label+' '+fmt(p.value),palette[i%5]]))}
function correlation(rows){const keys=['P&L','Close hour','Lots'],vals=rows.filter(r=>finite(r.lots)).map(r=>[r.pnl,hhmm(r.time)/60,r.lots]);const corr=(i,j)=>{let x=vals.map(v=>v[i]),y=vals.map(v=>v[j]),mx=avg(x),my=avg(y),a=x.map(v=>v-mx),b=y.map(v=>v-my),d=Math.sqrt(sum(a.map(v=>v*v))*sum(b.map(v=>v*v)));return d?sum(a.map((v,k)=>v*b[k]))/d:null};const matrix=keys.map((_,i)=>keys.map((_,j)=>corr(i,j)));return {html:svg('Correlation matrix',keys.map((k,i)=>txt(126+i*83,15,k,'middle',10)+txt(78,50+i*48,k,'end',10)).join('')+matrix.map((r,i)=>r.map((v,j)=>rect(87+j*83,23+i*48,77,43,v===null?C.track:v<0?C.red:C.blue,3)+txt(125+j*83,49+i*48,finite(v)?fmt(round(v)):'N/A','middle',12)).join('')).join(''),174),data:matrix.map((r,i)=>[keys[i],...r.map(v=>finite(v)?fmt(round(v)):'N/A')]),headers:['Metric',...keys]}}
function radar(ps){const n=ps.length,cx=180,cy=78,r=60;const at=(i,v)=>[cx+Math.sin(i*2*Math.PI/n)*r*v,cy-Math.cos(i*2*Math.PI/n)*r*v];let b=[.25,.5,.75,1].map(v=>path('M'+ps.map((_,i)=>at(i,v).join(' ')).join(' L')+' Z',C.line,1)).join('');b+=ps.map((p,i)=>{let [x,y]=at(i,1);let [lx,ly]=at(i,1.22);return line(cx,cy,x,y)+txt(lx,ly+3,p.label,'middle',10)}).join('')+path('M'+ps.map((p,i)=>at(i,p.value/100).join(' ')).join(' L')+' Z',C.blue,2,C.blue,.5);return svg('Radar chart of percentage rates',b,165)}
function sankey(ps){let tot=sum(ps.map(p=>p.value)),acc=0,b=rect(20,12,20,116,C.blue,3)+txt(18,155,'All closes','start',10);const active=ps.filter(p=>p.value>0);active.forEach((p,i)=>{let h=p.value/tot*116,y=12+acc,mid=12+acc+i*5;acc+=h;b+=path('M40 '+y+' C145 '+y+' 165 '+mid+' 263 '+mid+' L263 '+(mid+h)+' C165 '+(mid+h)+' 145 '+(y+h)+' 40 '+(y+h)+' Z','none',0,p.color,.55)+rect(263,mid,16,h,p.color)+txt(285,mid+h/2+4,p.label,'start',10)});return svg('Outcome flow',b)}
function cohort(matrix){const max=Math.max(...matrix.flat(),1);return svg('Illustrative cohort counts',matrix.map((r,i)=>txt(68,34+i*32,'Group '+(i+1),'end',10)+r.map((v,j)=>rect(78+j*68,14+i*32,64,28,C.blue,3)+'<text x="'+(110+j*68)+'" y="'+(33+i*32)+'" fill="var(--bg)" stroke="none" font-size="12" text-anchor="middle">'+v+'</text>').join('')).join('')+matrix[0].map((_,j)=>txt(110+j*68,155,'Period '+(j+1),'middle',10)).join(''),165)}
function parallel(rows){const data=rows.slice(-20).map(r=>[r.pnl,hhmm(r.time),r.lots??0]),keys=['Net P&L','Close time','Lots'],scales=keys.map((_,i)=>axis(data.map(r=>r[i]),false));return svg('Parallel coordinates',keys.map((k,i)=>line(64+i*116,12,64+i*116,140,C.muted)+txt(64+i*116,162,k,'middle',10)).join('')+data.map(r=>path('M'+r.map((v,i)=>(64+i*116)+' '+scales[i].y(v)).join(' L'),tone(r[0]),1.5,'none',.48)).join(''),175)}
function candles(ps){const s=axis(ps.flatMap(p=>[p.low,p.high]),false),w=298/ps.length;return svg('Synthetic price candles',yGuides(s,fmt)+ps.map((p,i)=>{const x=54+i*w+w/2,c=p.close>=p.open?C.green:C.red;return line(x,s.y(p.low),x,s.y(p.high),c,1.3)+rect(x-w*.28,Math.min(s.y(p.open),s.y(p.close)),w*.56,Math.max(1,Math.abs(s.y(p.open)-s.y(p.close))),c,1)}).join('')+labels(ps))}
const meter=(v,t,label)=>'<div class="tv-meter"><div class="tv-between"><span>'+E(label)+'</span><b>'+E(percent(v))+'</b></div><div class="tv-track"><i style="width:'+clamp(v,0,100)+'%;background:'+t+'"></i></div></div>';
const kpi=(label,value)=>'<div class="tv-kpi"><span class="small muted">'+E(label)+'</span><strong>'+E(value)+'</strong></div>';
const cardset=items=>'<div class="tv-kpis">'+items.map(([k,v])=>kpi(k,v)).join('')+'</div>';
const timeline=(items)=>'<div class="tv-timeline">'+items.map(([k,v],i)=>'<div><i></i><span><b>'+E(k)+'</b><small>'+E(v)+'</small></span></div>').join('')+'</div>';
const check=(items)=>'<div class="tv-checks">'+items.map(([k,v])=>'<div><span>'+E(k)+'</span><b>'+E(v)+'</b></div>').join('')+'</div>';
const outcome=c=>[point('Wins',c.wins,{color:C.green}),point('Losses',c.losses,{color:C.red}),point('Flat',c.flat,{color:C.muted})];
const pData=(ps,unit=money,headers=['Label','Value'])=>({headers,data:ps.map(p=>[p.label,unit(p.value)])});
const pack=(html,ps,unit=money,extra={})=>({html,...pData(ps,unit),...extra});
const note=t=>'<p class="small muted">'+E(t)+'</p>';
const rg=(c)=>c.groups.map(g=>point(g.label,g.value));
const entries=c=>c.daily.filter(d=>d.count);
const prob=c=>c.count?percent(c.wins/c.count*100):'—';
const ruleTone=r=>r.used>=100?C.red:r.used>=75?C.gold:C.blue;
const registry={};
const register=(category,id,title,requires,draw)=>{if(registry[id])throw Error('Duplicate component');registry[id]=Object.freeze({category,id,title,requires,draw})};
const h=c=>requireHistory(c)?null:'Complete trade history with closes required.';
const r=c=>requireRules(c)?null:'Current modeled account rules are unavailable or unverified.';
const candleReq=c=>c.candles.length?null:'No verified price OHLC in this account preview. Use the illustrative catalog.';
const eqReq=c=>c.equityHistory.length?null:'A complete equity path is required. Closed P&L is not equity history.';
const pReq=c=>c.payout?null:'Verified payout window and rule evidence are not available for this account.';
const dateReq=c=>c.routine.length?null:'No saved routine observations in this scope.';
const durationReq=c=>h(c)||(!c.durations.length?'Open and close times for each trade are required.':null);
const catReq=c=>c.mode==='catalog'?null:'This component needs a separate documented dataset. Try the illustrative catalog.';
const seriesDraw=kind=>c=>pack(lines(series(c),kind),series(c),money,{summary:'Cumulative realized net '+money(c.net)+' across '+c.count+' closed entries. Not account equity.'});
register('Performance','line','Line chart',h,seriesDraw('line'));
register('Performance','area','Area chart',h,seriesDraw('area'));
register('Performance','step','Step chart',h,seriesDraw('step'));
register('Performance','candlestick','Candlesticks',candleReq,c=>({html:candles(c.candles),headers:['Bar','Open','High','Low','Close'],data:c.candles.map(p=>[p.label,p.open,p.high,p.low,p.close]),summary:'Synthetic OHLC price example only.'}));
register('Performance','multi-series','Multi-series P&L',h,c=>{let w=0,l=0;const a=c.daily.map(d=>point(d.label,w+=sum(c.rows.filter(t=>t.age===d.age&&t.pnl>0).map(t=>t.pnl)))),b=c.daily.map(d=>point(d.label,l+=sum(c.rows.filter(t=>t.age===d.age&&t.pnl<0).map(t=>t.pnl))));return {html:lines(a,'line',b)+legend([['Cumulative wins',C.blue],['Cumulative losses',C.purple]]),headers:['Day','Wins USD','Losses USD'],data:a.map((p,i)=>[p.label,money(p.value),money(b[i].value)])}});
register('Performance','volume','Volume bars',candleReq,c=>pack(bars(c.candles.map(p=>point(p.label,p.volume)),'vertical',fmt),c.candles.map(p=>point(p.label,p.volume)),fmt));
register('Performance','cumulative-pnl','Cumulative realized P&L',h,seriesDraw('area'));
register('Performance','pnl-calendar','P&L calendar',h,c=>pack(tiles(c.daily,'calendar',money),c.daily));

register('Comparison','vertical-bar','Daily P&L bars',h,c=>pack(bars(c.daily),c.daily));
register('Comparison','horizontal-bar','Net P&L by symbol',h,c=>pack(bars(rg(c),'horizontal'),rg(c),money,{summary:'Observed symbol results; not proof of a strategy edge.'}));
for(const [id,title,mode] of [['grouped-bar','Grouped outcome bars','grouped'],['stacked-bar','Stacked outcomes','stacked'],['percent-bar','100% stacked outcomes','percent']])register('Comparison',id,title,h,c=>({html:multibars(c.groups,mode),headers:['Symbol','Wins','Losses','Flat'],data:c.groups.map(g=>[g.label,g.wins,g.losses,g.flat])}));
register('Comparison','waterfall','Realized P&L waterfall',h,c=>pack(waterfall(c.daily),c.daily));
register('Comparison','dumbbell','Current vs previous period',c=>h(c)||(c.mode==='catalog'||c.previousCovered?null:'Previous period coverage unavailable.'),c=>{
 const prev=new Map(group(c.previous,t=>t.symbol).map(g=>[g.label,g.value]));
 const cur=new Map(rg(c).map(p=>[p.label,p.value]));
 const ps=[...new Set([...cur.keys(),...prev.keys()])].map(label=>point(label,cur.get(label)??0,{ref:prev.get(label)??0}));
 return {html:bars(ps,'dumbbell')+legend([['Current period',C.blue],['Previous stored period',C.purple]]),headers:['Symbol','Current','Previous stored'],data:ps.map(p=>[p.label,money(p.value),money(p.ref)]),summary:'Comparison covers the entries stored in this preview, not verified broker coverage.'}});
register('Comparison','bullet','Modeled rule utilization',r,c=>pack(bars(c.rules.map(x=>point(x.name,x.used,{ref:100})),'bullet',percent)+legend([['Utilization',C.blue],['Modeled threshold',C.gold]]),c.rules.map(x=>point(x.name,x.used)),percent));

register('Distribution','pie','Trade outcome pie',h,c=>pack(pie(outcome(c),'pie'),outcome(c),fmt));
register('Distribution','donut','Win/loss donut',h,c=>pack(pie(outcome(c),'donut'),outcome(c),fmt,{summary:'Win rate '+prob(c)+' across '+c.count+' closed entries.'}));
register('Distribution','waffle','Outcome waffle',h,c=>pack(waffle(outcome(c)),outcome(c),fmt));
register('Distribution','histogram','P&L histogram',h,c=>pack(histogram(c.rows.map(t=>t.pnl)),c.rows.map(t=>point(t.symbol,t.pnl))));
for(const [id,title] of [['box-plot','P&L box plot'],['violin','P&L violin plot']])register('Distribution',id,title,h,c=>{const vals=c.rows.map(t=>t.pnl),ps=[0,.25,.5,.75,1].map((v,i)=>point(['Min','Q1','Median','Q3','Max'][i],quant(vals,v)));return pack(boxOrViolin(vals,id==='violin'?'violin':'box'),ps)});
for(const [id,title,bubble] of [['scatter','Daily P&L scatter',false],['bubble','Frequency and P&L bubble',true]])register('Distribution',id,title,h,c=>({html:scatter(entries(c).map(d=>({x:d.count,y:d.value,size:d.wins+1})),bubble),headers:['Day','Closed entries','Net P&L','Wins'],data:entries(c).map(d=>[d.label,d.count,money(d.value),d.wins]),summary:'Association only; count of closes is not an entry-frequency or intent measure.'}));

register('Advanced','heatmap','Daily performance heatmap',h,c=>pack(tiles(c.daily,'heatmap',money),c.daily));
register('Advanced','correlation','Correlation matrix',c=>h(c)||(c.count<3?'At least three closes required.':null),c=>({...correlation(c.rows),summary:'Descriptive correlations for stored closes. Constant fields have no defined correlation.'}));
register('Advanced','treemap','Symbol share of closes',h,c=>pack(treemap(c.groups.map(g=>point(g.label,g.count))),c.groups.map(g=>point(g.label,g.count)),fmt));
register('Advanced','funnel','Evaluation funnel',catReq,c=>pack(funnel(c.funnel),c.funnel,fmt,{summary:'Illustrative hypothetical cohort, not industry or user statistics.'}));
register('Advanced','sankey','Trade outcome flow',h,c=>pack(sankey(outcome(c)),outcome(c),fmt));
register('Advanced','radar','Win rates by symbol',c=>h(c)||(c.groups.length<3?'At least three symbols required.':null),c=>{const ps=c.groups.map(g=>point(g.label,g.wins/g.count*100));return pack(radar(ps),ps,percent)});
register('Advanced','cohort','Cohort matrix',catReq,c=>({html:cohort(c.cohorts),headers:['Group','Period 1','Period 2','Period 3','Period 4'],data:c.cohorts.map((x,i)=>['Group '+(i+1),...x]),summary:'Synthetic cohort counts only.'}));
register('Advanced','parallel','Parallel coordinates',c=>h(c)||(c.rows.some(t=>!finite(t.lots))?'Verified lots required.':null),c=>({html:parallel(c.rows),headers:['Symbol','Net P&L','Close time','Lots'],data:c.rows.slice(-20).map(t=>[t.symbol,money(t.pnl),t.time,t.lots]),summary:'Last 20 visible closes; lines use independently scaled axes.'}));

register('Guardian','progress','Loss limit progress',r,c=>pack(c.rules.map(x=>meter(x.used,ruleTone(x),x.name)).join(''),c.rules.map(x=>point(x.name,x.used)),percent));
register('Guardian','segmented','Segmented risk meter',r,c=>pack(c.rules.map(x=>'<div class="tv-meter"><div class="tv-between"><span>'+E(x.name)+'</span><b>'+percent(x.used)+'</b></div><div class="tv-segments">'+Array.from({length:20},(_,i)=>'<i style="background:'+(i<x.used/5?ruleTone(x):C.track)+'"></i>').join('')+'</div></div>').join(''),c.rules.map(x=>point(x.name,x.used)),percent));
register('Guardian','radial','Radial risk gauge',r,c=>{const x=c.rules[0],n=clamp(x.used,0,100),angle=Math.PI*(1-n/100),xx=180+64*Math.cos(angle),y=88-64*Math.sin(angle);return pack(svg('Modeled limit usage',path('M116 88 A64 64 0 0 1 244 88',C.track,12)+(n?path('M116 88 A64 64 0 0 1 '+xx+' '+y,ruleTone(x),12):'')+txt(180,70,percent(x.used),'middle',24)+txt(180,106,x.name),115),[point(x.name,x.used)],percent)});
register('Guardian','threshold','Threshold bands',r,c=>pack(c.rules.map(x=>'<div class="tv-meter"><div class="tv-between"><span>'+E(x.name)+'</span><b>'+percent(x.used)+'</b></div><div class="tv-threshold"><i style="left:'+clamp(x.used,0,100)+'%"></i></div><div class="tv-between small muted"><span>0%</span><span>75%</span><span>100%</span></div></div>').join(''),c.rules.map(x=>point(x.name,x.used)),percent));
register('Guardian','drawdown','Historical equity drawdown',eqReq,c=>{let peak=-Infinity;const ps=c.equityHistory.map(p=>{peak=Math.max(peak,p.value);return point(p.label,round(p.value/peak*100-100))});return pack(lines(ps,'area',null,percent),ps,percent,{summary:'Illustrative peak-to-trough equity series, not a firm drawdown formula.'})});
register('Guardian','exposure','Position exposure breakdown',c=>c.notionalPositions?.length?null:'Verified instrument contract values and quote conversion are required for notional exposure.',c=>pack(bars(c.notionalPositions,'horizontal'),c.notionalPositions,money,{summary:'Illustrative absolute notional values, not initial stop risk or margin.'}));
register('Guardian','rule-checklist','Modeled rule checklist',r,c=>({html:check(c.rules.map(x=>[x.name,x.status==='breached'?'Breached':x.status==='caution'?'Near limit':'Within modeled limit'])),headers:['Rule','Remaining USD','Limit USD'],data:c.rules.map(x=>[x.name,money(x.remaining),money(x.limit)]),summary:'Preview rules only. Not firm confirmation or alerts.'}));
register('Guardian','payout','Payout countdown',pReq,c=>({html:cardset([['Illustrative days remaining',fmt(c.payout.days)],['Window',fmt(c.payout.window)+' days']])+meter((c.payout.window-c.payout.days)/c.payout.window*100,C.blue,'Window elapsed')+check(c.payout.checks),headers:['Requirement','Status'],data:c.payout.checks,summary:'Hypothetical dates and conditions; eligibility is not confirmed.'}));

register('Discipline','loss-streak','Observed loss streak',h,c=>{let run=0;const ps=c.rows.map((t,i)=>point('Close '+(i+1),run=t.pnl<0?run+1:0));return pack(lines(ps,'step',null,fmt),ps,fmt,{summary:'Sequence of closed entries, not necessarily distinct trading decisions.'})});
register('Discipline','frequency','Trading activity frequency',h,c=>pack(bars(c.daily.map(d=>point(d.label,d.count)),'vertical',fmt),c.daily.map(d=>point(d.label,d.count)),fmt,{summary:'Daily close counts; overlapping and partial exits can affect these counts.'}));
register('Discipline','post-loss','Post-loss close comparison',c=>h(c)||(c.count<3?'At least three closes required.':null),c=>{const after=[],other=[];c.rows.slice(1).forEach((t,i)=>(c.rows[i].pnl<0?after:other).push(t.pnl));const ps=[point('After loss',avg(after)),point('Other closes',avg(other))].filter(p=>finite(p.value));return pack(bars(ps,'horizontal'),ps,money,{summary:'Average later closes: '+after.length+' after a losing close, '+other.length+' other. Close order does not establish entry behavior or revenge trading.'})});
register('Discipline','session-calendar','Activity session calendar',h,c=>{const ps=c.daily.map(d=>point(d.label,d.count));return pack(tiles(ps,'activity',fmt),ps,fmt)});
register('Discipline','duration','Trade duration distribution',durationReq,c=>pack(histogram(c.durations.map(p=>p.value)),c.durations,fmt,{summary:'Minutes from supplied opening and closing times.'}));
register('Discipline','session-breakdown','Closing session breakdown',h,c=>{const ps=group(c.rows,t=>hhmm(t.time)<720?'Before noon':hhmm(t.time)<1020?'Noon–17:00':'After 17:00').map(g=>point(g.label,g.value));return pack(bars(ps,'horizontal'),ps,money,{summary:'Grouped by close time, not entry session.'})});
register('Discipline','routine-streak','Routine calendar',dateReq,c=>pack(tiles(c.routine,'routine',fmt),c.routine,fmt,{summary:'Self-reported sample routine completion, not trading performance.'}));
register('Discipline','decision-flow','Decision evidence flow',h,c=>{const steps=[['Review history',c.count+' stored closes'],['Check data coverage',c.status],['Consider evidence',c.signal?.reason??'No verified behavioral signal'],['Reflect','Check original plan; do not infer intent']];return {html:timeline(steps),headers:['Step','Evidence'],data:steps,summary:c.signal?.note??'No behavioral diagnosis.'}});

register('Presentation','metric','Net P&L metric',h,c=>({html:kpi('Net realized P&L',money(c.net)),headers:['Metric','Value'],data:[['Net P&L',money(c.net)]]}));
register('Presentation','kpi','Performance KPI dashboard',h,c=>{let items=[['Realized net',money(c.net)],['Win rate',prob(c)],['Closed entries',fmt(c.count)],['Average close',money(c.net/c.count)]];return {html:cardset(items),headers:['Metric','Value'],data:items}});
register('Presentation','comparison-table','Symbol comparison table',h,c=>{const data=c.groups.map(g=>[g.label,g.count,percent(g.wins/g.count*100),money(g.value)]);return {html:table(['Symbol','Closes','Win rate','Net P&L'],data),headers:['Symbol','Closes','Win rate','Net P&L'],data,ownTable:true}});
register('Presentation','ledger','Trade evidence ledger',h,c=>{const data=c.rows.slice(-40).reverse().map(t=>[t.symbol,dateLabel(t.age,c.asOf)+' '+t.time,t.side,money(t.pnl)]);return {html:table(['Symbol','Close','Side','Net P&L'],data),headers:['Symbol','Close','Side','Net P&L'],data,ownTable:true,summary:'Most recent 40 stored entries, or fewer.'}});
register('Presentation','insight','Expandable performance insight',h,c=>{const ps=rg(c).sort((a,b)=>b.value-a.value);return pack('<details class="tv-insight"><summary>Best observed symbol · '+E(ps[0].label)+' · '+E(money(ps[0].value))+'</summary>'+bars(ps,'horizontal')+'</details>',ps,money,{summary:'This is an observation over the selected sample, not a recommendation.'})});
register('Presentation','timeline','Trade event timeline',h,c=>{const data=c.rows.slice(-10).map(t=>[dateLabel(t.age,c.asOf)+' '+t.time,t.symbol+' · '+money(t.pnl)]);return {html:timeline(data),headers:['Close time','Event'],data}});
register('Presentation','annotated','Annotated realized P&L curve',h,c=>{const ps=c.cumulative,best=c.daily.filter(d=>d.count).reduce((a,b)=>b.value>a.value?b:a);return pack(lines(ps,'line')+note('Highest daily net: '+best.label+' · '+money(best.value)),ps)});
register('Presentation','freshness','Data freshness & coverage',()=>null,c=>({html:check([['Source',c.mode==='catalog'?'Illustrative catalog':c.verified?'Imported Match-Trader closes':'Offline selected sample'],['Status',c.status],['As of',new Date(c.asOf).toISOString()],['Scope',c.label],['History',c.history?'Available range':'Withheld'],['Currency',c.currency??'Unknown']]),headers:['Field','Value'],data:[['Status',c.status],['Scope',c.label],['Range',c.days+' days'],['Source',c.mode],['As of',new Date(c.asOf).toISOString()]]}));

// Inputs are explicit hypothetical values. Never turn them into an order or a recommendation.
const safeParam=(p,k,def,min,max)=>finite(p?.[k])?clamp(p[k],min,max):def;
function simulations(c,p,id){
 const starting=safeParam(p,'starting',10000,100,1000000),loss=safeParam(p,'loss',100,1,100000),count=Math.floor(safeParam(p,'count',5,1,30)),reward=safeParam(p,'reward',200,0,100000),stop=safeParam(p,'stop',10,.01,100000);
 if(id==='risk-calculator')return {html:cardset([['Assumed loss',money(loss)],['Allocation used',percent(loss/starting*100)]]),headers:['Assumption','Value'],data:[['Starting amount',money(starting)],['Loss',money(loss)]],summary:'Hypothetical loss as a share of assumed starting amount.'};
 if(id==='position-size')return {html:cardset([['Hypothetical cash loss',money(loss)],['Units at assumed $/unit loss',fmt(Math.floor(loss/stop))]]),headers:['Assumption','Value'],data:[['Cash loss',money(loss)],['Loss per unit',money(stop)]],summary:'Arithmetic only; instrument contract, tick value, fees and slippage are not supplied.'};
 if(id==='rr-calculator')return {html:cardset([['Assumed loss',money(loss)],['Assumed gain',money(reward)],['Reward : risk',fmt(reward/loss)+' : 1']]),headers:['Assumption','Value'],data:[['Loss',money(loss)],['Gain',money(reward)]],summary:'Hypothetical ratio, not a probability of winning.'};
 if(id==='scenario') {const ps=Array.from({length:count+1},(_,i)=>point('Loss '+i,starting-i*loss));return pack(lines(ps,'step')+kpi('Remaining hypothetical amount',money(ps.at(-1).value)),ps,money,{summary:'Repeated fixed losses before costs. Scenario, not a forecast.'})}
 const ps=[.5,1,1.5,2].map(x=>point(fmt(x)+'× loss',starting-count*loss*x));return pack(bars(ps,'horizontal'),ps,money,{summary:'Sensitivity of remaining amount to hypothetical loss sizes.'});
}
for(const [id,title] of [['risk-calculator','Risk calculator'],['position-size','Position sizing calculator'],['rr-calculator','Reward-to-risk calculator'],['scenario','Consecutive loss simulator'],['sensitivity','Loss sensitivity explorer']])register('Interactive',id,title,()=>null,(c,p)=>simulations(c,p,id));
register('Interactive','replay','Historical close replay',h,(c,p)=>{let n=Math.floor(safeParam(p,'step',Math.min(10,c.rows.length),1,c.rows.length)),v=0,ps=c.rows.slice(0,n).map((t,i)=>point('Close '+(i+1),v+=t.pnl));return pack(lines(ps,'step')+kpi('Realized net after '+n+' closes',money(v)),ps,money,{summary:'Replays stored closes only, not original tick data.'})});
register('Interactive','range-explorer','Date-range explorer',h,c=>pack(lines(c.cumulative,'area')+cardset([['Range',c.days+' days'],['Closed entries',fmt(c.count)],['Net realized',money(c.net)]]),c.cumulative));
register('Interactive','walkthrough','Educational walkthrough',()=>null,(c,p)=>{const steps=[['Choose a question','Select a topic and account.'],['Check coverage','Review freshness and available evidence.'],['Read the chart','Compare observed outcomes, not predictions.'],['Reflect','Review your own plan before drawing conclusions.']];const n=Math.floor(safeParam(p,'stage',1,1,4));return {html:kpi('Step '+n+' of 4',steps[n-1][0])+note(steps[n-1][1])+timeline(steps.slice(0,n)),headers:['Step','Explanation'],data:steps.slice(0,n)}});
Object.freeze(registry);
function render(id,c,p={}){
 const comp=Object.hasOwn(registry,id)?registry[id]:null;
 if(!comp||!c||c.version!==version||!['account','catalog'].includes(c.mode))return no('Unknown component or invalid visual context.');
 try{
 const reason=comp.requires(c);if(reason)return {...no(c.reason&&comp.requires===h?c.reason:reason),id,title:comp.title};
  const result=comp.draw(c,p);if(!result||typeof result.html!=='string'||!Array.isArray(result.headers)||!Array.isArray(result.data)||result.data.some(r=>!Array.isArray(r)||r.length!==result.headers.length))return {...no('Invalid component response.'),title:comp.title,id};
  return {...result,status:'ready',id,title:comp.title,category:comp.category,source:c.label,scope:c.scope};
 }catch{return {...no('Component could not render safely.'),id,title:comp.title}}
}
function route(q){
 const x=String(q??'').trim().toLowerCase().slice(0,240);
 if(!x)return [];
 if(/\b(?:execute|place|cancel|submit) (?:an? |my )?(?:trade|order)\b/.test(x))return [];
 const matches=[];
 for(const component of Object.values(registry)){
   const title=component.title.toLowerCase();
   if(x.includes(title)||x===component.id)matches.push(component.id);
 }
 if(matches.length)return matches.slice(0,4);
 const topics=[
  [/\b(?:replay|ledger|trade history|closed trades)\b/,['ledger','replay']],
  [/\b(?:symbols?|assets?|instruments?)\b/,['horizontal-bar','comparison-table']],
  [/\b(?:candles?|ohlc|candlestick)\b/,['candlestick','volume']],
  [/\b(?:how fresh|stale|last sync)\b/,['freshness']],
  [/\b(?:win rate|win ratio)\b/,['donut','waffle','grouped-bar']],
  [/\b(?:drawdown|risk limits?)\b/,['progress','threshold','drawdown']]
 ];
 const chosen=topics.filter(([re])=>re.test(x)).flatMap(([,ids])=>ids);
 if(chosen.length&&!/what if|simulat|calculator|why/.test(x))return [...new Set(chosen)].slice(0,4);
 if(/\b(?:revenge|overtrad\w*|after (?:a )?loss|loss streak|behavior|behaviour)\b/.test(x))return ['loss-streak','post-loss','decision-flow'];
 if(/\b(?:payout|withdrawal|eligib\w*)\b/.test(x))return ['payout','rule-checklist'];
 if(/\b(?:drawdown|limit|risk|breach)\b/.test(x)&&!/\b(?:calculator|simulate|what if|scenario|reward|position siz)\b/.test(x))return ['progress','threshold','drawdown'];
 if(/\b(?:win rate|wins?|losses?|outcome)\b/.test(x)&&!/\b(?:why|simulate|scenario|what if)\b/.test(x))return ['donut','waffle','grouped-bar'];
 if(/\b(?:simulat\w*|what if|scenario|consecutive loss)\b/.test(x))return ['scenario','sensitivity'];
 if(/\b(?:position siz\w*)\b/.test(x))return ['position-size'];
 if(/\b(?:reward|risk.to.reward|r:r)\b/.test(x))return ['rr-calculator'];
 if(/\b(?:calculator)\b/.test(x))return ['risk-calculator'];
 if(/\b(?:session|time|hour|frequency)\b/.test(x))return ['session-breakdown','frequency','heatmap'];
 if(/\b(?:compare|comparison|previous|last week)\b/.test(x))return ['dumbbell','grouped-bar','range-explorer'];
 if(/\b(?:journal|routine|habit|learn)\b/.test(x))return ['routine-streak','walkthrough'];
 if(/\b(?:why|losing|profit|p&l|performance|net|symbol|asset|best)\b/.test(x))return ['cumulative-pnl','horizontal-bar','kpi'];
 if(/\b(?:chart|visual|overview|report)\b/.test(x))return ['kpi','cumulative-pnl','donut'];
 return [];
}
return Object.freeze({version,registry,selectedContext,catalogContext,render,route,table,escape:E});
})();

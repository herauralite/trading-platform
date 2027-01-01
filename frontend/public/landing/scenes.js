/* TaliTrade cinematic story illustrations. No network or live data. */
(function(root){
'use strict';
const C={bg:'#17212b',card:'#1e2c3a',raised:'#242f3d',line:'#344452',muted:'#a3c0d4',text:'#e8f4fd',blue:'#2aabee',action:'#70caff',green:'#4dcd8a',red:'#f28b8b',amber:'#e8924a',gold:'#f5c842',purple:'#b6a5e9'};
const W=800,H=610,TAU=Math.PI*2;
const clamp=(v,a=0,b=1)=>Math.max(a,Math.min(b,v));
const ease=t=>{t=clamp(t);return t*t*(3-2*t)};
const fade=(p,a,b)=>ease((p-a)/(b-a));
function path(c,points){c.beginPath();points.forEach(([x,y],i)=>i?c.lineTo(x,y):c.moveTo(x,y))}
function line(c,points,color,width=1){path(c,points);c.strokeStyle=color;c.lineWidth=width;c.lineCap='round';c.lineJoin='round';c.stroke()}
function round(c,x,y,w,h,r,fill,stroke){c.beginPath();if(c.roundRect)c.roundRect(x,y,w,h,r);else{c.moveTo(x+r,y);c.arcTo(x+w,y,x+w,y+h,r);c.arcTo(x+w,y+h,x,y+h,r);c.arcTo(x,y+h,x,y,r);c.arcTo(x,y,x+w,y,r);c.closePath()}if(fill){if(fill===C.card||fill===C.raised){const g=c.createLinearGradient(x,y,x+w,y+h);g.addColorStop(0,fill===C.card?'#233442':'#2a3947');g.addColorStop(1,fill);c.fillStyle=g}else c.fillStyle=fill;c.fill()}if(stroke){c.strokeStyle=stroke;c.lineWidth=1.2;c.stroke()}}
function circle(c,x,y,r,fill,stroke,width=1){c.beginPath();c.arc(x,y,r,0,TAU);if(fill){c.fillStyle=fill;c.fill()}if(stroke){c.lineWidth=width;c.strokeStyle=stroke;c.stroke()}}
function arc(c,x,y,r,a,b,color,width=1){c.beginPath();c.arc(x,y,r,a,b);c.lineWidth=width;c.strokeStyle=color;c.lineCap='round';c.stroke()}
function txt(c,text,x,y,size=18,color=C.text,weight=500,align='left'){c.fillStyle=color;c.font=(weight>=600?'bold':'normal')+' '+size+'px TaliSans, -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif';c.textAlign=align;c.textBaseline='middle';c.fillText(text,x,y)}
function shadow(c,x,y,r,color){const g=c.createRadialGradient(x,y,0,x,y,r);g.addColorStop(0,color+'35');g.addColorStop(.45,color+'13');g.addColorStop(1,color+'00');circle(c,x,y,r,g)}
// Keep broad atmospheric light circular and fully inside the illustration.
// A transparent outer stop prevents a straight canvas-edge seam on tall tablets.
function ambient(c,x,y,r,color,w=W,h=H){shadow(c,x,y,Math.min(r,x,y,w-x,h-y),color)}
function backdrop(c,color){ambient(c,410,306,370,color);c.save();c.globalAlpha*=.5;for(let y=65;y<580;y+=26)for(let x=45;x<770;x+=26){const edge=clamp(1-Math.hypot((x-400)/440,(y-300)/350));if(edge>.05)circle(c,x,y,.9,'#7799b3'+Math.round(edge*47).toString(16).padStart(2,'0'))}c.restore()}
function glow(c,x,y,r,color,alpha=1){c.save();c.globalAlpha*=alpha;shadow(c,x,y,r*8,color);circle(c,x,y,r,color);circle(c,x,y,r*.44,C.text);c.restore()}
function withOpacity(c,a,fn){c.save();c.globalAlpha*=clamp(a);fn();c.restore()}
function check(c,x,y,color=C.green,s=1){line(c,[[x-7*s,y],[x-2*s,y+5*s],[x+8*s,y-6*s]],color,2.8*s)}
function lock(c,x,y,s=1,color=C.action){round(c,x-11*s,y-2*s,22*s,17*s,4*s,null,color);arc(c,x,y-3*s,7*s,Math.PI,TAU,color,2*s);circle(c,x,y+4*s,2*s,color)}
// Exact shared TaliTrade brand geometry from the landing header, favicon and
// Revision 2.1 workspace (36x36 SVG). Preserve the intentional overlap,
// the wider visible arm of the second T, and the original two-tone opacity.
function brand(c,x,y,s=1,color=C.blue){
 c.save();c.translate(x,y);c.scale(s*50/24,s*50/24);c.translate(-18,-19);
 c.fillStyle=color;
 // M3 7h21v6h-7v18h-6V13H3z
 path(c,[[3,7],[24,7],[24,13],[17,13],[17,31],[11,31],[11,13],[3,13]]);c.closePath();c.fill();
 // M16 7h17v6h-5v18h-6V13h-6z
 c.globalAlpha*=.35;path(c,[[16,7],[33,7],[33,13],[28,13],[28,31],[22,31],[22,13],[16,13]]);c.closePath();c.fill();
 c.restore()
}
function diamond(c,x,y,r,color){path(c,[[x,y-r],[x+r,y],[x,y+r],[x-r,y],[x,y-r]]);c.strokeStyle=color;c.lineWidth=1.3;c.stroke()}
function curve(c,x1,y1,x2,y2,h,color,w=1.5){c.beginPath();c.moveTo(x1,y1);c.bezierCurveTo(x1+h,y1,x2-h,y2,x2,y2);c.strokeStyle=color;c.lineWidth=w;c.lineCap='round';c.stroke()}
function bez(x1,y1,x2,y2,h,t){const v=1-t;return [v*v*v*x1+3*v*v*t*(x1+h)+3*v*t*t*(x2-h)+t*t*t*x2,v*v*v*y1+3*v*v*t*y1+3*v*t*t*y2+t*t*t*y2]}
function stream(c,x1,y1,x2,y2,h,p,color){curve(c,x1,y1,x2,y2,h,color+'36',1.2);let q=clamp(p);if(q>0){let a=Math.max(0,q-.43);let pts=[];for(let t=a;t<q;t+=.025)pts.push(bez(x1,y1,x2,y2,h,t));pts.push(bez(x1,y1,x2,y2,h,q));line(c,pts,color+'30',5);line(c,pts,color+'a0',1.6);for(let n=0;n<3;n++){const f=clamp(q-n*.13);if(f>0&&f<1){const [x,y]=bez(x1,y1,x2,y2,h,f);glow(c,x,y,n===0?4.5:2.1,color,1-n*.23)}}}}
function mark(c,x,y,caption,color=C.action){circle(c,x,y,4,color);txt(c,caption,x+13,y,15,C.muted,550)}
// The token is fictitious and always masked; this is a movie, not an input form.
function copyGlyph(c,x,y,color=C.action,s=1){
 round(c,x-8*s,y-10*s,12*s,14*s,2*s,null,color);
 round(c,x-3*s,y-5*s,12*s,14*s,2*s,'#1e2c3a',color);
}
function pointer(c,x,y,alpha=1){
 withOpacity(c,alpha,()=>{c.save();c.translate(x,y);path(c,[[0,0],[0,19],[5,14],[10,23],[14,21],[9,12],[17,12],[0,0]]);c.fillStyle=C.text;c.fill();c.strokeStyle='#12202c';c.lineWidth=1.3;c.stroke();c.restore()});
}
function clipboardDemo(c,p,x,y,w,h,fx,fy,fw,fh,compact=false){
 const aw=compact?420:W,ah=compact?475:H;
 const copied=fade(p,.09,.18),pasted=fade(p,.32,.45),travel=fade(p,.19,.36),focused=fade(p,.18,.27);
 const buttonX=x+w-22,buttonY=y+h/2;
 withOpacity(c,1-.55*fade(p,.55,.88),()=>{
  ambient(c,x+w/2,y+h/2,w*.64,C.blue,aw,ah);
  round(c,x,y,w,h,11,C.card,copied>.9?C.green+'77':C.line);
  txt(c,copied>.9?'Copied to clipboard':'Copy API key',x+13,y+14,12,copied>.9?C.green:C.muted,650);
  txt(c,'••••  ••••  8F2A',x+13,y+h-13,14,C.text,600);
  if(copied>.9)check(c,buttonX,buttonY,C.green,.88);
  else copyGlyph(c,buttonX,buttonY);
 });
 round(c,fx,fy,fw,fh,8,'#15232e',focused>.5?C.action:C.line);
 if(pasted<.99){
  withOpacity(c,1-pasted,()=>txt(c,'Paste API key…',fx+13,fy+fh/2,15,C.muted));
  if(focused>.5&&pasted<.2)line(c,[[fx+12,fy+8],[fx+12,fy+fh-8]],C.action,1.8);
 }
 withOpacity(c,pasted,()=>txt(c,'••••  ••••  ••••  8F2A',fx+13,fy+fh/2,16,C.action,650));
 // A copied token visibly travels from the source into the focused field.
 if(travel>0&&travel<1){
  const tx=x+w*.49+(fx+fw*.49-(x+w*.49))*travel,ty=y+h*.53+(fy+fh*.5-(y+h*.53))*travel;
  withOpacity(c,Math.min(1,Math.sin(Math.PI*travel)*2.6),()=>{
   ambient(c,tx,ty,83,C.action,aw,ah);
   round(c,tx-70,ty-15,140,30,7,'#244454',C.action+'bb');
   txt(c,'••••  ••••  8F2A',tx,ty,13,C.text,650,'center');
  });
 }
 const move=fade(p,.12,.30),cursorX=buttonX+(fx+fw*.72-buttonX)*move,cursorY=buttonY+(fy+fh*.5-buttonY)*move;
 if(p<.46){
  if(p>.07&&p<.17)arc(c,buttonX,buttonY,14+13*copied,0,TAU,C.action+'99',1.2);
  if(p>.27&&p<.36)arc(c,cursorX,cursorY,13+10*fade(p,.27,.36),0,TAU,C.action+'99',1.2);
  pointer(c,cursorX+4,cursorY+4,1-fade(p,.38,.46));
 }
}
function sceneConnect(c,p){
 backdrop(c,C.blue);
 const q=fade(p,.43,.77),est=fade(p,.76,.96);
 c.save();c.translate(0,6*(1-ease(p)));
 circle(c,612,305,124,null,'#2aabee24');circle(c,612,305,101,null,'#2aabee45');
 arc(c,612,305,124,-1.3,.15,C.blue+'9e',2);
 arc(c,612,305,124,1.85,2.8,C.blue+'60',2);
 shadow(c,612,305,130,C.blue);circle(c,612,305,72,'#192e3d',C.blue+'80',1.5);brand(c,612,304,1.05);
 txt(c,'TaliTrade',612,452,20,C.text,650,'center');
 stream(c,340,305,537,305,58,q,C.action);
 shadow(c,200,302,175,C.blue);
 round(c,59,213,283,184,18,C.card,'#395568');
 round(c,78,232,39,39,10,'#243c4e');lock(c,97,250,.9);
 txt(c,'Read-only connection',130,251,16,C.text,600);
 txt(c,'API KEY',80,293,12,C.muted,650);
 mark(c,88,375,'View permission only',C.blue);
 clipboardDemo(c,p,83,108,235,61,80,311,242,43);
 withOpacity(c,fade(p,.43,.58)*(1-est),()=>{arc(c,612,305,101,-Math.PI/2,-Math.PI/2+TAU*q,C.action,3);txt(c,'Verifying access…',612,482,15,C.action,550,'center')});
 withOpacity(c,est,()=>{circle(c,675,251,24,'#23453d',C.green,1.5);check(c,675,251,C.green,1.2);txt(c,'Connected',612,482,15,C.green,550,'center')});
 c.restore();
}
const ACCOUNTS=[
 {name:'Funded',size:'$100k account',balance:101850,equity:101790,trades:84,code:'F'},
 {name:'Evaluation',size:'$50k account',balance:50630,equity:50590,trades:44,code:'E'}
];
const money=n=>'$'+Math.round(n).toLocaleString('en-US');
function accountProgress(p,i){
 return {linked:fade(p,.08+i*.10,.30+i*.10),filled:fade(p,.32+i*.10,.67+i*.10),packet:fade(p,.10+i*.10,.49+i*.10)};
}
function accountCard(c,n,i,p,x,y,w,h,compact=false){
 const {linked,filled}=accountProgress(p,i),ready=linked>.98;
 const color=ready?C.green:C.action;
 ambient(c,x+w/2,y+h/2,w*.72,ready?C.green:C.blue,compact?420:W,compact?475:H);
 round(c,x,y,w,h,14,C.card,ready?C.green+'66':C.line);
 circle(c,x+23,y+24,12,ready?'#254840':'#28475b');
 if(ready)check(c,x+23,y+24,C.green,.68);else txt(c,n.code,x+23,y+24,11,C.action,700,'center');
 txt(c,n.name,x+42,y+18,compact?15:17,C.text,650);
 txt(c,n.size,x+42,y+35,12,C.muted);
 line(c,[[x+13,y+49],[x+w-13,y+49]],C.line);
 txt(c,'Balance',x+13,y+64,12,C.muted,500);
 if(filled<.04){round(c,x+13,y+76,w*.53,15,4,'#334657')}
 else txt(c,money(n.balance*filled),x+13,y+85,compact?19:23,C.text,650);
 if(!compact){
  txt(c,'Equity',x+13,y+112,12,C.muted);
  if(filled<.04)round(c,x+13,y+124,w*.49,13,4,'#334657');
  else txt(c,money(n.equity*filled),x+13,y+133,18,C.text,600);
 }
 const sy=y+h-16;
 circle(c,x+15,sy,3.4,color);
 txt(c,ready?(filled>.98?'Synced':'Connected · syncing'):(linked>.04?'Connecting…':'Awaiting connection'),x+25,sy,compact?11:12,color,600);
}
function metricCard(c,x,y,w,h,label,n,p,color=C.action){
 round(c,x,y,w,h,13,C.card,p>.98?color+'60':C.line);
 txt(c,label,x+14,y+18,13,C.muted,500);
 if(p<.025)round(c,x+14,y+37,w*.55,16,5,'#334657');
 else txt(c,typeof n==='number'?money(n*p):Math.round(128*p)+' trades',x+14,y+42,21,C.text,650);
 if(p>.98)withOpacity(c,fade(p,.975,1),()=>{circle(c,x+w-15,y+18,3,C.green)});
}
function packets(c,x1,y1,x2,y2,h,p,delay,color=C.action){
 curve(c,x1,y1,x2,y2,h,color+'45',1.4);
 // Three successive pulses make the account import visible rather than a single static dot.
 for(let j=0;j<3;j++){
  const a=fade(p,delay+j*.095,delay+j*.095+.29);
  if(a>0&&a<1){const [x,y]=bez(x1,y1,x2,y2,h,a);glow(c,x,y,j===0?4.5:3,color,Math.sin(Math.PI*a)*.8+.2)}
 }
}
function sceneSync(c,p){
 backdrop(c,C.blue);
 const q=fade(p,.08,.78),total=fade(p,.50,.94);
 const ys=[171,407],outYs=[154,286,418];
 ACCOUNTS.forEach((n,i)=>packets(c,254,ys[i],342,290,46,p,.10+i*.08));
 outYs.forEach((y,i)=>packets(c,458,290,551,y,48,p,.46+i*.07));
 circle(c,400,290,111,null,'#2aabee28');circle(c,400,290,87,null,'#2aabee55');
 arc(c,400,290,111,-Math.PI*.5,-Math.PI*.5+TAU*q,C.blue,3);
 shadow(c,400,290,109,C.blue);circle(c,400,290,59,'#1b3545','#447a99',1.4);brand(c,400,290,.82);
 txt(c,'TaliTrade',400,421,17,C.text,650,'center');
 txt(c,total>.98?'2 accounts synced':q>.5?'Importing records…':'Discovering accounts…',400,449,13,total>.98?C.green:C.action,600,'center');
 ACCOUNTS.forEach((n,i)=>accountCard(c,n,i,p,42,ys[i]-87,212,174));
 [{label:'Combined balance',v:152480},{label:'Combined equity',v:152380},{label:'Trade history',v:'trades'}].forEach((m,i)=>metricCard(c,551,outYs[i]-34,207,72,m.label,m.v,fade(p,.50+i*.08,.83+i*.08)));
 withOpacity(c,fade(p,.85,.99),()=>{circle(c,456,230,18,'#23453d',C.green,1.3);check(c,456,230,C.green,.85)});
}
function shield(c,x,y,s,color){c.save();c.translate(x,y);c.scale(s,s);c.beginPath();c.moveTo(0,-28);c.lineTo(27,-17);c.lineTo(27,5);c.quadraticCurveTo(23,25,0,38);c.quadraticCurveTo(-23,25,-27,5);c.lineTo(-27,-17);c.closePath();c.strokeStyle=color;c.lineWidth=2.4;c.stroke();check(c,0,2,color,1.25);c.restore()}
function sceneGuardian(c,p){
 backdrop(c,C.amber);const q=fade(p,.03,.85);
 const x=405,y=286;
 shadow(c,x,y,210,C.amber);
 circle(c,x,y,188,null,'#607c932b',1.3);circle(c,x,y,153,null,'#425468',1);
 for(let i=0;i<60;i++){const a=i*TAU/60;const radius=175;line(c,[[x+Math.cos(a)*radius,y+Math.sin(a)*radius],[x+Math.cos(a)*(radius-(i%5===0?9:4)),y+Math.sin(a)*(radius-(i%5===0?9:4))]],i%5===0?'#57778d':'#405569',1)}
 const start=Math.PI*.75,end=Math.PI*2.25;
 arc(c,x,y,143,start,end,'#2b3a4d',12);
 arc(c,x,y,143,start,start+(end-start)*.82*q,C.amber,12);
 const active=start+(end-start)*.82*q;
 glow(c,x+143*Math.cos(active),y+143*Math.sin(active),5,C.amber,.9);
 shield(c,x,y-75,.65,C.action);
 txt(c,'DAILY LOSS',x,y-25,15,C.muted,650,'center');
 txt(c,'$'+Math.round(2500-(2050*q)).toLocaleString('en-US'),x,y+30,54,C.text,650,'center');
 txt(c,'remaining',x,y+77,18,C.muted,500,'center');
 withOpacity(c,fade(p,.55,.92),()=>{round(c,291,492,228,43,21,'#3b332c','#93582f');circle(c,314,514,4,C.amber);txt(c,'82% of allowance used',328,514,14,C.amber,650)});
 // subtle annotated endpoints, not a row of cards
 txt(c,'$2,500 LIMIT',x-210,y+192,13,C.muted,550);
 txt(c,'ILLUSTRATIVE',x+230,y+192,12,C.muted,550,'right');
}
function sceneDiscipline(c,p){
 backdrop(c,C.gold);
 const q=fade(p,.04,.88),x=400,y=280,r=160;
 shadow(c,x,y,240,C.gold);
 circle(c,x,y,r+31,null,'#f5c84222');circle(c,x,y,r,null,'#425060',2);
 arc(c,x,y,r,-Math.PI/2,-Math.PI/2+TAU*.75*q,C.gold,4);
 circle(c,x,y,112,'#202d38','#f5c84239',1);
 txt(c,'Daily routine',x,y-36,18,C.muted,550,'center');txt(c,Math.floor(3*q+.001)+' / 4',x,y+12,53,C.text,650,'center');txt(c,'steps complete',x,y+59,16,C.gold,550,'center');
 // Place the label blocks beyond the decorative and animated outer rim.
 const items=[{a:-Math.PI/2,t:'Prepare',sub:'Before the session',lx:400,ly:40,align:'center'},{a:0,t:'Plan',sub:'Observation day',lx:610,ly:268,align:'left'},{a:Math.PI/2,t:'Learn',sub:'Daily lesson',lx:400,ly:503,align:'center'},{a:Math.PI,t:'Reflect',sub:'End of day',lx:190,ly:268,align:'right'}];
 items.forEach((n,i)=>{
  const nx=x+Math.cos(n.a)*r,ny=y+Math.sin(n.a)*r,done=i<3&&q>=((i+1)/3-.005);
  circle(c,nx,ny,22,'#273641',done?C.gold:'#657486',1.6);
  if(done)check(c,nx,ny,C.gold,1.05);else circle(c,nx,ny,4,i===3?C.muted:C.gold+'88');
  txt(c,n.t,n.lx,n.ly,19,done?C.text:C.muted,650,n.align);
  txt(c,n.sub,n.lx,n.ly+24,13,C.muted,500,n.align);
 });
}
// One fictional session, shared by both layouts. Every developing candle uses
// a deterministic intrabar price path, not a scaled copy of its final shape.
const INTEL_CANDLES=[
 [42098,42124,42048,42069,31],[42069,42168,42057,42148,52],
 [42148,42169,42109,42128,23],[42128,42241,42119,42224,47],
 [42224,42271,42182,42202,39],[42202,42289,42185,42272,44],
 [42272,42371,42261,42348,64],[42348,42359,42291,42309,35],
 [42309,42322,42248,42265,39],[42265,42278,42215,42232,43],
 [42232,42269,42222,42255,24],[42255,42298,42238,42283,39],
 [42283,42353,42272,42338,41],[42338,42351,42279,42296,29],
 [42296,42308,42227,42241,51],[42241,42252,42206,42212,36],
 [42212,42225,42107,42127,81],[42127,42143,42023,42064,73],
 [42064,42147,42046,42130,46],[42130,42148,42093,42108,28],
 [42108,42225,42099,42209,67],[42209,42292,42193,42276,58],
 [42276,42343,42266,42314,51],[42314,42331,42252,42263,36],
 [42263,42323,42257,42302,42],[42302,42376,42290,42360,52],
 [42360,42374,42304,42324,31],[42324,42407,42313,42389,60],
 [42389,42402,42339,42351,29],[42351,42458,42338,42446,69],
 [42446,42480,42395,42414,48],[42414,42463,42398,42448,35]
].map(([open,high,low,close,volume])=>({open,high,low,close,volume}));
const INTEL_HISTORY=8;
const INTEL_FIRST={entry:11,stop:42205,target:42403,exit:16,outcome:'stop'};
const INTEL_NEXT={entry:24,stop:42245,target:42432,exit:29,outcome:'target'};
const INTEL_MAX_VOLUME=Math.max(...INTEL_CANDLES.map(d=>d.volume));
const INTEL_TICKS=[42500,42400,42300,42200,42100,42000].map(price=>({price,label:price.toLocaleString('en-US')}));
const INTEL_PLOT={
 wide:{left:76,right:696,top:143,priceBottom:328,bottom:355,axis:752,body:10,labelY:376,lhs:305,rhs:565},
 compact:{left:22,right:354,top:84,priceBottom:220,bottom:247,axis:398,body:6,labelY:269,lhs:109,rhs:310}
};
// Each forming bar follows four price beats with small reversals. Its shape,
// colour, wick extremes, and accumulating volume follow only the visible path.
function intelCandleAt(d,f){
 f=clamp(f);
 if(f===1)return d;
 if(f===0)return {...d,high:d.open,low:d.open,close:d.open,volume:0};
 const green=d.close>=d.open;
 const nodes=green?[d.open,d.low,d.high,(d.high+d.close)/2,d.close]
                  :[d.open,d.high,d.low,(d.low+d.close)/2,d.close];
 const times=[0,.23,.62,.81,1];
 let i=0;while(i<3&&f>times[i+1])i++;
 const t=ease((f-times[i])/(times[i+1]-times[i]));
 const close=nodes[i]+(nodes[i+1]-nodes[i])*t;
 const visited=nodes.slice(0,i+1).concat(close);
 return {open:d.open,high:Math.max(...visited),low:Math.min(...visited),close,volume:d.volume*f};
}
function intelDashed(c,x1,x2,y,color,w=1){
 for(let x=x1;x<x2;x+=7)line(c,[[x,y],[Math.min(x+4,x2),y]],color,w);
}
function intelExitHit(trade,forms,cursor){
 if(cursor<=trade.exit)return false;
 const bar=forms[trade.exit];
 return trade.outcome==='stop'?bar.low<=trade.stop:bar.high>=trade.target;
}
function intelPosition(c,chart,trade,closed){
 const {g,cursor,xx,yy}=chart;
 if(cursor<trade.entry+1)return;
 const entry=INTEL_CANDLES[trade.entry].close,x=xx(trade.entry);
 const end=closed?xx(trade.exit):xx(Math.min(INTEL_CANDLES.length-1,cursor-1));
 const entryY=yy(entry),stopY=yy(trade.stop),targetY=yy(trade.target);
 if(end>x){
  c.fillStyle='#45c99a19';c.fillRect(x,targetY,end-x,entryY-targetY);
  c.fillStyle='#f28b8b17';c.fillRect(x,entryY,end-x,stopY-entryY);
  line(c,[[x,entryY],[end,entryY]],C.blue+'b5',1.2);
  intelDashed(c,x,end,stopY,C.red+'c0',1.1);
  intelDashed(c,x,end,targetY,C.green+'de',1.3);
 }
}
function intelligenceChart(c,p,compact){
 const g=compact?INTEL_PLOT.compact:INTEL_PLOT.wide;
 // Historical context is already present. A linear playhead gives every
 // subsequent candle equal scroll distance; the extended chapter provides
 // about one tenth of a viewport per forming candle, instead of a burst.
 const n=INTEL_CANDLES.length,cursor=INTEL_HISTORY+(n-INTEL_HISTORY)*clamp((p-.02)/.86);
 const step=(g.right-g.left)/n;
 const xx=i=>g.left+(i+.5)*step;
 const yy=price=>g.top+(42520-price)*(g.priceBottom-g.top)/540;
 const forms=INTEL_CANDLES.map((d,i)=>intelCandleAt(d,clamp(cursor-i)));
 const stopHit=intelExitHit(INTEL_FIRST,forms,cursor),targetHit=intelExitHit(INTEL_NEXT,forms,cursor);
 const chart={g,cursor,n,xx,yy,forms,stopHit,targetHit};
 // A quiet price/volume lattice and a simple legend for position levels.
 for(const {price,label} of INTEL_TICKS){
  const y=yy(price);
  line(c,[[g.left,y],[g.right,y]],'#52677b41',.75);
  txt(c,label,g.axis,y,12,C.muted,500,'right');
 }
 for(let i=0;i<=n;i+=8){
  const x=g.left+i*step;
  line(c,[[x,g.top],[x,g.bottom]],'#52677b2e',.75);
 }
 line(c,[[g.left,g.priceBottom],[g.right,g.priceBottom]],'#52677b61',.75);
 line(c,[[g.left,g.bottom],[g.right,g.bottom]],'#52677b61',.75);
 const ly=g.top-13,legend=g.right-(compact?152:186),spacing=compact?50:61;
 line(c,[[legend,ly],[legend+15,ly]],C.blue+'b5',1.2);
 txt(c,'Entry',legend+18,ly,compact?10:12,C.muted,500);
 intelDashed(c,legend+spacing,legend+spacing+15,ly,C.red+'c0',1.1);
 txt(c,'SL',legend+spacing+18,ly,compact?10:12,C.red,500);
 intelDashed(c,legend+2*spacing,legend+2*spacing+15,ly,C.green+'de',1.3);
 txt(c,'TP',legend+2*spacing+18,ly,compact?10:12,C.green,500);
 intelPosition(c,chart,INTEL_FIRST,stopHit);
 intelPosition(c,chart,INTEL_NEXT,targetHit);
 forms.forEach((d,i)=>{
  const f=clamp(cursor-i);if(f<=0)return;
  const x=xx(i),openY=yy(d.open),closeY=yy(d.close);
  const top=Math.min(openY,closeY),height=Math.max(1.1,Math.abs(closeY-openY));
  const bullish=d.close>=d.open,color=bullish?'#45c99a':'#f08086';
  const wick=bullish?'#67d8af':'#f5a1a5';
  withOpacity(c,Math.min(1,f*4),()=>{
   line(c,[[x,yy(d.high)],[x,yy(d.low)]],wick,compact?.85:1.15);
   c.fillStyle=color;c.fillRect(x-g.body/2,top,g.body,height);
   c.strokeStyle=bullish?'#80ddb9':'#f6b3b6';c.lineWidth=.55;
   c.strokeRect(x-g.body/2+.28,top+.28,g.body-.56,Math.max(.54,height-.56));
   const vh=(g.bottom-g.priceBottom-5)*d.volume/INTEL_MAX_VOLUME;
   c.fillStyle=color+'46';c.fillRect(x-g.body/2,g.bottom-vh,g.body,vh);
  });
 });
 if(cursor>=INTEL_FIRST.entry+1){
  // First long is entered only after the rebound candle closes.
  const x=xx(INTEL_FIRST.entry),y=yy(INTEL_CANDLES[INTEL_FIRST.entry].close);
  circle(c,x,y,compact?3.1:4,C.green);
 }
 return chart;
}
function intelTradeAnnotations(c,chart,compact){
 const {g,cursor,xx,yy,forms,stopHit,targetHit}=chart;
 const x1=xx(INTEL_FIRST.exit),y1=yy(INTEL_FIRST.stop);
 const x2=xx(INTEL_NEXT.entry),y2=yy(INTEL_CANDLES[INTEL_NEXT.entry].close);
 const targetX=xx(INTEL_NEXT.exit),targetY=yy(INTEL_NEXT.target);
 const risk=INTEL_CANDLES[INTEL_FIRST.entry].close-INTEL_FIRST.stop;
 const reward=INTEL_NEXT.target-INTEL_CANDLES[INTEL_NEXT.entry].close;
 const label=(x,y,lx,color,title,detail,levels,a)=>{
  withOpacity(c,a,()=>{
   const r=compact?7:10;
   circle(c,x,y,r,null,color,compact?1.3:1.6);
   circle(c,x,y,compact?2.2:2.8,color);
   line(c,[[x,y+r],[x,g.bottom+5],[lx,g.labelY-13]],color+'8e',.9);
   txt(c,title,lx,g.labelY,compact?12:14,color,650,'center');
   txt(c,detail,lx,g.labelY+(compact?14:16),compact?10.5:12,C.muted,500,'center');
   txt(c,levels,lx,g.labelY+(compact?28:31),compact?9.5:11,C.muted,500,'center');
  });
 };
 // Mark the actual price touch. The later long requires its own confirmed
 // retest, stop and target, and it remains open until its TP is reached.
 if(stopHit)label(x1,y1,g.lhs,C.red,'Stopped · −'+risk+' pts','42,283 → 42,205','TP 42,403 · missed',
  clamp((INTEL_FIRST.stop-forms[INTEL_FIRST.exit].low+.4)/5));
 else if(cursor>=INTEL_FIRST.entry+1)label(xx(INTEL_FIRST.entry),yy(INTEL_CANDLES[INTEL_FIRST.entry].close),g.lhs,C.blue,'Long opened','42,283','SL 42,205 · TP 42,403',fade(cursor,INTEL_FIRST.entry+1,INTEL_FIRST.entry+1.7));
 if(cursor>=INTEL_NEXT.entry+1){
  if(targetHit){
   circle(c,x2,y2,compact?3.2:4.3,C.purple);
   label(targetX,targetY,g.rhs,C.green,'TP hit · +'+reward+' pts','Re-entry 42,302 → 42,432','SL 42,245 · target reached',
    clamp((forms[INTEL_NEXT.exit].high-INTEL_NEXT.target+.4)/5));
  }else label(x2,y2,g.rhs,C.purple,'Re-entry · retest held','42,302','SL 42,245 · TP 42,432',
   fade(cursor,INTEL_NEXT.entry+1,INTEL_NEXT.entry+1.7));
 }
 return {x1:g.lhs,x2:g.rhs};
}
function sceneIntelligence(c,p){
 backdrop(c,C.purple);
 txt(c,'Illustrative trading session',77,103,16,C.muted,550);
 const chart=intelligenceChart(c,p,false),reveal=chart.targetHit?fade(p,.82,.99):0;
 const {x1,x2}=intelTradeAnnotations(c,chart,false);
 withOpacity(c,reveal,()=>{
  curve(c,x1,415,383,441,35,C.purple+'9a',1.6);curve(c,x2,415,417,441,35,C.purple+'9a',1.6);
  ambient(c,400,490,180,C.purple);
  round(c,104,446,592,114,18,'#232e3d',C.purple+'85');diamond(c,139,476,12,C.purple);txt(c,'CONTEXTUAL REFLECTION',162,475,12,C.purple,650);
  txt(c,'What changed before the next entry?',139,514,24,C.text,600);
  txt(c,'A question, not a diagnosis.',139,541,14,C.muted,500);
 });
}

// Mobile compositions use native, readable label sizes rather than shrinking desktop artwork.
function mobileConnect(c,p){
 ambient(c,210,234,220,C.blue,420,475);
 round(c,30,91,360,117,15,C.card,'#395568');lock(c,56,115,.85);txt(c,'Read-only API key',80,115,17,C.text,650);
 mark(c,57,192,'View permission only',C.blue);
 clipboardDemo(c,p,89,9,242,62,49,135,322,38,true);
 const q=fade(p,.43,.77),est=fade(p,.76,.96);line(c,[[210,208],[210,257]],C.blue+'66',1.5);if(q>0&&q<1)glow(c,210,208+49*q,4,C.action);
 circle(c,210,315,75,null,C.blue+'28');circle(c,210,315,61,null,C.blue+'70');circle(c,210,315,45,'#192e3d',C.blue+'80',1.3);brand(c,210,315,.72);
 withOpacity(c,fade(p,.43,.58)*(1-est),()=>{arc(c,210,315,75,-Math.PI/2,-Math.PI/2+TAU*q,C.action,2.5);txt(c,'Verifying access…',210,445,14,C.action,600,'center')});
 txt(c,'TaliTrade',210,415,19,C.text,650,'center');withOpacity(c,est,()=>{circle(c,256,271,18,'#23453d',C.green,1.5);check(c,256,271,C.green,.83);txt(c,'Connected',210,445,14,C.green,600,'center')});
}
function mobileSync(c,p){
 ambient(c,210,244,220,C.blue,420,475);
 const q=fade(p,.08,.78),r=fade(p,.50,.94);
 for(const [i,x] of [110,310].entries()){
  line(c,[[x,146],[x,171],[210,171],[210,191]],C.blue+'50',1.5);
  for(let j=0;j<3;j++){const k=fade(p,.10+i*.08+j*.09,.39+i*.08+j*.09);
   if(k>0&&k<1){let xx=x,yy=146,dist=k*145;if(dist<25)yy+=dist;else if(dist<125){yy=171;xx=x+(210-x)*(dist-25)/100}else{xx=210;yy=171+dist-125}glow(c,xx,yy,3.4,C.action,Math.sin(Math.PI*k)*.8+.2)}}
 }
 ACCOUNTS.forEach((n,i)=>accountCard(c,n,i,p,20+i*200,16,180,130,true));
 circle(c,210,253,62,null,C.blue+'37');circle(c,210,253,50,null,C.blue+'7a');circle(c,210,253,37,'#1b3545',C.blue+'66');brand(c,210,253,.62);arc(c,210,253,62,-Math.PI/2,-Math.PI/2+TAU*q,C.blue,2.7);
 withOpacity(c,fade(p,.85,.99),()=>{circle(c,250,214,15,'#23453d',C.green,1.2);check(c,250,214,C.green,.7)});
 line(c,[[210,315],[210,337],[110,337],[110,354]],C.blue+'50',1.5);line(c,[[210,337],[310,337],[310,354]],C.blue+'50',1.5);
 for(let j=0;j<3;j++){const k=fade(p,.46+j*.08,.74+j*.08);if(k>0&&k<1){glow(c,210-100*k,337,3,C.action);glow(c,210+100*k,337,3,C.action)}}
 metricCard(c,20,354,180,72,'Combined balance',152480,fade(p,.50,.84));
 metricCard(c,220,354,180,72,'Combined equity',152380,fade(p,.57,.92));
 txt(c,r>.98?'2 accounts synced · 128 trades imported':q>.5?'Importing account data…':'Discovering accounts…',210,453,13,r>.98?C.green:C.action,600,'center');
}
function mobileGuardian(c,p){
 ambient(c,210,227,207,C.amber,420,475);const q=fade(p,.03,.85),x=210,y=212,R=137,a=Math.PI*.75,b=Math.PI*2.25;
 circle(c,x,y,164,null,C.amber+'20');circle(c,x,y,150,null,C.line,1.2);
 arc(c,x,y,R,a,b,C.line,11);arc(c,x,y,R,a,a+(b-a)*.82*q,C.amber,11);
 shield(c,x,y-75,.60,C.action);txt(c,'DAILY LOSS',x,y-24,14,C.muted,650,'center');txt(c,'$'+Math.round(2500-2050*q).toLocaleString('en-US'),x,y+23,48,C.text,650,'center');txt(c,'remaining',x,y+65,16,C.muted,550,'center');
 txt(c,'$2,500 allowance',x,396,15,C.muted,550,'center');withOpacity(c,fade(p,.55,.92),()=>{round(c,93,418,234,36,18,'#3b332c','#93582f');txt(c,'82% of allowance used',210,436,14,C.amber,650,'center')});
}
function mobileDiscipline(c,p){
 ambient(c,210,230,210,C.gold,420,475);const q=fade(p,.03,.88),x=210,y=232,r=109;
 circle(c,x,y,130,null,C.gold+'25');circle(c,x,y,r,null,C.line,2);arc(c,x,y,r,-Math.PI/2,-Math.PI/2+TAU*.75*q,C.gold,4);circle(c,x,y,75,'#202d38',C.gold+'39');
 txt(c,'Daily routine',x,y-25,15,C.muted,550,'center');txt(c,Math.floor(3*q+.001)+' / 4',x,y+12,36,C.text,650,'center');txt(c,'complete',x,y+42,13,C.gold,550,'center');
 const points=[[-Math.PI/2,'Prepare',210,75,'center'],[0,'Plan',354,232,'left'],[Math.PI/2,'Learn',210,392,'center'],[Math.PI,'Reflect',66,232,'right']];
 points.forEach(([a,s,tx,ty,align],i)=>{const xx=x+r*Math.cos(a),yy=y+r*Math.sin(a),done=i<3&&q>=(i+1)/3-.005;circle(c,xx,yy,17,'#273641',done?C.gold:'#657486',1.5);if(done)check(c,xx,yy,C.gold,.8);else circle(c,xx,yy,3,i===3?C.muted:C.gold);txt(c,s,tx,ty,15,done?C.text:C.muted,650,align)});
 txt(c,'Observation days count too.',210,443,15,C.muted,550,'center');
}
function mobileIntelligence(c,p){
 ambient(c,210,240,216,C.purple,420,475);
 txt(c,'Illustrative trading session',24,49,15,C.muted,550);
 const chart=intelligenceChart(c,p,true),r=chart.targetHit?fade(p,.82,.99):0;
 const {x1,x2}=intelTradeAnnotations(c,chart,true);
 withOpacity(c,r,()=>{line(c,[[x1,306],[210,324],[x2,306]],C.purple+'79',1.5);round(c,22,335,376,111,16,'#232e3d',C.purple+'85');txt(c,'CONTEXTUAL REFLECTION',39,359,12,C.purple,650);txt(c,'What changed before',39,389,20,C.text,650);txt(c,'the next entry?',39,413,20,C.text,650);txt(c,'A question, not a diagnosis.',39,433,12,C.muted)});
}
const mobile=[mobileConnect,mobileSync,mobileGuardian,mobileDiscipline,mobileIntelligence];
const list=[sceneConnect,sceneSync,sceneGuardian,sceneDiscipline,sceneIntelligence];
function draw(ctx,width,height,index,p,alpha=1,compact=false){
 ctx.save();
 const w=compact?420:W,h=compact?475:H,s=Math.min(width/w,height/h);ctx.translate((width-w*s)/2,(height-h*s)/2);ctx.scale(s,s);
 ctx.globalAlpha*=alpha;(compact?mobile:list)[Math.max(0,Math.min(index,4))](ctx,clamp(p));
 ctx.restore();
}
// Scroll-only accent layer. It does not change balances, alerts, levels,
// candlesticks or task states. Direction follows the same signed playhead.
function drawMotion(ctx,width,height,index,phase,strength,compact,direction){
 if(strength<=0)return;
 const w=compact?420:W,h=compact?475:H,s=Math.min(width/w,height/h);
 ctx.save();ctx.translate((width-w*s)/2,(height-h*s)/2);ctx.scale(s,s);
 ctx.globalAlpha*=clamp(strength);
 const ring=(x,y,r,color,turn,offset,length=.72)=>{
  const a=phase*TAU*turn+offset,segments=8;
  for(let j=0;j<segments;j++){
   const b=a-direction*length*j/segments,e=a-direction*length*(j+1)/segments;
   withOpacity(ctx,(1-j/segments)**2*.75,()=>arc(ctx,x,y,r,Math.min(b,e),Math.max(b,e),color,2.2));
  }
  // Small luminous leading edge; no new marker or financial signal.
  circle(ctx,x+Math.cos(a)*r,y+Math.sin(a)*r,2.5,color);
 };
 const pulse=(point,offset,turn=1)=>{
  const q=((phase*turn+offset)%1+1)%1;
  const head=point(q),tail=point(clamp(q-direction*.09));
  withOpacity(ctx,Math.sin(Math.PI*q)*.68,()=>{
   line(ctx,[tail,head],C.action+'8a',1.6);
   circle(ctx,head[0],head[1],2.3,C.action);
  });
 };
 if(index===0){
  pulse(t=>compact?[210,208+49*t]:bez(340,305,537,305,58,t),.3,1.2);
  ring(compact?210:612,compact?315:305,compact?75:124,C.action,1.25,-.8);
  ring(compact?210:612,compact?315:305,compact?61:101,C.blue,.95,2.1,.49);
 }else if(index===1){
  if(compact){
   pulse(t=>t<.25?[110,146+100*t]:t<.8?[110+100*(t-.25)/.55,171]:[210,171+100*(t-.8)],.07,1.1);
   pulse(t=>t<.2?[210,315+110*t]:t<.84?[210+100*(t-.2)/.64,337]:[310,337+17*(t-.84)/.16],.55,.93);
  }else{
   pulse(t=>bez(254,171,342,290,46,t),.07,1.1);
   pulse(t=>bez(458,290,551,418,48,t),.55,.93);
  }
  ring(compact?210:400,compact?253:290,compact?62:111,C.action,1.28,-1.1);
  ring(compact?210:400,compact?253:290,compact?50:87,C.blue,.93,2.4,.5);
 }else if(index===2){
  // Stay on the decorative outside rim, separate from the allowance meter.
  ring(compact?210:405,compact?212:286,compact?164:188,C.amber,1.1,-1.25);
 }else if(index===3){
  ring(compact?210:400,compact?232:280,compact?130:191,C.gold,1.14,-1.35);
 }else{
  // A soft scanning light on the chart lattice, never a trade marker.
  const {left,right,top,bottom}=compact?INTEL_PLOT.compact:INTEL_PLOT.wide;
  const travel=(phase*.72%1+1)%1,head=left+(right-left)*travel;
  ctx.globalAlpha*=Math.sin(Math.PI*travel);
  const tail=head-direction*(compact?45:80),lo=Math.max(left,Math.min(head,tail)),hi=Math.min(right,Math.max(head,tail));
  if(hi>lo){
   const g=ctx.createLinearGradient(lo,0,hi,0);
   // Fade both edges, with the brightest point toward scroll direction.
   g.addColorStop(0,'#b6a5e900');
   g.addColorStop(direction>0?.72:.28,'#b6a5e91c');
   g.addColorStop(1,'#b6a5e900');
   ctx.fillStyle=g;ctx.fillRect(lo,top,hi-lo,bottom-top);
  }
 }
 ctx.restore();
}
root.TaliStory={draw,drawMotion,colors:C,clamp,ease};
})(typeof window!=='undefined'?window:globalThis);


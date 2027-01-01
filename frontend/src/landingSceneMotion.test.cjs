const test=require('node:test');
test('reversible scene playback, resize and momentum',()=>{
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../public/landing/story.js'),'utf8');
const art=fs.readFileSync(path.join(__dirname,'../public/landing/scenes.js'),'utf8');
const css=fs.readFileSync(path.join(__dirname,'../public/landing/style.css'),'utf8');
const finalHeight=Number(/\.film \.chapter:last-child\{min-height:calc\(([0-9.]+) \* var\(--stage-h\)\)\}/.exec(css)[1]);
assert.ok(finalHeight>=3.5,'the final replay has a substantially longer scroll timeline');
const holdOffset=finalHeight-1.03;
function run(hz,width=1440,height=900,density=1){
 let time=0,frame=0,pending=new Map(),sceneState=null,frames=0,motionFrames=0,accentState=null,enabled=false,vis,layout,media={},events={},devents={},copies=[];
 const ctx={clearRect(){},setTransform(){}};
 const accent={width:300,height:150,style:{},getContext:()=>({...ctx,clearRect(){accentState=null}}),setAttribute(){} };
 const canvas={parentElement:{appendChild(){}},width:300,height:150,style:{},getContext:()=>ctx,getBoundingClientRect:()=>({width:width*.65,height:height*.9})};
 const layer={clientHeight:height,appendChild(el){copies.push(el)}},stage={getBoundingClientRect:()=>({height}),querySelector:()=>layer};
 const hero={};const journey={getBoundingClientRect:()=>({top:1000-s.scrollY,bottom:1000+(4.8+finalHeight)*height-s.scrollY}),querySelector:()=>stage,querySelectorAll:()=>chapters};
 const chapters=Array.from({length:5},(_,i)=>({classList:['chapter','chapter'+i],getBoundingClientRect:()=>({top:1000+i*height*1.2-s.scrollY,height:height*(i===4?finalHeight:1.2)}),querySelector:()=>({cloneNode:()=>({classList:{add(){}},querySelectorAll:()=>[],style:{},scrollHeight:200})})}));
 const document={createElement:()=>accent,hidden:false,documentElement:{classList:{toggle(k,v){enabled=v},remove(){enabled=false}}},querySelector:sel=>sel==='.journey'?journey:hero,getElementById:()=>canvas,addEventListener(k,cb){devents[k]=cb},fonts:{ready:{then(){}}}};
 const s={document,CanvasRenderingContext2D:class{},innerHeight:height,CSS:{supports:()=>true},Math,console,scrollY:0,innerWidth:width,devicePixelRatio:density,performance:{now:()=>time},matchMedia(q){return media[q]??=( {matches:false,addEventListener(_k,f){this.listener=f}})},ResizeObserver:class{constructor(f){layout=f}observe(){}},IntersectionObserver:class{constructor(f){vis=f}observe(){}},Event:class{constructor(type){this.type=type}},requestAnimationFrame(f){pending.set(++frame,f);return frame},cancelAnimationFrame(n){pending.delete(n)},addEventListener(k,f){events[k]=f},dispatchEvent(){}};
 s.window=s;vm.createContext(s);vm.runInContext(art,s);
 s.TaliStory.draw=(ctx,w,h,scene,progress,alpha,compact)=>{frames++;sceneState={scene,progress,w,h,compact}; assert(progress>=0&&progress<=1);assert(alpha===1);assert(scene>=0&&scene<5);assert(Number(canvas.style.opacity)>=.15);assert.equal(copies.filter(el=>el.style.visibility==='visible').length,1);assert.equal(copies[scene].style.opacity,canvas.style.opacity);};
 s.TaliStory.drawMotion=(_ctx,w,h,scene,phase,strength,compact,direction)=>{motionFrames++;accentState={scene,phase,strength,direction};assert(strength>0&&strength<=1);assert(direction===1||direction===-1);};
 vm.runInContext(source,s);vis([{isIntersecting:true}]);assert(enabled);
 function step(ms){const end=time+ms;while(time<end){time=Math.min(end,time+1000/hz);let fs=[...pending];pending.clear();for(const [,fn] of fs)fn(time)}}
 function scroll(y,ms=1000){s.scrollY=y;events.scroll();step(ms);if(ms>=1000){assert(!pending.size,'idle frame cancellation');assert.equal(Number(canvas.style.opacity),1);assert.equal(canvas.style.transform,'none');assert.equal(accentState,null,'no residual accent')}return {...sceneState}}
 const targets=Array.from({length:5},(_,i)=>1000+i*height*1.2+height*(i===4?.05:.25));
 const fw=targets.map((y,i)=>{let v=scroll(y);assert.equal(v.scene,i);assert(v.progress>0&&v.progress<1);return v});
 // At the last completed hold, reverse immediately moves even though the
 // art's data remains on its readable completed frame. No unnecessary redraw.
 scroll(1000+4*height*1.2+holdOffset*height);let count=frames;
 let rest=sceneState;assert.equal(rest.scene,4);assert.equal(rest.progress,1);
 scroll(1000+4*height*1.2+(holdOffset-.13)*height,80);
 assert.match(canvas.style.transform,/translateY\([1-9]/,'reverse glide at completed hold');
 assert.equal(frames,count,'completed hold avoids base repaint');assert.equal(accentState.direction,-1,'accent reverses during completed hold');
 assert(accentState.strength>0,'visible accent');
 scroll(1000+4*height*1.2+holdOffset*height);
 assert.equal(canvas.style.transform,'none');
 // Simulate async Safari momentum advancing scrollY between delivered events.
 events.touchend();let previousPhase;
 for(let n=1;n<=19;n++){
   s.scrollY=1000+4*height*1.2+(holdOffset-n*.012)*height;
   step(32);
   assert(accentState && accentState.direction===-1);
   if(previousPhase!==undefined)assert(accentState.phase<previousPhase);
   previousPhase=accentState.phase;
 }
 step(1000);assert(!pending.size);assert.equal(accentState,null);

 let end=scroll(100000);assert.equal(end.scene,4);assert(Math.abs(end.progress-1)<1e-10);
 for(let i=4;i>=0;i--)assert.deepEqual(scroll(targets[i]),fw[i]);
 // Mid-transition reversals with uneven inter-frame spacing.
 let seed=123498;const rnd=()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/4294967296);
 for(let i=0;i<200;i++){scroll(1000+rnd()*height*(4.8+finalHeight),10+rnd()*90)}
 assert.deepEqual(scroll(targets[2]),fw[2]);
 scroll(targets[4],50);vis([{isIntersecting:false}]);assert.equal(pending.size,0);scroll(1200,35);vis([{isIntersecting:true}]);scroll(1200);assert.equal(sceneState.scene,0);assert.equal(canvas.style.transform,'none');
 scroll(targets[4],50);document.hidden=true;devents.visibilitychange();assert.equal(pending.size,0);s.scrollY=targets[1];document.hidden=false;devents.visibilitychange();assert.deepEqual(sceneState,fw[1]);
 s.devicePixelRatio=2;media['(resolution: '+density+'dppx)'].listener();assert.equal(canvas.width,Math.round(width*.65*Math.min(2,1400/(width*.65))));
 media['(prefers-reduced-motion: reduce)'].matches=true;media['(prefers-reduced-motion: reduce)'].listener();assert(!enabled);assert.equal(pending.size,0);
 console.log('PASS',hz+'Hz',width+'x'+height, frames,'base frames,',motionFrames,'accent frames; 200 randomized reversals and silent native momentum');
}
for(const hz of [30,60,120])for(const [w,h,d] of [[1440,900,1],[768,1024,2],[430,932,2]])run(hz,w,h,d);

});


test('Intelligence chart shares deterministic OHLC visuals and aligned annotations across layouts',()=>{
 const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
 const dir=path.join(__dirname,'../public/landing');
 const sandbox={};vm.createContext(sandbox);
 const fixtureSource=fs.readFileSync(path.join(dir,'scenes.js'),'utf8').replace('root.TaliStory={','root.intelFixture={data:INTEL_CANDLES,trades:[INTEL_FIRST,INTEL_NEXT]};\nroot.TaliStory={');
 vm.runInContext(fixtureSource,sandbox);
 const candleColors=['#45c99a','#f08086'];
 function capture(p,compact){
  const bodies=[],volumes=[],labels=[],rings=[],wicks=[],risks=[],rewards=[],stack=[];
  const gradient={addColorStop(){}};
  let point,segment;
  const ctx={globalAlpha:1,fillStyle:'',strokeStyle:'',
   save(){stack.push([this.globalAlpha,this.fillStyle,this.strokeStyle])},
   restore(){[this.globalAlpha,this.fillStyle,this.strokeStyle]=stack.pop()},
   beginPath(){point=null;segment=[]},moveTo(x,y){segment.push({x,y})},lineTo(x,y){segment.push({x,y})},closePath(){},roundRect(){},bezierCurveTo(){},translate(){},scale(){},
   createRadialGradient:()=>gradient,createLinearGradient:()=>gradient,fill(){},
   arc(x,y,r){point={x,y,r}},
   stroke(){if(this.globalAlpha<=0)return;if(point)rings.push({...point,color:this.strokeStyle});if(['#67d8af','#f5a1a5'].includes(this.strokeStyle))wicks.push(segment)},
   strokeRect(){},
   fillRect(x,y,w,h){
    if(this.globalAlpha<=0)return;
    if(candleColors.includes(this.fillStyle))bodies.push({x,y,w,h,color:this.fillStyle});
    if(this.fillStyle==='#f28b8b17')risks.push({x,y,w,h});
    if(this.fillStyle==='#45c99a19')rewards.push({x,y,w,h});
    if(candleColors.some(color=>color+'46'===this.fillStyle))volumes.push({x,y,w,h,color:this.fillStyle});
   },
   fillText(text,x,y){if(this.globalAlpha>0)labels.push({text,x,y})}
  };
  sandbox.TaliStory.draw(ctx,compact?420:800,compact?475:610,4,p,1,compact);
  return {bodies,volumes,labels,rings,wicks,risks,rewards};
 }
 for(const compact of [false,true]){
  const end=capture(1,compact),start=capture(0,compact);
  assert.equal(start.bodies.length,8,'historical bars provide context before live-style replay');
  assert.equal(end.bodies.length,32);assert.equal(end.volumes.length,32);assert.equal(end.wicks.length,32);
  assert.equal(end.labels.filter(l=>/^42,\d{3}$/.test(l.text)).length,6);
  assert.equal(end.labels.find(l=>l.text==='Illustrative trading session').text,'Illustrative trading session');
  assert.ok(end.labels.some(l=>l.text==='A question, not a diagnosis.'));
  let previous=0;
  for(let i=0;i<=100;i++){
   const frame=capture(i/100,compact);
   assert.ok(frame.bodies.length>=previous,'candles must reveal monotonically');
   previous=frame.bodies.length;
   if(frame.labels.some(l=>l.text==='Stopped · −78 pts'))assert.ok(frame.bodies.length>16,'stop cannot appear ahead of its price touch');
   if(frame.labels.some(l=>l.text==='Re-entry · retest held'))assert.ok(frame.bodies.length>24,'re-entry cannot precede its confirmed candle');
   if(frame.labels.some(l=>l.text==='TP hit · +130 pts'))assert.ok(frame.bodies.length>29,'TP cannot appear ahead of its price touch');
  }
  for(let i=0;i<end.bodies.length;i++){
   const b=end.bodies[i],v=end.volumes[i];
   assert.ok(b.h>0&&v.h>0);
   assert.equal(v.x,b.x);assert.equal(v.w,b.w);
   assert.equal(v.color,b.color+'46');
   const [high,low]=end.wicks[i];assert.equal(high.x,b.x+b.w/2);assert.equal(low.x,high.x);
   assert.ok(high.y<b.y&&low.y>b.y+b.h,'wick spans the candle body');
   if(i)assert.ok(b.x>end.bodies[i-1].x+end.bodies[i-1].w);
  }
  const cursorToP=cursor=>.02+(cursor-8)*.86/24;
  const early=capture(cursorToP(8.14),compact),late=capture(cursorToP(8.70),compact);
  assert.equal(early.bodies.length,9);assert.equal(late.bodies.length,9);
  assert.deepEqual(early.bodies.slice(0,8),late.bodies.slice(0,8),'completed bars remain fixed while current forms');
  assert.equal(early.bodies[8].color,'#45c99a','the initially bullish intrabar move grows above open');
  assert.equal(late.bodies[8].color,'#f08086','the same developing bar can reverse colour');
  assert.ok(late.wicks[8][1].y>early.wicks[8][1].y,'the low extends only after price visits it');
  assert.ok(late.volumes[8].h>early.volumes[8].h,'forming volume accumulates');
  const preStop=capture(cursorToP(16.20),compact),afterStop=capture(cursorToP(16.70),compact);
  assert.ok(preStop.labels.some(l=>l.text==='Long opened'));
  assert.ok(!preStop.labels.some(l=>l.text==='Stopped · −78 pts'));
  assert.ok(afterStop.labels.some(l=>l.text==='Stopped · −78 pts'));
  assert.ok(!afterStop.labels.some(l=>l.text==='Re-entry · retest held'));
  assert.ok(!capture(cursorToP(24.8),compact).labels.some(l=>l.text==='Re-entry · retest held'));
  assert.ok(capture(cursorToP(25.6),compact).labels.some(l=>l.text==='Re-entry · retest held'));
  assert.ok(end.labels.some(l=>l.text==='42,283 → 42,205'));
  assert.ok(end.labels.some(l=>l.text==='TP 42,403 · missed'));
  assert.ok(end.labels.some(l=>l.text==='Re-entry 42,302 → 42,432'));
  assert.ok(end.labels.some(l=>l.text==='TP hit · +130 pts'));
  assert.ok(capture(cursorToP(25.6),compact).labels.some(l=>l.text==='SL 42,245 · TP 42,432'));
  const preTarget=capture(cursorToP(29.20),compact),afterTarget=capture(cursorToP(29.70),compact);
  assert.ok(preTarget.labels.some(l=>l.text==='Re-entry · retest held'));
  assert.ok(!preTarget.labels.some(l=>l.text==='TP hit · +130 pts'));
  assert.ok(afterTarget.labels.some(l=>l.text==='TP hit · +130 pts'));
  assert.ok(!afterTarget.labels.some(l=>l.text==='Re-entry · retest held'));
  assert.equal(end.risks.length,2,'first stop and later independent trade show separate risk regions');
  assert.equal(end.rewards.length,2,'both entries show independent reward regions');
  const tick=price=>end.labels.find(l=>l.text===price.toLocaleString('en-US')).y;
  const yAt=price=>tick(42400)+(42400-price)*(tick(42300)-tick(42400))/100;
  for(const [index,price,color] of [[16,42205,'#f28b8b'],[29,42432,'#4dcd8a']]){
   const b=end.bodies[index],x=b.x+b.w/2;
   assert.ok(end.rings.some(r=>r.x===x&&r.color===color&&Math.abs(r.y-yAt(price))<1e-7),'marker follows the actual price and bar');
  }
  assert.ok(Math.abs(end.risks[0].y-yAt(42283))<1e-7);
  assert.ok(Math.abs(end.risks[0].y+end.risks[0].h-yAt(42205))<1e-7);
  assert.ok(Math.abs(end.risks[1].y-yAt(42302))<1e-7);
  assert.ok(Math.abs(end.risks[1].y+end.risks[1].h-yAt(42245))<1e-7);
  for(const [i,entry,target,exit] of [[0,42283,42403,16],[1,42302,42432,29]]){
   assert.ok(Math.abs(end.rewards[i].y-yAt(target))<1e-7);
   assert.ok(Math.abs(end.rewards[i].y+end.rewards[i].h-yAt(entry))<1e-7);
   const b=end.bodies[exit];assert.ok(Math.abs(end.rewards[i].x+end.rewards[i].w-(b.x+b.w/2))<1e-7,'position stops extending when closed');
  }
  assert.deepEqual(capture(.42,compact),capture(.42,compact),'seek is deterministic');
  const image=fs.readFileSync(path.join(dir,compact?'mobile-4.png':'scene-4.png'));
  assert.equal(image.readUInt32BE(16),compact?420:800);
  assert.equal(image.readUInt32BE(20),compact?475:610);
 }
 assert.deepEqual(capture(1,false).bodies.map(b=>b.color),capture(1,true).bodies.map(b=>b.color));
 const {data,trades}=sandbox.intelFixture;
 for(const trade of trades){
  const beforehand=data.slice(trade.entry+1,trade.exit);
  assert.ok(beforehand.every(d=>d.low>trade.stop&&d.high<trade.target),'no earlier SL or TP touch');
  assert.ok(trade.outcome==='stop'?data[trade.exit].low<=trade.stop&&data[trade.exit].high<trade.target:data[trade.exit].high>=trade.target&&data[trade.exit].low>trade.stop);
 }
 assert.ok(data[6].high-data[0].low>300,'context has a substantial upswing');
 assert.ok(data[6].high-data[17].low>300,'market structure has a substantial selloff');
 assert.ok(data[29].high-data[17].low>400,'recovery has a substantial rally to target');
});

test('Intelligence scroll accent has soft edges in both directions',()=>{
 const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
 const sandbox={};vm.createContext(sandbox);
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../public/landing/scenes.js'),'utf8'),sandbox);
 for(const compact of [false,true])for(const direction of [-1,1]){
  const stops=[],bounds=[];
  const c={globalAlpha:1,save(){},restore(){},translate(){},scale(){},
   createLinearGradient(){return{addColorStop:(offset,color)=>stops.push([offset,color])}},
   fillRect(...rect){bounds.push(rect)}
  };
  sandbox.TaliStory.drawMotion(c,compact?420:800,compact?475:610,4,.5,1,compact,direction);
  assert.equal(stops.length,3);
  assert.deepEqual(stops[0],[0,'#b6a5e900']);assert.deepEqual(stops[2],[1,'#b6a5e900']);
  assert.equal(stops[1][0],direction>0?.72:.28);
  assert.equal(bounds.length,1);
  assert.ok(bounds[0][0]>=(compact?22:76));
  assert.ok(bounds[0][0]+bounds[0][2]<=(compact?354:696));
 }
});

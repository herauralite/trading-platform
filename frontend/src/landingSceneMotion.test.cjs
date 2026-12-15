const test=require('node:test');
test('reversible scene playback, resize and momentum',()=>{
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../public/landing/story.js'),'utf8');
const art=fs.readFileSync(path.join(__dirname,'../public/landing/scenes.js'),'utf8');
function run(hz,width=1440,height=900,density=1){
 let time=0,frame=0,pending=new Map(),sceneState=null,frames=0,motionFrames=0,accentState=null,enabled=false,vis,layout,media={},events={},devents={},copies=[];
 const ctx={clearRect(){},setTransform(){}};
 const accent={width:300,height:150,style:{},getContext:()=>({...ctx,clearRect(){accentState=null}}),setAttribute(){} };
 const canvas={parentElement:{appendChild(){}},width:300,height:150,style:{},getContext:()=>ctx,getBoundingClientRect:()=>({width:width*.65,height:height*.9})};
 const layer={clientHeight:height,appendChild(el){copies.push(el)}},stage={getBoundingClientRect:()=>({height}),querySelector:()=>layer};
 const hero={};const journey={getBoundingClientRect:()=>({top:1000-s.scrollY,bottom:1000+6.32*height-s.scrollY}),querySelector:()=>stage,querySelectorAll:()=>chapters};
 const chapters=Array.from({length:5},(_,i)=>({classList:['chapter','chapter'+i],getBoundingClientRect:()=>({top:1000+i*height*1.2-s.scrollY,height:height*(i===4?1.52:1.2)}),querySelector:()=>({cloneNode:()=>({classList:{add(){}},querySelectorAll:()=>[],style:{},scrollHeight:200})})}));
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
 scroll(1000+4*height*1.2+1.25*height);let count=frames;
 let rest=sceneState;assert.equal(rest.scene,4);assert.equal(rest.progress,1);
 scroll(1000+4*height*1.2+1.10*height,80);
 assert.match(canvas.style.transform,/translateY\([1-9]/,'reverse glide at completed hold');
 assert.equal(frames,count,'completed hold avoids base repaint');assert.equal(accentState.direction,-1,'accent reverses during completed hold');
 assert(accentState.strength>0,'visible accent');
 scroll(1000+4*height*1.2+1.25*height);
 assert.equal(canvas.style.transform,'none');
 // Simulate async Safari momentum advancing scrollY between delivered events.
 events.touchend();let previousPhase;
 for(let n=1;n<=19;n++){
   s.scrollY=1000+4*height*1.2+(1.25-n*.012)*height;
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
 for(let i=0;i<200;i++){scroll(1000+rnd()*height*7,10+rnd()*90)}
 assert.deepEqual(scroll(targets[2]),fw[2]);
 scroll(targets[4],50);vis([{isIntersecting:false}]);assert.equal(pending.size,0);scroll(1200,35);vis([{isIntersecting:true}]);scroll(1200);assert.equal(sceneState.scene,0);assert.equal(canvas.style.transform,'none');
 scroll(targets[4],50);document.hidden=true;devents.visibilitychange();assert.equal(pending.size,0);s.scrollY=targets[1];document.hidden=false;devents.visibilitychange();assert.deepEqual(sceneState,fw[1]);
 s.devicePixelRatio=2;media['(resolution: '+density+'dppx)'].listener();assert.equal(canvas.width,Math.round(width*.65*Math.min(2,1400/(width*.65))));
 media['(prefers-reduced-motion: reduce)'].matches=true;media['(prefers-reduced-motion: reduce)'].listener();assert(!enabled);assert.equal(pending.size,0);
 console.log('PASS',hz+'Hz',width+'x'+height, frames,'base frames,',motionFrames,'accent frames; 200 randomized reversals and silent native momentum');
}
for(const hz of [30,60,120])for(const [w,h,d] of [[1440,900,1],[768,1024,2],[430,932,2]])run(hz,w,h,d);

});

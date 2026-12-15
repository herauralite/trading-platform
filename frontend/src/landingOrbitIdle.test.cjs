const test=require('node:test'),crypto=require('node:crypto');
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../public/landing/orbit.js'),'utf8');
const baseline=fs.readFileSync(path.join(__dirname,'fixtures/landing-orbit-original.txt'),'utf8');
function runtime(src,{reduced=false,canvasContext=null,random=()=>.4321}={}){
 const callbacks={},docEvents={},mqEvents={},frames=new Map();
 let id=0,clock=0,observer,paintCount=0,routePoints=[],stars=[];
 const grad={addColorStop(){}};
 const ctx=canvasContext||new Proxy({},{
  get(o,k){if(k==='createRadialGradient'||k==='createLinearGradient')return ()=>grad;if(k==='clearRect')return ()=>{paintCount++;routePoints=[]};return o[k]??(()=>{})},
  set(o,k,v){o[k]=v;return true}
 });
 const canvas={width:0,height:0,clientWidth:800,clientHeight:650,parentElement:{},getContext:()=>ctx,getBoundingClientRect:()=>({width:800,height:650}),addEventListener(k,f){callbacks['canvas:'+k]=f}};
 const document={hidden:false,querySelector:()=>canvas,addEventListener(k,f){docEvents[k]=f},documentElement:{classList:{add(){}}}};
 const mq={matches:reduced,addEventListener(k,f){mqEvents[k]=f}};
 const deterministicMath=Object.create(Math);deterministicMath.random=random;
 const s={Math:deterministicMath,window:{addEventListener(k,f){callbacks[k]=f}},document,matchMedia:()=>mq,devicePixelRatio:1,scrollY:0,
 requestAnimationFrame(f){frames.set(++id,f);return id;},cancelAnimationFrame(i){frames.delete(i)},
 ResizeObserver:class{constructor(f){}observe(){}},
 IntersectionObserver:class{constructor(f){observer=f;}observe(){}},
 __route(x,y,q,i){routePoints.push([x,y,q,i])}
 };
 // Inject observation only into the test copy, not the delivered runtime.
 const isNew=src.includes('ambientTime');
 const expose=`globalThis.inspect=()=>({t,speed,input,meteors:JSON.parse(JSON.stringify(meteors)),visible,\n ${isNew?'ambientTime,idleDirection,idleMeteorIn,':''} frame,last});globalThis.__advance=(dt,v)=>{input=v;advance(dt);};globalThis.__paint=paint;`;
 const testSrc=src.replace('  resize();\n  // Reveal',expose+'\n  resize();\n  // Reveal').replace('light(...point(q),route.headSize,.68);','globalThis.__route(...point(q),q,i);light(...point(q),route.headSize,.68);');
 vm.createContext(s);vm.runInContext(testSrc,s);
 function step(hz,n=1){for(let j=0;j<n;j++){clock+=1000/hz;const f=[...frames.values()];frames.clear();f.forEach(fn=>fn(clock));}}
 return {s,step,read:()=>s.inspect(),points:()=>routePoints.slice(),paintCount:()=>paintCount,frames:()=>frames.size,visible(v){observer([{intersectionRatio:v?1:0}]);},scroll(v){s.scrollY=v;callbacks.scroll();},hidden(v){document.hidden=v;docEvents.visibilitychange();},setPreference(v){mq.matches=v},deliverChange(){mqEvents.change()},reduce(v){mq.matches=v;mqEvents.change();}};
}
// The original signed scroll integrator and scroll meteor state must remain
// bit-for-bit identical under active scroll impulses at multiple frame rates.
test('scroll physics and scroll meteors match the original approved runtime exactly',()=>{
assert.equal(crypto.createHash('sha256').update(baseline).digest('hex'),'7fe5ee6d50ab7394c205e20e554b5ef54f32392abac03c7d5d977370fd3c3c82');
for(const hz of [30,60,120]){
 const old=runtime(baseline),n=runtime(source);
 for(let k=0;k<600;k++){
  const dy=(Math.sin(k*.173)*41 + Math.cos(k*.073)*13) || .01;
  old.s.__advance(1/hz,dy);n.s.__advance(1/hz,dy);
  assert.equal(n.read().speed,old.read().speed,'scroll velocity changed');
  assert.equal(n.read().t,old.read().t,'scroll angular displacement changed');
  assert.equal(JSON.stringify(n.read().meteors),JSON.stringify(old.read().meteors),'scroll meteor changed');
 }
}
console.log('PASS: 1,800 exact baseline scroll-motion/meteor comparisons at 30/60/120 Hz.');
});
test('idle motion, live packets, visibility, reversal and reduced motion',()=>{
for(const hz of [30,60,120]){
 const n=runtime(source);n.visible(true);
 let events=0,active=false,packetSamples=0;
 for(let k=0;k<Math.round(hz*22);k++){
  n.step(hz);const state=n.read(),has=state.meteors.length>0;
  if(has&&!active)events++;
  active=has;if(n.points().length>0)packetSamples++;
 }
 assert(n.read().t>14&&n.read().t<25,JSON.stringify(n.read()));
 assert(events>=3&&events<=5,JSON.stringify({hz,events}));
 assert(packetSamples>hz*10,'network light packets missing');
 const t=n.read().t;n.step(hz,hz*2);assert(Math.abs(n.read().t-t-1.7)<.12);
 const prev=n.read().t; n.scroll(500);n.step(hz,hz/2);assert(n.read().t>prev);
 n.scroll(0);n.step(hz,Math.round(hz*.2));assert(n.read().speed<0);
 n.step(hz,hz*3);const v=n.read().t;n.step(hz,hz*2);assert(n.read().t<v-1.55&&n.read().t>v-1.85);
 n.hidden(true);const off=n.read().t,clock=n.read().ambientTime;assert.equal(n.frames(),0);n.step(hz,hz*5);
 assert.equal(n.read().t,off);assert.equal(n.read().ambientTime,clock);
 n.hidden(false);n.step(hz,hz);assert(Math.abs(n.read().ambientTime-clock-1)<.12);
 n.visible(false);assert.equal(n.frames(),0);
 n.visible(true);n.step(hz,hz);
 n.reduce(true);assert.equal(n.frames(),0);assert.equal(n.read().t,0);assert.equal(n.read().ambientTime,0);assert.equal(n.read().meteors.length,0);
 n.step(hz,hz*5);assert.equal(n.read().t,0);
 n.reduce(false);n.step(hz,hz);assert(n.read().ambientTime>.8);
 console.log('PASS '+hz+'Hz idle: '+events+' meteor events in 22s, live route packets, steady drift, reverse settling, hidden/offscreen/reduced-motion freeze and resume.');
}
const reduced=runtime(source,{reduced:true});reduced.visible(true);reduced.step(60,120);assert.equal(reduced.frames(),0);assert.equal(reduced.points().length,0);assert.equal(reduced.read().t,0);
console.log('PASS: initial reduced-motion view remains static with no packet or meteor animation.');

});

// Count the actual route and marker strokes, including the static frame where
// no packet is drawn. Keep preference detection separate from event delivery.
function observeGlobe(seed, reduced = false) {
  const gradient = {addColorStop() {}};
  let lines = 0, markers = 0, paints = 0;
  const canvasContext = new Proxy({
    clearRect() {
      lines = markers = 0;
      paints++;
    },
    createRadialGradient: () => gradient,
    createLinearGradient: () => gradient,
    stroke() {
      if (this.strokeStyle === '#8fdeff99') lines++;
      if (this.strokeStyle === '#a4e3ffa0') markers++;
    }
  }, {get: (target, key) => target[key] ?? (() => {})});
  const globe = runtime(source, {reduced, canvasContext, random: () => seed / 2147483647});
  globe.visible(true);
  return { ...globe, snapshot: () => ({lines, markers, paints, queued: globe.frames()}) };
}

test('reduced motion paints the static globe in either media event and frame order', () => {
  function assertStatic(globe, label) {
    const {paints, ...frame} = globe.snapshot();
    assert.deepEqual(frame, {lines: 1, markers: 2, queued: 0}, label);
    return paints;
  }

  for (const hz of [30, 60, 120]) {
    for (const seed of [7123, 82341, 93214, 44122]) {
      const label = hz + ' Hz, seed ' + seed;
      assertStatic(observeGlobe(seed, true), label + ' initial reduced motion');
      for (const order of ['change-first', 'raf-first']) {
        const globe = observeGlobe(seed);
        for (let k = 0; k < hz * 25 && globe.snapshot().lines < 2; k++) globe.step(hz);
        const before = globe.snapshot();
        const detail = label + ', ' + order;
        assert.ok(before.lines >= 2, detail + ' needs multiple active routes');

        globe.setPreference(true);
        if (order === 'raf-first') {
          globe.step(hz);
          assert.ok(assertStatic(globe, detail) > before.paints, detail + ' must repaint before change');
        }
        globe.deliverChange();
        const still = assertStatic(globe, detail);
        assert.ok(still > before.paints, detail);
        globe.step(hz, hz / 2);
        assert.equal(assertStatic(globe, detail), still, detail + ' should stay idle');

        globe.hidden(true);
        globe.hidden(false);
        globe.visible(false);
        globe.visible(true);
        const restored = assertStatic(globe, detail);
        globe.reduce(false);
        globe.step(hz, hz);
        assert.ok(globe.snapshot().paints > restored, detail + ' should resume painting');
        assert.equal(globe.frames(), 1, detail + ' should resume one loop');
      }
    }
  }
});

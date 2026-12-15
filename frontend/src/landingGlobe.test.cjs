const test=require('node:test');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
const source=fs.readFileSync(path.join(__dirname,'../public/landing/orbit.js'),'utf8');
const block=source.slice(source.indexOf('  const pitch ='),source.indexOf('  function earth()'));
function make(seed){
 let strokes=[],heads=[],current=[];
 const ctx={globalAlpha:1,beginPath(){current=[]},moveTo(...p){current.push(['m',...p])},quadraticCurveTo(...p){current.push(['q',...p])},arc(...p){current.push(['a',...p])}};
 const s={ctx,reduce:{matches:false},ambientTime:0,R:226,tau:Math.PI*2,rad:Math.PI/180,sin:Math.sin,cos:Math.cos,min:Math.min,max:Math.max,PI:Math.PI,
  stroke(ink,width){strokes.push({ink,width,alpha:ctx.globalAlpha,path:current.slice()})},light(x,y,size,opacity){if(size<13)heads.push({x,y,alpha:ctx.globalAlpha,size})}};
 vm.createContext(s);vm.runInContext(block+'\nnetworkSeed='+seed+';globalThis.api={network,hubs,routes,locations,streams,project,routeSamples,separation,curve,chooseLink,seed:()=>networkSeed};',s);
 return {api:s.api,draw(angle,time,still=false){strokes=[];heads=[];s.ambientTime=time;s.reduce.matches=still;s.api.network(angle);return {lines:strokes.filter(r=>r.ink==='#8fdeff99'),markers:strokes.filter(r=>r.ink==='#a4e3ffa0'),other:strokes.filter(r=>!['#8fdeff99','#a4e3ffa0'].includes(r.ink)),heads,state:JSON.parse(JSON.stringify(s.api.streams))}}};
}
const near=(a,b)=>assert(Math.abs(a-b)<1e-6,JSON.stringify({a,b}));
let samples=0,allStarts=0,allRelays=0,maxPaths=0;
function check(r,angle,t,still=false){
 const f=r.draw(angle,t,still),points=(still?r.api.hubs:r.api.locations).map(([lon,lat])=>r.api.project(lon*Math.PI/180+angle,lat*Math.PI/180));
 assert(f.lines.length<=(still?1:3)&&f.heads.length<=(still?0:3)&&f.markers.length<=(still?2:6)&&f.other.length===0,'clutter limit');
 const live=f.state.filter(x=>x.route).map(x=>x.route);
 const ids=live.flatMap(m=>[m.i,m.j]);assert.equal(new Set(ids).size,ids.length,'shared active anchor');
 const traces=[];
 for(const line of f.lines){
  const [m,q]=line.path;assert.equal(line.path.length,2);assert.equal(q[0],'q');
  const route=still?{i:r.api.routes[0][0],j:r.api.routes[0][1]}:live.find(r=>Math.hypot(points[r.i][0]-m[1],points[r.i][1]-m[2])<1e-6);
  assert(route);const c=r.api.curve(points,route.i,route.j);
  assert(points[route.i][2]>0&&points[route.j][2]>0);
  const age=still?0:Math.max(0,t-route.start),p=still?1:Math.min(1,age/route.travel),u=still?1:.65*p+.35*p*p*(3-2*p);
  near(q[1],c.x+(c.cx-c.x)*u);near(q[2],c.y+(c.cy-c.y)*u);
  const end=c.point(u);near(q[3],end[0]);near(q[4],end[1]);
  const trace=r.api.routeSamples(points,route.i,route.j);
  for(const previous of traces)assert(r.api.separation(trace,previous)>33-1e-6,'overlapping projected paths');
  traces.push(trace);
 }
 for(const h of f.heads)assert(f.lines.some(l=>Math.hypot(l.path[1][3]-h.x,l.path[1][4]-h.y)<1e-6)||live.some(x=>t-x.start<1e-6),'pulse detached from revealed line');
 const markerPositions=f.markers.map(m=>m.path[0].slice(1,3));
 for(let i=0;i<markerPositions.length;i++)for(let j=0;j<i;j++)assert(Math.hypot(markerPositions[i][0]-markerPositions[j][0],markerPositions[i][1]-markerPositions[j][1])>32.99,'crowded markers');
 samples++;maxPaths=Math.max(maxPaths,f.lines.length);return f;
}
test('three-relay limits, continuity, clearance and reveal at four seeds and rapid reversals',()=>{
for(const seed of [1234,54321,42,98765]){
 const r=make(seed),counts=[0,0,0,0],pairs=new Set();let previous=[],starts=0,relays=0,lastStart=-Infinity,oldRoutes=[null,null,null],pending=[null,null,null];
 for(let k=0;k<=2400;k++){
  const t=k/20,f=check(r,.49+t*.85*.043,t);counts[f.lines.length]++;
  for(const slot of f.state){
   const id=slot.id,route=slot.route,old=oldRoutes[id],prior=previous[id];
   if(!route&&prior?.route)pending[id]={route:prior.route,finished:t-prior.route.start>=prior.route.duration};
   if(route&&(!old||route.start!==old.start)){
    starts++;assert(t-lastStart>=2.15-1e-6,'simultaneous launches');lastStart=t;
    if(route.hop){const past=old&&prior?.route?old:pending[id]?.route;assert(past);assert.equal(route.i,past.j,'broken relay');assert(t-past.start>=past.duration,'overlapping predecessor');relays++}
    pairs.add([route.i,route.j].sort((a,b)=>a-b).join(':'));oldRoutes[id]=route;
   }
  }
  previous=f.state;
 }
 assert(starts>=25&&relays>=10&&counts[3]>0&&counts[1]+counts[2]>counts[3]&&counts[0]<450,JSON.stringify({seed,starts,relays,counts}));
 allStarts+=starts;allRelays+=relays;
 for(let k=0;k<=360;k++)check(r,.49+k*Math.PI/180,120,true);
 check(r,.49,.02);
 console.log('seed '+seed+': '+starts+' starts, '+relays+' continuous relays, '+pairs.size+' unique links; drawn 0/1/2/3 lines: '+counts.join('/'));
}
const fast=make(3456);for(let k=0;k<1600;k++)check(fast,.49+3.5*Math.sin(k/40*.9),k/40);
console.log('PASS: '+samples+' samples; '+allRelays+'/'+allStarts+' continuous relays, max '+maxPaths+' paths. Staggered starts, spacing, exact reveal, reduced motion and rapid rotation.');

});

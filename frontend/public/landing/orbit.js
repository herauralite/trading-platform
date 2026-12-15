// TaliTrade's rotating Earth and candlestick orbit, projected in canvas space.
(() => {
  const canvas = document.querySelector('#orbit');
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  const {sin, cos, PI, max, min} = Math;
  const tau = 2 * PI, rad = PI / 180, R = 226;
  let t = 0, frame = 0, last = 0, visible = false;
  let speed = reduce.matches ? 0 : 2, input = 0, previousY = Math.max(0,scrollY);
  let intro = !reduce.matches, side = 1;
  const meteors = [];
  // Ambient motion is independent of the signed scroll playhead. At 0.85
  // units/s the globe takes about 172 seconds to complete a revolution.
  const idleSpeed = .85;
  let ambientTime = 0, idleDirection = 1, idleMeteorIn = 3.1, idleSide = 1;
  let idleSeed = 12631;
  const idleRandom = () => (idleSeed = idleSeed * 16807 % 2147483647) / 2147483647;
  let fuel = 0;
  let dx = 0, dy = 0, targetX = 0, targetY = 0;

  // Natural Earth 1:110m public-domain land, sampled at one degree.
  // Rows store latitude, samples per parallel, then [start, end) longitude spans.
  const rows = [
    [-89,6,-3,3],
    [-88,13,-6,7],
    [-87,19,-9,10],
    [-86,25,-12,13],
    [-85,31,-15,-14,-12,16],
    [-84,38,-18,-17,-15,19],
    [-83,44,-18,-7,-7,21],
    [-82,50,-21,-8,-7,-6,-5,23],
    [-81,56,-23,-10,-8,-7,-5,25],
    [-80,63,-25,-13,-9,-7,-5,29],
    [-79,69,-31,-30,-29,-14,-9,-8,-6,32],
    [-78,75,-32,-15,-7,35],
    [-77,81,-33,-17,-6,37],
    [-76,87,-35,-16,-5,40],
    [-75,93,-35,-27,-27,-26,-25,-16,-4,43],
    [-74,99,-33,-32,-28,-16,-4,47],
    [-73,105,-30,-28,-26,-25,-20,-17,-4,50],
    [-72,111,-31,-30,-23,-21,-20,-18,-3,22,22,53],
    [-71,117,-23,-22,-22,-20,-2,-1,1,23,24,55],
    [-70,123,-24,-23,-23,-21,6,7,11,24,26,55],
    [-69,129,-24,-22,12,13,15,25,29,56],
    [-68,135,-25,-24,17,24,24,26,31,56],
    [-67,141,-26,-25,20,23,40,47,48,58],
    [-66,146,-26,-25,22,23,42,43,46,47,55,56],
    [-64,158,-26,-25],
    [-55,206,-40,-38,-38,-37],
    [-54,212,-43,-42,-41,-39],
    [-53,217,-44,-42,-42,-41],
    [-52,222,-46,-42],
    [-51,227,-47,-43],
    [-50,231,-48,-43],
    [-49,236,-49,-44],
    [-48,241,-50,-44],
    [-47,246,-50,-45],
    [-46,250,-52,-46,116,119],
    [-45,255,-52,-46,119,122],
    [-44,259,-52,-46,122,124],
    [-43,263,-54,-53,-53,-47,107,108,108,109,125,127],
    [-42,268,-55,-48,109,111,128,130],
    [-41,272,-55,-49,-48,-47,110,111,111,113,133,134],
    [-40,276,-56,-47,135,136],
    [-39,280,-57,-48,136,139],
    [-38,284,-58,-45,111,115,115,117,138,141],
    [-37,288,-58,-45,112,120,140,141],
    [-36,291,-58,-46,113,122,141,142],
    [-35,295,-59,-47,96,97,114,124,142,143],
    [-34,298,-59,-48,-48,-44,16,19,96,100,112,114,114,126],
    [-33,302,-60,-44,16,24,98,105,113,116,116,128],
    [-32,305,-60,-43,16,25,99,109,113,130],
    [-31,309,-61,-43,16,26,100,132],
    [-30,312,-61,-43,15,27,100,133],
    [-29,315,-62,-43,15,28,101,135],
    [-28,318,-62,-42,14,29,101,136],
    [-27,321,-63,-43,14,30,102,137],
    [-26,324,-63,-43,14,30,103,138],
    [-25,326,-63,-43,14,31,40,43,103,139],
    [-24,329,-64,-42,14,33,40,44,104,139],
    [-23,331,-64,-39,14,33,40,44,105,139],
    [-22,334,-65,-38,14,33,41,45,107,139,154,155],
    [-21,336,-65,-38,13,33,41,46,109,140,154,155],
    [-20,338,-65,-37,13,33,42,46,112,140],
    [-19,340,-66,-37,12,34,42,47,115,139],
    [-18,342,-67,-37,12,36,42,47,117,139,169,170],
    [-17,344,-68,-37,12,38,43,48,119,133,135,140],
    [-16,346,-71,-37,12,39,44,48,120,132,136,140],
    [-15,348,-73,-37,12,40,46,49,121,131,137,141],
    [-14,349,-74,-37,12,40,47,49,123,124,126,132,138,140],
    [-13,351,-74,-37,13,40,48,49,128,134,139,140],
    [-12,352,-75,-36,14,40,130,132,133,134,139,140],
    [-11,353,-76,-36,14,40],
    [-10,355,-77,-35,14,40,119,120,122,123,146,148],
    [-9,356,-77,-34,13,40,116,117,124,125,140,142,145,148],
    [-8,356,-78,-34,13,39,109,114,137,143,145,147],
    [-7,357,-79,-34,13,40,106,112,138,146],
    [-6,358,-80,-34,13,39,106,107,138,147,149,151,154,155],
    [-5,359,-81,-36,12,39,104,106,120,121,137,146,151,152],
    [-4,359,-80,-38,12,40,103,106,120,121,122,123,133,134,135,145],
    [-3,360,-80,-39,11,41,102,107,111,112,112,117,119,121,121,123,129,131,133,135,136,143],
    [-2,360,-80,-44,10,42,101,105,111,117,120,122,133,135,137,140],
    [-1,360,-80,-48,-48,-46,9,43,101,104,110,118,120,121,122,123,131,135],
    [0,360,-80,-50,10,43,100,104,110,118,120,121,128,129],
    [1,360,-79,-49,10,45,99,103,110,119,121,122,128,129],
    [2,360,-78,-50,10,46,99,102,103,105,112,118],
    [3,360,-77,-50,10,47,98,100,102,104,113,118],
    [4,359,-77,-51,9,48,97,99,101,104,114,118],
    [5,359,-77,-52,-9,-5,-3,-1,6,49,96,98,101,104,115,119],
    [6,358,-76,-56,-55,-54,-10,2,5,49,80,81,100,102,116,118,124,125],
    [7,357,-77,-57,-11,50,80,82,99,101,123,125,125,126],
    [8,356,-80,-79,-77,-58,-12,50,79,81,98,100,121,126],
    [9,356,-82,-81,-79,-76,-75,-60,-13,50,76,78,80,81,98,99,104,105],
    [10,355,-84,-83,-83,-81,-74,-70,-70,-61,-14,51,76,79,104,106,121,122],
    [11,353,-84,-82,-73,-70,-69,-67,-14,43,47,51,75,79,97,98,102,107,117,118,120,121],
    [12,352,-84,-81,-70,-69,-16,43,74,79,97,98,101,107,122,123],
    [13,351,-85,-81,-16,42,43,45,73,79,97,98,99,107,118,119,121,122],
    [14,349,-88,-80,-16,41,42,47,47,48,73,78,96,106,117,120],
    [15,348,-89,-80,-16,40,42,49,72,78,95,106,117,118],
    [16,346,-93,-91,-90,-85,-15,38,42,51,71,78,91,93,94,105,116,118],
    [17,344,-95,-84,-15,38,41,52,71,79,91,103,116,118],
    [18,342,-97,-83,-74,-72,-68,-67,-63,-62,-15,37,40,54,70,80,90,102,115,117],
    [19,340,-147,-146,-98,-90,-86,-82,-68,-65,-15,36,39,55,69,80,89,100,103,105],
    [20,338,-146,-145,-99,-90,-84,-82,-72,-70,-15,35,38,55,69,81,88,100,104,105],
    [21,336,-98,-90,-84,-81,-73,-70,-15,35,37,55,66,67,68,82,87,101,103,104],
    [22,334,-148,-147,-98,-90,-78,-77,-74,-72,-15,35,37,56,65,83,83,84,86,105],
    [23,331,-101,-100,-97,-89,-76,-73,-15,33,36,55,64,107,111,112],
    [24,329,-101,-100,-97,-89,-71,-70,-14,33,35,53,62,108,111,112],
    [25,326,-101,-100,-98,-88,-13,32,34,46,46,47,50,52,61,108,110,111],
    [26,324,-101,-100,-98,-87,-73,-72,-13,31,33,46,46,47,52,108],
    [27,321,-101,-99,-98,-86,-73,-71,-12,31,33,45,48,50,51,108],
    [28,318,-100,-99,-98,-85,-73,-71,-11,30,30,31,32,43,46,107],
    [29,315,-100,-99,-98,-83,-72,-70,-9,29,29,31,31,43,45,107],
    [30,312,-100,-99,-97,-77,-74,-73,-72,-70,-8,43,43,44,44,106],
    [31,309,-99,-98,-97,-69,-8,15,18,25,26,28,28,29,30,105],
    [32,305,-99,-68,-8,14,17,21,30,104,111,112],
    [33,302,-98,-66,-7,11,30,102,109,111],
    [34,298,-98,-64,-5,9,30,100,109,110,110,111,111,112,112,113],
    [35,295,-98,-62,-5,9,21,22,27,28,30,98,104,106,109,115],
    [36,291,-98,-61,1,9,30,98,103,105,110,114],
    [37,288,-97,-61,-7,-6,-5,-1,5,7,7,9,12,13,18,19,22,41,44,98,102,104,111,113],
    [38,284,-96,-60,-6,0,10,13,17,19,21,39,43,94,99,102,110,112],
    [39,280,-96,-59,-59,-58,-7,0,13,14,16,18,21,39,42,92,98,100,109,111],
    [40,276,-95,-56,-6,1,7,8,12,13,14,15,16,18,18,19,21,38,41,92,94,99,108,109],
    [41,272,-93,-55,-55,-54,-6,1,7,8,11,14,15,21,23,29,30,38,42,98,106,107],
    [42,268,-92,-52,-6,3,7,8,9,12,15,21,25,27,32,37,41,97,105,106],
    [43,263,-90,-51,-6,3,8,11,13,21,30,35,38,97,97,98,103,106],
    [44,259,-89,-49,-47,-46,-1,6,8,10,12,21,29,35,37,98,102,104],
    [45,255,-87,-47,-46,-43,0,9,11,21,24,26,27,34,37,97,101,102],
    [46,250,-86,-44,-42,-41,0,22,24,25,27,34,37,96],
    [47,246,-84,-48,-47,-44,-38,-37,-1,26,27,35,36,95,97,98],
    [48,241,-83,-82,-81,-46,-46,-43,-39,-35,-3,94],
    [49,236,-82,-81,-80,-44,-43,-42,-38,-35,-1,92],
    [50,231,-82,-80,-80,-42,-37,-36,-36,-35,1,91,92,93],
    [51,227,-80,-37,-2,1,2,89,90,91],
    [52,222,-78,-50,-48,-34,-6,-4,-3,1,3,88,88,89,97,98],
    [53,217,-77,-49,-47,-33,-5,-3,-2,1,3,86,86,87,95,96],
    [54,212,-78,-77,-76,-48,-46,-33,-5,-3,-1,0,6,9,9,81,82,83,84,85,92,95],
    [55,206,-93,-92,-74,-47,-45,-33,-4,-3,-2,0,5,6,7,8,12,78,89,93],
    [56,201,-89,-88,-73,-48,-42,-34,-3,-1,5,6,8,9,12,77,87,91],
    [57,196,-86,-85,-84,-83,-72,-48,-41,-33,-3,-1,5,6,7,9,12,76,86,89],
    [58,191,-83,-82,-71,-49,-40,-33,-2,-1,7,9,13,75,84,86],
    [59,185,-83,-82,-82,-78,-71,-48,-40,-35,-33,-32,3,5,6,10,13,74,78,80,83,84],
    [60,180,-83,-82,-82,-76,-75,-74,-71,-47,-38,-34,3,10,12,13,15,78,81,83],
    [61,175,-80,-73,-73,-45,-37,-33,-23,-20,3,9,11,76,78,79,80,84],
    [62,169,-77,-43,-36,-34,-23,-19,3,9,11,77,78,83],
    [63,163,-74,-41,-32,-30,-30,-29,-22,-19,4,9,10,82],
    [64,158,-70,-39,-37,-36,-36,-35,-31,-28,-22,-17,-9,-7,5,10,11,17,17,79],
    [65,152,-76,-75,-74,-72,-70,-36,-36,-35,-33,-28,-22,-17,-9,-5,5,9,11,15,17,76],
    [66,146,-73,-72,-72,-68,-67,-34,-30,-27,-26,-25,-21,-14,-9,-8,-8,-7,-7,-5,6,10,10,15,17,73],
    [67,141,-70,-68,-68,-67,-63,-31,-28,-24,-20,-13,6,17,19,29,29,71],
    [68,135,-67,-66,-61,-43,-40,-38,-35,-33,-32,-30,-27,-24,-19,-12,6,16,17,18,19,28,29,68],
    [69,129,-58,-49,-48,-42,-40,-38,-37,-36,-33,-32,-32,-31,-30,-29,-27,-24,-18,-9,7,14,22,24,25,27,27,61,62,65],
    [70,123,-55,-49,-49,-48,-40,-34,-32,-31,-29,-27,-26,-23,-18,-7,7,11,23,25,26,55],
    [71,117,-58,-57,-51,-50,-40,-39,-38,-33,-31,-30,-28,-23,-17,-8,-8,-7,8,9,9,10,18,19,22,24,24,43,43,50,51,52],
    [72,111,-38,-37,-36,-33,-33,-32,-31,-29,-27,-23,-17,-7,16,18,22,23,23,24,24,25,26,40,44,47],
    [73,105,-36,-34,-34,-33,-29,-28,-28,-26,-26,-25,-24,-23,-23,-22,-16,-6,16,17,24,36,36,38],
    [74,99,-34,-32,-26,-25,-15,-5,15,16,24,31],
    [75,93,-29,-27,-23,-20,-15,-5,15,16,23,30,36,38,38,39],
    [76,87,-28,-27,-24,-23,-22,-21,-14,-4,15,17,23,24,24,28,34,35],
    [77,81,-27,-26,-20,-17,-16,-4,23,24],
    [78,75,-23,-22,-21,-20,-17,-16,-15,-4,3,4],
    [79,69,-20,-19,-18,-16,-16,-14,-13,-3,3,5,19,20],
    [80,63,-16,-15,-15,-12,-11,-3,3,4,4,5,17,18],
    [81,56,-13,-10,-10,-2,15,16],
    [82,50,-12,-8,-8,-7,-7,-6,-6,-3],
    [83,44,-9,-7,-5,-2],
  ];
  const land = [];
  for (const [lat, n, ...spans] of rows) {
    const y = sin(lat * rad), r = cos(lat * rad);
    for (let i = 0; i < spans.length; i += 2) {
      for (let j = spans[i]; j < spans[i+1]; j++) {
        land.push([r * sin(j*tau/n), y, r * cos(j*tau/n)]);
      }
    }
  }

  let seed = 761;
  const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  const stars = Array.from({length:310}, () => ({
    x:(random()-.5)*800, y:(random()-.5)*650, r:.3+random()**4*1.25, phase:random()*tau
  }));
  function disk(x,y,r,ink) {
    ctx.fillStyle = ink;
    ctx.beginPath();
    ctx.arc(x,y,r,0,tau);
    ctx.fill();
  }
  function light(x,y,size,opacity) {
    const halo = ctx.createRadialGradient(x,y,0,x,y,size);
    halo.addColorStop(0,'rgba(79,198,255,'+opacity+')');
    halo.addColorStop(.28,'rgba(42,171,238,'+opacity*.5+')');
    halo.addColorStop(1,'rgba(42,171,238,0)');
    disk(x,y,size,halo);
    disk(x,y,size*.13,'#dbf8ff');
  }
  function stroke(ink,width) {
    ctx.strokeStyle = ink;
    ctx.lineWidth = width;
    ctx.stroke();
  }
  function sky() {
    for (const {x,y,r,phase} of stars) {
      const edge = min(1,(400-Math.abs(x))/80,(325-Math.abs(y))/80);
      ctx.globalAlpha = edge * (.55+.22*sin(phase+t*.5));
      disk(x,y,r,'#75c6fc');
      if (r>1.5) {
        ctx.fillRect(x-.5,y-4,1,8);
        ctx.fillRect(x-4,y-.5,8,1);
      }
    }
    ctx.globalAlpha = 1;
  }

  // Tilt the axis toward the viewer to keep the meridians and parallels curved.
  const pitch = 18 * rad, cp = cos(pitch), sp = sin(pitch);
  function project(lon,lat) {
    const z = cos(lon)*cos(lat), y = sin(lat);
    return [R*sin(lon)*cos(lat), R*(z*sp-y*cp), z*cp+y*sp];
  }
  // Reduced-motion retains one quiet, static connection. The animated
  // network selects an evolving subset of geographic hubs.
  const hubs = [[-74,41],[-.1,51.5],[-46,-23],[55,25],[104,1],[140,36],[-122,38],[18,-34]];
  const routes = [[0,1]];
  const locations = [...hubs,[-118,34],[-97,33],[-87,42],[-123,49],[-79,44],[-99,19],
    [-75,5],[-77,-12],[-58,-35],[-70,-33],[-9,39],[-3,40],[2,49],[13,52],[28,41],
    [31,30],[3,6],[37,-1],[28,-26],[39,21],[51,36],[73,19],[77,29],[88,23],
    [100,14],[106,-6],[121,25],[127,38],[121,31],[116,40],[151,-34],[115,-32],
    [174,-37],[153,-27],[30,60],[25,65],[-149,61],[-157,21]];
  // Per-session randomness is independent of the established meteor and
  // scrolling streams, and is consumed only when selecting a new link.
  let networkSeed = 1+Math.floor(Math.random()*2147483646);
  const networkRandom = () => (networkSeed=networkSeed*16807%2147483647)/2147483647;
  // Three quiet relay streams, inspired by Guardian, Discipline and
  // Intelligence. This is decorative, not live account or service traffic.
  // Three is a ceiling, never a quota; paths must have space to breathe.
  const streams=Array.from({length:3},(_,id)=>({id,route:null,anchor:null,
    since:0,next:0,history:[],hops:0}));
  const recentLinks=[];
  let previousNetworkTime=-1,nextLaunch=0;
  const pairKey=(i,j)=>min(i,j)+':'+max(i,j);
  const smooth=x=>{x=max(0,min(1,x));return x*x*(3-2*x)};
  function curve(places,i,j){
    const [x,y]=places[i],[u,v]=places[j];
    const cx=(x+u)/2+(v-y)*.12,cy=(y+v)/2-Math.abs(x-u)*.18;
    const point=f=>{const g=1-f;return [g*g*x+2*g*f*cx+f*f*u,g*g*y+2*g*f*cy+f*f*v]};
    return {x,y,u,v,cx,cy,point};
  }
  function routeSamples(places,i,j){
    const {point}=curve(places,i,j);
    return Array.from({length:13},(_,k)=>point(k/12));
  }
  function separation(a,b){
    let nearest=Infinity;
    for(const [x,y] of a)for(const [u,v] of b){
      const d=(x-u)**2+(y-v)**2;
      if(d<nearest)nearest=d;
    }
    return Math.sqrt(nearest);
  }
  function chooseLink(places,slot,from=null){
    const visibleIds=places.map((p,i)=>p[2]>.16?i:-1).filter(i=>i>=0);
    if(from!==null&&!visibleIds.includes(from))return null;
    const occupied=streams.filter(s=>s!==slot&&s.route).map(s=>s.route);
    const blocked=occupied.flatMap(r=>[r.i,r.j]);
    const traces=occupied.map(r=>routeSamples(places,r.i,r.j));
    const distance=(i,j)=>Math.hypot(places[i][0]-places[j][0],places[i][1]-places[j][1]);
    const free=id=>blocked.every(b=>id!==b&&distance(id,b)>58);
    const pairs=[];
    for(const i of from===null?visibleIds:[from]){
      if(!free(i))continue;
      for(const j of visibleIds){
        const length=distance(i,j),key=pairKey(i,j);
        if(i===j||!free(j)||length<72||length>264)continue;
        if(from!==null&&j===slot.history.at(-1))continue;
        const samples=routeSamples(places,i,j);
        if(traces.some(other=>separation(samples,other)<57))continue;
        pairs.push({i,j,key,length,fresh:!recentLinks.includes(key),unvisited:!slot.history.includes(j)});
      }
    }
    if(!pairs.length)return null;
    // Favor a moderately short next hop and keep destinations varied.
    const fresh=pairs.filter(p=>p.fresh&&p.unvisited);
    const varied=pairs.filter(p=>p.fresh);
    const pool=fresh.length?fresh:varied.length?varied:pairs;
    const weights=pool.map(p=>1.6-p.length/264);
    let pick=networkRandom()*weights.reduce((a,b)=>a+b,0),index=0;
    for(;index<pool.length-1&&pick>=weights[index];index++)pick-=weights[index];
    const selected=pool[index];
    recentLinks.push(selected.key);if(recentLinks.length>13)recentLinks.shift();
    return [selected.i,selected.j];
  }
  function newLink(places,pair,hop,carry,initial){
    const [i,j]=pair,length=Math.hypot(places[i][0]-places[j][0],places[i][1]-places[j][1]);
    const travel=(2.6+length/195)*(.94+networkRandom()*.18);
    const hold=.42+networkRandom()*.24,fade=.85+networkRandom()*.27;
    return {i,j,start:ambientTime-(initial?travel*.12:0),travel,hold,fade,
      duration:travel+hold+fade,hop,carry,
      power:.66+networkRandom()*.15,headSize:7.3+networkRandom()*1.6};
  }
  function resetStreams(){
    recentLinks.length=0;nextLaunch=ambientTime;
    for(const slot of streams)Object.assign(slot,{route:null,anchor:null,
      since:ambientTime,next:ambientTime,history:[],hops:0});
  }
  function updateLinks(places){
    if(ambientTime<previousNetworkTime)resetStreams();
    previousNetworkTime=ambientTime;
    // Finish every predecessor before allowing a new line in its stream.
    for(const slot of streams){
      const route=slot.route;if(!route)continue;
      const age=ambientTime-route.start,depth=min(places[route.i][2],places[route.j][2]);
      if(age<route.duration&&depth>0)continue;
      slot.route=null;slot.anchor=age>=route.duration&&places[route.j][2]>.16?route.j:null;
      slot.since=ambientTime;slot.next=ambientTime;
      if(slot.anchor===null){slot.history=[];slot.hops=0}
    }
    if(ambientTime<nextLaunch)return;
    // Prioritize continuations over new starting points, even if a slot
    // must briefly wait for another stream to finish.
    const waiting=streams.filter(s=>!s.route&&ambientTime>=s.next)
      .sort((a,b)=>Number(b.anchor!==null)-Number(a.anchor!==null)||a.since-b.since||a.id-b.id);
    for(const slot of waiting){
      const from=slot.anchor;
      let pair=from===null?null:chooseLink(places,slot,from);
      const relay=!!pair;
      if(!pair&&from!==null&&places[from][2]>.16&&ambientTime-slot.since<1.4){
        slot.next=ambientTime+.24;continue;
      }
      // Only reseed if no suitable onward link exists (horizon, sparse
      // region, or occupied routes), rather than randomly breaking a chain.
      if(!pair)pair=chooseLink(places,slot);
      if(!pair){slot.next=ambientTime+.35;continue}
      slot.hops=relay?slot.hops+1:0;
      slot.history=relay?[...slot.history,pair[0]].slice(-5):[pair[0]];
      const initial=ambientTime<.1;
      slot.route=newLink(places,pair,slot.hops,relay ? .23*smooth(1-(ambientTime-slot.since)/1.4) : 0,initial);
      slot.anchor=null;
      nextLaunch=ambientTime+2.15+networkRandom()*.95;
      break;
    }
  }
  function drawConnection(places,route,still,space=1) {
    const {i,j}=route,[x,y,z]=places[i],[u,v,d]=places[j];
    if(min(z,d)<=0)return null;
    const visibility=min(1,min(z,d)*5)*space;
    const {cx,cy,point}=curve(places,i,j);
    const age=still?0:max(0,ambientTime-route.start);
    const p=still?1:min(1,age/route.travel),q=still?1:.65*p+.35*smooth(p);
    const completion=still?1:smooth(age/.28)*smooth((route.duration-age)/route.fade)*route.power;
    if(visibility>0&&completion>0&&q>0){
      // A single gracefully drawn curve, with nothing ahead of the light.
      ctx.globalAlpha=visibility*completion;
      ctx.beginPath();ctx.moveTo(x,y);
      ctx.quadraticCurveTo(x+(cx-x)*q,y+(cy-y)*q,...point(q));
      stroke('#8fdeff99',.92);
    }
    if(still)return {source:visibility,target:visibility,flash:0};
    const strength=visibility*route.power*smooth(age/.24)*smooth((route.travel+.32-age)/.32);
    if(strength>0){
      // The revealed line itself is the wake, not a separate streak.
      ctx.globalAlpha=strength;
      light(...point(q),route.headSize,.68);
    }
    const opacity=visibility*smooth(age/.32)*smooth((route.duration-age)/route.fade);
    const flash=age<route.travel?0:smooth((age-route.travel)/.16)*Math.exp(-(age-route.travel)*3.4);
    const carry=min(route.carry,min(1,z*5))*smooth((.4-age)/.4);
    return {source:max(carry,opacity*(.82+.18*route.power)),
      target:max(opacity*min(1,.62+.32*q+.08*flash),visibility*.23*smooth((age-route.travel)/.22)),
      flash:opacity*flash};
  }
  function network(a) {
    const still=reduce.matches;
    const places=(still?hubs:locations).map(([lon,lat])=>project(lon*rad+a,lat*rad));
    const markers=new Map();
    function marker(i,opacity,flash=0){
      if(opacity>0)markers.set(i,{opacity,flash});
    }
    if(still){
      const [i,j]=routes[0],state=drawConnection(places,{i,j},true);
      if(state){marker(i,state.source);marker(j,state.target)}
    } else {
      updateLinks(places);
      // The globe itself rotates, so routes that were separated at spawn
      // can approach each other in projection. Give older lines priority
      // and smoothly dim a newer line before its path can crowd them.
      const active=streams.filter(s=>s.route)
        .sort((a,b)=>a.route.start-b.route.start);
      const traces=[];
      for(const slot of active){
        const route=slot.route;
        const trace=routeSamples(places,route.i,route.j);
        const gap=traces.reduce((g,p)=>min(g,separation(trace,p)),Infinity);
        const space=smooth((gap-33)/24);
        if(space<=0)continue;
        const state=drawConnection(places,route,false,space);
        if(state){marker(route.i,state.source);marker(route.j,state.target,state.flash);traces.push(trace)}
      }
      // A receiver stays gently lit during the short pause between hops
      // without retaining its old line or creating another active path.
      for(const slot of streams){
        if(slot.route||slot.anchor===null||ambientTime-slot.since>=1.4)continue;
        const p=places[slot.anchor];
        if(p[2]<=.16||markers.has(slot.anchor))continue;
        const gap=traces.reduce((g,trace)=>min(g,separation([p],trace)),Infinity);
        const pointGap=[...markers.keys()].reduce((g,i)=>min(g,Math.hypot(p[0]-places[i][0],p[1]-places[i][1])),Infinity);
        marker(slot.anchor,.23*smooth(1-(ambientTime-slot.since)/1.4)*min(1,p[2]*5)*smooth((min(gap,pointGap)-33)/24));
      }
    }
    for(const [i,{opacity,flash}] of markers){
      const [x,y,z]=places[i];if(z<=0)continue;
      ctx.globalAlpha=opacity;
      const pulse=still?1:.93+.07*sin(ambientTime*1.4+x*.013);
      light(x,y,16+1.8*flash,min(1,.85*pulse+.07*flash));
      ctx.beginPath();ctx.arc(x,y,4.4,0,tau);
      stroke('#a4e3ffa0',.9);
    }
    ctx.globalAlpha=1;
  }
  function earth() {
    const a = .49+t*.043, c = cos(a), s = sin(a);
    ctx.save();
    ctx.rotate(-.17);
    const halo = ctx.createRadialGradient(0,0,R-1,0,0,R+75);
    halo.addColorStop(0,'#249ef573');
    halo.addColorStop(.1,'#249ef531');
    halo.addColorStop(.45,'#157ed012');
    halo.addColorStop(1,'#157ed000');
    disk(0,0,R+75,halo);
    const sea = ctx.createRadialGradient(-70,-110,10,0,0,R);
    sea.addColorStop(0,'#144775');
    sea.addColorStop(.54,'#09273f');
    sea.addColorStop(.83,'#061b32');
    sea.addColorStop(.965,'#0d3e6a');
    sea.addColorStop(.996,'#287ec0');
    sea.addColorStop(1,'#8bdaff');
    disk(0,0,R,sea);
    ctx.clip();
    ctx.beginPath();
    function grid(x,y,z) {
      if (z>0) ctx.lineTo(x,y);
      else ctx.moveTo(x,y);
    }
    for (let i=-90;i<270;i+=15) {
      ctx.moveTo(...project(a+i*rad,-PI/2));
      for (let j=-90;j<=90;j+=3) grid(...project(a+i*rad,j*rad));
      if (i>=90) continue;
      ctx.moveTo(...project(-PI,i*rad));
      for (let j=-180;j<=180;j+=3) grid(...project(j*rad,i*rad));
    }
    stroke('#55b7ff35',.8);

    // Batch the visible hemisphere into a single shaded path.
    ctx.beginPath();
    for (let i=0;i<land.length;i++) {
      const point = land[i], x = point[0], y = point[1], z = point[2];
      const rz = z*c-x*s, depth = rz*cp+y*sp;
      if (depth<=0) continue;
      const px = R*(x*c+z*s), py = R*(rz*sp-y*cp);
      const size = .58+.8*depth;
      ctx.moveTo(px+size,py);
      ctx.arc(px,py,size,0,tau);
    }
    const ink = ctx.createLinearGradient(-90,-R,55,R);
    ink.addColorStop(0,'#8cdfff');
    ink.addColorStop(.44,'#40afff');
    ink.addColorStop(.85,'#2174d1');
    ink.addColorStop(1,'#429aea');
    ctx.fillStyle = ink;
    ctx.fill();
    network(a);
    ctx.restore();
  }

  const tilt = -.36;
  function orbitPoint(a,r,offset) {
    const x = r*cos(a), y = r*.42*sin(a)+offset;
    return [x*cos(tilt)-y*sin(tilt), x*sin(tilt)+y*cos(tilt)];
  }
  const count = 100;
  const prices = Array.from({length:count}, (_,i) => {
    const a = i*tau/count;
    return 24*sin(3*a)+17*sin(7*a+.5)+10*cos(13*a)+8*sin(28*a)+20*(random()-.5);
  });
  function orbit(front) {
    ctx.save();
    ctx.rotate(tilt);
    for (const [r,offset] of [[386,20],[355,0],[342,-12],[323,22],[304,38]]) {
      ctx.beginPath();
      ctx.ellipse(0,offset,r,r*.42,0,front?0:PI,front?PI:tau);
      stroke(r===355?'#58baff87':'#469ce947',r===355?1.2:.8);
    }
    ctx.restore();
    for (const [angle,r,offset] of [[.54,386,20],[2.27,323,22],[3.64,386,20],[5.98,304,38]]) {
      const a = angle+t*.083;
      if ((sin(a)>0)===front) light(...orbitPoint(a,r,offset),15,.9);
    }
    for (let i=0;i<count;i++) {
      const a = i*tau/count + t*.049, depth = sin(a);
      if ((depth>=0)!==front) continue;
      const [x,y] = orbitPoint(a,353,0), p = prices[i], q = prices[(i+1)%count];
      // Moving right to left across the foreground.
      const color = p>q?'#53cfff':'#5480ff';
      const width = 3.4+5.5*Math.abs(depth);
      const top = y-max(p,q), bottom = y-min(p,q);
      ctx.globalAlpha = (front ? .92 : .54)*(.58+.42*Math.abs(depth));
      ctx.fillStyle = color;
      ctx.fillRect(x-.8,top-7-i%9,1.6,bottom-top+18+i%9+i%6);
      ctx.fillRect(x-width/2,top,width,max(4,bottom-top));
    }
    ctx.globalAlpha = 1;
  }
  // Scroll impulses are in viewport-independent pixels. Blend signed angular
  // velocity through zero, keeping the meteor clock independent of direction.
  function advance(dt) {
    const impulse = max(-1,min(1,input/(dt*1550)));
    const intensity = Math.abs(impulse);
    if (input) intro = false;
    const response = intensity ? 7 : intro ? 1.9 : 3.8;
    speed += (impulse*34 - speed) * (1-Math.exp(-dt*response));
    if (Math.abs(speed)<.012) speed = 0;
    // Preserve the original scroll integrator and response. Only fill the
    // low-speed tail between gestures with a slow, same-direction drift.
    t += dt*speed;
    if (Math.abs(speed)>.012) idleDirection = Math.sign(speed);
    const resting = !input && Math.abs(speed)<idleSpeed;
    if (resting) t += dt*idleDirection*(idleSpeed-Math.abs(speed));
    ambientTime += dt;
    if (resting) idleMeteorIn -= dt;
    else idleMeteorIn = 3.1;
    if (idleMeteorIn<=0 && meteors.length<14) {
      // Separate random stream and cadence: scroll-triggered meteor behavior
      // remains unchanged. Use the outer sky so the globe stays unobstructed.
      idleSide *= -1;
      meteors.push({
        x: idleSide>0 ? 300+idleRandom()*52 : -180-idleRandom()*48,
        y:-280+idleRandom()*90,
        age:0, life:1.02+idleRandom()*.22, rate:175+idleRandom()*55,
        length:82+idleRandom()*25, strength:.52+idleRandom()*.12
      });
      idleMeteorIn = 4.7+idleRandom()*2.8;
    }
    dx += (targetX-dx)*(1-Math.exp(-dt*6));
    dy += (targetY-dy)*(1-Math.exp(-dt*6));
    fuel += min(4,Math.abs(input)/34);
    while (fuel>=1 && meteors.length<14) {
      side *= -1;
      meteors.push({
        x:side*(229+random()*92)+52, y:-260+random()*330,
        age:0, life:.48+random()*.36, rate:280+intensity*330,
        length:58+intensity*78, strength:.63+intensity*.32
      });
      fuel--;
    }
    input = 0;
    fuel = min(1,fuel);
    for (let i=meteors.length-1; i>=0; i--) {
      const m=meteors[i];
      m.age += dt;
      m.y += m.rate*dt;
      m.x -= m.rate*dt*.38;
      if (m.age>=m.life || m.y>345) meteors.splice(i,1);
    }
  }

  function trails() {
    for (const m of meteors) {
      const {x,y,length} = m;
      const endX = x+length*.38, endY = y-length;
      const tail = ctx.createLinearGradient(endX,endY,x,y);
      tail.addColorStop(0,'#2aabee00');
      tail.addColorStop(.76,'#70caff99');
      tail.addColorStop(1,'#e8f4fd');
      const edge = max(0,min(1,(395-Math.abs(x))/48,(325-y)/45));
      ctx.globalAlpha = edge*m.strength*sin(PI*m.age/m.life);
      ctx.beginPath();
      ctx.moveTo(endX,endY);
      ctx.lineTo(x,y);
      stroke(tail,1.8);
      light(x,y,12,.72);
    }
    ctx.globalAlpha = 1;
  }

  function paint() {
    ctx.resetTransform();
    ctx.clearRect(0,0,canvas.width,canvas.height);
    const scale = min(canvas.width/800,canvas.height/650);
    ctx.setTransform(scale,0,0,scale,canvas.width/2,canvas.height/2);
    sky();
    trails();
    ctx.translate(dx,dy);
    orbit(false);
    earth();
    orbit(true);
  }
  function resize() {
    // The figure owns layout. A backing-store change cannot resize its parent.
    const {width,height} = canvas.getBoundingClientRect();
    if (!width || !height) return;
    const ratio = min(devicePixelRatio||1,2,1280/width);
    const w = Math.round(width*ratio), h = Math.round(height*ratio);
    if (w===canvas.width && h===canvas.height) return;
    canvas.width = w;
    canvas.height = h;
    paint();
  }
  function wake() {
    if (visible && !frame && !reduce.matches && !document.hidden)
      frame = requestAnimationFrame(tick);
  }
  function tick(now) {
    frame = 0;
    // The preference can change before its asynchronous change event arrives.
    // Never leave a previously animated frame frozen in reduced-motion mode.
    if (reduce.matches) { reset(); return; }
    if (!visible || document.hidden) { last = 0; return; }
    if (!last || now-last>=31) {
      advance(last ? min(.065,(now-last)/1000) : 1/60);
      last = now;
      paint();
    }
    // Continue ambient motion only while actually visible and permitted.
    // wake() already guards against offscreen, hidden and reduced motion.
    wake();
  }
  function reset() {
    previousY = max(0,scrollY);
    if (reduce.matches || document.hidden || !visible) {
      cancelAnimationFrame(frame);
      frame = last = input = speed = fuel = meteors.length = 0;
      idleMeteorIn = 3.1;
      if (reduce.matches) {
        dx = dy = targetX = targetY = t = ambientTime = 0;
        idleDirection = 1;
        intro = false;
        paint();
      }
    } else wake();
  }
  window.addEventListener('scroll', () => {
    const y = max(0,scrollY);
    if (visible && !reduce.matches && !document.hidden) {
      input += y-previousY;
      wake();
    }
    previousY = y;
  }, {passive:true});
  canvas.addEventListener('pointermove', event => {
    if (event.pointerType!=='mouse' || reduce.matches) return;
    targetX = 14*(event.offsetX/canvas.clientWidth-.5);
    targetY = 14*(event.offsetY/canvas.clientHeight-.5);
    wake();
  });
  canvas.addEventListener('pointerleave', () => { targetX = targetY = 0; wake(); });
  document.addEventListener('visibilitychange',reset);
  reduce.addEventListener('change',reset);
  window.addEventListener('resize',resize);
  window.addEventListener('talitrade:densitychange',resize);
  new ResizeObserver(resize).observe(canvas.parentElement);
  new IntersectionObserver(([entry]) => {
    visible = entry.intersectionRatio>=.08;
    reset();
  }, {threshold:.08}).observe(canvas);
  resize();
  // Reveal the live canvas only after initialization, preserving the static fallback.
  document.documentElement.classList.add("hero-live");
})();

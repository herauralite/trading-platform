// All examples are local illustrations. No account data is read here.
;(()=>{
  const node=id=>document.getElementById(id)
  let seed=56
  const rnd=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296)
  const many=(n,f)=>Array.from({length:n},(_,i)=>f(i)).join('')
  node('stars').innerHTML=many(130,()=>'<circle cx="'+rnd()*1120+'" cy="'+rnd()*205+'" fill="white" r="'+(.3+rnd())+'" opacity="'+(.12+rnd()*.6)+'"/>')
  const ranges=[
    [310,262,236,220,306,259,300,277,312,297,233,265,212,228,279,300,331,294,310,265,221,249,202,239,231],
    [318,342,306,252,210,223,250,288,274,310,343,308,268,281,308,351,366,336,295,244,215,164,210,256,237],
    [343,377,309,314,353,368,342,376,318,276,330,342,310,345,365,363,393,372,364,332,348,307,286,229,238],
    [393,363,385,372,401,410,403,379,401,393,414,389,375,398,412,424,435,403,392,372,366,354,327,321,295],
    [420,426,432,439,396,420,422,410,414,421,401,403,418,427,445,459,470,475,456,427,411,394,377,369,353],
    [503,483,473,455,454,453,464,460,443,448,461,473,468,464,479,493,493,509,504,495,474,463,447,427,398]
  ]
  const ridge=(x,y,u,v,h)=> {
    if(u-x<3)return [[x,y]]
    const m=(x+u)/2,n=(y+v)/2+(rnd()-.5)*h
    return [...ridge(x,y,m,n,h*.57),...ridge(m,n,u,v,h*.57)]
  }
  node('ranges').innerHTML=ranges.map((heights,i)=>{
    const dx=1120/(heights.length-1)
    let points=heights.slice(0,-1).flatMap((h,j)=>ridge(j*dx,h,(j+1)*dx,heights[j+1],i<3?29:12))
    points.push([1120,heights.at(-1)])
    let path='<polygon points="0,520 '+points.join(' ')+' 1120,520" fill="'+['#8b7896','#4c5883','#334971','#253c60','#142d4c','#0e223c'][i]+'"/>'
    if(i===1||i===2){
      for(let j=0;j<points.length-1;j+=4){
        const [x,y]=points[j],[u,v]=points[j+4]
        if(y>327||v>y+2)continue
        const d=12+rnd()*48
        path+='<polygon points="'+points.slice(j,j+5).join(' ')+' '+(u-d*.6)+','+(v+d)+' '+(x+1)+','+(y+7)+' '+(x-d*.77)+','+(y+d*.62)+'" opacity="'+(.25+rnd()*.62)+'" fill="url(#ice)"/>'
      }
    }
    if(i>=4){
      for(const [x,y] of points){
        const size=(.14+rnd()*.69)*(i===4?.42:1)*(1+Math.abs(x-760)/280)
        path+='<path transform="translate('+x+' '+(y+3)+') scale('+size+')" d="M0 -43 -5 -26 -2 -27 -8 -16 -4 -18 -11 -5 -6 -8 -13 2 13 2 6 -8 11 -5 4 -18 8 -16 2 -27 5 -26Z" fill="'+(i===4?'#142d4c':'#0e223c')+'"/>'
      }
    }
    return path
  }).join('')
  const tabs=[...document.querySelectorAll('.toggles button')]
  const examples=[
    ['Trailing stop','Follow the move.','The price rises, and your simulated stop moves up in steps. When price pulls back, the stop stays put.','Stop', [131,129,136,119,115,124,106,93,102,95,78,75,79,60,48,59,39,30,43,36,46,52,44,51,56]],
    ['Break-even','Back to entry.','When the trade gains as much as you initially risked, the simulated stop moves to your entry price. Fees can still turn a flat exit into a loss.','Entry', [117,119,110,121,126,107,99,108,95,83,77,68,57,54,63,42,56,69,60,72,76,99,94,84,80]],
    ['Loss buffer','Leave room at the limit.','With $100 of room left before a verified loss limit, this example records a simulated exit. Your actual positions stay open.','Buffer', [45,52,65,48,31,46,59,51,78,66,73,63,81,87,103,95,78,83,96,101,115,109,121,126,133]]
  ]
  function chart(i){
    const [title,headline,copy,label,ys]=examples[i]
    tabs.forEach((b,n)=>b.setAttribute('aria-pressed',String(n===i)))
    node('headline').textContent=headline
    node('copy').textContent=copy
    node('rule').textContent=title
    const y=[71,117,126][i]
    const stop=['M6 163 H113 V131 H153 V115 H195 V95 H238 V71 H345','M6 161 H144 V117 H345','M6 126 H345'][i]
    node('example').innerHTML=many(5,j=>'<path stroke="#adcef81a" d="M0 '+(18+36*j)+'H420"/>')+
      many(ys.length,j=>{
        const open=ys[j-1]||ys[0]+8,close=ys[j],high=Math.min(open,close),h=Math.max(2,Math.abs(open-close))
        const color=open>close?'#5cdec0':'#ef9298'
        return '<g transform="translate('+(j*13.5+7)+' '+high+')"><path stroke="'+color+'" d="M0 -5V'+(h+5)+'"/><rect x="-4" width="8" height="'+h+'" rx="1.3" fill="'+color+'"/></g>'
      })+'<path d="'+stop+'" stroke="#85cfff" stroke-dasharray="5 3" fill="none" stroke-width="2"/><g transform="translate(345 '+y+')"><rect x="0" y="-13" width="74" height="26" rx="7" fill="#274e70"/><text font-size="14" x="37" y="5" text-anchor="middle" fill="#acdeff">'+label+'</text></g>'
    if(!matchMedia('(prefers-reduced-motion: reduce)').matches)node('example').animate([{opacity:.35,transform:'translateY(4px)'},{opacity:1}],{duration:320})
  }
  tabs.forEach((b,i)=>b.onclick=()=>chart(i))
  chart(0)
  const mini=window.top!==window.self||!!window.Telegram?.WebApp?.initData||location.hash.includes('tgWebApp')
  if(mini){location.replace('/app'+location.hash);return}
  if(location.origin!=='https://www.talitrade.com')return
  fetch('https://api.talitrade.com/guardian-pro/plan/offer',{credentials:'omit',redirect:'error',cache:'no-store',signal:AbortSignal.timeout(6000)}).then(async r=>{
    if(!r.ok)return
    const {quote:q,mode}=await r.json()
    if(!['sandbox','live'].includes(mode)||!Number.isSafeInteger(q?.amount)||q.amount<=0||q.interval!=='month'||q.currency!=='usd')return
    node('price').innerHTML=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'}).format(q.amount/100)+' <small>USD / month</small>'
    if(mode==='sandbox')node('caption').textContent='Test mode · No real charges'
    node('buy').textContent='Review membership →'
    node('buy').href='/app?guardian=checkout'
  }).catch(()=>{})
})()

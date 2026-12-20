function arctic(){
 let seed=321
 const rand=()=>((seed=seed*16807%2147483647)/2147483647)
 let stars='',peaks='',trees='',lake=''
 for(let i=0;i<170;i++) stars+=`<circle cx="${(rand()*1060)|0}" cy="${(rand()*131)|0}" r="${(.2+rand()*.96).toFixed(2)}" fill="#dcfaff" opacity="${rand().toFixed(2)}"/>`
 for(const [x,y,w,h,col] of [[578,132,242,99,'#7496c3'],[970,115,200,130,'#577aa9'],[742,101,156,137,'#659bca'],[644,142,192,103,'#4477a3'],[861,73,198,165,'#4087b7'],[1011,148,163,100,'#346491']]){
  peaks+=`<g transform="translate(${x},${y}) scale(${w/200},${h/164})">
  <path fill="${col}" d="M-207 164L-172 129 -130 115 -95 65 -79 67 -64 50 -42 45 -32 27 -24 28 0 0 11 14 20 15 43 49 67 54 91 80 114 89 122 103 151 113 201 164Z"/>
  <path fill="#183a64" d="M0 0 11 14 20 15 43 49 67 54 91 80 114 89 122 103 151 113 201 164H-66L-23 110 -34 100 -15 69 -20 65 1 34 -6 23Z"/>
  <path fill="#d8f3ff" d="M-130 115 -95 65 -79 67 -64 50 -42 45 -32 27 -24 28 0 0 -6 23 1 34 -21 52 -15 43 -52 78 -43 57 -67 71 -61 64 -82 80 -83 72Z"/>
  <path fill="#aedaff" d="M-5 38 -28 78 -74 120 -39 81 -44 82ZM-50 92 -132 148 -88 106 -99 107 -65 81 -79 104Z"/>
  <path fill="#4875a0" d="M0 0 11 14 20 15 43 49 67 54 91 80 114 89 129 111 73 77 42 58 52 81 18 32 11 39Z"/>
  <path fill="#88c3e0" d="M0 0 8 15 21 19 43 49 31 39 36 53 14 26 10 28ZM55 54 69 58 86 77 61 64Z"/>
  <path fill="#102c4e" d="M0 42 14 77 44 106 58 142 91 157H6L-11 149 -3 131 8 135 -21 103 -3 113 -14 82 3 99 -2 68Z"/></g>`
 }
 for(let i=0;i<125;i++)lake+=`<path stroke="#8adedf" opacity="${(.04+rand()*.27).toFixed(2)}" d="M${(rand()*1080)|0} ${(218+rand()*78)|0}h${(rand()*79)|0}"/>`
 for(let i=0;i<185;i++){
   const x=rand()*1110,h=5+rand()*15+Math.max(0,x-938)*rand()*.5
   const y=224+Math.sin(x/77)*5+Math.max(0,x-940)*.19
   trees+=`<path fill="#091f31" transform="translate(${x|0},${y|0}) scale(${(h/44).toFixed(2)})" d="M0 -44 -6 -24 -3 -25 -9 -13 -5 -15 -12 -2 -1 -4 -1 1H1V-4L12 -2 5 -15 9 -13 3 -25 6 -24Z"/>`
 }
 return `<svg viewBox="0 0 1100 292" preserveAspectRatio="xMaxYMid slice" aria-hidden="true"><defs>
 <linearGradient id="sky" x2="0" y2="1"><stop stop-color="#08132f"/><stop offset=".37" stop-color="#235082"/><stop offset=".64" stop-color="#7b93c7"/><stop offset="1" stop-color="#b8f7f5"/></linearGradient>
 <linearGradient id="light" x2=".16" y2="1"><stop stop-color="#4995ff" stop-opacity="0"/><stop offset=".67" stop-color="#27edc3" stop-opacity=".26"/><stop offset="1" stop-color="#6dffce" stop-opacity=".88"/></linearGradient>
 <linearGradient id="water" x2=".05" y2="1"><stop stop-color="#336590"/><stop offset="1" stop-color="#0b2439"/></linearGradient>
 <filter id="blur"><feGaussianBlur stdDeviation="6"/></filter></defs><path fill="url(#sky)" d="M0 0h1100v292H0z"/>
 ${stars}<g class="aurora" filter="url(#blur)"><path fill="url(#light)" d="M370 111 Q538 126 616 64 T805 33 Q923 77 1040 -22L1020 -115H330Z"/>
 <path fill="url(#light)" d="M694 -50 Q775 114 958 69 T1160 3L1150 -69Z"/>
 <path fill="url(#light)" d="M520 -55 Q451 127 616 109T847 54 Q704 90 670 -47Z"/></g>
 <circle fill="#c5edff" opacity=".19" cx="965" cy="65" r="29" filter="url(#blur)"/><circle cx="965" cy="65" fill="#e2f5ff" r="15"/>
 ${peaks}<path fill="#123451" d="M0 212Q605 114 720 191T1100 178V241H0Z"/><path fill="url(#water)" d="M0 214H1100V292H0Z"/>${lake}
 <path fill="#091f31" d="M0 197L600 192 648 200 685 210 752 223 841 229 600 234 0 267ZM1100 177L1010 209 917 231 972 234 870 244 1100 251Z"/>${trees}
 <path fill="#081a2d" d="M1100 241L993 254 937 272 752 292H1100Z"/></svg>`
}

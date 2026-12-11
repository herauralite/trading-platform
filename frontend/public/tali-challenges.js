(() => {
  const page = document.querySelector('#page-challenges');
  if (!page) return;
  const root = document.createElement('section');
  root.className = 'quest';
  page.prepend(root);
  const style = document.createElement('style');
  style.textContent = `
    .quest{--mint:#82e3b8;--soft:#abc1ce;color:#ecf5fa;margin:0 auto 24px;max-width:900px}
    .quest header,.quest .qrow,.quest .qline{display:flex;align-items:center;justify-content:space-between;gap:14px}
    .quest h2{font-size:clamp(24px,4vw,36px);letter-spacing:-.045em;margin:0}
    .quest h3{font-size:17px;margin:22px 0 10px}
    .quest button,.quest select,.quest textarea{font:inherit;color:inherit;background:#203443;border:1px solid #486270;border-radius:8px;padding:10px}
    .quest button,.quest select{min-height:44px;cursor:pointer}.quest small{color:var(--soft);font-size:12px}
    .quest .qhero{position:relative;overflow:hidden;background:radial-gradient(ellipse at 83% 80%,#264e4b,transparent 54%),#1b303d;border:1px solid #35535c;border-radius:16px;padding:22px;margin-top:12px;display:flex;align-items:center;justify-content:space-between;min-height:146px}
    .quest .qstats{width:min(65%,430px)}.quest progress{display:block;accent-color:var(--mint);width:100%;height:10px;margin:12px 0}
    .quest .qrow{padding:11px 14px;border-bottom:1px solid #334754}.quest .qrow:last-child{border:0}
    .quest .qlist{border:1px solid #344957;border-radius:12px;background:#1c2c39}
    .quest .qrow strong,.quest .qrow small{display:block}.quest .qrow small{margin-top:3px}
    .quest .qxp{white-space:nowrap;color:var(--mint);font-variant-numeric:tabular-nums}.quest .qxp .qxp-none{color:var(--t3)}
    .quest .qjournal{padding:12px 14px}.quest textarea{width:100%;margin:8px 0;resize:vertical}.quest summary{cursor:pointer;padding:10px 0}
    .quest button.pace{position:relative;width:min(36%,200px);min-width:118px;height:90px;padding:0;border:0;background:transparent;flex:none;touch-action:manipulation}
    .quest button.pace:focus-visible{outline:2px solid var(--mint)}
    .quest .pace-lane{position:absolute;inset:0 auto 0 50%;width:108px;transform:translateX(-50%)}
    .quest .pace-model{position:absolute;bottom:4px;left:0;width:108px;height:76px}
    .quest .pace-model:before{content:"";position:absolute;bottom:4px;left:8px;width:84px;height:7px;border-radius:50%;background:#0b202a66}
    .quest .pace i,.quest .pace-body,.quest .pace-face,.quest .pace-art,.quest .pace-pose{position:absolute;display:block}
    .quest .pace-body,.quest .pace-face,.quest .pace-art,.quest .pace-pose{inset:0;width:100%;height:100%;pointer-events:none}
    .quest .pace-body{animation:pace-bob calc(var(--stride)/2) ease-in-out infinite}
    .quest .pace-foot{bottom:8px;left:17px;width:13px;height:19px;background:var(--feet);border-radius:0 0 7px 5px;transform-origin:50% 10%;animation:pace-step var(--stride) linear infinite;animation-delay:calc(var(--phase)*var(--stride))}
    .quest .pace-foot.far{bottom:13px;height:17px;width:11px;background:var(--far)}
    .quest .pace-foot.front{left:62px}.quest .pace-foot.far{left:31px}.quest .pace-foot.far.front{left:76px}
    .quest .pace.react .pace-foot{animation-duration:.36s}
    .quest .pace.react .pace-pose{animation:pace-skip .85s ease-out}
    .quest .pace.react .pace-face{transform-origin:76px 46px;animation:pace-nod .85s ease-in-out}
    .quest .pace-feedback{position:absolute;right:0;top:-5px;font-size:13px;color:#b8ffe0;font-weight:700;pointer-events:none}
    .quest .practice-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,275px),1fr));gap:12px;margin-top:20px}
    .quest .practice{padding:16px;background:#1c2c39;border:1px solid #344957;border-radius:12px;min-width:0}
    .quest .practice h3{margin:8px 0}.quest .practice p{margin:8px 0;color:var(--soft);overflow-wrap:anywhere}
    .quest .practice form label{display:block;margin:8px 0}.quest .practice textarea{box-sizing:border-box}
    .quest .practice footer{margin-top:12px}.quest .goal-card{margin-top:12px}
    @keyframes pace-skip{0%,100%{transform:translate(0,0)}22%{transform:translate(3px,-5px)}40%{transform:translate(4px,0)}62%{transform:translate(6px,-7px)}}
    @keyframes pace-nod{0%,100%{transform:none}48%,72%{transform:translate(1px,-2px) rotate(-12deg)}}
    .quest .pace-head{right:0;bottom:22px;width:33px;height:26px;background:var(--head);border-radius:48% 58% 45% 25%}
    .quest .pace-eye{right:7px;bottom:37px;width:4px;height:4px;border-radius:50%;background:#152f37;animation:pace-blink 6.7s linear infinite}
    .quest .pace-shell{box-sizing:border-box;bottom:19px;left:4px;width:79px;height:45px;border-radius:50px 50px 13px 13px;background:repeating-linear-gradient(57deg,transparent 0 17px,#163d4444 18px 21px),var(--shell);border-bottom:6px solid var(--rim)}
    .quest .pace-shell.pat-dot{background:radial-gradient(circle at 4px 4px,#f1f1dd 0 2.3px,transparent 2.6px) 0 0/12px 12px,var(--shell)}
    .quest .pace-shell.pat-plain{background:var(--shell)}
    .quest .turtle-fit{padding:12px 14px;border:1px solid #344957;border-radius:12px;margin-bottom:12px}
    .quest .fit-parts,.quest .fit-actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
    .quest .fit-actions{margin-top:8px}.quest .fit-parts label{padding:0;flex-wrap:wrap}
    .quest .fit-parts select{display:block}.quest .fit-warning{margin-top:10px;color:#ffd69c}
    @keyframes pace-step{0%,100%{transform:translate(4px,0) rotate(-18deg)}48%{transform:translate(-4px,0) rotate(19deg)}72%{transform:translate(0,-5px) rotate(-4deg)}}
    @keyframes pace-bob{0%,100%{transform:translateY(0)}50%{transform:translateY(-2px) rotate(-1deg)}}
    @keyframes pace-blink{0%,90%,94%,100%{transform:scaleY(1)}92%{transform:scaleY(.15)}}
    .quest .collection{padding:8px 0 4px}
    .quest .gear button{text-align:left;border-radius:12px;padding:8px 12px;min-width:92px}
    .quest .gear button[aria-pressed=true]{border-color:var(--mint);background:#233d40}
    .quest .gear small{display:block;margin-top:3px}.quest .equip{color:var(--mint)}
    @media(prefers-reduced-motion:reduce){.quest .pace *{animation:none!important}}
    @media(max-width:500px){.quest .pace{transform:scale(.84);transform-origin:right center}.quest .qhero{padding:14px}.quest .qstats{min-width:0}.quest .qrow{padding:10px}.quest header{flex-wrap:wrap}}
    .quest .collection{margin-top:8px;padding:0 2px}.quest .collection>summary{padding:14px 0}
    .quest .gear{display:grid;grid-template-columns:repeat(auto-fit,minmax(136px,1fr));gap:12px;margin:4px 0 16px}
    .quest .gear button{min-width:0;padding:12px;border:1px solid #3b5361;background:#1b2b38}
    .quest .pace-palette{display:flex;align-items:center;gap:8px;margin:2px 0 14px;color:var(--soft)}.quest .pace-palette i{width:14px;height:14px;border-radius:50%}
    .quest .swatch{display:grid;place-items:center;height:58px;margin:-4px 0 8px;background:#14252f;border-radius:7px}
    .quest .gear .mystery{font-size:32px;font-weight:700;color:#a2e6cc}
    .quest .fit-actions:empty{display:none}
    .quest .swatch .pace{display:block;position:relative;width:108px;height:76px;transform:scale(.64);transform-origin:center}
    .quest .swatch *{animation:none!important}.quest .collection label{display:inline-flex;align-items:center;gap:8px;padding:10px}
    .quest .activities>details{border-bottom:1px solid #334754}.quest .activities>details:last-child{border:0}
    .quest .activities summary{padding:14px;cursor:pointer}.quest .activities summary small{display:block;margin-top:4px}
    .quest .activities summary .qxp{margin-left:auto}.quest .activity-body{padding:0 14px 15px}
    .quest .activity-body p{margin:4px 0 10px}.quest .choice{display:block;width:100%;text-align:left;margin-top:7px}
    .quest .choice:hover,.quest .choice:focus-visible{border-color:var(--mint)}.quest .choice[aria-pressed=true]{border-color:var(--mint)}
    .quest .quiz-win{background:#163a33;border:1px solid #4e977d;border-radius:10px;padding:12px 14px;display:grid;grid-template-columns:32px 1fr;gap:0 11px;color:#edf9f1}
    .quest .quiz-win:focus-visible{outline:2px solid var(--mint);outline-offset:2px}
    .quest .win-check{grid-row:1/4;align-self:start;border-radius:50%;width:32px;height:32px;display:grid;place-items:center;background:#9cebbf;color:#12392e;font-size:20px;font-weight:bold}
    .quest .win-line{display:flex;align-items:center;justify-content:space-between;gap:8px;color:#a5f1c9}
    .quest .win-xp{font-size:13px;white-space:nowrap}.quest .win-answer{margin:3px 0}
    .quest .quiz-win p{margin:0;color:#c8ded4}
    @media(prefers-reduced-motion:no-preference){
      .quest .quiz-win.celebrate .win-check{animation:win-stamp .42s ease-out}
      .quest .quiz-win.celebrate .win-xp{animation:xp-rise .46s ease-out}
    }
    @keyframes win-stamp{0%{transform:scale(.65) rotate(-15deg)}65%{transform:scale(1.12) rotate(4deg)}100%{transform:none}}
    @keyframes xp-rise{from{transform:translateY(6px);opacity:.3}to{transform:none;opacity:1}}
    .quest .answer-note{color:var(--mint);margin-top:10px}
    .quest .quiz-miss{background:#2a2418;border:1px solid #8a7140;border-radius:10px;padding:12px 14px;color:#f3ead8}
    .quest .quiz-miss p{margin:6px 0 4px;color:#e0d5bf}.quest .quiz-miss small,.quest .quiz-note{display:block;color:#a9b4bf;font-size:12px;margin-top:6px}
    .quest .quiz-miss:focus-visible{outline:2px solid var(--mint);outline-offset:2px}
  `;
  document.head.append(style);
  // riskReview: set only by the trader's own "View risk limits" click, for that session and a short while; the dashboard
  // view then records today's review once. A sign-out, another account or a stale click records nothing.
  const REVIEW_WINDOW_MS=2*60*1000;
  let state, wardrobeOpen=false, busy=false, session='', openPanel='', riskReview=null;
  const browserZone=()=>{try{return Intl.DateTimeFormat().resolvedOptions().timeZone||'';}catch{return '';}};
  const milestones = [
    ['Link your first account',25,'Connect a trading account'],
    ['Import your first closed trade',25,'Earned once, from a broker import'],
    ['Review one trade',50,'Write down one decision to repeat or change'],
    ['Pass an evaluation',250,'Complete the evaluation phase'],
    ['Reach Master funded status',500,'Receive a funded account'],
    ['Receive your first payout',750,'First confirmed payout'],
    ['Receive three payouts',1500,'Three distinct confirmed payouts']
  ];
  const starters={
    moss:['Classic Moss','#4bb5a1','#a3d6ad','#88bba1','#507b70','#d6ce98'],
    lagoon:['Blue Lagoon','#4c92bd','#a5d5cc','#85b6b8','#497784','#e1cb97'],
    clay:['Terracotta','#c5775f','#e0bd9e','#c39f86','#805f57','#efd29a'],
    lilac:['Lilac Dusk','#9882bf','#c9bfd8','#ab9aba','#71627f','#e4ceb5'],
    honey:['Honeycomb','#ce9b45','#cbd19a','#b0b784','#737b5e','#f3dc9b'],
    slate:['Moonstone','#778898','#bbd0d1','#97b0b5','#5c7380','#d4c9b3']
  };
  starters.ink=['Ink','#272c34','#434955','#363c47','#222833','#bbc0c5'];
  starters.chestnut=['Chestnut','#966648','#aa856e','#92725f','#655245','#e5bb87'];
  starters.blue=['Sky Blue','#529ee1','#78b8e3','#619ac5','#3b6486','#bfd7e5'];
  const patterns={stripe:'Stripes',dot:'Polka dots',plain:'Solid'};
  const shuffleCost=25;
  const customize=()=>state.turtle;
  const looks = [
    ['moss','Original',0],['tide','Tide wave',100],['cap','Five Panel',250],
    ['graffiti','Night Writer',500],['chain','Gold Link',750],['azure','Blue Twin Blades',900],
    ['violet','Violet Staff',900],['scarlet','Scarlet Sai',900],['citrus','Orange Nunchucks',900],
    ['amber','Amber Inlay',1500],['spike','Obsidian Ridge',1600]
  ];
  const bandanas={
    azure:['#56a9f3','<path d="m24 50 33-46 4-2-1 6-31 45m-3-46 5 3 32 39-4 3z" fill="#b9cfda" stroke="#506b80"/><path d="m23 12 9-6m20 2 10 6" stroke="#daa663" stroke-width="3"/>'],
    violet:['#ba83ec','<path d="m25 56 39-52" stroke="#5f493d" stroke-width="6" stroke-linecap="round"/><path d="m25 55 39-52" stroke="#d3a77d" stroke-width="3" stroke-linecap="round"/>'],
    scarlet:['#f17871','<g fill="none" stroke="#cedce4" stroke-width="2.4" stroke-linecap="round"><path d="m28 43 4-37m-8 9q0 8 7 10 8-3 9-10m9 25 9-34m-9 8q0 7 6 10 7-2 9-8"/></g>'],
    citrus:['#ffae54','<path d="M38 10q7-10 15-3" fill="none" stroke="#cfdae0" stroke-width="2" stroke-dasharray="2 1"/><path d="m38 9-9 27m24-29 7 27" stroke="#75523e" stroke-width="6" stroke-linecap="round"/><path d="m38 9-9 27m24-29 7 27" stroke="#e2ad72" stroke-width="3" stroke-linecap="round"/>']
  };
  let trying = null;
  function portrait([id,name],level,mini=false,turtle=customize()) {
    const [starterName,,head,feet,shadow]=starters[turtle.body];
    const [,shell,,,,rim]=starters[turtle.shell];
    const overlays={
      cap:'<path d="M78 30q-1-13 12-14 10-1 13 11l-13 4z" fill="#d47964"/><path d="m91 28 16-3q3 3-3 5l-12 2z" fill="#f2ae79"/>',
      graffiti:'<path d="m19 39 15-12-4 14 19-17-5 17 14-10" fill="none" stroke="#ff8fb6" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/><path d="m26 45 33-8-4 6m-17 0v4" fill="none" stroke="#83f3ca" stroke-width="2.5"/>',
      chain:'<g fill="none" stroke="#ffd878" stroke-width="2"><ellipse cx="79" cy="45" rx="2.4" ry="3"/><ellipse cx="82" cy="49" rx="2.6" ry="2"/><ellipse cx="86" cy="50" rx="2.6" ry="2"/><ellipse cx="90" cy="48" rx="2.6" ry="2"/></g><path d="m85 52 3 3-3 4-3-4z" fill="#ffcf62"/>',
      spike:'<g fill="#c5d6d8" stroke="#71828b" stroke-width="1"><path d="m17 22 1-11 8 5z m17-9 5-11 5 11z m19 2 9-8-1 12z"/></g>'
    };
    overlays.tide='<path d="M12 43q8 3 15-5t15-5q-6 0-4 6 6 6 17-1" fill="none" stroke="#adf5ed" stroke-width="3" stroke-linecap="round"/>';
    overlays.amber='<g fill="#ffda90" stroke="#ba793e"><path d="m24 36 6-8 5 8-6 9z m20-11 4-5 4 5-4 6z"/></g>';
    const svg=art=>art?`<svg class="pace-art" viewBox="0 0 108 76" aria-hidden="true">${art}</svg>`:'';
    const kit=bandanas[id];
    const faceArt=kit?svg(`<path d="m81 34-9-5 3 6-6 3 12 2z M81 33q11-5 25-2l1 7q-14-2-27 3z" fill="${kit[0]}"/>`):'';
    const decoration=svg(overlays[id]);
    const stride=Math.max(.72,1.65-(level-1)*.23);

    const tag=mini?'span':'button';
    return `<${tag} ${mini?'aria-hidden="true"':'type="button"'} class="pace" style="--shell:${shell};--head:${head};--feet:${feet};--far:${shadow};--rim:${rim};--stride:${stride}s;--lap:${(stride*7).toFixed(2)}s" aria-label="Greet ${starterName} Pace wearing ${name}">
      <span class="pace-lane"><span class="pace-model"><span class="pace-pose">
      <i class="pace-foot far" style="--phase:-.72"></i><i class="pace-foot far front" style="--phase:-.22"></i>
      <i class="pace-foot" style="--phase:0"></i><i class="pace-foot front" style="--phase:-.5"></i>
      <span class="pace-body">${kit?svg(kit[1]):''}<span class="pace-face"><i class="pace-head"></i>${faceArt}<i class="pace-eye"></i>${id==='cap'?decoration:''}</span>
      <i class="pace-shell pat-${turtle.pattern}"></i>${id==='cap'?'':decoration}</span></span></span></span><span class="pace-feedback" aria-live="polite"></span></${tag}>`;

  }
  const goals={risk:'Review my risk limits',evaluation:'Pass an evaluation',payout:'Receive my first payout'};
  function quiz(kind){return state.quizzes[kind].item;}
  function periodKey(kind){return state.quizzes[kind].period;}
  function panel(id,title,status,aside,body){
    return `<details data-panel="${id}" ${openPanel===id?'open':''}><summary class="qline"><span><strong>${title}</strong><small>${status}</small></span><span class="qxp">${aside}</span></summary><div class="activity-body">${body}</div></details>`;
  }
  // The server sends the answer only after this period's question has been answered (one answer per period).
  function quizRow(kind){
    const [,prompt,choices]=quiz(kind);
    const key=periodKey(kind), result=state.quizzes[kind].result, reward=state.quizzes[kind].reward;
    const earnedXp=result&&Number(result.xp)>0?Number(result.xp):0;
    const practiceBonus=kind==='daily'&&earnedXp===Number(reward)+75;
    const earnedLabel=practiceBonus?('+'+earnedXp+' XP total ('+reward+' base + 75 practice bonus)'):'+'+earnedXp+' XP earned';
    const next=kind==='daily'?'A new question tomorrow.':'A new scenario next week.';
    let body;
    if(result&&result.completed) body='<p>Completed for this period.</p>';
    else if(result&&result.correct) body=`<p>${prompt}</p><div class="quiz-win" tabindex="-1"><span class="win-check" aria-hidden="true">✓</span><div class="win-line"><strong>Correct!</strong><b class="win-xp">${earnedXp?earnedLabel:''}</b></div><strong class="win-answer">${choices[result.answer]}</strong><p>${result.why}</p></div>`;
    else if(result) body=`<p>${prompt}</p><div class="quiz-miss" role="status" tabindex="-1"><strong>Not quite.</strong> You chose “${choices[result.choice]}”.<br>The answer: <strong>${choices[result.answer]}</strong><p>${result.why}</p><small>No XP this time. ${next}</small></div>`;
    else body=`<p>${prompt}</p>`+choices.map((c,i)=>`<button class="choice" data-quiz="${kind}" data-period="${key}" data-option="${i}">${c}</button>`).join('')+'<small class="quiz-note">One answer per '+(kind==='daily'?'day':'week')+'.</small>';
    const status=!result?'Choose an answer':result.completed||result.correct?'✓ Completed':'Answered, not correct';
    // What the XP column means at each moment: available before answering, earned after a correct answer, none
    // after a wrong one (it used to keep showing "+20 XP" beside "Answered" when nothing was awarded).
    const aside=!result?'+'+reward+' XP if correct':earnedXp?earnedLabel:result.correct||result.completed?'✓':'<span class="qxp-none">No XP</span>';
    return panel(kind,kind==='daily'?'Daily risk quiz':'Weekly scenario',status,aside,body);
  }
  function practiceView(period){
    const days=state.practiceWeek===period.week?(state.practiceDays||0):0;
    const daily=state.quizzes.daily;
    const includedToday=days>=3&&Number(daily.result?.xp)===Number(daily.reward)+75;
    const selected=state.goal;
    const readRisk=state.riskDay===period.day;
    const hit=selected==='risk' && readRisk;
    const choices=Object.entries(goals).map(([id,name])=>`<button class="choice" data-goal-id="${id}" aria-pressed="${selected===id}">${name}</button>`).join('');
    const body=selected?`<p>${selected==='risk'?(readRisk?'Risk limits viewed today.':'Open your dashboard limits for today’s review.'):'Awaiting firm confirmation.'}</p>${selected==='risk'&&!readRisk?'<button data-review-risk>View risk limits</button>':''}<details><summary>Change goal</summary>${choices}</details>`:choices;
    return `<h3>Your challenges</h3><div class="qlist activities">${quizRow('daily')}${quizRow('weekly')}
    <div class="qrow"><div><strong>Three days of practice</strong><small>${Math.min(days,3)} of 3 correct daily answers this week</small></div><span class="qxp">${includedToday?'75 XP included in daily total':days>=3?'75 XP bonus earned':'+75 XP bonus'}</span></div>
    ${panel('goal','My goal',selected?goals[selected]:'Choose what you want to work toward',selected?(hit?'✓ Complete':'In progress'):'Choose',body)}</div>`;
  }
  function render(){
    const period={day:periodKey('daily'),week:periodKey('weekly')};
    const earned=[state.linked,state.imported,Boolean(state.note),false,false,false,false];
    const xp=state.xp, availableXP=xp-state.shuffleCount*shuffleCost;
    const levels=[0,100,500,1500,3000], level=levels.filter(n=>xp>=n).length;
    const extra=Math.max(0,Math.floor((xp-3000)/1500));
    const displayedLevel=level+extra, base=levels[level-1]+extra*1500;
    const next=levels[level]??(base+1500), equipped=looks.find(l=>l[0]===state.skin && l[2]<=xp)||looks[0];
    const shown=looks.find(l=>l[0]===trying)||equipped;
    root.innerHTML=`<header><h2>Trader challenges</h2></header>
    <div class="qhero"><div class="qstats"><small>Pace · Level ${displayedLevel}</small><h2>${xp.toLocaleString()} XP</h2><progress aria-label="Level progress" max="${next-base}" value="${xp-base}"></progress><small>${next-xp} XP to level ${displayedLevel+1}</small></div>${state.hide?'':portrait(shown,displayedLevel)}</div>
    <details class="collection" ${wardrobeOpen?'open':''}><summary>Customize Pace</summary>
    <small aria-live="polite">${availableXP.toLocaleString()} XP available</small>
    <div class="gear" aria-label="Try on a look"><button type="button" data-base aria-pressed="${equipped[0]==='moss'}"><span class="swatch">${portrait(equipped,level,true,state.turtle)}</span>Your turtle<small>Equipped colorway</small></button>
    <button type="button" data-shuffle ${availableXP<shuffleCost?'disabled':''}><span class="swatch mystery" aria-hidden="true">?</span>Shuffle<small>Replace colorway · ${shuffleCost} XP</small></button>
    ${looks.slice(1).map(([id,name,cost])=>`<button type="button" data-look="${id}" aria-pressed="${id===shown[0]}"><span class="swatch">${portrait([id,name],level,true)}</span>${name}<small>${id===equipped[0]?'Equipped':cost>xp?cost.toLocaleString()+' XP':'Unlocked'}</small></button>`).join('')}</div>
    ${shown[0]!==equipped[0]?`<button class="equip" data-equip ${shown[2]>xp?'disabled':''}>${shown[2]>xp?'Try-on · unlock at '+shown[2].toLocaleString()+' XP':'Equip '+shown[1]}</button>`:''}
    <label><input type="checkbox" data-hide ${state.hide?'checked':''}> Hide companion</label></details>
    ${practiceView(period)}<p class="quiz-note">XP tracks learning practice. It is not a record of how you trade.</p><h3>Your milestones</h3><div class="qlist milestone-list">${milestones.map(([name,points,hint],i)=>`<div class="qrow"><div><strong>${name}</strong><small>${earned[i]?'✓ Completed':i===6?'Awaiting firm confirmation':hint}</small></div><span class="qxp">+${points} XP</span></div>${i===2&&state.imported&&!earned[i]?'<form class="qjournal"><label>Trade reflection<textarea required maxlength="400" rows="2" placeholder="What would you repeat or change?"></textarea></label><button>Save review · earn 50 XP</button></form>':''}`).join('')}</div>`;
    if(typeof state.note==='string'){const review=document.createElement('details');review.className='qjournal';review.innerHTML='<summary>Your saved reflection</summary><p></p>';review.querySelector('p').textContent=state.note;root.querySelector('.milestone-list').children[2].after(review);}
  }
  const notice=document.createElement('div');
  notice.setAttribute('role','status');
  root.before(notice);
  function fail(){
    notice.textContent='Couldn’t sync Challenges. ';
    const retry=document.createElement('button');retry.textContent='Retry';
    retry.onclick=()=>load();notice.append(retry);
  }
  let sequence=0;
  async function load(){
    const seq=++sequence, token=getSessionToken();
    if(session!==token){state=null;root.replaceChildren();trying=null;openPanel='';wardrobeOpen=false;riskReview=null;}
    session=token;
    if(!token){notice.textContent='';return;}
    try{
      const zone=browserZone();
      const res=await authFetch('/challenges/companion'+(zone?'?tz='+encodeURIComponent(zone):''));
      if(!res.ok)throw Error();
      const data=await res.json();
      if(seq!==sequence||getSessionToken()!==token)return;
      state=data;notice.textContent='';render();
    }catch{if(seq===sequence)fail();}
  }
  async function act(kind,value='',extra={}){
    if(!state||busy)return false;
    if(getSessionToken()!==session){await load();return false;}
    const token=session;busy=true;++sequence;
    root.setAttribute('aria-busy','true');
    try{
      // Reading never stores anything; the time zone is stored with the trader's action.
      const zone=browserZone();
      const res=await authFetch('/challenges/companion'+(zone?'?tz='+encodeURIComponent(zone):''),{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({kind,value,revision:state.revision,...extra})});
      if(!res.ok){
        await load();
        if(res.status===409)notice.textContent='Progress updated. Try again.';
        else fail();
        return false;
      }
      const data=await res.json();
      if(getSessionToken()!==token){await load();return false;}
      // The action's answer is the newest state: a read that started while it was in flight is older; drop it.
      ++sequence;
      state=data;notice.textContent='';render();return true;
    }catch{fail();return false;}
    finally{busy=false;root.removeAttribute('aria-busy');}
  }
  root.addEventListener('change',e=>{if(e.target.matches('[data-hide]'))act('hide',String(e.target.checked));});
  let reactionTimer;
  function greet(message){
    const pace=root.querySelector('button.pace');
    if(!pace)return;
    clearTimeout(reactionTimer);
    pace.classList.remove('react');
    void pace.offsetWidth;
    pace.classList.add('react');
    const feedback=pace.querySelector('.pace-feedback');
    feedback.textContent=message;
    reactionTimer=setTimeout(()=>{pace.classList.remove('react');feedback.textContent='';},1000);
  }
  root.addEventListener('click',async e=>{
    if(e.target.closest('[data-shuffle]')){
      trying=null;wardrobeOpen=true;await act('shuffle');return;
    }
    if(e.target.closest('[data-base]')){
      trying=null;wardrobeOpen=true;await act('equip','moss');return;
    }
    if(e.target.closest('.collection>summary'))wardrobeOpen=!root.querySelector('.collection').open;
    const summary=e.target.closest('summary');
    if(summary?.parentElement.dataset.panel){
      const section=summary.parentElement;
      openPanel=section.open?'':section.dataset.panel;
      if(openPanel){root.querySelectorAll('.activities>details[open]').forEach(el=>{if(el!==section)el.open=false;});}
      return;
    }
    const option=e.target.closest('[data-quiz]');
    if(option){
      const kind=option.dataset.quiz, [id]=quiz(kind),pick=Number(option.dataset.option);
      openPanel=kind;
      if(await act(kind,String(pick),{question:id,period:option.dataset.period})){
        const result=state.quizzes[kind].result||{};
        if(result.correct){const win=root.querySelector('.quiz-win');win?.classList.add('celebrate');win?.focus();if(result.xp)greet('+'+result.xp+' XP');}
        else root.querySelector('.quiz-miss')?.focus();
      }
      return;
    }
    const pick=e.target.closest('[data-goal-id]');
    if(pick){openPanel='goal';await act('goal',pick.dataset.goalId);return;}
    if(e.target.closest('[data-review-risk]')){
      riskReview={session,until:Date.now()+REVIEW_WINDOW_MS};
      document.querySelector('.bnav-item[data-page=dash]').click();
      const block=document.querySelector('#challengeBlock');
      if(block)block.scrollIntoView({block:'center'});
      return;
    }
    if(e.target.closest('button.pace')){greet('✦');return;}
    const button=e.target.closest('button[data-look],button[data-equip]');
    if(!button)return;
    if(button.hasAttribute('data-look'))trying=button.dataset.look;
    else {if(!await act('equip',trying))return;}
    render();
    root.querySelector('.collection').open=true;
    root.querySelector('[data-look="'+trying+'"]').focus({preventScroll:true});
  });
  root.addEventListener('submit',async e=>{
    e.preventDefault();
    const note=e.target.querySelector('textarea')?.value.trim();
    if(note && await act('review',note))greet('+50 XP');
  });
  const block=document.querySelector('#challengeBlock');
  if(block && window.IntersectionObserver){
    new IntersectionObserver(entries=>{
      // Only after the trader asked to review their limits: viewing or monitoring the dashboard alone records nothing.
      if(!riskReview||!entries.some(e=>e.isIntersecting)||!block.querySelector('.meter-bar'))return;
      const intent=riskReview;riskReview=null;
      if(intent.session!==session||getSessionToken()!==session||Date.now()>intent.until)return;
      // "reviewed" marks the trader's own request; the backend answers a bare "risk" (an older page) as a read.
      if(state?.goal==='risk' && state.riskDay!==periodKey('daily'))act('risk','reviewed');
    },{threshold:.25}).observe(block);
  }
  function refresh(){if(page.classList.contains('active')&&!busy)load();}
  new MutationObserver(refresh).observe(page,{attributes:true,attributeFilter:['class']});
  window.addEventListener('focus',refresh);
  // Another tab signed in or out: drop this account's view. It is read again only on the Challenges page.
  window.addEventListener('storage',()=>{
    if(getSessionToken()===session)return;
    if(page.classList.contains('active'))load();
    else{state=null;riskReview=null;root.replaceChildren();}
  });
  refresh();
})();

/* ADS-B Platform • Aircraft spotting. No external requests or untrusted markup. */
(() => {
  'use strict';
  // A card is a target type, not a claim that a specific aircraft has flown here.
  // The model names are representative examples of the FAA / ICAO designators.
  const targets = [
    ['H64','Boeing','AH-64 Apache','apache'],
    ['B52','Boeing','B-52 Stratofortress','bomber'],
    ['TB20','SOCATA','TB 20 Trinidad','prop'],
    ['B748','Boeing','747-8','jumbo'],
    ['BALL','Various','Hot air balloon','balloon'],
    ['V22','Bell Boeing','V-22 Osprey','osprey'],
    ['C17','Boeing','C-17 Globemaster III','heavy'],
    ['C5M','Lockheed Martin','C-5M Super Galaxy','heavy'],
    ['A124','Antonov','An-124 Ruslan','heavy'],
    ['A400','Airbus','A400M Atlas','fourProp'],
    ['C30J','Lockheed Martin','C-130J Super Hercules','fourProp'],
    ['BLCF','Boeing','747 Dreamlifter','jumbo'],
    ['H47','Boeing','CH-47 Chinook','tandem'],
    ['H60','Sikorsky','UH-60 Black Hawk','helicopter'],
    ['H53','Sikorsky','CH-53 Sea Stallion','helicopter'],
    ['S64','Erickson','S-64 Air Crane','crane'],
    ['S92','Sikorsky','S-92 Helibus','helicopter'],
    ['A139','Leonardo','AW139','helicopter'],
    ['A388','Airbus','A380-800','jumbo'],
    ['MD11','McDonnell Douglas','MD-11','trijet'],
    ['B744','Boeing','747-400','jumbo'],
    ['DC10','McDonnell Douglas','DC-10','trijet'],
    ['L101','Lockheed','L-1011 TriStar','trijet'],
    ['A346','Airbus','A340-600','jumbo'],
    ['B17','Boeing','B-17 Flying Fortress','fourProp'],
    ['P51','North American','P-51 Mustang','mustang'],
    ['B25','North American','B-25 Mitchell','twinProp'],
    ['DC3','Douglas','DC-3','twinProp'],
    ['B24','Consolidated','B-24 Liberator','fourProp'],
    ['B29','Boeing','B-29 Superfortress','fourProp'],
    ['B2','Northrop Grumman','B-2 Spirit','wing'],
    ['F16','General Dynamics','F-16 Fighting Falcon','fighter'],
    ['F18','McDonnell Douglas','F/A-18 Hornet','fighter'],
    ['F35','Lockheed Martin','F-35 Lightning II','fighter'],
    ['A10','Fairchild Republic','A-10 Thunderbolt II','warthog'],
    ['T38','Northrop','T-38 Talon','fighter'],
    ['SF50','Cirrus','Vision Jet','vision'],
    ['HDJT','Honda','HA-420 HondaJet','honda'],
    ['DHC6','De Havilland Canada','Twin Otter','twinProp'],
    ['PC24','Pilatus','PC-24','biz'],
    ['C750','Cessna','Citation X','biz'],
    ['HA4T','Hawker Beechcraft','Hawker 4000','biz']
  ];
  const catalog = new Map(targets.map(([type,maker,name,art],i)=>[type,{type,maker,name,art,color:i%6}]));
  const tiers = [[0,'Unseen'],[500,'Alloy'],[1500,'Carbon'],[5000,'Titanium'],[12000,'Iridium'],[30000,'Plasma'],[75000,'Quantum']];
  const kinds = {
    hex:['ICAO hex',/^[0-9A-F]{6}$/,'ABC123'],
    type:['Type',/^(?!ZZZZ$)[0-9A-Z]{2,4}$/,'B748'],
    flight:['Callsign',/^[A-Z0-9][A-Z0-9 -]{0,15}$/,'TEST124'],
    reg:['Registration',/^[A-Z0-9][A-Z0-9 .-]{0,18}$/,'SIM-001']
  };
  const storageKey='adsb-platform.spotting.v1.'+(AdsbStation.simulated?'demo':'live');
  const number=n=>n.toLocaleString('en-US');
  const cap=x=>String(x||'').trim().toUpperCase();
  const count=n=>Number.isFinite(n)&&n>0?Math.floor(n):0;
  const stamp=new Intl.DateTimeFormat('en-US',{timeZone:AdsbStation.tz,month:'short',day:'numeric',year:'numeric',hour:'numeric',minute:'2-digit'});
  function timestamp(ms) {
    return count(ms)>0 && ms<8.64e15 ? stamp.format(ms) : '—';
  }
  function duration(s) {
    if (!s) return '0m';
    if (s<60) return s+'s';
    if (s<3600) return Math.floor(s/60)+'m';
    const h=Math.floor(s/3600), m=Math.floor(s%3600/60);
    return number(h)+'h'+(m && h<100?' '+m+'m':'');
  }
  function getNode(tag,cls,text) {
    const node=document.createElement(tag);
    if (cls) node.className='sc-'+cls;
    if (text!=null) node.textContent=text;
    return node;
  }
  const div=(cls,...children)=>{const node=getNode('div',cls);node.append(...children);return node;};
  const span=(cls,text)=>getNode('span',cls,text);
  function button(cls,text,action,title) {
    const b=getNode('button',cls,text);
    b.type='button';
    b.onclick=action;
    if (title) {b.setAttribute('aria-label',title);b.title=title;}
    return b;
  }
  function select(label,items) {
    const s=getNode('select','select');
    s.setAttribute('aria-label',label);
    for(const [k,v] of items) s.add(new Option(v,k));
    return s;
  }
  // Original top views. The top of each card has its own optical center.
  const ns='http://www.w3.org/2000/svg';
  function svg(tag,attrs={}) {
    const e=document.createElementNS(ns,tag);
    for (const [k,v] of Object.entries(attrs)) e.setAttribute(k,v);
    return e;
  }
  function icon(name) {
    const node=svg('svg',{viewBox:'0 0 24 24','aria-hidden':true,fill:'none',stroke:'currentColor','stroke-linejoin':'round','stroke-linecap':'round','stroke-width':1.8});
    const symbols={
      star:'M12 2.5 15 8.7 22 9.6 17 14.4 18.2 21.3 12 18 5.8 21.3 7 14.4 2 9.6 9 8.7Z',
      play:'M7 4 19 12 7 20Z',prev:'M15 5 8 12 15 19',next:'M9 5 16 12 9 19',
      remove:'M6 6 18 18M6 18 18 6',search:'M17 17 21 21 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0'
    };
    node.append(svg('path',{d:symbols[name]}));
    return node;
  }
  // Half profiles run from the nose along the right wing and down to the tail.
  const halves={
    bomber:'M0-45 Q2-45 3-38 L3-19 12-13 12-20 15-20 15-11 16-11 16-20 19-20 19-8 29-1 29-7 32-7 32 1 33 1 33-7 36-7 36 3 49 12 49 17 4-3 2 29 17 38 17 42 2 38 0 45Z',
    jumbo:'M0-48 Q4-48 5-39 L5-18 15-10 15-18 20-18 20-7 29 0 29-7 34-7 34 4 45 12 46 16 34 12 32 13 30 11 20 8 17 9 15 6 5 4 4 27 2 31 18 42 18 46 2 41 0 48Z',
    heavy:'M0-49 Q6-48 7-37 L7-16 16-11 16-19 22-19 22-8 31-3 31-10 37-10 37 0 47 6 48 2 48 13 37 10 34 11 32 9 20 6 16 7 15 5 7 4 3 31 21 40 21 45 2 41 0 49Z',
    trijet:'M0-48 Q5-46 5-36 L5-17 17-9 17-20 24-20 24-4 45 10 45 15 24 9 20 11 16 6 5 4 4 25 6 26 6 32 19 41 19 45 5 42 4 47 0 47Z',
    prop:'M0-38 Q6-38 7-31 L7-12 46-10 48-8 48 0 45 3 7 6 3 30 18 32 18 39 4 38 0 41Z M0-42 14-41 14-40 0-39Z',
    mustang:'M0-43 Q4-42 5-37 L5-12 40-7 43-3 43 5 6 9 2 30 18 34 18 39 2 38 0 43Z M0-41 16-41 16-39 0-40Z',
    fourProp:'M0-44 Q6-44 6-33 L6-14 15-13 16-27 22-27 23-12 29-11 30-24 35-24 36-10 49-7 49 0 35 2 32 7 29 3 23 4 19 10 15 4 6 5 3 28 21 34 21 41 2 39 0 44Z M11-30H27V-29H11Z M25-27H40V-26H25Z',
    twinProp:'M0-41 Q5-40 6-32 L7-13 15-12 16-25 23-25 24-11 47-6 48 2 25 3 21 12 17 12 15 3 7 4 3 28 20 32 20 38 2 37 0 41Z M8-28H31V-26H8Z',
    fighter:'M0-48 3-38 5-24 9-9 13-10 14-3 34 16 34 8 36 8 36 22 13 19 13 27 22 38 22 43 6 39 6 44 0 44Z',
    warthog:'M0-40 Q4-39 5-34 L5-13 47-10 48 2 5 4 4 9 13 9 13 24 10 27 4 25 3 32 20 32 21 28 22 42 3 40 0 41Z',
    wing:'M0-18 49 20 35 14 29 18 20 9 13 16 6 10 0 16Z',
    biz:'M0-43 Q4-42 5-33 L5-16 46 7 46 12 5 3 4 18 9 17 9 14 14 14 14 25 9 25 9 23 4 23 4 29 18 38 18 42 2 39 0 44Z',
    vision:'M0-39 Q8-38 8-24 L8-10 47-6 47 1 7 5 4 24 17 33 17 39 0 33Z',
    honda:'M0-43 Q4-43 5-32 L5-11 17-9 17-13 23-13 23-8 46-4 47 6 23 5 23 10 17 10 17 6 5 4 3 29 17 35 17 41 2 39 0 43Z',
    helicopter:'M0-30 Q8-29 8-20 L9 3 5 12 2 16 1 37 10 39 10 42 2 42 0 47Z',
    crane:'M0-34 Q8-34 8-23 L7-16 10-14 10 3 7 4 4 1 2 14 1 34 9 35 9 39 1 39 0 46Z',
    apache:'M0-37 2-37 3-33 5-31 5-17 10-14 10-7 21-5 21-9 23-9 23 3 10 0 9 6 5 9 2 10 1 35 13 36 13 39 2 39 0 47Z',
    tandem:'M0-34 Q6-34 7-25 L7 13 11 16 11 26 7 26 5 31 0 34Z',
    osprey:'M0-35 Q6-34 7-24 L7-12 30-13 30-19 38-19 38 0 31 3 29-2 7-1 7 8 3 23 20 24 20 18 22 18 22 37 20 37 20 31 4 30 0 33Z'
  };
  function drawing(art) {
    const node=svg('svg',{viewBox:'-54 -54 108 108','aria-hidden':'true',fill:'currentColor',class:'sc-plane'});
    const path=(d,extra)=>node.append(svg('path',{d,...extra}));
    function rotor(x,y,r,n,a) {
      node.append(svg('circle',{cx:x,cy:y,r,opacity:0.26,fill:'none',stroke:'currentColor','stroke-width':.8}));
      for(let i=0;i<n;i++) path('M-1 0-1.7 -19 -1.6 -40 1.1 -40 1 0Z',{transform:'translate('+x+' '+y+') rotate('+(a+i*360/n)+') scale('+(r/40)+')'});
      node.append(svg('circle',{cx:x,cy:y,r:3,fill:'#152240',stroke:'currentColor','stroke-width':1.4}));
    }
    if(art==='balloon') {
      const shell='M0-45C-28-45-42-27-36-6Q-32 5-11 29H11Q32 5 36-6C42-27 28-45 0-45Z';
      path(shell,{opacity:0.18});
      path(shell+' M0-45 C-31-45-30-7-8 29 M0-45 C31-45 30-7 8 29 M0-45 C-13-45-12-4-4 29 M0-45 C13-45 12-4 4 29 M0-45V29 M-10 29-6 38H6L10 29',{stroke:'currentColor','stroke-width':2,fill:'none'});
      path('M-7 38H7L6 46H-6Z');
    } else if (halves[art]) {
      path(halves[art]);path(halves[art],{transform:'scale(-1 1)'});
      if(art==='osprey'){rotor(-34,-20,19,3,0);rotor(34,-20,19,3,0);}
      if(art==='tandem'){rotor(0,-22,29,3,20);rotor(0,22,29,3,80);}
      if(['helicopter','crane','apache'].includes(art)) rotor(0,-7,40,art==='crane'?6:4,36);
    } else {
      // Unknown airframes get a radar symbol rather than an invented silhouette.
      for(const r of [20,40]) node.append(svg('circle',{r,stroke:'currentColor',fill:'none','stroke-width':2.5}));
      path('M0 0 0-40A40 40 0 0 1 32-24Z',{opacity:0.35});
      path('M0 0 32-24',{stroke:'currentColor','stroke-width':3});
      node.append(svg('circle',{cx:-18,cy:17,r:6}));
    }
    return node;
  }
  function identify(type) {
    const hit=catalog.get(type);
    if (hit) return hit;
    const glyph=window.StationPlaneIcons?.resolve({t:type});
    const art=({single:'prop',rotor:'helicopter',tandemRotor:'tandem',b747:'jumbo',a380:'jumbo',a340:'jumbo',fourJet:'heavy',business:'biz',triJet:'trijet',flyingWing:'wing',fighter:'fighter',balloon:'balloon',fourProp:'fourProp',twinProp:'twinProp'})[glyph?.shape];
    const name=glyph&&glyph.kind!=='unknown'?glyph.label:'Type '+type;
    return {type,name,maker:'Local sighting',color:[...type].reduce((v,c)=>v+c.charCodeAt(0),0)%6,art};
  }
  let root,api,controls,mode='collect',page=0,watchPage=0,activeRule='',ready=false;
  let stats=new Map(),aircraft=[],unavailable=false;
  const keyFor=(kind,v)=>kind+'|'+cap(v);
  function valid(kind,v){return Object.hasOwn(kinds,kind) && kinds[kind][1].test(cap(v));}
  function load() {
    try {
      const items=JSON.parse(localStorage.getItem(storageKey)||'[]');
      return new Set(Array.isArray(items)?items.filter(k=>typeof k==='string'&&k.split('|').length===2&&valid(...k.split('|'))):[]);
    } catch { unavailable=true; return new Set(); }
  }
  let rules=load();
  function status(message) {
    if(!controls)return;
    controls.status.dataset.error=String(unavailable);
    controls.status.textContent=[message,unavailable?'Storage unavailable. Changes apply only in this tab.':''].filter(Boolean).join(' ');
  }
  function change(kind,v,add=true){
    const value=cap(v), key=keyFor(kind,value);
    if(!valid(kind,value))return false;
    if(add)rules.add(key);else rules.delete(key);
    if(activeRule===key&&!add)activeRule='';
    try{localStorage.setItem(storageKey,JSON.stringify([...rules]));unavailable=false;}
    catch{unavailable=true;}
    status(add?'Watching '+value+'.':value+' removed.');
    render();
    window.dispatchEvent(new CustomEvent('adsb-watchlist-change'));
    return true;
  }
  function play(name,hex,when) {
    if(!/^~?[0-9a-f]{6}$/i.test(hex)||!count(when)||typeof api?.play!=='function')return null;
    const title='Play '+name+' · '+timestamp(when);
    const p=button('play',null,()=>api.play(hex.toLowerCase(),when),title);
    p.append(icon('play'),'Replay');
    p.dataset.focus='play-'+name;
    return p;
  }
  function card(model) {
    const {type,maker,name,art,color}=model, data=stats.get(type)||{};
    const unique=count(data.aircraft),visits=count(data.visits),seconds=count(data.seconds);
    const xp=unique*500+visits*100+Math.floor(seconds/60)*10;
    const i=tiers.reduce((i,[threshold],index)=>xp>=threshold?index:i,0);
    const tier=tiers[i],next=tiers[i+1];
    const seen=unique>0;
    const tile=getNode('article','tile');
    tile.dataset.hue=String(color);
    tile.setAttribute('aria-label',type+' · '+name);
    const star=rules.has(keyFor('type',type));
    const plane=drawing(art);
    const heading=div('top',div('name',span('type',type),span('maker',maker),getNode('h3','model',name)),plane);
    const statsBox=div('metrics');
    for(const [label,value] of [['Aircraft',number(unique)],['Visits',number(visits)],['Observed',duration(seconds)]]) {
      statsBox.append(div('metric',span('key',label),span('metric-value',value)));
    }
    const progress=div('track',span('bar'));
    const fraction=next?(xp-tier[0])/(next[0]-tier[0]):1;
    progress.firstChild.style.width=(100*fraction)+'%';
    const level=span('level',!seen?'First sighting':next?number(next[0]-xp)+' to '+next[1]:'Max tier');
    const points=div('points',div('score',span('xp',number(xp)+' XP'),level),progress);
    const last=seen?play(type,data.hex,data.last):null;
    const action=div('action',span('tier',tier[1]));
    if(last) action.append(last);
    const toggle=button('watchbtn',null,()=>change('type',type,!star));
    toggle.append(icon('star'),star?'Watching':'Watch');
    toggle.dataset.focus='watch-'+type;
    toggle.setAttribute('aria-pressed',String(star));
    toggle.setAttribute('aria-label',star?'Remove '+type+' from watchlist':'Watch '+type);
    action.append(toggle);
    tile.append(div('face',heading,statsBox,points,action));
    return tile;
  }
  function pager(panel,current,total,onChange,label) {
    if(total<=1) {panel.replaceChildren();panel.hidden=true;return;}
    panel.hidden=false;
    const direction=(offset,kind,title)=>{
      const btn=button('arrow',null,()=>onChange((current+total+offset)%total),title+' '+label);
      btn.append(icon(kind));btn.dataset.focus=kind+'-'+label;
      return btn;
    };
    const dots=div('dots');
    if(total<=8) for(let i=0;i<total;i++){
      const dot=button('dot',null,()=>onChange(i),label+' page '+(i+1));
      dot.dataset.focus='dot-'+i+'-'+label;
      if(i===current) dot.setAttribute('aria-current','true');
      dots.append(dot);
    }
    panel.replaceChildren(direction(-1,'prev','Previous'),dots,span('pagecount',(current+1)+' / '+total),direction(1,'next','Next'));
  }
  let searchRows=null;
  function visibleModels() {
    const q=cap(controls.search.value), filter=controls.filter.value;
    const matched=new Set();
    let unknown='';
    if(q){
      // Resolve callsigns to recorded aircraft only. A search never changes the type totals.
      if(!searchRows)searchRows=aircraft.map(row=>{
        const visits=Array.isArray(row.history)?row.history.map(v=>v?.[2]):[];
        const values=[row.flight,row.hex,row.reg,...visits].map(cap).filter(Boolean);
        return {type:cap(row.type),values};
      });
      for(const row of searchRows){
        const hit=row.values.find(v=>v.includes(q));
        if(!hit)continue;
        if(stats.has(row.type))matched.add(row.type);
        else if(!unknown||hit===q)unknown=hit;
      }
    }
    let list;
    if(mode==='rare'){
      list=[...stats.values()].filter(s=>s.aircraft>0&&s.aircraft<=2&&s.visits>0&&s.visits<=3)
        .sort((a,b)=>b.last-a.last||a.type.localeCompare(b.type)).map(s=>identify(s.type));
    }else{
      list=[...catalog.values()];
      // Show identified local models outside the target deck for relevant searches.
      if(q)for(const type of stats.keys())if(!catalog.has(type)&&(matched.has(type)||type.includes(q)))list.push(identify(type));
    }
    const models=list.filter(m=>{
      if(q&&!matched.has(m.type)&&!cap([m.type,m.maker,m.name].join(' ')).includes(q))return false;
      if(mode==='rare')return true;
      const found=count(stats.get(m.type)?.aircraft)>0;
      return filter==='all'||(filter==='found'&&found)||(filter==='unseen'&&!found)||(filter==='watch'&&rules.has(keyFor('type',m.type)));
    });
    const hint=matched.size?
      (mode==='rare'?'Saved flight outside the rare list. Try Collection.':'Saved flight outside this filter. Try All cards.'):
      unknown?'Saved flight '+unknown+' · Aircraft type unavailable. Try the Watchlist.':'';
    return {models,hint};
  }
  function showCards() {
    const size=smallScreen?.matches?2:6;
    const c=controls, {models,hint}=visibleModels(), total=Math.ceil(models.length/size),rare=mode==='rare';
    page=Math.min(Math.max(0,total-1),page);
    const found=[...catalog.keys()].filter(type=>stats.get(type)?.aircraft>0).length;
    c.counter.textContent=rare?'Up to 2 aircraft · 3 visits':ready?found+' of '+catalog.size+' found':catalog.size+' targets';
    c.filter.hidden=rare;
    c.grid.replaceChildren(...models.slice(page*size,(page+1)*size).map(card));
    if(!models.length){
      const empty=!ready?'Waiting for the first archive scan.':rare&&!c.search.value?'No rare types in the index yet.':c.filter.value==='watch'&&!c.search.value?'Star a card to follow that type.':hint||'No matching cards.';
      c.grid.append(div('empty',empty));
    }
    pager(c.pages,page,total,i=>{page=i; render(); if(c.deck.getBoundingClientRect().top<-100)c.deck.scrollIntoView({block:'start'});},'cards');
  }
  const expanded=new Set();
  function watchlist() {
    const c=controls, labels=[], totals=new Map(), sightings=[];
    if(rules.size)for(const row of aircraft){
      const keys=Object.keys(kinds).map(kind=>keyFor(kind,row[kind])).filter(key=>rules.has(key));
      if(!keys.length)continue;
      for(const k of keys) totals.set(k,(totals.get(k)||0)+1);
      if(!activeRule||keys.includes(activeRule))sightings.push(row);
    }
    c.matchTitle.textContent='Latest sightings · '+number(sightings.length);
    c.matchPanel.hidden=!rules.size;
    for(const key of rules) {
      const [kind,value]=key.split('|');
      const filter=button('rule-filter',null,()=>{activeRule=key===activeRule?'':key;watchPage=0;render();},'Filter sightings by '+value);
      filter.append(span('rule-key',kinds[kind][0]),span('rule-val',value),span('rule-count',number(totals.get(key)||0)));
      filter.setAttribute('aria-pressed',String(activeRule===key));filter.dataset.focus='key-'+key;
      const remove=button('remove',null,()=>change(kind,value,false),'Remove '+value);
      remove.dataset.focus='del-'+key;remove.append(icon('remove'));
      labels.push(div('rule',filter,remove));
    }
    if(!labels.length)labels.push(span('hint','Star a card or add an aircraft above.'));
    c.tags.replaceChildren(...labels);
    c.reset.hidden=!activeRule;
    const pageCount=Math.ceil(sightings.length/12);
    watchPage=Math.min(Math.max(0,pageCount-1),watchPage);
    const rows=sightings.slice(watchPage*12,watchPage*12+12).map(row=>{
      const text=cap(row.flight)||cap(row.reg)||cap(row.hex);
      const meta=[cap(row.reg),cap(row.hex)].filter(x=>x&&x!==text);
      const identity=div('id',span('identity',text),span('hint',meta.join(' · ')));
      const when=span('when',timestamp(row.last));
      const open=play(cap(row.hex),row.hex,row.last);
      const line=div('line',identity,span('kind',cap(row.type)||'—'),when);
      if(open)line.append(open);
      if(!row.history?.length)return line;
      const recent=getNode('details','visits');
      recent.open=expanded.has(row.hex);
      recent.ontoggle=()=>recent.open?expanded.add(row.hex):expanded.delete(row.hex);
      recent.append(getNode('summary','vtitle',number(row.visits)+(row.visits===1?' visit':' visits')+' · First seen '+timestamp(row.first)));
      for(const [start,end,call] of row.history){
        const replay=play(cap(row.hex)+'-'+start,row.hex,start);
        const info=div('vrow',span('identity',call||cap(row.hex)),span('when',timestamp(start)),
          span('hint',start===end?'One sample':duration(Math.round((end-start)/1000))));
        if(replay)info.append(replay);
        recent.append(info);
      }
      if(row.visits>row.history.length)recent.append(span('hint','Showing the eight most recent visits.'));
      return div('visitgroup',line,recent);
    });
    c.list.replaceChildren(...(rows.length?rows:[span('hint',ready?'No matches in the index yet.':'Waiting for the first archive scan.')]));
    pager(c.watchPages,watchPage,pageCount,i=>{watchPage=i;render();if(c.matchPanel.getBoundingClientRect().top<-100)c.matchPanel.scrollIntoView({block:'start'});},'sightings');
  }
  function render() {
    if(!root||!controls)return;
    const focus=root.contains(document.activeElement)?document.activeElement.dataset.focus:null;
    for(const [k,button] of Object.entries(controls.modes)) button.setAttribute('aria-pressed',String(mode===k));
    controls.watchCount.textContent=String(rules.size);
    controls.watching.hidden=mode!=='watch';
    controls.deck.hidden=controls.toolbar.hidden=mode==='watch';
    if(mode==='watch')watchlist();else showCards();
    if(focus) [...root.querySelectorAll('[data-focus]')].find(el=>el.dataset.focus===focus)?.focus({preventScroll:true});
  }
  function mount(container,actions={}) {
    root=container; api=actions;
    root.classList.add('sky-spot');
    const modes={};
    for(const [key,label] of [['collect','Collection'],['rare','Rare here'],['watch','Watchlist']]) {
      modes[key]=button('mode',label,()=>{
        if(mode===key)return;
        mode=key;page=watchPage=0;search.value='';filter.value='all';activeRule='';status('');render();
      });
    }
    const watchCount=span('watchcount','0');
    modes.watch.append(watchCount);
    const search=getNode('input','search');
    search.type='search';search.placeholder='Type, callsign, hex or reg';search.maxLength=50;
    search.setAttribute('aria-label','Search by callsign, hex, registration, type, model or manufacturer');
    const filter=select('Collection filter',[['all','All cards'],['unseen','Unseen'],['found','Found'],['watch','Watching']]);
    search.oninput=filter.onchange=()=>{page=0;render();};
    const counter=span('counter');
    const toolbar=div('toolbar',counter,div('searchbox',icon('search'),search),filter);
    const rail=div('rail',div('modes',...Object.values(modes)),toolbar);
    const grid=div('grid'),pages=div('pages'),deck=div('deck',grid,pages);
    const form=getNode('form','form');
    const kind=select('Watch by',Object.entries(kinds).map(([k,[v]])=>[k,v]));
    const value=getNode('input','value');
    value.required=true;value.maxLength=19;value.autocomplete='off';value.spellcheck=false;
    const add=getNode('button','add','Add to watchlist');add.type='submit';
    kind.onchange=()=>{value.placeholder=kinds[kind.value][2];value.setAttribute('aria-label',kinds[kind.value][0]);value.setCustomValidity('');};
    kind.onchange();
    value.oninput=()=>value.setCustomValidity('');
    form.append(kind,value,add);
    form.onsubmit=e=>{
      e.preventDefault();
      const k=kind.value,v=cap(value.value);
      if(!valid(k,v)){
        value.setCustomValidity('Enter a valid '+kinds[k][0].toLowerCase()+', such as '+kinds[k][2]+'.');
        value.reportValidity();return;
      }
      activeRule='';watchPage=0;change(k,v);value.value='';value.focus();
    };
    const tags=div('tags'),watchPages=div('pages'),matchTitle=getNode('h2','heading');
    const reset=button('reset','Show all',()=>{activeRule='';watchPage=0;render();});
    const list=div('matches');
    const matchPanel=div('matched',div('sectionhead',matchTitle,reset),list,watchPages);
    const watching=div('watching',div('editor',form,tags,span('hint','Saved in this browser · Select a watch to filter.')),matchPanel);
    const help=getNode('details','help');
    help.append(getNode('summary','summary','How matches and points work'));
    for(const text of [
      'Cards count distinct ICAO addresses, visits and time seen in indexed station recordings. Only observations within 30 seconds of each other add time. A gap of 15 minutes starts another visit. Replay opens the latest indexed sighting.',
      AdsbStation.simulated ? 'Sample aircraft use synthetic model and registration data. Your watchlist here stays separate from live traffic.' : 'Types and registrations come from the decoder or a local aircraft database. You can still watch an address or callsign when type data is missing.',
      'Search checks callsigns from recent visits, registrations and hex addresses. A flight needs a recorded type to match a card. Card totals and Replay cover the entire type.',
      'Type codes can cover several models. The illustrations and model names are examples. Unseen means no identified match in the index. Some aircraft transmit too little data to identify.',
      'Rare here includes identified types with up to two aircraft and three visits in this index. This changes as more recordings are processed.',
      'Each type earns 500 XP per aircraft, 100 per visit and 10 per full minute observed. Tier thresholds in XP are '+tiers.slice(1).map(([xp,label])=>label+' '+number(xp)).join(' · ')+'.',
      'Watchlist matches are exact. Callsigns and registrations use the latest saved values for each aircraft address. Times are local to the station. The list stays in this browser at this dashboard address.'
    ])help.append(getNode('p','note',text));
    const message=div('message');message.setAttribute('role','status');
    controls={modes,watchCount,search,filter,counter,toolbar,grid,pages,deck,tags,watchPages,matchTitle,reset,list,matchPanel,watching,status:message};
    root.replaceChildren(rail,message,deck,watching,help);
    status('');render();
  }
  function update(data) {
    if(!data||!Array.isArray(data.types)||!Array.isArray(data.aircraft))return;
    ready=true;
    stats=new Map();
    for(const s of data.types) if(s&&valid('type',s.type)) {
      const type=cap(s.type);
      stats.set(type,{...s,type});
    }
    searchRows=null;
    aircraft=data.aircraft.filter(a=>a&&typeof a.hex==='string');
    render();
  }
  const smallScreen=window.matchMedia?.('(max-width:675px)');
  smallScreen?.addEventListener?.('change',e=>{
    // Keep the page containing the first visible target when switching layouts.
    page=e.matches?page*3:Math.floor(page/3);render();
  });
  window.addEventListener('storage',event=>{
    if(event.key!==storageKey&&event.key!==null)return;
    rules=load();if(!rules.has(activeRule))activeRule='';render();
    window.dispatchEvent(new CustomEvent('adsb-watchlist-change'));
  });
  window.SkyCards=Object.freeze({mount,update,watch:hex=>change('hex',hex),has:hex=>rules.has(keyFor('hex',hex))});
})();

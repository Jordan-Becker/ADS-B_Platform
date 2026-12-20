/* The station only publishes local JSON. Browser settings stay on this device. */
(() => {
  'use strict';
  const el=id=>document.getElementById(id);
  const format=new Intl.DateTimeFormat('en-US',{timeZone:AdsbStation.tz,month:'short',day:'numeric',year:'numeric'});
  const clock=new Intl.DateTimeFormat('en-US',{timeZone:AdsbStation.tz,hour:'numeric',minute:'2-digit'});
  const revisions={};
  const sections={spotting:'cards',coverage:'heat',records:'records'};
  let health=null,active='',job=null,ticket=0;
  const api={
    day:d=>window.SkyHealth.day(d),
    available:d=>!!health?.daily?.[d],
    play(hex,ms) {
      if(!/^~?[0-9a-f]{6}$/i.test(hex)||!Number.isSafeInteger(ms))return;
      location.hash='replay?at='+Math.floor(ms/1000)+'&aircraft='+hex+'&frame='+ms;
      window.scrollTo(0,0);
    }
  };
  const modules={heat:window.SkyHeat,cards:window.SkyCards,records:window.SkyRecords};
  window.SkyHealth.mount({daily:el('sky-daily'),feeders:el('sky-feeders'),gains:el('sky-gains')},api);
  const mounted=new Set();
  function init(key) {
    if(!key || mounted.has(key))return;
    modules[key].mount(el('sky-'+key),api);
    mounted.add(key);
  }
  function collection(obj) {
    const aircraft=[], stats=new Map();
    for(const [hex,type,reg,flight,first,last,visits,seconds,days,history] of obj.rows) {
      if(hex.startsWith('~'))continue;
      aircraft.push({hex,type,reg,flight,first,last,visits,seconds,days,history:history?JSON.parse(history):[]});
      if(!type)continue;
      if(!stats.has(type))stats.set(type,{type,aircraft:0,visits:0,seconds:0,hex,last});
      const s=stats.get(type);
      s.aircraft++;s.visits+=visits;s.seconds+=seconds;
      if(s.last<last){s.last=last;s.hex=hex;}
    }
    return {aircraft,now:obj.now,types:Array.from(stats.values())};
  }
  function note(page,text,bad=false) {
    const n=el('sky-note-'+page);
    if(!n)return;
    n.textContent=text;n.hidden=!text;n.classList.toggle('sky-problem',bad);
  }
  async function file(name,signal) {
    const resp=await fetch('./spotter-data/'+name+'.json',{cache:'no-store',mode:'same-origin',redirect:'error',signal});
    if(!resp.ok)throw Error('Report unavailable');
    return resp.json();
  }
  async function refresh(force=false) {
    const page=active,key=Object.hasOwn(sections,page)?sections[page]:null;
    if(document.hidden||(!key&&!['trends','system'].includes(page)) || (job&&!force))return;
    const id=++ticket;
    job?.abort();
    const controller=job=new AbortController();
    const timer=setTimeout(()=>controller.abort(),40000);
    const get=k=>file(k,controller.signal);
    try {
      if(page==='trends'||page==='system'||page==='records'){
        // A late receiver report should not prevent opening flight records.
        const h=await get('health').catch(error=>{
          if(page!=='records' || controller.signal.aborted)throw error;
          return null;
        });
        if(id!==ticket)return;
        health=h;window.SkyHealth.update(h);
        if(!key) {
          const stale=!h.waiting && Date.now()-1000*h.ts>150000;
          note(page,stale?'Receiver report delayed · '+clock.format(h.ts*1000):'',stale);return;
        }
      }
      const s=await get('status');
      if(id!==ticket)return;
      if(force||revisions[key]!==s.revision) {
        const d=await get(key);
        if(id!==ticket)return;
        modules[key].update(key==='cards'?collection(d):d);
        revisions[key]=s.revision;
      }
      let msg=[];
      if(page==='records' && !health)msg.push('Daily report pending');
      if(s.issue)msg.push(s.issue);
      const stale=!s.waiting && Date.now()-1000*s.ts>150000;
      if(stale)msg.push('Index offline');
      if(s.building)msg.push('Indexing older recordings');
      if(s.first && s.last) {
        msg.push('Since '+format.format(s.first));
        msg.push('Latest '+format.format(s.last)+' at '+clock.format(s.last));
      } else if(!s.issue)msg.push('Waiting for recorded aircraft');
      if(s.bad_days)msg.push(s.bad_days+' unreadable day indexes');
      if(s.skipped)msg.push(s.skipped.toLocaleString('en-US')+' unreadable segments');
      note(page,msg.join('  ·  '),!!s.issue||!!s.bad_days||!!s.skipped||stale);
    } catch(e) {
      if(id===ticket)note(page,'Report unavailable · Retrying automatically',true);
    } finally {
      clearTimeout(timer);
      if(id===ticket)job=null;
    }
  }
  const watch=el('sky-addwatch');
  function syncWatch() {
    const h=window.StationReplay.trailContext()?.hex;
    watch.hidden=!h||!/^[0-9a-f]{6}$/i.test(h);
    if(watch.hidden)return;
    const added=window.SkyCards.has(h);
    watch.textContent=added?'Watching · View list':'Watch aircraft';
    watch.title=(added?'See watchlist for ':'Add to watchlist · ')+h.toUpperCase();
  }
  watch.onclick=()=>{
    const h=window.StationReplay.trailContext()?.hex;
    if(!h)return;
    if(window.SkyCards.has(h))location.hash='spotting?watch';
    else window.SkyCards.watch(h);
    syncWatch();
  };
  const observer=new MutationObserver(()=>requestAnimationFrame(syncWatch));
  for(const id of ['replay-selection','replay-detail','replay-state'])
    observer.observe(el(id),{childList:true,subtree:true,characterData:true});
  window.addEventListener('adsb-watchlist-change',syncWatch);
  function route() {
    const page=location.hash.slice(1).split('?')[0].toLowerCase();
    if(page==='content')return;
    ++ticket;
    job?.abort();job=null;active=page;
    const key=Object.hasOwn(sections,page)?sections[page]:null;
    init(key);
    if(page==='spotting'&&location.hash.endsWith('?watch')) {
      el('sky-cards').querySelector('.sc-watchcount')?.parentElement?.click();
      window.scrollTo(0,0);
    }
    if(page==='replay')syncWatch();
    refresh(true);
  }
  route();
  window.addEventListener('hashchange',route);
  el('refresh').addEventListener('click',()=>refresh(true));
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
  setInterval(()=>refresh(),30000);
})();

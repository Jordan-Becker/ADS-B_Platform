'use strict';
(() => {
  const $ = name => document.getElementById('air-events-' + name);
  const folder = './aircraft-events/';
  const zone = AdsbStation.tz;
  const dateFmt = new Intl.DateTimeFormat('en-US', {timeZone: zone, year: 'numeric', month: 'short', day: 'numeric'});
  const clockFmt = new Intl.DateTimeFormat('en-US', {timeZone: zone, hour: 'numeric', minute: '2-digit', second: '2-digit', timeZoneName: 'short'});
  const names = {monitoring:'Monitoring', waiting:'Waiting for decoder', stale:'Decoder delayed', stopped:'Stopped', error:'Check monitor'};
  const validTime = t => Number.isFinite(t) && t > 0 && t < 8640000000000;
  const shownTime = t => dateFmt.format(t*1000) + ' · ' + clockFmt.format(t*1000);
  const dnum = (n, places=0) => Number.isFinite(n) ? n.toLocaleString('en-US',{maximumFractionDigits:places}) : '';
  const distance = n => Number.isFinite(n) ? dnum(n, 2)+' NM' : '';
  const own = (o,k) => Object.prototype.hasOwnProperty.call(o,k);
  let opened=false, timer=0, request=null, index=null, kind='all', cursors=[null], next=null, viewToken='';
  const nodes = new Map();
  const el = (tag, cls, txt) => {
    const e = document.createElement(tag);
    if (cls) e.className=cls;
    if (txt!==undefined) e.textContent=txt;
    return e;
  };
  function message(txt) {
    if ($('message').textContent!==txt) $('message').textContent=txt;
    $('message').hidden=!txt;
  }
  async function read(file, signal) {
    const r=await fetch(folder+file,{signal,cache:'no-store'});
    if(!r.ok) throw Error('HTTP '+r.status);
    const doc=await r.json();
    if(doc?.version!==1) throw Error('Event data format is unavailable');
    return doc;
  }
  function showMonitor(doc) {
    if(doc?.waiting){
      $('monitor').textContent='Waiting for receiver';
      $('monitor').dataset.health='dim';
      $('sample').textContent='';
      return;
    }
    const fresh=doc && validTime(doc.updated) && Math.abs(Date.now()/1000-doc.updated)<=45;
    const sampleFresh=doc && validTime(doc.lastSample) && Math.abs(Date.now()/1000-doc.lastSample)<=45;
    const state=!fresh?'unknown':doc.state==='monitoring'&&!sampleFresh?'stale':doc.state;
    $('monitor').textContent=own(names,state)?names[state]:'Status unavailable';
    $('monitor').dataset.health=state==='monitoring'?'good':'warn';
    const detail=validTime(doc?.lastSample)?'Last sample '+shownTime(doc.lastSample):'';
    $('sample').textContent=state==='monitoring'?detail:[doc?.detail,detail].filter(Boolean).join(' · ');
  }
  function showSummary(doc) {
    const s=doc.summary || {};
    $('range').textContent=distance(s.record_nm)||'—';
    $('ranges').textContent=dnum(s.range_count)||'0';
    $('emergencies').textContent=dnum(s.emergency_count)||'0';
    const source=s.baseline_source==='coverage'?'Station coverage baseline':s.baseline_source==='first_observations'?'From first observations':'';
    $('baseline').textContent=source;
    $('period').textContent=validTime(s.since)?'Monitoring since '+dateFmt.format(s.since*1000):'Station local time';
  }
  function showEvent(row, item) {
    const range=item.kind==='range';
    const stamp=range && validTime(item.peak_ts)?item.peak_ts:item.ts;
    const time=row.children[0], body=row.children[1], actions=row.children[2];
    if(validTime(stamp)){
      time.dateTime=new Date(stamp*1000).toISOString();
      time.replaceChildren(el('span','',dateFmt.format(stamp*1000)),el('span','',clockFmt.format(stamp*1000)));
    } else time.textContent='Time unavailable';
    const title=range?'New range record'+(distance(item.range_nm)?' · '+distance(item.range_nm):''):(item.label ? 'Reported · '+item.label : 'Emergency indication');
    const aircraft=[item.flight?.trim(),item.hex?.toUpperCase()].filter(Boolean).join(' · ') || 'Unidentified aircraft';
    const details=[];
    if(range && Number.isFinite(item.previous_nm))details.push('Previous '+distance(item.previous_nm));
    if(!range){
      const codes=Array.isArray(item.squawks_seen)?item.squawks_seen.filter(s=>/^[0-7]{4}$/.test(s)):[];
      if(codes.length>1)details.push('Squawks observed '+codes.join(' → '));
      else if(item.squawk)details.push('Squawk '+item.squawk);
    }
    if(!range && distance(item.range_nm))details.push(distance(item.range_nm)+' from the station');
    if(Number.isFinite(item.bearing))details.push(Math.round(item.bearing)%360+'° true');
    if(Number.isFinite(item.alt_ft))details.push(dnum(item.alt_ft)+' ft');
    if(Number.isFinite(item.lat) && Number.isFinite(item.lon))details.push(item.lat.toFixed(3)+'°, '+item.lon.toFixed(3)+'°');
    if(!range && validTime(item.ended_ts)){
      if(item.end_reason==='signal_timeout' && validTime(item.last_ts))details.push('Signal timed out · last indication '+shownTime(item.last_ts));
      else if(item.end_reason==='cleared')details.push('Indication cleared '+shownTime(item.ended_ts));
      else details.push('Observation ended '+shownTime(item.ended_ts));
    }
    body.replaceChildren(el('h3','',title),el('p','air-event-aircraft',aircraft));
    if(details.length)body.append(el('p','',details.join(' · ')));
    actions.replaceChildren();
    if(validTime(stamp) && /^~?[0-9a-f]{6}$/i.test(item.hex)){
      const replay=el('a','subtlebtn air-event-replay','Open Playback');
      replay.href='#replay?at='+Math.floor(stamp)+'&aircraft='+encodeURIComponent(item.hex.toLowerCase());
      replay.setAttribute('aria-label','Open Playback for '+aircraft+' at '+shownTime(stamp));
      actions.append(replay);
    }
    row.dataset.kind=item.kind;
  }
  function renderRows(rows) {
    const list=$('log'), ids=new Set(rows.map(r=>r.id));
    for(const [id,entry] of nodes) if(!ids.has(id)){entry.row.remove();nodes.delete(id);}
    rows.forEach((item,i)=>{
      let entry=nodes.get(item.id);
      if(!entry){
        const row=el('li','air-event-record');
        row.dataset.id=String(item.id);
        const samples=el('div','air-event-samples');
        row.append(el('time'),el('div'),el('div','air-event-links'),samples);
        if(window.StationEventSamples?.attach)window.StationEventSamples.attach(samples,item.id);
        else {
          const link=el('a','textlink','Aircraft samples (JSON)');
          link.href=folder+'tracks/'+item.id+'.json';
          link.download='aircraft-event-'+item.id+'.json';
          samples.append(link);
        }
        entry={row,sig:''};nodes.set(item.id,entry);
      }
      const sig=JSON.stringify(item);
      if(sig!==entry.sig){showEvent(entry.row,item);entry.sig=sig;}
      if(list.children[i]!==entry.row)list.insertBefore(entry.row,list.children[i]||null);
    });
  }
  function updateButtons() {
    $('newer').disabled=request!==null || cursors.length<=1;
    $('older').disabled=request!==null || next===null;
  }
  function validRows(rows) {
    if(!Array.isArray(rows) || rows.some(item=>!item || !Number.isSafeInteger(item.id) || item.id<1 ||
      (item.kind!=='range' && item.kind!=='emergency')))throw Error('Event history format is unavailable');
    return rows.slice().sort((a,b)=>b.id-a.id);
  }
  // Stable IDs keep older pages in place as new flights are recorded. A filtered
  // search reads at most five disk pages per click even over years of history.
  async function history(doc, before, signal) {
    const found=[], amount=doc.pageSize;
    let ceiling=before ?? Infinity, page=doc.maxPage, reads=0, more=null;
    function collect(events) {
      for(const item of validRows(events)){
        if(item.id>=ceiling)continue;
        ceiling=item.id;
        if(kind==='all' || item.kind===kind)found.push(item);
        if(found.length===amount) return true;
      }
      return false;
    }
    if(before===null && collect(doc.latest))return {rows:found,more:ceiling>1?ceiling:null};
    if(Number.isFinite(ceiling))page=Math.min(page,Math.ceil((ceiling-1)/amount));
    while(page>=1 && reads<5) {
      const data=await read('pages/'+page+'.json',signal);
      if(data.page!==page)throw Error('Event history page changed');
      if(collect(data.events)){more=ceiling>1?ceiling:null;break;}
      page--; reads++;
      if(reads===5 && page>=1)more=page*amount+1;
    }
    return {rows:found,more};
  }
  async function refresh(force=false) {
    if(!opened || document.hidden || (request && !force))return;
    request?.abort();
    const task=new AbortController(); request=task; updateButtons();
    const timeout=setTimeout(()=>task.abort(),15000);
    const current=()=>opened && request===task;
    const monitor=read('status.json',task.signal).then(doc=>{if(current())showMonitor(doc);},
      ()=>{if(current())showMonitor(null);});
    try {
      const doc=await read('index.json',task.signal);
      if(!Number.isSafeInteger(doc.maxPage) || doc.maxPage<0 || !Number.isSafeInteger(doc.pageSize) ||
          doc.pageSize<1 || doc.pageSize>1000 || !Array.isArray(doc.latest))throw Error('Unknown event index');
      if(!current())return;
      const before=cursors[cursors.length-1];
      const token=[doc.updated,doc.total,kind,before].join('|');
      if(force || token!==viewToken){
        const result=await history(doc,before,task.signal);
        if(!current())return;
        renderRows(result.rows);next=result.more;viewToken=token;
        const none=doc.total===0?'No aircraft events recorded yet.':
          next!==null?'No matching events on these pages. Choose Older to continue.':'No matching events on these pages.';
        message(result.rows.length?'':none);
      } else if($('message').dataset.error==='true') {
        // The saved copy is still current; restore its normal status after an interruption.
        message(nodes.size?'':doc.total?'No matching events on these pages.':'No aircraft events recorded yet.');
      }
      index=doc;showSummary(doc);$('message').dataset.error='false';
    } catch(e) {
      if(current()){
        $('message').dataset.error='true';
        message(index?'Could not update this view. Showing the last loaded entries. Use Refresh to retry.':
          'The event log is unavailable. Use Refresh to retry.');
      }
    } finally {
      await monitor;clearTimeout(timeout);
      if(current()){request=null;updateButtons();}
    }
  }
  $('filters').addEventListener('click',e=>{
    const b=e.target.closest('button[data-kind]');
    if(!b || !['all','range','emergency'].includes(b.dataset.kind) || kind===b.dataset.kind)return;
    kind=b.dataset.kind;cursors=[null];next=null;viewToken='';
    for(const f of $('filters').querySelectorAll('button'))f.setAttribute('aria-pressed',String(f===b));
    renderRows([]); message('Reading events…'); refresh(true);
  });
  $('older').addEventListener('click',()=>{
    if(next===null || request)return;
    cursors.push(next); refresh(true);
  });
  $('newer').addEventListener('click',()=>{
    if(cursors.length>1 && !request){cursors.pop();refresh(true);}
  });
  window.StationAircraftEvents={
    open(){if(opened)return;opened=true;if(!index)message('Reading events…');refresh(true);timer=setInterval(()=>refresh(),10000);},
    close(){opened=false;clearInterval(timer);request?.abort();request=null;},
    refresh:()=>refresh(true),
    replayTarget(){
      if(!location.hash.toLowerCase().startsWith('#replay?'))return null;
      const p=new URLSearchParams(location.hash.slice(location.hash.indexOf('?')+1));
      const raw=p.get('at'), hex=p.get('aircraft');
      if(!/^\d{1,11}$/.test(raw) || !validTime(Number(raw)) || !/^~?[a-f\d]{6}$/i.test(hex))return null;
      return {ms:Number(raw)*1000,hex:hex.toLowerCase()};
    }
  };
})();

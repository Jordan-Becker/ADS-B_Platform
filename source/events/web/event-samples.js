'use strict';
(() => {
  const clock = new Intl.DateTimeFormat('en-US', {
    timeZone:AdsbStation.tz, hour:'numeric', minute:'2-digit', second:'2-digit'
  });
  const columns = ['ts','flight','type','category','t','r','squawk','emergency','alt_baro','alt_geom','gs','track',
    'baro_rate','geom_rate','ias','tas','mach','rssi','messages','seen','seen_pos','lat','lon','mlat','tisb'];
  function element(tag, text, className) {
    const node=document.createElement(tag);
    if(text!==undefined) node.textContent=text;
    if(className) node.className=className;
    return node;
  }
  function csvCell(value) {
    if(value==null)return '';
    if(typeof value==='number')return Number.isFinite(value)?String(value):'';
    let s=Array.isArray(value)?value.join(' '):String(value);
    if(/^[\s]*[=+@-]/.test(s)||/^[\t\r\n]/.test(s))s="'"+s;
    return '"'+s.replaceAll('"','""')+'"';
  }
  function downloadCsv(doc) {
    const rows=[['event_id','hex','time_utc',...columns]];
    for(const sample of doc.samples) rows.push([doc.event_id,doc.hex,new Date(sample.ts*1000).toISOString(),...columns.map(k=>sample[k])]);
    const csv=rows.map(row=>row.map(csvCell).join(',')).join('\r\n')+'\r\n';
    const url=URL.createObjectURL(new Blob(['\uFEFF',csv],{type:'text/csv;charset=utf-8'}));
    const link=element('a');link.download='aircraft-event-'+doc.event_id+'.csv';link.href=url;
    document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  function drawClip(body,doc,url,refresh) {
    const notes = {recording:'Recording the event window.',partial:'Partial window · receiver observations have gaps.',complete:'Recording window complete.'};
    const count=doc.samples.length;
    const status=element('p',count+' aircraft sample'+(count===1?'':'s')+' · '+(notes[doc.status]||''));
    body.replaceChildren(status);
    const tools=element('div',undefined,'event-clip-tools');
    const raw=element('a','Download JSON'); raw.href=url; raw.download='aircraft-event-'+doc.event_id+'.json';
    const csv=element('button','Download CSV','subtlebtn');csv.type='button';csv.addEventListener('click',()=>downloadCsv(doc));
    tools.append(csv,raw);
    if(doc.status==='recording')tools.append(refresh);
    body.append(tools);
    if(!count)return;
    const wrapper=element('div',undefined,'event-clip-table');wrapper.tabIndex=0;
    wrapper.setAttribute('role','region');wrapper.setAttribute('aria-label','Recorded aircraft samples, scroll for more');
    const table=element('table'); const top=table.createTHead().insertRow();
    for(const h of ['Station time','From trigger','Baro alt (ft)','Ground speed (kt)','Signal (dBFS)','Squawk','Status','Latitude','Longitude']){
      const th=element('th',h);th.scope='col';top.append(th);
    }
    const lines=table.createTBody();
    for(const sample of doc.samples){
      const tr=lines.insertRow(), offset=Math.round(sample.ts-doc.trigger_ts);
      if(Math.abs(offset)<1)tr.classList.add('clip-trigger');
      const position=k=>Number.isFinite(sample[k])?sample[k].toFixed(4):null;
      for(const cell of [clock.format(sample.ts*1000),(offset>0?'+':'')+offset+' s',
        sample.alt_baro==='ground'?'Ground':sample.alt_baro,sample.gs,sample.rssi,sample.squawk,
        sample.emergency,position('lat'),position('lon')]){
        tr.append(element('td',cell??'—'));
      }
    }
    wrapper.append(table);body.append(wrapper);
  }
  function attach(host,id) {
    if(!Number.isSafeInteger(id)||id<1)return;
    const url='./aircraft-events/tracks/'+id+'.json';
    const details=element('details',undefined,'event-clip'), summary=element('summary','Recorded samples');
    const body=element('div',undefined,'event-clip-body');
    const refresh=element('button','Refresh samples','subtlebtn');refresh.type='button';
    let busy=false;
    async function load() {
      if(busy)return;
      busy=true;body.replaceChildren(element('p','Loading samples…'));
      try {
        const response=await fetch(url,{cache:'no-store',credentials:'same-origin'});
        if(!response.ok)throw Error('Unavailable');
        const doc=await response.json();
        if(doc.version!==1||doc.event_id!==id||!Number.isFinite(doc.trigger_ts)||!Array.isArray(doc.samples)
          ||!doc.samples.every(s=>s&&Number.isFinite(s.ts)&&Math.abs(s.ts)<8.64e12))throw Error('Invalid clip');
        drawClip(body,doc,url,refresh);
      } catch {
        body.replaceChildren(element('p','Saved samples are unavailable for this event.'),refresh);
      } finally {busy=false;}
    }
    refresh.addEventListener('click',load);
    details.addEventListener('toggle',()=>{if(details.open)load();});
    details.append(summary,body);host.append(details);
  }
  window.StationEventSamples={attach};
})();

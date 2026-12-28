/* ADS-B Platform • Local receiver reports. No tuner commands or network writes. */
(() => {
  'use strict';
  const zone = AdsbStation.tz;
  const clock = new Intl.DateTimeFormat('en-US', {month:'short',day:'numeric',hour:'numeric',minute:'2-digit',timeZone:zone});
  const calendar = new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',year:'numeric',timeZone:'UTC'});
  const dayLabel = ymd => calendar.format(new Date(ymd+'T12:00:00Z'));
  const value = (x,unit='',p=1) => Number.isFinite(x) ? x.toLocaleString('en-US',{maximumFractionDigits:p})+unit : '—';
  const elapsed = sec => sec<60 ? sec+'s' : sec<3600 ? Math.floor(sec/60)+'m '+sec%60+'s' : Math.floor(sec/3600)+'h '+Math.floor(sec%3600/60)+'m';
  const stamp = sec => clock.format(sec*1000);
  const el = (tag, cls, text) => {
    const node=document.createElement(tag);
    if (cls) node.className=cls;
    if (text!==undefined) node.textContent=text;
    return node;
  };
  const group = (cls, ...parts) => { const g=el('div',cls);g.append(...parts);return g; };
  const icons={
    daily:'M4 5h16v16H4z M4 10h16 M8 3v4 M16 3v4 M8 14h2 M14 14h2 M8 17h2',
    gains:'M5 3v9 M5 17v4 M3 12h4v5H3z M12 3v4 M12 12v9 M10 7h4v5h-4z M19 3v11 M19 19v2 M17 14h4v5h-4z',
    feeders:'M3 14h4l3-8 4 13 3-8 2 3h2'
  };
  function icon(key) {
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    const path=document.createElementNS(svg.namespaceURI,'path');
    for(const [k,v] of Object.entries({viewBox:'0 0 24 24',stroke:'currentColor','stroke-linecap':'round','stroke-linejoin':'round','stroke-width':'1.8',fill:'none','aria-hidden':'true'}))svg.setAttribute(k,v);
    path.setAttribute('d',icons[key]);svg.append(path);return svg;
  }
  const state={date:'',days:'1',base:'',report:null,parts:{}};
  function panel(root,key,title,helpTitle,helpText) {
    const card=el('section','shx-card shx-'+key);
    const heading=el('h2');heading.append(icon(key),document.createTextNode(title));
    const label=el('label','shx-select');
    const sel=el('select');label.append(sel);
    const controls=group('shx-controls',label);
    const body=group('shx-content');
    const help=el('details','shx-help');help.append(el('summary',null,helpTitle));
    helpText.forEach(copy=>help.append(el('p',null,copy)));
    card.append(group('shx-top',heading,controls),body,help);root.append(card);
    state.parts[key]={body,sel,card,label,controls};
    return state.parts[key];
  }
  function options(sel,items,key) {
    const hash=JSON.stringify(items);
    if(sel.dataset.options!==hash){
      sel.replaceChildren(...items.map(([name,val])=>new Option(name,val)));
      sel.dataset.options=hash;
    }
    sel.value=key;
  }
  function tile(label,number,note) {
    return group('shx-tile',el('span',null,label),el('strong',null,number),el('small',null,note));
  }
  function line(label,text,tone='') {return group('shx-line',el('span',null,label),el('strong',tone,text));}
  function foot(text){return el('div','shx-note',text);}
  function installDaily(root){
    const daily=panel(root,'daily','Daily receiver report','How to read this report',[
      'Station time. Each entry covers the available minute readings for the selected date. Today is still in progress. Missing readings are excluded from averages.',
      'Peak rate, aircraft count and CPU temperature are peaks of one-minute averages. Range is the farthest direct position. Dropped samples count minutes with at least one reported SDR sample loss.',
      'Reports cover up to 30 dates. The first reports use the minute history still available on the receiver.'
    ]);
    daily.sel.setAttribute('aria-label','Report date');
    daily.sel.onchange=()=>{state.date=daily.sel.value===state.report?.today?'':daily.sel.value;drawDay();};
    const csv=el('button','shx-save','Save CSV');csv.type='button';
    csv.onclick=()=>{
      const day=state.date||state.report?.today, row=state.report?.daily?.[day];
      if(!row)return;
      const keys=Object.keys(row).filter(k=>/^[a-z_]+$/.test(k));
      const content=[['station_date',...keys],[day,...keys.map(k=>Number.isFinite(row[k])?row[k]:'')]].map(r=>r.join(',')).join('\r\n')+'\r\n';
      const url=URL.createObjectURL(new Blob([content],{type:'text/csv;charset=utf-8'}));
      const anchor=el('a');anchor.href=url;anchor.download='receiver-'+day+'.csv';
      document.body.append(anchor);anchor.click();anchor.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
    };
    daily.controls.append(csv);daily.csv=csv;
  }
  function drawDay(){
    const part=state.parts.daily;
    if(!part)return;
    const {sel,body,csv}=part;
    const {today,daily={}}=state.report||{};
    const day=state.date||today;
    const list=[...new Set([day,today,...Object.keys(daily)].filter(Boolean))].sort().reverse();
    options(sel,list.map(key=>[key===today?'Today · '+dayLabel(key):dayLabel(key),key]),day||'');
    const item=daily[day];
    csv.disabled=!item;
    if(!item){
      body.replaceChildren(foot(!state.report?'Loading receiver history…':day===today?'Waiting for today’s first minute.':'No receiver history saved for '+dayLabel(day)+'.'));
      return;
    }
    const dropped=item.drop_checked ? value(item.drop_minutes,' min') : '—';
    const tiles=group('shx-tiles',
      tile('Average rate',value(item.avg_msg_s,' msg/s'),'Peak '+value(item.peak_msg_s,' msg/s')),
      tile('Aircraft heard',value(item.avg_aircraft),'Average · peak '+value(item.peak_aircraft)),
      tile('Farthest position',value(item.max_range_nm,' NM'),'Direct ADS-B'),
      tile('Peak CPU temp',value(item.peak_temp_c,' °C'),'Average load '+value(item.avg_cpu_pct,'%')));
    const sub=group('shx-daily-sub',
      line('Recorded minutes',value(item.minutes)+' / '+value(item.expected)),
      line('Rate samples',value(item.rate_minutes,' min')),
      line('Strong messages',value(item.avg_strong_pct,'%',2)),
      line('SDR loss',dropped+(item.drop_checked?' of '+value(item.drop_checked):''),item.drop_minutes?'shx-warn':''));
    body.replaceChildren(tiles,sub);
  }
  function installGains(root) {
    const {sel,label}=panel(root,'gains','Gain comparison','How to compare tuner settings',[
      'The last seven days are grouped by tuner gain. Rows need three consecutive minutes ending on the same gain, no hardware AGC, an aircraft count and local strong-message data. Gain can still vary within a minute.',
      'The change in message rate uses shared hours of the day and aircraft counts in groups of 25. Each group gets the smaller of its two sample counts as weight. A comparison needs 30 matched minutes across two or more hours.',
      'The other columns show all eligible minutes at that gain. Reach averages the farthest direct position per minute. Strong messages exceeded −3 dBFS. High readings can indicate limited headroom.',
      'Automatic gain responds to traffic and signal conditions. A higher rate suggests a setting worth testing. Check range and strong-message share before choosing a gain. This page never changes the tuner.'
    ]);
    label.prepend(el('span',null,'Reference'));sel.setAttribute('aria-label','Reference gain');
    sel.onchange=()=>{state.base=sel.value;drawGains();};
  }
  function metric(label,text,tone='') {
    const cell=group('shx-metric '+tone,el('span','shx-mobile',label),el('strong',null,text));
    return cell;
  }
  function drawGains(){
    const part=state.parts.gains;
    if(!part)return;
    const {sel,body,controls}=part;
    const {steps=[],pairs=[]}=state.report?.gains||{};
    controls.hidden=steps.length<2;
    if(!steps.length){
      body.replaceChildren(foot(AdsbStation.simulated
        ? 'Tuner gain is available with a live SDR.'
        : 'Waiting for three consecutive gain readings with signal data.'));
      return;
    }
    const base=steps.find(v=>String(v.gain)===state.base)||steps[0];
    options(sel,steps.map(row=>[value(row.gain,' dB'),String(row.gain)]),String(base.gain));
    const comparison=row=>{
      if(row===base)return {label:'Reference',tone:'shx-ink',meta:'Baseline'};
      const match=pairs.find(m=>(m.a===row.gain&&m.b===base.gain)||(m.b===row.gain&&m.a===base.gain));
      if(!match)return {label:'No overlap',meta:'—'};
      const [selected,reference]=match.a===row.gain?[match.left,match.right]:[match.right,match.left];
      const meta=value(match.minutes,' min')+' · '+value(match.hours,' hr');
      if(match.minutes<30||match.hours<2||!reference[0])return {label:'Too little data',meta};
      const pct=100*(selected[0]/reference[0]-1);
      return {label:(pct>=0.05?'+':'')+value(pct,'%'),tone:pct>=0.05?'shx-good':'',meta};
    };
    const labels=['Gain','Minutes','Avg. aircraft','Avg. msg/s','Reach','Strong','Matched rate'];
    const rows=group('shx-table',group('shx-grid shx-labels',...labels.map(n=>el('span',null,n))));
    const max=Math.max(...steps.map(s=>s.minutes));
    for(const row of steps.slice().sort((a,b)=>a.gain-b.gain)){
      const cmp=comparison(row);
      const meter=el('div','shx-volume');meter.style.setProperty('--fill',100*row.minutes/max+'%');
      const minutes=metric(labels[1],value(row.minutes));minutes.append(meter);
      const change=metric(labels[6],cmp.label,cmp.tone||'');
      change.append(el('small',null,cmp.meta));
      rows.append(group('shx-grid shx-row'+(row===base?' shx-base':''),
        el('strong','shx-name',value(row.gain,' dB')),minutes,metric(labels[2],value(row.aircraft)),
        metric(labels[3],value(row.rate)),metric(labels[4],value(row.nm,' NM')),
        metric(labels[5],value(row.strong,'%',2)),change));
    }
    const note=steps.length===1?'One gain observed · 7 days':'Last 7 days · Matched by local hour and traffic';
    body.replaceChildren(foot(note),rows);
  }
  function installFeeders(root){
    const {sel}=panel(root,'feeders','Feeder reliability','How uptime is measured',[
      'Local feed status is sampled about every 30 seconds. Uptime is the connected share of known time. The observed column shows how much time has evidence. No samples are inferred before installation.',
      'Only a change from connected to offline counts as a disconnect. Unknown readings or gaps longer than 55 seconds break the interval. An outage already underway can contribute downtime without a new disconnect.',
      'Bars run from oldest to newest. Each mark covers one of 24 equal intervals. Short outages can fall between samples. Local uplink status does not confirm receipt of every message by a network.'
    ]);
    sel.setAttribute('aria-label','Feeder reliability period');
    options(sel,[['Last 24 hours','1'],['Last 7 days','7'],['Last 30 days','30']],state.days);
    sel.onchange=()=>{state.days=sel.value;drawFeeders();};
  }
  function drawFeeders(){
    const part=state.parts.feeders;if(!part)return;
    const {body}=part;
    const {feeders={},ts}=state.report||{};
    const rows=feeders[state.days]||[];
    if(!rows.length){
      body.replaceChildren(foot(AdsbStation.simulated
        ? 'Feeder checks are off during simulation.'
        : 'No local feeder reports yet.'));
      return;
    }
    const labels=['Network','Uptime','Disconnects','Offline','Longest outage','Observed'];
    const board=group('shx-table',group('shx-grid shx-labels',...labels.map(n=>el('span',null,n))));
    const bucket=+state.days*3600;
    const legend=group('shx-legend');
    for(const [k,s] of [['up','Connected'],['down','Outage'],['off','Unknown']]){
      legend.append(el('span','shx-key shx-'+k,s));
    }
    legend.append(el('small',null,'Through '+stamp(ts)));
    for(const row of rows){
      const seconds=row.up+row.down;
      const pct=seconds?100*row.up/seconds:null;
      const uptime=!Number.isFinite(pct)?'—':row.down&&pct>99.99?'>99.99%':
        row.up&&pct<.01?'<0.01%':pct.toFixed(2)+'%';
      const bars=group('shx-bars');
      const status=row.current===1?'Connected':row.current===0?'Offline':'Unknown';
      const label=el('strong','shx-name',row.name);
      const led=el('i','shx-led shx-'+(row.current===1?'up':row.current===0?'down':'off'));
      led.title=status;led.append(el('span','sr-only',status+' '));label.prepend(led);
      row.bins.forEach(([down,up],i)=>{
        const bar=el('i','shx-'+(down?'down':up?'up':'off'));
        if(!down&&up)bar.style.opacity=String(0.35+0.65*Math.min(1,up/bucket));
        bar.title=stamp(ts-(24-i)*bucket)+' – '+stamp(ts-(23-i)*bucket)+' · '+elapsed(up)+' up · '+elapsed(down)+' down';
        bars.append(bar);
      });
      const name=group('shx-net',label,bars);
      board.append(group('shx-grid shx-row',name,metric(labels[1],uptime,seconds&&!row.down?'shx-good':''),
        metric(labels[2],seconds?value(row.losses):'—'),metric(labels[3],seconds?elapsed(row.down):'—',row.down?'shx-warn':''),
        metric(labels[4],seconds?elapsed(row.longest):'—'),metric(labels[5],seconds?elapsed(seconds):'—')));
    }
    body.replaceChildren(legend,board);
  }
  function mount(root){
    state.parts={};
    if(root?.nodeType===1){
      root.replaceChildren();root.classList.add('shx-stack');
      installDaily(root);installGains(root);installFeeders(root);
    }else{
      for(const [k,install] of Object.entries({daily:installDaily,gains:installGains,feeders:installFeeders})){
        if(root?.[k]){root[k].replaceChildren();install(root[k]);}
      }
    }
    update(state.report);
  }
  function update(data){
    state.report=data||null;
    drawDay();drawGains();drawFeeders();
  }
  function day(date){
    if(typeof date!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(date)||!Number.isFinite(Date.parse(date)))return false;
    state.date=date;drawDay();
    state.parts.daily?.card.scrollIntoView({block:'nearest'});
    return !!state.report?.daily?.[date];
  }
  window.SkyHealth=Object.freeze({mount,update,day});
})();

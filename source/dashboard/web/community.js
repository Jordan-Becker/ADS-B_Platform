/* Opted-in receiver summaries. The local dashboard keeps all private data and
   recording controls. Never follow a peer address or load third-party tiles. */
(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const shared = byId('page-shared'), badge = byId('feedbadge');
  if (!shared || !badge || byId('cm-picker')) return;
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  };
  const set = (id, value) => { byId('cm-'+id).textContent = value; };
  const validID = id => typeof id === 'string' && /^[a-f0-9]{12}$/.test(id);
  const now = () => Math.floor(Date.now() / 1000);
  const numeric = n => typeof n === 'number' && Number.isFinite(n);
  const inRange = (v,min,max) => numeric(v) && v >= min && v <= max;
  const validTime = value => inRange(value, 1, 253402300799);
  const number = n => numeric(n) ? n.toLocaleString('en-US') : '—';
  const clock = new Intl.DateTimeFormat('en-US', {hour:'numeric',minute:'2-digit',second:'2-digit'});
  const stamp = new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',second:'2-digit',timeZoneName:'short'});
  const precise = new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',second:'2-digit',fractionalSecondDigits:3,timeZoneName:'short'});
  const date = sec => validTime(sec) ? (Number.isInteger(sec)?stamp:precise).format(Math.round(sec * 1000)) : '—';
  const ago = t => validTime(t) ? duration(Math.max(0, now()-t))+' ago' : '—';
  function duration(t) {
    if (!numeric(t) || t < 0) return '—';
    if (t > 0 && t < .001) return '<1 ms';
    if (t > 0 && t < 1) return Math.round(t*1000)+' ms';
    const sec = Math.floor(t);
    if (sec < 60) return sec+'s';
    if (sec < 3600) return Math.floor(sec/60)+'m '+sec%60+'s';
    if (sec < 86400) return Math.floor(sec/3600)+'h '+Math.floor(sec%3600/60)+'m';
    return Math.floor(sec/86400)+'d '+Math.floor(sec%86400/3600)+'h';
  }
  const pct = v => !inRange(v,0,100) ? '—' : v>99.99 && v<100 ? '>99.99%' : v>0 && v<.01 ? '<0.01%' : v.toFixed(2)+'%';
  const ms = v => numeric(v) ? number(v)+' ms' : '—';
  const positioned = a => inRange(a.lat,-90,90) && inRange(a.lon,-180,180);
  const label = a => a.flight || a.hex;
  const altitude = a => a.alt_baro === 'ground' ? 'Ground' : numeric(a.alt_baro) ? number(a.alt_baro)+' ft' : '—';
  const status = r => !r ? 'Unmonitored' : r.awaiting ? 'Checking' :
    !r.online || r.missed===2 ? 'Offline' : r.missed===1 ? 'Delayed' : 'Online';
  const tone = r => ({Online:'good',Offline:'bad',Checking:'warn',Delayed:'warn'})[status(r)] || '';
  const latency = r => r?.online ? ms(r.rtt_ms) : '—';
  const periods = {'1':[3600,'Past hour'],'24':[86400,'Past 24 hours'],'7':[604800,'Past 7 days']};
  const ready = r => r.online && r.healthy && validTime(r.map_at) && inRange(now()-r.map_at, -10, 30);
  const mode = () => {
    if (!/^#shared\?/i.test(location.hash) || !/[?&]receiver=/.test(location.hash)) return '';
    const id = new URLSearchParams(location.hash.slice(location.hash.indexOf('?'))).get('receiver');
    return validID(id) ? id : 'all';
  };
  const route = id => id ? '#shared?receiver='+id : '#overview';
  let current = mode(), data, mounted = false, missing = false, pending = false, retry = false;
  let windowKey = '24', selection = '', overlap = false, page = 0, directory = [], rows = [];
  let view = null, map, dots = [], drag, geo = [], geoRequested = false;
  const pageSize = 7;

  const menu = el('label','cm-selector','Receiver');
  const picker = el('select');
  picker.id='cm-picker';
  menu.append(picker);
  const scope = el('div','cm-scope');
  const signal = el('span','feedbadge cm-signal');
  const updated = el('span','cm-updated');
  const panel = el('section','cm-panel');
  panel.id = 'cm-panel';
  panel.setAttribute('aria-label','Community receivers');

  function mount() {
    if (mounted) return;
    mounted = true;
    badge.parentElement.classList.add('cm-enabled');
    badge.before(menu,signal);
    byId('last-update').after(updated);
    // Static markup only. Receiver names, callsigns and all other report fields
    // enter the DOM through textContent or option values.
    scope.innerHTML = `
      <div class="cm-tabs">
        <a id="cm-local" href="#shared">Local radio</a>
        <a id="cm-network" href="#shared?receiver=all">Community</a>
      </div>
      <span id="cm-context" role="status"></span>`;
    panel.innerHTML = `
      <div class="panel cm-intro" id="cm-empty" role="status">
        <h2 id="cm-empty-title"></h2><p id="cm-empty-text"></p>
        <a class="textlink" id="cm-return" href="#shared?receiver=all">All receivers →</a>
      </div>
      <div id="cm-view" hidden>
        <section class="cm-counters" id="cm-counters" aria-label="Community summary"></section>
        <div class="cm-flight">
          <section class="panel cm-map">
            <div class="panelhead">
              <h2>Aircraft map</h2>
              <div class="cm-actions">
                <button type="button" id="cm-minus" aria-label="Zoom out">−</button>
                <button type="button" id="cm-plus" aria-label="Zoom in">+</button>
                <button type="button" id="cm-fit" aria-label="Fit all visible aircraft">Fit all</button>
              </div>
            </div>
            <div class="cm-canvas">
              <canvas id="cm-map" role="group" tabindex="0" aria-label="Aircraft positions, north up" aria-describedby="cm-keys"></canvas>
              <span id="cm-keys" hidden>Arrow keys pan. Plus and minus zoom. Home fits all. Choose flights using the aircraft list.</span>
              <span id="cm-mapnote" hidden></span>
            </div>
            <div class="cm-mapfoot"><span id="cm-caption"></span><span id="cm-credit"></span></div>
            <div id="cm-detail"></div>
          </section>
          <section class="panel cm-planes">
            <div class="panelhead"><h2>Aircraft list</h2><span class="miniunit" id="cm-count"></span></div>
            <div class="cm-filter">
              <input type="search" aria-label="Find community aircraft by callsign or hex" id="cm-search" placeholder="Callsign or hex" maxlength="12" spellcheck="false" autocomplete="off">
              <button id="cm-overlap" type="button" aria-pressed="false" title="Show only aircraft heard by multiple receivers">Overlap</button>
            </div>
            <div class="cm-list" id="cm-list"></div>
            <div class="cm-pager" id="cm-pager">
              <button type="button" id="cm-prev" aria-label="Previous aircraft">‹</button>
              <span id="cm-range"></span>
              <button type="button" id="cm-next" aria-label="Next aircraft">›</button>
            </div>
          </section>
        </div>
        <section class="panel lower">
          <div class="panelhead">
            <h2>Receiver health</h2>
            <div class="seg" aria-label="Monitoring period" role="group">
              <button type="button" id="cm-hour" aria-pressed="false">1 hour</button>
              <button type="button" id="cm-day" aria-pressed="true">24 hours</button>
              <button type="button" id="cm-week" aria-pressed="false">7 days</button>
            </div>
          </div>
          <p id="cm-asof"></p>
          <div id="cm-health"></div>
          <div id="cm-trends" hidden></div>
          <details class="bt-help">
            <summary id="cm-loghead">Outages &amp; monitoring gaps</summary>
            <div class="cm-history" id="cm-history"></div>
          </details>
          <details class="bt-help">
            <summary>Reading this page</summary>
            <div class="bt-help-body">
              <p>Link health and latency come from Cloudflare check-ins. The map uses a separate relay. A receiver can have a fresh map even when link health is unmonitored.</p>
              <p>Each reply sets the next interval. One missed check-in means delayed, two consecutive misses mean offline. A stale decoder can still be connected. Today’s count includes accepted check-ins since midnight UTC or upgrade.</p>
              <p>Uptime starts at the first check-in. Monitor gaps leave it unknown. Reports older than two minutes show as unmonitored. Select a receiver to see the last hour of readings. Times use your browser’s time zone.</p>
              <p>Receivers share up to 150 recent aircraft each. Matching hex addresses count once. Green marks overlap, gold marks your selection. Select a flight or drag the map to pan.</p>
              <p>Aircraft reports are unverified and can suggest a reception area. Community views omit station coordinates and radio messages. Your other tabs always show your own receiver.</p>
            </div>
          </details>
        </section>
      </div>`;
    shared.prepend(scope, panel);
    map = byId('cm-map');
    picker.onchange = () => { location.hash = route(picker.value); };
    byId('cm-search').oninput = () => { selection=''; page=0; view=null; filter(); };
    byId('cm-overlap').onclick = () => { overlap=!overlap; page=0; view=null; filter(); };
    byId('cm-prev').onclick = () => { page--; drawList(); };
    byId('cm-next').onclick = () => { page++; drawList(); };
    byId('cm-hour').onclick = () => { windowKey='1'; render(); };
    byId('cm-day').onclick = () => { windowKey='24'; render(); };
    byId('cm-week').onclick = () => { windowKey='7'; render(); };
    initMap();
    switchView();
  }
  function switchView() {
    document.body.classList.toggle('cm-active', !!current);
    if (!mounted) return;
    panel.hidden = !current;
    signal.hidden = updated.hidden = !current;
    for (const id of ['network','local']) {
      const tab = byId('cm-'+id);
      if ((id==='network')===!!current) tab.setAttribute('aria-current','page');
      else tab.removeAttribute('aria-current');
    }
    if (current) {
      document.title = 'Community · ADS-B Platform';
      byId('page-title').textContent = 'Community';
    }
    selection=''; overlap=false; view=null; page=0; drag=null;
    byId('cm-search').value='';
  }
  function updatePicker(stations) {
    const options = [['','My receiver'],['all','All receivers']];
    for (const r of stations) options.push([r.id,r.label+(data.self===r.id?' · you':'')]);
    if (validID(current) && !stations.some(r => current===r.id)) options.push([current,'Unavailable']);
    const key = JSON.stringify(options);
    if (key !== picker.dataset.key) {
      picker.dataset.key = key;
      picker.replaceChildren(...options.map(([value,title]) => new Option(title,value)));
    }
    picker.value = current;
  }
  // Only the v3 roster decides who is listed. The cloud copy may lag a
  // rename or removal and must never introduce an extra receiver.
  function monitoring(selected, test) {
    const report=test ? data : data.cloud;
    const available=validTime(report?.generated) && inRange(Date.now()/1000-report.generated,-5,120) &&
      Array.isArray(report.receivers) && Array.isArray(report.monitor?.gaps);
    const readings=new Map();
    if (!available) return {readings};
    for (const s of selected) {
      const r=report.receivers.find(row=>row?.id===s.id && row.name===s.name);
      if (r && typeof r.online==='boolean') readings.set(s.id,test?{...r,rtt_ms:r.rtt}:r);
    }
    return {readings,at:report.generated,monitor:report.monitor};
  }
  function render() {
    if (!mounted) return;
    const test = data?.state==='test';
    const active = test || data?.state==='live';
    const fresh = active && validTime(data.generated) && inRange(now()-data.generated,-10,30);
    const stations = fresh ? data.receivers.filter(r=>validID(r?.id) && typeof r.name==='string') : [];
    // Names are chosen by participants and can collide.
    const names = new Set(), duplicates = new Set();
    for (const r of stations) {
      const name = r.name.toLowerCase();
      if (names.has(name)) duplicates.add(name);
      names.add(name);
    }
    const sequence = new Map();
    for (const r of [...stations].sort((a,b)=>a.id.localeCompare(b.id))) {
      const key = r.name.toLowerCase();
      sequence.set(key, (sequence.get(key) || 0) + 1);
      r.label = r.name+(duplicates.has(key)?' · '+sequence.get(key):'');
    }
    stations.sort((a,b)=>a.label.localeCompare(b.label));
    updatePicker(stations);
    set('context',current ? (test?'Offline test · Simulated receivers · No uploads':'') : 'Local recordings stay on this device');
    if (!current) return;
    const all = current==='all', selected = stations.filter(r=>all || current===r.id);
    const empty = !selected.length;
    byId('cm-empty').hidden = !empty;
    byId('cm-view').hidden = empty;
    updated.textContent = fresh ? clock.format(data.generated*1000) : '';
    signal.textContent = test ? 'Test' : fresh ? 'Community' : 'No feed';
    signal.className = 'feedbadge cm-signal '+(test?'warn':fresh?'good':'dim');
    if (empty) {
      const intro = {
        off:['Community listing is off','To join, open Setup → More options → 8 Community listing. On Linux, choose 8 in setup.'],
        connecting:['Connecting to the relay','Waiting for the first receiver report.'],
        unavailable:['Status unknown','No current relay report. Check the connection or try Refresh.']
      };
      const msg = !fresh ? (intro[data?.state] || intro.unavailable)
        : all ? ['No receivers listed','Aircraft will appear when a participating receiver checks in.']
        : ['Receiver no longer listed','Choose another receiver above.'];
      set('empty-title',msg[0]); set('empty-text',msg[1]);
      byId('cm-return').hidden = all || !fresh;
      directory=[]; rows=[]; dots=[]; selection=''; view=null;
      byId('cm-health').replaceChildren();
      byId('cm-history').replaceChildren();
      byId('cm-trends').replaceChildren();
      byId('cm-counters').replaceChildren();
      byId('cm-detail').replaceChildren();
      byId('cm-list').replaceChildren();
      map.width=1;
      return;
    }
    const sources = selected.filter(ready);
    const partial = sources.length < selected.filter(r=>r.online).length ||
      (all && data.partial) || sources.some(r=>r.aircraft>r.rows.length ||
        r.rows.some(a=>now()-r.map_at+a.seen>60));
    directory = merge(sources);
    const on = selected.filter(r=>r.online).length;
    const first = selected[0];
    if (test && windowKey==='1') windowKey='24';
    const snapshot=monitoring(selected,test);
    const {readings,monitor}=snapshot;
    const checked=readings.get(first.id);
    const online=[...readings.values()].filter(r=>r.online).length;
    const overlapCount = directory.filter(a=>a.heard.size>1).length;
    const counter = (k,v,small,tone='') => {
      const box=el('div','panel cm-counter '+tone);
      box.append(el('span','',k),el('strong','',v),el('small','',small));
      return box;
    };
    const unknown = monitor?.['unknown'+windowKey];
    byId('cm-counters').replaceChildren(
      all ? counter('Online',readings.size?online+' / '+readings.size:'—',
            readings.size===selected.length?'Monitored receivers':(selected.length-readings.size)+' unmonitored')
          : counter(first.label,status(checked),checked?'Seen '+ago(checked.last):'No current cloud data',tone(checked)),
      counter('Aircraft',sources.length?number(directory.length):'—',partial?'Partial · '+sources.length+' of '+on+' maps':sources.length?'Recent aircraft':'No fresh map'),
      all ? counter('Overlap',sources.length>1?number(overlapCount):'—','Heard by 2+')
          : counter('Latency',latency(checked),'Round trip'),
      counter(test?'Relay gaps':'Monitor gaps',duration(unknown),periods[windowKey][1],unknown>0?'warn':'')
    );
    byId('cm-overlap').hidden = !all;
    message = test && !on ? (all?'All receivers offline':'Receiver offline') : !sources.length ? 'Waiting for map' : 'No recent aircraft';
    health(selected,snapshot,test);
    filter();
  }
  // Use the newest observation and the most recent available position.
  // Another station might have heard only an address.
  function merge(stations) {
    const groups = new Map();
    for (const r of stations) for (const row of r.rows) {
      if (!/^[0-9a-f]{6}$/i.test(row?.hex)) continue;
      const hex = row.hex.toUpperCase(), at = r.map_at-(row.seen || 0);
      if (now()-at>60) continue;
      const group = groups.get(hex) || {heard:new Set(),hex};
      group.heard.add(r.label);
      if (!group.newest || at>group.newest.at) group.newest={...row,at};
      if (positioned(row) && (!group.fix || at>group.fix.at)) group.fix={...row,at};
      if (row.flight && (!group.callsign || at>group.callsign.at)) group.callsign={at,name:row.flight};
      groups.set(hex,group);
    }
    return Array.from(groups.values(),g=>({...g.newest,hex:g.hex,heard:g.heard,flight:g.callsign?.name,
      lat:g.fix?.lat,lon:g.fix?.lon,track:g.fix?.track})).sort((a,b)=>label(a).localeCompare(label(b)) || a.hex.localeCompare(b.hex));
  }
  function trend(series,at,column) {
    const title=column===1?'Round trip':'Uptime', format=column===1?ms:pct;
    const figure=el('figure','cm-trend');
    const caption=el('figcaption','',title+' · Last hour');
    figure.append(caption);
    const values=series.map(p=>p[column]).filter(numeric);
    if (!values.length) {
      figure.append(el('p','','No measurements'));
      return figure;
    }
    const min=Math.min(...values), max=Math.max(...values);
    const range=min===max?format(min):format(min)+' – '+format(max);
    caption.append(el('b','',range));
    const vector=(tag,attrs)=>{
      const item=document.createElementNS('http://www.w3.org/2000/svg',tag);
      for(const [key,v] of Object.entries(attrs)) item.setAttribute(key,v);
      return item;
    };
    const svg=vector('svg',{viewBox:'0 0 600 76',preserveAspectRatio:'none',role:'img',
      'aria-label':title+' over the last hour, '+range+'. Blanks indicate missing measurements.'});
    const scale=column===1?Math.max(max,1):100;
    let path='', previous=null;
    const samples=[];
    for (const point of series) {
      const t=point[0], value=point[column];
      if (!numeric(value)) {previous=null;continue;}
      const x=Math.max(3,597-(at-t)*594/3600), y=72-68*value/scale;
      path+=(previous!=null && t-previous<=60?'L':'M')+x+' '+y+'h0';
      previous=t;
      const sample=vector('circle',{cx:x,cy:y,r:6,fill:'transparent'});
      const tip=vector('title',{});
      tip.textContent=clock.format(t*1000)+' · '+format(value);
      sample.append(tip);
      samples.push(sample);
    }
    svg.append(vector('path',{d:path,fill:'none',stroke:'currentColor','stroke-width':2,
      'stroke-linecap':'round','stroke-linejoin':'round','vector-effect':'non-scaling-stroke'}),...samples);
    figure.append(svg);
    return figure;
  }
  function health(stations,{readings,at,monitor},test) {
    byId('cm-hour').hidden=test;
    byId('cm-hour').setAttribute('aria-pressed',windowKey==='1');
    byId('cm-day').setAttribute('aria-pressed',windowKey==='24');
    byId('cm-week').setAttribute('aria-pressed',windowKey==='7');
    set('asof',test?'Simulated health history':monitor?'Cloudflare · Updated '+clock.format(at*1000):
      'No recent Cloudflare report. Aircraft maps update separately.');
    const body=byId('cm-health'), events=byId('cm-history'), trends=byId('cm-trends');
    const focused = body.contains(document.activeElement) ? document.activeElement.dataset.station : '';
    const log=[];
    const start=at-periods[windowKey][0];
    function push(name, pairs, gap=false) {
      for (const [from,to] of pairs) {
        if ((to??at)<=start) continue;
        const visible=Math.max(from,start);
        const row=el('div','cm-event');
        row.append(el('strong',gap?'warn':'',name),
          el('span','',date(visible)+' → '+(to===null?'Ongoing':date(to))),
          el('b',gap?'warn':'bad',duration((to??at)-visible)));
        log.push({from,row});
      }
    }
    push(test?'Relay gap':'Monitor gap',monitor?.gaps||[],true);
    const cards=stations.map(s=>{
      const r=readings.get(s.id);
      const item=el('div','cm-station');
      const name=el('a','textlink',s.label);
      name.href=route(s.id);
      name.dataset.station=s.id;
      if (s.id===data.self) name.append(el('small','','You'));
      if (current===s.id) {
        name.href=route('all');
        name.textContent='All receivers →';
      }
      const meta=el('div');
      meta.append(name,el('span','cm-health-state '+tone(r),status(r)));
      item.append(meta);
      if (!r) {
        item.append(el('small','cm-missing','No current link or uptime measurements.'));
        return item;
      }
      meta.title='Monitoring since '+date(r.since);
      if (validTime(r.deadline)) meta.title+=' · Offline threshold '+date(r.deadline);
      function field(title,value,cls='') {
        const node=el('div');
        node.append(el('small','',title),el('b',cls,value));
        item.append(node);
      }
      const unknown=r['unknown'+windowKey], down=r['down'+windowKey];
      field('Last check',ago(r.last));
      field('Interval',numeric(r.interval_s)?r.interval_s+'s':'—');
      field('Missed',!r.awaiting && numeric(r.missed)?r.missed+' / 2':'—',tone(r));
      field('Latency',latency(r));
      field('Today · UTC',number(r.pulses_today));
      field('Decoder',!r.online || r.healthy==null?'—':r.healthy?'Fresh':'Stale',r.online && r.healthy===false?'warn':'');
      field('Aircraft',r.healthy?number(r.aircraft):'—');
      field('Uptime',unknown>0?'Unknown':pct(r['uptime'+windowKey]),unknown>0?'warn':'');
      field('Offline',duration(down),down>0?'bad':'');
      field('Unmonitored',duration(unknown),unknown>0?'warn':'');
      push(s.label,r.outages||[]);
      return item;
    });
    body.replaceChildren(...cards);
    if (focused) body.querySelector('[data-station="'+focused+'"]')?.focus({preventScroll:true});
    const series=readings.get(current)?.series;
    trends.hidden=!Array.isArray(series) || !series.length;
    trends.replaceChildren(...(trends.hidden?[]:[trend(series,at,1),trend(series,at,2)]));
    set('loghead','Outages & monitoring gaps · '+log.length+' recent');
    events.replaceChildren(...(log.length ? log.sort((a,b)=>b.from-a.from).map(x=>x.row) :
      [el('p','',readings.size?'No recorded interruptions for monitored receivers in this period.':'No current monitoring history.')]));
  }

  let message = '';
  function filter() {
    const search=byId('cm-search').value.trim().toUpperCase();
    byId('cm-overlap').setAttribute('aria-pressed',overlap);
    rows=directory.filter(a=>(!overlap || a.heard.size>1) && (a.hex.includes(search) || a.flight?.includes(search)));
    if (selection && !rows.some(a=>a.hex===selection)) selection='';
    set('count',rows.length===directory.length?number(rows.length):rows.length+' / '+directory.length);
    drawList();
    draw();
  }
  function choose(a) {
    selection=selection===a.hex?'':a.hex;
    page=Math.floor(rows.indexOf(a)/pageSize);
    if (selection && positioned(a) && view) {
      view.lat=a.lat;
      view.lon=a.lon;
    }
    drawList();
    draw();
  }
  function drawList() {
    const list=byId('cm-list');
    const focused = list.contains(document.activeElement) ? document.activeElement.dataset.hex : '';
    page=Math.max(0,Math.min(page,Math.ceil(rows.length/pageSize)-1));
    const start=page*pageSize;
    const items=rows.slice(start,start+pageSize).map(a=>{
      const btn=el('button',a.heard.size>1?'cm-multi':'');
      btn.type='button';
      btn.dataset.hex=a.hex;
      btn.setAttribute('aria-pressed',selection===a.hex);
      const primary=el('strong','',label(a));
      primary.append(el('small','',a.flight?a.hex:'No callsign'));
      const detail=el('span','',altitude(a));
      detail.append(el('small','',numeric(a.gs)?Math.round(a.gs)+' kt':'—'));
      const heard=el('span','',a.heard.size+' RX');
      heard.append(el('small','',ago(a.at)));
      btn.append(primary,detail,heard);
      btn.onclick=()=>choose(a);
      return btn;
    });
    list.replaceChildren(...(items.length ? items : [el('p','',directory.length?'No matching aircraft':message)]));
    if (focused) list.querySelector('[data-hex="'+focused+'"]')?.focus({preventScroll:true});
    byId('cm-pager').hidden=rows.length<=pageSize;
    byId('cm-prev').disabled=!page;
    byId('cm-next').disabled=start+items.length>=rows.length;
    set('range',(start+1)+'–'+(start+items.length)+' of '+rows.length);
    const detail=byId('cm-detail'), a=rows.find(item=>item.hex===selection);
    if (!a) {
      detail.replaceChildren(el('span','','Select an aircraft to see who heard it.'));
      return;
    }
    const location=positioned(a)?a.lat.toFixed(3)+'°, '+a.lon.toFixed(3)+'°':'No position';
    detail.replaceChildren(el('strong','',label(a)+' · '+altitude(a)),el('span','',location),
      el('span','cm-heard','Heard by '+[...a.heard].join(', ')));
  }

  // The offline boundaries are optional. Coordinate grid and aircraft remain
  // available even when the browser cannot decompress the public map data.
  async function loadLand() {
    geoRequested=true;
    if (!window.CommunityLand || !window.DecompressionStream) return;
    try {
      const packed=Uint8Array.from(atob(window.CommunityLand),letter=>letter.charCodeAt(0));
      const stream=new Blob([packed]).stream().pipeThrough(new DecompressionStream('gzip'));
      const polygons=await new Response(stream).json();
      geo=polygons.map(([name,...rings])=>{
        let west=180,east=-180,north=-90,south=90;
        for (const ring of rings) {
          let x=0,y=0;
          for (let j=0;j<ring.length;j+=2) {
            const lon=ring[j]=(x+=ring[j])/100,lat=ring[j+1]=(y+=ring[j+1])/100;
            west=Math.min(west,lon);east=Math.max(east,lon);north=Math.max(north,lat);south=Math.min(south,lat);
          }
        }
        return {name,rings,west,east,north,south};
      });
      draw();
    } catch { geo=[]; }
  }
  // Center the smallest longitude arc so tracks across ±180° remain adjacent.
  const wrap=v=>((v+180)%360+360)%360-180;
  const cosine=lat=>Math.max(.02,Math.cos(lat*Math.PI/180));
  const clamp=(x,min,max)=>Math.max(min,Math.min(max,x));
  function fit(flights,w,h) {
    const xs=flights.map(p=>p.lon).sort((a,b)=>a-b), ys=flights.map(p=>p.lat);
    let edge=xs[0], gap=edge+360-xs.at(-1);
    for (let i=1;i<xs.length;i++) if (xs[i]-xs[i-1]>gap) {edge=xs[i];gap=edge-xs[i-1];}
    const lo=Math.min(...ys), hi=Math.max(...ys), lat=(hi+lo)/2;
    const scale=.76*Math.min(w/Math.max(1,(360-gap)*cosine(lat)),h/Math.max(1,hi-lo));
    return {lon:wrap(edge+(360-gap)/2),lat,scale};
  }
  function background(c,w,h,v) {
    const {lat,lon,scale}=v;
    const sx=scale*cosine(lat), X=x=>w/2+wrap(x-lon)*sx, Y=y=>h/2+(lat-y)*scale;
    const names=[];
    c.font='12px system-ui';
    c.textAlign='center';
    c.fillStyle='#282a50'; c.strokeStyle='#666c98'; c.lineWidth=.8;
    let center='';
    for (const p of geo) {
      const cx=(p.west+p.east)/2, x=X(cx), y=Y((p.south+p.north)/2), dx=(p.east-p.west)*sx/2;
      if(x+dx<0 || x-dx>w || Y(p.north)>h || Y(p.south)<0)continue;
      c.beginPath();
      for (const ring of p.rings) {
        for (let k=0;k<ring.length;k+=2) c.lineTo(x+(ring[k]-cx)*sx,Y(ring[k+1]));
        c.closePath();
      }
      c.fill('evenodd');c.stroke();
      if (p.name && c.isPointInPath(c.canvas.width/2,c.canvas.height/2,'evenodd')) center=p.name;
      if (p.name && dx>45 && (p.north-p.south)*scale>44 && x>55 && x<w-55 && y>30 && y<h-30 &&
          !names.some(([a,b,name])=>name===p.name || (Math.abs(a-x)<110 && Math.abs(b-y)<25))) {
        names.push([x,y,p.name]);
      }
    }
    c.fillStyle='#b4b5d5';
    for (const [x,y,name] of names)c.fillText(name,x,y,104);
    c.strokeStyle='#b1bdff27';c.lineWidth=1;c.fillStyle='#adb3d9';c.font='11px system-ui';
    function grid(vertical,origin,ratio,limit) {
      const step=[.05,.1,.25,.5,1,2,5,10,20,45,90].find(s=>s*ratio>=90)||90;
      const start=Math.floor((origin-limit/(2*ratio))/step)*step;
      for(let deg=start;deg<=origin+limit/(2*ratio);deg+=step) {
        if (!vertical && Math.abs(deg)>90) continue;
        const px=limit/2+(vertical?1:-1)*(deg-origin)*ratio;
        const val=vertical ? wrap(deg) : deg;
        c.beginPath();
        if(vertical) {
          c.moveTo(px,0);c.lineTo(px,h);c.textAlign='center';
          if(px>19 && px<w-19)c.fillText(Math.abs(+val.toFixed(2))+'°'+(val<0?'W':'E'),px,h-8);
        } else {
          c.moveTo(0,px);c.lineTo(w,px);c.textAlign='left';
          if(px>18 && px<h-24)c.fillText(Math.abs(+val.toFixed(2))+'°'+(val<0?'S':'N'),7,px-5);
        }
        c.stroke();
      }
    }
    grid(true,lon,sx,w);
    grid(false,lat,scale,h);
    c.font='600 12px system-ui'; c.fillStyle='#d7d7ff'; c.textAlign='right';
    c.fillText('N ↑',w-10,20);
    if (center) {
      c.textAlign='left'; c.fillStyle='#171932';c.fillRect(4,4,Math.min(145,c.measureText(center).width+14),23);
      c.fillStyle='#d7d7ff';c.fillText(center,11,20,130);
    }
    return {X,Y};
  }
  function draw() {
    if(!current || panel.hidden || byId('cm-view').hidden) return;
    const w=map.clientWidth,h=map.clientHeight,dpr=Math.min(devicePixelRatio || 1,2);
    if(!w || !h)return;
    const planes=rows.filter(positioned), note=byId('cm-mapnote');
    dots=[];
    note.hidden=planes.length>0;
    note.textContent=rows.length?'No aircraft positions':directory.length?'No matching aircraft':message;
    for(const k of ['fit','minus','plus']) byId('cm-'+k).disabled=!planes.length;
    map.width=Math.round(w*dpr); map.height=Math.round(h*dpr);
    set('credit',geo.length?'Natural Earth':'Coordinate grid');
    if(!planes.length){set('caption','0 positioned');return;}
    if(!geoRequested)loadLand();
    const c=map.getContext('2d');
    c.scale(dpr,dpr);
    const v=view || fit(planes,w,h);
    const {X,Y}=background(c,w,h,v);
    const glyph=window.StationPlaneIcons.resolve({descType:'L2J'});
    c.textAlign='center';
    const names=[];
    planes.sort((a,b)=>Number(a.hex===selection)-Number(b.hex===selection));
    for (const a of planes) {
      const x=X(a.lon),y=Y(a.lat),active=selection===a.hex;
      if (x<0 || x>w || y<0 || y>h) continue;
      dots.push({x,y,a});
      const color=active?'#ffd488':a.heard.size>1?'#76f2cb':'#cdc1ff';
      c.save();c.translate(x,y);
      if(active || a.heard.size>1) {
        c.strokeStyle=color;c.lineWidth=active?2:1;c.beginPath();c.arc(0,0,15,0,Math.PI*2);c.stroke();
      }
      if(numeric(a.track)) window.StationPlaneIcons.draw(c,glyph,a.track,color,'#171532');
      else {c.fillStyle=color;c.beginPath();c.arc(0,0,5,0,Math.PI*2);c.fill();}
      c.restore();
      if(active || (planes.length<=30 && !names.some(([ax,ay])=>Math.abs(x-ax)<68 && Math.abs(y-ay)<36))) {
        names.push([x,y]);
        c.font='600 12px system-ui';c.lineWidth=4;c.strokeStyle='#191a39';c.fillStyle=color;
        const px=clamp(x,30,w-30), py=y>34?y-20:y+26;
        c.strokeText(label(a),px,py);c.fillText(label(a),px,py);
      }
    }
    set('caption',dots.length+' in view · '+planes.length+' positioned');
  }
  function fixedView() {
    const planes=rows.filter(positioned);
    return planes.length ? (view || fit(planes,map.clientWidth,map.clientHeight)) : null;
  }
  function zoom(factor) {
    const v=fixedView();
    if (!v) return;
    view={...v,scale:clamp(v.scale*factor,map.clientWidth/360,2400)};
    draw();
  }
  function pan(v,dx,dy) {
    view={...v,lon:wrap(v.lon-dx/(v.scale*cosine(v.lat))),lat:clamp(v.lat+dy/v.scale,-90,90)};
    draw();
  }
  function initMap() {
    byId('cm-minus').onclick=()=>zoom(1/1.6);
    byId('cm-plus').onclick=()=>zoom(1.6);
    byId('cm-fit').onclick=()=>{view=null; draw();};
    new ResizeObserver(draw).observe(map);
    map.onkeydown=e=>{
      const v=fixedView();
      if(!v)return;
      const arrows={ArrowLeft:[50,0],ArrowRight:[-50,0],ArrowUp:[0,50],ArrowDown:[0,-50]};
      if (Object.hasOwn(arrows,e.key)) pan(v,...arrows[e.key]);
      else if (e.key==='Home') byId('cm-fit').click();
      else if (e.key==='+' || e.key==='=') zoom(1.6);
      else if (e.key==='-') zoom(1/1.6);
      else return;
      e.preventDefault();
    };
    map.onpointerdown=e=>{
      const v=fixedView();
      if(!v || !e.isPrimary || e.button!==0)return;
      map.setPointerCapture(e.pointerId);
      drag={v,x:e.clientX,y:e.clientY,moved:false};
    };
    map.onpointermove=e=>{
      if(!drag || !e.isPrimary)return;
      const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
      if(Math.hypot(dx,dy)>5)drag.moved=true;
      if(drag.moved)pan(drag.v,dx,dy);
    };
    map.onpointerup=e=>{
      if(!drag || !e.isPrimary)return;
      if(!drag.moved) {
        const rect=map.getBoundingClientRect(), x=e.clientX-rect.left, y=e.clientY-rect.top;
        let best=19, nearest;
        for(const spot of dots) {
          const d=Math.hypot(spot.x-x,spot.y-y);
          if(d<best){nearest=spot.a;best=d;}
        }
        if(nearest) choose(nearest);
      }
      drag=null;
    };
    map.onlostpointercapture=()=>{ drag=null; };
  }

  let lastPoll=-Infinity;
  async function poll(force=false) {
    if (document.hidden || missing) return;
    if (pending) { if(force)retry=true; return; }
    if(!force && performance.now()-lastPoll<(current?4000:20000)) return;
    lastPoll=performance.now();
    pending=true;
    try {
      const suffix=validID(current)?'?pick='+current:'';
      const response=await fetch('community.json'+suffix,{mode:'same-origin',redirect:'error',
        cache:'no-store',signal:AbortSignal.timeout(5000)});
      if (response.status===404 && !mounted) {
        missing=true;
        if(current) location.replace('#shared');
        return;
      }
      if(!response.ok)throw Error();
      const report=await response.json();
      if(report.version!==1 || !Array.isArray(report.receivers)) throw Error();
      data=report;
      mount();
    } catch { data=null; if(current)mount(); }
    finally {
      pending=false;
      document.dispatchEvent(new CustomEvent('receiver-monitor-snapshot',{detail:data}));
      render();
      if(retry){retry=false; poll(true);}
    }
  }
  window.addEventListener('hashchange',()=>{
    if(location.hash==='#content')return;
    current=mode();
    if(missing && current){location.replace('#shared');return;}
    switchView(); render();
    if(current)poll(true);
  });
  byId('refresh').addEventListener('click',()=>poll(true));
  document.addEventListener('visibilitychange',()=>{if(!document.hidden){render();poll(true);}});
  switchView();
  setInterval(()=>poll(),2000);
  poll();
})();

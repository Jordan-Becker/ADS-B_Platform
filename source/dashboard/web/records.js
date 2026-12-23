/* ADS-B Platform · local traffic records */
(() => {
  'use strict';
  const zone = AdsbStation.tz;
  const clock = new Intl.DateTimeFormat('en-US', {timeZone:zone, hour:'numeric', minute:'2-digit', timeZoneName:'short'});
  const dayStamp = new Intl.DateTimeFormat('en-US', {timeZone:zone, year:'numeric', month:'short', day:'numeric'});
  const calStamp = new Intl.DateTimeFormat('en-US', {timeZone:'UTC', year:'numeric', month:'short', day:'numeric'});
  const months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  const datePattern = /^\d{4}-\d\d-\d\d$/;
  const dayMS = 86400000;
  const fmt = n => Number.isFinite(n) ? n.toLocaleString('en-US') : '—';
  const isStamp = ms => Number.isSafeInteger(ms) && ms>0 && ms<8640000000000000;
  const toMS = s => Date.parse(s+'T00:00:00Z');
  const dateKey = ms => new Date(ms).toISOString().slice(0,10);
  // Local display names for common three-letter prefixes. Unknown prefixes stay visible.
  // https://www.aspm.faa.gov/aspmhelp/index/ASPM_Carriers.html
  // https://www.faa.gov/air_traffic/publications/atpubs/cnt_html/chap3_section_3.html
  const names = {
    AAL:'American Airlines', AAY:'Allegiant Air', ACA:'Air Canada', ASA:'Alaska Airlines',
    ASH:'Mesa Airlines', AWI:'Air Wisconsin', DAL:'Delta Air Lines', EDV:'Endeavor Air',
    ENY:'Envoy Air', FDX:'FedEx', FFT:'Frontier Airlines', GJS:'GoJet Airlines',
    HAL:'Hawaiian Airlines', JBU:'JetBlue', NKS:'Spirit Airlines', PDT:'Piedmont Airlines',
    QXE:'Horizon Air', RPA:'Republic Airways', SKW:'SkyWest Airlines', SWA:'Southwest Airlines',
    UAL:'United Airlines', UPS:'UPS Airlines', AAR:'Asiana Airlines', ABX:'ABX Air',
    ATN:'Air Transport International', BAW:'British Airways', BCS:'European Air Transport',
    CJT:'Cargojet', CKS:'Kalitta Air', CLX:'Cargolux', DLH:'Lufthansa', EJA:'NetJets',
    EJM:'Executive Jet Management', GTI:'Atlas Air', JIA:'PSA Airlines', JZA:'Jazz Aviation',
    KAL:'Korean Air', LXJ:'Flexjet', MXY:'Breeze Airways', NCA:'Nippon Cargo Airlines',
    QTR:'Qatar Airways', SCX:'Sun Country Airlines', UAE:'Emirates', WJA:'WestJet'
  };
  const glyphs = {
    fastest:'M3 18a10 10 0 1 1 18 0H3Zm9-4 5-5m-5 5v.1',
    highest:'M4 5h16m-8 15V9m-5 5 5-5 5 5',
    lowest:'M4 19h16M12 4v11m-5-5 5 5 5-5',
    closest:'M12 3a9 9 0 1 0 .01 0M12 9a3 3 0 1 0 .01 0M12 1v4m0 14v4M1 12h4m14 0h4',
    open:'M6 6h12v12M18 6 6 18',
    back:'M15 6 9 12l6 6', next:'M9 6l6 6-6 6',
    play:'M8 5v14l11-7Z'
  };
  const measures = [['fastest','Fastest','kt'],['highest','Highest','ft'],['lowest','Lowest airborne','ft'],['closest','Closest','NM']];
  const checked=measures.slice(0,3);
  const preference='adsb-platform.records.hidden.v1.'+(AdsbStation.simulated?'demo':'live');
  let exclusions=new Set(), temporary=false, reviewing='fastest', report=null, reviewSignature;
  let rankings=[], root, api, parts, days, years, year, quarter, selected, compact, observer, signature;
  function el(tag, cls='', text) {
    const n = document.createElement(tag);
    if(cls) n.className = 'sr-'+cls;
    if(text!==undefined) n.textContent = text;
    return n;
  }
  function icon(key) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    const path = document.createElementNS(svg.namespaceURI,'path');
    svg.setAttribute('viewBox','0 0 24 24');
    svg.setAttribute('aria-hidden','true');
    path.setAttribute('d',glyphs[key]);
    svg.append(path);
    return svg;
  }
  function btn(cls,label,click) {
    const n = el('button', cls);
    n.type='button';
    if(label) n.setAttribute('aria-label',label);
    n.addEventListener('click',click);
    return n;
  }
  function playLink(item, label, cls) {
    const ms = item?.ms ?? item?.last;
    const hex = item?.hex;
    if(!isStamp(ms) || !/^~?[\da-f]{6}$/i.test(hex || '') || typeof api.play!=='function') return el('div',cls);
    const button = btn(cls, '', () => api.play(hex.toLowerCase(),ms));
    button.title = 'Open '+label+' in Playback';
    button.append(el('span','visually-hidden',button.title+'. '));
    return button;
  }

  function mount(node, hooks={}) {
    if(observer) observer.disconnect();
    for(const panel of rankings)panel.cancel();
    root=node;
    api=hooks;
    selected=year=quarter=signature=null;
    report=reviewSignature=null;
    reviewing='fastest';
    if(!temporary) exclusions=readExclusions();
    compact=!!(root.clientWidth && root.clientWidth<800);
    days=new Map(); years=[];
    root.classList.add('sky-records');
    // Fixed markup only. Receiver-provided fields are rendered with textContent.
    root.innerHTML=`
      <section class="sr-peaks" aria-label="Busiest periods"></section>
      <section class="sr-extremes" aria-label="Aircraft records"></section>
      <details class="sr-notes sr-review">
        <summary>Review records <span class="sr-status" role="status">Waiting for track checks</span></summary>
        <p>Fastest, highest and lowest each require three consecutive direct ADS-B positions. The middle reading must match the surrounding track. Positions must be at most five seconds old. Speed is checked against distance traveled. Only positive airborne barometric altitudes qualify.</p>
        <p>Review up to ten readings per category, one per aircraft per UTC day. Select a reading for Playback. Hide removes that aircraft’s entry for that category and UTC day in this browser only. Your recordings stay intact.</p>
        <div class="sr-review-tools">
          <div class="sr-options" role="group" aria-label="Record category"></div>
          <button class="sr-restore" type="button" hidden>Restore all</button>
        </div>
        <div class="sr-hint" role="status"></div>
        <div class="sr-entries"></div>
      </details>
      <section class="sr-panel sr-calendar">
        <div class="sr-top">
          <h2>Daily traffic</h2>
          <div class="sr-pager"></div>
        </div>
        <div class="sr-heat" role="group" aria-label="Unique aircraft by day"></div>
        <div class="sr-below">
          <div class="sr-readout" aria-live="polite"></div>
          <div class="sr-scale" aria-label="Paler cells have fewer aircraft">
            Fewer <i data-level="1"></i><i data-level="2"></i><i data-level="3"></i><i data-level="4"></i><i data-level="5"></i> More
          </div>
        </div>
      </section>
      <div class="sr-ranks">
        <section class="sr-panel sr-aircraft"></section>
        <section class="sr-panel sr-airlines"></section>
      </div>
      <details class="sr-notes">
        <summary>How these records work</summary>
        <p>The calendar and busiest periods count distinct aircraft addresses in saved snapshots, using station time. Missing minutes can lower the count. A blank day has no indexed snapshots. Colors compare each day with the busiest day of its year.</p>
        <p>Speed is ground speed. Altitudes are airborne barometric readings. Closest uses the horizontal distance from the station to a fresh, direct ADS-B position. Select a record to open the matching recording if it is still available.</p>
        <p>The lists rank all indexed visits. A 15-minute gap starts a new visit. Search keeps the original ranks. Aircraft rows show the latest callsign and open the latest sighting. Airline names are estimates from callsigns starting with three letters and a digit. Other operators can use similar callsigns. Unrecognized prefixes appear as codes.</p>
      </details>`;
    parts=Object.fromEntries(['peaks','extremes','pager','heat','readout','aircraft','airlines','status','options','entries','hint','restore'].map(s=>[s,root.querySelector('.sr-'+s)]));
    for(const [key,title] of checked) {
      const choice=btn('choice','',()=>{reviewing=key; renderChecked();});
      choice.textContent=title;
      choice.dataset.key=key;
      parts.options.append(choice);
    }
    parts.restore.addEventListener('click',()=>{
      if(window.confirm('Restore all hidden aircraft records in this browser?')) {
        exclusions.clear();
        saveExclusions();
        parts.options.querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
      }
    });
    rankings=['aircraft','airlines'].map(ranking);
    if(typeof ResizeObserver!=='undefined') {
      observer=new ResizeObserver(([entry])=>{
        const width=entry.contentRect.width;
        if(!width || compact===(width<800)) return;
        compact=width<800;
        if(year) renderCalendar();
      });
      observer.observe(root);
    }
    parts.heat.append(el('div','placeholder','Waiting for traffic history…'));
  }

  function renderPeaks(peaks) {
    parts.peaks.replaceChildren();
    for(const period of ['minute','hour','day']) {
      const item=peaks?.[period];
      const card=el('div','peak');
      const number=el('strong','',fmt(item?.count));
      number.append(el('small','',' aircraft'));
      const stamp=isStamp(item?.ms) ?
        dayStamp.format(item.ms)+(period==='day'?'':' · '+clock.format(item.ms)) : 'Awaiting snapshots';
      card.append(el('span','', 'Busiest '+period),number,el('span','',stamp));
      parts.peaks.append(card);
    }
  }
  function readExclusions() {
    try {
      const data=JSON.parse(localStorage.getItem(preference)||'[]');
      if(Array.isArray(data))return new Set(data.filter(s=>typeof s==='string' && /^(fastest|highest|lowest)\|[0-9a-f]{6}\|\d{4}-\d\d-\d\d$/.test(s)));
    } catch {}
    return new Set();
  }
  function saveExclusions() {
    try {
      localStorage.setItem(preference,JSON.stringify([...exclusions]));
      temporary=false;
    } catch {temporary=true;}
    renderChecked();
  }
  window.addEventListener('storage',e=>{
    if(report && !temporary && (e.key===preference || e.key===null)){
      exclusions=readExclusions();
      renderChecked();
    }
  });
  const exclusionKey=(key,r)=>key+'|'+r.hex.toLowerCase()+'|'+dateKey(r.ms);
  function reviewRow(key,title,unit,r,leader) {
    const id=exclusionKey(key,r), hidden=exclusions.has(id), hex=r.hex.toUpperCase();
    const flight=String(r.flight||hex).toUpperCase();
    const line=el('div','entry');
    const play=playLink(r,flight,'inspect');
    const name=el('span','identity');
    const value=(key==='fastest'?r.value.toFixed(1):fmt(r.value))+' '+unit;
    const day=dateKey(r.ms)+' UTC';
    name.append(el('b','',flight===hex?hex:flight+' · '+hex),el('span','muted',dayStamp.format(r.ms)+' · '+clock.format(r.ms)));
    const metric=el('span','reading');
    metric.append(el('b','',value),el('span','muted',day));
    play.append(name,metric);
    if(play.tagName==='BUTTON')play.append(icon('open'));
    const label=hidden?'Restore':'Hide';
    const action=btn('toggle',label+' '+title.toLowerCase()+' for '+hex+' on '+day,()=>{
      if(hidden)exclusions.delete(id);
      else {
        if(!window.confirm('Hide '+title.toLowerCase()+' for '+hex+' on '+day+' in this browser? You can restore it here.'))return;
        exclusions.add(id);
      }
      saveExclusions();
      parts.entries.querySelector('[data-id="'+id+'"]')?.focus({preventScroll:true});
    });
    action.dataset.id=id;
    action.textContent=label;
    const state=hidden?'Hidden':r===leader?'Record':'';
    line.dataset.state=state;
    line.append(play,el('span','flag',state),action);
    return line;
  }
  function renderChecked() {
    if(!report)return;
    const v=report.validation;
    const active=v?.version===1 && v.ready===true;
    const list={};
    const winners={closest:report.records?.closest};
    for(const [key] of checked){
      const rows=active?v.candidates?.[key]:null;
      list[key]=Array.isArray(rows)?rows.filter(r=>isStamp(r?.ms) && typeof r.hex==='string' && /^[0-9a-f]{6}$/i.test(r.hex) && Number.isFinite(r.value) && r.value>0).slice(0,10):[];
      winners[key]=list[key].find(r=>!exclusions.has(exclusionKey(key,r)));
    }
    const note=[active?'Track checks active':'Waiting for track checks'];
    if(active && v.building)note.push('Rechecking archive · '+fmt(v.segments)+' segments');
    if(active && v.skipped)note.push(fmt(v.skipped)+' skipped segments');
    if(active && v.bad_days)note.push(fmt(v.bad_days)+' unreadable day indexes');
    if(exclusions.size)note.push(fmt(exclusions.size)+' hidden');
    parts.status.textContent=note.join(' · ');
    const digest=JSON.stringify([active,list,winners.closest,reviewing,[...exclusions],temporary]);
    if(reviewSignature===digest)return;
    reviewSignature=digest;
    renderExtremes(winners,list);
    parts.restore.hidden=!exclusions.size;
    parts.hint.textContent=temporary?'Browser storage unavailable. Changes last until you reload.':'';
    for(const b of parts.options.children)b.setAttribute('aria-pressed',String(b.dataset.key===reviewing));
    const kind=checked.find(([k])=>k===reviewing);
    const rows=list[reviewing];
    const focused=parts.entries.contains(document.activeElement)?document.activeElement.dataset.id:null;
    parts.entries.replaceChildren(...rows.map(r=>reviewRow(...kind,r,winners[reviewing])));
    if(!rows.length)parts.entries.append(el('p','muted','Waiting for confirmed readings.'));
    if(focused)parts.entries.querySelector('[data-id="'+focused+'"]')?.focus({preventScroll:true});
  }
  function renderExtremes(records,list) {
    parts.extremes.replaceChildren();
    for(const [key,title,unit] of measures) {
      const r=records?.[key];
      const ready=Number.isFinite(r?.value) && isStamp(r?.ms);
      const flight=ready ? String(r.flight || r.hex || '').toUpperCase() :
        key==='closest'?'Awaiting data':list[key].length?'All readings hidden':'Awaiting track';
      const card=playLink(ready?r:null,flight,'extreme');
      const heading=el('span','cap');
      const glyph=el('span','disc');
      glyph.append(icon(key));
      heading.append(glyph,el('span','',title));
      if(card.tagName==='BUTTON') heading.append(icon('open'));
      let value='—';
      if(ready) value=key==='closest' ? (r.value>0 && r.value<0.005?'<0.01':r.value.toFixed(2)) : key==='fastest' ? r.value.toFixed(1) : fmt(r.value);
      const metric=el('strong','metric',value);
      metric.append(el('small','',' '+unit));
      card.append(heading,metric,el('span','flight',flight));
      if(ready) card.append(el('span','stamp',dayStamp.format(r.ms)+' · '+clock.format(r.ms)));
      parts.extremes.append(card);
    }
  }
  // Reuse the existing spotting export. Only retain fields used in this view,
  // discarding per-visit history instead of parsing it a second time.
  function aircraftList(doc) {
    if(!Array.isArray(doc?.rows) || !isStamp(doc.now)) throw Error('Missing aircraft data');
    const rows=doc.rows;
    let n=0;
    for(const [hex,type,reg,flight,,last,visits,,days] of rows) {
      if(!Number.isSafeInteger(visits) || visits<1)continue;
      rows[n++]={hex,type,reg,flight,last,visits,days};
    }
    rows.length=n;
    // Match the SQLite preview exactly, including deterministic tie breaks.
    rows.sort((a,b)=>b.visits-a.visits || b.days-a.days || b.last-a.last ||
      (a.hex<b.hex?-1:a.hex>b.hex?1:0));
    rows.forEach((r,i)=>{r.rank=i+1;});
    return {rows,revision:doc.now};
  }
  function ranking(key) {
    const box=parts[key], plane=key==='aircraft';
    const title=plane?'Frequent aircraft':'Airlines by callsign';
    let expanded=false, summary=[], digest, total=0, revision=0, full=null, page=1, pending=null, failed=false;
    const head=el('div','top');
    head.append(el('h2','',title),el('span','muted','Visits'));
    const list=el('ol','list');
    list.setAttribute('aria-label',title);
    const browse=btn('more','',()=>{
      expanded=true;
      if(plane && total>summary.length)load();
      else render();
      close.focus({preventScroll:true});
      reveal();
    });
    browse.setAttribute('aria-expanded','false');
    const close=btn('return','',()=>{
      cancel();
      full=null; failed=false; expanded=false; page=1; search.value='';
      render();
      browse.focus({preventScroll:true});
      reveal();
    });
    close.textContent='Show top 5';
    const tools=el('div','rank-tools');
    const sub=el('div','top');
    sub.append(el('span','muted','All indexed history'),close);
    const filter=el('div','rank-filter');
    const search=el('input','rank-search');
    search.type='search'; search.maxLength=48; search.autocomplete='off';
    search.placeholder=plane?'Registration, hex, type or callsign':'Airline name or code';
    search.setAttribute('aria-label','Search by '+search.placeholder.toLowerCase());
    search.oninput=()=>{page=1; render();};
    const size=el('select','rank-size');
    size.setAttribute('aria-label',key+' rows per page');
    for(const n of [10,25,50,100])size.add(new Option(n+' rows',n));
    size.value='25';
    size.onchange=()=>{page=1; render();};
    filter.append(search,size);
    const notice=el('div','rank-notice');
    const message=el('span','muted');
    message.setAttribute('role','status');
    const refresh=btn('return','',load);
    notice.append(message,refresh);
    const nav=el('div','rank-nav');
    const range=el('span','muted');
    range.setAttribute('role','status');
    const stepper=el('div','rank-step');
    const jump=el('input','rank-jump');
    jump.type='number'; jump.inputMode='numeric'; jump.min='1'; jump.step='1';
    jump.setAttribute('aria-label','Go to '+key+' page');
    jump.onchange=()=>{if(Number.isFinite(jump.valueAsNumber))page=Math.trunc(jump.valueAsNumber);render();};
    jump.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();jump.blur();}};
    const pages=el('span','muted');
    function direction(delta,footer) {
      const b=btn('arrow',(delta<0?'Previous':'Next')+' '+key+' page',()=>{
        page+=delta; render();
        if(footer || b.disabled) {
          const target=delta<0?prev:next;
          (target.disabled?(delta<0?next:prev):target).focus({preventScroll:true});
        }
        if(footer)reveal();
      });
      b.append(icon(delta<0?'back':'next'));
      return b;
    }
    const prev=direction(-1), next=direction(1);
    stepper.append(prev,jump,pages,next);
    nav.append(range,stepper);
    tools.append(sub,filter,notice,nav);
    const foot=el('div','rank-nav');
    const footPrev=direction(-1,true), footNext=direction(1,true);
    const footRange=el('span','muted');
    foot.append(footPrev,footRange,footNext);
    box.append(head,tools,list,browse,foot);
    tools.hidden=browse.hidden=foot.hidden=true;

    function reveal() {
      if(box.getBoundingClientRect().top<0)box.scrollIntoView({block:'start'});
    }
    function cancel() {
      pending?.abort();
      pending=null;
    }
    async function load() {
      if(pending)return;
      const controller=pending=new AbortController();
      const timer=setTimeout(()=>controller.abort(),40000);
      failed=false;
      render();
      try {
        const res=await fetch('./spotter-data/cards.json',{
          mode:'same-origin',cache:'no-store',redirect:'error',signal:controller.signal
        });
        if(!res.ok)throw Error('Aircraft export unavailable');
        const doc=await res.json();
        if(pending===controller)full=aircraftList(doc);
      } catch {
        if(pending===controller)failed=true;
      } finally {
        clearTimeout(timer);
        if(pending===controller){pending=null; render();}
      }
    }
    function showNotice() {
      // Keep an open aircraft list stable while the receiver publishes new
      // data. Never re-download a full export on the automatic polling timer.
      const stale=full && full.revision<revision;
      notice.hidden=!(pending || failed || stale);
      refresh.hidden=!!pending;
      refresh.textContent=failed?'Retry':'Refresh list';
      message.textContent=failed?(full?'Refresh failed. Showing the previous list.':'Could not load the aircraft list.'):
        pending?'Loading all aircraft…':stale?'Newer data available.':'';
    }
    function render() {
      browse.hidden=expanded || total<=5;
      browse.setAttribute('aria-expanded',String(expanded));
      browse.textContent='Browse all '+fmt(total)+' '+key;
      tools.hidden=!expanded;
      foot.hidden=true;
      if(!expanded) {
        drawRank(key,summary.slice(0,5),summary[0]?.visits);
        return;
      }
      showNotice();
      const waiting=plane && !full && total>summary.length;
      nav.hidden=waiting;
      if(waiting) {
        list.replaceChildren();
        return;
      }
      const rows=full?.rows || summary;
      const q=search.value.trim().toUpperCase();
      const matches=q?rows.filter(r=>plane ?
        [r.hex,r.reg,r.type,r.flight].some(v=>v && v.toUpperCase().includes(q)):
        r.code.includes(q) || names[r.code]?.toUpperCase().includes(q)):rows;
      const count=matches.length, limit=+size.value;
      const last=Math.max(1,Math.ceil(count/limit));
      page=Math.min(last,Math.max(1,page));
      const start=(page-1)*limit, end=Math.min(start+limit,count);
      range.textContent=footRange.textContent=count?fmt(start+1)+'–'+fmt(end)+' of '+fmt(count):'0 results';
      stepper.hidden=foot.hidden=last===1;
      prev.disabled=footPrev.disabled=page===1;
      next.disabled=footNext.disabled=page===last;
      jump.max=String(last); jump.value=String(page);
      pages.textContent='of '+fmt(last);
      drawRank(key,matches.slice(start,end),rows[0]?.visits,!!q);
    }
    return {cancel,update(data) {
      const info=data.ranking;
      const rows=data[key]||[];
      const count=plane && info?.version===1?info.aircraft:rows.length;
      revision=info?.revision||0;
      const nextDigest=JSON.stringify([count,rows]);
      if(digest===nextDigest) {
        if(full)showNotice();
        return;
      }
      digest=nextDigest;
      summary=rows.map((row,i)=>({...row,rank:i+1}));
      total=count;
      if(full)showNotice();
      else render();
    }};
  }

  function drawRank(key, rows, top, filtered=false) {
    const list=parts[key].querySelector('ol');
    const max=Math.max(1,top||0);
    list.replaceChildren();
    if(!rows.length) {
      list.append(el('li','placeholder',filtered?'No matches. Try another search.':key==='aircraft'?'No aircraft yet':'No matching callsigns yet'));
      return;
    }
    list.style.setProperty('--sr-digits',Math.max(2,fmt(rows[rows.length-1].rank).length)+'ch');
    for(const [i,row] of rows.entries()) {
      const item=el('li','rank');
      item.value=row.rank||i+1;
      const isAircraft=key==='aircraft';
      const id=isAircraft ? (row.reg || row.hex || '').toUpperCase() : (row.code||'').toUpperCase();
      const rowNode=isAircraft ? playLink(row,id,'row') : el('div','row');
      const heading=el('span','identity');
      const name=isAircraft?id:names[id]||id;
      const second=isAircraft ? [row.type,row.flight,row.reg?row.hex?.toUpperCase():''].filter(Boolean).filter(v=>v!==id).join(' · ') : names[id]?id:'';
      const label=el('span','name');
      label.append(el('b','',name));
      if(second) label.append(el('small','',second));
      const rail=el('span','bar');
      const fill=el('span');
      fill.style.width=(100*Math.max(0,row.visits||0)/max)+'%';
      rail.append(fill);
      heading.append(label,rail);
      rowNode.append(el('span','order',fmt(row.rank||i+1)),heading,el('b','total',fmt(row.visits)));
      if(rowNode.tagName==='BUTTON') rowNode.append(icon('play'));
      item.append(rowNode);list.append(item);
    }
  }

  function chooseDate(key) {
    const row=days.get(key);
    if(!row) return;
    const previous=parts.heat.querySelector('[aria-pressed=true]');
    if(previous) { previous.setAttribute('aria-pressed','false');previous.tabIndex=-1; }
    const current=parts.heat.querySelector('[data-date="'+key+'"]');
    if(current) { current.setAttribute('aria-pressed','true');current.tabIndex=0; }
    selected=key;
    quarter=Math.floor((+key.slice(5,7)-1)/3);
    parts.readout.replaceChildren(el('b','',calStamp.format(toMS(key))),el('span','',fmt(row.count)+' aircraft'));
    if(Number.isFinite(row.minutes)) {
      const h=Math.floor(row.minutes/60),m=row.minutes%60;
      parts.readout.append(el('span','muted',(h?h+'h ':'')+m+'m logged'));
    }
    if(typeof api.day==='function' && (!api.available || api.available(key))) {
      const daily=btn('daily','',()=>api.day(key));
      daily.append('Daily report',icon('open'));
      parts.readout.append(daily);
    }
  }
  function renderCalendar() {
    parts.heat.replaceChildren();
    parts.pager.replaceChildren();
    parts.readout.replaceChildren();
    if(!year || !days.size) {
      parts.heat.append(el('div','placeholder','No indexed days yet'));
      return;
    }
    const period=compact ? 'quarter' : 'year';
    const label=compact?months[quarter*3]+' – '+months[quarter*3+2]+' '+year:String(year);
    const periods=[...new Set([...days.keys()].map(k=>compact?Number(k.slice(0,4))*4+Math.floor((+k.slice(5,7)-1)/3):+k.slice(0,4)))];
    const idx=periods.indexOf(compact?year*4+quarter:year);
    const go=offset=>{
      const v=periods[idx+offset];
      if(v===undefined) return;
      year=compact?Math.floor(v/4):v;
      quarter=compact?v%4:0;
      renderCalendar();
      const focus=parts.pager.querySelector(offset>0?'button:last-child':'button:first-child');
      if(!focus.disabled) focus.focus({preventScroll:true});
      else parts.heat.querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
    };
    const back=btn('arrow','Previous recorded '+period,()=>go(-1));
    const next=btn('arrow','Next recorded '+period,()=>go(1));
    back.disabled=idx<=0;
    next.disabled=idx<0 || idx===periods.length-1;
    back.append(icon('back')); next.append(icon('next'));
    parts.pager.append(back,el('strong','',label),next);

    const month=compact ? quarter*3 : 0;
    const start=Date.UTC(year,month,1),end=Date.UTC(year,month+(compact?3:12),1);
    const first=start-new Date(start).getUTCDay()*dayMS;
    const cols=Math.ceil((end-first)/dayMS/7);
    const grid=el('div','grid');
    grid.style.gridTemplateColumns='26px repeat('+cols+',minmax(0,1fr))';
    const max=Math.max(1,...[...days.values()].filter(v=>+v.date.slice(0,4)===year).map(v=>v.count));
    const cells=new Map();
    for(const [row,day] of [[3,'Mon'],[5,'Wed'],[7,'Fri']]) {
      const n=el('span','day',day);
      n.style.gridArea=row+' / 1';grid.append(n);
    }
    for(let ms=start;ms<end;ms+=dayMS) {
      const day=new Date(ms);
      const key=dateKey(ms);
      const col=2+Math.floor((ms-first)/dayMS/7);
      if(day.getUTCDate()===1) {
        const n=el('span','month',months[day.getUTCMonth()]);
        n.style.gridArea='1 / '+col+' / 2 / span 3';
        grid.append(n);
      }
      const v=days.get(key);
      const title=calStamp.format(ms)+' · '+(v?fmt(v.count)+' aircraft':'No snapshots');
      const tile=v?btn('cell',title,()=>chooseDate(key)):el('span','cell');
      tile.style.gridArea=(day.getUTCDay()+2)+' / '+col;
      tile.title=title;
      if(v) {
        tile.tabIndex=-1;
        tile.dataset.date=key;
        tile.dataset.level=String(Math.max(0,Math.ceil(5*v.count/max)));
        tile.setAttribute('aria-pressed','false');
        tile.addEventListener('keydown',ev=>{
          const step={ArrowUp:-1,ArrowDown:1,ArrowLeft:-7,ArrowRight:7}[ev.key];
          if(!step && ev.key!=='Home' && ev.key!=='End') return;
          ev.preventDefault();
          const dates=Array.from(cells.keys());
          let dest=ev.key==='Home'?dates[0]:ev.key==='End'?dates[dates.length-1]:dateKey(ms+step*dayMS);
          if(!cells.has(dest)) {
            const dir=Math.sign(step);
            dest=dates[dates.indexOf(key)+dir];
          }
          if(dest && cells.has(dest)) {
            chooseDate(dest);
            cells.get(dest).focus({preventScroll:true});
          }
        });
        cells.set(key,tile);
      }
      grid.append(tile);
    }
    parts.heat.append(grid);
    if(cells.size) {
      const key=cells.has(selected)?selected:Array.from(cells.keys()).pop();
      chooseDate(key);
    }
  }
  function update(data) {
    if(!root || !data) return;
    report=data;
    renderChecked();
    for(const panel of rankings)panel.update(data);
    const digest=JSON.stringify([data.peaks,data.days]);
    if(signature===digest) {
      if(selected && (api.available && api.available(selected))!==!!parts.readout.querySelector('button') && typeof api.day==='function') chooseDate(selected);
      return;
    }
    const focused=root.contains(document.activeElement)?document.activeElement:null;
    const focusKey=focused?.dataset?.date;
    renderPeaks(data.peaks);
    const items=(data.days||[]).filter(v=>datePattern.test(v.date) && Number.isFinite(toMS(v.date)) && Number.isFinite(v.count))
      .slice().sort((a,b)=>a.date.localeCompare(b.date));
    days=new Map(items.map(v=>[v.date,v]));
    years=[...new Set(items.map(d=>Number(d.date.slice(0,4))))];
    if(!days.has(selected) || !years.includes(year)) selected=items[items.length-1]?.date || null;
    year=selected ? Number(selected.slice(0,4)) : null;
    quarter=selected ? Math.floor((Number(selected.slice(5,7))-1)/3) : 0;
    renderCalendar();
    if(focusKey && days.has(focusKey)) parts.heat.querySelector('[data-date="'+focusKey+'"]')?.focus({preventScroll:true});
    signature=digest;
  }
  window.SkyRecords=Object.freeze({mount,update});
})();

'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const zone = AdsbStation.tz;
  const stamp = new Intl.DateTimeFormat('en-US', {timeZone:zone,month:'short',day:'numeric',hour:'numeric',minute:'2-digit',timeZoneName:'short'});
  const clock = new Intl.DateTimeFormat('en-US', {timeZone:zone,hour:'numeric',minute:'2-digit'});
  const day = new Intl.DateTimeFormat('en-US', {timeZone:zone,weekday:'short',hour:'numeric'});
  const tracks = [
    {key:'temp_c', label:'CPU temperature',unit:'°C',color:'var(--accent, #efbb75)'},
    {key:'fan_duty_pct',label:'Commanded fan duty',unit:'%',color:'var(--green, #bfd095)',percent:true},
    {key:'sdr_dropped_per_min',label:'Dropped SDR samples per minute',unit:'samples/min',color:'#e5ddd0'},
    {key:'msg_s',label:'ADS-B message rate',unit:'msg/s',color:'#e6a6af'}
  ];
  const finite = Number.isFinite;
  function el(tag, text, cls) {
    const n = document.createElement(tag);
    if (text != null) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  }
  function svg(tag, attrs, text) {
    const n = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key, value] of Object.entries(attrs)) n.setAttribute(key, value);
    if (text != null) n.textContent = text;
    return n;
  }
  const format = (v, unit) => finite(v) ? v.toLocaleString('en-US',{maximumFractionDigits:1}) + ' ' + unit : '—';
  function duration(s) {
    if (s < 60) return Math.round(s) + ' s';
    const minutes = Math.round(s / 60);
    if (minutes < 60) return minutes + ' min';
    const left = minutes % 60;
    return Math.floor(minutes / 60) + ' h' + (left ? ' ' + left + ' min' : '');
  }
  const host = $('cool-plots');
  let hours = 1, history, live, model, selected = null, shownEvents = 8;
  let cachedHistory, cachedWidth, cachedHours, cachedSensors, metrics=tracks, chartViews = [];
  const size = {left:48,right:13,top:10,bottom:84,height:100};
  function prepare(h, span, endFallback) {
    const fields = h?.fields || [], input = h?.rows || [];
    const ti = fields.indexOf('ts'), index = metrics.map(m => fields.indexOf(m.key));
    const hi = fields.indexOf('fan_high_s'), oi = fields.indexOf('fan_observed_s');
    const published = finite(h?.ts) ? h.ts : endFallback;
    const minute = Math.floor(published / 60) * 60;
    const blankLast = input.at(-1)?.[ti];
    const end = finite(blankLast) && blankLast >= minute && blankLast <= published ? minute + 60 : minute;
    const start = end - span * 3600;
    const rows = [], byTime = new Map();
    let high = 0, observed = 0;
    for (const row of input) {
      const t = row[ti];
      if (!finite(t) || t < start || t >= end || t > published) continue;
      const sample = {t, values:index.map(i => finite(row[i]) ? row[i] : null)};
      rows.push(sample);
      byTime.set(t, sample);
      if (finite(row[oi]) && row[oi] > 0 && finite(row[hi]) && row[hi] >= 0 && row[hi] <= row[oi]) {
        observed += row[oi];
        high += row[hi];
      }
    }
    const events = (h?.cooling_events || []).filter(e => finite(e.ts) && e.ts >= start && e.ts < end && e.kind === 'fan').sort((a,b) => a.ts - b.ts);
    return {start,end,rows,byTime,high,observed,events};
  }
  function yBounds(metric, rows, index) {
    if (metric.percent) return [0,100];
    let min = Infinity, max = -Infinity;
    for (const row of rows) {
      const v = row.values[index];
      if (finite(v)) { min = Math.min(min,v); max = Math.max(max,v); }
    }
    if (!finite(max)) return metric.key === 'temp_c' ? [35,65] : [0,10];
    if (metric.key === 'temp_c') {
      const span = max-min;
      const step = span > 20 ? 5 : span > 6 ? 2 : 1;
      return [Math.floor((min-0.4)/step)*step, Math.ceil((max+0.4)/step)*step];
    }
    const step = 10**Math.floor(Math.log10(Math.max(1,max)));
    return [0,Math.max(1,Math.ceil(max/step)*step)];
  }
  // Keep the minimum and maximum in a screen pixel. Start a new stroke at each
  // missing sample so zooming out cannot connect a telemetry gap.
  function stroke(rows, index, x, y) {
    const parts = [];
    let bucket = null, previousTime = null, lastPoint = null;
    function flush() {
      if (!bucket) return;
      const samples = [...new Set([bucket.first,bucket.min,bucket.max,bucket.last])].sort((a,b)=>a.t-b.t);
      for (const r of samples) {
        const px = x(r.t).toFixed(2), py = y(r.values[index]).toFixed(2);
        if (!lastPoint) {
          parts.push('M'+px+' '+py, 'l0 .01');
        } else {
          parts.push('L'+px+' '+py);
        }
        lastPoint = r;
      }
      bucket = null;
    }
    for (const row of rows) {
      const v = row.values[index];
      if (!finite(v) || (previousTime !== null && row.t-previousTime > 60)) {
        flush();
        lastPoint = null;
      }
      previousTime = row.t;
      if (!finite(v)) continue;
      const pixel = Math.floor(x(row.t));
      if (!bucket || pixel !== bucket.pixel) {
        flush();
        bucket = {pixel,first:row,min:row,max:row,last:row};
      } else {
        bucket.last = row;
        if (v < bucket.min.values[index]) bucket.min = row;
        if (v > bucket.max.values[index]) bucket.max = row;
      }
    }
    flush();
    return parts.join(' ');
  }
  function drawTrack(metric, index, width, x) {
    const item = el('div',null,'cool-track');
    const label = el('div',null,'cool-track-label'), readout = el('output','—');
    label.append(el('h3',metric.label), readout);
    // This visible status is updated as the cursor moves across the tracks.
    // Only the selected timestamp is announced on keyboard use.
    readout.setAttribute('aria-live','off');
    readout.style.color = metric.color;
    const chart = svg('svg',{viewBox:'0 0 '+width+' '+size.height,role:'img','aria-label':metric.label+' in '+metric.unit});
    const [min,max] = yBounds(metric,model.rows,index);
    const y = v => size.bottom-(v-min)/(max-min)*(size.bottom-size.top);
    const axisLabel = n => n.toLocaleString('en-US',{
      notation:metric.key === 'sdr_dropped_per_min' && n >= 1000 ? 'compact' : 'standard', maximumFractionDigits:1
    });
    for (const n of [max,(min+max)/2,min]) {
      const py = y(n);
      chart.append(svg('line',{x1:size.left,x2:width-size.right,y1:py,y2:py,class:'cool-gridline'}),
        svg('text',{x:size.left-6,y:py+4,'text-anchor':'end'},axisLabel(n)));
    }
    const buckets = new Set();
    for (const e of model.events) {
      const px = Math.round(x(e.ts)), id = px+e.kind;
      if (buckets.has(id)) continue;
      buckets.add(id);
      const marker = svg('line',{x1:px,x2:px,y1:size.top,y2:size.bottom,class:'cool-marker',stroke:'var(--accent, #efbb75)'});
      marker.append(svg('title',{},e.text));
      chart.append(marker);
    }
    const path = stroke(model.rows,index,x,y);
    if (path) chart.append(svg('path',{d:path,fill:'none',stroke:metric.color,'stroke-width':1.8,'stroke-linejoin':'round','stroke-linecap':'round'}));
    else chart.append(svg('text',{x:(width+size.left-size.right)/2,y:(size.bottom+size.top)/2-8,'text-anchor':'middle'},'No samples in this window'));
    const cross = svg('line',{y1:size.top,y2:size.bottom,class:'cool-cursor'});
    const dot = svg('circle',{r:3,fill:metric.color});
    chart.append(cross,dot);
    item.append(label,chart);
    host.append(item);
    return {cross,dot,readout,x,y};
  }
  function drawAxis(width, x) {
    const axis = svg('svg',{viewBox:'0 0 '+width+' 23'});
    const count = width < 450 ? 2 : width < 650 ? 3 : 4;
    for (let i=0; i<=count; i++) {
      const ts = model.start+(model.end-model.start)*i/count;
      axis.append(svg('text',{x:x(ts),y:15,'text-anchor':i===0?'start':i===count?'end':'middle'},(hours===168?day:clock).format(ts*1000)));
    }
    $('cool-axis').replaceChildren(axis);
  }
  function showMinute(t) {
    if (!model || !chartViews.length) return;
    const ts = Math.floor(Math.min(model.end-60,Math.max(model.start,t))/60)*60;
    const row = model.byTime.get(ts);
    $('cool-time').textContent = stamp.format(ts*1000) + (row ? '' : ' · No sample');
    chartViews.forEach((view,i) => {
      const px = view.x(ts), v = row?.values[i];
      view.cross.setAttribute('x1',px);
      view.cross.setAttribute('x2',px);
      view.readout.textContent = format(v,metrics[i].unit);
      view.dot.style.display = finite(v) ? '' : 'none';
      if (finite(v)) {
        view.dot.setAttribute('cx',px);
        view.dot.setAttribute('cy',view.y(v));
      }
    });
  }
  function events() {
    const entries = model.events.slice().reverse(), list = $('cool-events');
    list.replaceChildren();
    for (const e of entries.slice(0,shownEvents)) {
      const button = el('button',null,'cool-event');
      button.type = 'button'; button.dataset.kind = e.kind;
      button.append(el('time',stamp.format(e.ts*1000)),el('span',e.text));
      button.addEventListener('click',()=>{
        selected = Math.floor(e.ts/60)*60;
        host.focus();
        showMinute(selected);
      });
      list.append(button);
    }
    if (!entries.length) list.append(el('p', history ? 'No fan setting changes recorded in this window.' : 'Waiting for event history.','empty'));
    $('cool-more').hidden = entries.length <= shownEvents;
  }
  function stats() {
    const fresh = finite(live?.ts) && Math.abs(Date.now()/1000-live.ts)<=30;
    const fan = fresh ? live?.system?.fan : null;
    $('cool-fresh').textContent = fresh ? 'Latest reading' : 'Awaiting current telemetry';
    $('cool-target').textContent = format(fan?.target_c,'°C');
    $('cool-freq').textContent = format(fan?.pwm_hz,'Hz');
    $('cool-duty').textContent = format(fan?.duty_pct,'%');
    const warning = fresh && live?.alerts?.active?.find(a=>a.key==='cooling');
    $('cool-limit').hidden = !warning;
    if (warning) $('cool-limit').textContent = warning.title + ' · ' + warning.detail + (warning.verified === false ? ' · Awaiting fresh readings' : '');
  }
  function draw() {
    const width = Math.max(180,Math.round(host.clientWidth)-16);
    const hasTemperature=finite(live?.system?.temp_c), hasDuty=finite(live?.system?.fan?.duty_pct);
    const sensors=Number(hasTemperature)+2*Number(hasDuty);
    if (cachedWidth===width && cachedHistory===history && cachedHours===hours && cachedSensors===sensors) return;
    cachedSensors=sensors;
    function recorded(key) {
      const i=history?.fields?.indexOf(key) ?? -1;
      return i>=0 && history.rows.some(row=>finite(row[i]));
    }
    const temperature=hasTemperature || recorded('temp_c');
    const duty=hasDuty || recorded('fan_duty_pct');
    metrics=tracks.filter(t=>t.key==='temp_c'?temperature:t.key==='fan_duty_pct'?duty:true);
    $('cool-controller').hidden=!duty && !live?.alerts?.active?.some(a=>a.key==='cooling');
    $('cool-settings').hidden=!duty && !history?.cooling_events?.length;
    $('cool-unavailable').hidden=!live || temperature || duty;
    cachedWidth=width; cachedHistory=history; cachedHours=hours;
    model = prepare(history,hours,Date.now()/1000);
    if (selected !== null && (selected < model.start || selected >= model.end)) selected = null;
    const x = t => size.left+(t-model.start)/(model.end-model.start)*(width-size.left-size.right);
    host.replaceChildren();
    chartViews = metrics.map((metric,index)=>drawTrack(metric,index,width,x));
    drawAxis(width,x);
    if (model.rows.length || selected !== null) showMinute(selected ?? model.rows.at(-1).t);
    else {
      $('cool-time').textContent = history ? 'No recorded minutes' : 'Waiting for history';
      for (const {cross,dot} of chartViews) { cross.style.display='none'; dot.style.display='none'; }
    }
    $('cool-high').textContent = model.observed ? duration(model.high) : '—';
    $('cool-observed').textContent = model.observed ? format(model.high/model.observed*100,'%') + ' of ' + duration(model.observed) + ' observed' : 'Awaiting measured fan time';
    events();
  }
  function point(event) {
    if (!model || !model.rows.length) return;
    const rect = host.querySelector('svg').getBoundingClientRect();
    const pixel = (event.clientX-rect.left)*cachedWidth/Math.max(1,rect.width);
    const frac = Math.min(1,Math.max(0,(pixel-size.left)/(cachedWidth-size.left-size.right)));
    selected = Math.min(model.end-60,model.start+Math.round(frac*(model.end-model.start)/60)*60);
    showMinute(selected);
  }
  host.addEventListener('pointermove',point);
  host.addEventListener('pointerdown',point);
  host.addEventListener('keydown',e=>{
    if (!['ArrowLeft','ArrowRight','Home','End'].includes(e.key) || !model?.rows.length) return;
    e.preventDefault();
    const base = selected ?? model.rows.at(-1).t;
    const delta = (e.shiftKey ? 10 : 1)*60;
    selected = e.key==='Home' ? model.start : e.key==='End' ? model.end-60 : Math.max(model.start,Math.min(model.end-60,base+(e.key==='ArrowLeft'?-delta:delta)));
    $('cool-time').setAttribute('aria-live','polite');
    showMinute(selected);
  });
  $('cool-window').addEventListener('click',e=>{
    const b = e.target.closest('button[data-hours]');
    if (!b) return;
    hours = Number(b.dataset.hours);
    shownEvents = 8; selected = null;
    for (const btn of $('cool-window').querySelectorAll('button')) btn.setAttribute('aria-pressed',String(btn===b));
    draw();
  });
  $('cool-more').addEventListener('click',()=>{shownEvents+=12;events();});
  window.addEventListener('resize',()=>{if (!$('page-cooling').hidden) draw();});
  window.StationCooling = Object.freeze({render(l,h){live=l;history=h;stats();draw();}});
})();

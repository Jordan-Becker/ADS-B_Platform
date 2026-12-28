/* Receiver charts. All inputs are local collector snapshots, in UTC epoch seconds. */
(() => {
  'use strict';
  const svgNS = 'http://www.w3.org/2000/svg';
  const green = 'var(--green, #71e3c1)';
  const amber = 'var(--accent, #ffbc79)';
  const finite = value => typeof value === 'number' && Number.isFinite(value);
  const defaultZone = AdsbStation.tz;
  const dateFormats = new Map();
  const charts = new WeakMap();

  function svg(tag, attributes = {}, text = '') {
    const node = document.createElementNS(svgNS, tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    if (text !== '') node.textContent = text;
    return node;
  }

  function html(tag, className, text = '') {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text;
    return node;
  }

  function timeLabel(epoch, style, zone) {
    const key = [style, zone].join('/');
    if (!dateFormats.has(key)) {
      const choices = {
        time: {hour: 'numeric', minute: '2-digit'},
        precise: {month:'short',day:'numeric',hour:'numeric',minute:'2-digit',second:'2-digit',timeZoneName:'short'},
        day: {month: 'short', day: 'numeric'},
        full: {month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short'}
      };
      const opts = {timeZone: zone || defaultZone, ...choices[style]};
      try { dateFormats.set(key, new Intl.DateTimeFormat('en-US', opts)); }
      catch { dateFormats.set(key, new Intl.DateTimeFormat('en-US', {...opts, timeZone: defaultZone})); }
    }
    return dateFormats.get(key).format(epoch * 1000);
  }

  function number(value, digits) {
    return finite(value) ? value.toLocaleString('en-US', {maximumFractionDigits: digits}) : '—';
  }

  function niceStep(value) {
    const exp = Math.pow(10, Math.floor(Math.log10(Math.max(value, 1e-6))));
    const fraction = value / exp;
    return (fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 2.5 ? 2.5 : fraction <= 5 ? 5 : 10) * exp;
  }

  // Store four points per screen column at most, including its min and max.
  // Keep missing periods split, so hardware or service downtime stays visible.
  function reduceRun(run, x, rows) {
    if (run.length < 4) return run;
    const kept = [];
    let first = 0;
    while (first < run.length) {
      const col = Math.floor(x(rows[run[first]].t));
      let last = first;
      let lo = first;
      let hi = first;
      while (last + 1 < run.length && Math.floor(x(rows[run[last + 1]].t)) === col) {
        last++;
        if (rows[run[last]].v < rows[run[lo]].v) lo = last;
        if (rows[run[last]].v > rows[run[hi]].v) hi = last;
      }
      const ordered = [first, lo, hi, last].sort((a, b) => a - b);
      for (let i = 0; i < ordered.length; i++) {
        if (i === 0 || ordered[i] !== ordered[i - 1]) kept.push(run[ordered[i]]);
      }
      first = last + 1;
    }
    return kept;
  }

  function nearestIndex(rows, t) {
    let lo = 0, hi = rows.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (rows[mid].t < t) lo = mid + 1;
      else hi = mid;
    }
    return lo > 0 && t - rows[lo - 1].t <= rows[lo].t - t ? lo - 1 : lo;
  }

  function trend(container, series, metricKey, hours, options = {}) {
    if (!container) return;
    const render = () => drawTrend(container, series, metricKey, hours, options);
    let state = charts.get(container);
    if (!state) {
      state = {width: 0, render};
      charts.set(container, state);
      if (window.ResizeObserver) {
        state.observer = new ResizeObserver(() => {
          if (container.clientWidth > 0 && Math.abs(state.width - container.clientWidth) > 3) state.render();
        });
        state.observer.observe(container);
      }
    }
    state.render = () => {
      state.width = container.clientWidth;
      render();
    };
    state.render();
  }

  function drawTrend(container, series, metricKey, hours, options) {
    const {start, end, data, starts = []} = series;
    const unit = options.unit || '';
    const label = options.label || metricKey;
    const zone = options.tz || defaultZone;
    const color = options.color || green;
    const decimals = options.decimals ?? (['ghz', 'signal_dbfs', 'msg_s', 'cpu_pct', 'temp_c', 'range_nm'].includes(metricKey) ? 1 : 0);
    const valid = data.filter(row => finite(row.v));
    const axisNumber = v => metricKey === 'sdr_dropped_per_min' && Math.abs(v) >= 1000
      ? v.toLocaleString('en-US', {notation:'compact', maximumFractionDigits:1}) : number(v,3);
    const unitValue = v => number(v, decimals) + (unit ? ' ' + unit : '');
    const width = Math.min(1920, Math.max(270, container.clientWidth || 700));
    const height = width < 470 ? 190 : 224;
    const margin = {l: width < 470 ? 44 : 54, r: 12, t: 10, b: 30};
    const left = margin.l, right = width - margin.r, top = margin.t, bottom = height - margin.b;
    let lo = valid.length ? Math.min(...valid.map(row => row.v)) : 0;
    let hi = valid.length ? Math.max(...valid.map(row => row.v)) : 1;

    const absolute = !['dBFS','dB','°C'].includes(unit);
    if (absolute) lo = Math.min(0, lo);
    if (unit === '%' && metricKey !== 'strong_pct' && metricKey !== 'corrected_pct') {
      lo = 0; hi = Math.max(100, hi);
    }
    if (lo === hi) {
      const pad = lo === 0 ? 1 : Math.max(Math.abs(lo) * 0.05, 0.1);
      if (!absolute) lo -= pad;
      hi += pad;
    }
    const step = niceStep((hi - lo) / 4);
    lo = Math.floor(lo / step) * step;
    hi = Math.ceil(hi / step) * step;
    const x = t => left + ((t - start) / (end - start)) * (right - left);
    const y = v => bottom - ((v - lo) / (hi - lo)) * (bottom - top);
    const chart = svg('svg', {class: 'rx-trend-svg', viewBox: '0 0 ' + width + ' ' + height, role: 'img',
      tabindex: '0', 'aria-label': label + ', ' + options.period.toLowerCase() + '. Use left and right arrows to inspect measurements.'});
    const footer = html('div','rx-plot-readout');
    const selected = html('span', 'rx-value');
    const stamp = html('span', 'rx-stamp');
    footer.append(selected, stamp);
    container.replaceChildren(chart, footer);

    for (let i = 0; i <= Math.round((hi-lo) / step); i++) {
      const v = lo + step*i, py = y(v);
      chart.append(svg('line',{x1:left, x2:right, y1:py, y2:py, class:'rx-grid'}),
        svg('text',{x:left - 7,y:py+4,'text-anchor':'end',class:'rx-axis'},axisNumber(Math.abs(v) < 1e-8 ? 0 : v)));
    }
    const tickCount = width < 400 ? 3 : width < 750 ? 4 : 6;
    for (let i = 0; i <= tickCount; i++) {
      const t = start + (end-start)*i/tickCount;
      chart.append(svg('text',{x:x(t),y:height-7,'text-anchor': i === 0 ? 'start' : i === tickCount ? 'end' : 'middle',class:'rx-axis'},
        timeLabel(t, hours <= 24 ? 'time' : 'day', zone)));
    }
    if (!valid.length && !starts.length) {
      chart.append(svg('text',{x:(right+left)/2,y:(top+bottom)/2,'text-anchor':'middle',class:'rx-empty'},'No samples in this window'));
      selected.textContent = 'Awaiting ' + label.toLowerCase() + ' samples';
      return;
    }

    const runs = [];
    let run = [];
    for (let i = 0; i < data.length; i++) {
      if (!finite(data[i].v) || (i && data[i].t - data[i-1].t > (options.bucketSeconds || 60)*1.5)) {
        if (run.length) runs.push(run);
        run = [];
      }
      if (finite(data[i].v)) run.push(i);
    }
    if (run.length) runs.push(run);
    for (const indices of runs) {
      const compact = reduceRun(indices, x, data);
      if (compact.length === 1) {
        const row = data[compact[0]];
        chart.append(svg('circle',{cx:x(row.t),cy:y(row.v),r:2.5,fill:color}));
        continue;
      }
      const path = compact.map((i,j) => (j === 0 ? 'M' : 'L')+x(data[i].t).toFixed(2)+' '+y(data[i].v).toFixed(2)).join(' ');
      const area = path + ' L'+x(data[compact.at(-1)].t).toFixed(2)+' '+bottom+' L'+x(data[compact[0]].t).toFixed(2)+' '+bottom+' Z';
      chart.append(svg('path',{d:area,fill:color,opacity:'.07'}), svg('path',{d:path,stroke:color,fill:'none','stroke-width':2,'stroke-linejoin':'round'}));
    }

    const startByMinute = new Map();
    const startByPixel = new Map();
    for (const event of starts) {
      const [t, duty] = event;
      const minute = Math.floor(t / 60) * 60;
      startByMinute.set(minute, Math.max(startByMinute.get(minute) || 0, duty));
      const column = Math.floor(x(t));
      if (!startByPixel.has(column) || startByPixel.get(column)[1] < duty) startByPixel.set(column, event);
    }
    for (const [t, duty] of startByPixel.values()) {
      const mark = svg('circle', {cx:x(t),cy:y(duty),r:3,fill:green,class:'fan-start'});
      mark.append(svg('title', {}, 'Fan start · ' + unitValue(duty) + ' · ' + timeLabel(t,'full',zone)));
      chart.append(mark);
    }
    if (!valid.length) {
      const [t, duty] = starts.at(-1);
      selected.textContent = 'Fan start · ' + unitValue(duty);
      stamp.textContent = timeLabel(t,'full',zone);
      return;
    }

    const cursor = svg('line',{y1:top, y2:bottom,class:'rx-cursor'});
    const dot = svg('circle',{r:4,fill:color,stroke:'var(--panel, #122028)','stroke-width':2});
    chart.append(cursor,dot);
    let index = data.length-1;
    function inspect(i, idle = false, gapTime = null) {
      index = Math.min(Math.max(i,0),data.length-1);
      const row = data[index];
      const t = gapTime ?? row.t;
      const v = gapTime !== null ? null : row.v;
      cursor.setAttribute('x1',x(t)); cursor.setAttribute('x2',x(t));
      cursor.style.display = idle ? 'none' : '';
      dot.style.display = finite(v) ? '' : 'none';
      dot.setAttribute('cx',x(t)); dot.setAttribute('cy',finite(v)?y(v):bottom);
      selected.textContent = finite(v) ? unitValue(v) : 'No measurement';
      const startingDuty = startByMinute.get(Math.floor(t / 60) * 60);
      if (startingDuty !== undefined) selected.textContent += ' · Startup ' + unitValue(startingDuty);
      stamp.textContent = (idle ? 'Last sample · ' : '') + timeLabel(t,options.bucketSeconds===10?'precise':'full',zone);
    }
    const lastIdx = nearestIndex(data, valid.at(-1).t);
    inspect(lastIdx,true);
    chart.addEventListener('pointermove', e => {
      const bounds = chart.getBoundingClientRect();
      const px = (e.clientX - bounds.left) / bounds.width * width;
      const at = Math.max(start,Math.min(end,start+(px-left)/(right-left)*(end-start)));
      const i = nearestIndex(data,at);
      inspect(i,false,Math.abs(data[i].t-at)>(options.bucketSeconds || Math.max(65,(end-start)/(right-left)*2))?at:null);
    });
    chart.addEventListener('pointerleave',() => inspect(lastIdx,true));
    chart.addEventListener('keydown',e => {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight' && e.key !== 'Home' && e.key !== 'End') return;
      e.preventDefault();
      inspect(e.key === 'Home' ? 0 : e.key === 'End' ? data.length-1 : index+(e.key === 'ArrowLeft'?-1:1));
    });
  }

  const compass = ['N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSW','SW','WSW','W','WNW','NW','NNW'];
  function vector(deg, range) {
    const radians = deg * Math.PI / 180;
    return [Math.sin(radians)*range,-Math.cos(radians)*range].map(n=> +n.toFixed(2));
  }

  function coverage(container, cov, mode) {
    if (!container) return;
    const sets = mode === 'site' ? [
      {key:'site',name:'Station baseline',color:amber,dash:'3 3'},
      {key:'today',name:'Today',color:green}
    ] : [
      {key:mode==='low'?'low_before':'before',name:'Before change',color:amber,dash:'3 3'},
      {key:mode==='low'?'low_after':'after',name:'Since change',color:green}
    ];
    const bin = finite(cov?.bin_deg) && cov.bin_deg>0 ? cov.bin_deg : 10;
    const n = Math.round(360/bin);
    const maxValues = sets.flatMap(s=>(cov?.[s.key] || []).filter(finite));
    const peak = Math.max(0,...maxValues);
    const interval = niceStep(Math.max(4,peak)/4);
    const max = interval * Math.max(1,Math.ceil(peak/interval));
    const radius = 158;
    const chart = svg('svg',{class:'rx-polar-svg',viewBox:'-192 -185 384 370', role:'img',tabindex:'0',
      'aria-label':'Directional coverage in nautical miles, north up. Use arrow keys to compare sectors.'});
    const legend = html('div','rx-plot-legend');
    for (const s of sets) {
      const key = html('span','rx-legend-key',s.name);
      key.style.setProperty('--series-color',s.color);
      if (s.dash) key.classList.add('rx-legend-dash');
      legend.append(key);
    }
    container.replaceChildren(legend,chart);
    for (let angle=0; angle<360; angle+=30) {
      const [x,y]=vector(angle,radius);
      chart.append(svg('line',{x1:0,y1:0,x2:x,y2:y,class:'rx-spoke'}));
    }
    for (let value=interval; value<=max+1e-6; value+=interval) chart.append(svg('circle',{cx:0,cy:0,r:radius*value/max,class:'rx-ring'}));

    // Each bin records a maximum for a ten-degree arc. Hollow sectors have
    // no observation and must not be bridged by an interpolated outline.
    for (const s of sets) {
      const bins = cov?.[s.key] || [];
      for (let i=0;i<n;i++) {
        if (!finite(bins[i]) || bins[i]<=0) continue;
        const r = bins[i]/max*radius;
        const low = i*bin-bin/2, high = low+bin;
        const from = vector(low,r).join(' '), to = vector(high,r).join(' ');
        const arc = 'M'+from+' A'+r.toFixed(2)+' '+r.toFixed(2)+' 0 0 1 '+to;
        chart.append(svg('path',{d:arc+' L0 0 Z',fill:s.color,opacity:'.10'}));
        const prev = bins[(i+n-1)%n];
        const line = svg('path',{d:'M'+vector(low,finite(prev)?radius*prev/max:0).join(' ')+' L'+from+' A'+r.toFixed(2)+' '+r.toFixed(2)+' 0 0 1 '+to + (!finite(bins[(i+1)%n]) ? ' L0 0':''),
          fill:'none',stroke:s.color,'stroke-width':1.9,'stroke-linejoin':'round'});
        if (s.dash) line.setAttribute('stroke-dasharray',s.dash);
        chart.append(line);
      }
    }
    if (maxValues.length) {
      for (let value=interval;value<=max+1e-6;value+=interval) {
        const [x,y]=vector(34,radius*value/max);
        chart.append(svg('text',{x,y,'text-anchor':'middle',class:'rx-ring-label'},number(value,1)));
      }
    }
    for (let i=0;i<8;i++) {
      const [x,y]=vector(i*45,175);
      const text = svg('text',{x,y:y+4,'text-anchor':'middle',class:'rx-axis rx-direction'},compass[i*2]);
      chart.append(text);
    }
    chart.append(svg('circle',{cx:0,cy:0,r:4,fill:green,stroke:'var(--panel, #122028)','stroke-width':1.5}));
    const line = svg('line',{x1:0,y1:0,class:'rx-cursor'});
    line.style.display='none'; chart.append(line);
    const info = html('div','rx-plot-readout');
    const bearing = html('span','rx-value');
    const details = html('span','rx-stamp');
    info.append(bearing,details); container.append(info);
    let active = 0;
    function idle() {
      line.style.display='none';
      if (peak>0) { bearing.textContent='Outer ring '+number(max,1)+' nm'; details.textContent='Select a bearing to inspect'; }
      else { bearing.textContent='Awaiting position reports'; details.textContent='No coverage recorded for this comparison'; }
    }
    function inspect(index) {
      active = (index+n)%n;
      const mid = active*bin;
      const start = (mid-bin/2+360)%360, end = (mid+bin/2)%360;
      const [x,y] = vector(mid,radius);
      line.setAttribute('x2',x); line.setAttribute('y2',y); line.style.display='';
      bearing.textContent=number(start,0)+'–'+number(end,0)+'° '+compass[Math.round(mid/22.5)%16];
      details.textContent=sets.map(s=>{const v=cov?.[s.key]?.[active];return s.name+' '+(finite(v)?number(v,1)+' nm':'—');}).join(' · ');
    }
    idle();
    function pointer(e) {
      const matrix=chart.getScreenCTM();
      if (!matrix) return;
      const point=new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix.inverse());
      if (Math.hypot(point.x,point.y)>radius+15 || Math.hypot(point.x,point.y)<2) return idle();
      const deg=(Math.atan2(point.x,-point.y)*180/Math.PI+360)%360;
      inspect(Math.round(deg/bin));
    }
    chart.addEventListener('pointermove',pointer);
    chart.addEventListener('pointerdown',pointer);
    chart.addEventListener('pointerleave',idle);
    chart.addEventListener('keydown',e=>{
      if (e.key!=='ArrowLeft' && e.key!=='ArrowRight') return;
      e.preventDefault(); inspect(active+(e.key==='ArrowLeft'?-1:1));
    });
  }

  window.ReceiverPlots = Object.freeze({trend,coverage});
})();

/* ADS-B Platform. Presentation only. The station application owns all readings and navigation. */
(() => {
  'use strict';
  const one = s => document.querySelector(s);
  const root = document.documentElement;
  if (!one('.topinner') || root.classList.contains('bento-on')) return;
  root.classList.add('bento-on');
  const glyphs = {
    overview: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    trends: '<path d="M3 17l6-6 4 4 8-9m-6 0h6v6"/>',
    cooling: '<path d="M14 13.4V5a3 3 0 0 0-6 0v8.4a5 5 0 1 0 6 0ZM11 10v7M18 5h2m-2 4h1"/><circle cx="11" cy="17" r="1" fill="currentColor"/>',
    spotting: '<path d="M12 2l3 6.5 7 1-5 5 1.2 7-6.2-3.4-6.2 3.4 1.2-7-5-5 7-1Z"/>',
    records: '<path d="M7 3h10v5c0 8-10 8-10 0V3ZM7 5H3c0 4 1 6 5 6m9-6h4c0 4-1 6-5 6M12 14v6m-5 1h10"/>',
    replay: '<path d="M3 10a9 9 0 1 1 1 7M3 5v5h5"/><path d="m11 8.5 5 3.5-5 3.5Z"/>',
    shared: '<circle cx="6" cy="12" r="3"/><circle cx="18" cy="5" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.7 10.5 6.6-3.9m-6.6 6.9 6.6 3.9"/>',
    events: '<path d="M18 9a6 6 0 1 0-12 0c0 5-2 6-3 8h18c-1-2-3-3-3-8ZM10 20a2.5 2.5 0 0 0 4 0"/>',
    coverage: '<path d="M21.4 9a10 10 0 1 1-6.5-6.5M17.8 11a6 6 0 1 1-4.9-4.9M12 12l8-8"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/>',
    system: '<rect x="5" y="5" width="14" height="14" rx="3"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"/>',
    export: '<path d="M12 3v12M7 10l5 5 5-5M4 15v4c0 1 .5 1.5 1.5 1.5h13c1 0 1.5-.5 1.5-1.5v-4"/>',
    links: '<path d="M10 13a5 5 0 0 0 7.3.2l3-3a5 5 0 0 0-7.1-7.1L11 5.3M14 11a5 5 0 0 0-7.3-.2l-3 3a5 5 0 0 0 7.1 7.1l2.2-2.2"/>',
    map: '<path d="m3 5 6-2 6 3 6-2v15l-6 2-6-3-6 2ZM9 3v15M15 6v15"/>',
    signal: '<path d="M3.5 8a13.2 13.2 0 0 1 17 0M6.5 11.4a8.5 8.5 0 0 1 11 0m-8 3.3a4 4 0 0 1 5 0"/><circle cx="12" cy="18" r="1" fill="currentColor"/>',
    rate: '<path d="M2 12h5l3-8 4 16 3-8h5"/>',
    jet: '<path stroke="none" fill="currentColor" d="M21.4 2.6c-1.2-1.2-3.8.5-4.8 1.5L13 7.7 3.9 6 2 7.9l7.3 3.7-4.2 4.9-3.1-.1-1.2 1.2 3.9 1.7 1.7 3.9 1.2-1.3-.1-3.1 4.9-4.1 3.7 7.3 1.9-1.9-1.7-9.2 3.6-3.6c1-1 2.7-3.6 1.5-4.7Z"/>',
    night: '<path d="M20.6 14.4A9 9 0 0 1 9.6 3.3a9 9 0 1 0 11 11.1Z"/>',
    day: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.3 1.3m11.4 11.4L19 19M5 19l1.3-1.3M17.7 6.3 19 5"/>'
  };
  function icon(name, cls='bt-icon') {
    const span=document.createElement('span');
    span.className=cls;
    span.setAttribute('aria-hidden','true');
    // All SVG markup comes from the local icon table above.
    span.innerHTML='<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">'+glyphs[name]+'</svg>';
    return span;
  }
  one('.brand')?.prepend(icon('jet','bt-logo'));
  document.querySelectorAll('.site-nav nav a').forEach(a=>{
    const key=a.hash.slice(1);
    if (Object.hasOwn(glyphs,key)) a.prepend(icon(key));
  });
  const themeButton=document.createElement('button');
  themeButton.className='bt-switch'; themeButton.type='button';
  function setNight(night) {
    root.classList.toggle('bt-night',night);
    themeButton.replaceChildren(icon(night?'day':'night'));
    themeButton.title=night?'Use light theme':'Use dark theme';
    themeButton.setAttribute('aria-label',themeButton.title);
    themeButton.setAttribute('aria-pressed',String(night));
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content',night?'#151525':'#efeffb');
  }
  let night=false;
  try {night=localStorage.getItem('adsb-platform/bento-night')==='1';} catch {}
  setNight(night);
  themeButton.addEventListener('click',()=>{
    night=!night;
    setNight(night);
    try {localStorage.setItem('adsb-platform/bento-night',night?'1':'0');} catch {}
  });
  window.addEventListener('storage',event=>{
    if(event.key==='adsb-platform/bento-night' || event.key===null) {
      night=event.newValue==='1';
      setNight(night);
    }
  });
  one('.topinner').append(themeButton);
  const title=one('#page-title');
  function accentTitle() {
    if (title?.textContent!=='Receiver overview' || title.querySelector('span')) return;
    const accent=document.createElement('span');accent.textContent='overview';
    title.replaceChildren('Receiver ',accent);
  }
  if(title){
    accentTitle();
    new MutationObserver(accentTitle).observe(title,{childList:true});
  }
  // Keep the native links and controls, including their focus and keyboard behavior.
  for (const [sel,key] of [
    ['.mappanel h2','map'],['#page-overview .sidepanels > :first-child h2','signal'],
    ['#page-overview .sidepanels > :last-child h2','system'],['#airplanes-title','jet'],
    ['#page-overview > .lower:last-child h2','rate'],['#page-shared > .panel h2','shared'],
    ['#flight-export-title','export'],['#station-check-heading','system'],
    ['#page-coverage .coverage-grid > .panel h2','coverage'],['#cool-controller h2','cooling']])
      one(sel)?.prepend(icon(key,'bt-headicon'));
  const kpis=one('#kpis');
  const series=[];
  let last=0;
  function decorate(){
    const cells=kpis.querySelectorAll('.kpi');
    if(cells.length!==4) return;
    for (const [i,key] of ['jet','rate','coverage',cells[3].textContent.includes('utilization')?'system':'cooling'].entries()) {
      if(!cells[i].querySelector('.bt-kicon')) cells[i].append(icon(key,'bt-kicon'));
    }
    for (const cell of cells){
      const sub=cell.querySelector('.small');
      if(!sub) continue;
      const brief=sub.textContent
        .replace(' with a position',' positioned')
        .replace('Waiting for aircraft data','Awaiting data')
        .replace(' GHz current clock',' GHz')
        .replace(/^Local SDR · (.+) msg.s over 1 min$/, 'SDR · $1 msg/s · 1 min')
        .replace('Waiting for decoder rate','Awaiting rate')
        .replace('Decoder data is stale','Stale decoder data')
        .replace('Awaiting a direct position','Awaiting position')
        .replace('Clock reading unavailable','Clock unavailable');
      if(brief!==sub.textContent) sub.textContent=brief;
    }
    const label=cells[1].querySelector('.kpilabel');
    if(label?.textContent==='Live decoder rate') label.textContent='Decoder rate';
    // Plot only observations that appeared on this page. Never synthesize a trend.
    const n=cells[1].querySelector('.big')?.firstChild?.textContent;
    const value=Number((n||'—').replaceAll(',',''));
    const now=Date.now();
    if(!Number.isFinite(value)||!one('#feedbadge')?.classList.contains('good')) return;
    if(now-last>10000) series.length=0;
    if(now-last>1350){
      series.push(value);
      if(series.length>48)series.shift();
      last=now;
    }
    if(series.length<4)return;
    const lo=Math.min(...series),hi=Math.max(...series),scale=Math.max(hi-lo,1);
    const points=series.map((v,i)=>[2+i*92/(series.length-1),hi===lo?22:37-29*(v-lo)/scale]);
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 100 48');svg.setAttribute('class','bt-spark');svg.setAttribute('aria-hidden','true');
    const path=document.createElementNS(svg.namespaceURI,'path');
    path.setAttribute('d','M'+points.map(([x,y])=>x.toFixed(1)+' '+y.toFixed(1)).join(' L'));
    const dot=document.createElementNS(svg.namespaceURI,'circle');
    dot.setAttribute('cx','94'); dot.setAttribute('cy',points.at(-1)[1]);dot.setAttribute('r','3.5');
    svg.append(path,dot);cells[1].append(svg);
  }
  if(kpis){
    decorate();
    new MutationObserver(decorate).observe(kpis,{childList:true});
  }
})();

/* Keep readings, commands and warnings visible. Disclosures contain reference text only. */
;(() => {
  'use strict';
  const one = selector => document.querySelector(selector);
  const make = (tag, text) => {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    return element;
  };
  function help(title, ...lines) {
    const box = make('details');
    box.className = 'bt-help';
    const body = make('div');
    body.className = 'bt-help-body';
    for (const line of lines) body.append(typeof line === 'string' ? make('p', line) : line);
    box.append(make('summary', title), body);
    return box;
  }
  function watch(node, update, options = {childList:true}) {
    if (!node) return;
    update();
    new MutationObserver(update).observe(node, options);
  }
  // The station writes textContent to these leaves. Editing only the text node
  // preserves its parent, focus, ARIA attributes and the station's event handlers.
  function compact(selector, rewrite) {
    const node = one(selector);
    watch(node, () => {
      const text = node.firstChild;
      if (text?.nodeType !== Node.TEXT_NODE || text.nextSibling) return;
      const value = rewrite(text.data);
      if (value !== text.data) text.data = value;
    });
  }
  function phrases(selector, words) {
    compact(selector, text => Object.hasOwn(words, text) ? words[text] : text);
  }


  // Readings remain in their original nodes so every station refresh can update them.
  const set = (sel,v) => {const el=one(sel); if(el) el.textContent=v;};
  set('#mlat-connections summary','MLAT connections');
  compact('#warning',text=>text
    .replace('Live readings are unavailable. Check the dashboard collector.','Live data unavailable · Check the collector.')
    .replace('The last live reading is ','Last reading · ')
    .replace('Check the collector and device clocks.','Check collector and clocks.')
    .replace('The decoder location differs from the station antenna location. New coverage records are paused.', 'Location mismatch · Coverage recording paused.'));
  const activity = one('#activity');
  if(activity) activity.after(help('Receiver readings',
    'Aircraft heard includes aircraft without positions. Range uses direct positions from this receiver.',
    'Decoder rate shows the latest interval. The SDR reading averages one minute. The small graph tracks recent updates on larger screens.'));
  watch(one('#mlat-stats'),()=>{
    const empty=one('#mlat-stats .empty');
    if(empty?.textContent==='Rates and peer counts appear when the MLAT client reports.') empty.textContent='Waiting for MLAT data';
  });

  // Trend notes follow the active metric without closing the user's disclosure.
  const note=one('#history-note'), trend=one('#page-trends .trendpanel');
  if(note&&trend){
    const explain={
      msg_s:'The graph uses local SDR counts when available. Otherwise, it uses the decoder counter.',
      signal_dbfs:'Uses local SDR power when available, otherwise the median signal of recent direct tracks.',
      sdr_dropped_per_min:'Zero means readsb reported no dropped samples. A gap means no reading.',
      fan_duty_pct:'The line shows commanded fan duty. Dots mark fan starts.',
      gain_db:'Each point shows the last tuner setting that minute. Automatic gain control leaves a gap in the trace.',
      rtl_agc_pct:'The percentage of readings with hardware automatic gain control enabled.',
      strong_pct:'The share of accepted messages above −3 dBFS, near the receiver limit.',
      peak_signal_dbfs:'The strongest message each minute. Values near 0 dBFS leave less headroom.',
      noise_dbfs:'Local SDR noise power. A gap means no usable reading.',
      snr_db:'Signal power minus noise power over the same interval. Higher values mean a clearer signal.',
      corrected_pct:'The share of accepted messages that needed at least one bit corrected.',
      range_nm:'Each point marks the farthest direct position that minute.'
    };
    const box=help('About this metric',note);
    const waiting=make('div','Awaiting first reading');
    waiting.hidden=true;waiting.className='bt-await';
    trend.append(waiting,box);
    compact('#history-note', text=>{
      const key=one('#metric')?.value;
      if(key==='receiver_rtt'){waiting.hidden=true;return text;}
      if(!key||!text.startsWith('Station time.'))return text;
      waiting.hidden=!text.includes('Recording begins with');
      const average=text.includes('Each point is a one-minute average.');
      return [average?'One-minute averages in station time.':'Times use the station clock.',explain[key]].filter(Boolean).join(' ');
    });
  }
  set('#rf-panel .gain-help summary','Adjusting gain');
  set('#rf-panel .gain-help p','If strong signals stay frequent and nearby tracks drop out, try lowering the gain.');
  set('#rf-panel .gain-help p + p','Compare the same busy hour across days. Check message rate, positioned aircraft and range for signs of weaker reception.');

  const instructions=one('.cool-instructions small');
  const axis=one('#cool-axis');
  if(instructions&&axis){
    instructions.remove();
    axis.after(help('Reading the charts',
      'Tap or hover to compare one minute across the available charts. With the chart selected, use ← and → to step through time.',
      'Fan duty shows the requested output. The high-duty total counts minutes at 95% or above.'));
  }
  set('#page-cooling .cool-facts > div:nth-child(4) dt','Fan duty ≥ 95%');
  watch(one('#cool-events'),()=>{
    const empty=one('#cool-events .empty');
    if(empty?.textContent==='No fan setting changes recorded in this window.') empty.textContent='No fan changes';
  });
  const warning=one('#cool-limit');
  if(warning){
    const extra=make('p');
    const box=help('Cooling alert details',extra);
    box.hidden=true;warning.after(box);
    watch(warning,()=>{
      if(warning.hidden){box.hidden=true;box.open=false;return;}
      const line=warning.firstChild;
      if(!line||line.nodeType!==Node.TEXT_NODE)return;
      const parts=line.data.split(' · ');
      const name=parts.shift();
      const pending=parts.at(-1)==='Awaiting fresh readings'?parts.pop():'';
      const info=parts.join(' · ');
      box.hidden=!info;
      if(extra.textContent!==info)extra.textContent=info;
      line.data=[name,pending].filter(Boolean).join(' · ');
    },{attributes:true,attributeFilter:['hidden'],childList:true});
  }

  const caption=one('#coverage-caption');
  if(caption) {
    caption.parentElement.append(help('Range & baseline',caption));
    compact('#coverage-caption',text=>text
      .replace('Maximum direct range per bearing, measured from the station antenna. The station baseline began ','Each direction shows the farthest direct position. Baseline since ')
      .replace('Direct positions from the two most recent antenna configurations.','Compares direct positions before and after the antenna change.'));
  }
  const comparison=one('#page-coverage .gain-help');
  const gain=one('#rec-gain');
  if(comparison) {
    const updated=help('Comparison method',
      'Each minute, the receiver groups direct positions by direction. Aircraft shows the median count. Typical reach shows the median farthest distance for minutes with traffic.',
      'The weekly baseline uses the median for the same half hour on days with at least 20 of 30 readings. A dash means no reading.');
    if(gain)updated.lastElementChild.append(gain);
    comparison.replaceWith(updated);
  }
  compact('#rec-coverage',text=>text
    .replace(' · The baseline builds as comparable days are recorded.', ' · Building baseline')
    .replace(/^Current /,''));
  compact('#rec-gain',text=>text.replace(/^Observed gain · Current /,'Gain · Current '));

  // The app rebuilds its station checks and feeder rows. Remember expanded rows by name.
  function remember(box,key,opened){
    box.open=opened.has(key);
    box.addEventListener('toggle',()=>{
      if(box.isConnected)box.open?opened.add(key):opened.delete(key);
    });
  }
  const openChecks=new Set(),openFeeds=new Set();
  const checks=one('#station-checks');
  watch(checks,()=>{
    const available=new Set();
    for(const row of checks.querySelectorAll('.station-check')){
      const label=row.querySelector('strong'), detail=row.querySelector('p.caption');
      if(!detail||!label||label.closest('details'))continue;
      const body=label.parentNode;
      const key=label.textContent;
      available.add(key);
      if(detail.textContent==='Waiting for a fresh reading from the dashboard collector.')detail.textContent='Waiting for the next station update.';
      if(detail.textContent.includes('Waiting for a fresh observation.')){
        label.append(' · Awaiting update');
        detail.textContent=detail.textContent.replace(' Waiting for a fresh observation.','');
      }
      const box=help('',detail);
      box.firstElementChild.append(label);
      body.replaceChildren(box);
      remember(box,key,openChecks);
    }
    for(const name of openChecks)if(!available.has(name))openChecks.delete(name);
  });
  const feeds=one('#feeder-details');
  watch(feeds,()=>{
    for(const row of feeds.querySelectorAll('.feeder-card')){
      const sub=row.querySelector('.subdetail');
      if(!sub || sub.querySelector('details'))continue;
      const key=row.querySelector('.network-name')?.textContent;
      const parts=sub.textContent.split(' · ');
      const rates=parts.filter(p=>/^[\d.,]+ (synchronized peers|positions\/min)$/.test(p));
      const more=parts.filter(p=>!rates.includes(p)).join(' · ');
      if(!key||!more)continue;
      const issues=[];
      if(more.includes('Local FR24 statistics are stale.'))issues.push('Stale FR24 data');
      if(more.includes('Awaiting a fresh MLAT client report.'))issues.push('MLAT update pending');
      if(more.includes('No recent upstream confirmation.'))issues.push('Uplink unconfirmed');
      if(more.includes('uplink is down.'))issues.push('Uplink down');
      const title=[...issues,...rates].join(' · ')||'Feed details';
      const box=help(title,more);
      if(issues.length)box.classList.add('bt-attention');
      sub.replaceChildren(box);
      remember(box,key,openFeeds);
    }
  });

  // Playback. Keep estimate status and attribution next to the map.
  const foot = one('#page-replay .replay-mapfoot');
  if (foot) {
    one('#page-replay .replay-nav-hint')?.remove();
    foot.after(help('Map controls & positions',
      'Drag or use the arrow keys to pan. Scroll, pinch or press + or − to zoom. Home resets the view.',
      'Select a plane on the map or in the list. Icon size reflects aircraft size. The trail covers the previous 90 seconds.',
      'Smooth motion shows estimates in gray for up to 90 seconds within 250 NM. Choose Recorded steps to see only saved positions.'));
    phrases('#replay-motion-note', {
      'Icons show relative aircraft size. Gray aircraft are estimated for up to 90 s within 250 NM.':'Gray = estimated',
      'Icons show relative aircraft size at recorded positions.':'Recorded positions'
    });
    phrases('#replay-state', {
      'Waiting for the first recording. New samples are published about once a minute.':'Waiting for first recording…',
      'No Playback recording is available for this event yet. New minutes are published as they finish.':'Event recording pending',
      'This event predates the oldest recording in Playback.':'Event predates archive',
      'This event is newer than the latest published recording. Playback will check again in a minute.':'Event recording pending · Retrying in 1 min',
      'No recordings for this station date. Choose another day.':'No recordings · Choose another day',
      'No recording at this time. End of this day’s recordings.':'End of day’s recordings',
      'No recording at this time. There is a gap before the next recorded frame.':'Gap before next frame',
      'Reached the last recorded frame for this day.':'Last frame of the day'
    });
    compact('#replay-detail', text => text
      .replace('Select an aircraft on the map or in the list.', 'Select an aircraft')
      .replace('This aircraft is absent from the selected frame.', 'Absent from this frame')
      .replace('Heard without a recent position', 'No recent position')
      .replace('Estimated position ', 'Estimated ')
      .replace('Recorded at ', 'Recorded ')
      .replace(' NM from station at ', ' NM · ')
      .replace('Trail · previous 90 s', '90 s trail'));
    phrases('#replay-detail-note', {
      'Pause or select 10× or slower to inspect the full recording.':'Full details · Pause or use 10× or slower',
      'Original recording · basic aircraft fields only.':'Basic fields only',
      'No extended fields in this snapshot for this aircraft.':'No extended fields',
      'Loading recorded aircraft details…':'Loading details…'
    });
    const legend = one('#replay-radio-packets small');
    if (legend) {
      legend.textContent = '¹ Signal is the original receiver byte (0–255). Station time marks when the receiver read the message.';
      const box = help('Signal & time');
      legend.after(box);
      box.lastElementChild.append(legend);
      watch(legend, () => { box.hidden = legend.hidden; }, {attributes:true, attributeFilter:['hidden']});
    }
    compact('#replay-radio-status', text => text
      .replace('Original 1090 MHz message capture has no status yet.', 'Waiting for recorder status…')
      .replace(/^Receiver feed /, 'Feed ')
      .replace(' DF17/DF18 messages archived', ' DF17/DF18 messages')
      .replace(' since recorder start', ' since start'));
    compact('#replay-radio-minute', text => text
      .replace('Choose a station minute to find original messages.', 'Choose a minute')
      .replace('No original radio messages archived for this minute.', 'No radio messages archived')
      .replace('Pause to check this minute.', 'Pause to check'));
    const archive = one('#replay-archive-info');
    if (archive) {
      const current = make('p');
      current.className = 'footnote';
      archive.before(current);
      compact('#replay-archive-info', text => text
        .replace('archive capacity at current disk usage', 'current capacity')
        .replace('disk space available', 'free')
        .replace('kept free', 'reserved')
        .replace('Last-known archive status; metadata refresh failed', 'Refresh failed · Last known values')
        .replace('Estimated retention at this recording rate ', 'Est. retention ')
        .replace('Retention estimate after 24 hours of snapshots and radio capture', 'Retention pending'));
      current.after(help('Archive & retention', archive,
        'New recordings appear about once a minute. Choose a minute to download the original radio messages.',
        'Capacity depends on current disk use and reserved space. After 24 hours of snapshots and radio capture, the recorder estimates retention at the current rate.'));
      // Only omit known storage details here. Surface any new warnings by default.
      watch(archive, () => {
        const text = archive.textContent.split(' · ').filter(part =>
          !/(?: GiB current capacity| GiB reserved)$|^(?:Est\. retention |Retention pending)/.test(part)).join(' · ');
        current.hidden = !text;
        if (current.textContent !== text) current.textContent = text;
      });
    }
  }

  // Shared. The application tracks interactions on the original help node.
  const shared = one('#sh-help');
  if (shared) {
    const fileHelp = one('#page-shared details.sh-help:not(#sh-help)');
    function revise(node, title, ...lines) {
      if (!node) return;
      const updated = help(title, ...lines);
      node.open = false;
      node.classList.add('bt-help');
      node.replaceChildren(...updated.children);
    }
    revise(shared, 'Shared data & privacy',
      document.documentElement.hasAttribute('data-waiting') ?
      'Open a radio recording from another receiver. The file stays in your browser.' :
      'Open a recording, try the sample or use a feed on this computer. This view never requests data from another receiver. Sending reports is a separate, optional setting.',
      'Aircraft leave the list after 90 seconds without a report. Shared data stays out of local statistics, coverage, events, recordings and feeder uploads.',
      'Samples omit receiver IDs and station coordinates. Aircraft positions and traffic patterns can still suggest the reception area.');
    revise(fileHelp, 'Open a recording',
      'In Playback, choose a minute and select Download radio recording. In Shared, select Open recording and choose the .radio.gz file.',
      'The file stays in this browser until you switch sources or reload the page.');
    const choose = one('#sh-choose');
    if (choose) choose.textContent = 'Select an aircraft';
    phrases('#sh-notice', {
      'Community reports are unverified. They stay out of local statistics, coverage, events, recordings and feeder uploads.':'Unverified reports · Separate from local data',
      'This view stays separate from local statistics, coverage, events, recordings and feeder uploads.':'Separate from local data'
    });
    const notes = {
      'Waiting for the latest samples.':'Waiting for samples…',
      'No recent community samples. Choose Try sample to see two simulated aircraft.':'No recent samples',
      'Samples are grouped by aircraft address. Each aircraft leaves the list 90 seconds after its last report.':'Last 90 s',
      'Waiting for the community feed to reconnect.':'Waiting to reconnect…',
      'The timestamp is outside the expected time range.':'Timestamp out of range',
      'Waiting for a fresh update from the sharing service.':'Waiting for update…',
      'Check the sharing service on the receiver or open a recording.':'Check the receiver sharing service',
      'This recording is open only in your browser. Messages are listed newest first.':'Local file · Newest first',
      'Two simulated aircraft. Select TEST124 or TEST382 to check the timestamps and radio messages.':'2 simulated aircraft',
      'The displayed messages are frozen. Resume to see the latest traffic.':'Snapshot paused'
    };
    compact('#sh-note', text => {
      const [note, skipped] = text.split(' Messages with invalid parity skipped · ');
      return (Object.hasOwn(notes, note) ? notes[note] : note) +
        (skipped ? ' · Skipped for invalid parity · ' + skipped : '');
    });
    const legend = one('#sh-legend');
    if (legend) {
      phrases('#sh-legend', {
        'Time is when the message was read. Signal is the original 0–255 byte, when available.':'Time marks when the receiver read the message. Signal is the original byte (0–255), when available.',
        'Up to 20 samples from the past 90 seconds, newest first. Times come from the receivers that read the messages.':'Up to 20 samples from the last 90 seconds appear newest first. Each receiver supplies its own timestamps.'
      });
      const box = help('Reading the messages');
      legend.after(box);
      box.lastElementChild.append(legend);
    }
  }

  // Event rows have fixed child positions. Only adjust generated metadata.
  const log = one('#air-events-log');
  if (log) {
    one('#page-events .air-events-foot')?.after(help('Event times & status',
      'Event times use station time. A range record shows the peak distance. For emergency indications, zero seconds marks the trigger.',
      'Reported status and squawk can change at different times. A signal timeout means the receiver lost updates. It does not confirm the indication cleared.'));
    const seen = new WeakSet();
    watch(log, () => {
      for (const line of log.querySelectorAll('.air-event-aircraft + p')) {
        if (seen.has(line)) continue;
        seen.add(line);
        const text = line.textContent
          .replace(/^Squawks observed /, 'Squawks ')
          .replace(' NM from station', ' NM')
          .replace('Signal timed out · last indication ', 'Signal timeout · Last indication ')
          .replace('Indication cleared ', 'Cleared ');
        if (text !== line.textContent) line.textContent = text;
      }
    }, {childList:true, subtree:true});
    phrases('#air-events-message', {
      'No aircraft events recorded yet.':'No events yet',
      'No matching events on these pages. Choose Older to continue.':'No matches · Choose Older',
      'No matching events on these pages.':'No matching events'
    });
  }

  // Export. All form controls, validation and progress messages stay in place.
  const form = one('#flight-export-form');
  if (form) {
    form.querySelector(':scope > p')?.remove();
    form.after(help('Flight ZIP contents',
      'Open report.html offline to review the flight. The ZIP also includes track.csv and observations.json.',
      'Select radio messages to include radio.csv when matching messages are available.'));
    const label = form.querySelector('.fx-radio')?.lastChild;
    if (label?.nodeType === Node.TEXT_NODE) label.data = ' Include available radio messages';
  }
  const history = one('[aria-labelledby="export-history-heading"] .pad');
  if (history) {
    history.querySelector(':scope > p')?.remove();
    history.after(help('CSV & JSON fields',
      'Both formats include receiver, system and fan readings. CSV shows station time and UTC. Blank cells mean no reading was available.',
      'JSON also includes fan starts and cooling events.'));
  }

  // Links can refresh once after loading the optional local directory.
  const providers = one('#provider-links');
  if (providers) {
    one('#page-links .panelhead .caption')?.remove();
    providers.after(help('Feeder access',
      'Open MyIP and MyFeed on the station network. These services use your public IP address.',
      'Sign in to the network to see your receiver statistics. Select a receiver on the MLAT map to see synchronized peers.'));
    watch(providers, () => {
      for (const span of providers.querySelectorAll('.link-note')) {
        const text = span.textContent;
        const short = text
          .replace(/^Open on the station network(?: to identify this receiver\.|\. MyFeed checks the public IP of the browser\.)$/, 'Station network')
          .replace(/^Sign in to see (?:your receiver|the receivers linked to your account)\.$/, 'Sign in')
          .replace(/^Sign in and select Show Statistics for (.+)\.$/, 'Sign in · $1')
          .replace(/^Search for (.+) to see synchronized receivers\.$/, 'Search · $1');
        if (text !== short) span.textContent = short;
      }
    });
  }
})();
